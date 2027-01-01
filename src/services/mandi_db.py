"""Thread-safe SQLite data access helper for compact K.I.S.A.N. AI mandi storage."""

from contextlib import closing
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_DB_LOCK = threading.Lock()


def get_default_db_path() -> Path:
    """Resolve data/mandi.db relative to the project root."""
    return Path(__file__).resolve().parent.parent.parent / "data" / "mandi.db"


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else get_default_db_path()
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def query_mandi_prices(
    state: str,
    commodity: str = "",
    limit: int = 30,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Query latest mandi records matching state and optional commodity from SQLite."""
    path = Path(db_path) if db_path else get_default_db_path()
    if not path.exists():
        return []

    st_clean = str(state or "").strip().lower()
    cm_clean = str(commodity or "").strip().lower()
    if not st_clean:
        return []

    try:
        with closing(_connect(path)) as conn:
            if cm_clean:
                rows = conn.execute(
                    """
                    SELECT market AS market_name, state, district, commodity, variety,
                           arrival_date, min_price, max_price, modal_price
                    FROM mandi_prices
                    WHERE (state_norm LIKE ? OR ? LIKE '%' || state_norm || '%')
                      AND (commodity_norm LIKE ? OR ? LIKE '%' || commodity_norm || '%')
                    ORDER BY arrival_date_iso DESC
                    LIMIT ?
                    """,
                    (f"%{st_clean}%", st_clean, f"%{cm_clean}%", cm_clean, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT market AS market_name, state, district, commodity, variety,
                           arrival_date, min_price, max_price, modal_price
                    FROM mandi_prices
                    WHERE state_norm LIKE ? OR ? LIKE '%' || state_norm || '%'
                    ORDER BY arrival_date_iso DESC
                    LIMIT ?
                    """,
                    (f"%{st_clean}%", st_clean, int(limit)),
                ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []


def query_commodity_quantiles(
    commodity: str,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, float]]:
    """Retrieve pre-computed empirical p10/p50/p90 quantiles for a commodity."""
    path = Path(db_path) if db_path else get_default_db_path()
    if not path.exists():
        return None

    cm_clean = str(commodity or "").strip().lower()
    if not cm_clean:
        return None

    try:
        with closing(_connect(path)) as conn:
            row = conn.execute(
                """
                SELECT p10, p50, p90, sample_count
                FROM commodity_quantiles
                WHERE commodity_norm = ? OR commodity_norm LIKE ? OR ? LIKE '%' || commodity_norm || '%'
                ORDER BY CASE WHEN commodity_norm = ? THEN 0 ELSE 1 END, sample_count DESC
                LIMIT 1
                """,
                (cm_clean, f"%{cm_clean}%", cm_clean, cm_clean),
            ).fetchone()
        if row and int(row["sample_count"]) >= 5:
            return {
                "p10": float(row["p10"]),
                "p50": float(row["p50"]),
                "p90": float(row["p90"]),
            }
        return None
    except sqlite3.Error:
        return None


def get_cached_coords(
    cache_key: str,
    db_path: Optional[Path] = None,
) -> Optional[Tuple[float, float]]:
    """Look up previously verified Nominatim coordinates from SQLite cache."""
    path = Path(db_path) if db_path else get_default_db_path()
    if not path.exists():
        return None

    try:
        with closing(_connect(path)) as conn:
            row = conn.execute(
                "SELECT latitude, longitude FROM mandi_coords WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row:
            return (float(row["latitude"]), float(row["longitude"]))
        return None
    except sqlite3.Error:
        return None


def save_cached_coords(
    cache_key: str,
    latitude: float,
    longitude: float,
    db_path: Optional[Path] = None,
) -> None:
    """Persist verified Nominatim coordinates into SQLite cache (thread-safe)."""
    path = Path(db_path) if db_path else get_default_db_path()
    if not path.exists():
        return

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with _DB_LOCK:
            with closing(_connect(path)) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS mandi_coords (
                        cache_key TEXT PRIMARY KEY,
                        latitude REAL NOT NULL,
                        longitude REAL NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO mandi_coords (cache_key, latitude, longitude, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        latitude = excluded.latitude,
                        longitude = excluded.longitude,
                        updated_at = excluded.updated_at
                    """,
                    (cache_key, float(latitude), float(longitude), now_iso),
                )
                conn.commit()
    except sqlite3.Error:
        pass
