# -*- coding: utf-8 -*-
"""
A股 + 商品期货 本地金融终端 —— FastAPI 服务
启动: python run.py  →  浏览器打开 http://localhost:8000
"""
import threading
import time
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import poller, sources, store
app = FastAPI(title="FinTerminal", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
#  按需缓存
_cache: dict = {}
_cache_lock = threading.Lock()
def cached(key, ttl, fn):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    try:
        val = fn()
    except Exception as e:  # noqa: BLE001
        with _cache_lock:
            stale = _cache.get(key)
        if stale:
            return stale[1]
        raise HTTPException(502, f"数据源不可用: {e}")
    with _cache_lock:
        _cache[key] = (now, val)
        if len(_cache) > 400:
            for k in list(_cache.keys())[:100]:
                _cache.pop(k, None)
    return val


def _snap():
    with poller._lock:
        return poller.STATE["futures"]


#  页面

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/review")
def review_page():
    """复盘日报页"""
    return FileResponse(STATIC / "review.html")


@app.get("/futures")
def futures_page():
    """期货专题页"""
    return FileResponse(STATIC / "futures.html")


@app.get("/sectors")
def sectors_page():
    """板块行业页"""
    return FileResponse(STATIC / "sectors.html")


@app.get("/valuation")
def valuation_page():
    """申万行业估值页"""
    return FileResponse(STATIC / "valuation.html")


@app.get("/bottom")
def bottom_page():
    """底部研究页"""
    return FileResponse(STATIC / "bottom.html")


@app.get("/econ")
def econ_page():
    """经济数据页"""
    return FileResponse(STATIC / "econ.html")


@app.get("/arb")
def arb_page():
    """套利策略页"""
    return FileResponse(STATIC / "arb.html")


@app.get("/sw")
def sw_page():
    """申万指数页"""
    return FileResponse(STATIC / "sw.html")


@app.get("/news")
def news_page():
    """7×24 快讯页"""
    return FileResponse(STATIC / "news.html")


@app.get("/api/flash")
def api_flash(page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=100)):
    """新浪 7×24 快讯（分页，独立快讯页用）"""
    return cached(f"flash:{page}:{size}", 20, lambda: sources.flash_news(page, size))


#  行情/榜单/板块

@app.get("/api/market")
def api_market():
    with poller._lock:
        return {
            "indices": poller.STATE["indices"],
            "watchlist": poller.STATE["watchlist_quotes"],
            "breadth": poller.STATE["breadth"],
            "phase": poller.STATE["market_phase"],
            "status": poller.STATE["status"],
            "demo": poller.STATE["demo"],
        }


@app.get("/api/rankings")
def api_rankings(kind: str = Query("gainers")):
    with poller._lock:
        r = poller.STATE["rankings"]
    rows = r.get(kind) if kind in ("gainers", "losers", "amount", "turnover") else []
    return {"rows": rows, "updated": r.get("updated", 0)}


@app.get("/api/sectors")
def api_sectors(kind: str = Query("industry")):
    with poller._lock:
        s = poller.STATE["sectors"]
    rows = s.get(kind, [])
    return {"rows": rows, "updated": s.get("updated", 0), "source": s.get("source", "")}


@app.get("/api/news")
def api_news():
    with poller._lock:
        return {"rows": poller.STATE["news"]}


#  期货

@app.get("/api/futures")
def api_futures():
    with poller._lock:
        f = poller.STATE["futures"]
    return {"main_rows": f["main_rows"], "updated": f.get("updated", 0),
            "source": f.get("source", "")}


@app.get("/api/futures/term")
def api_futures_term(product: str = Query(...)):
    snap = _snap()
    if not snap["main_rows"]:
        raise HTTPException(503, "期货缓存尚未就绪")
    term = cached(f"term:{product}", 20, lambda: sources.futures_term(product, snap))
    if not term:
        raise HTTPException(404, f"未找到品种 {product} 的合约")
    return term


@app.get("/api/futures/kline")
def api_futures_kline(product: str = Query(...), freq: str = Query("day")):
    if freq not in ("day", "1m", "5m", "15m", "30m", "60m"):
        raise HTTPException(400, "freq 不合法")
    snap = _snap()
    key = f"futk:{product}:{freq}"
    ttl = 120 if freq == "day" else 20
    return cached(key, ttl, lambda: sources.futures_product_kline(product, snap, freq))


#  个股

@app.get("/api/stock/kline")
def api_stock_kline(symbol: str = Query(...), freq: str = Query("day")):
    if freq not in ("day", "week", "month"):
        raise HTTPException(400, "freq 不合法")

    def chain():
        try:
            return sources.kline_tencent(symbol, freq)
        except Exception:  # noqa: BLE001
            pass
        try:
            return sources.kline_em(symbol, freq)
        except Exception:  # noqa: BLE001
            pass
        if freq == "day":
            return sources.kline_sina(symbol)
        raise sources.SourceError("K线全部数据源失败")

    return cached(f"stk:{symbol}:{freq}", 90, chain)


@app.get("/api/stock/minute")
def api_stock_minute(symbol: str = Query(...)):
    def chain():
        try:
            return sources.minute_tencent(symbol)
        except Exception:  # noqa: BLE001
            return sources.minute_em(symbol)
    return cached(f"min:{symbol}", 15, chain)


@app.get("/api/stock/depth")
def api_stock_depth(symbol: str = Query(...)):
    """新浪五档明细，用于个股详情页报价条。"""
    return cached(f"depth:{symbol}", 6, lambda: sources.sina_quotes([symbol]))


@app.get("/api/search")
def api_search(q: str = Query(..., min_length=1)):
    q = q.strip()
    if re_search_code(q):
        return {"rows": re_search_code(q)}
    return cached(f"search:{q}", 300, lambda: {"rows": sources.search(q)})["rows"]


def re_search_code(q):
    """纯数字直接按代码规则映射（60x/68x→沪，00x/30x→深，43/83/87/92→北）。"""
    if not q.isdigit() or len(q) != 6:
        return None
    if q.startswith(("60", "68")):
        mkt = "sh"
    elif q.startswith(("00", "30")):
        mkt = "sz"
    elif q.startswith(("43", "83", "87", "92")):
        mkt = "bj"
    else:
        return None
    quotes = sources.tencent_quotes([mkt + q])
    if mkt + q in quotes:
        qt = quotes[mkt + q]
        return [{"symbol": mkt + q, "code": q, "market": mkt, "name": qt["name"]}]
    return None


#  自选/预警

@app.get("/api/watchlist")
def api_watchlist():
    return {"rows": store.get_watchlist()}


@app.post("/api/watchlist")
async def api_watch_add(symbol: str):
    symbol = symbol.strip().lower()
    if not symbol or len(symbol) < 8:
        raise HTTPException(400, "symbol 不合法")
    poller.refresh_quotes()
    return {"rows": store.add_watch(symbol)}


@app.delete("/api/watchlist")
async def api_watch_del(symbol: str):
    return {"rows": store.remove_watch(symbol.strip().lower())}


@app.get("/api/alerts")
def api_alerts():
    return {"rules": store.get_alerts(), "triggered": store.get_triggered()}


@app.post("/api/alerts")
async def api_alert_add(rule: dict):
    try:
        kind = rule["kind"]           # stock / fut
        symbol = rule["symbol"]       # sh600519 或 螺纹钢|SHFE
        field = rule["field"]         # price / pct
        op = rule["op"]               # >= / <=
        value = float(rule["value"])
        name = rule.get("name", "")
        if kind not in ("stock", "fut") or field not in ("price", "pct") or op not in (">=", "<="):
            raise ValueError
    except (KeyError, ValueError):
        raise HTTPException(400, "预警规则不合法")
    return store.add_alert({"kind": kind, "symbol": symbol, "field": field,
                            "op": op, "value": value, "name": name})


@app.delete("/api/alerts/{rule_id}")
async def api_alert_del(rule_id: str):
    return {"rules": store.remove_alert(rule_id)}


#  健康检查

@app.get("/api/health")
def api_health():
    with poller._lock:
        return {"status": "ok", "phase": poller.STATE["market_phase"],
                "sources": poller.STATE["status"], "demo": poller.STATE["demo"],
                "futures_rows": len(poller.STATE["futures"]["main_rows"]),
                "ts": time.strftime("%Y-%m-%d %H:%M:%S")}


@app.get("/api/error")
def api_error():
    return JSONResponse({"detail": "not found"}, status_code=404)


#  启动

#  申万行业估值

_SWVAL_STATE: dict = {"rows": [], "updated": 0, "source": "", "error": "", "chg_ok": 0, "last_date": ""}

def _swval_loop():
    """后台 15 分钟刷新一次申万行业估值（抓取约 30 个请求，不能阻塞 HTTP）。"""
    while True:
        try:
            d = sources.sw_valuation()
            d["error"] = ""
            _SWVAL_STATE.clear()
            _SWVAL_STATE.update(d)
        except Exception as e1:  # noqa: BLE001
            # 乐咕宕机时兜底：申万官网日频报表（PE/PB/股息率，无历史分位）
            try:
                d = sources.sw_valuation_fallback()
                d["error"] = "乐咕估值源不可用(" + str(e1)[:60] + ")，已切换申万官网兜底"
                _SWVAL_STATE.clear()
                _SWVAL_STATE.update(d)
            except Exception as e2:  # noqa: BLE001
                _SWVAL_STATE["error"] = str(e2)
        time.sleep(900)

@app.get("/api/sw/valuation")
def api_sw_valuation():
    return dict(_SWVAL_STATE)

#  底部研究（股债利差 / ERP）

_ERP_STATE: dict = {"indexes": {}, "rf_last": {}, "updated": 0, "source": "", "error": "", "win": 250}


def _erp_loop():
    """后台 30 分钟刷新一次股债利差/风险溢价数据（收益率与 PE 日频，更新不频繁）。"""
    while True:
        try:
            d = sources.erp_data()
            d["error"] = ""
            _ERP_STATE.clear()
            _ERP_STATE.update(d)
        except Exception as e:  # noqa: BLE001
            _ERP_STATE["error"] = str(e)
        time.sleep(1800)


@app.get("/api/bottom/erp")
def api_bottom_erp():
    return dict(_ERP_STATE)


#  经济数据页（PMI / 10Y / 汇率 / 金银比 / M1M2 / LPR / 信贷 / 两融 / PPI）
_ECON_STATE: dict = {"series": {}, "errors": {}, "updated": 0, "source": "", "error": ""}
def _econ_loop():
    """后台 30 分钟刷新一次经济数据（月度/日频，更新不频繁）。"""
    while True:
        try:
            d = sources.econ_data()
            d["error"] = ""
            _ECON_STATE.clear()
            _ECON_STATE.update(d)
        except Exception as e:  # noqa: BLE001
            _ECON_STATE["error"] = str(e)
        time.sleep(1800)
@app.get("/api/econ")
def api_econ():
    return dict(_ECON_STATE)


#  套利策略页（八组产业链价差）

_ARB_STATE: dict = {"series": {}, "errors": {}, "updated": 0, "source": "", "error": ""}


def _arb_loop():
    """后台 30 分钟刷新一次套利价差（日线数据，更新不频繁）。"""
    while True:
        try:
            d = sources.arb_data()
            d["error"] = ""
            _ARB_STATE.clear()
            _ARB_STATE.update(d)
        except Exception as e:  # noqa: BLE001
            _ARB_STATE["error"] = str(e)
        time.sleep(1800)


@app.get("/api/arb")
def api_arb():
    return dict(_ARB_STATE)


#  申万指数页（市场表征/一级行业/风格/大类风格/金创）

_SW_STATE: dict = {"data": {}, "errors": {}, "updated": 0, "source": "", "error": ""}


def _sw_loop():
    """后台 30 分钟刷新申万指数快照（日频收盘口径）。"""
    while True:
        try:
            d = sources.sw_index_data()
            d["error"] = ""
            _SW_STATE.clear()
            _SW_STATE.update(d)
        except Exception as e:  # noqa: BLE001
            _SW_STATE["error"] = str(e)
        time.sleep(1800)


@app.get("/api/sw")
def api_sw():
    return dict(_SW_STATE)


@app.get("/api/sw/trend")
def api_sw_trend(code: str = Query(...)):
    return cached(f"swt:{code}", 600, lambda: sources.sw_trend(code))


@app.on_event("startup")
def _startup():
    poller.start()
    threading.Thread(target=_sw_loop, daemon=True).start()
    threading.Thread(target=_swval_loop, daemon=True).start()
    threading.Thread(target=_erp_loop, daemon=True).start()
    threading.Thread(target=_econ_loop, daemon=True).start()
    threading.Thread(target=_arb_loop, daemon=True).start()
