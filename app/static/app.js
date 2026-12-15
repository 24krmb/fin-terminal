/* ============ A股·期货 本地金融终端 前端逻辑 ============ */
"use strict";

/* ---------------- 工具 ---------------- */
const $ = (id) => document.getElementById(id);
const RED = "#f6465d", GREEN = "#2ebd85", FLAT = "#8b97a8", GOLD = "#FF9933";

function cls(pct) { return pct > 0.0001 ? "up" : pct < -0.0001 ? "down" : "flat"; }
function col(pct) { return pct > 0.0001 ? RED : pct < -0.0001 ? GREEN : FLAT; }

function fmtP(v) {
  if (v == null || isNaN(v)) return "—";
  const a = Math.abs(v);
  const d = a >= 10000 ? 1 : a >= 1000 ? 2 : a >= 100 ? 2 : 3;
  return v.toFixed(d).replace(/\.?0+$/, (m) => (m.includes(".") ? "" : m));
}
function fmtAmt(v) {           // 元 → 中文单位
  if (v == null || isNaN(v) || v <= 0) return "—";
  if (v >= 1e12) return (v / 1e12).toFixed(2) + "万亿";
  if (v >= 1e8) return (v / 1e8).toFixed(2) + "亿";
  if (v >= 1e4) return (v / 1e4).toFixed(1) + "万";
  return v.toFixed(0);
}
function fmtVol(v) {           // 手
  if (v == null || isNaN(v) || v <= 0) return "—";
  if (v >= 1e8) return (v / 1e8).toFixed(2) + "亿";
  if (v >= 1e4) return (v / 1e4).toFixed(1) + "万";
  return v.toFixed(0);
}
function signed(v, d = 2) { return (v > 0 ? "+" : "") + Number(v).toFixed(d); }
function pctStr(v) { return (v > 0 ? "+" : "") + Number(v).toFixed(2) + "%"; }
function fmtTime(t) {
  if (!t) return "—";
  t = String(t);
  if (t.length === 14) return t.slice(8, 10) + ":" + t.slice(10, 12) + ":" + t.slice(12, 14);
  return t;
}

async function api(path, opt) {
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error(r.status + " " + path);
  return r.json();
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
  void el.offsetWidth;
  el.classList.add(c);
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
const S = {
  market: null,
  rankTab: "sector", rankCache: {},
  sectorKind: "industry", sectorRows: { industry: [], concept: [] },
  futTab: "ALL", futRows: [],
  selected: null,            // 选中的个股 symbol
  chartTab: "minute",
  futProduct: null,          // 选中的期货品种 {product, name}
  futChartTab: "term",
  prevValues: {},
  lastTrigKey: "",
};

/* ---------------- 顶栏：时钟/阶段/数据链路 ---------------- */
setInterval(() => {
  const d = new Date();
  $("clock").textContent = [d.getHours(), d.getMinutes(), d.getSeconds()]
    .map((x) => String(x).padStart(2, "0")).join(":");
}, 1000);

function renderTopStatus(m) {
  const ph = m.phase || {};
  const live = ph.stock === "盘中" || ph.futures === "盘中" || ph.futures === "夜盘";
  const b = $("phaseBadge");
  const stockTxt = { "盘中": "A股盘中", "午间休市": "A股午休", "集合竞价": "集合竞价", "收盘竞价": "收盘竞价", "已收盘": "A股收盘", "休市": "A股休市" }[ph.stock] || "A股—";
  const futTxt = { "盘中": "期市盘中", "夜盘": "期市夜盘", "午间休市": "期市午休", "小节休息": "期市休息", "已收盘": "期市收盘" }[ph.futures] || "期市—";
  b.textContent = stockTxt + " · " + futTxt;
  b.className = "badge " + (live ? "live" : "dim");
  const st = m.status || {};
  const okTencent = st.tencent && st.tencent.ok, okSina = st.sina && st.sina.ok;
  const okFut = st.futsseapi && st.futsseapi.ok;
  const parts = [];
  if (okTencent || okSina) parts.push("行情:" + (okTencent ? "腾讯" : "新浪") + "✓");
  if (okFut) parts.push("期货:东财✓");
  if (st["em-breadth"] && st["em-breadth"].ok) parts.push("东财✓");
  const okCnt = Object.values(st).filter((x) => x.ok).length;
  $("stSources").textContent = Object.entries(st).map(([k, v]) => k + (v.ok ? "✓" : "✗")).join("  ");
  $("stTime").textContent = "行情时间 " + fmtTime(m.indices && Object.values(m.indices)[0] ? Object.values(m.indices)[0].time : "") + " · 期货 " + S.futRows.length + "个主连";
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
    $("brUp").textContent = "涨 " + b.up;
    $("brDown").textContent = "跌 " + b.down;
    $("brFlat").textContent = "平 " + b.flat;
    const tot = Math.max(1, b.up + b.down + b.flat);
    $("brBarUp").style.width = (b.up / tot * 100).toFixed(1) + "%";
    $("brBarFlat").style.width = (b.flat / tot * 100).toFixed(1) + "%";
    $("brBarDown").style.width = (b.down / tot * 100).toFixed(1) + "%";
  }
  let ta = 0;
  if (idx.sh000001) ta += idx.sh000001.amount || 0;
  if (idx.sz399001) ta += idx.sz399001.amount || 0;
  $("totalAmount").textContent = fmtAmt(ta);
}

/* ---------------- 自选表 ---------------- */
function renderWatchlist(m) {
  const wl = m.watchlist || {};
  const order = Object.keys(wl);
  const cols = `<tr><th>名称 / 代码</th><th>现价</th><th>涨跌</th><th>涨跌幅</th><th>成交额</th><th>换手</th><th>总市值</th><th></th></tr>`;
  const rows = order.map((c) => {
    const q = wl[c];
    if (!q) return "";
    const k = cls(q.pct);
    return `<tr data-sym="${c}" class="${S.selected === c ? "sel" : ""}">
      <td class="nm"><b>${q.name}</b><span>${q.code}</span></td>
      <td class="${k}">${fmtP(q.price)}</td>
      <td class="${k}">${signed(q.change)}</td>
      <td class="${k}">${pctStr(q.pct)}</td>
      <td>${fmtAmt(q.amount)}</td>
      <td>${q.turnover != null ? q.turnover.toFixed(2) + "%" : "—"}</td>
      <td>${q.total_mv != null ? q.total_mv.toFixed(0) + "亿" : "—"}</td>
      <td><span class="op-btn" data-del="${c}">×</span></td>
    </tr>`;
  }).join("");
  $("watchWrap").innerHTML = `<table class="tk">${cols}<tbody>${rows}</tbody></table>`;
  document.querySelectorAll("#watchWrap tr[data-sym]").forEach((tr) => {
    tr.onclick = (e) => {
      if (e.target.dataset.del) return;
      selectStock(tr.dataset.sym);
    };
  });
  document.querySelectorAll("#watchWrap [data-del]").forEach((el) => {
    el.onclick = async (e) => {
      e.stopPropagation();
      await api("/api/watchlist?symbol=" + el.dataset.del, { method: "DELETE" });
      toast("已从自选移除");
      refreshMarket();
    };
  });
}

/* ---------------- 个股详情 ---------------- */
function selectStock(sym) {
  S.selected = sym;
  const wl = (S.market && S.market.watchlist) || {};
  if (wl[sym]) $("detailTitle").textContent = wl[sym].name + " " + wl[sym].code;
  else $("detailTitle").textContent = sym;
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
  } catch (e) { /* 静默 */ }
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
      showChartMsg(id, "分时数据加载失败：" + e.message);
    }
  } else {
    try {
      const k = await api(`/api/stock/kline?symbol=${S.selected}&freq=${S.chartTab}`);
      if (!k.length) throw new Error("无数据");
      renderCandle(id, k);
      hideChartMsg(id);
    } catch (e) {
      showChartMsg(id, "K线加载失败：" + e.message);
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
  const el = $("sectorList");
  if (S.rankTab === "sector") {
    const rows = (S.sectorRows[S.sectorKind] || []).sort((a, b) => b.pct - a.pct);
    el.innerHTML = `<table class="tk"><tr><th>板块</th><th>涨跌%</th><th>成交额</th><th>领涨股</th></tr><tbody>` +
      rows.map((r) => `<tr><td class="nm"><b>${r.name}</b></td>
        <td class="${cls(r.pct)}">${pctStr(r.pct)}</td>
        <td>${fmtAmt(r.amount)}</td>
        <td class="nm"><b>${r.leader_name || "—"}</b><span>${r.leader_pct != null ? pctStr(r.leader_pct) : ""}</span></td></tr>`).join("") +
      `</tbody></table>`;
  } else {
    const rows = S.rankCache[S.rankTab] || [];
    el.innerHTML = `<table class="tk"><tr><th>名称 / 代码</th><th>现价</th><th>涨跌幅</th><th>成交额</th></tr><tbody>` +
      rows.map((r) => `<tr data-sym="${r.symbol}"><td class="nm"><b>${r.name}</b><span>${r.code}</span></td>
        <td class="${cls(r.pct)}">${fmtP(r.price)}</td>
        <td class="${cls(r.pct)}">${pctStr(r.pct)}</td>
        <td>${fmtAmt(r.amount)}</td></tr>`).join("") +
      `</tbody></table>`;
    el.querySelectorAll("tr[data-sym]").forEach((tr) => {
      tr.onclick = () => { addWatch(tr.dataset.sym, true); };
    });
  }
}

async function loadRankings() {
  if (S.rankTab !== "sector") {
    const kind = S.rankTab;
    try {
      const d = await api("/api/rankings?kind=" + kind);
      S.rankCache[kind] = d.rows || [];
      renderSectorList();
    } catch (e) { /* 静默 */ }
  }
}

async function loadSectors() {
  try {
    const d = await api("/api/sectors?kind=" + S.sectorKind);
    S.sectorRows[S.sectorKind] = d.rows || [];
    renderTreemap(S.sectorRows[S.sectorKind]);
    renderSectorList();
  } catch (e) { /* 静默 */ }
}

/* ---------------- 期货 ---------------- */
const FUT_TABS = [["ALL", "全部"], ["SHFE", "上期所"], ["DCE", "大商所"], ["CZCE", "郑商所"], ["INE", "能源"], ["GFEX", "广期"], ["CFFEX", "中金所"]];

function renderFutTabs() {
  $("futTabs").innerHTML = FUT_TABS.map(([k, n]) =>
    `<button data-k="${k}" class="${S.futTab === k ? "on" : ""}">${n}</button>`).join("");
  $("futTabs").querySelectorAll("button").forEach((b) => {
    b.onclick = () => { S.futTab = b.dataset.k; renderFutTabs(); renderFutTable(); };
  });
}

function renderFutTable() {
  const rows = S.futRows.filter((r) => S.futTab === "ALL" || r.exchange === S.futTab);
  const cols = `<tr><th>品种 / 合约</th><th>最新</th><th>涨跌%</th><th>成交量</th><th>持仓</th><th>增仓</th></tr>`;
  const body = rows.slice(0, 90).map((r) => {
    const k = cls(r.pct);
    return `<tr data-prod="${r.product}" data-name="${r.product_name}" data-ex="${r.exchange}" class="${S.futProduct && S.futProduct.product === r.product ? "sel" : ""}">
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
    tr.onclick = () => selectFut(tr.dataset.prod, tr.dataset.name);
  });
}

function selectFut(prod, name) {
  S.futProduct = { product: prod, name: name };
  $("termTitle").textContent = (name || prod) + " · 期限结构";
  loadFutChart();
  renderFutTable();
}

async function loadFutures() {
  try {
    const d = await api("/api/futures");
    S.futRows = d.main_rows || [];
    $("futUpdated").textContent = "合约 " + S.futRows.length + " · " + (d.source || "").replace("eastmoney-", "") + " ✓";
    renderFutTable();
    buildAlertTargets();
  } catch (e) { /* 静默 */ }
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
      showChartMsg(id, "期限结构加载失败：" + e.message);
    }
  } else {
    try {
      const k = await api(`/api/futures/kline?product=${product}&freq=${S.futChartTab}`);
      if (!k.length) throw new Error("无数据");
      renderCandle(id, k);
      hideChartMsg(id);
    } catch (e) {
      showChartMsg(id, "期货K线加载失败：" + e.message);
    }
  }
}

/* ---------------- 资讯 ---------------- */
function renderNews(rows) {
  $("newsList").innerHTML = rows.map((n) => {
    const txt = n.text.replace(/【(.{1,14}?)】/, "<b>【$1】</b>");
    return `<div class="news-item"><span class="t">${n.time}</span><span class="x">${txt}</span></div>`;
  }).join("");
}
async function loadNews() {
  try { const d = await api("/api/news"); renderNews(d.rows || []); } catch (e) { /* 静默 */ }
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
    $("alertRules").innerHTML = '<div class="al-h">规则 (' + d.rules.length + ')</div>' +
      (d.rules.map((r) => `<div class="al-rule">
        <span class="d"><b>${r.name || r.symbol}</b> ${r.field === "price" ? "现价" : "涨跌幅"} ${r.op} <b class="num">${r.value}</b></span>
        <span class="meta">${r.last_triggered ? "触发" + r.count + "次" : "未触发"}</span>
        <span class="op-btn" data-id="${r.id}">×</span></div>`).join("") || '<div class="al-h">暂无规则，在上方添加</div>');
    $("alertRules").querySelectorAll("[data-id]").forEach((el) => {
      el.onclick = async () => { await api("/api/alerts/" + el.dataset.id, { method: "DELETE" }); loadAlerts(); };
    });
    const trig = d.triggered || [];
    $("alertTrig").innerHTML = '<div class="al-h">触发记录</div>' +
      (trig.map((t) => `<div class="al-trig"><span class="ts">${t.ts}</span><span class="msg">${t.msg}</span></div>`).join("") || '<div class="al-h">暂无触发</div>');
    const key = trig.length ? trig[0].ts + "|" + trig[0].symbol : "";
    if (key && key !== S.lastTrigKey) {
      S.lastTrigKey = key;
      toast("<b>⚠ 预警触发</b><br>" + trig[0].msg);
      beep();
    }
  } catch (e) { /* 静默 */ }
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

$("alertAdd").onclick = async () => {
  const tv = $("alertTarget").value.split("|");
  const kind = tv[0];
  const symbol = kind === "stock" ? tv[1] : tv[1];
  const name = kind === "stock" ? ($("alertTarget").selectedOptions[0].textContent.replace("A股 ", "")) : tv[1];
  const value = parseFloat($("alertValue").value);
  if (isNaN(value)) { toast("请输入预警数值"); return; }
  const body = { kind, symbol, name, field: $("alertField").value, op: $("alertOp").value, value };
  await api("/api/alerts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  $("alertValue").value = "";
  toast("预警已添加：监控 " + name + " " + (body.field === "price" ? "现价" : "涨跌幅") + " " + body.op + " " + value);
  loadAlerts();
};

/* ---------------- 搜索 ---------------- */
let searchTimer = null;
$("searchInput").addEventListener("input", (e) => {
  const q = e.target.value.trim();
  clearTimeout(searchTimer);
  if (!q) { $("searchDrop").classList.remove("show"); return; }
  searchTimer = setTimeout(async () => {
    try {
      const rows = await api("/api/search?q=" + encodeURIComponent(q));
      const el = $("searchDrop");
      if (!rows.length) { el.classList.remove("show"); return; }
      const mktName = { sh: "沪", sz: "深", bj: "北" };
      el.innerHTML = rows.map((r) => `<div class="sd-item" data-sym="${r.symbol}">
        <span><b>${r.name}</b></span><span class="mkt">${r.code} · ${mktName[r.market] || ""}</span></div>`).join("");
      el.classList.add("show");
      el.querySelectorAll(".sd-item").forEach((item) => {
        item.onclick = async () => {
          el.classList.remove("show");
          $("searchInput").value = "";
          await addWatch(item.dataset.sym);
          selectStock(item.dataset.sym);
        };
      });
    } catch (err) { /* 静默 */ }
  }, 250);
});
document.addEventListener("click", (e) => {
  if (!e.target.closest(".searchbox")) $("searchDrop").classList.remove("show");
});
$("searchInput").addEventListener("keydown", async (e) => {
  if (e.key === "Enter") {
    const first = $("searchDrop").querySelector(".sd-item");
    if (first) first.click();
  }
});

async function addWatch(sym, quiet) {
  try {
    await api("/api/watchlist?symbol=" + sym, { method: "POST" });
    if (!quiet) toast("已加入自选");
    refreshMarket();
  } catch (e) { toast("加入自选失败：" + e.message); }
}

/* ---------------- 事件绑定 ---------------- */
function bindSeg(id, fn) {
  $(id).querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      $(id).querySelectorAll("button").forEach((x) => x.classList.remove("on"));
      b.classList.add("on");
      fn(b.dataset.k);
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
    renderIndices(m);
    renderWatchlist(m);
    renderTopStatus(m);
    buildAlertTargets();
  } catch (e) { /* 静默 */ }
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
renderFutTabs();
refreshMarket();
loadSectors();
loadRankings();
loadFutures();
loadNews();
loadAlerts();
/* 默认选中第一只自选股 */
setTimeout(() => {
  const wl = (S.market && S.market.watchlist) || {};
  const first = Object.keys(wl)[0];
  if (first && !S.selected) selectStock(first);
  const fr = S.futRows[0];
  if (fr && !S.futProduct) selectFut(fr.product, fr.product_name);
}, 800);
