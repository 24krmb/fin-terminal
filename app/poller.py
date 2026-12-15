# -*- coding: utf-8 -*-
"""
后台轮询器：常驻线程把各数据源拉进内存缓存，接口直接读缓存（毫秒级响应）。
- 交易时段感知：盘中 4-5 秒刷新，收盘后降频，省请求也稳。
- 数据源健康自检：腾讯/新浪/东财各自记录最近成功时间，前端状态栏展示当前链路。
- 预警引擎：每次行情刷新后评估规则，触发写入 triggered.json（带 5 分钟冷却）。
"""
import threading
import time
from datetime import datetime

from . import sources, store

STATE = {
    "indices": {},
    "watchlist_quotes": {},
    "watchlist_codes": [],
    "futures": {"main_rows": [], "updated": 0, "source": ""},
    "rankings": {"gainers": [], "losers": [], "amount": [], "turnover": [], "updated": 0},
    "sectors": {"industry": [], "concept": [], "updated": 0, "source": ""},
    "breadth": None,
    "news": [],
    "status": {},
    "market_phase": {},
    "demo": False,
}
_lock = threading.RLock()
_stop = threading.Event()


def _mark(source, ok, err=""):
    with _lock:
        STATE["status"][source] = {
            "ok": bool(ok), "err": str(err)[:80],
            "ts": time.strftime("%H:%M:%S"),
        }


def _get_status(source):
    with _lock:
        return STATE["status"].get(source)


# ---------------------------------------------------------------- 交易时段

def market_phase():
    now = datetime.now()
    t = now.hour * 100 + now.minute
    weekday = now.weekday() < 5
    if not weekday:
        stock = "休市"
    elif 915 <= t < 930:
        stock = "集合竞价"
    elif 930 <= t < 1130 or 1300 <= t < 1457:
        stock = "盘中"
    elif 1130 <= t < 1300:
        stock = "午间休市"
    elif 1457 <= t < 1500:
        stock = "收盘竞价"
    elif t >= 1500 or t < 915:
        stock = "已收盘"
    else:
        stock = "盘中"
    if weekday and (2100 <= t or t < 230):
        fut = "夜盘"
    elif weekday and 900 <= t < 1015 or weekday and 1030 <= t < 1130 or weekday and 1330 <= t < 1500:
        fut = "盘中"
    elif weekday and 1015 <= t < 1030:
        fut = "小节休息"
    elif weekday and 1130 <= t < 1330:
        fut = "午间休市"
    else:
        fut = "已收盘"
    return {"stock": stock, "futures": fut, "time": now.strftime("%H:%M:%S"),
            "date": now.strftime("%Y-%m-%d %A")}


def _session_active():
    ph = market_phase()
    return ph["stock"] in ("盘中", "集合竞价", "收盘竞价") or ph["futures"] in ("盘中", "夜盘")


# ---------------------------------------------------------------- 各项刷新

def refresh_quotes():
    codes_idx = ["sh000001", "sz399001", "sz399006", "sh000688",
                 "sh000300", "sh000905", "sh000852"]
    wl = store.get_watchlist()
    codes = codes_idx + wl
    try:
        quotes = sources.tencent_quotes(codes)
        if quotes:
            with _lock:
                STATE["indices"] = {c: quotes[c] for c in codes_idx if c in quotes}
                STATE["watchlist_quotes"] = {c: quotes[c] for c in wl if c in quotes}
                STATE["watchlist_codes"] = wl
                STATE["demo"] = False
            _mark("tencent", True)
        else:
            raise sources.SourceError("腾讯快照为空")
    except Exception as e:  # noqa: BLE001
        _mark("tencent", False, e)
        try:
            allq = sources.sina_quotes(codes)
            if allq:
                with _lock:
                    idx = {}
                    for c in codes_idx:
                        q = allq.get(c)
                        if q:
                            prev = q["prev_close"] or 1
                            idx[c] = {"code": c[2:], "market": c[:2], "name": q["name"],
                                      "price": q["price"], "prev_close": q["prev_close"],
                                      "open": q["open"], "high": q["high"], "low": q["low"],
                                      "volume": q["volume"], "amount": q["amount"],
                                      "change": round(q["price"] - prev, 2),
                                      "pct": round((q["price"] / prev - 1) * 100, 2),
                                      "time": q["date"] + q["time"]}
                    STATE["indices"] = idx
                    wlq = {}
                    for c in wl:
                        q = allq.get(c)
                        if q:
                            prev = q["prev_close"] or 1
                            wlq[c] = {"code": c[2:], "market": c[:2], "name": q["name"],
                                      "price": q["price"], "prev_close": q["prev_close"],
                                      "open": q["open"], "high": q["high"], "low": q["low"],
                                      "volume": q["volume"], "amount": q["amount"],
                                      "change": round(q["price"] - prev, 2),
                                      "pct": round((q["price"] / prev - 1) * 100, 2),
                                      "time": q["date"] + q["time"]}
                    STATE["watchlist_quotes"] = wlq
                    STATE["watchlist_codes"] = wl
                _mark("sina", True)
            else:
                raise sources.SourceError("新浪快照为空")
        except Exception as e2:  # noqa: BLE001
            _mark("sina", False, e2)
            with _lock:
                if not STATE["indices"]:
                    STATE["indices"] = sources.demo_indices()
                    STATE["watchlist_quotes"] = sources.demo_indices()
                    STATE["watchlist_codes"] = wl
                    STATE["demo"] = True


def refresh_futures():
    try:
        snap = sources.futures_snapshot()
        if snap["main_rows"]:
            with _lock:
                STATE["futures"] = snap
            _mark("futsseapi", True)
            return
        raise sources.SourceError("期货主连为空")
    except Exception as e:  # noqa: BLE001
        _mark("futsseapi", False, e)
        with _lock:
            if not STATE["futures"]["main_rows"]:
                STATE["futures"] = sources.demo_futures()


def refresh_rankings():
    out = {}
    for kind in ("gainers", "losers", "amount", "turnover"):
        try:
            out[kind] = sources.sina_rank(kind, 60)
            _mark("sina-rank", True)
        except Exception as e:  # noqa: BLE001
            _mark("sina-rank", False, e)
            out[kind] = []
    if any(out.values()):
        out["updated"] = time.time()
        with _lock:
            STATE["rankings"] = out


def refresh_sectors():
    src = "eastmoney"
    got = {"industry": [], "concept": []}
    for kind in ("industry", "concept"):
        try:
            got[kind] = sources.em_boards(kind)
        except Exception:  # noqa: BLE001
            try:
                got[kind] = sources.sina_boards(kind)
                src = "sina"
            except Exception as e2:  # noqa: BLE001
                _mark("sectors", False, e2)
                got[kind] = []
    if got["industry"] or got["concept"]:
        got["updated"] = time.time()
        got["source"] = src
        with _lock:
            STATE["sectors"] = got
        _mark("sectors", True)


def refresh_breadth():
    src_key = "em-breadth"
    try:
        b = sources.em_breadth()               # 东财（含平盘家数）
        b["source"] = "eastmoney"
    except Exception:
        try:
            b = sources.legulegu_breadth()     # 乐咕兜底（无平盘，含涨停/跌停）
            src_key = "lgl-breadth"
        except Exception as e2:
            _mark(src_key, False, e2)
            with _lock:
                if STATE["breadth"] and time.time() - STATE["breadth"].get("ts", 0) > 600:
                    STATE["breadth"] = None
            return
        _mark(src_key, True)
        with _lock:
            STATE["breadth"] = {**b, "ts": time.time()}
        return
    _mark(src_key, True)
    with _lock:
        STATE["breadth"] = {**b, "ts": time.time()}


def refresh_news():
    try:
        items = sources.sina_news(60)
        if items:
            with _lock:
                STATE["news"] = items
            _mark("news", True)
    except Exception as e:  # noqa: BLE001
        _mark("news", False, e)


# ---------------------------------------------------------------- 预警引擎

_ALERT_COOLDOWN = 300


def check_alerts():
    with _lock:
        fut_rows = {r["product_name"] + "|" + r["exchange"]: r for r in STATE["futures"]["main_rows"]}
        stock_quotes = dict(STATE["watchlist_quotes"])
    now = time.strftime("%H:%M:%S")
    today = time.strftime("%Y-%m-%d ")
    for a in store.get_alerts():
        try:
            value = None
            if a["kind"] == "stock":
                q = stock_quotes.get(a["symbol"])
                if not q:
                    continue
                value = q["price"] if a["field"] == "price" else q["pct"]
            else:
                r = fut_rows.get(a["symbol"])
                if not r:
                    continue
                value = r["price"] if a["field"] == "price" else r["pct"]
            if value is None:
                continue
            hit = (a["op"] == ">=" and value >= a["value"]) or (a["op"] == "<=" and value <= a["value"])
            if not hit:
                continue
            last_ts = a.get("last_ts") or 0
            if time.time() - last_ts < _ALERT_COOLDOWN:
                continue
            store.mark_triggered(a["id"], now)
            a["last_ts"] = time.time()
            store.push_triggered({
                "ts": now, "symbol": a["symbol"], "name": a.get("name", ""),
                "msg": f"{a.get('name') or a['symbol']} {'现价' if a['field'] == 'price' else '涨跌幅'} {a['op']} {a['value']}，现值 {value}",
            })
        except (KeyError, TypeError, ValueError):
            continue


# ---------------------------------------------------------------- 主循环

def _loop():
    t_q = t_f = t_r = t_s = t_n = t_b = 0.0
    while not _stop.is_set():
        active = _session_active()
        now = time.time()
        try:
            if now - t_q >= (4 if active else 60):
                refresh_quotes()
                check_alerts()
                t_q = time.time()
            if now - t_f >= (5 if active else 90):
                refresh_futures()
                check_alerts()
                t_f = time.time()
            if now - t_r >= 25:
                refresh_rankings()
                t_r = time.time()
            if now - t_s >= 45:
                refresh_sectors()
                t_s = time.time()
            if now - t_n >= 60:
                refresh_news()
                t_n = time.time()
            if now - t_b >= 40:
                refresh_breadth()
                t_b = time.time()
        except Exception:  # noqa: BLE001
            pass
        with _lock:
            STATE["market_phase"] = market_phase()
        _stop.wait(1.0)


def start():
    th = threading.Thread(target=_loop, name="market-poller", daemon=True)
    th.start()
    return th
