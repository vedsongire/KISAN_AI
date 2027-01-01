"""Compile local K.I.S.A.N. AI CSV datasets into a compact indexed SQLite database.

Reads:
    data/mandi_historical_fallback.csv
    data/data2.csv
    data/data_vegetable_wise/*.csv

Writes:
    data/mandi.db (atomic swap via temporary file)

Tables:
    - mandi_prices: latest valid price per (state, district, market, commodity)
    - commodity_quantiles: exact p10/p50/p90 empirical bands per commodity
    - mandi_coords: persistent cache for live Nominatim coordinates (preserved on rebuild)
    - meta: build timestamp & source statistics

Usage:
    python scripts/build_mandi_db.py
"""

import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


def _normalize_colname(name: str) -> str:
    return (
        str(name)
        .replace("\ufeff", "")
        .replace("_x0020_", " ")
        .replace("_", " ")
        .strip()
        .lower()
    )


def _find_col(columns: List[str], candidates: List[str], contains: Optional[Tuple[str, str]] = None) -> Optional[str]:
    norm_map = {c: _normalize_colname(c) for c in columns}
    for cand in candidates:
        cand_norm = _normalize_colname(cand)
        for orig, norm in norm_map.items():
            if norm == cand_norm:
                return orig
    if contains:
        a, b = contains
        for orig, norm in norm_map.items():
            if a in norm and b in norm:
                return orig
    return None


def _preserve_existing_coords(old_db: Path) -> List[Tuple[str, float, float, str]]:
    if not old_db.exists():
        return []
    try:
        with sqlite3.connect(str(old_db)) as conn:
            cur = conn.execute(
                "SELECT cache_key, latitude, longitude, updated_at FROM mandi_coords"
            )
            return cur.fetchall()
    except sqlite3.Error:
        return []


def _parse_dates_iso(series: pd.Series) -> pd.Series:
    raw = series.astype(str).str.strip()
    uniques = pd.Series(raw.unique(), dtype="object")
    dt = pd.to_datetime(uniques, format="%Y-%m-%d", errors="coerce")
    mask = dt.isna()
    if mask.any():
        dt.loc[mask] = pd.to_datetime(uniques.loc[mask], format="%d/%m/%Y", errors="coerce")
    mask = dt.isna()
    if mask.any():
        dt.loc[mask] = pd.to_datetime(uniques.loc[mask], format="%d %b %Y", errors="coerce")
    mask = dt.isna()
    if mask.any():
        dt.loc[mask] = pd.to_datetime(uniques.loc[mask], errors="coerce", dayfirst=True)
    mapping = dict(zip(uniques.tolist(), dt.dt.strftime("%Y-%m-%d").fillna("").tolist()))
    return raw.map(mapping).fillna("")


def build_database(data_dir: Path, out_db: Path) -> None:
    started = time.time()
    csv_files: List[Path] = []
    for name in ("mandi_historical_fallback.csv", "data2.csv"):
        fp = data_dir / name
        if fp.exists():
            csv_files.append(fp)
    veg_dir = data_dir / "data_vegetable_wise"
    if veg_dir.exists():
        csv_files.extend(sorted(veg_dir.glob("*.csv")))

    if not csv_files:
        raise FileNotFoundError(f"No CSV datasets found under '{data_dir}'.")

    preserved_coords = _preserve_existing_coords(out_db)
    # key: (state_norm, district_norm, market_norm, commodity_norm) -> tuple row
    latest_rows: Dict[Tuple[str, str, str, str], Tuple] = {}
    # commodity_norm -> list of float64 numpy arrays (sampled per chunk if huge)
    price_samples: Dict[str, List[np.ndarray]] = {}
    total_raw_rows = 0
    total_valid_rows = 0

    max_quantile_samples_per_comm = 200_000
    rng = np.random.default_rng(42)

    print(f"[BUILD] Found {len(csv_files)} CSV file(s) in {data_dir}")

    for csv_path in csv_files:
        t0 = time.time()
        in_veg_dir = "data_vegetable_wise" in str(csv_path)
        file_comm = csv_path.stem.strip()
        file_rows = 0
        file_valid = 0

        try:
            chunks = pd.read_csv(
                csv_path,
                encoding="utf-8-sig",
                chunksize=200_000,
                low_memory=False,
                dtype=str,
            )
            for chunk in chunks:
                cols = list(chunk.columns)
                c_state = _find_col(cols, ["state", "state name"])
                c_dist = _find_col(cols, ["district", "district name"])
                c_mkt = _find_col(cols, ["market", "market name"])
                c_comm = _find_col(cols, ["commodity", "commodity name"])
                c_var = _find_col(cols, ["variety"])
                c_date = _find_col(
                    cols,
                    ["arrival date", "reported date", "date"],
                    contains=("date", ""),
                )
                c_min = _find_col(
                    cols,
                    ["min price", "min price (rs./quintal)"],
                    contains=("min", "price"),
                )
                c_max = _find_col(
                    cols,
                    ["max price", "max price (rs./quintal)"],
                    contains=("max", "price"),
                )
                c_modal = _find_col(
                    cols,
                    ["modal price", "modal price (rs./quintal)"],
                    contains=("modal", "price"),
                )

                if not (c_state and c_mkt and c_modal):
                    break

                file_rows += len(chunk)
                modal_num = pd.to_numeric(chunk[c_modal], errors="coerce")
                valid_mask = modal_num.notna() & (modal_num > 0)
                if not valid_mask.any():
                    continue

                sub = chunk.loc[valid_mask].copy()
                sub["_modal"] = modal_num.loc[valid_mask].astype("float64")
                sub["_min"] = (
                    pd.to_numeric(sub[c_min], errors="coerce").fillna(sub["_modal"])
                    if c_min
                    else sub["_modal"]
                )
                sub["_max"] = (
                    pd.to_numeric(sub[c_max], errors="coerce").fillna(sub["_modal"])
                    if c_max
                    else sub["_modal"]
                )
                sub["_state"] = sub[c_state].fillna("").astype(str).str.strip()
                sub["_dist"] = (
                    sub[c_dist].fillna("N/A").astype(str).str.strip() if c_dist else "N/A"
                )
                sub["_mkt"] = sub[c_mkt].fillna("").astype(str).str.strip()
                if c_comm:
                    sub["_comm"] = sub[c_comm].fillna(file_comm if in_veg_dir else "").astype(str).str.strip()
                else:
                    sub["_comm"] = file_comm if in_veg_dir else ""
                sub["_var"] = (
                    sub[c_var].fillna("Local").astype(str).str.strip() if c_var else "Local"
                )
                sub["_date_raw"] = (
                    sub[c_date].fillna("").astype(str).str.strip() if c_date else ""
                )
                sub["_date_iso"] = _parse_dates_iso(sub["_date_raw"]) if c_date else ""
                sub["_st_norm"] = sub["_state"].str.lower()
                sub["_dist_norm"] = sub["_dist"].str.lower()
                sub["_mkt_norm"] = sub["_mkt"].str.lower()
                sub["_cm_norm"] = sub["_comm"].str.lower()

                sub = sub[(sub["_st_norm"] != "") & (sub["_mkt_norm"] != "") & (sub["_cm_norm"] != "")]
                if sub.empty:
                    continue

                file_valid += len(sub)

                # Collect bounded random sample for empirical quantile calculation
                for cm_norm, grp in sub.groupby("_cm_norm", sort=False):
                    vals = grp["_modal"].to_numpy(dtype="float64")
                    existing = price_samples.setdefault(cm_norm, [])
                    cur_count = sum(len(a) for a in existing)
                    if cur_count < max_quantile_samples_per_comm:
                        need = max_quantile_samples_per_comm - cur_count
                        if len(vals) > need:
                            idx = rng.choice(len(vals), size=need, replace=False)
                            vals = vals[idx]
                        existing.append(vals)

                # Keep only the latest row per (state, district, market, commodity) in this chunk
                sub.sort_values("_date_iso", ascending=True, inplace=True)
                dedup = sub.drop_duplicates(
                    subset=["_st_norm", "_dist_norm", "_mkt_norm", "_cm_norm"],
                    keep="last",
                )

                for row in dedup[
                    [
                        "_state",
                        "_dist",
                        "_mkt",
                        "_comm",
                        "_var",
                        "_date_raw",
                        "_date_iso",
                        "_min",
                        "_max",
                        "_modal",
                        "_st_norm",
                        "_dist_norm",
                        "_mkt_norm",
                        "_cm_norm",
                    ]
                ].itertuples(index=False, name=None):
                    key = (row[10], row[11], row[12], row[13])
                    prev = latest_rows.get(key)
                    if prev is None or row[6] >= prev[6]:
                        latest_rows[key] = row

            total_raw_rows += file_rows
            total_valid_rows += file_valid
            print(
                f"  [OK] {csv_path.name}: {file_rows:,} raw, {file_valid:,} valid ({time.time() - t0:.1f}s)"
            )
        except Exception as exc:
            print(f"  [WARN] Skipped {csv_path.name}: {exc}")

    # Write SQLite atomically
    tmp_db = out_db.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    print(f"\n[BUILD] Writing {len(latest_rows):,} deduplicated latest market rows to {out_db} ...")
    with sqlite3.connect(str(tmp_db)) as conn:
        conn.execute(
            """
            CREATE TABLE mandi_prices (
                state TEXT NOT NULL,
                district TEXT NOT NULL,
                market TEXT NOT NULL,
                commodity TEXT NOT NULL,
                variety TEXT NOT NULL,
                arrival_date TEXT NOT NULL,
                arrival_date_iso TEXT NOT NULL,
                min_price INTEGER NOT NULL,
                max_price INTEGER NOT NULL,
                modal_price INTEGER NOT NULL,
                state_norm TEXT NOT NULL,
                commodity_norm TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE commodity_quantiles (
                commodity_norm TEXT PRIMARY KEY,
                p10 REAL NOT NULL,
                p50 REAL NOT NULL,
                p90 REAL NOT NULL,
                sample_count INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE mandi_coords (
                cache_key TEXT PRIMARY KEY,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )

        price_tuples = [
            (
                r[0],
                r[1],
                r[2],
                r[3],
                r[4],
                r[5],
                r[6],
                int(round(r[7])),
                int(round(r[8])),
                int(round(r[9])),
                r[10],
                r[13],
            )
            for r in latest_rows.values()
        ]
        conn.executemany(
            """
            INSERT INTO mandi_prices (
                state, district, market, commodity, variety,
                arrival_date, arrival_date_iso,
                min_price, max_price, modal_price,
                state_norm, commodity_norm
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            price_tuples,
        )

        q_tuples = []
        for cm_norm, arrays in price_samples.items():
            merged = np.concatenate(arrays)
            if len(merged) >= 5:
                p10, p50, p90 = np.quantile(merged, [0.10, 0.50, 0.90])
                q_tuples.append((cm_norm, float(round(p10, 2)), float(round(p50, 2)), float(round(p90, 2)), int(len(merged))))
        conn.executemany(
            """
            INSERT INTO commodity_quantiles (commodity_norm, p10, p50, p90, sample_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            q_tuples,
        )

        if preserved_coords:
            conn.executemany(
                "INSERT INTO mandi_coords (cache_key, latitude, longitude, updated_at) VALUES (?, ?, ?, ?)",
                preserved_coords,
            )

        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [
                ("built_at_utc", now_iso),
                ("source_files", str(len(csv_files))),
                ("raw_rows_scanned", str(total_raw_rows)),
                ("valid_rows_scanned", str(total_valid_rows)),
                ("latest_rows_stored", str(len(price_tuples))),
            ],
        )

        conn.execute("CREATE INDEX idx_mandi_state_comm ON mandi_prices (state_norm, commodity_norm)")
        conn.execute("CREATE INDEX idx_mandi_comm ON mandi_prices (commodity_norm)")
        conn.commit()
        conn.execute("VACUUM")
    conn.close()

    os.replace(tmp_db, out_db)
    size_mb = out_db.stat().st_size / (1024 * 1024)
    print(f"[DONE] Built {out_db} ({size_mb:.2f} MB) in {time.time() - started:.1f}s")
    print(f"       Raw rows scanned : {total_raw_rows:,}")
    print(f"       Latest rows kept : {len(latest_rows):,}")
    print(f"       Quantile crops   : {len(q_tuples):,}")


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    build_database(project_root / "data", project_root / "data" / "mandi.db")
