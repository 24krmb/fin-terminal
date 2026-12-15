# AGENTS.md

Local A-share + commodity-futures dashboard: FastAPI backend and a vanilla-JS dark terminal UI with Chinese copy. Market data comes from free public HTTP endpoints; there is no auth, database, npm, or frontend build step.

## Run / verify

- Git is installed at `C:\Program Files\Git\cmd\git.exe` but is not on `PATH` in this shell; invoke it by full path.
- Install: `python -m pip install -r requirements.txt` (use `python -m pip`; plain `pip` can target another Python install).
- Run: `$env:NO_OPEN="1"; python run.py` (PowerShell). Defaults to `127.0.0.1:8000`; env vars are `PORT`, `HOST`, `NO_OPEN=1`.
- README's `PORT=8000 HOST=... python run.py` is POSIX syntax and fails in PowerShell.
- There is no test, lint, typecheck, or build command. Verify with `python -m compileall -q app run.py`, then start and call `Invoke-RestMethod http://127.0.0.1:8000/api/health` (market phase, per-source status, demo flag).
- Restart after Python changes; `run.py` starts uvicorn without reload. Static HTML/CSS/JS changes only need a browser refresh.
- Live endpoints are network-dependent; source failures, stale values, and 502s are normal. Do not build deterministic checks around them.

## Layout / data flow

- `run.py` is the uvicorn entrypoint. `app/main.py` holds every route plus an on-demand TTL cache (`cached()` returns stale data on source error, and raises 502 only when nothing is cached).
- `app/poller.py` runs one daemon thread that fills `STATE`; routes read it under `poller._lock`. Quotes/futures refresh every 4–5s during trading sessions and 60–90s when closed; other feeds stay on fixed 25–60s cadences. Alerts have a 300s cooldown. Put new periodic fetches here or in a dedicated thread (see `_sw_loop`), not in request handlers.
- `app/sources.py` contains all fetch/parse/fallback/demo logic. `app/store.py` handles JSON persistence under `data/` with atomic tmp+replace writes.
- Adding a polled data field usually means four edits: source parser, `poller.STATE` + refresh, API route, and the `app/static` consumer.
- `STATE["futures"]` includes `by_product`, keyed by `(exchange, product)` tuples, which is not JSON serializable. Routes must expose only `main_rows` or derived rows from it.
- State is in-memory and per-process; use a single uvicorn worker.
- `/` uses `terminal.css`; `/futures`, `/review`, `/sectors`, and `/valuation` are static pages with inline JS sharing `common.css`. A new subpage needs a `FileResponse` route in `main.py`, `common.css`, and the nav tab on all pages. ECharts is vendored in `static/lib`; there is no CDN or bundler.
- README's directory tree is stale (it omits the four subpages). Trust `main.py` and `app/static/`.

## Data-source gotchas

- Tencent/Sina quote payloads are GBK: decode with `r.content.decode("gbk", "ignore")`. `hq.sinajs.cn` requires `Referer: https://finance.sina.com.cn`.
- Eastmoney futures (`futsseapi`): omit the `field` query parameter entirely; an empty `field` filters every field out. CZCE month codes are 3 digits (`703` → `2703` in term structure). Main contracts are names containing `主连` but not `次/当/下`.
- Keep fallback chains and demo data intact; outages are expected and the UI labels `演示数据`. `cached()` serving stale data on failure is intentional.
- SW valuation parses Legulegu's server-rendered overview HTML (the per-index API requires VIP), and swsresearch trend calls need `verify=False` plus retries because of intermittent SSL-chain failures. It refreshes on its own 15-minute thread, not the poller.
- `data/watchlist.json`, `alerts.json`, and `triggered.json` are live user state. Do not reset or delete them while testing; defaults live in `store.DEFAULT_WATCHLIST`.
- `.workbuddy/` is scratch research (saved Legulegu pages and daily notes); it is not imported or served.

## UI conventions

- User-facing copy and comments are Chinese.
- Red means up (`--up: #f36`) and green means down (`--down: #0c9`); keep this A-share convention.
- The dark terminal theme is driven by CSS variables at the top of `terminal.css`/`common.css`. No framework, bundler, or extra runtime dependencies.
