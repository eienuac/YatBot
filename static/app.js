"use strict";
/* YatBot web arayüzü: sunucudaki /api/* uçlarını kullanır. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function num(v, d) {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  if (d === undefined) d = Math.abs(v) >= 1 ? 2 : 6;
  return Number(v).toLocaleString("tr-TR", { minimumFractionDigits: Math.min(d, 2), maximumFractionDigits: d });
}
function pct(v, d = 1) {
  if (v === null || v === undefined) return "-";
  const s = (v >= 0 ? "+" : "") + num(v, d);
  return `<span class="${v >= 0 ? "up" : "down"}">%${s}</span>`;
}
function toast(msg, ms = 3500) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}
async function api(path, opts = {}) {
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
    opts.headers = { "Content-Type": "application/json" };
  }
  const r = await fetch(path, opts);
  let j = {};
  try { j = await r.json(); } catch (_) { /* boş cevap */ }
  if (r.status === 401) { location.href = "/login"; throw new Error("Giriş gerekli"); }
  if (!r.ok) throw new Error(j.detail || j.error || `Hata (${r.status})`);
  return j;
}
async function busy(btn, fn) {
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Bekle…";
  try { return await fn(); } catch (e) { toast("⚠️ " + e.message, 6000); } finally { btn.disabled = false; btn.textContent = old; }
}

/* ---------------- sekmeler ---------------- */
function showTab(name) {
  $$("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$("section.tab").forEach((s) => s.classList.toggle("hidden", s.id !== "tab-" + name));
  if (name === "pozisyon") loadPositions();
  if (name === "alarm") loadAlerts();
  if (name === "analiz") resizeCharts();
  if (name === "sim") loadSim();
}
$$("nav button").forEach((b) => b.addEventListener("click", () => { showTab(b.dataset.tab); history.replaceState(null, "", "#" + b.dataset.tab); }));

/* ---------------- etiketler ---------------- */
const VERDICT = {
  uygun: ["ok", "✅ Uygun"], piyasa: ["warn", "🟡 Piyasa bekle"], teyit: ["warn", "🟡 Teyit bekliyor"],
  izle: ["info", "🟠 1 şart eksik"], yok: ["", "❌ Uygun değil"], veri: ["", "❔ Veri yetersiz"],
};
const verdictPill = (v) => `<span class="pill ${VERDICT[v][0]}">${VERDICT[v][1]}</span>`;
const regimePill = (r) => {
  const cls = { yukselen: "ok", dusen: "bad", yatay: "info", karisik: "warn" }[r.key] || "";
  return `<span class="pill ${cls}">${esc(r.label)}</span>`;
};

/* ================================================================ FIRSATLAR */
let SCAN = null;
let scanError = "";
let scanAgeTimer;
let sortKey = null, sortDir = 1;
const ORDER = { uygun: 0, piyasa: 1, teyit: 2, izle: 3, yok: 4, veri: 5 };
const RORDER = { yukselen: 0, karisik: 1, yatay: 2, dusen: 3 };

function renderScanStatus() {
  clearTimeout(scanAgeTimer);
  const warnings = [];
  if (scanError) warnings.push(scanError);
  if (SCAN) {
    const untilStale = SCAN.stale_after * 1000 - Date.now();
    if (untilStale <= 0) warnings.push("Eski tarama · sonuçlar 30 dakikadan önce alındı. Yenilemek için Tara’ya bas.");
    else scanAgeTimer = setTimeout(renderScanStatus, untilStale);
    if (SCAN.failed) warnings.push(`${SCAN.failed} sembolün kapanmış mum verisi alınamadı.`);
    const insufficient = SCAN.rows.filter((row) => row.verdict === "veri").length;
    if (insufficient) warnings.push(`${insufficient} sembolün geçmişi geri çekilme analizi için yetersiz.`);
    warnings.push(...SCAN.issues);
  }
  $("#scan-status").innerHTML = warnings.map((msg) => `<div class="banner warn small">⚠️ ${esc(msg)}</div>`).join("");
}

async function runScan(refresh) {
  const select = $("#scan-scope");
  const scope = select.value;
  const scopeName = select.selectedOptions[0].text;
  const info = $("#scan-info");
  const previousInfo = info.textContent;
  info.textContent = "Taranıyor… (10-30 sn)";
  select.disabled = true;
  try {
    await busy($("#scan-btn"), async () => {
      try {
        SCAN = await api(`/api/scan?scope=${scope}&refresh=${refresh ? 1 : 0}`);
      } catch (e) {
        scanError = SCAN ? `Tarama başarısız. Önceki sonuç gösteriliyor. ${e.message}` : `Tarama başarısız. ${e.message}`;
        info.textContent = previousInfo;
        renderScanStatus();
        return;
      }
      scanError = "";
      const days = Object.entries(SCAN.closed_days).map(([market, day]) => `${market === "bist" ? "BIST" : "Kripto"} ${day}`);
      info.textContent = `${scopeName} · Son tarama ${SCAN.time} · ${SCAN.rows.length} sembol` +
        (SCAN.cached ? " · kayıtlı sonuç" : ` · ${SCAN.seconds} sn`) +
        (days.length ? ` · Son kullanılan kapanış ${days.join(" / ")}` : "");
      renderScanStatus();
      renderScan();
    });
  } finally {
    select.disabled = false;
  }
}
$("#scan-btn").addEventListener("click", () => runScan(true));
$("#scan-scope").addEventListener("change", () => runScan(false));
$("#scan-search").addEventListener("input", renderScanTable);
$("#scan-filter").addEventListener("change", renderScanTable);
$$("#scan-table th[data-k]").forEach((th) => th.addEventListener("click", () => {
  sortDir = sortKey === th.dataset.k ? -sortDir : 1;
  sortKey = th.dataset.k;
  renderScanTable();
}));

function line(r, kind) {
  const u = esc(r.unit);
  const parts = kind === "k"
    ? [`stop ${pct(r.bo_stop_pct)}`]
    : [`stop ${pct(r.stop_pct)}`, r.target_pct != null ? `ilk direnç ${pct(r.target_pct)}` : "üstte direnç yok",
       r.rr ? `R/R 1:${num(r.rr, 1)}` : ""];
  if (r.rs !== null && kind !== "k") parts.push(r.rs ? "💪 endeksten güçlü" : "🐢 endeksten zayıf");
  if (r.mom != null) parts.push(`momentum ${r.mom}/8` + (r.market === "bist" && r.mom < 4 ? " ⚠️ zayıf" : ""));
  return `<li class="click" data-s="${esc(r.symbol)}"><span class="ico">${kind === "k" ? "🚀" : "📉"}</span>
    <div class="body"><b>${esc(r.symbol)}</b> <span class="num">${num(r.price)}${u}</span>
    <div class="detail">${parts.filter(Boolean).join(" · ")}</div></div></li>`;
}

function renderScan() {
  const rows = SCAN.rows;
  const m = SCAN.market;
  $("#scan-market").innerHTML = m
    ? `<div class="banner ${m.ok ? "ok" : "warn"}">${m.ok ? "✅" : "⚠️"} Piyasa filtresi (BIST): ${esc(m.detail)}${m.ok ? "" : "<br><span class='small'>BIST geri çekilme sinyalleri bekletiliyor.</span>"}</div>`
    : "";
  const cnt = (f) => rows.filter(f).length;
  const reg = (k) => cnt((r) => r.regime.key === k);
  $("#scan-summary").innerHTML = [
    ["Geri çekilme uygun", cnt((r) => r.verdict === "uygun")], ["Günlük kırılım", cnt((r) => r.breakout)],
    ["Piyasa / teyit bekleyen", cnt((r) => r.verdict === "piyasa" || r.verdict === "teyit")],
    ["1 şart eksik", cnt((r) => r.verdict === "izle")],
    ["📈 Yükselen trend", reg("yukselen")], ["📉 Düşen trend", reg("dusen")],
  ].map(([k, v]) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  const byMom = (a, b) => (b.mom ?? -1) - (a.mom ?? -1);
  const u = rows.filter((r) => r.verdict === "uygun").sort((a, b) => byMom(a, b) || (b.rr || 99) - (a.rr || 99));
  const k = rows.filter((r) => r.breakout).sort(byMom);
  $("#list-uygun").innerHTML = u.length ? `<ul class="list">${u.map((r) => line(r, "g")).join("")}</ul>` : `<p class="empty">Şu an yok.</p>`;
  $("#list-kirilim").innerHTML = k.length ? `<ul class="list">${k.map((r) => line(r, "k")).join("")}</ul>` : `<p class="empty">Şu an yok.</p>`;
  $$("#tab-firsat li.click").forEach((li) => li.addEventListener("click", () => openAnalysis(li.dataset.s)));
  renderScanTable();
}

function renderScanTable() {
  if (!SCAN) return;
  const q = $("#scan-search").value.trim().toUpperCase();
  const f = $("#scan-filter").value;
  let rows = SCAN.rows.filter((r) => !q || r.symbol.includes(q));
  if (f === "sinyal") rows = rows.filter((r) => r.verdict === "uygun" || r.breakout);
  if (f === "yakin") rows = rows.filter((r) => ["uygun", "piyasa", "teyit", "izle"].includes(r.verdict));
  if (f === "yukselen" || f === "dusen") rows = rows.filter((r) => r.regime.key === f);
  const key = sortKey;
  const val = (r) => key === "verdict" ? ORDER[r.verdict] : key === "regime" ? (RORDER[r.regime.key] ?? 9)
    : key === "breakout" ? (r.breakout ? 0 : 1) : key === "rs" ? (r.rs ? 0 : 1) : r[key];
  rows.sort((a, b) => {
    if (!key) return (b.breakout - a.breakout) || (ORDER[a.verdict] - ORDER[b.verdict]) || a.symbol.localeCompare(b.symbol);
    const x = val(a), y = val(b);
    if (x == null) return 1; if (y == null) return -1;
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * sortDir;
  });
  $("#scan-table tbody").innerHTML = rows.length ? rows.map((r) => `
    <tr class="click" data-s="${esc(r.symbol)}">
      <td><b>${esc(r.symbol)}</b> <span class="muted small">${r.market === "bist" ? "BIST" : "kripto"}</span></td>
      <td>${regimePill(r.regime)}</td><td>${verdictPill(r.verdict)}</td>
      <td>${r.breakout ? '<span class="pill ok">🚀 Var</span>' : '<span class="muted">-</span>'}</td>
      <td class="r">${num(r.price)}${esc(r.unit)}</td><td class="r">${pct(r.stop_pct)}</td>
      <td class="r">${pct(r.target_pct)}</td><td class="r">${r.rr ? "1:" + num(r.rr, 1) : "-"}</td>
      <td class="r">${r.mom == null ? "-" : `<span class="pill ${r.mom >= 6 ? "ok" : r.mom < 4 ? "warn" : ""}">${r.mom}/8</span>`}</td>
      <td>${r.rs === null ? "-" : r.rs ? "💪 güçlü" : "🐢 zayıf"}</td>
      <td class="muted small">${esc(r.missing.join(", "))}</td>
    </tr>`).join("") : `<tr><td colspan="11" class="empty">Eşleşen sembol yok.</td></tr>`;
  $$("#scan-table tbody tr.click").forEach((tr) => tr.addEventListener("click", () => openAnalysis(tr.dataset.s)));
}

/* ================================================================ ANALİZ */
let charts = [];          // pencere boyu değişince genişliği güncellenen tüm grafikler
let anCharts = [];        // analiz sekmesinin grafikleri (ana + RSI + MACD)
let CURRENT = null;
let TF = localStorage.getItem("yb-tf") || "1d";
const CHART_CACHE = new Map();
const TF_NAME = { "15m": "15 dakikalık", "1h": "saatlik", "4h": "4 saatlik", "1d": "günlük", "1w": "haftalık" };

function chartOpts(el, extra = {}) {
  return Object.assign({
    width: el.clientWidth, height: el.clientHeight,
    layout: { background: { color: "transparent" }, textColor: css("--muted"), fontFamily: "Inter, system-ui, sans-serif" },
    grid: { vertLines: { color: css("--chart-grid") }, horzLines: { color: css("--chart-grid") } },
    rightPriceScale: { borderColor: css("--border") },
    timeScale: { borderColor: css("--border") },
    crosshair: { mode: 0 },
    localization: { locale: "tr-TR", dateFormat: "dd.MM.yyyy" },
  }, extra);
}
function resizeCharts() {
  charts.forEach(({ chart, el }) => {
    if (!el.clientWidth) return;  // gizli sekme
    const o = chart.options();
    if (o.width !== el.clientWidth || o.height !== el.clientHeight) chart.applyOptions({ width: el.clientWidth, height: el.clientHeight });
  });
  DRAW.dirty = true;
}
window.addEventListener("resize", resizeCharts);
if (window.ResizeObserver) {
  const ro = new ResizeObserver(() => resizeCharts());
  ["main", "#chart-main", "#chart-rsi", "#chart-macd"].forEach((s) => ro.observe(document.querySelector(s)));
}

// Ana grafik, RSI ve MACD aynı zaman noktalarına sahip (boşluklar whitespace), bu yüzden mantıksal aralıkla birebir senkron.
function syncCharts(list) {
  let lock = false;
  list.forEach((a) => a.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    if (lock || !range) return;
    lock = true;
    list.forEach((b) => { if (b !== a) b.timeScale().setVisibleLogicalRange(range); });
    lock = false;
  }));
}

async function openAnalysis(sym) {
  $("#an-q").value = sym;
  showTab("analiz");
  history.replaceState(null, "", "#analiz/" + encodeURIComponent(sym));
  await analyze(sym);
}
$("#an-form").addEventListener("submit", (e) => { e.preventDefault(); const s = $("#an-q").value.trim(); if (s) openAnalysis(s); });

async function analyze(sym) {
  $("#an-empty").textContent = `${sym} analiz ediliyor…`;
  $("#an-empty").classList.remove("hidden");
  $("#an-body").classList.add("hidden");
  let d;
  try { d = await api("/api/analyze?q=" + encodeURIComponent(sym)); } catch (e) { $("#an-empty").textContent = "⚠️ " + e.message; return; }
  CURRENT = d;
  $("#an-empty").classList.add("hidden");
  $("#an-body").classList.remove("hidden");
  $("#an-title").textContent = d.symbol;
  $("#an-price").textContent = num(d.price) + d.unit;
  $("#an-regime").innerHTML = `Grafik türü: ${regimePill(d.regime)} <span class="muted">${esc(d.regime.note)}</span>` +
    (d.decided ? `<div class="muted small" style="margin-top:4px">🕒 Sinyal kararları ${esc(d.decided)} kapanışına göre${d.open_candle ? " (bugünkü mum henüz kapanmadı; grafikte görünür, kapanınca karar güncellenir)" : ""}.</div>` : "");
  loadDrawings();
  setTf(TF);
  renderSetup(d);
  renderBreakout(d);
  renderShort(d);
  renderMomentum(d);
  renderNews(d.news, d.news_enabled);
  $("#an-report").textContent = d.report;
}

/* ---------------- zaman dilimi ---------------- */
async function setTf(tf) {
  if (!TF_NAME[tf]) tf = "1d";
  TF = tf;
  localStorage.setItem("yb-tf", tf);
  $$("#tf-bar button").forEach((b) => b.classList.toggle("active", b.dataset.tf === tf));
  if (!CURRENT) return;
  let cd = CURRENT;
  if (tf !== "1d") {
    const key = CURRENT.full + "|" + tf, hit = CHART_CACHE.get(key);
    if (hit && Date.now() - hit.at < 60000) cd = hit.d;
    else {
      $("#tf-info").textContent = `${TF_NAME[tf]} veri yükleniyor…`;
      const sym = CURRENT.full;
      try { cd = await api(`/api/chart?q=${encodeURIComponent(sym)}&tf=${tf}`); } catch (e) { $("#tf-info").textContent = "⚠️ " + e.message; return; }
      CHART_CACHE.set(key, { at: Date.now(), d: cd });
      if (TF !== tf || !CURRENT || CURRENT.full !== sym) return;  // bu arada başka dilim/sembol seçildi
    }
  }
  drawCharts(cd, tf);
}
$$("#tf-bar button").forEach((b) => b.addEventListener("click", () => setTf(b.dataset.tf)));

function drawCharts(cd, tf) {
  anCharts.forEach((c) => c.chart.remove());
  charts = charts.filter((c) => !anCharts.includes(c));
  anCharts = [];
  DRAW.main = DRAW.series = null;
  const LC = window.LightweightCharts;
  if (!LC) { $("#chart-main").textContent = "Grafik kütüphanesi yüklenemedi (internet bağlantısını kontrol et)."; return; }
  const d = CURRENT;
  const up = css("--up"), down = css("--down");
  const intraday = tf !== "1d" && tf !== "1w";
  const common = {
    rightPriceScale: { borderColor: css("--border"), minimumWidth: 78 },
    timeScale: { borderColor: css("--border"), timeVisible: intraday, secondsVisible: false, rightOffset: 6 },
  };
  const mk = (id, extra = {}) => {
    const el = $(id);
    const chart = LC.createChart(el, chartOpts(el, { ...common, ...extra }));
    const c = { chart, el };
    charts.push(c); anCharts.push(c);
    return chart;
  };
  const times = cd.candles.map((x) => x.time);
  const pad = (data) => { const m = new Map(data.map((p) => [p.time, p])); return times.map((t) => m.get(t) || { time: t }); };

  const main = mk("#chart-main");
  const candles = main.addCandlestickSeries({ upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down });
  candles.setData(cd.candles);
  const lineS = (data, color, w = 1.5, style = 0) => {
    const s = main.addLineSeries({ color, lineWidth: w, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    s.setData(data);
  };
  lineS(cd.bb_up, css("--muted"), 1, 2);
  lineS(cd.bb_lo, css("--muted"), 1, 2);
  lineS(cd.ma20, css("--ma20"));
  lineS(cd.ma50, css("--ma50"));
  lineS(cd.ma200, css("--ma200"), 2);
  const vol = main.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
  main.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  vol.setData(cd.volume.map((v) => ({ time: v.time, value: v.value, color: (v.up ? up : down) + "66" })));
  // destek/direnç ve stoplar günlük analizden gelir; fiyat seviyesi oldukları için her zaman diliminde geçerli
  const narrow = $("#chart-main").clientWidth < 640;  // telefonda etiketler üst üste binmesin
  const pl = (price, color, title, style = 2) => price && candles.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title: narrow ? "" : title });
  // destek/direnç: sadece çizgi (renk yeterli); fare çizginin üstüne gelince küçük etiket
  const levels = [...d.levels.support.map((l) => ({ ...l, kind: "Destek", color: up })),
                  ...d.levels.resistance.map((l) => ({ ...l, kind: "Direnç", color: down }))];
  levels.forEach((l) => candles.createPriceLine({ price: l.price, color: l.color, lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "" }));
  if (["uygun", "teyit", "piyasa"].includes(d.setup.verdict)) pl(d.setup.stop, css("--warn"), "stop", 0);
  if (d.breakout.ok) pl(d.breakout.stop, css("--warn"), "kırılım stopu", 0);
  const box = $("#chart-main");
  let tip = $(".lvl-tip", box);
  if (!tip) { tip = document.createElement("div"); tip.className = "lvl-tip hidden"; box.appendChild(tip); }
  main.subscribeCrosshairMove((p) => {
    if (!p.point || !levels.length) { tip.classList.add("hidden"); return; }
    let best = null;
    levels.forEach((l) => {
      const y = candles.priceToCoordinate(l.price);
      if (y != null && Math.abs(y - p.point.y) <= 6 && (!best || Math.abs(y - p.point.y) < best.dy)) best = { ...l, y, dy: Math.abs(y - p.point.y) };
    });
    if (!best) { tip.classList.add("hidden"); return; }
    tip.innerHTML = `<i style="background:${best.color}"></i>${best.kind} ${num(best.price)} · ${best.touches} temas · ${pct((best.price / d.price - 1) * 100)}`;
    tip.style.top = `${Math.max(0, best.y - 26)}px`;
    tip.style.left = `${Math.min(p.point.x + 12, box.clientWidth - 220)}px`;
    tip.classList.remove("hidden");
  });

  const rsi = mk("#chart-rsi");
  const rs = rsi.addLineSeries({ color: css("--ma200"), lineWidth: 1.5, priceLineVisible: false });
  rs.setData(pad(cd.rsi));
  rs.createPriceLine({ price: 70, color: down, lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
  rs.createPriceLine({ price: 30, color: up, lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
  const macd = mk("#chart-macd");
  macd.addHistogramSeries({ priceLineVisible: false }).setData(pad(cd.macd.map((p) => ({ ...p, color: p.value >= 0 ? up : down }))));

  const n = times.length;
  const start = { from: Math.max(0, n - 180), to: n + 5 };
  anCharts.forEach((c) => c.chart.timeScale().setVisibleLogicalRange(start));
  syncCharts(anCharts.map((c) => c.chart));

  DRAW.main = main; DRAW.series = candles; DRAW.bars = cd.candles; DRAW.times = times;
  DRAW.refP = cd.candles[n - 1].close;
  const diffs = times.slice(-21).map((t, i, a) => (i ? t - a[i - 1] : 0)).slice(1).sort((x, y) => x - y);
  DRAW.step = diffs[diffs.length >> 1] || 86400;
  DRAW.dirty = true;
  $("#tf-info").textContent = `${TF_NAME[tf]} · ${n} mum` + (d.market === "bist" && intraday ? " · BIST ~15 dk gecikmeli" : "");
}

/* ---------------- çizim araçları ----------------
   Çizimler (zaman, fiyat) olarak saklanır: zaman dilimi değişse de aynı yerde kalır.
   Sembol başına tarayıcıda (localStorage) tutulur. */
const DRAW = {
  main: null, series: null, bars: [], times: [], step: 86400, refP: 1,
  tool: "cursor", color: "#facc15", magnet: localStorage.getItem("yb-magnet") === "1",
  items: [], sel: -1, pending: null, drag: null, block: false, sig: "", dirty: true, downAt: null,
};
const ONE_POINT = new Set(["hline", "vline"]);
const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];

const drawKey = () => "yb-draw:" + (CURRENT ? CURRENT.full : "");
function loadDrawings() {
  try { DRAW.items = JSON.parse(localStorage.getItem(drawKey()) || "[]"); } catch (_) { DRAW.items = []; }
  DRAW.sel = -1; DRAW.pending = null; DRAW.drag = null; DRAW.dirty = true;
}
function saveDrawings() { localStorage.setItem(drawKey(), JSON.stringify(DRAW.items)); DRAW.dirty = true; }

// zaman <-> mantıksal indeks (mumlar arası doğrusal; veri dışında medyan mum aralığıyla uzatılır)
function t2l(t) {
  const T = DRAW.times, n = T.length;
  if (n < 2) return 0;
  if (t <= T[0]) return (t - T[0]) / DRAW.step;
  if (t >= T[n - 1]) return n - 1 + (t - T[n - 1]) / DRAW.step;
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (T[m] <= t) lo = m; else hi = m; }
  return lo + (t - T[lo]) / (T[hi] - T[lo]);
}
function l2t(l) {
  const T = DRAW.times, n = T.length;
  if (n < 2) return T[0] || 0;
  if (l <= 0) return T[0] + l * DRAW.step;
  if (l >= n - 1) return T[n - 1] + (l - n + 1) * DRAW.step;
  const i = Math.floor(l);
  return T[i] + (l - i) * (T[i + 1] - T[i]);
}
// kütüphane kesirli indekste koordinat vermiyor: iki komşu mum arasında doğrusal
function X(t) {
  const ts = DRAW.main.timeScale(), l = t2l(t), i = Math.floor(l), f = l - i;
  const a = ts.logicalToCoordinate(i);
  if (!f || a == null) return a;
  const b = ts.logicalToCoordinate(i + 1);
  return b == null ? a : a + f * (b - a);
}
const Y = (p) => DRAW.series.priceToCoordinate(p);
function paneSize() {
  return { w: DRAW.main.timeScale().width(), h: DRAW.main.options().height - DRAW.main.timeScale().height() };
}
// ekran noktası -> (zaman, fiyat); mum ortasına yapışır, mıknatıs açıksa OHLC'ye
function pointAt(x, y, magnet = DRAW.magnet) {
  let l = DRAW.main.timeScale().coordinateToLogical(x);
  let p = DRAW.series.coordinateToPrice(y);
  if (l == null || p == null) return null;
  l = Math.round(l);
  if (magnet && l >= 0 && l < DRAW.bars.length) {
    const b = DRAW.bars[l];
    let best = null, bd = 40;
    [b.open, b.high, b.low, b.close].forEach((v) => { const dy = Math.abs(Y(v) - y); if (dy < bd) { bd = dy; best = v; } });
    if (best !== null) p = best;
  }
  return { t: l2t(l), p };
}

function setTool(tool) {
  DRAW.tool = tool;
  DRAW.pending = null;
  $$("#draw-bar button").forEach((b) => b.classList.toggle("active", b.dataset.tool === tool));
  $("#chart-wrap").classList.toggle("drawing", tool !== "cursor");
  $("#chart-wrap").style.touchAction = tool !== "cursor" ? "none" : "";
  DRAW.dirty = true;
}
$$("#draw-bar button").forEach((b) => b.addEventListener("click", () => setTool(b.dataset.tool)));
$$("#draw-colors button").forEach((b) => b.addEventListener("click", () => {
  DRAW.color = b.dataset.color;
  $$("#draw-colors button").forEach((x) => x.classList.toggle("active", x === b));
  if (DRAW.sel >= 0) { DRAW.items[DRAW.sel].color = DRAW.color; saveDrawings(); }
}));
const magnetBtn = $("#draw-magnet");
magnetBtn.classList.toggle("active", DRAW.magnet);
magnetBtn.addEventListener("click", () => {
  DRAW.magnet = !DRAW.magnet;
  magnetBtn.classList.toggle("active", DRAW.magnet);
  localStorage.setItem("yb-magnet", DRAW.magnet ? "1" : "0");
});
function deleteSelected() {
  if (DRAW.sel < 0) return;
  DRAW.items.splice(DRAW.sel, 1);
  DRAW.sel = -1;
  saveDrawings();
}
$("#draw-del").addEventListener("click", deleteSelected);
$("#draw-clear").addEventListener("click", () => {
  if (!DRAW.items.length || !confirm(`${CURRENT ? CURRENT.symbol : ""} üzerindeki ${DRAW.items.length} çizim silinsin mi?`)) return;
  DRAW.items = []; DRAW.sel = -1; saveDrawings();
});

// --- çizim ---
function tag(ctx, text, x, y, color, align = "left") {
  ctx.font = "600 11px Inter, system-ui, sans-serif";
  const w = ctx.measureText(text).width + 10;
  const bx = align === "right" ? x - w : align === "center" ? x - w / 2 : x;
  ctx.fillStyle = "rgba(11, 8, 18, .88)";
  ctx.fillRect(bx, y - 9, w, 18);
  ctx.strokeStyle = color; ctx.lineWidth = 1; ctx.strokeRect(bx + .5, y - 8.5, w - 1, 17);
  ctx.fillStyle = color; ctx.textBaseline = "middle";
  ctx.fillText(text, bx + 5, y + .5);
}
function alpha(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}
function pts(it) { return it.pts.map((q) => ({ x: X(q.t), y: Y(q.p) })); }
function rayEnd(a, b, w, h) {
  const dx = b.x - a.x, dy = b.y - a.y;
  if (!dx && !dy) return b;
  const k = Math.max(w, h) * 4 / Math.hypot(dx, dy);
  return { x: b.x + dx * k, y: b.y + dy * k };
}
function drawItem(ctx, it, sel, w, h) {
  const P = pts(it), c = it.color;
  if (P.some((q) => q.x == null || q.y == null)) return;
  const [a, b] = P;
  ctx.strokeStyle = c; ctx.lineWidth = sel ? 2.2 : 1.6; ctx.setLineDash([]);
  const seg = (p, q) => { ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke(); };
  if (it.type === "trend") seg(a, b);
  else if (it.type === "ray") seg(a, rayEnd(a, b, w, h));
  else if (it.type === "hline") { seg({ x: 0, y: a.y }, { x: w, y: a.y }); tag(ctx, num(it.pts[0].p), w - 2, a.y, c, "right"); }
  else if (it.type === "vline") seg({ x: a.x, y: 0 }, { x: a.x, y: h });
  else if (it.type === "rect") {
    ctx.fillStyle = alpha(c, 0.12);
    ctx.fillRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y));
    ctx.strokeRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y));
  } else if (it.type === "fib") {
    const p0 = it.pts[0].p, p1 = it.pts[1].p, x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x, x0 + 40);
    ctx.setLineDash([4, 4]); ctx.lineWidth = 1; seg(a, b); ctx.setLineDash([]);
    FIB.forEach((f, i) => {
      const y = Y(p1 + (p0 - p1) * f);
      if (y == null) return;
      if (i < FIB.length - 1) {
        const y2 = Y(p1 + (p0 - p1) * FIB[i + 1]);
        ctx.fillStyle = alpha(c, i % 2 ? 0.05 : 0.10);
        ctx.fillRect(x0, Math.min(y, y2), x1 - x0, Math.abs(y2 - y));
      }
      ctx.lineWidth = f === 0.618 || f === 0.5 ? 1.6 : 1;
      seg({ x: x0, y }, { x: x1, y });
      ctx.font = "11px Inter, system-ui, sans-serif"; ctx.fillStyle = c; ctx.textBaseline = "bottom";
      ctx.fillText(`${f} (${num(p1 + (p0 - p1) * f)})`, x0 + 3, y - 2);
    });
  } else if (it.type === "measure") {
    const p0 = it.pts[0].p, p1 = it.pts[1].p, upc = p1 >= p0;
    const col = upc ? css("--up") : css("--down");
    ctx.fillStyle = upc ? "rgba(52, 211, 153, .14)" : "rgba(248, 113, 113, .14)";
    ctx.fillRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y));
    ctx.strokeStyle = col; ctx.lineWidth = 1;
    const mx = (a.x + b.x) / 2;
    ctx.beginPath(); ctx.moveTo(mx, a.y); ctx.lineTo(mx, b.y); ctx.stroke();
    const bars = Math.round(t2l(it.pts[1].t) - t2l(it.pts[0].t));
    const ch = (p1 / p0 - 1) * 100;
    const ly = upc ? Math.min(a.y, b.y) - 14 : Math.max(a.y, b.y) + 14;
    tag(ctx, `${ch >= 0 ? "+" : ""}${num(ch, 2)}% (${num(p1 - p0)}) · ${bars} mum`, mx, Math.max(12, Math.min(h - 12, ly)), col, "center");
  }
  if (sel) {
    const handles = it.type === "hline" ? [{ x: Math.min(60, w / 2), y: a.y }] : it.type === "vline" ? [{ x: a.x, y: h / 2 }] : P;
    handles.forEach((q) => {
      ctx.beginPath(); ctx.arc(q.x, q.y, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = "#0b0812"; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = c; ctx.stroke();
    });
  }
}
function render() {
  const cv = $("#draw-layer"), el = $("#chart-main");
  const W = el.clientWidth, H = el.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    cv.style.width = W + "px"; cv.style.height = H + "px";
  }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  if (!DRAW.main) return;
  const { w, h } = paneSize();
  ctx.save();
  ctx.beginPath(); ctx.rect(0, 0, w, h); ctx.clip();
  DRAW.items.forEach((it, i) => drawItem(ctx, it, i === DRAW.sel, w, h));
  if (DRAW.pending) drawItem(ctx, DRAW.pending, true, w, h);
  ctx.restore();
}
// kaydırma / yakınlaştırma / fiyat ekseni sürükleme olaylarının hepsini yakalamak için her karede ucuz bir imza kontrolü
(function loop() {
  requestAnimationFrame(loop);
  if (!DRAW.main || $("#tab-analiz").classList.contains("hidden")) return;
  const r = DRAW.main.timeScale().getVisibleLogicalRange();
  const el = $("#chart-main");
  const sig = [r && r.from, r && r.to, Y(DRAW.refP), Y(DRAW.refP * 1.1), el.clientWidth, el.clientHeight].join("|");
  if (sig !== DRAW.sig || DRAW.dirty) { DRAW.sig = sig; DRAW.dirty = false; render(); }
})();

// --- fare / dokunmatik ---
function distSeg(p, a, b) {
  const dx = b.x - a.x, dy = b.y - a.y, L = dx * dx + dy * dy;
  const k = L ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / L)) : 0;
  return Math.hypot(p.x - a.x - k * dx, p.y - a.y - k * dy);
}
function hit(x, y) {
  const p = { x, y }, { w, h } = paneSize();
  for (let i = DRAW.items.length - 1; i >= 0; i--) {
    const it = DRAW.items[i], P = pts(it);
    if (P.some((q) => q.x == null || q.y == null)) continue;
    const [a, b] = P;
    if (it.type === "hline") { if (Math.abs(y - a.y) < 6) return { i, k: -1 }; continue; }
    if (it.type === "vline") { if (Math.abs(x - a.x) < 6) return { i, k: -1 }; continue; }
    for (let k = 0; k < P.length; k++) if (Math.hypot(x - P[k].x, y - P[k].y) < 9) return { i, k };
    const inBox = x >= Math.min(a.x, b.x) - 4 && x <= Math.max(a.x, b.x) + 4 && y >= Math.min(a.y, b.y) - 4 && y <= Math.max(a.y, b.y) + 4;
    if (it.type === "trend" && distSeg(p, a, b) < 6) return { i, k: -1 };
    if (it.type === "ray" && distSeg(p, a, rayEnd(a, b, w, h)) < 6) return { i, k: -1 };
    if ((it.type === "rect" || it.type === "measure") && inBox) return { i, k: -1 };
    if (it.type === "fib" && x >= Math.min(a.x, b.x) && x <= Math.max(a.x, b.x, Math.min(a.x, b.x) + 40)) {
      const p0 = it.pts[0].p, p1 = it.pts[1].p;
      if (FIB.some((f) => Math.abs(Y(p1 + (p0 - p1) * f) - y) < 6)) return { i, k: -1 };
    }
  }
  return null;
}
function local(e) {
  const r = $("#chart-main").getBoundingClientRect();
  return { x: e.clientX - r.left, y: e.clientY - r.top };
}
function commitPending() {
  DRAW.items.push(DRAW.pending);
  DRAW.sel = DRAW.items.length - 1;
  DRAW.pending = null;
  saveDrawings();
  setTool("cursor");
}
const wrap = $("#chart-wrap");
wrap.addEventListener("pointerdown", (e) => {
  if (!DRAW.main || (e.pointerType === "mouse" && e.button !== 0)) return;
  const { x, y } = local(e), { w, h } = paneSize();
  if (x < 0 || y < 0 || x > w || y > h) return;  // eksenler: grafik kendisi ölçeklesin
  if (DRAW.tool !== "cursor") {
    DRAW.block = true;
    const q = pointAt(x, y);
    if (!q) return;
    if (ONE_POINT.has(DRAW.tool)) { DRAW.pending = { type: DRAW.tool, color: DRAW.color, pts: [q] }; commitPending(); return; }
    if (!DRAW.pending) { DRAW.pending = { type: DRAW.tool, color: DRAW.color, pts: [q, { ...q }] }; DRAW.downAt = { x, y }; }
    else { DRAW.pending.pts[1] = q; commitPending(); }
    DRAW.dirty = true;
    return;
  }
  const hh = hit(x, y);
  if (!hh) { if (DRAW.sel !== -1) { DRAW.sel = -1; DRAW.dirty = true; } return; }  // boş yer: grafik kaysın
  DRAW.sel = hh.i;
  DRAW.block = true;
  const l = DRAW.main.timeScale().coordinateToLogical(x), p = DRAW.series.coordinateToPrice(y);
  DRAW.drag = { ...hh, l, p, orig: DRAW.items[hh.i].pts.map((q) => ({ ...q })) };
  DRAW.dirty = true;
}, true);
// grafik kütüphanesi fare/dokunma olaylarını dinliyor: çizim yaparken veya çizim sürüklerken ona ulaşmasın (grafik kaymasın)
["mousedown", "touchstart"].forEach((ev) => wrap.addEventListener(ev, (e) => { if (DRAW.block) e.stopPropagation(); }, true));
window.addEventListener("pointermove", (e) => {
  if (!DRAW.main) return;
  const { x, y } = local(e);
  if (DRAW.pending) {
    const q = pointAt(x, y);
    if (q) { DRAW.pending.pts[1] = q; DRAW.dirty = true; }
    return;
  }
  if (DRAW.drag) {
    const g = DRAW.drag, it = DRAW.items[g.i];
    if (g.k >= 0) {
      const q = pointAt(x, y);
      if (q) it.pts[g.k] = q;
    } else {
      const l = DRAW.main.timeScale().coordinateToLogical(x), p = DRAW.series.coordinateToPrice(y);
      if (l == null || p == null) return;
      const dl = Math.round(l - g.l), dp = p - g.p;
      it.pts = g.orig.map((o) => ({ t: l2t(Math.round(t2l(o.t)) + dl), p: o.p + dp }));
    }
    DRAW.dirty = true;
    return;
  }
  if (DRAW.tool === "cursor" && e.target.closest && e.target.closest("#chart-wrap")) {
    const hh = hit(x, y);
    wrap.style.cursor = hh ? (hh.k >= 0 ? "grab" : "move") : "";
  }
});
window.addEventListener("pointerup", (e) => {
  if (DRAW.drag) { DRAW.drag = null; saveDrawings(); }
  else if (DRAW.pending && DRAW.downAt) {
    // basılı tutup sürükleyerek çizim: bırakınca biter; tek tıkta ikinci tık beklenir
    const { x, y } = local(e);
    if (Math.hypot(x - DRAW.downAt.x, y - DRAW.downAt.y) > 6) commitPending();
  }
  DRAW.downAt = null;
  DRAW.block = false;
});
document.addEventListener("keydown", (e) => {
  if ($("#tab-analiz").classList.contains("hidden") || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
  if ((e.key === "Delete" || e.key === "Backspace") && DRAW.sel >= 0) { e.preventDefault(); deleteSelected(); }
  else if (e.key === "Escape") { DRAW.sel = -1; setTool("cursor"); }
});

function checkList(items) {
  return `<ul class="list">${items.map((x) => `<li><span class="ico">${x.info ? (x.ok ? "💪" : "🐢") : x.ok ? "✅" : x.required ? "❌" : "▫️"}</span>
    <div class="body">${esc(x.name)}<div class="detail">${esc(x.detail)}</div></div></li>`).join("")}</ul>`;
}

function renderSetup(d) {
  const s = d.setup, u = d.unit;
  const req = s.checks.filter((x) => x.required), conf = s.checks.filter((x) => !x.required && !x.info), info = s.checks.filter((x) => x.info);
  let h = `<div class="row" style="justify-content:space-between"><h3>📉 Geri çekilme (/alim)</h3>${verdictPill(s.verdict)}</div>
    <p class="small muted">${esc(s.label)}</p>`;
  (s.warn || []).forEach((x) => { h += `<div class="banner warn small" style="margin-top:6px">${esc(x)}</div>`; });
  if (s.market) h += `<div class="banner ${s.market.ok ? "ok" : "warn"} small">${s.market.ok ? "✅" : "❌"} Piyasa filtresi: ${esc(s.market.detail)}</div>`;
  if (req.length) {
    h += `<h3 style="margin-top:10px">Ana şartlar (${req.filter((x) => x.ok).length}/${req.length}, hepsi gerekli)</h3>${checkList(req)}`;
    h += `<h3 style="margin-top:10px">Teyit (${conf.filter((x) => x.ok).length}/${conf.length}, en az 1)</h3>${checkList(conf)}`;
    if (info.length) h += `<h3 style="margin-top:10px">Bilgi (karara etki etmez)</h3>${checkList(info)}`;
  }
  if (["uygun", "teyit", "piyasa"].includes(s.verdict) && s.stop) {
    h += `<div class="banner ok small" style="margin-top:10px">📐 Başlangıç stopu <b>${num(s.stop)}${esc(u)}</b> (${pct((s.stop / d.price - 1) * 100)}) ·
      çıkış: iz süren stop (en yüksek kapanış − ${d.trail_atr} ATR)` + (s.target ? ` · ilk direnç ${num(s.target)}${esc(u)}` : "") + `</div>`;
  }
  const lv = (arr, t) => arr.map((l) => `<li><span class="ico">${t === "d" ? "🟢" : "🔴"}</span><div class="body">${t === "d" ? "Destek" : "Direnç"}
      <b class="num">${num(l.price)}${esc(u)}</b> <span class="muted small">${pct((l.price / d.price - 1) * 100)} · ${l.touches} temas</span></div></li>`).join("");
  h += `<h3 style="margin-top:10px">🧱 Seviyeler</h3><ul class="list">${lv([...d.levels.resistance].reverse(), "r")}
    <li><span class="ico">➡️</span><div class="body">Fiyat <b class="num">${num(d.price)}${esc(u)}</b></div></li>${lv(d.levels.support, "d")}</ul>`;
  $("#an-setup").innerHTML = h;
}

function renderBreakout(d) {
  const b = d.breakout;
  let h = `<div class="row" style="justify-content:space-between"><h3>🚀 Günlük hacimli kırılım (/kirilim)</h3>
    <span class="pill ${b.ok ? "ok" : ""}">${b.ok ? "✅ Sinyal var" : "❌ Sinyal yok"}</span></div>`;
  h += b.checks.length ? checkList(b.checks) : `<p class="empty">Yeterli veri yok.</p>`;
  (b.warn || []).forEach((x) => { h += `<div class="banner warn small" style="margin-top:6px">${esc(x)}</div>`; });
  if (b.ok) h += `<div class="banner ok small">📐 Başlangıç stopu <b>${num(b.stop)}${esc(d.unit)}</b> (${pct((b.stop / d.price - 1) * 100)}) · çıkış: iz süren stop</div>`;
  if (d.market === "bist") h += `<p class="muted small">Gün içi zirve kırılımını BIST uzun modunda Simülasyon sekmesinden izle.</p>`;
  $("#an-breakout").innerHTML = h;
}

function renderShort(d) {
  const b = d.short;
  let h = `<div class="row" style="justify-content:space-between"><h3>⚡ Kısa vade (/kisa · birkaç gün - 2 hafta)</h3>
    <span class="pill ${b.ok ? "ok" : ""}">${b.ok ? "✅ Sinyal var" : "❌ Sinyal yok"}</span></div>`;
  h += b.checks.length ? checkList(b.checks) : `<p class="empty">Yeterli veri yok.</p>`;
  (b.warn || []).forEach((x) => { h += `<div class="banner warn small" style="margin-top:6px">${esc(x)}</div>`; });
  if (b.ok) h += `<div class="banner ok small">📐 Başlangıç stopu <b>${num(b.stop)}${esc(d.unit)}</b> (${pct((b.stop / d.price - 1) * 100)}) · iz süren stop 1.5 ATR · en fazla 10 gün</div>`;
  h += `<p class="muted small">3 yıllık testte BIST ve kriptoda iki dönemde de kârlı; kazanma ~%40, kazançlar kayıplardan büyük.</p>`;
  $("#an-short").innerHTML = h;
}

function renderMomentum(d) {
  const m = d.momentum, el = $("#an-mom");
  if (!m) { el.innerHTML = ""; return; }
  const cls = m.score >= 6 ? "ok" : m.score < m.min ? "warn" : "";
  let h = `<div class="row" style="justify-content:space-between"><h3>📈 Momentum skoru</h3><span class="pill ${cls}">${m.score}/8</span></div>
    <div class="mom-bar">${Array.from({ length: 8 }, (_, i) => `<i class="${i < m.score ? "on" : ""}"></i>`).join("")}</div>
    ${checkList(m.checks)}`;
  if (m.warn && m.score < m.min) h += `<div class="banner warn small" style="margin-top:6px">⚠️ Momentum zayıf: portföy testinde skor ${m.min}'ün altındaki sinyaller elendiğinde kazanma oranı arttı, düşüşler azaldı.</div>`;
  h += `<p class="muted small">${esc(m.table)}${m.warn ? "" : " · kriptoda kanıt zayıf, sadece bilgi"}. 8 koşulun her biri 1 puan; skor yükseldikçe sonraki getiriler 10 yılda düzenli arttı.</p>`;
  el.innerHTML = h;
}

/* ---------------- simülasyon ---------------- */
// Sekme açıkken dakikada bir kendini yeniler (bot arka planda alıp satıyor).
setInterval(() => {
  if (!document.hidden && !$("#tab-sim").classList.contains("hidden")) loadSim();
}, 60000);

function simTradeLabel(trade) {
  if (trade.kind === "kirilim") {
    if (trade.trigger === "intraday") return "Gün içi zirve kırılımı";
    if (trade.trigger === "daily") return "Günlük hacimli kırılım";
    return "Kırılım";
  }
  return { geri: "Geri çekilme", kisa: "Kısa vade" }[trade.kind] || trade.kind;
}

let SIM_OPEN = null;   // açık (genişletilmiş) simülasyon kartı
async function loadSim() {
  const out = $("#sim-out");
  let r;
  try { r = await api("/api/sim"); } catch (e) { out.innerHTML = `<div class="banner err">⚠️ ${esc(e.message)}</div>`; return; }
  const sims = r.sims;
  $("#sim-form").classList.toggle("hidden", sims.length >= r.max);
  $("#sim-count").textContent = `${sims.length}/${r.max} simülasyon`;
  if (!sims.length) { out.innerHTML = `<div class="card empty">Henüz simülasyon yok. Bakiye, mod ve piyasa seçip başlat. Aynı anda ${r.max} taneye kadar açabilirsin (ör. biri uzun, biri kısa vade).</div>`; return; }
  if (!sims.some((s) => s.id === SIM_OPEN)) SIM_OPEN = sims[0].id;
  let h = "";
  if (sims.length > 1) {
    h += `<div class="card"><h3>Karşılaştırma</h3><div class="table-wrap"><table><thead><tr><th>Simülasyon</th><th>Piyasa</th><th class="r">Bakiye</th>
      <th class="r">Kâr/zarar</th><th class="r">Açık</th><th class="r">Kapanan</th><th class="r">Kazanma</th><th>Durum</th></tr></thead><tbody>
      ${sims.map((s) => `<tr class="click" data-open="${esc(s.id)}"><td><b>${esc(s.id)}</b><div class="muted small">${esc(s.mode)}</div></td><td>${esc(s.market)}</td>
        <td class="r">${num(s.equity, 0)}${esc(s.currency)}</td><td class="r">${pct(s.ret_pct, 2)}</td><td class="r">${s.positions.length}/${s.slots}</td>
        <td class="r">${s.n_trades}</td><td class="r">${s.n_trades ? Math.round(s.wins / s.n_trades * 100) + "%" : "-"}</td>
        <td>${s.active ? '<span class="pill ok">▶️ çalışıyor</span>' : '<span class="pill">⏸ durdu</span>'}</td></tr>`).join("")}
      </tbody></table></div><p class="muted small">Satıra tıkla → ayrıntı.</p></div>`;
  }
  const s = sims.find((x) => x.id === SIM_OPEN);
  const u = esc(s.currency);
  const bench = Object.entries(s.bench).map(([k, v]) => `${esc(k)} ${pct(v, 2)}`).join(" · ") || "-";
  h += `<div class="card"><div class="row" style="justify-content:space-between"><h2>${s.active ? "▶️" : "⏸"} [${esc(s.id)}] ${esc(s.mode)}</h2>
      <div class="row"><button class="ghost" data-sim="${s.active ? "durdur" : "devam"}" data-id="${esc(s.id)}">${s.active ? "Durdur" : "Devam et"}</button>
      <button class="ghost" data-sim="sifirla" data-id="${esc(s.id)}">Sil</button></div></div>
    <p class="muted small">Piyasa: ${esc(s.market)} · başlangıç ${esc(s.started)} · aynı sürede ${bench}</p>
    <p class="muted small">Kayıtlı · son güncelleme ${esc(s.updated || "henüz yok")} — bilgisayar kapalı kalsa bile açılınca aradaki süre bot açıkmış gibi oynatılır (⏪ = sonradan işlendi)</p>
    <div class="grid4" style="margin-top:10px">
      <div class="stat"><div class="k">Bakiye</div><div class="v">${num(s.equity, 0)}${u}</div></div>
      <div class="stat"><div class="k">Kâr / zarar</div><div class="v">${pct(s.ret_pct, 2)}</div></div>
      <div class="stat"><div class="k">Nakit</div><div class="v">${num(s.cash, 0)}${u}</div></div>
      <div class="stat"><div class="k">Kapanan işlem</div><div class="v">${s.n_trades} <span class="small muted">(${s.wins} kazanan)</span></div></div>
    </div></div>`;
  if (s.pending_fx_usdt) {
    h += `<div class="banner warn small">Tarihsel kur bekleyen satış tutarı ${num(s.pending_fx_usdt)} USDT. Kur bulunana kadar bu tutar TL nakde eklenmez.</div>`;
  }
  if (s.intraday_watch) {
    const watch = s.intraday_watch;
    h += `<div class="card"><h3>📡 Gün içi zirve kırılımı · BIST</h3>
      <p class="muted small">Uzun mod, kapanışta 55 günlük zirveye yakın adayları seçer. Seans içinde zirve aşılırsa hacim teyidi beklemeden sanal alım yapabilir.</p>
      ${watch.length ? `<div class="table-wrap"><table><thead><tr><th>Sembol</th><th>Referans kapanış</th><th class="r">İzlenen zirve</th></tr></thead>
        <tbody>${watch.map((w) => `<tr><td>${esc(w.symbol)}</td><td>${esc(w.after)}</td><td class="r">${num(w.level)}₺</td></tr>`).join("")}</tbody></table></div>`
        : '<p class="empty">İzleme listesi boş.</p>'}</div>`;
  }
  h += `<div class="card"><h3>📂 Açık pozisyonlar (${s.positions.length}/${s.slots})</h3><div class="table-wrap"><table><thead><tr><th>Sembol</th><th>Tür</th>
    <th class="r" title="Bu pozisyona ayrılan bakiye (komisyon dahil)">Tutar</th><th class="r">Giriş</th><th class="r">Fiyat</th><th class="r">K/Z</th><th class="r">Stop</th><th class="r" title="Sabit kâr hedefi yok: iz süren stop fiyatla yükselir. Bu fiyatın üstünde kapanırsa stop girişe çekilir ve işlem artık zararla kapanamaz.">Kâr kilidi</th><th class="r">Gün</th></tr></thead><tbody>
    ${s.positions.map((p) => `<tr><td><b>${esc(p.symbol)}</b>${p.opened ? `<div class="muted small">${p.late ? '<span title="Bot kapalıyken gerçekleşti; bot açılınca bot açıkmış gibi geriye dönük işlendi">⏪</span> ' : ""}alış ${esc(p.opened)}</div>` : ""}</td><td>${esc(simTradeLabel(p))}</td><td class="r"><b>${num(p.cost, 0)}${u}</b></td><td class="r">${num(p.entry)}</td><td class="r">${num(p.last)}</td>
      <td class="r">${pct(p.ret_pct)}</td><td class="r">${num(p.stop)}</td>
      <td class="r">${!p.exit ? "-" : p.exit.locked != null ? `<span class="pill ok" title="Stop girişin üstünde: kâr güvende">🔒 ${pct(p.exit.locked)}</span>` : p.exit.lock ? `${num(p.exit.lock)}<div class="muted small">${p.exit.lock_hit ? '✅ fiyat üstünde · kapanışta kilitlenir' : pct(p.exit.lock_pct)}</div>` : "-"}</td>
      <td class="r">${p.days}${p.exit ? `<div class="muted small">en fazla ${p.exit.max_days}</div>` : ""}</td></tr>`).join("") || `<tr><td colspan="9" class="empty">Açık pozisyon yok.</td></tr>`}
    </tbody></table></div>${(s.orders || []).length ? `<div class="banner info small" style="margin-top:8px">⏳ Bekleyen alım emri (borsa kapalıydı, sonraki işlem günü açılışında alınacak; açılış stopun altındaysa alınmaz): ${s.orders.map((o) => `<b>${esc(o.symbol)}</b> ${esc(o.kind)} · sinyal ${esc(o.day)}${o.price ? ` kapanışı ${num(o.price)}` : ""} · stop ${num(o.stop)}`).join(" · ")}</div>` : ""}<p class="muted small">Sabit kâr hedefi yok: stop fiyatla birlikte yükselir (iz süren stop) ve fiyat stopa inince satılır. <b>Kâr kilidi</b> fiyatının üstünde kapanırsa stop girişe çekilir, işlem artık zararla kapanamaz; 🔒 kilitlenen kârı gösterir.</p><p class="muted small">Son tarama: ${esc(Object.entries(s.last_scan).map(([k, v]) => k + " " + v).join(" · ") || "ilk tarama birkaç dakika içinde")}</p></div>`;
  h += `<div class="card"><h3>📜 Kapanan işlemler</h3><div class="table-wrap"><table><thead><tr><th>Sembol</th><th>Açılış</th><th>Kapanış</th>
    <th class="r">Giriş</th><th class="r">Çıkış</th><th class="r">Sonuç</th><th>Neden</th></tr></thead><tbody>
    ${s.trades.map((t) => `<tr><td><b>${esc(t.symbol)}</b><div class="muted small">${esc(simTradeLabel(t))}</div></td><td>${t.late_open ? '<span title="Bot kapalıyken gerçekleşti; bot açılınca bot açıkmış gibi geriye dönük işlendi">⏪</span> ' : ""}${esc(t.opened)}</td><td>${t.late ? '<span title="Bot kapalıyken gerçekleşti; bot açılınca bot açıkmış gibi geriye dönük işlendi">⏪</span> ' : ""}${esc(t.closed)}</td><td class="r">${num(t.entry)}</td>
      <td class="r">${num(t.exit)}</td><td class="r">${pct(t.ret * 100)} <span class="muted small">(${num(t.pnl, 0)}${u})</span></td><td>${esc(t.reason)}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">Henüz yok.</td></tr>`}
    </tbody></table></div></div>`;
  out.innerHTML = h;
  $$("[data-open]").forEach((tr) => tr.addEventListener("click", () => { SIM_OPEN = tr.dataset.open; loadSim(); }));
  $$("[data-sim]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    if (b.dataset.sim === "sifirla" && !confirm(`[${b.dataset.id}] simülasyonu silinsin mi? Diğerleri etkilenmez.`)) return;
    const r = await api("/api/sim", { method: "POST", body: { action: b.dataset.sim, id: b.dataset.id } }); toast(r.message); loadSim();
  })));
}
$("#sim-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = e.target;
  busy($("button[type=submit]", f), async () => {
    const r = await api("/api/sim", { method: "POST", body: { action: "start", cash: f.cash.value, mode: f.mode.value, market: f.market.value, name: f.name.value } });
    toast(r.message, 8000);
    const m = /\[([^\]]+)\]/.exec(r.message || "");
    if (m) SIM_OPEN = m[1];
    f.name.value = "";
    loadSim();
  });
});

/* ---------------- haberler ---------------- */
const NEWS_CLS = { engelle: "bad", dikkat: "warn", notr: "", olumlu: "ok" };
function renderNews(n, enabled) {
  const el = $("#an-news");
  let h = `<div class="row" style="justify-content:space-between"><h3>📰 Haber analizi</h3>`;
  if (!enabled) {
    el.innerHTML = h + `</div><p class="muted small">Kapalı (.env: HABER_FILTRESI=kapali veya HABER_ANALIZ=yapayzeka ama ANTHROPIC_API_KEY yok).</p>`;
    return;
  }
  h += `<button class="ghost" id="news-btn">${n ? "Yenile" : "Haberleri analiz et"}</button></div>`;
  if (!n) { el.innerHTML = h + `<p class="muted small">Son 7 günün haberleri çekilip analiz edilir. API anahtarı varsa yapay zekâ (küçük ücret), yoksa ücretsiz anahtar kelime analizi kullanılır.</p>`; bindNews(); return; }
  const a = n.analysis;
  const ic = { olumlu: "🟢", olumsuz: "🔴", notr: "⚪" };
  h += `<div class="row" style="margin:6px 0"><span class="pill ${NEWS_CLS[n.decision]}">${esc(n.label)}</span>
    <span class="muted small">${a.yontem === "yapayzeka" ? "🤖 yapay zekâ" : "🔤 anahtar kelime (ücretsiz)"} · ${a.ilgili_haber_sayisi} ilgili haber · güven: ${esc(a.guven)} · ${esc(n.time)}</span></div>
    <p>${esc(a.ozet)}</p>`;
  if (n.blocks) h += `<div class="banner warn small">HABER_FILTRESI=engelle: bu hissede yeni alım sinyalleri bekletiliyor.</div>`;
  if (a.olaylar.length) h += `<ul class="list">${a.olaylar.map((e) => `<li><span class="ico">${ic[e.etki]}</span>
      <div class="body">${esc(e.baslik)} <span class="pill">${esc(e.onem)}</span><div class="detail">${esc(e.aciklama)}</div></div></li>`).join("")}</ul>`;
  h += `<p class="small"><b>🔮 Olası senaryo:</b> ${esc(a.olasi_senaryo)}</p>`;
  if (n.items.length) h += `<details><summary class="small">Kaynak başlıklar (${n.items.length})</summary><ul class="list small">${n.items.map((x) =>
      `<li><div class="body"><a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a><div class="detail">${esc(x.source)} · ${esc(x.date.slice(0, 10))}</div></div></li>`).join("")}</ul></details>`;
  h += `<p class="muted small">${a.yontem === "yapayzeka" ? "Haber başlıklarının yapay zekâ yorumudur" : "Anahtar kelime analizi bağlamı anlamaz"}; hatalı olabilir. Haberlerin geçmiş etkisi test edilemedi.</p>`;
  el.innerHTML = h;
  bindNews();
}
function bindNews() {
  const b = $("#news-btn");
  if (b) b.addEventListener("click", () => busy(b, async () => {
    const n = await api(`/api/news?q=${encodeURIComponent(CURRENT.symbol)}&refresh=1`);
    renderNews(n, true);
  }));
}

$("#an-watch").addEventListener("click", (e) => busy(e.target, async () => {
  const r = await api("/api/watchlist", { method: "POST", body: { symbols: CURRENT.symbol } });
  toast(r.message);
}));
$("#an-pos").addEventListener("click", () => {
  const f = $("#pos-form");
  f.symbol.value = CURRENT.symbol;
  f.entry.value = CURRENT.price;
  const geri = ["uygun", "teyit", "piyasa"].includes(CURRENT.setup.verdict) && CURRENT.setup.stop;
  f.stop.value = geri ? CURRENT.setup.stop.toFixed(4) : CURRENT.breakout.ok ? CURRENT.breakout.stop.toFixed(4)
    : CURRENT.short.ok ? CURRENT.short.stop.toFixed(4) : "";
  f.kind.value = geri ? "geri" : CURRENT.breakout.ok ? "kirilim" : CURRENT.short.ok ? "kisa" : "geri";
  showTab("pozisyon");
  f.entry.focus();
});
$("#an-bt").addEventListener("click", () => { $("#bt-q").value = CURRENT.symbol; showTab("backtest"); runBacktest(); });

/* ================================================================ POZİSYONLAR */
async function loadPositions() {
  const body = $("#pos-body");
  body.innerHTML = `<tr><td colspan="10" class="loading">Yükleniyor…</td></tr>`;
  let d;
  try { d = await api("/api/positions"); } catch (e) { body.innerHTML = `<tr><td colspan="10" class="empty">⚠️ ${esc(e.message)}</td></tr>`; return; }
  $("#pos-note").textContent = `Kural: stop = girişten beri en yüksek kapanış − ${d.trail_atr} ATR (kısa vadede ${d.short_trail_atr} ATR ve en fazla ${d.short_hold} gün), sadece yukarı gider.`;
  body.innerHTML = d.positions.length ? d.positions.map((p) => {
    const u = esc(p.unit);
    let st = p.alerted ? '<span class="pill bad">🔴 Stop geldi</span>' : '<span class="pill ok">Açık</span>';
    if (p.partial) st += p.partial_done ? ' <span class="pill info">💰 Yarısı satıldı</span>' : ` <span class="pill">💰 ${num(p.partial_target)}${u}</span>`;
    return `<tr><td>#${p.id}</td><td><b class="click-sym" data-s="${esc(p.symbol)}" style="cursor:pointer">${esc(p.symbol)}</b></td>
      <td class="r">${num(p.entry)}${u}</td><td class="r">${num(p.price)}${u}</td><td class="r">${pct(p.pnl_pct)}</td>
      <td class="r">${num(p.stop)}${u}</td><td class="r">${pct(p.stop_dist_pct)}</td><td class="r">${pct(p.locked_pct)}</td>
      <td>${st}<div class="muted small">${esc(p.kind_label)} · ${p.hold ? `gün ${p.days}/${p.hold}` : `${p.days} gün`} · son güncelleme ${esc(p.last_day)}</div></td>
      <td><button class="ghost" data-close="${p.id}">Kapat</button></td></tr>`;
  }).join("") : `<tr><td colspan="10" class="empty">Açık pozisyon yok. Yukarıdan ekleyebilirsin.</td></tr>`;
  $$("[data-close]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    const exit = prompt("Satış fiyatı (sonucu hesaplamak için, boş bırakabilirsin):", "");
    if (exit === null) return;
    const r = await api(`/api/positions/${b.dataset.close}` + (exit.trim() ? "?exit=" + encodeURIComponent(exit.trim()) : ""), { method: "DELETE" });
    toast(r.message);
    loadPositions();
  })));
  $$(".click-sym").forEach((el) => el.addEventListener("click", () => openAnalysis(el.dataset.s)));
}
$("#pos-refresh").addEventListener("click", loadPositions);
$("#pos-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = e.target;
  busy($("button[type=submit]", f), async () => {
    const r = await api("/api/positions", { method: "POST", body: { symbol: f.symbol.value, entry: f.entry.value, stop: f.stop.value, partial: f.partial.checked, kind: f.kind.value } });
    toast(r.message, 7000);
    f.reset();
    loadPositions();
  });
});

/* ================================================================ ALARMLAR */
const AL_HELP = {
  alarm: ["BTC > 100000", "Örnek: BTC > 100000 · THYAO < 300 · ETH 2000 (yön yazmazsan otomatik)"],
  degisim: ["BTC -5 1h", "Örnek: BTC -5 1h (1 saatte %5 düşüş) · THYAO 3 24h · pencere: 1h, 4h, 24h"],
  rsi: ["THYAO < 30 4h", "Örnek: THYAO < 30 4h · BTC > 70 1d · mum: 5m 15m 1h 4h 1d"],
  kesisim: ["BTC 50 200 1d", "Örnek: BTC 50 200 1d (MA50/MA200 kesişiminde haber ver)"],
  kosul: ["BTC rsi<30 fiyat>ma200", "Örnek: BTC rsi<30 fiyat>ma200 · ETH stoch<20@4h macd>0@4h · koşulların hepsi sağlanınca"],
};
let INDICATORS = {};
function alHelp() {
  const [ph, help] = AL_HELP[$("#al-kind").value];
  $("#al-args").placeholder = ph;
  let h = esc(help);
  if ($("#al-kind").value === "kosul" && Object.keys(INDICATORS).length)
    h += "<br>Göstergeler: " + Object.entries(INDICATORS).map(([k, v]) => `<b>${esc(k)}</b> (${esc(v)})`).join(" · ");
  $("#al-help").innerHTML = h;
}
$("#al-kind").addEventListener("change", alHelp);

async function loadAlerts() {
  let d;
  try { d = await api("/api/alerts"); } catch (e) { $("#al-list").innerHTML = `<li class="empty">⚠️ ${esc(e.message)}</li>`; return; }
  INDICATORS = d.indicators;
  alHelp();
  $("#al-list").innerHTML = d.alerts.length ? d.alerts.map((a) => `<li><span class="ico">${a.armed ? "🔔" : "✔️"}</span>
      <div class="body">#${a.id} · ${esc(a.text)}${a.armed ? "" : '<div class="detail">Tetiklendi; koşul bozulunca yeniden kurulur.</div>'}</div>
      <button class="ghost" data-del="${a.id}">Sil</button></li>`).join("") : `<li class="empty">Henüz alarm yok.</li>`;
  $$("[data-del]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    const r = await api(`/api/alerts/${b.dataset.del}`, { method: "DELETE" }); toast(r.message); loadAlerts();
  })));
  $("#wl-chips").innerHTML = d.watchlist.length ? d.watchlist.map((w) => `<span class="chip">${esc(w.symbol)}<button data-unwatch="${esc(w.symbol)}" aria-label="Çıkar">✕</button></span>`).join("")
    : `<span class="empty">Liste boş.</span>`;
  $$("[data-unwatch]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    const r = await api(`/api/watchlist/${encodeURIComponent(b.dataset.unwatch)}`, { method: "DELETE" }); toast(r.message); loadAlerts();
  })));
  const scan = d.auto_scan ? d.auto_scan.replace("|", " · ") : "kapalı";
  $("#al-settings").textContent = `Günlük özet: ${d.summary_time || "kapalı"} · otomatik tarama: ${scan} (Telegram'dan /ozet ve /firsat otomatik ile ayarlanır)`;
}
$("#al-form").addEventListener("submit", (e) => {
  e.preventDefault();
  busy($("button[type=submit]", e.target), async () => {
    const r = await api("/api/alerts", { method: "POST", body: { kind: $("#al-kind").value, args: $("#al-args").value } });
    toast(r.message, 7000); $("#al-args").value = ""; loadAlerts();
  });
});
$("#wl-form").addEventListener("submit", (e) => {
  e.preventDefault();
  busy($("button[type=submit]", e.target), async () => {
    const r = await api("/api/watchlist", { method: "POST", body: { symbols: $("#wl-input").value } });
    toast(r.message); $("#wl-input").value = ""; loadAlerts();
  });
});

/* ================================================================ BACKTEST */
let btChart = null;
async function runBacktest() {
  const q = $("#bt-q").value.trim();
  if (!q) return;
  const conds = $("#bt-conds").value.trim();
  const out = $("#bt-out");
  out.innerHTML = `<div class="card loading">${esc(q)} test ediliyor… (birkaç saniye)</div>`;
  let d;
  try { d = await api(`/api/backtest?q=${encodeURIComponent(q)}&conds=${encodeURIComponent(conds)}`); } catch (e) { out.innerHTML = `<div class="banner err">⚠️ ${esc(e.message)}</div>`; return; }
  if (d.text) { out.innerHTML = `<div class="card"><pre class="report">${esc(d.text)}</pre></div>`; return; }
  const bh = d.buy_hold[d.buy_hold.length - 1].value - 100;
  let h = `<div class="card"><h2>${esc(d.symbol)} · ${esc(d.from)} – ${esc(d.to)}</h2>
    <p class="muted small">Giriş sinyalden sonraki gün açılışta (kapanıştan sonra görülür) · çıkış iz süren stop · en fazla 60 gün · %0,2 komisyon dahil · al-ve-tut ${pct(bh)}</p>
    <div class="legend" style="margin:8px 0"><span><i style="background:var(--ma50)"></i>Geri çekilme</span><span><i style="background:var(--up)"></i>Günlük hacimli kırılım</span><span><i style="background:var(--warn)"></i>Kısa vade</span><span><i style="background:var(--muted)"></i>Al-ve-tut</span></div>
    <div id="chart-bt" class="chart"></div><p class="muted small">100 birimin seyri (işlemler art arda yapılsaydı) · logaritmik ölçek.</p></div><div class="grid2">`;
  for (const s of d.strategies) {
    const t = s.stats;
    h += `<div class="card"><h3>${esc(s.label)}</h3>`;
    if (!t) { h += `<p class="empty">Bu dönemde sinyal oluşmadı.</p></div>`; continue; }
    h += `<div class="grid4" style="margin:10px 0">
      <div class="stat"><div class="k">İşlem</div><div class="v">${t.n}</div></div>
      <div class="stat"><div class="k">Kazanma</div><div class="v">%${num(t.win * 100, 0)}</div></div>
      <div class="stat"><div class="k">Ort. işlem</div><div class="v">${pct(t.avg * 100, 2)}</div></div>
      <div class="stat"><div class="k">Toplam</div><div class="v">${pct(t.total * 100)}</div></div></div>
      <details><summary>İşlemler (${s.trades.length})</summary><div class="table-wrap"><table><thead><tr><th>Tarih</th><th class="r">Giriş</th><th class="r">Çıkış</th><th class="r">Sonuç</th><th>Neden</th><th class="r">Gün</th></tr></thead><tbody>
      ${[...s.trades].reverse().map((x) => `<tr><td>${esc(x.date)}</td><td class="r">${num(x.entry)}</td><td class="r">${num(x.exit)}</td><td class="r">${pct(x.ret * 100)}</td><td>${esc(x.reason)}</td><td class="r">${x.days}</td></tr>`).join("")}
      </tbody></table></div></details></div>`;
  }
  h += `</div><div class="banner warn small">Geçmiş performans geleceği garanti etmez. Az işlem sayısında sonuçlar tesadüfi olabilir; kayma ve vergi dahil değil.</div>`;
  out.innerHTML = h;
  if (btChart) { btChart.chart.remove(); charts = charts.filter((c) => c !== btChart); }
  const el = $("#chart-bt");
  if (!window.LightweightCharts) return;
  const chart = LightweightCharts.createChart(el, chartOpts(el, { rightPriceScale: { borderColor: css("--border"), mode: 1 }, timeScale: { borderColor: css("--border"), minBarSpacing: 0.05 } }));
  btChart = { chart, el };
  charts.push(btChart);
  const add = (data, color, w = 2) => { const s = chart.addLineSeries({ color, lineWidth: w, priceLineVisible: false }); s.setData(data); };
  add(d.buy_hold, css("--muted"), 1);
  const cols = { geri: css("--ma50"), kirilim: css("--up"), kisa: css("--warn") };
  d.strategies.forEach((s) => s.equity.length > 1 && add(dedupe(s.equity), cols[s.kind]));
  chart.timeScale().fitContent();
}
function dedupe(pts) { const m = new Map(); pts.forEach((p) => m.set(p.time, p)); return [...m.values()]; }
$("#bt-form").addEventListener("submit", (e) => { e.preventDefault(); busy($("button[type=submit]", e.target), runBacktest); });

let portfolioChart = null;
async function runPortfolio(form) {
  const out = $("#portfolio-out");
  if (portfolioChart) {
    portfolioChart.chart.remove();
    charts = charts.filter((item) => item !== portfolioChart);
    portfolioChart = null;
  }
  const query = new URLSearchParams(new FormData(form));
  out.innerHTML = '<div class="card loading">Piyasa verisi yükleniyor ve portföy oynatılıyor…</div>';
  let r;
  try {
    r = await api(`/api/backtest/portfolio?${query}`);
  } catch (e) {
    out.innerHTML = `<div class="banner err">⚠️ ${esc(e.message)}</div>`;
    return;
  }
  const money = (value) => `${num(value)}${esc(r.currency)}`;
  const tradePrice = (price, fx) => num(price) + (fx == null ? "" : `<div class="muted small">Kur ${num(fx, 4)}</div>`);
  const stats = [
    ["Dönem sonu", money(r.equity)], ["Portföy getirisi", pct(r.return_pct, 2)],
    ["Gün sonu en büyük düşüş", pct(r.max_drawdown_pct, 2)], ["İşlem maliyeti", money(r.fees)],
  ];
  const coverage = Object.entries(r.coverage).map(([market, x]) =>
    `${market === "bist" ? "BIST" : "Kripto"} ${x.usable}/${x.requested} sembol · ${esc(x.first_scan)} → ${esc(x.last_scan)}`);
  const gaps = [];
  if (r.hourly_missing) gaps.push(`${r.hourly_missing} sembolde saatlik veri alınamadı.`);
  if (r.fx_skipped_buys) gaps.push(`${r.fx_skipped_buys} alış tarihsel kur eksikliği nedeniyle atlandı.`);
  if (r.pending_fx) gaps.push(`${r.pending_fx} satış tarihsel kur bekliyor.`);
  out.innerHTML = `<div class="card">
    <h3>Portföy sonucu · ${esc(r.from)} – ${esc(r.to)}</h3>
    <div class="grid4">${stats.map(([key, value]) => `<div class="stat"><div class="k">${key}</div><div class="v">${value}</div></div>`).join("")}</div>
    <p class="muted small">Başlangıç ${money(r.start_cash)} · kapanan ${r.n_trades} (${r.wins} kazanan) · açık ${r.n_open} · bekleyen emir ${r.n_orders}</p>
    <div id="portfolio-chart" class="chart"></div>
    <p class="muted small">${coverage.join(" / ")}</p>
    ${gaps.map((gap) => `<div class="banner warn small">⚠️ ${esc(gap)}</div>`).join("")}
    <p class="muted small">Bugünkü tarama evreni kullanılır. Gün içi kırılımlar saatlik kapanışla oynatılır. Açık pozisyonlar dönem sonunda değerlenir. Kayma ve vergi dahil değildir.</p>
    ${r.trades.length ? `<details><summary>Kapanan işlemler (${r.trades.length})</summary>
    <div class="table-wrap"><table><thead><tr><th>Sembol</th><th>Tür</th><th>Giriş</th><th>Çıkış</th><th class="r">Alış</th>
    <th class="r">Satış</th><th class="r">Net kâr / zarar</th><th>Neden</th></tr></thead><tbody>
    ${r.trades.map((t) => `<tr><td>${esc(t.symbol)}</td><td>${esc(simTradeLabel(t))}</td><td>${esc(t.opened)}</td><td>${esc(t.closed)}</td>
      <td class="r">${tradePrice(t.entry, t.entry_fx)}</td><td class="r">${tradePrice(t.exit, t.exit_fx)}</td>
      <td class="r">${money(t.pnl)}</td><td>${esc(t.reason)}</td></tr>`).join("")}
    </tbody></table></div></details>` : '<p class="empty">Dönemde kapanan işlem yok.</p>'}</div>`;
  if (!window.LightweightCharts) return;
  const el = $("#portfolio-chart");
  const chart = LightweightCharts.createChart(el, chartOpts(el));
  portfolioChart = { chart, el };
  charts.push(portfolioChart);
  chart.addLineSeries({ color: css("--up"), lineWidth: 2 }).setData(r.curve);
  chart.timeScale().fitContent();
}
$("#portfolio-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  busy($("button[type=submit]", form), () => runPortfolio(form));
});

/* ---------------- başlangıç ---------------- */
function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (h.startsWith("analiz/")) {
    const s = h.slice(7);
    if (!CURRENT || CURRENT.symbol !== s.toUpperCase()) openAnalysis(s);
    else showTab("analiz");
  } else if (["firsat", "analiz", "pozisyon", "alarm", "backtest", "sim"].includes(h)) showTab(h);
}
window.addEventListener("hashchange", route);
(function init() {
  route();
  alHelp();
})();
