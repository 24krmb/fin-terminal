/* ============ A股·期货 本地金融终端 前端逻辑 ============ */
"use strict";

/* ---------------- 工具 ---------------- */
const $ = (id) => document.getElementById(id);
const RED = "#f6465d", GREEN = "#2ebd85", FLAT = "#8b97a8", GOLD = "#FF9933";

const _nfFixed = new Map();
function nfFixed(d) {
  if (!_nfFixed.has(d)) {
    _nfFixed.set(d, new Intl.NumberFormat("zh-CN", { minimumFractionDigits: d, maximumFractionDigits: d }));
  }
  return _nfFixed.get(d);
}
const _nfSigned = new Map();
function nfSigned(d) {
  if (!_nfSigned.has(d)) {
    _nfSigned.set(d, new Intl.NumberFormat("zh-CN", { minimumFractionDigits: d, maximumFractionDigits: d, signDisplay: "exceptZero" }));
  }
  return _nfSigned.get(d);
}
const NF_COMPACT = new Intl.NumberFormat("zh-CN", { notation: "compact", maximumFractionDigits: 2 });
const NF_PCT = new Intl.NumberFormat("zh-CN", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero" });
const CLOCK_FMT = new Intl.DateTimeFormat("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

function cls(pct) { return pct > 0.0001 ? "up" : pct < -0.0001 ? "down" : "flat"; }
function col(pct) { return pct > 0.0001 ? RED : pct < -0.0001 ? GREEN : FLAT; }

function fmtP(v) {
  if (v == null || isNaN(v)) return "—";
  const a = Math.abs(v);
  const d = a >= 10000 ? 1 : a >= 100 ? 2 : 3;
  return nfFixed(d).format(v).replace(/\.0+$/, "");
}
function fmtAmt(v) {           // 元 → 中文单位
  if (v == null || isNaN(v) || v <= 0) return "—";
  if (v < 1e4) return nfFixed(0).format(v);
  return NF_COMPACT.format(v);
}
function fmtVol(v) {           // 手
  if (v == null || isNaN(v) || v <= 0) return "—";
  if (v < 1e4) return nfFixed(0).format(v);
  return NF_COMPACT.format(v);
}
function signed(v, d = 2) {
  if (v == null || isNaN(v)) return "—";
  return nfSigned(d).format(v);
}
function pctStr(v) {
  if (v == null || isNaN(v)) return "—";
  return NF_PCT.format(v / 100);
}
function fmtTime(t) {
  if (!t) return "—";
  t = String(t);
  if (t.length === 14) {
    const d = new Date(+t.slice(0, 4), +t.slice(4, 6) - 1, +t.slice(6, 8), +t.slice(8, 10), +t.slice(10, 12), +t.slice(12, 14));
    if (!isNaN(d)) return CLOCK_FMT.format(d);
  }
  return t;
}

async function api(path, opt) {
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error(r.status + " " + path);
  return r.json();
}
function escHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function toast(html, ms = 6000) {
  const el = document.createElement("div");
  el.className = "toast"; el.innerHTML = html;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), ms);
}

function flash(el, oldV, newV) {
  if (oldV == null || newV == null || oldV === newV) return;
  const c = newV > oldV ? "flash-up" : "flash-down";
  el.classList.remove("flash-up", "flash-down");
  requestAnimationFrame(() => el.classList.add(c));
}

/* ECharts 公共配置 */
const AXIS = { axisLine: { lineStyle: { color: "#2a3547" } }, axisLabel: { color: "#7d8b9e", fontSize: 10 }, splitLine: { lineStyle: { color: "#1a212e" } } };
const charts = {};
function chart(id) {
  if (!charts[id]) charts[id] = echarts.init($(id), null, { renderer: "canvas" });
  return charts[id];
}
window.addEventListener("resize", () => Object.values(charts).forEach((c) => c.resize()));

/* ---------------- 全局状态 ---------------- */
const URL_PARAMS = new URLSearchParams(location.search);
const FUT_EX_KEYS = ["ALL", "SHFE", "DCE", "CZCE", "INE", "GFEX", "CFFEX"];
const S = {
  market: null,
  rankTab: ["sector", "gainers", "losers", "amount", "turnover"].includes(URL_PARAMS.get("rank")) ? URL_PARAMS.get("rank") : "sector",
  rankCache: {},
  sectorKind: URL_PARAMS.get("sector") === "concept" ? "concept" : "industry",
  sectorRows: { industry: [], concept: [] },
  futTab: FUT_EX_KEYS.includes(URL_PARAMS.get("futEx")) ? URL_PARAMS.get("futEx") : "ALL",
  futRows: [],
  selected: URL_PARAMS.get("sym") || null,            // 选中的个股 symbol
  chartTab: ["minute", "day", "week", "month"].includes(URL_PARAMS.get("chart")) ? URL_PARAMS.get("chart") : "minute",
  futProduct: URL_PARAMS.get("fut") ? { product: URL_PARAMS.get("fut"), name: URL_PARAMS.get("futName") || URL_PARAMS.get("fut") } : null,          // 选中的期货品种 {product, name}
  futChartTab: ["term", "day", "5m"].includes(URL_PARAMS.get("futChart")) ? URL_PARAMS.get("futChart") : "term",
  futInitialized: false,
  prevValues: {},
  lastTrigKey: "",
  searchIdx: -1,
  errors: {},
};

function syncUrl() {
  const p = new URLSearchParams();
  if (S.sectorKind !== "industry") p.set("sector", S.sectorKind);
  if (S.rankTab !== "sector") p.set("rank", S.rankTab);
  if (S.selected) p.set("sym", S.selected);
  if (S.chartTab !== "minute") p.set("chart", S.chartTab);
  if (S.futTab !== "ALL") p.set("futEx", S.futTab);
  if (S.futProduct) {
    p.set("fut", S.futProduct.product);
    if (S.futProduct.name && S.futProduct.name !== S.futProduct.product) p.set("futName", S.futProduct.name);
  }
  if (S.futChartTab !== "term") p.set("futChart", S.futChartTab);
  const qs = p.toString();
  history.replaceState(null, "", (qs ? "?" + qs : location.pathname) + location.hash);
}

function focusSelector(id) {
  const a = document.activeElement;
  if (!a || !a.closest || !a.closest("#" + id)) return null;
  const ds = a.dataset || {};
  if (ds.del) return `[data-del="${CSS.escape(ds.del)}"]`;
  if (ds.sym) return `tr[data-sym="${CSS.escape(ds.sym)}"]`;
  if (ds.prod) return `tr[data-prod="${CSS.escape(ds.prod)}"]`;
  if (ds.id) return `[data-id="${CSS.escape(ds.id)}"]`;
  return null;
}
function restoreFocus(id, sel) {
  if (!sel) return;
  const el = $(id).querySelector(sel);
  if (el) el.focus({ preventScroll: true });
}
function keepFocus(id, render) {
  const sel = focusSelector(id);
  render();
  restoreFocus(id, sel);
}

/* ---------------- 顶栏：时钟/阶段/数据链路 ---------------- */
const clockTimer = setInterval(() => {
  $("clock").textContent = CLOCK_FMT.format(new Date());
}, 1000);
$("clock").textContent = CLOCK_FMT.format(new Date());

function setFeedErr(key, msg) {
  if (msg) S.errors[key] = msg; else delete S.errors[key];
  if (S.market) renderTopStatus(S.market);
}

function renderTopStatus(m) {
  const errTxt = Object.values(S.errors).length ? " · ⚠ " + [...new Set(Object.values(S.errors))].join("；") : "";
  $("stTime").textContent = "行情时间 " + fmtTime(m.indices && Object.values(m.indices)[0] ? Object.values(m.indices)[0].time : "") + " · 期货 " + S.futRows.length + "个主连" + errTxt;
}

/* ---------------- 指数条 ---------------- */
function renderIndices(m) {
  const wrap = $("idxCards");
  const order = ["sh000001", "sz399001", "sz399006", "sh000688", "sh000300", "sh000905", "sh000852"];
  const idx = m.indices || {};
  wrap.innerHTML = "";
  for (const c of order) {
    const q = idx[c];
    const card = document.createElement("div");
    card.className = "idx-card";
    if (!q) { card.innerHTML = '<div class="n">—</div>'; wrap.appendChild(card); continue; }
    const k = cls(q.pct);
    card.innerHTML = `
      <div class="n">${q.name}</div>
      <div class="v ${k}">${fmtP(q.price)}</div>
      <div class="s ${k}">${pctStr(q.pct)} · ${fmtAmt(q.amount)}</div>`;
    wrap.appendChild(card);
  }
  const b = m.breadth;
  if (b && b.up != null) {
    const flat = b.flat == null ? 0 : b.flat;
    $("brUp").textContent = "涨 " + b.up;
    $("brDown").textContent = "跌 " + b.down;
    $("brFlat").textContent = "平 " + (b.flat == null ? "—" : b.flat)
      + (b.limit_up != null ? " · 涨停" + b.limit_up + "/跌停" + b.limit_down : "");
    const tot = Math.max(1, b.up + b.down + flat);
    $("brBarUp").style.width = (b.up / tot * 100).toFixed(1) + "%";
    $("brBarFlat").style.width = (flat / tot * 100).toFixed(1) + "%";
    $("brBarDown").style.width = (b.down / tot * 100).toFixed(1) + "%";
  }
  let ta = 0;
  if (idx.sh000001) ta += idx.sh000001.amount || 0;
  if (idx.sz399001) ta += idx.sz399001.amount || 0;
  $("totalAmount").textContent = fmtAmt(ta);
}

/* ---------------- 自选表 ---------------- */
function renderWatchlist(m) {
  keepFocus("watchWrap", () => {
    const wl = m.watchlist || {};
    const order = Object.keys(wl);
    const cols = `<thead><tr><th>名称 / 代码</th><th>现价</th><th>涨跌</th><th>涨跌幅</th><th>成交额</th><th>换手</th><th>总市值</th><th><span class="sr-only">操作</span></th></tr></thead>`;
    const rows = order.map((c) => {
      const q = wl[c];
      if (!q) return "";
      const k = cls(q.pct);
      return `<tr data-sym="${c}" tabindex="0" class="${S.selected === c ? "sel" : ""}">
        <td class="nm"><b>${q.name}</b><span>${q.code}</span></td>
        <td class="${k}">${fmtP(q.price)}</td>
        <td class="${k}">${signed(q.change)}</td>
        <td class="${k}">${pctStr(q.pct)}</td>
        <td>${fmtAmt(q.amount)}</td>
        <td>${q.turnover != null ? nfFixed(2).format(q.turnover) + "%" : "—"}</td>
        <td>${q.total_mv != null ? nfFixed(0).format(q.total_mv) + "亿" : "—"}</td>
        <td><button type="button" class="op-btn" data-del="${c}" aria-label="从自选移除 ${q.name}" title="从自选移除">×</button></td>
      </tr>`;
    }).filter(Boolean).join("");
    if (!rows) {
      $("watchWrap").innerHTML = '<div class="empty">自选为空，在上方搜索代码或名称添加自选</div>';
      return;
    }
    $("watchWrap").innerHTML = `<table class="tk">${cols}<tbody>${rows}</tbody></table>`;
    document.querySelectorAll("#watchWrap tr[data-sym]").forEach((tr) => {
      const act = () => selectStock(tr.dataset.sym);
      tr.onclick = (e) => {
        if (e.target.closest("[data-del]")) return;
        act();
      };
      tr.onkeydown = (e) => {
        if (e.target !== tr) return;
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); }
      };
    });
    document.querySelectorAll("#watchWrap [data-del]").forEach((el) => {
      el.onclick = async (e) => {
        e.stopPropagation();
        const q = wl[el.dataset.del];
        if (!confirm("从自选移除 " + (q ? q.name : el.dataset.del) + "？")) return;
        try {
          await api("/api/watchlist?symbol=" + el.dataset.del, { method: "DELETE" });
          toast("已从自选移除");
          refreshMarket();
        } catch (err) {
          toast("移除失败：" + err.message + "，请稍后重试");
        }
      };
    });
  });
}

/* ---------------- 个股详情 ---------------- */
function selectStock(sym) {
  S.selected = sym;
  const wl = (S.market && S.market.watchlist) || {};
  if (wl[sym]) $("detailTitle").textContent = wl[sym].name + " " + wl[sym].code;
  else $("detailTitle").textContent = sym;
  syncUrl();
  loadDetailQuote();
  loadChart();
  refreshMarket();
}

async function loadDetailQuote() {
  if (!S.selected) return;
  try {
    const d = await api("/api/stock/depth?symbol=" + S.selected);
    const q = d[S.selected];
    if (!q) return;
    const prev = q.prev_close || 1;
    const chg = q.price - prev, pct = (q.price / prev - 1) * 100;
    const k = cls(pct);
    $("detailQuote").innerHTML = `
      <span class="dq-big ${k}">${fmtP(q.price)}</span>
      <span class="dq-item ${k}">${signed(chg)} / ${pctStr(pct)}</span>
      <span class="dq-item">今开<b>${fmtP(q.open)}</b></span>
      <span class="dq-item">最高<b class="up">${fmtP(q.high)}</b></span>
      <span class="dq-item">最低<b class="down">${fmtP(q.low)}</b></span>
      <span class="dq-item">昨收<b>${fmtP(q.prev_close)}</b></span>
      <span class="dq-item">成交量<b>${fmtVol(q.volume)}</b></span>
      <span class="dq-item">成交额<b>${fmtAmt(q.amount)}</b></span>
      <span class="dq-item">时间<b>${q.date} ${q.time}</b></span>`;
    setFeedErr("detail", "");
  } catch (e) { setFeedErr("detail", "个股详情更新失败，稍后重试"); }
}

function maCalc(klines, n) {
  const out = [];
  for (let i = 0; i < klines.length; i++) {
    if (i < n - 1) { out.push(null); continue; }
    let s = 0;
    for (let j = i - n + 1; j <= i; j++) s += klines[j].close;
    out.push(+(s / n).toFixed(2));
  }
  return out;
}

function renderCandle(id, klines) {
  const c = chart(id);
  const dates = klines.map((x) => x.t);
  const ohlc = klines.map((x) => [x.open, x.close, x.low, x.high]);
  const vols = klines.map((x) => x.vol);
  const ma = (n) => maCalc(klines, n);
  c.setOption({
    animation: false,
    aria: { enabled: true },
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    tooltip: {
      trigger: "axis", backgroundColor: "#161c26", borderColor: "#2a3547",
      textStyle: { color: "#c8d3e0", fontSize: 11 },
    },
    grid: [{ left: 8, right: 56, top: 8, height: "58%" }, { left: 8, right: 56, top: "72%", height: "20%" }],
    xAxis: [
      { type: "category", data: dates, gridIndex: 0, ...AXIS, boundaryGap: true, axisLabel: { show: false } },
      { type: "category", data: dates, gridIndex: 1, ...AXIS, axisLabel: { color: "#7d8b9e", fontSize: 9 } },
    ],
    yAxis: [
      { scale: true, gridIndex: 0, ...AXIS },
      { gridIndex: 1, ...AXIS, axisLabel: { show: false }, splitLine: { show: false } },
    ],
    dataZoom: [{ type: "inside", xAxisIndex: [0, 1], start: Math.max(0, 100 - Math.min(100, 60 / klines.length * 100)) }],
    series: [
      { type: "candlestick", data: ohlc, xAxisIndex: 0, yAxisIndex: 0,
        itemStyle: { color: RED, color0: GREEN, borderColor: RED, borderColor0: GREEN } },
      { name: "MA5", type: "line", data: ma(5), xAxisIndex: 0, yAxisIndex: 0, showSymbol: false, lineStyle: { width: 1, color: "#FF9933" } },
      { name: "MA10", type: "line", data: ma(10), xAxisIndex: 0, yAxisIndex: 0, showSymbol: false, lineStyle: { width: 1, color: "#e06c9f" } },
      { name: "MA20", type: "line", data: ma(20), xAxisIndex: 0, yAxisIndex: 0, showSymbol: false, lineStyle: { width: 1, color: "#5b9bd5" } },
      { type: "bar", data: vols, xAxisIndex: 1, yAxisIndex: 1,
        itemStyle: { color: (p) => (ohlc[p.dataIndex][1] >= ohlc[p.dataIndex][0] ? "rgba(246,70,93,.5)" : "rgba(46,189,133,.5)") } },
    ],
  }, true);
}

async function loadChart() {
  if (!S.selected) return;
  const id = "stockChart";
  if (S.chartTab === "minute") {
    try {
      const m = await api("/api/stock/minute?symbol=" + S.selected);
      const pts = m.points;
      const labels = pts.map((p) => {
        const t = String(p.t);
        if (/^\d{4}$/.test(t)) return t.slice(0, 2) + ":" + t.slice(2);
        return t.slice(-5);
      });
      const prices = pts.map((p) => p.price);
      let cv = 0, ca = 0;
      const avg = pts.map((p) => { cv += p.vol; ca += p.amount || 0; return cv > 0 ? +(ca / (cv * 100)).toFixed(2) : p.price; });
      let prevV = 0;
      const vols = pts.map((p) => { const d = p.vol - prevV; prevV = p.vol; return d; });
      const pc = m.prev_close || prices[0];
      const ch = chart(id);
      ch.setOption({
        animation: false,
        aria: { enabled: true },
        tooltip: { trigger: "axis", backgroundColor: "#161c26", borderColor: "#2a3547", textStyle: { color: "#c8d3e0", fontSize: 11 },
          formatter: (ps) => ps[0].axisValue + "<br>" + ps.map((p) => p.seriesName + ": " + p.value).join("<br>") },
        legend: { textStyle: { color: "#7d8b9e", fontSize: 10 }, top: 0, right: 8, itemWidth: 12 },
        grid: [{ left: 8, right: 52, top: 20, height: "56%" }, { left: 8, right: 52, top: "80%", height: "16%" }],
        xAxis: [
          { type: "category", data: labels, ...AXIS, boundaryGap: false, axisLabel: { show: false } },
          { type: "category", data: labels, gridIndex: 1, ...AXIS },
        ],
        yAxis: [
          { scale: true, ...AXIS, axisLabel: { color: (v) => col(v - pc), fontSize: 10, formatter: (v) => fmtP(v) } },
          { gridIndex: 1, ...AXIS, axisLabel: { show: false }, splitLine: { show: false } },
        ],
        series: [
          { name: "价格", type: "line", data: prices, showSymbol: false, lineStyle: { width: 1.4, color: "#5b9bd5" },
            areaStyle: { color: { type: "linear", x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: "rgba(91,155,213,.25)" }, { offset: 1, color: "rgba(91,155,213,0)" }] } },
            markLine: { silent: true, symbol: "none", label: { color: "#7d8b9e", fontSize: 9, formatter: (p) => fmtP(p.value) },
              lineStyle: { type: "dashed", color: "#7d8b9e" }, data: [{ yAxis: pc }] } },
          { name: "均价", type: "line", data: avg, showSymbol: false, lineStyle: { width: 1, color: GOLD } },
          { name: "成交量", type: "bar", data: vols, xAxisIndex: 1, yAxisIndex: 1,
            itemStyle: { color: (p) => (prices[p.dataIndex] >= (pts[p.dataIndex - 1] ? pts[p.dataIndex - 1].price : pc) ? "rgba(246,70,93,.55)" : "rgba(46,189,133,.55)") } },
        ],
      }, true);
      hideChartMsg(id);
    } catch (e) {
      showChartMsg(id, "分时数据加载失败：" + e.message + "，稍后自动重试");
    }
  } else {
    try {
      const k = await api(`/api/stock/kline?symbol=${S.selected}&freq=${S.chartTab}`);
      if (!k.length) throw new Error("无数据");
      renderCandle(id, k);
      hideChartMsg(id);
    } catch (e) {
      showChartMsg(id, "K线加载失败：" + e.message + "，请稍后重试或切换周期");
    }
  }
}

/* ---------------- 板块热力 + 榜单 ---------------- */
function heatColor(pct) {
  const t = Math.max(-1, Math.min(1, pct / 3));
  if (t >= 0) {
    return `rgb(${Math.round(28 + t * 150)},${Math.round(35 - t * 12)},${Math.round(48 - t * 30)})`;
  }
  return `rgb(${Math.round(28 - t * 20)},${Math.round(35 + t * 40)},${Math.round(48 - t * 12)})`;
}

function showChartMsg(id, msg) {
  const el = $(id);
  charts[id] && charts[id].clear();
  let ph = el.querySelector(".ph");
  if (!ph) {
    ph = document.createElement("div");
    ph.className = "empty ph";
    ph.style.cssText = "position:absolute;inset:0;display:flex;align-items:center;justify-content:center;pointer-events:none";
    el.appendChild(ph);
  }
  ph.textContent = msg;
}
function hideChartMsg(id) {
  const ph = $(id).querySelector(".ph");
  if (ph) ph.remove();
}

function renderTreemap(rows) {
  const c = chart("sectorTreemap");
  if (!rows.length) { showChartMsg("sectorTreemap", "板块数据加载中…"); return; }
  hideChartMsg("sectorTreemap");
  const data = rows
    .filter((r) => r.amount > 0)
    .sort((a, b) => b.amount - a.amount)
    .slice(0, 60)
    .map((r) => ({
      name: r.name,
      value: r.amount,
      pct: r.pct,
      itemStyle: { color: heatColor(r.pct), borderColor: "#0a0d12", borderWidth: 1 },
      leader: r.leader_name, count: r.count,
    }));
  chart("sectorTreemap").setOption({
    animation: false,
    aria: { enabled: true },
    tooltip: { backgroundColor: "#161c26", borderColor: "#2a3547", textStyle: { color: "#c8d3e0", fontSize: 11 },
      formatter: (p) => `${p.name}<br>涨跌 <b style="color:${col(p.data.pct)}">${pctStr(p.data.pct)}</b><br>成交 ${fmtAmt(p.value)}${p.data.count ? "<br>成员 " + p.data.count + " 家" : ""}${p.data.leader ? "<br>领涨 " + p.data.leader : ""}` },
    series: [{
      type: "treemap", roam: false, nodeClick: false, breadcrumb: { show: false },
      width: "100%", height: "100%", top: 0,
      label: { show: true, formatter: (p) => `{n|${p.name}}\n{v|${pctStr(p.data.pct)}}`,
        rich: { n: { fontSize: 10, color: "#dbe4ee", lineHeight: 14 }, v: { fontSize: 10, fontFamily: "monospace", lineHeight: 13, color: "#fff" } } },
      upperLabel: { show: false },
      data,
    }],
  }, true);
}

function renderSectorList() {
  keepFocus("sectorList", () => {
    const el = $("sectorList");
    if (S.rankTab === "sector") {
      const rows = (S.sectorRows[S.sectorKind] || []).sort((a, b) => b.pct - a.pct);
      if (!rows.length) { el.innerHTML = '<div class="empty">暂无板块数据，稍候自动加载</div>'; return; }
      el.innerHTML = `<table class="tk"><thead><tr><th>板块</th><th>涨跌%</th><th>成交额</th><th>领涨股</th></tr></thead><tbody>` +
        rows.map((r) => `<tr><td class="nm"><b>${r.name}</b></td>
          <td class="${cls(r.pct)}">${pctStr(r.pct)}</td>
          <td>${fmtAmt(r.amount)}</td>
          <td class="nm"><b>${r.leader_name || "—"}</b><span>${r.leader_pct != null ? pctStr(r.leader_pct) : ""}</span></td></tr>`).join("") +
        `</tbody></table>`;
    } else {
      const rows = S.rankCache[S.rankTab] || [];
      if (!rows.length) { el.innerHTML = '<div class="empty">暂无榜单数据，稍候自动加载</div>'; return; }
      el.innerHTML = `<table class="tk"><thead><tr><th>名称 / 代码</th><th>现价</th><th>涨跌幅</th><th>成交额</th></tr></thead><tbody>` +
        rows.map((r) => `<tr data-sym="${r.symbol}" tabindex="0"><td class="nm"><b>${r.name}</b><span>${r.code}</span></td>
          <td class="${cls(r.pct)}">${fmtP(r.price)}</td>
          <td class="${cls(r.pct)}">${pctStr(r.pct)}</td>
          <td>${fmtAmt(r.amount)}</td></tr>`).join("") +
        `</tbody></table>`;
      el.querySelectorAll("tr[data-sym]").forEach((tr) => {
        const act = () => { addWatch(tr.dataset.sym, true); };
        tr.onclick = act;
        tr.onkeydown = (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); }
        };
      });
    }
  });
}

async function loadRankings() {
  if (S.rankTab !== "sector") {
    const kind = S.rankTab;
    try {
      const d = await api("/api/rankings?kind=" + kind);
      S.rankCache[kind] = d.rows || [];
      setFeedErr("rank", "");
      renderSectorList();
    } catch (e) { setFeedErr("rank", "榜单更新失败，稍后重试"); }
  }
}

async function loadSectors() {
  try {
    const d = await api("/api/sectors?kind=" + S.sectorKind);
    S.sectorRows[S.sectorKind] = d.rows || [];
    setFeedErr("sector", "");
    renderTreemap(S.sectorRows[S.sectorKind]);
    renderSectorList();
  } catch (e) { setFeedErr("sector", "板块数据加载失败，稍后重试"); }
}

/* ---------------- 期货 ---------------- */
const FUT_TABS = [["ALL", "全部"], ["SHFE", "上期所"], ["DCE", "大商所"], ["CZCE", "郑商所"], ["INE", "能源"], ["GFEX", "广期"], ["CFFEX", "中金所"]];

function renderFutTabs() {
  $("futTabs").innerHTML = FUT_TABS.map(([k, n]) =>
    `<button type="button" data-k="${k}" class="${S.futTab === k ? "on" : ""}" aria-pressed="${S.futTab === k}">${n}</button>`).join("");
  $("futTabs").querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      S.futTab = b.dataset.k;
      renderFutTabs();
      renderFutTable();
      syncUrl();
    };
  });
}

function renderFutTable() {
  keepFocus("futTable", () => {
    const rows = S.futRows.filter((r) => S.futTab === "ALL" || r.exchange === S.futTab);
    if (!rows.length) {
      $("futTable").innerHTML = '<div class="empty">暂无期货数据，稍候自动加载</div>';
      return;
    }
    const cols = `<thead><tr><th>品种 / 合约</th><th>最新</th><th>涨跌%</th><th>成交量</th><th>持仓</th><th>增仓</th></tr></thead>`;
    const body = rows.slice(0, 90).map((r) => {
      const k = cls(r.pct);
      return `<tr data-prod="${r.product}" data-name="${r.product_name}" data-ex="${r.exchange}" tabindex="0" class="${S.futProduct && S.futProduct.product === r.product ? "sel" : ""}">
        <td class="nm"><b>${r.product_name}</b><span>${r.code.toUpperCase()}</span></td>
        <td class="${k}">${fmtP(r.price)}</td>
        <td class="${k}">${pctStr(r.pct)}</td>
        <td>${fmtVol(r.volume)}</td>
        <td>${fmtVol(r.open_interest)}</td>
        <td class="${cls(r.oi_change)}">${signed(r.oi_change, 0)}</td>
      </tr>`;
    }).join("");
    $("futTable").innerHTML = `<table class="tk">${cols}<tbody>${body}</tbody></table>`;
    $("futTable").querySelectorAll("tr[data-prod]").forEach((tr) => {
      const act = () => selectFut(tr.dataset.prod, tr.dataset.name);
      tr.onclick = act;
      tr.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); }
      };
    });
  });
}

function selectFut(prod, name) {
  S.futProduct = { product: prod, name: name };
  $("termTitle").textContent = (name || prod) + " · 期限结构";
  syncUrl();
  loadFutChart();
  renderFutTable();
}

async function loadFutures() {
  try {
    const d = await api("/api/futures");
    S.futRows = d.main_rows || [];
    $("futUpdated").textContent = "合约 " + S.futRows.length + " · " + (d.source || "").replace("eastmoney-", "") + " ✓";
    setFeedErr("fut", "");
    renderFutTable();
    buildAlertTargets();
    if (S.futProduct && !S.futInitialized) {
      S.futInitialized = true;
      const row = S.futRows.find((x) => x.product === S.futProduct.product);
      if (row && row.product_name !== S.futProduct.name) selectFut(row.product, row.product_name);
      else loadFutChart();
    }
  } catch (e) { setFeedErr("fut", "期货数据加载失败，稍后重试"); }
}

async function loadFutChart() {
  if (!S.futProduct) return;
  const id = "futChart";
  const { product } = S.futProduct;
  if (S.futChartTab === "term") {
    try {
      const t = await api("/api/futures/term?product=" + product);
      $("termTitle").textContent = t.product_name + " · 期限结构 (" + t.exchange_cn + ")";
      const months = t.contracts.map((c) => c.month);
      const prices = t.contracts.map((c) => c.price);
      const ois = t.contracts.map((c) => c.open_interest);
      chart(id).setOption({
        animation: false,
        aria: { enabled: true },
        tooltip: { trigger: "axis", backgroundColor: "#161c26", borderColor: "#2a3547", textStyle: { color: "#c8d3e0", fontSize: 11 },
          formatter: (ps) => { const i = ps[0].dataIndex, c = t.contracts[i];
            return c.month + "合约<br>价格 " + fmtP(c.price) + " (" + pctStr(c.pct) + ")<br>成交 " + fmtVol(c.volume) + " · 持仓 " + fmtVol(c.open_interest); } },
        legend: { textStyle: { color: "#7d8b9e", fontSize: 10 }, top: 0, right: 8, itemWidth: 12 },
        grid: { left: 8, right: 8, top: 22, bottom: 4, containLabel: true },
        xAxis: { type: "category", data: months, ...AXIS, boundaryGap: true },
        yAxis: [
          { scale: true, ...AXIS },
          { ...AXIS, splitLine: { show: false }, axisLabel: { show: false } },
        ],
        series: [
          { name: "价格", type: "line", data: prices, symbol: "circle", symbolSize: 6,
            lineStyle: { width: 1.6, color: "#5b9bd5" }, itemStyle: { color: "#5b9bd5" },
            label: { show: true, position: "top", fontSize: 9, color: "#9fb0c3", fontFamily: "monospace", formatter: (p) => fmtP(p.value) },
            markPoint: { symbolSize: 34, label: { fontSize: 9, color: "#10141c", fontWeight: "bold" },
              data: [{ type: "max", name: "主力" }] } },
          { name: "持仓", type: "bar", yAxisIndex: 1, data: ois, barWidth: "30%", itemStyle: { color: "rgba(240,185,11,.25)" } },
        ],
      }, true);
      hideChartMsg(id);
    } catch (e) {
      showChartMsg(id, "期限结构加载失败：" + e.message + "，请稍后重试或切换品种");
    }
  } else {
    try {
      const k = await api(`/api/futures/kline?product=${product}&freq=${S.futChartTab}`);
      if (!k.length) throw new Error("无数据");
      renderCandle(id, k);
      hideChartMsg(id);
    } catch (e) {
      showChartMsg(id, "期货K线加载失败：" + e.message + "，请稍后重试或切换周期");
    }
  }
}

/* ---------------- 资讯 ---------------- */
function renderNews(rows) {
  if (!rows.length) {
    $("newsList").innerHTML = '<div class="empty">暂无快讯</div>';
    return;
  }
  $("newsList").innerHTML = rows.map((n) => {
    const txt = escHtml(n.text).replace(/【(.{1,14}?)】/, "<b>【$1】</b>");
    return `<div class="news-item"><span class="t">${escHtml(n.time)}</span><span class="x">${txt}</span></div>`;
  }).join("");
}
async function loadNews() {
  try {
    const d = await api("/api/news");
    setFeedErr("news", "");
    renderNews(d.rows || []);
  } catch (e) { setFeedErr("news", "快讯加载失败，稍后重试"); }
}

/* ---------------- 预警 ---------------- */
function buildAlertTargets() {
  const sel = $("alertTarget");
  const cur = sel.value;
  const opts = [];
  const wl = (S.market && S.market.watchlist) || {};
  for (const [sym, q] of Object.entries(wl)) {
    if (q) opts.push(`<option value="stock|${sym}">A股 ${q.name}</option>`);
  }
  for (const r of S.futRows.slice(0, 90)) {
    opts.push(`<option value="fut|${r.product_name}|${r.exchange}">期货 ${r.product_name}</option>`);
  }
  sel.innerHTML = opts.join("");
  if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
}

async function loadAlerts() {
  try {
    const d = await api("/api/alerts");
    setFeedErr("alerts", "");
    const ruleFocus = focusSelector("alertRules");
    $("alertRules").innerHTML = '<div class="al-h">规则 (' + d.rules.length + ')</div>' +
      (d.rules.map((r) => `<div class="al-rule">
        <span class="d"><b>${r.name || r.symbol}</b> ${r.field === "price" ? "现价" : "涨跌幅"} ${r.op} <b class="num">${r.value}</b></span>
        <span class="meta">${r.last_triggered ? "触发" + r.count + "次" : "未触发"}</span>
        <button type="button" class="op-btn" data-id="${r.id}" aria-label="删除预警规则" title="删除预警规则">×</button></div>`).join("") || '<div class="al-h">暂无规则，在上方添加</div>');
    restoreFocus("alertRules", ruleFocus);
    $("alertRules").querySelectorAll("[data-id]").forEach((el) => {
      el.onclick = async () => {
        if (!confirm("删除该预警规则？")) return;
        try {
          await api("/api/alerts/" + el.dataset.id, { method: "DELETE" });
          loadAlerts();
        } catch (err) {
          toast("删除预警失败：" + err.message + "，请稍后重试");
        }
      };
    });
    const trig = d.triggered || [];
    $("alertTrig").innerHTML = '<div class="al-h">触发记录</div>' +
      (trig.map((t, i) => `<div class="al-trig${i === 0 ? " latest" : ""}"><span class="ts">${escHtml(t.ts)}</span><span class="msg">${escHtml(t.msg)}</span></div>`).join("") || '<div class="al-h">暂无触发</div>');
    const key = trig.length ? trig[0].ts + "|" + trig[0].symbol : "";
    if (key && key !== S.lastTrigKey) {
      S.lastTrigKey = key;
      toast("<b>⚠ 预警触发</b><br>" + trig[0].msg, 12000);
      beep();
    }
  } catch (e) { setFeedErr("alerts", "预警规则加载失败，稍后重试"); }
}

function beep() {
  try {
    const ac = new (window.AudioContext || window.webkitAudioContext)();
    const o = ac.createOscillator(), g = ac.createGain();
    o.connect(g); g.connect(ac.destination);
    o.frequency.value = 880; o.type = "sine";
    g.gain.setValueAtTime(0.12, ac.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ac.currentTime + 0.25);
    o.start(); o.stop(ac.currentTime + 0.26);
    setTimeout(() => { o2(ac); }, 320);
    function o2(a) {
      const x = a.createOscillator(), gg = a.createGain();
      x.connect(gg); gg.connect(a.destination);
      x.frequency.value = 1170; x.type = "sine";
      gg.gain.setValueAtTime(0.12, a.currentTime);
      gg.gain.exponentialRampToValueAtTime(0.001, a.currentTime + 0.25);
      x.start(); x.stop(a.currentTime + 0.26);
    }
  } catch (e) { /* 无声环境忽略 */ }
}

$("alertForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const targetEl = $("alertTarget");
  const valueEl = $("alertValue");
  if (!targetEl.value) { toast("暂无可选标的，请先添加自选或等待期货数据加载"); return; }
  const tv = targetEl.value.split("|");
  const kind = tv[0];
  const symbol = tv[1];
  const name = kind === "stock" ? (targetEl.selectedOptions[0].textContent.replace("A股 ", "")) : tv[1];
  const value = parseFloat(valueEl.value);
  if (isNaN(value)) {
    valueEl.setAttribute("aria-invalid", "true");
    valueEl.focus();
    toast("请输入有效预警数值，如 10.50");
    return;
  }
  valueEl.removeAttribute("aria-invalid");
  const body = { kind, symbol, name, field: $("alertField").value, op: $("alertOp").value, value };
  const btn = $("alertAdd");
  btn.disabled = true;
  btn.textContent = "添加中…";
  try {
    await api("/api/alerts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    valueEl.value = "";
    toast("预警已添加：监控 " + name + " " + (body.field === "price" ? "现价" : "涨跌幅") + " " + body.op + " " + value);
    loadAlerts();
  } catch (err) {
    toast("添加预警失败：" + err.message + "，请稍后重试");
  } finally {
    btn.disabled = false;
    btn.textContent = "添加预警";
  }
});
$("alertValue").addEventListener("input", () => $("alertValue").removeAttribute("aria-invalid"));

/* ---------------- 搜索 ---------------- */
let searchTimer = null;
function setSearchOpen(open) {
  $("searchDrop").classList.toggle("show", open);
  $("searchInput").setAttribute("aria-expanded", open ? "true" : "false");
  if (!open) {
    S.searchIdx = -1;
    $("searchInput").removeAttribute("aria-activedescendant");
  }
}
$("searchInput").addEventListener("input", (e) => {
  const q = e.target.value.trim();
  clearTimeout(searchTimer);
  S.searchIdx = -1;
  $("searchInput").removeAttribute("aria-activedescendant");
  if (!q) { setSearchOpen(false); return; }
  searchTimer = setTimeout(async () => {
    const el = $("searchDrop");
    try {
      const rows = await api("/api/search?q=" + encodeURIComponent(q));
      if (!rows.length) { setSearchOpen(false); return; }
      const mktName = { sh: "沪", sz: "深", bj: "北" };
      el.innerHTML = rows.map((r, i) => `<div class="sd-item" id="sd-opt-${i}" role="option" aria-selected="false" data-sym="${r.symbol}">
        <span><b>${escHtml(r.name)}</b></span><span class="mkt">${escHtml(r.code)} · ${mktName[r.market] || ""}</span></div>`).join("");
      S.searchIdx = -1;
      $("searchInput").removeAttribute("aria-activedescendant");
      setSearchOpen(true);
      el.querySelectorAll(".sd-item").forEach((item) => {
        item.onclick = async () => {
          setSearchOpen(false);
          $("searchInput").value = "";
          await addWatch(item.dataset.sym);
          selectStock(item.dataset.sym);
        };
      });
    } catch (err) {
      el.innerHTML = '<div class="sd-item" role="option" aria-disabled="true">搜索失败，请稍后重试</div>';
      setSearchOpen(true);
    }
  }, 250);
});
document.addEventListener("click", (e) => {
  if (!e.target.closest(".searchbox")) setSearchOpen(false);
});
$("searchInput").addEventListener("keydown", (e) => {
  const drop = $("searchDrop");
  const list = [...drop.querySelectorAll(".sd-item[data-sym]")];
  if (e.key === "Escape") { setSearchOpen(false); return; }
  if (!list.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    S.searchIdx = e.key === "ArrowDown"
      ? (S.searchIdx + 1) % list.length
      : (S.searchIdx <= 0 ? list.length - 1 : S.searchIdx - 1);
    list.forEach((el, i) => {
      const on = i === S.searchIdx;
      el.classList.toggle("active", on);
      el.setAttribute("aria-selected", on ? "true" : "false");
    });
    $("searchInput").setAttribute("aria-activedescendant", list[S.searchIdx].id);
    list[S.searchIdx].scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter") {
    e.preventDefault();
    (list[S.searchIdx] || list[0]).click();
  }
});

async function addWatch(sym, quiet) {
  try {
    await api("/api/watchlist?symbol=" + sym, { method: "POST" });
    if (!quiet) toast("已加入自选");
    refreshMarket();
  } catch (e) { toast("加入自选失败：" + e.message + "，请稍后重试"); }
}

/* ---------------- 事件绑定 ---------------- */
function setSegActive(id, k) {
  $(id).querySelectorAll("button").forEach((b) => {
    const on = b.dataset.k === k;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}
function bindSeg(id, fn) {
  $(id).querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      setSegActive(id, b.dataset.k);
      fn(b.dataset.k);
      syncUrl();
    };
  });
}
bindSeg("sectorSeg", (k) => { S.sectorKind = k; loadSectors(); });
bindSeg("rankSeg", (k) => { S.rankTab = k; renderSectorList(); loadRankings(); });
bindSeg("chartSeg", (k) => { S.chartTab = k; loadChart(); });
bindSeg("futChartSeg", (k) => { S.futChartTab = k; loadFutChart(); });

/* ---------------- 主轮询 ---------------- */
async function refreshMarket() {
  try {
    const m = await api("/api/market");
    S.market = m;
    setFeedErr("market", "");
    renderIndices(m);
    renderWatchlist(m);
    renderTopStatus(m);
    buildAlertTargets();
  } catch (e) { setFeedErr("market", "行情更新失败，稍后重试"); }
}

function every(ms, fn) { fn(); setInterval(fn, ms); }

every(3500, refreshMarket);
every(6000, () => { if (S.selected) loadDetailQuote(); });
every(15000, () => { if (S.selected && S.chartTab === "minute") loadChart(); });
every(120000, () => { if (S.selected && S.chartTab !== "minute") loadChart(); });
every(25000, loadRankings);
every(35000, loadSectors);
every(5000, loadFutures);
every(20000, () => { if (S.futProduct && S.futChartTab === "term") loadFutChart(); });
every(90000, () => { if (S.futProduct && S.futChartTab !== "term") loadFutChart(); });
every(30000, loadNews);
every(5000, loadAlerts);

/* 启动 */
setSegActive("sectorSeg", S.sectorKind);
setSegActive("rankSeg", S.rankTab);
setSegActive("chartSeg", S.chartTab);
setSegActive("futChartSeg", S.futChartTab);
$("watchWrap").innerHTML = '<div class="empty">加载中…</div>';
$("futTable").innerHTML = '<div class="empty">加载中…</div>';
$("newsList").innerHTML = '<div class="empty">加载中…</div>';
renderFutTabs();
renderSectorList();
refreshMarket();
loadSectors();
loadRankings();
loadFutures();
loadNews();
loadAlerts();
if (S.selected) selectStock(S.selected);
if (S.futProduct) $("termTitle").textContent = (S.futProduct.name || S.futProduct.product) + " · 期限结构";
/* 默认选中第一只自选股 */
setTimeout(() => {
  const wl = (S.market && S.market.watchlist) || {};
  const first = Object.keys(wl)[0];
  if (first && !S.selected) selectStock(first);
  const fr = S.futRows[0];
  if (fr && !S.futProduct) selectFut(fr.product, fr.product_name);
}, 800);
