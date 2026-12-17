# -*- coding: utf-8 -*-
"""
金融终端多源数据层
==================
数据源优先级(自动降级，全部免费公开接口，无需注册 token)：
  A股/指数快照 : 腾讯 qt.gtimg.cn  ←  新浪 hq.sinajs.cn  ←  演示数据
  排行榜       : 新浪 Market_Center(含北交所)
  板块(行业/概念): 东财 push2 clist(若可达) ← 新浪 newSinaHy/newFLJK
  涨跌家数     : 东财 push2 ulist f104/f105/f106(不可达时返回 None，前端显示 -)
  期货全景     : 东财 futsseapi(六大交易所，主连/具体合约/持仓量)
  个股K线      : 腾讯 fqkline(日/周/月，前复权) ← 东财 push2his ← 新浪(不复权)
  分时         : 腾讯 minute/query ← 东财 trends2
  期货K线      : 新浪 InnerFuturesNewService(日K/分钟)
  资讯         : 新浪 7x24 全球直播
  搜索         : 腾讯 smartbox
"""
import json
import re
import threading
import time
from datetime import datetime
import requests
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/159.0.8154 Safari/537.36")
_COMMON_HEADERS = {"User-Agent": _UA, "Accept": "*/*", "Connection": "keep-alive"}
_session_local = threading.local()
def _session():
    if not hasattr(_session_local, "s"):
        s = requests.Session()
        s.headers.update(_COMMON_HEADERS)
        s.trust_env = False      # 行情源均为国内接口：忽略系统/环境代理，避免 VPN 干扰
        _session_local.s = s
    return _session_local.s
class SourceError(Exception):
    pass
def _get(url, *, headers=None, retries=2, timeout=8, params=None):
    last = None
    for i in range(max(1, retries)):
        try:
            r = _session().get(url, headers=headers, timeout=timeout, params=params)
            if r.status_code == 200:
                return r
            last = SourceError(f"HTTP {r.status_code} {url[:80]}")
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(0.25 * (i + 1))
    raise last if last else SourceError(url)
#  腾讯快照
def _tx_parse(item: str):
    p = item.split("~")
    if len(p) < 36 or not p[3]:
        return None
    try:
        amount = 0.0
        if "/" in p[35]:
            seg = p[35].split("/")
            if len(seg) >= 3:
                amount = float(seg[2])
        return {
            "code": p[2], "market": ("sh" if item.startswith("v_sh") else "sz" if item.startswith("v_sz") else "bj"),
            "name": p[1],
            "price": float(p[3] or 0), "prev_close": float(p[4] or 0), "open": float(p[5] or 0),
            "volume": float(p[6] or 0),                     # 手
            "amount": amount,                               # 元
            "change": float(p[31] or 0), "pct": float(p[32] or 0),
            "high": float(p[33] or 0), "low": float(p[34] or 0),
            "turnover": float(p[38]) if p[38] not in ("", None) else None,
            "pe": float(p[39]) if p[39] not in ("", None) else None,
            "float_mv": float(p[44]) if len(p) > 44 and p[44] else None,   # 亿
            "total_mv": float(p[45]) if len(p) > 45 and p[45] else None,   # 亿
            "time": p[30] if len(p) > 30 else "",
        }
    except (ValueError, IndexError):
        return None


def tencent_quotes(codes):
    """批量实时快照，codes 形如 ['sh600519', 'sz399001']；单次最多 60 个自动分批。"""
    out = {}
    for i in range(0, len(codes), 60):
        batch = codes[i:i + 60]
        url = "https://qt.gtimg.cn/q=" + ",".join(batch)
        r = _get(url, retries=2, timeout=6)
        text = r.content.decode("gbk", "ignore")
        for m in re.finditer(r'v_(\w+)="([^"]*)"', text):
            item = _tx_parse(m.group(2))
            if item:
                out[m.group(1)] = item
    return out


def sina_quotes(codes):
    """新浪快照(含五档)，codes 形如 ['sh600519']。"""
    out = {}
    for i in range(0, len(codes), 50):
        batch = codes[i:i + 50]
        r = _get("https://hq.sinajs.cn/list=" + ",".join(batch),
                 headers={"Referer": "https://finance.sina.com.cn"}, retries=2, timeout=6)
        text = r.content.decode("gbk", "ignore")
        for m in re.finditer(r'hq_str_(\w+)="([^"]*)"', text):
            parts = m.group(2).split(",")
            if len(parts) < 32 or not parts[0]:
                continue
            try:
                out[m.group(1)] = {
                    "code": m.group(1)[2:], "name": parts[0],
                    "open": float(parts[1] or 0), "prev_close": float(parts[2] or 0),
                    "price": float(parts[3] or 0), "high": float(parts[4] or 0),
                    "low": float(parts[5] or 0),
                    "volume": float(parts[8] or 0) / 100.0,        # 股 -> 手
                    "amount": float(parts[9] or 0),
                    "date": parts[30], "time": parts[31],
                    "bids": [[parts[i], parts[i + 1]] for i in range(11, 20, 2)],
                    "asks": [[parts[i], parts[i + 1]] for i in range(21, 30, 2)],
                }
            except (ValueError, IndexError):
                continue
    return out


#  排行榜

_SINA_RANK_URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                  "Market_Center.getHQNodeData")

def sina_rank(kind: str, num: int = 60):
    """kind: gainers 涨幅榜 / losers 跌幅榜 / amount 成交额榜 / turnover 换手率榜"""
    sort = {"gainers": "changepercent", "losers": "changepercent",
            "amount": "amount", "turnover": "turnoverratio"}[kind]
    asc = 1 if kind == "losers" else 0
    r = _get(f"{_SINA_RANK_URL}?node=hs_a&sort={sort}&asc={asc}&num={num}&page=1", timeout=10)
    rows = json.loads(r.text)
    out = []
    for s in rows:
        try:
            sym = s["symbol"]                       # sh600519 / sz300278 / bj920992
            out.append({
                "code": sym[2:], "market": sym[:2], "symbol": sym, "name": s["name"],
                "price": float(s["trade"] or 0), "pct": float(s["changepercent"] or 0),
                "change": float(s["pricechange"] or 0),
                "volume": float(s["volume"] or 0) / 100.0,
                "amount": float(s["amount"] or 0),
                "turnover": float(s["turnoverratio"] or 0),
                "pe": s.get("per"), "pb": s.get("pb"),
            })
        except (ValueError, KeyError, TypeError):
            continue
    return out


#  板块

def sina_boards(kind: str):
    """kind: industry 行业 / concept 概念。板块涨跌幅取第 5 字段(新浪口径)。"""
    if kind == "industry":
        r = _get("https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php", timeout=8)
        body = r.content.decode("gbk", "ignore")
        m = re.search(r"\{.*\}", body, re.S)
    else:
        r = _get("https://vip.stock.finance.sina.com.cn/q/view/newFLJK.php?param=class", timeout=8)
        body = r.content.decode("gbk", "ignore")
        m = re.search(r"\{.*\}", body, re.S)
    if not m:
        raise SourceError("板块数据格式异常")
    data = json.loads(m.group(0))
    out = []
    for _, v in data.items():
        f = v.split(",")
        if len(f) < 13:
            continue
        try:
            out.append({
                "name": f[1], "count": int(f[2] or 0),
                "pct": float(f[5] or 0), "amount": float(f[6] or 0),
                "leader_name": f[12], "leader_code": f[8], "leader_pct": float(f[9] or 0),
                "kind": kind,
            })
        except (ValueError, IndexError):
            continue
    return out


def em_boards(kind: str):
    """东财板块(数据更全：主力净流入/板块涨跌家数)。可达性差时抛异常自动降级。"""
    fs = "m:90+t:2+f:!50" if kind == "industry" else "m:90+t:3+f:!50"
    url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=120&po=1&np=1"
           f"&fltt=2&invt=2&fid=f3&fs={fs}"
           "&fields=f3,f6,f12,f14,f62,f104,f105,f128,f136")
    r = _get(url, headers={"Referer": "https://quote.eastmoney.com/"}, retries=3, timeout=8)
    diff = (r.json().get("data") or {}).get("diff") or []
    out = []
    for d in diff:
        try:
            out.append({
                "name": d["f14"], "pct": float(d["f3"]),
                "amount": float(d.get("f6") or 0),
                "net_inflow": float(d.get("f62") or 0),
                "up": d.get("f104"), "down": d.get("f105"),
                "leader_name": (d.get("f128") or "").split("-")[0] if d.get("f128") else "",
                "leader_pct": d.get("f136"), "kind": kind,
            })
        except (ValueError, TypeError, KeyError):
            continue
    if not out:
        raise SourceError("东财板块为空")
    return out


def em_breadth():
    """东财涨跌家数(沪深+北证)。失败抛异常。"""
    url = ("https://push2.eastmoney.com/api/qt/ulist.np/get?secids=1.000001,0.399001,0.899050"
           "&fields=f12,f14,f104,f105,f106")
    r = _get(url, headers={"Referer": "https://quote.eastmoney.com/"}, retries=2, timeout=8)
    diff = (r.json().get("data") or {}).get("diff") or []
    up = down = flat = 0
    for d in diff:
        up += int(d.get("f104") or 0)
        down += int(d.get("f105") or 0)
        flat += int(d.get("f106") or 0)
    return {"up": up, "down": down, "flat": flat}


def legulegu_breadth():
    """乐咕乐股涨跌家数(东财被限流时的兜底)。解析市场活跃度页 meta 数据。"""
    r = _get("https://legulegu.com/stockdata/market-activity",
             headers={"Referer": "https://legulegu.com/"}, retries=2, timeout=10)
    m = re.search(r"(\d+)家涨停[，,](\d+)家跌停[，,](\d+)家上涨[，,](\d+)家下跌", r.text)
    if not m:
        raise SourceError("乐咕涨跌家数解析失败")
    return {"up": int(m.group(3)), "down": int(m.group(4)), "flat": None,
            "limit_up": int(m.group(1)), "limit_down": int(m.group(2)),
            "source": "legulegu"}


#  期货

EXCHANGES = [("SHFE", "上期所"), ("DCE", "大商所"), ("CZCE", "郑商所"),
             ("INE", "能源中心"), ("GFEX", "广期所"), ("CFFEX", "中金所")]


def fut_exchange(ex):
    # 注意：field 参数为空会导致所有字段被过滤成空对象，因此不传 field
    r = _get(f"https://futsseapi.eastmoney.com/list/{ex}?orderBy=vol&sort=desc"
             f"&pageSize=600&pageIndex=0", timeout=10, retries=2)
    d = r.json()
    return d.get("list") or []


def _f(x, default=0.0):
    try:
        v = float(x)
        return v
    except (TypeError, ValueError):
        return default


def _is_main(name: str) -> bool:
    return ("主连" in name) and ("次" not in name) and ("当" not in name) and ("下" not in name)


def futures_snapshot():
    """全市场期货快照：主连行 + 按品种归组的全部合约(期限结构用)。"""
    main_rows, by_product, raw = [], {}, {}
    for ex, ex_cn in EXCHANGES:
        try:
            items = fut_exchange(ex)
        except Exception:  # noqa: BLE001
            continue
        raw[ex] = items
        for it in items:
            dm, name = str(it.get("dm") or ""), str(it.get("name") or "")
            p = _f(it.get("p"))
            if not dm or not name or p <= 0:
                continue
            row = {
                "code": dm, "name": name, "exchange": ex, "exchange_cn": ex_cn,
                "price": p, "prev_settle": _f(it.get("zjsj")),
                "change": _f(it.get("zde")), "pct": _f(it.get("zdf")),
                "open": _f(it.get("o")), "high": _f(it.get("h")),
                "low": _f(it.get("l")),
                "volume": _f(it.get("vol")), "amount": _f(it.get("cje")),
                "open_interest": _f(it.get("ccl")),
                "oi_change": _f(it.get("cclbh")),
                "time": str(it.get("jysj") or ""),
            }
            # 主连行(用于全景表)
            if _is_main(name):
                # futsseapi 主连代码 = 品种代码 + 单个尾缀 m/M（im/agm/IMM）；
                # 不能用 rstrip —— 否则 IMM(中证1000) 会被剥成 I，与铁矿石 i 撞车
                prod_code = dm[:-1] if dm[-1] in "mM" and len(dm) > 1 else dm
                prod_name = name.replace("主连", "")
                row = dict(row, product=prod_code, product_name=prod_name)
                main_rows.append(row)
            # 具体月份合约(期限结构)
            m = re.match(r"^([a-zA-Z]+)(\d+)$", dm)
            if m and _digits_ok(ex, m.group(2)):
                prod = m.group(1)
                by_product.setdefault((ex, prod), []).append(row)
    main_rows.sort(key=lambda x: -x["volume"])
    return {"main_rows": main_rows, "by_product": by_product, "updated": time.time(),
            "source": "eastmoney-futsse"}


def _digits_ok(ex, digits):
    if ex == "CZCE":
        return len(digits) == 3
    return len(digits) in (4,)


def _find_prod_key(snap, product: str):
    """按品种代码找 by_product 的 key：先精确匹配，再大小写不敏感兜底。"""
    for k in snap["by_product"]:
        if k[1] == product:
            return k
    for k in snap["by_product"]:
        if k[1].lower() == product.lower():
            return k
    return None


def futures_term(product: str, snap):
    key = _find_prod_key(snap, product)
    if not key:
        return None
    rows = [r for r in snap["by_product"][key] if r["price"] > 0]
    rows.sort(key=lambda r: int(re.sub(r"\D", "", r["code"])))
    main_vol = max((r["volume"] for r in rows), default=0)
    out = []
    for r in rows:
        m = re.sub(r"\D", "", r["code"])
        if key[0] == "CZCE" and len(m) == 3:
            m = "2" + m          # 郑商所 3 位月份 703 → 2703
        out.append({
            "month": m, "code": r["code"], "price": r["price"], "pct": r["pct"],
            "volume": r["volume"], "open_interest": r["open_interest"],
            "is_main": r["volume"] >= main_vol and main_vol > 0,
        })
    prod_name = rows[0]["name"] if rows else product
    prod_name = re.sub(r"\d+$", "", prod_name)
    return {"product": product, "exchange": key[0], "exchange_cn": key[1],
            "product_name": prod_name, "contracts": out, "updated": snap["updated"]}


_SINA_FUT_K = "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20t=/InnerFuturesNewService."

def futures_kline(code: str, freq: str = "day"):
    """期货 K 线，code 形如 agm(主连)/AG2702(具体)。freq: day|1m|5m|15m|30m|60m"""
    if freq == "day":
        url = f"{_SINA_FUT_K}getDailyKLine?symbol={code.upper()}"
    else:
        url = f"{_SINA_FUT_K}getFewMinLine?symbol={code.upper()}&type={freq}"
    r = _get(url, headers={"Referer": "https://finance.sina.com.cn"}, retries=2, timeout=10)
    m = re.search(r"(\[.*\])", r.content.decode("utf-8", "ignore"), re.S)
    if not m:
        raise SourceError("期货K线为空")
    rows = json.loads(m.group(1))
    out = []
    for x in rows:
        try:
            if "d" in x:      # 日K {d,o,h,l,c,v,p...}
                out.append({"t": x["d"], "open": float(x["o"]), "high": float(x["h"]),
                            "low": float(x["l"]), "close": float(x["c"]), "vol": float(x.get("v") or 0)})
            else:             # 分钟 {d=日期时间,o,h,l,c,v}
                out.append({"t": x["d"], "open": float(x["o"]), "high": float(x["h"]),
                            "low": float(x["l"]), "close": float(x["c"]), "vol": float(x.get("v") or 0)})
        except (KeyError, ValueError):
            continue
    return out


def futures_product_kline(product: str, snap, freq="day"):
    """按品种代码取主力连续 K 线(agm -> AG0)。"""
    key = _find_prod_key(snap, product)
    if key:
        return futures_kline(key[1].upper() + "0", freq)
    return futures_kline(product.upper() + "0", freq)


#  个股K线/分时

def kline_tencent(symbol: str, freq: str, count: int = 160):
    """腾讯 K 线(前复权)。freq: day|week|month。symbol: sh600519"""
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},{freq},,,{count},qfq"
    r = _get(url, headers={"Referer": "https://gu.qq.com/"}, retries=2, timeout=10)
    d = r.json().get("data", {}).get(symbol, {})
    rows = d.get(f"qfq{freq}") or d.get(freq) or []
    out = []
    for x in rows:
        try:
            out.append({"t": x[0], "open": float(x[1]), "close": float(x[2]),
                        "high": float(x[3]), "low": float(x[4]), "vol": float(x[5])})
        except (ValueError, IndexError, TypeError):
            continue
    return out


def kline_em(symbol: str, freq: str, count: int = 160):
    """东财 K 线。symbol: sh600519"""
    secid = ("1." + symbol[2:]) if symbol.startswith("sh") else ("0." + symbol[2:])
    klt = {"day": 101, "week": 102, "month": 103}[freq]
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?"
           f"secid={secid}&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56&"
           f"klt={klt}&fqt=1&lmt={count}&end=20500101")
    r = _get(url, headers={"Referer": "https://quote.eastmoney.com/"}, retries=2, timeout=10)
    kl = ((r.json().get("data") or {}).get("klines")) or []
    out = []
    for x in kl:
        f = x.split(",")
        try:
            out.append({"t": f[0], "open": float(f[1]), "close": float(f[2]),
                        "high": float(f[3]), "low": float(f[4]), "vol": float(f[5])})
        except (ValueError, IndexError):
            continue
    return out


def kline_sina(symbol: str, count: int = 200):
    """新浪日K(不复权)，兜底。"""
    url = ("https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20t=/CN_MarketDataService.getKLineData?"
           f"symbol={symbol}&scale=240&ma=no&datalen={count}")
    r = _get(url, retries=2, timeout=10)
    m = re.search(r"(\[.*\])", r.text, re.S)
    if not m:
        raise SourceError("新浪K线为空")
    rows = json.loads(m.group(1))
    return [{"t": x["day"], "open": float(x["open"]), "close": float(x["close"]),
             "high": float(x["high"]), "low": float(x["low"]), "vol": float(x["volume"])}
            for x in rows if x.get("day")]


def minute_tencent(symbol: str):
    """腾讯分时。symbol: sh600519。返回 {points:[{t,price,vol,amount}], prev_close, name}"""
    r = _get(f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={symbol}", retries=2, timeout=10)
    node = (r.json().get("data") or {}).get(symbol) or {}
    dat = (node.get("data") or {}).get("data") or []
    qt = node.get("qt", {}).get(symbol)
    fields = None
    if isinstance(qt, list) and qt:
        fields = qt                       # 腾讯已拆分好的字段列表
    elif isinstance(qt, str) and "~" in qt:
        fields = qt.split("~")
    prev_close, name = 0.0, symbol
    if fields and len(fields) > 6:
        try:
            prev_close = float(fields[4] or 0)
        except (ValueError, TypeError):
            prev_close = 0.0
        name = str(fields[1])
    points = []
    for line in dat:
        f = line.split(" ")
        if len(f) < 4:
            continue
        try:
            points.append({"t": f[0], "price": float(f[1]), "vol": float(f[2]), "amount": float(f[3])})
        except ValueError:
            continue
    if not points:
        raise SourceError("分时为空")
    return {"points": points, "prev_close": prev_close, "name": name}


def minute_em(symbol: str):
    """东财分时兜底。"""
    secid = ("1." + symbol[2:]) if symbol.startswith("sh") else ("0." + symbol[2:])
    url = ("https://push2his.eastmoney.com/api/qt/stock/trends2/get?"
           f"secid={secid}&fields1=f1,f2,f3&fields2=f51,f53,f56,f58&iscr=0&ndays=1")
    r = _get(url, headers={"Referer": "https://quote.eastmoney.com/"}, retries=2, timeout=10)
    d = r.json().get("data") or {}
    points = []
    for line in d.get("trends") or []:
        f = line.split(",")
        if len(f) < 4:
            continue
        try:
            points.append({"t": f[0][-5:], "price": float(f[1]), "vol": float(f[2]), "amount": 0.0})
        except ValueError:
            continue
    if not points:
        raise SourceError("东财分时为空")
    return {"points": points, "prev_close": float(d.get("preClose") or 0),
            "name": d.get("name") or symbol}


#  资讯

def sina_news(limit: int = 50):
    r = _get(f"https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size={limit}"
             "&zhibo_id=152&tag_id=0", retries=2, timeout=10)
    items = (((r.json().get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or []
    out = []
    for it in items:
        text = re.sub(r"<[^>]+>", "", it.get("rich_text") or "").strip()
        if not text:
            continue
        out.append({"id": it.get("id"), "time": it.get("create_time", "")[-8:][:5],
                    "text": text, "ts": it.get("create_time", "")})
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out


def flash_news(page: int = 1, size: int = 50):
    """新浪 7×24 全球直播（分页版，供独立快讯页）：标签/焦点标记/相关个股/原文链接。"""
    r = _get(f"https://zhibo.sina.com.cn/api/zhibo/feed?page={max(1, page)}&page_size={size}"
             "&zhibo_id=152&tag_id=0", retries=2, timeout=10)
    feed = ((r.json().get("result") or {}).get("data") or {}).get("feed") or {}
    items = feed.get("list") or []
    out = []
    for it in items:
        text = re.sub(r"<[^>]+>", "", it.get("rich_text") or "").strip()
        if not text:
            continue
        tags = [t.get("name", "") for t in (it.get("tag") or []) if t.get("name")]
        stocks, url = [], ""
        try:
            ext = json.loads(it.get("ext") or "{}")
            url = ext.get("docurl") or ""
            for s in ext.get("stocks") or []:
                key, sym = s.get("key", ""), s.get("symbol", "")
                if key and sym:
                    stocks.append({"key": key, "symbol": sym, "market": s.get("market", "")})
        except Exception:  # noqa: BLE001
            pass
        out.append({"id": it.get("id"), "time": (it.get("create_time") or "")[-8:][:5],
                    "text": text, "tags": tags, "focus": "焦点" in tags,
                    "stocks": stocks[:6], "url": url,
                    "ts": it.get("create_time", "")})
    out.sort(key=lambda x: x["ts"], reverse=True)
    pi = feed.get("page_info") or {}
    return {"rows": out, "page": page, "total_page": pi.get("totalPage") or 1,
            "total_num": pi.get("totalNum") or 0,
            "source": "新浪 7×24 全球直播（zhibo.sina.com.cn）"}


#  搜索

def search(query: str):
    r = _get(f"https://proxy.finance.qq.com/ifzqgtimg/appstock/smartbox/search/get?q={query}",
             retries=1, timeout=8)
    stocks = ((r.json().get("data") or {}).get("stock")) or []
    out = []
    for s in stocks[:8]:
        mkt, code, name = s[0], s[1], s[2]
        if mkt not in ("sh", "sz", "bj"):
            continue
        out.append({"symbol": mkt + code, "code": code, "market": mkt, "name": name})
    return out


#  演示数据

_DEMO_BASE = {
    "sz399006": ("创业板指", 2348.5), "sh000300": ("沪深300", 4236.7), "sh000905": ("中证500", 6058.3),"sh000852": ("中证1000", 6180.9),
    "sz300750": ("宁德时代", 268.5),"sz300308": ("中际旭创", 158.7), "sz002594": ("比亚迪", 352.1),
    "sh601899": ("紫金矿业", 21.5), "sh600036": ("招商银行", 43.6),
    "sh601318": ("中国平安", 58.9), "sz000858": ("五粮液", 132.4),
    "sz002475": ("立讯精密", 42.8), "sz300059": ("东方财富", 24.6),
    "sh600900": ("长江电力", 30.2), "sh601127": ("赛力斯", 45.4),
}
_FUT_DEMO = [
    ("SHFE", "上期所", "螺纹钢", "rbm", 2937.0), ("SHFE", "上期所", "沪银", "agm", 10059.0),
    ("SHFE", "上期所", "沪铜", "cums", 78500.0), ("SHFE", "上期所", "沪金", "aum", 615.6),
    ("DCE", "大商所", "铁矿石", "im", 812.5), ("DCE", "大商所", "豆粕", "mm", 2968.0),
    ("DCE", "大商所", "棕榈油", "pm", 9020.0), ("CZCE", "郑商所", "甲醇", "MA", 2970.0),
    ("CZCE", "郑商所", "纯碱", "SA", 968.0), ("CZCE", "郑商所", "白糖", "SR", 5620.0),
    ("INE", "能源中心", "原油", "SC", 541.9), ("GFEX", "广期所", "碳酸锂", "LC", 81780.0),
    ("CFFEX", "中金所", "沪深300股指", "IF", 3903.2), ("CFFEX", "中金所", "中证1000股指", "IM", 6158.4),
]


def demo_indices():
    out = {}
    for code, (name, base) in _DEMO_BASE.items():
        if code[2] == "0" and code[2:6].startswith("00"):
            pass
        pct = round(((hash(code + str(int(time.time() // 30))) % 200) - 100) / 100.0, 2)
        price = round(base * (1 + pct / 100.0), 2)
        out[code] = {"code": code[2:], "market": code[:2], "name": name, "price": price,
                     "pct": pct, "change": round(price - base, 2), "amount": base * 1e6,
                     "demo": True, "time": datetime.now().strftime("%Y%m%d%H%M%S")}
    return out


def demo_futures():
    rows = []
    for ex, ex_cn, name, code, base in _FUT_DEMO:
        pct = round(((hash(code + str(int(time.time() // 30))) % 160) - 80) / 100.0, 2)
        price = round(base * (1 + pct / 100.0), 2)
        rows.append({"code": code.lower() if ex != "CZCE" else code, "name": name + "主连",
                     "exchange": ex, "exchange_cn": ex_cn, "product": code.lower()[:2] if ex != "CZCE" else code[:2],
                     "product_name": name, "price": price, "prev_settle": base,
                     "change": round(price - base, 2), "pct": pct,
                     "open": price, "high": round(price * 1.01, 2), "low": round(price * 0.99, 2),
                     "volume": 123456.0, "amount": 1e9, "open_interest": 654321.0,
                     "oi_change": 1234.0, "time": "090000", "demo": True})
    return {"main_rows": rows, "by_product": {}, "updated": time.time(), "source": "demo"}


# ------------------------------------------------------------- 申万行业估值

_LGL_OVERVIEW = "https://legulegu.com/stockdata/sw-industry-overview"
_SWS_TREND = ("https://www.swsresearch.com/institute-sw/api/index_publish/trend/"
              "?swindexcode={code}&period=DAY&count=500")
_VAL_PAIR_RE = re.compile(
    r'<span class="value">([\d.]+)</span>\s*'
    r'<span class="quantile ([a-zA-Z]+Quantile)"[^>]*>([\d.]+)%<')
_VAL_LABELS = {"peQuantile": "pe", "peTtmQuantile": "pe_ttm",
               "pbQuantile": "pb", "gxlQuantile": "gxl"}


def _sw_trend_change(code: str):
    """申万官网日K → 近一月/近一年涨跌幅(%)。SSL 链偶发异常，verify=False + 重试。"""
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    last = None
    for i in range(3):
        try:
            r = _session().get(_SWS_TREND.format(code=code), timeout=20, verify=False,
                               headers={"Referer": "https://www.swsresearch.com/"})
            if r.status_code != 200:
                last = SourceError(f"HTTP {r.status_code}")
            else:
                data = r.json().get("data") or []
                closes = [float(x["closeindex"]) for x in data if x.get("closeindex")]
                if len(closes) < 25:
                    last = SourceError("trend 数据不足")
                else:
                    last_c = closes[-1]
                    c_1m = closes[max(0, len(closes) - 22)]
                    c_1y = closes[max(0, len(closes) - 246)]
                    return {"chg_1m": round((last_c / c_1m - 1) * 100, 2),
                            "chg_1y": round((last_c / c_1y - 1) * 100, 2),
                            "last_date": data[-1].get("bargaindate", "")}
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(0.4 * (i + 1))
    return None


def sw_valuation():
    """申万一级行业估值：乐咕页卡(PE/PE-TTM/PB/股息率 + 历史分位) + 申万官网行情算区间涨幅。"""
    r = _get(_LGL_OVERVIEW, timeout=20, retries=2)
    html = r.text
    ids = [(m.group(1), m.start()) for m in re.finditer(r'id="(\d{6})\.SI"', html)]
    rows = []
    for k, (code, pos) in enumerate(ids):
        seg = html[pos: ids[k + 1][1] if k + 1 < len(ids) else pos + 9000]
        nm = re.search(r'lg-industries-item-number">([^<]+)</div>', seg)
        if not nm:
            continue
        name_full = nm.group(1).strip()
        m2 = re.match(r"(.+?)\((\d+)\)$", name_full)
        name, cnt = (m2.group(1), int(m2.group(2))) if m2 else (name_full, 0)
        row = {"code": code, "name": name, "count": cnt}
        for val, label, q in _VAL_PAIR_RE.findall(seg):
            key = _VAL_LABELS.get(label)
            if key:
                row[key] = float(val)
                row[key + "_q"] = float(q)
        rows.append(row)

    for row in rows:
        chg = _sw_trend_change(row["code"])
        if chg:
            row.update(chg)
        else:
            row["chg_1m"] = None
            row["chg_1y"] = None
    rows.sort(key=lambda x: (-(x.get("chg_1m") if x.get("chg_1m") is not None else -999)))
    ok = sum(1 for r0 in rows if r0.get("chg_1m") is not None)
    if not rows:
        raise SourceError("申万估值页解析为空")
    return {"rows": rows, "updated": time.time(),
            "chg_ok": ok,
            "source": "legulegu(PE/PB分位) + swsresearch(涨幅)",
            "last_date": next((r0.get("last_date") for r0 in rows if r0.get("last_date")), "")}


def sw_valuation_fallback():
    """乐咕宕机兜底：申万官网日频报表（一级行业，含 PE/PB/股息率，无历史分位）。"""
    d = _sws_get("index_analysis/day_week_month_report/",
                 type="DAY", index_type="一级行业", page=1, page_size=100)
    rows = ((d.get("data") or {}).get("results")) or []
    raw = [_sw_row(x) for x in rows]
    out = [{"code": r["code"], "name": r["name"],
            "pe": r["pe"], "pb": r["pb"], "gxl": r["dp"],
            "close": r["close"], "pct": r["pct"],
            "chg_1m": None, "chg_1y": None}
           for r in raw if r["code"]]
    out.sort(key=lambda x: -(x.get("pct") or -999))
    if not out:
        raise SourceError("申万官网一级行业报表为空")
    return {"rows": out, "updated": time.time(), "chg_ok": 0,
            "source": "swsresearch 申万官网日频报表（乐咕不可用兜底，无历史分位）",
            "last_date": next((r["date"] for r in raw if r["code"] and r["date"]), "")}


# ------------------------------------------------------------- 底部研究：股债利差 / 风险溢价(ERP) / 席勒CAPE

_ERP_INDEXES = [("000300", "沪深300"), ("000905", "中证500"), ("000906", "中证800"),
                ("000016", "上证50"), ("000852", "中证1000"), ("000001", "上证指数")]
_CSINDEX_PERF = ("https://www.csindex.com.cn/csindex-home/perf/index-perf"
                 "?indexCode={code}&startDate={sd}&endDate={ed}")
_EM_TREASURY_URL = "https://datacenter.eastmoney.com/api/data/get"
_EM_TREASURY_TOKEN = "894050c76af8597a853f5b408b759f5d"
_ERP_Y10_COL = "EMM00166466"          # 中国国债收益率10年(%)
_SHILLER_WIN = 2500                   # 席勒CAPE：10 年平均盈利（交易日）
_ERP_START = "20050101"               # 全历史起点（csindex 可回溯至 2005）
_ERP_POINTS = 2600                    # 发送给前端的图表点数（约 10 年）


def _erp_yield10(start_date: str):
    """东财-中美国债收益率 → {date: 10Y收益率(%)}}，从 start_date 起翻页取全。"""
    out, page, pages = {}, 1, 1
    while page <= pages and page <= 30:
        params = {"type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE",
                  "sr": "-1", "token": _EM_TREASURY_TOKEN, "p": page, "ps": 500,
                  "pageNo": page, "pageNum": page, "_": "1615791534490"}
        d = _get(_EM_TREASURY_URL, params=params, timeout=20, retries=3).json()
        res = d.get("result") or {}
        pages = res.get("pages") or 1
        rows = res.get("data") or []
        stop = False
        for row in rows:
            date = str(row.get("SOLAR_DATE", ""))[:10]
            if date < start_date:
                stop = True
                break
            y = row.get(_ERP_Y10_COL)
            if y is not None:
                out[date] = float(y)
        if stop or page >= pages:
            break
        page += 1
    if not out:
        raise SourceError("10Y国债收益率历史为空")
    return out


def _erp_cpi():
    """东财 CPI 月度报表 → {month: {"yoy": 同比%, "mom": 环比%}}，升序。"""
    out, page, pages = {}, 1, 1
    while page <= pages and page <= 4:
        params = {"reportName": "RPT_ECONOMY_CPI", "columns": "ALL",
                  "sortColumns": "REPORT_DATE", "sortTypes": "1",
                  "pageSize": 500, "pageNumber": page}
        d = _get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                 params=params, timeout=20, retries=3).json()
        res = d.get("result") or {}
        pages = res.get("pages") or 1
        for row in res.get("data") or []:
            month = str(row.get("REPORT_DATE", ""))[:7]
            yoy, mom = row.get("NATIONAL_SAME"), row.get("NATIONAL_SEQUENTIAL")
            if yoy is not None:
                out[month] = {"yoy": float(yoy), "mom": float(mom) if mom is not None else 0.0}
        if page >= pages:
            break
        page += 1
    if not out:
        raise SourceError("CPI 数据为空")
    return out


def _erp_index_history(code: str, sd: str, ed: str):
    """中证官网指数日行情(含 PE) → [{date, close, pe}] 日期升序。"""
    d = _get(_CSINDEX_PERF.format(code=code, sd=sd, ed=ed), timeout=25, retries=3).json()
    data = d.get("data") or []
    rows = []
    for x in data:
        pe = x.get("peg")
        if not pe:
            continue
        rows.append({"date": str(x["tradeDate"][:4] + "-" + x["tradeDate"][4:6] + "-" + x["tradeDate"][6:]),
                     "close": float(x["close"]), "pe": float(pe)})
    rows.sort(key=lambda r: r["date"])
    return rows


def _pctile(values, v):
    """v 在 values 中的分位(%)。"""
    if not values:
        return None
    return round(sum(1 for x in values if x <= v) / len(values) * 100, 1)


def _classify(spread_pct, pe_pct):
    """利差×PE 分位矩阵 → (判定, 信号质量)。利差高分位=股相对债便宜，PE低分位=股真便宜。"""
    if spread_pct is None or pe_pct is None:
        return "数据不足", ""
    if spread_pct >= 70 and pe_pct <= 30:
        return "偏低估·股占优", "强信号（估值与利差共振）"
    if spread_pct >= 70:
        return "偏低估·股占优", "弱信号（高利差主要由低利率驱动，非估值便宜）"
    if spread_pct <= 30 and pe_pct >= 70:
        return "偏高估·债占优", "强信号（估值与利差共振）"
    if spread_pct <= 30:
        return "偏高估·债占优", "弱信号（低利差主要由高利率驱动，非估值贵）"
    return "中性区间", "股债性价比均衡"


    return mid, upper, lower


def _rolling_mean(values, win):
    """O(n) 滑动均值，前 win-1 个为 None。"""
    n = len(values)
    out = [None] * n
    s = 0.0
    for i, v in enumerate(values):
        s += v
        if i >= win:
            s -= values[i - win]
        if i >= win - 1:
            out[i] = s / win
    return out


def _quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, max(0, int(q / 100 * len(sorted_vals))))
    return sorted_vals[i]


def erp_data():
    """底部研究主数据：股债利差、实际ERP、席勒CAPE，全历史分位与利差×PE分位矩阵。"""
    from datetime import date, timedelta
    ed = time.strftime("%Y%m%d")
    sd = _ERP_START
    y10 = _erp_yield10(sd)
    cpi = _erp_cpi()
    # CPI 环比 → 累计物价水平（用于盈利的通胀调整），再生成日度 CPI 同比
    months = sorted(cpi)
    level, lv = [], 1.0
    for m in months:
        lv *= (1 + cpi[m]["mom"] / 100.0)
        level.append(lv)
    level_now = level[-1] if level else 1.0
    cpi_map = {m: cpi[m]["yoy"] for m in months}

    # CPI 月度数据只发布到上个月：向后补齐到当前月（同比沿用最近值、环比按 0 处理），
    # 否则最近一个月的行情会因取不到 CPI 而被整段丢弃
    _y, _m = time.strftime("%Y-%m").split("-")
    cur_i = int(_y) * 12 + int(_m)
    if months:
        ly, lm = months[-1].split("-")
        last_i = int(ly) * 12 + int(lm)
        i = last_i + 1
        while i <= cur_i:
            mm = f"{(i - 1) // 12:04d}-{(i - 1) % 12 + 1:02d}"   # 月份序号转 YYYY-MM（避免 12 月进位错误）
            cpi[mm] = {"yoy": cpi[months[-1]]["yoy"], "mom": 0.0}
            cpi_map[mm] = cpi[mm]["yoy"]
            lv *= 1.0
            level.append(lv)
            months.append(mm)
            i += 1
    level_now = level[-1] if level else 1.0

    def month_of(ds):
        return ds[:7]

    def cpi_yoy_of(ds):
        m = month_of(ds)
        return cpi_map.get(m)

    def cpi_level_of(ds):
        """ds 当月对应的物价水平指数（以最新为基准 1.0 前视调整比率）。"""
        m = month_of(ds)
        if m not in cpi:
            return None
        return level[months.index(m)] / level_now

    out = {}
    rf_dates = sorted(y10)
    rf_last = {"date": rf_dates[-1], "value": y10[rf_dates[-1]]} if rf_dates else {}
    cpi_last = {"month": months[-1], "yoy": cpi[months[-1]]["yoy"]} if months else {}

    for code, name in _ERP_INDEXES:
        try:
            hist = _erp_index_history(code, sd, ed)
        except Exception:  # noqa: BLE001
            continue
        dates, closes, pes, eps, rfs, cpis, rrfs, spreads, erps = [], [], [], [], [], [], [], [], []
        for row in hist:
            y = y10.get(row["date"])
            cy = cpi_yoy_of(row["date"])
            if y is None or row["pe"] <= 0 or cy is None:
                continue
            ep = 100.0 / row["pe"]
            spreads.append(ep - y)
            erps.append(ep - (y - cy))            # 实际ERP：E/P − 实际利率
            dates.append(row["date"]); closes.append(row["close"])
            pes.append(row["pe"]); eps.append(ep); rfs.append(y)
            cpis.append(cy); rrfs.append(y - cy)
        n = len(spreads)
        if n < _SHILLER_WIN + 50:
            continue
        # 席勒 CAPE：真实EPS = close/PE，按物价水平调整（折算到当日价格口径）后取 10 年滚动均值
        eps_real = []
        for i, ds in enumerate(dates):
            cl = cpi_level_of(ds)
            eps_real.append((closes[i] / pes[i]) / cl if cl else None)
        ok_real = [(i, v) for i, v in enumerate(eps_real) if v]
        if len(ok_real) < _SHILLER_WIN + 50:
            continue
        adj = [v for _, v in ok_real]
        base_idx = [i for i, _ in ok_real]
        roll = _rolling_mean(adj, _SHILLER_WIN)
        cape = [None] * n
        for k, i in enumerate(base_idx):
            if roll[k]:
                cape[i] = closes[i] / (cpi_level_of(dates[i]) * roll[k])
        cape_vals = sorted(v for v in cape if v)

        # 全历史分位
        s_pct = _pctile(spreads, spreads[-1])
        pe_pct = _pctile(pes, pes[-1])
        cape_pct = _pctile(cape_vals, next(v for v in reversed(cape) if v))
        regime, quality = _classify(s_pct, pe_pct)
        r2 = lambda v: None if v is None else round(v, 2)  # noqa: E731
        out[code] = {
            "name": name, "shiller_win": _SHILLER_WIN,
            "history": {"points": n, "from": dates[0]},
            "dates": dates[-_ERP_POINTS:], "close": closes[-_ERP_POINTS:],
            "pe": [r2(v) for v in pes[-_ERP_POINTS:]],
            "ep": [r2(v) for v in eps[-_ERP_POINTS:]],
            "rf": [r2(v) for v in rfs[-_ERP_POINTS:]],
            "cpi": [r2(v) for v in cpis[-_ERP_POINTS:]],
            "real_rf": [r2(v) for v in rrfs[-_ERP_POINTS:]],
            "spread": [r2(v) for v in spreads[-_ERP_POINTS:]],
            "real_erp": [r2(v) for v in erps[-_ERP_POINTS:]],
            "cape": [r2(v) for v in cape[-_ERP_POINTS:]],
            "cape_band": {"p20": _quantile(cape_vals, 20), "p50": _quantile(cape_vals, 50),
                          "p80": _quantile(cape_vals, 80)},
            "cur": {"date": dates[-1], "close": closes[-1], "pe": pes[-1], "ep": round(eps[-1], 2),
                    "rf": round(rfs[-1], 3), "cpi": cpis[-1], "real_rf": round(rrfs[-1], 3),
                    "spread": round(spreads[-1], 2), "real_erp": round(erps[-1], 2),
                    "cape": round(next(v for v in reversed(cape) if v), 2),
                    "spread_pct": s_pct, "pe_pct": pe_pct, "cape_pct": cape_pct,
                    "regime": regime, "quality": quality},
            "extreme": {"spread_min": min(spreads), "spread_max": max(spreads),
                        "cape_min": min(cape_vals), "cape_max": max(cape_vals),
                        "spread_mean": round(sum(spreads) / n, 2)},
        }
    if not out:
        raise SourceError("无可用指数估值数据")
    return {"indexes": out, "rf_last": rf_last, "cpi_last": cpi_last, "updated": time.time(),
            "source": "csindex(PE,2005起) + eastmoney(10Y国债+CPI) · 席勒CAPE/实际ERP/分位矩阵"}


# ------------------------------------------------------------- 经济数据页：PMI / 10Y / 汇率 / 金银比

_EM_DC_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_EM_FX_KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
_SINA_FUT_SYM_AU = "AU0"              # 沪金连续
_SINA_FUT_SYM_AG = "AG0"              # 沪银连续
_ECON_POINTS = 3200                   # 发送给前端的图表点数


def _econ_pmi(years: int = 15):
    """东财宏观-制造业PMI月度 → [{date:'YYYY-MM', v: 制造业PMI, nv: 非制造业PMI}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_PMI", "columns": "ALL", "pageSize": years * 14,
              "pageNumber": 1, "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        make = x.get("MAKE_INDEX")
        if make is None:
            continue
        rd = str(x.get("REPORT_DATE", ""))[:10]      # 报告期对应月份（如 2026-11-01 → 2026-11）
        out.append({"date": rd[:7], "v": round(float(make), 1),
                    "nv": round(float(x["NMAKE_INDEX"]), 1) if x.get("NMAKE_INDEX") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_fx(years: int = 10):
    """东财汇率K线 美元兑离岸人民币(USDCNH) → [{date, v}] 升序。"""
    r = _get(_EM_FX_KLINE, params={"secid": "133.USDCNH", "fields1": "f1,f2,f3",
                                   "fields2": "f51,f53", "klt": "101", "fqt": "0",
                                   "beg": "20100101", "end": "20500101", "lmt": "100000"},
             timeout=15, retries=3, headers={"Referer": "https://quote.eastmoney.com/"})
    klines = ((r.json().get("data") or {}).get("klines")) or []
    out = []
    for line in klines:
        f = line.split(",")
        if len(f) < 2:
            continue
        try:
            out.append({"date": f[0], "v": round(float(f[1]), 4)})
        except ValueError:
            continue
    out.sort(key=lambda r: r["date"])
    return out


def _econ_gold_silver_ratio():
    """新浪沪金连续/沪银连续 → [{date, v:金银比, au, ag}] 升序（共同交易日）。"""
    def _close_map(sym):
        url = f"{_SINA_FUT_K}getDailyKLine?symbol={sym}"
        r = _get(url, headers={"Referer": "https://finance.sina.com.cn"}, retries=2, timeout=10)
        m = re.search(r"(\[.*\])", r.content.decode("utf-8", "ignore"), re.S)
        if not m:
            raise SourceError(f"新浪{sym}K线为空")
        rows = json.loads(m.group(1))
        return {x["d"]: float(x["c"]) for x in rows if x.get("d") and x.get("c")}

    au, ag = _close_map(_SINA_FUT_SYM_AU), _close_map(_SINA_FUT_SYM_AG)
    common = sorted(set(au) & set(ag))
    if len(common) < 100:
        raise SourceError("金银比共同交易日不足")
    # 沪金报价为 元/克，沪银为 元/千克：统一为 元/千克 后相除
    return [{"date": d, "v": round(au[d] * 1000 / ag[d], 1), "au": au[d], "ag": ag[d]} for d in common]


def _econ_money(years: int = 15):
    """东财货币供应月度 → [{date:'YYYY-MM', m1, m2, m0}] 同比%，升序。"""
    params = {"reportName": "RPT_ECONOMY_CURRENCY_SUPPLY", "columns": "ALL",
              "pageSize": years * 14, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        m2, m1 = x.get("BASIC_CURRENCY_SAME"), x.get("CURRENCY_SAME")
        if m2 is None or m1 is None:
            continue
        out.append({"date": str(x.get("REPORT_DATE", ""))[:7],
                    "m2": round(float(m2), 1), "m1": round(float(m1), 1),
                    "m0": round(float(x["FREE_CASH_SAME"]), 1) if x.get("FREE_CASH_SAME") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_lpr(years: int = 10):
    """东财利率报表 → [{date, y1, y5}] LPR 1年/5年报价 %，升序。"""
    params = {"reportName": "RPTA_WEB_RATE", "columns": "ALL",
              "pageSize": years * 15, "pageNumber": 1,
              "sortColumns": "TRADE_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        y1, y5 = x.get("LPR1Y"), x.get("LPR5Y")
        if y1 is None or y5 is None:
            continue
        out.append({"date": str(x.get("TRADE_DATE", ""))[:10],
                    "y1": round(float(y1), 2), "y5": round(float(y5), 2)})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_loan(years: int = 15):
    """东财新增人民币贷款月度 → [{date:'YYYY-MM', v(亿元), yoy%}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_RMB_LOAN", "columns": "ALL",
              "pageSize": years * 14, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        v = x.get("RMB_LOAN")
        if v is None:
            continue
        out.append({"date": str(x.get("REPORT_DATE", ""))[:7],
                    "v": round(float(v), 0),
                    "yoy": round(float(x["RMB_LOAN_SAME"]), 1) if x.get("RMB_LOAN_SAME") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_margin(days: int = 800):
    """东财两融历史 → [{date, rzye(亿元), sh(上证指数)}] 升序（约 3 年）。"""
    params = {"reportName": "RPTA_RZRQ_LSHJ", "columns": "DIM_DATE,RZYE,NEW",
              "pageSize": days, "pageNumber": 1,
              "sortColumns": "DIM_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=20, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        y = x.get("RZYE")
        if y is None:
            continue
        d = str(x.get("DIM_DATE", ""))[:10]
        out.append({"date": d, "rzye": round(float(y) / 1e8, 0),
                    "sh": round(float(x["NEW"]), 2) if x.get("NEW") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_ppi(years: int = 15):
    """东财 PPI 月度同比 + 复用 CPI → [{date:'YYYY-MM', ppi, cpi}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_PPI", "columns": "ALL",
              "pageSize": years * 14, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    cpi = _erp_cpi()
    out = []
    for x in rows:
        ppi = x.get("BASE_SAME")
        if ppi is None:
            continue
        m = str(x.get("REPORT_DATE", ""))[:7]
        out.append({"date": m, "ppi": round(float(ppi), 1),
                    "cpi": cpi.get(m, {}).get("yoy")})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_north(days: int = 800):
    """东财北向资金(沪深股通)成交额 → [{date, v(亿元), sh(上证指数)}] 升序。
    2024-08 起净买入停发，成交额作为外资活跃度代理。"""
    merged = {}
    for t in ("001", "005"):                      # 001=沪股通 005=深股通
        params = {"reportName": "RPT_MUTUAL_DEAL_HISTORY",
                  "columns": "TRADE_DATE,DEAL_AMT,INDEX_CLOSE_PRICE",
                  "pageSize": days, "pageNumber": 1,
                  "sortColumns": "TRADE_DATE", "sortTypes": "-1",
                  "filter": f'(MUTUAL_TYPE="{t}")'}
        r = _get(_EM_DC_URL, params=params, timeout=20, retries=3,
                 headers={"Referer": "https://data.eastmoney.com/"})
        for x in ((r.json().get("result") or {}).get("data")) or []:
            d = str(x.get("TRADE_DATE", ""))[:10]
            if not d:
                continue
            slot = merged.setdefault(d, {"deal": 0.0, "sh": None})
            deal = x.get("DEAL_AMT")
            if deal is not None:
                slot["deal"] += float(deal) / 100.0      # 百万元 → 亿元
            idx = x.get("INDEX_CLOSE_PRICE")
            if idx is not None and slot["sh"] is None:
                slot["sh"] = round(float(idx), 2)
    out = [{"date": d, "v": round(slot["deal"], 0), "sh": slot["sh"]}
           for d, slot in sorted(merged.items())]
    if len(out) < 100:
        raise SourceError("北向成交数据不足")
    return out


def _econ_gdp():
    """东财 GDP 季度 → [{date:'YYYY-MM', v:GDP累计同比%}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_GDP", "columns": "ALL",
              "pageSize": 120, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        v = x.get("SUM_SAME")
        if v is None:
            continue
        out.append({"date": str(x.get("REPORT_DATE", ""))[:7], "v": round(float(v), 1)})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_indus(years: int = 15):
    """东财工业增加值月度 → [{date:'YYYY-MM', v:当月同比%, acc:累计同比%}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_INDUS_GROW", "columns": "ALL",
              "pageSize": years * 14, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        v = x.get("BASE_SAME")
        if v is None:
            continue
        out.append({"date": str(x.get("REPORT_DATE", ""))[:7],
                    "v": round(float(v), 1),
                    "acc": round(float(x["BASE_ACCUMULATE"]), 1) if x.get("BASE_ACCUMULATE") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_retail(years: int = 15):
    """东财社会消费品零售月度 → [{date:'YYYY-MM', v:同比%, amt:总额亿元}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_TOTAL_RETAIL", "columns": "ALL",
              "pageSize": years * 14, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        v = x.get("RETAIL_TOTAL_SAME")
        if v is None:
            continue
        out.append({"date": str(x.get("REPORT_DATE", ""))[:7],
                    "v": round(float(v), 1),
                    "amt": round(float(x["RETAIL_TOTAL"]), 0) if x.get("RETAIL_TOTAL") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def _econ_rrr():
    """东财存款准备金率调整历史 → [{date, v:大型机构存准率%, chg:变动pct}] 升序。"""
    params = {"reportName": "RPT_ECONOMY_DEPOSIT_RESERVE", "columns": "ALL",
              "pageSize": 100, "pageNumber": 1,
              "sortColumns": "REPORT_DATE", "sortTypes": "-1"}
    r = _get(_EM_DC_URL, params=params, timeout=15, retries=3,
             headers={"Referer": "https://data.eastmoney.com/"})
    rows = ((r.json().get("result") or {}).get("data")) or []
    out = []
    for x in rows:
        v = x.get("INTEREST_RATE_BA")
        if v is None:
            continue
        out.append({"date": str(x.get("REPORT_DATE", ""))[:10],
                    "v": round(float(v), 2),
                    "chg": round(float(x["CHANGE_RATE_B"]), 2) if x.get("CHANGE_RATE_B") is not None else None})
    out.sort(key=lambda r: r["date"])
    return out


def econ_data():
    """经济数据页：PMI / 10Y / 汇率 / 金银比 / M1M2 / LPR / 新增信贷 / 两融 / PPI / 北向 / GDP / 工业增加值 / 社零 / 存准率，任一失败不影响其余。"""
    out, errs = {}, {}
    # PMI（月度）
    try:
        rows = _econ_pmi()
        vals = [r["v"] for r in rows]
        out["pmi"] = {"name": "制造业PMI", "freq": "monthly", "unit": "",
                      "dates": [r["date"] for r in rows], "v": vals,
                      "nv": [r["nv"] for r in rows],
                      "cur": vals[-1], "cur_date": rows[-1]["date"],
                      "min": min(vals), "max": max(vals),
                      "ref": 50}
    except Exception as e:  # noqa: BLE001
        errs["pmi"] = str(e)[:80]
    # 10Y 国债收益率
    try:
        from datetime import date, timedelta
        sd = (date.today() - timedelta(days=5200)).strftime("%Y%m%d")
        y10 = _erp_yield10(sd)
        dates = sorted(y10)
        vals = [y10[d] for d in dates]
        out["y10"] = {"name": "10Y国债收益率", "freq": "daily", "unit": "%",
                      "dates": dates, "v": [round(v, 3) for v in vals],
                      "cur": round(vals[-1], 3), "cur_date": dates[-1],
                      "min": round(min(vals), 3), "max": round(max(vals), 3)}
    except Exception as e:  # noqa: BLE001
        errs["y10"] = str(e)[:80]
    # 人民币汇率（USDCNH，升=贬值）
    try:
        rows = _econ_fx()
        vals = [r["v"] for r in rows]
        out["fx"] = {"name": "人民币对美元(离岸)", "freq": "daily", "unit": "",
                     "dates": [r["date"] for r in rows], "v": vals,
                     "cur": vals[-1], "cur_date": rows[-1]["date"],
                     "min": min(vals), "max": max(vals),
                     "note": "USDCNH 上涨=人民币贬值"}
    except Exception as e:  # noqa: BLE001
        errs["fx"] = str(e)[:80]
    # 金银比
    try:
        rows = _econ_gold_silver_ratio()
        vals = [r["v"] for r in rows]
        out["gsr"] = {"name": "金银比(沪金/沪银)", "freq": "daily", "unit": "",
                      "dates": [r["date"] for r in rows], "v": vals,
                      "au": [r["au"] for r in rows], "ag": [r["ag"] for r in rows],
                      "cur": vals[-1], "cur_date": rows[-1]["date"],
                      "min": min(vals), "max": max(vals),
                      "note": "比值高位≈白银相对便宜/避险占优"}
    except Exception as e:  # noqa: BLE001
        errs["gsr"] = str(e)[:80]
    # M1-M2 剪刀差（资金活化）
    try:
        rows = _econ_money()
        gaps = [round(r["m1"] - r["m2"], 1) for r in rows]
        out["money"] = {"name": "M1-M2 剪刀差", "freq": "monthly", "unit": "%",
                        "dates": [r["date"] for r in rows], "v": gaps,
                        "m1": [r["m1"] for r in rows], "m2": [r["m2"] for r in rows],
                        "cur": gaps[-1], "cur_date": rows[-1]["date"],
                        "min": min(gaps), "max": max(gaps),
                        "ref": 0,
                        "note": "M1 增速接近或超过 M2 = 资金活化，历史上常领先股市转暖"}
    except Exception as e:  # noqa: BLE001
        errs["money"] = str(e)[:80]
    # LPR 贷款市场报价利率
    try:
        rows = _econ_lpr()
        vals = [r["y1"] for r in rows]
        out["lpr"] = {"name": "LPR 报价利率", "freq": "monthly", "unit": "%",
                      "dates": [r["date"] for r in rows], "v": vals,
                      "y5": [r["y5"] for r in rows],
                      "cur": vals[-1], "cur_date": rows[-1]["date"],
                      "min": min(vals), "max": max(vals),
                      "note": "LPR 下行 = 降息周期，利好股市估值；每月 20 日更新"}
    except Exception as e:  # noqa: BLE001
        errs["lpr"] = str(e)[:80]
    # 新增人民币贷款（信用脉冲）
    try:
        rows = _econ_loan()
        vals = [r["v"] for r in rows]
        out["loan"] = {"name": "新增人民币贷款", "freq": "monthly", "unit": "亿元",
                       "dates": [r["date"] for r in rows], "v": vals,
                       "yoy": [r["yoy"] for r in rows],
                       "cur": vals[-1], "cur_date": rows[-1]["date"],
                       "min": min(vals), "max": max(vals),
                       "note": "信贷放量 = 信用扩张，与股市走强常同步"}
    except Exception as e:  # noqa: BLE001
        errs["loan"] = str(e)[:80]
    # 融资余额（两融杠杆资金）
    try:
        rows = _econ_margin()
        vals = [r["rzye"] for r in rows]
        out["margin"] = {"name": "融资余额", "freq": "daily", "unit": "亿元",
                         "dates": [r["date"] for r in rows], "v": vals,
                         "sh": [r["sh"] for r in rows],
                         "cur": vals[-1], "cur_date": rows[-1]["date"],
                         "min": min(vals), "max": max(vals),
                         "note": "杠杆资金规模，与大盘同步性极强（约 3 年数据）"}
    except Exception as e:  # noqa: BLE001
        errs["margin"] = str(e)[:80]
    # PPI 同比（含 CPI 对照）
    try:
        rows = _econ_ppi()
        vals = [r["ppi"] for r in rows]
        out["ppi"] = {"name": "PPI 同比", "freq": "monthly", "unit": "%",
                      "dates": [r["date"] for r in rows], "v": vals,
                      "cpi": [r["cpi"] for r in rows],
                      "cur": vals[-1], "cur_date": rows[-1]["date"],
                      "min": min(vals), "max": max(vals),
                      "ref": 0,
                      "note": "PPI 回升 = 工业景气修复；PPI-CPI 剪刀差走阔利于中上游利润"}
    except Exception as e:  # noqa: BLE001
        errs["ppi"] = str(e)[:80]
    # 北向资金成交额（外资活跃度）
    try:
        rows = _econ_north()
        vals = [r["v"] for r in rows]
        out["north"] = {"name": "北向资金成交额", "freq": "daily", "unit": "亿元",
                        "dates": [r["date"] for r in rows], "v": vals,
                        "sh": [r["sh"] for r in rows],
                        "cur": vals[-1], "cur_date": rows[-1]["date"],
                        "min": min(vals), "max": max(vals),
                        "note": "沪深股通合计成交；2024-08 起净买入停发，成交额为外资活跃度代理"}
    except Exception as e:  # noqa: BLE001
        errs["north"] = str(e)[:80]
    # GDP 季度同比
    try:
        rows = _econ_gdp()
        vals = [r["v"] for r in rows]
        out["gdp"] = {"name": "GDP 同比(季度)", "freq": "quarterly", "unit": "%",
                      "dates": [r["date"] for r in rows], "v": vals,
                      "cur": vals[-1], "cur_date": rows[-1]["date"],
                      "min": min(vals), "max": max(vals),
                      "note": "经济总量景气度，与企业盈利周期同步"}
    except Exception as e:  # noqa: BLE001
        errs["gdp"] = str(e)[:80]
    # 工业增加值同比
    try:
        rows = _econ_indus()
        vals = [r["v"] for r in rows]
        out["indus"] = {"name": "工业增加值同比", "freq": "monthly", "unit": "%",
                        "dates": [r["date"] for r in rows], "v": vals,
                        "acc": [r["acc"] for r in rows],
                        "cur": vals[-1], "cur_date": rows[-1]["date"],
                        "min": min(vals), "max": max(vals),
                        "note": "生产端景气，与 PPI、工业企业利润周期同步"}
    except Exception as e:  # noqa: BLE001
        errs["indus"] = str(e)[:80]
    # 社会消费品零售
    try:
        rows = _econ_retail()
        vals = [r["v"] for r in rows]
        out["retail"] = {"name": "社会消费品零售", "freq": "monthly", "unit": "%",
                         "dates": [r["date"] for r in rows], "v": vals,
                         "amt": [r["amt"] for r in rows],
                         "cur": vals[-1], "cur_date": rows[-1]["date"],
                         "min": min(vals), "max": max(vals),
                         "note": "消费端景气，影响消费板块盈利预期"}
    except Exception as e:  # noqa: BLE001
        errs["retail"] = str(e)[:80]
    # 存款准备金率
    try:
        rows = _econ_rrr()
        vals = [r["v"] for r in rows]
        out["rrr"] = {"name": "存款准备金率", "freq": "event", "unit": "%",
                      "dates": [r["date"] for r in rows], "v": vals,
                      "chg": [r["chg"] for r in rows],
                      "cur": vals[-1], "cur_date": rows[-1]["date"],
                      "min": min(vals), "max": max(vals),
                      "note": "大型金融机构存准率；降准 = 释放流动性，宽松利好股市"}
    except Exception as e:  # noqa: BLE001
        errs["rrr"] = str(e)[:80]
    if not out:
        raise SourceError(f"经济数据全部失败: {errs}")
    # 限点数
    for k, v in out.items():
        if v["freq"] == "daily" and len(v["dates"]) > _ECON_POINTS:
            for f in list(v.keys()):
                if isinstance(v[f], list):
                    v[f] = v[f][-_ECON_POINTS:]
    return {"series": out, "errors": errs, "updated": time.time(),
            "source": "eastmoney(PMI/USDCNH/10Y/M1M2/LPR/信贷/两融/PPI/北向/GDP/工业/社零/存准) + sina(AU0/AG0)"}


# ------------------------------------------------------------- 套利策略页：八组产业链价差
# 价差配比与口径参考信易科技套利策略文章（shinnytech.com）

_ARB_DEFS = [
    {"key": "hc_ss", "name": "热卷-不锈钢价差", "formula": "HC − SS", "unit": "元/吨",
     "legs": [("HC0", 1.0), ("SS0", -1.0)], "digits": 0,
     "note": "碳钢与不锈钢在部分工业用途上可替代，比价偏离后有回归倾向"},
    {"key": "sa_fg", "name": "玻璃生产利润", "formula": "FG − 0.2×SA", "unit": "元/吨",
     "legs": [("FG0", 1.0), ("SA0", -0.2)], "digits": 1,
     "note": "1吨玻璃约消耗0.2吨纯碱，价差≈玻璃厂理论毛利（利润过高做空、过低做多）"},
    {"key": "lh", "name": "养殖利润(生猪-饲料)", "formula": "LH − 3×C − 0.6×M", "unit": "元/吨",
     "legs": [("LH0", 1.0), ("C0", -3.0), ("M0", -0.6)], "digits": 0,
     "note": "1吨生猪约耗3吨玉米+0.6吨豆粕，价差≈养殖毛利代理，猪周期均值回归"},
    {"key": "jm_j", "name": "炼焦利润", "formula": "J − 1.32×JM", "unit": "元/吨",
     "legs": [("J0", 1.0), ("JM0", -1.32)], "digits": 1,
     "note": "约1.32吨焦煤炼1吨焦炭，价差≈焦化厂加工利润"},
    {"key": "mto", "name": "MTO 利润(烯烃-甲醇)", "formula": "L + PP − 3×MA", "unit": "元/吨",
     "legs": [("L0", 1.0), ("PP0", 1.0), ("MA0", -3.0)], "digits": 1,
     "note": "3吨甲醇产1吨烯烃（PE/PP各半），价差≈甲醇制烯烃利润"},
    {"key": "cu_al", "name": "铜铝比价", "formula": "CU ÷ AL", "unit": "",
     "legs": [("CU0", None), ("AL0", None)], "digits": 3, "ratio": True,
     "note": "铜铝存在替代效应，比价围绕历史均衡区间波动"},
    {"key": "rb_i", "name": "螺矿比", "formula": "RB ÷ I", "unit": "",
     "legs": [("RB0", None), ("I0", None)], "digits": 3, "ratio": True,
     "note": "铁矿石约占钢材成本一半，螺矿比走高=钢厂利润扩张、走低=原料挤压（替代口径不含焦炭）"},
    {"key": "steel", "name": "钢厂利润(螺纹-矿焦)", "formula": "RB − 1.6×I − 0.5×J", "unit": "元/吨",
     "legs": [("RB0", 1.0), ("I0", -1.6), ("J0", -0.5)], "digits": 1,
     "note": "1吨螺纹约耗1.6吨铁矿石+0.5吨焦炭，价差≈盘面炼钢利润，过高做空利润、过低做多利润"},
    {"key": "crush", "name": "压榨利润(粕油-大豆)", "formula": "0.785×M + 0.18×Y − A", "unit": "元/吨",
     "legs": [("M0", 0.785), ("Y0", 0.18), ("A0", -1.0)], "digits": 1,
     "note": "1吨大豆压榨得0.785吨豆粕+0.18吨豆油，价差≈油厂压榨毛利"},
    {"key": "crack", "name": "裂解利润(燃料油系-原油)", "formula": "0.5×LU + 0.5×FU − 7.33×SC", "unit": "元/吨",
     "legs": [("LU0", 0.5), ("FU0", 0.5), ("SC0", -7.33)], "digits": 1,
     "note": "原油按7.33桶/吨折元/吨，价差≈国内炼化利润代理（非标准3:2:1）"},
]


def _sina_daily_close(sym: str):
    """新浪连续合约日线收盘 → {date: close}。"""
    url = f"{_SINA_FUT_K}getDailyKLine?symbol={sym}"
    r = _get(url, headers={"Referer": "https://finance.sina.com.cn"}, retries=2, timeout=10)
    m = re.search(r"(\[.*\])", r.content.decode("utf-8", "ignore"), re.S)
    if not m:
        raise SourceError(f"新浪{sym}K线为空")
    rows = json.loads(m.group(1))
    return {x["d"]: float(x["c"]) for x in rows if x.get("d") and x.get("c")}


def _arb_z(vals, win: int = 30):
    """最近 win 个样本的均值/标准差与当前 Z-score（参考策略文章口径）。"""
    seg = vals[-win:]
    m = sum(seg) / len(seg)
    sd = (sum((x - m) ** 2 for x in seg) / len(seg)) ** 0.5
    if sd < 1e-9:
        return None, m, sd
    return round((vals[-1] - m) / sd, 2), m, sd


def arb_data():
    """套利策略页：八组产业链价差（新浪连续合约日线收盘价计算），任一失败不影响其余。"""
    need = sorted({s for d in _ARB_DEFS for s, _ in d["legs"]})
    closes, errs = {}, {}
    for s in need:
        try:
            closes[s] = _sina_daily_close(s)
        except Exception as e:  # noqa: BLE001
            errs[s] = str(e)[:60]
    out = {}
    for d in _ARB_DEFS:
        try:
            missing = [s for s, _ in d["legs"] if s not in closes]
            if missing:
                raise SourceError("腿缺失: " + ",".join(missing))
            common = sorted(set.intersection(*[set(closes[s]) for s, _ in d["legs"]]))
            if len(common) < 60:
                raise SourceError("共同交易日不足")
            vals = []
            for dt in common:
                if d.get("ratio"):
                    v = closes[d["legs"][0][0]][dt] / closes[d["legs"][1][0]][dt]
                else:
                    v = sum(w * closes[s][dt] for s, w in d["legs"])
                vals.append(round(v, d.get("digits", 1)))
            z, m30, sd30 = _arb_z(vals)
            out[d["key"]] = {
                "name": d["name"], "formula": d["formula"], "unit": d["unit"],
                "note": d["note"], "freq": "daily",
                "dates": common, "v": vals,
                "legs": [{"sym": s, "w": w,
                          "series": [round(closes[s][t], 1) for t in common]} for s, w in d["legs"]],
                "cur": vals[-1], "cur_date": common[-1],
                "min": min(vals), "max": max(vals),
                "z": z, "z_mean30": round(m30, 2), "z_std30": round(sd30, 2),
            }
        except Exception as e:  # noqa: BLE001
            errs[d["key"]] = str(e)[:80]
    if not out:
        raise SourceError(f"套利价差全部失败: {errs}")
    # 限点数
    for v in out.values():
        if len(v["dates"]) > _ECON_POINTS:
            v["dates"] = v["dates"][-_ECON_POINTS:]
            v["v"] = v["v"][-_ECON_POINTS:]
            for leg in v["legs"]:
                leg["series"] = leg["series"][-_ECON_POINTS:]
    return {"series": out, "errors": errs, "updated": time.time(),
            "source": "sina 连续合约日线收盘价 · 价差配比参考信易科技套利策略文章"}


# ------------------------------------------------------------- 申万指数页（市场表征/一级行业/风格/大类风格/金创）

_SWS_API = "https://www.swsresearch.com/institute-sw/api/"
_SWS_PAGE = "https://www.swsresearch.com/institute_sw/allIndex/analysisIndex"
# 大类风格/金创列表：SPA POST 接口（无 institute-sw/api 前缀）
_SWS_BROAD_URL = "https://www.swsresearch.com/insWechatSw/dflgOrJcIndex/pageList"
_SW_TABLE_TYPES = [("market", "市场表征"), ("l1", "一级行业"), ("style", "风格指数")]
_SW_BROAD_TYPES = [("broad", "大类风格指数", 1), ("jinchuang", "金创指数", 2)]


def _sws_get(path, *, retries=2, timeout=20, **params):
    """申万研究 API GET（SSL 链偶发异常 → verify=False + 重试）。"""
    import urllib.parse as _up
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    url = _SWS_API + path + "?" + _up.urlencode(params)
    last = None
    for i in range(max(1, retries)):
        try:
            r = _session().get(url, timeout=timeout, verify=False,
                               headers={"Referer": _SWS_PAGE})
            if r.status_code == 200:
                return r.json()
            last = SourceError(f"HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(0.4 * (i + 1))
    raise last if isinstance(last, Exception) else SourceError("swsresearch 请求失败")


def _sws_post(url, body, *, retries=2, timeout=20):
    """申万研究 SPA POST 接口（大类风格/金创列表）。"""
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    last = None
    for i in range(max(1, retries)):
        try:
            r = _session().post(url, json=body, timeout=timeout, verify=False,
                                headers={"Referer": _SWS_PAGE,
                                         "Content-Type": "application/json"})
            if r.status_code == 200:
                return r.json()
            last = SourceError(f"HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(0.4 * (i + 1))
    raise last if isinstance(last, Exception) else SourceError("swsresearch 请求失败")


def _sw_row(r):
    """day_week_month_report 行 → 统一字段（收盘/涨跌/换手/PE/PB/股息/成交额/流通市值）。"""
    def f(k):
        try:
            v = r.get(k)
            return None if v in (None, "", 0) or v == "0" else float(v)
        except Exception:  # noqa: BLE001
            return None
    return {"code": r.get("swindexcode", ""), "name": r.get("swindexname", ""),
            "close": f("closeindex"), "pct": f("markup"), "turnover": f("turnoverrate"),
            "pe": f("pe"), "pb": f("pb"), "dp": f("dp"),
            "amount": f("bargainamount"), "mktcap": f("negotiablessharesum1"),
            "date": (r.get("bargaindate") or "")[:10]}


def sw_index_data():
    """申万指数页：市场表征/一级行业/风格指数(日频表) + 大类风格/金创(官网专列表)，任一失败不影响其余。"""
    out, errs = {"tables": {}, "broad": {}, "jinchuang": {}}, {}
    for key, t in _SW_TABLE_TYPES:
        try:
            d = _sws_get("index_analysis/day_week_month_report/",
                         type="DAY", index_type=t, page=1, page_size=100)
            rows = (d.get("data") or {}).get("results") or []
            out["tables"][key] = {"name": t, "rows": [_sw_row(r) for r in rows]}
        except Exception as e:  # noqa: BLE001
            errs[key] = str(e)[:80]
    for key, name, it in _SW_BROAD_TYPES:
        try:
            d = _sws_post(_SWS_BROAD_URL, {"indexTypeName": name, "indexType": it,
                                           "pageNo": 1, "pageSize": 50, "sortField": "", "rule": ""})
            lst = (d.get("data") or {}).get("list") or []
            rows = [{"code": x.get("swIndexCode", ""), "name": x.get("swIndexName", ""),
                     "close": x.get("lastCloseIndex"), "pct": x.get("lastMarkup"),
                     "year_pct": x.get("yearMarkup")} for x in lst]
            out["broad" if key == "broad" else "jinchuang"] = {"name": name, "rows": rows}
        except Exception as e:  # noqa: BLE001
            errs[key] = str(e)[:80]
    if not (out["tables"] or out["broad"] or out["jinchuang"]):
        raise SourceError(f"申万指数全部失败: {errs}")
    return {"data": out, "errors": errs, "updated": time.time(),
            "source": "swsresearch 申万宏源研究（日频收盘口径）"}


def sw_trend(code: str):
    """申万指数日 K（近 500 日）：点位序列 + 近一月/近一年涨跌。"""
    d = _sws_get("index_publish/trend/", swindexcode=code, period="DAY", count=500)
    rows = d.get("data") or []
    pts = [(x["bargaindate"][:10], float(x["closeindex"]))
           for x in rows if x.get("closeindex") and x.get("bargaindate")]
    if len(pts) < 2:
        raise SourceError("该指数暂无走势数据（金创部分定制指数未公开日线）")
    closes = [p[1] for p in pts]
    marks = []
    for x in rows:
        if x.get("closeindex") and x.get("bargaindate"):
            try:
                marks.append(float(x.get("markup") or 0))
            except Exception:  # noqa: BLE001
                marks.append(0.0)
    last = closes[-1]
    c1m = closes[max(0, len(closes) - 22)]
    c1y = closes[max(0, len(closes) - 246)]
    return {"code": code, "dates": [p[0] for p in pts], "close": closes,
            "markup": marks,
            "chg_1m": round((last / c1m - 1) * 100, 2),
            "chg_1y": round((last / c1y - 1) * 100, 2),
            "last_date": pts[-1][0]}
