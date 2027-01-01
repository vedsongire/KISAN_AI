# K.I.S.A.N. AI — Project Memory & Commit Log

Tracks every branch, commit, verification test, and merge chronologically.
Repository: https://github.com/vedsongire/KISAN_AI
Baseline Demo Tag: `v1.0-stable-demo`

---

## Merge Policy
- `main` must always remain demo-ready.
- All changes happen on dedicated branches (`fix/*`, `security/*`, `feat/*`, `chore/*`, `ci/*`).
- Merge to `main` only after: tests pass, live smoke test passes, zero merge conflicts, and `memory.md` is updated.

---

## 2027-01-01
### Branch: `chore/repo-setup-memory` (merged → `main` at `7ff5009`)
- Tagged untouched `main` as `v1.0-stable-demo` for rollback safety.
- Updated `origin` remote to `https://github.com/vedsongire/KISAN_AI.git`.
- Fast-forwarded local `main` to `origin/feature/all` (`d8b7646`, identical files).
- Pushed `origin/main` and set `origin/HEAD` → `origin/main`.
- Initialized `memory.md` (populated in `fix/agent-bugs`).

### Branch: `fix/agent-bugs` (merged → `main` at `bae24c2`)
- `src/agents/voice.py`: standardized `parse_query()` key to `quantity_quintals`, preserved market name casing in `execute_arbitrage_pipeline()`, fixed indentation in `process_voice_query()`, replaced hardcoded STT failure fallback with honest bilingual error, guarded missing `commodity` and updated bilingual missing-info prompts.
- `src/agents/predictor.py`: switched Open-Meteo URLs to `params={}`, ignored `None` rainfall entries, added `threading.Lock` + atomic `os.replace` writes for `district_rainfall_realtime.json`.
- `src/agents/planner.py`: upgraded OSRM URL from `http://` to `https://` and sanitized GoodReturns `state_slug`.
- Verification: Passed `py_compile` on all modified agents + `tests/test_voice_agent.py`, and passed 6/6 mocked unit checks (Hindi/English `quantity_quintals`, honest STT failure error, missing `commodity` guard, preserved market casing, Open-Meteo `params={}` + `None` rainfall handling + locked write, HTTPS OSRM + sanitized `state_slug`).

### Branch: `security/frontend-xss-cdn` (merged → `main` via PR #2 at `efbac91`)
- `src/ui/templates/index.html`: added verified SHA-512 SRI hash, `crossorigin="anonymous"`, and `referrerpolicy="no-referrer"` to Font Awesome 6.5.1 CDN; added `escapeHtml()`, `safeAudioUrl()`, and `safeMapsUrl()` helpers; escaped all dynamic API/user strings in benchmarks table, comparison cards, Leaflet popups, and chat bubbles; validated Google Maps links and base64 audio data URIs; replaced dynamic inline `onclick` handlers in chat recommendation and audio buttons with `addEventListener`.
- Verification: Passed static XSS sink & SRI checks, Jinja2 template parse check, `node --check` on both inline `<script>` blocks, and unit tests for the extracted `escapeHtml`, `safeAudioUrl`, and `safeMapsUrl` helpers.

### Branch: `security/flask-hardening`
- `src/ui/app.py`: added 5 MB `MAX_CONTENT_LENGTH` + JSON `413` handler; re-raised `HTTPException` in API route handlers so Werkzeug `413`/HTTP errors are never masked as `500`; added `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and `Content-Security-Policy` headers; added thread-safe bounded per-IP sliding-window rate limiter; bounded `CHAT_SESSION_REGISTRY` with `OrderedDict` (max 500 sessions); added strict input length, quantity, language allow-list, JSON object, and audio format/size validation; removed raw `str(exc)` leakage from HTTP 500 responses; added `GET /health` readiness endpoint.
- Verification: Passed 10/10 offline Flask test-client checks (security headers & CSP, `/health`, `/api/benchmarks`, `/api/optimize` & `/api/chat` & `/api/voice/transcribe` validation, `413` payload cap, `429` + `Retry-After` rate limiting, session cap at 500, audio signature check, and HTTP 500 error masking).

### Branch: `feat/sqlite-oracle-deploy`
- `src/services/mandi_db.py`: added thread-safe SQLite helper for `data/mandi.db` (`mandi_prices`, `commodity_quantiles`, `mandi_coords` persistent Nominatim cache).
- `scripts/build_mandi_db.py`: added chunked, memory-safe compiler converting 2.47 GB CSVs into compact indexed `data/mandi.db` (preserves cached coordinates across rebuilds).
- `src/agents/scout.py`: wired SQLite lookup with CSV fallback and 15-min bounded TTL weather cache.
- `src/agents/predictor.py`: wired instant SQLite empirical quantile lookup with CSV fallback.
- `src/agents/planner.py`: wired SQLite mandi fallback, persistent `mandi_coords` cache, and 6-hour bounded TTL diesel price cache.
- `src/ui/app.py`: added `sqlite_db_available` to `GET /health`.
- `deploy/oracle/`: added `Caddyfile`, `docker-compose.prod.yml` (internal app port + Caddy auto-HTTPS), and `ORACLE_DEPLOY_GUIDE.md`.
- Verification: Built `data/mandi.db` (**4.77 MB**, **99.8% smaller** than 2.47 GB CSVs) from **30,578,090** raw rows across 30 CSVs → **30,945** latest market rows + 30 crop quantile bands. Passed all 6 integration checks: MH Onion query in **15.71 ms**, Potato quantiles in **2.02 ms**, persistent `mandi_coords` round-trip, 15-min weather TTL cache, 6-hr diesel TTL cache, and `/health` reporting `sqlite_db_available: true`.
