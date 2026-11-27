/* Ops Cockpit: a static app that reads the JSON files written by run_pipeline.py.
   Two audiences: managers (Executive view, Orders) and analysts (everything else). */
"use strict";

/* chart colours are read from the CSS tokens and resolved to rgb, so tokens.css stays the only palette */
function token(name) {
  const cv = document.createElement("canvas"); cv.width = cv.height = 1;
  const ctx = cv.getContext("2d");
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  ctx.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
  return a === 255 ? `rgb(${r},${g},${b})` : `rgba(${r},${g},${b},${(a / 255).toFixed(2)})`;
}
const C = {};
function readTokens() {
  Object.assign(C, { blue: token("--color-accent"), blueText: token("--color-accent-text"), blueDim: token("--color-accent-dim"),
    amber: token("--color-signal"), amberText: token("--color-signal-text"), grey: token("--color-slate"), light: token("--color-st-transit"),
    text: token("--color-ink"), muted: token("--color-muted"), line: token("--color-rule"), lineStrong: token("--color-rule-2"),
    panel: token("--color-paper-2"), tip: token("--color-paper-4"), heat0: token("--color-paper-head") });
}
const FILES = ["overview", "delivery", "risk", "customers", "funnel", "reviews", "forecast", "quality", "voices"];
const PAGES = {
  brief: { title: "Month at a glance", sub: "One real order, the month in plain words, what customers say, and what needs a decision." },
  orders: { title: "Orders", sub: "Every order from April to July 2018, with its status, both delivery promises and the late-risk score it got at checkout." },
  overview: { title: "Monthly KPIs", sub: "Monthly KPIs against the previous month, and the actions the numbers call for." },
  delivery: { title: "Delivery promise", sub: "How many days to promise at checkout. Backtested on April to July 2018, months the models never saw." },
  risk: { title: "Delay prediction", sub: "Which orders will miss the promised date, scored at the moment of purchase." },
  customers: { title: "Customers", sub: "Who buys, who comes back, and what to do with each group." },
  sellers: { title: "Seller funnel", sub: "From marketing lead to closed deal to a seller who actually sells." },
  reviews: { title: "Reviews", sub: "What drives 1-star reviews, from the scores and from 40k Portuguese comments." },
  forecast: { title: "Forecast", sub: "Weekly orders, with the accuracy each method reached in a rolling backtest." },
  quality: { title: "Data quality", sub: "The raw data as it arrived: what was wrong with it and how each problem was handled." },
};
const STATE_NAMES = { AC: "Acre", AL: "Alagoas", AM: "Amazonas", AP: "Amapá", BA: "Bahia", CE: "Ceará", DF: "Federal District",
  ES: "Espírito Santo", GO: "Goiás", MA: "Maranhão", MG: "Minas Gerais", MS: "Mato Grosso do Sul", MT: "Mato Grosso", PA: "Pará",
  PB: "Paraíba", PE: "Pernambuco", PI: "Piauí", PR: "Paraná", RJ: "Rio de Janeiro", RN: "Rio Grande do Norte", RO: "Rondônia",
  RR: "Roraima", RS: "Rio Grande do Sul", SC: "Santa Catarina", SE: "Sergipe", SP: "São Paulo", TO: "Tocantins" };
const D = {};
const charts = [];
let month = null;

/* ---------- formatting ---------- */
const nf = (d = 0) => new Intl.NumberFormat("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
const fmtInt = (v) => (v == null ? "n/a" : nf(0).format(v));
const fmtPct = (v, d = 1) => (v == null ? "n/a" : `${nf(d).format(v * 100)}%`);
const fmtNum = (v, d = 1) => (v == null ? "n/a" : nf(d).format(v));
const fmtBRL = (v) => {
  if (v == null) return "n/a";
  if (Math.abs(v) >= 1e6) return `R$${nf(2).format(v / 1e6)}M`;
  if (Math.abs(v) >= 1e3) return `R$${nf(0).format(v / 1e3)}k`;
  return `R$${nf(0).format(v)}`;
};
const fmtMoney = (v) => (v == null ? "n/a" : `R$${nf(2).format(v)}`);
const monthLabel = (m) => new Date(`${m}T00:00:00`).toLocaleDateString("en-US", { month: "short", year: "numeric" });
const monthLong = (m) => new Date(`${m}T00:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" });
const monthShort = (m) => new Date(`${m}T00:00:00`).toLocaleDateString("en-US", { month: "short" });
const dayLabel = (d) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric" });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pretty = (s) => String(s ?? "").replace(/_/g, " ");
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
// city names arrive lower-case; Portuguese particles (de, do, da...) stay lower-case
const titleCase = (s) => String(s ?? "").split(" ").map((w, i) => (i > 0 && /^(de|do|da|dos|das|e)$/.test(w) ? w : cap(w))).join(" ");

/* ---------- small builders ---------- */
function panel(span, title, sub, body, id) {
  return `<section class="panel span-${span}" ${id ? `id="${id}"` : ""}>
    ${title ? `<div class="panel-head"><div><h2>${title}</h2>${sub ? `<p class="sub">${sub}</p>` : ""}</div></div>` : ""}
    ${body}</section>`;
}
function table(cols, rows) {
  const head = cols.map((c) => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("");
  const body = rows.map((r) => `<tr>${cols.map((c) => `<td class="${c.num ? "num" : ""}">${c.fmt ? c.fmt(r[c.key], r) : esc(r[c.key])}</td>`).join("")}</tr>`).join("");
  return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}
/* change vs. the previous month as a coloured chip; points=true for rates (percentage points) */
function deltaChip(cur, prev, { goodWhenUp = true, points = false } = {}) {
  if (cur == null || prev == null || prev === 0) return `<span class="chip flat">no prior month</span>`;
  const diff = points ? (cur - prev) * 100 : (cur / prev - 1) * 100;
  if (Math.abs(diff) < 0.05) return `<span class="chip flat">flat</span>`;
  const good = (diff > 0) === goodWhenUp;
  return `<span class="chip ${good ? "good" : "bad"}">${diff > 0 ? "↑" : "↓"} ${nf(1).format(Math.abs(diff))}${points ? " pts" : "%"}</span>`;
}
const kpi = (label, value, chip, hint, lead = false) => `<div class="stat ${lead ? "lead" : ""}"><p class="label">${label}</p>
  <p class="value">${value}</p><div class="delta-row">${chip}<span class="hint">${hint}</span></div></div>`;
const strip = (cols, items) => `<div class="stat-strip span-12" style="--cols:${cols}">${items}</div>`;

/* ---------- charts ---------- */
const tipBase = () => ({ backgroundColor: C.tip, borderColor: C.lineStrong, textStyle: { color: C.text, fontSize: 12 }, extraCssText: "border-radius:10px;" });
function chart(id, option) {
  const el = document.getElementById(id);
  if (!el || !window.echarts) return;
  const c = echarts.init(el, null, { renderer: "svg" });
  c.setOption(Object.assign({
    textStyle: { fontFamily: "Manrope, Segoe UI, Arial, sans-serif", color: C.muted },
    grid: { left: 52, right: 18, top: 30, bottom: 34, containLabel: false },
    tooltip: Object.assign({ trigger: "axis" }, tipBase()),
    animationDuration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 500,
  }, option));
  charts.push(c);
}
const axis = (extra = {}) => Object.assign({
  axisLine: { lineStyle: { color: C.line } }, axisTick: { show: false },
  axisLabel: { color: C.muted, fontSize: 11 }, splitLine: { lineStyle: { color: C.line } },
}, extra);
const pctAxis = (extra = {}) => axis(Object.assign({ axisLabel: { color: C.muted, fontSize: 11, formatter: (v) => `${Math.round(v * 100)}%` } }, extra));
const tip = (extra) => Object.assign(tipBase(), extra);
window.addEventListener("resize", () => charts.forEach((c) => c.resize()));

/* ---------- Brazil tile map: one square per state, roughly where it sits ---------- */
const TILES = { RR: [2, 0], AP: [4, 0], AM: [1, 1], PA: [3, 1], MA: [4, 1], CE: [5, 1], RN: [6, 1], AC: [0, 2], RO: [1, 2],
  TO: [3, 2], PI: [4, 2], PE: [5, 2], PB: [6, 2], MT: [2, 3], GO: [3, 3], BA: [4, 3], SE: [5, 3], AL: [6, 3],
  MS: [2, 4], DF: [3, 4], MG: [4, 4], ES: [5, 4], PR: [2, 5], SP: [3, 5], RJ: [4, 5], RS: [1, 6], SC: [2, 6] };
const LATE_BANDS = [[0.05, "t-1"], [0.10, "t-2"], [0.15, "t-3"], [Infinity, "t-4"]];
const lateColour = (rate) => (rate == null ? "t-0" : LATE_BANDS.find(([max]) => rate <= max)[1]);
function tileMap(byState, valueKey, colour, labelFmt) {
  const map = Object.fromEntries(byState.map((s) => [s.state ?? s.customer_state, s]));
  let cells = "";
  for (let r = 0; r < 7; r++) for (let c = 0; c < 7; c++) {
    const st = Object.keys(TILES).find((k) => TILES[k][0] === c && TILES[k][1] === r);
    if (!st) { cells += `<div class="tile empty"></div>`; continue; }
    const row = map[st];
    // fewer than 30 orders: a rate would be noise (1 late order out of 3 = "33%"), so don't colour it
    const few = !row || row.orders < 30;
    const v = few ? null : row[valueKey];
    const title = row ? `${STATE_NAMES[st]}: ${few ? "too few orders to rate" : labelFmt(v)} (${fmtInt(row.orders)} orders)` : `${STATE_NAMES[st]}: no orders`;
    cells += `<div class="tile ${colour(v)} ${few ? "few" : ""}" title="${title}" aria-label="${title}">${st}<span>${few ? "few" : labelFmt(v)}</span></div>`;
  }
  return `<div class="tilemap" role="img" aria-label="Map of Brazilian states">${cells}</div>`;
}
const lateLegend = `<div class="legend"><span><i class="t-1"></i>5% late or less</span><span><i class="t-2"></i>5 to 10%</span><span><i class="t-3"></i>10 to 15%</span><span><i class="t-4"></i>over 15%</span><span><i class="t-0"></i>under 30 orders</span></div>`;

function monthPicker() {
  const months = D.overview.months;
  if (!month) month = months[months.length - 1].month;
  document.getElementById("controls").innerHTML = `<label for="month">Month</label>
    <select id="month">${months.map((m) => `<option value="${m.month}" ${m.month === month ? "selected" : ""}>${monthLong(m.month)}</option>`).join("")}</select>`;
  document.getElementById("month").addEventListener("change", (e) => { month = e.target.value; render(); });
}

/* ================= managers: executive view ================= */
function brief() {
  monthPicker();
  const months = D.overview.months;
  const i = months.findIndex((m) => m.month === month);
  const cur = months[i], prev = months[i - 1] || null;
  const vs = prev ? `vs. ${monthShort(prev.month)}` : "";
  const states = D.overview.states.filter((s) => s.month === month);
  const big = states.filter((s) => s.orders >= 100).sort((a, b) => b.late_rate - a.late_rate);
  const worst = big[0];

  // plain-language reading of the month: one sentence per question a manager asks
  const salesChange = prev ? cur.gmv / prev.gmv - 1 : 0;
  const onTimeOf100 = Math.round((1 - cur.late_rate) * 100);
  const lateUp = prev ? cur.late_rate - prev.late_rate : 0;
  const deliveriesOk = cur.late_rate <= 0.08 && lateUp < 0.02;
  const items = [
    { ok: salesChange > -0.05, sign: salesChange >= 0 ? "↑" : "↓", title: "Sales",
      text: `Revenue was <b>${fmtBRL(cur.gmv)}</b> from <b>${fmtInt(cur.orders)}</b> orders${prev ? `, ${salesChange >= 0 ? "up" : "down"} <b>${fmtPct(Math.abs(salesChange), 0)}</b> from ${monthLong(prev.month).split(" ")[0]}` : ""}.` },
    { ok: deliveriesOk, sign: deliveriesOk ? "✓" : "!", title: "Deliveries",
      text: `<b>${onTimeOf100} of every 100</b> orders arrived on time.${worst ? ` Most delays were in <b>${STATE_NAMES[worst.state]}</b> (${fmtPct(worst.late_rate, 0)} late).` : ""}` },
    { ok: cur.avg_review >= 4.0, sign: "★", title: "Customer satisfaction",
      text: `Customers rated their orders <b>${fmtNum(cur.avg_review, 1)} out of 5</b>; about <b>1 in ${Math.max(1, Math.round(1 / cur.bad_review_rate))}</b> gave 1 or 2 stars. Six in ten late orders end in a 1 or 2 star review.` },
    { ok: true, sign: "i", title: "Delivery promise",
      text: `Customers were promised <b>${fmtNum(cur.avg_promised_days, 0)} days</b> and waited <b>${fmtNum(cur.avg_delivery_days, 0)}</b> on average. A shorter promise wins more sales at checkout; the promise engine cuts about 2 days without adding delays.` },
  ];
  const reading = `<div class="reading">${items.map((it) => `<div class="reading-item"><span class="light ${it.ok ? "ok" : "warn"}" aria-hidden="true">${it.sign}</span>
    <div><h3>${it.title}</h3><p>${it.text}</p></div></div>`).join("")}</div>`;

  const order = { high: 0, medium: 1, low: 2 };
  const acts = D.overview.actions.filter((a) => a.month === month).sort((a, b) => order[a.severity] - order[b.severity]);
  const todo = acts.length
    ? `<div class="todo">${acts.slice(0, 3).map((a) => `<div class="todo-item"><p class="who"><span class="sev ${a.severity}">${a.severity === "high" ? "Urgent" : a.severity === "medium" ? "This month" : "Watch"}</span>${esc(a.owner)}</p>
        <h3>${esc(a.title)}</h3><p>${esc(a.detail)}</p></div>`).join("")}</div>
       ${acts.length > 3 ? `<p class="note">${acts.length - 3} more in <a href="#overview">Monthly KPIs</a>.</p>` : ""}`
    : `<p class="empty">Nothing needs a decision this month: every monitored number is within its usual range.</p>`;

  document.getElementById("view").innerHTML = `<div class="grid">
    ${storyPanel()}
    ${strip(4, kpi("Revenue", fmtBRL(cur.gmv), deltaChip(cur.gmv, prev?.gmv), vs, true)
      + kpi("Orders", fmtInt(cur.orders), deltaChip(cur.orders, prev?.orders), vs)
      + kpi("Delivered on time", fmtPct(1 - cur.late_rate), deltaChip(1 - cur.late_rate, prev ? 1 - prev.late_rate : null, { points: true }), vs)
      + kpi("Customer rating", `${fmtNum(cur.avg_review, 2)} ★`, deltaChip(cur.avg_review, prev?.avg_review), vs))}
    ${panel(7, `${monthLong(month)} in plain words`, "", reading)}
    ${panel(5, "What needs a decision", `${acts.length ? `${acts.length} alert${acts.length > 1 ? "s" : ""}, most urgent first` : "No alerts"}. Each rule compares the month with the 3 before it.`, todo)}
    ${voicesPanel()}
    <section class="panel span-12 watch" id="watch" aria-labelledby="watch-title"><div class="panel-head"><div><h2 id="watch-title">Orders likely to arrive late</h2>
      <p class="sub">Spotted the moment they were bought, before anything went wrong. These customers are worth a heads-up.</p></div></div>
      <div id="watch-body"><div class="skeleton"></div></div></section>
    ${panel(8, "Revenue by month", "Selected month highlighted", `<div class="chart" id="c-rev"></div>`)}
    ${panel(4, "Where deliveries were late", monthLong(month), tileMap(states, "late_rate", lateColour, (v) => fmtPct(v, 0)) + lateLegend)}
  </div>`;

  chart("c-rev", {
    grid: { left: 58, right: 12, top: 16, bottom: 30 },
    xAxis: axis({ type: "category", data: months.map((m) => monthLabel(m.month)) }),
    yAxis: axis({ type: "value", axisLabel: { color: C.muted, fontSize: 11, formatter: (v) => fmtBRL(v) } }),
    tooltip: tip({ trigger: "axis", valueFormatter: (v) => fmtBRL(v) }),
    series: [{ name: "Revenue", type: "bar", barWidth: "58%",
      data: months.map((m) => ({ value: m.gmv, itemStyle: { color: m.month === month ? C.blueText : C.blueDim, borderRadius: [6, 6, 0, 0] } })) }],
  });
  watchList();
  storyFix();
}

/* one real order, told from purchase to review */
function storyPanel() {
  const st = D.voices.story;
  const days = (a, b) => Math.round((new Date(`${b}T00:00:00`) - new Date(`${a}T00:00:00`)) / 864e5);
  const steps = [
    ["Bought", st.purchased, `${esc(cap(pretty(st.main_category)))}, ${fmtMoney(st.order_value)}`],
    ["With the carrier", st.handed_to_carrier, `the seller in ${STATE_NAMES[st.seller_state]} shipped the next day`],
    ["Promised date", st.promised, `${st.promised_days} days after buying`],
    ["Arrived", st.delivered, `${days(st.promised, st.delivered)} days after the promise`],
  ];
  return `<section class="panel span-12 story" aria-labelledby="story-title">
    <div class="story-quote">
      <h2 id="story-title" class="visually-hidden">One real order</h2>
      <blockquote lang="pt-BR">“${esc(st.text_pt)}”</blockquote>
      <p class="story-en">“${esc(st.text_en)}”</p>
      <p class="story-who">A customer in ${esc(titleCase(st.customer_city))}, ${STATE_NAMES[st.customer_state]}, who gave the order ${st.review_score} of 5 stars.</p>
    </div>
    <div class="story-side">
      <ol class="timeline">${steps.map(([what, when, note], i) => `<li class="${i === 3 ? "late" : ""}"><span class="when">${dayLabel(when)}</span><span class="what">${what}</span><span class="tnote">${note}</span></li>`).join("")}</ol>
      <p class="story-fix" id="story-fix">Real order #${st.id}, May 2018.</p>
    </div>
  </section>`;
}
async function storyFix() {
  const el = document.getElementById("story-fix");
  if (!el) return;
  try {
    const ob = await orderBook();
    const r = ob.rows.find((x) => x.id === D.voices.story.id);
    if (!r || r.engine == null || !document.body.contains(el)) return;
    const kept = r.days <= r.engine;
    el.innerHTML = `With the promise engine, this customer would have been told <b>${r.engine} days</b> instead of ${r.olist}, ${kept ? "and the present would have arrived on the promised day" : `still ${r.days - r.engine} days short`}. Real order #${r.id}, May 2018.`;
  } catch { /* the line keeps its plain fallback */ }
}

/* the words customers use, counted over every comment, and six of them in full */
function voicesPanel() {
  const v = D.voices, max = (side) => Math.max(...v.phrases.filter((p) => p.side === side).map((p) => p.share));
  const col = (side, title, quotesSide) => {
    const list = v.phrases.filter((p) => p.side === side);
    const m = max(side), n = list[0]?.group_comments;
    // phrase size follows how many customers wrote it (square root, so the top phrase does not swallow the rest)
    const size = (share) => `${(0.95 + Math.sqrt(share / m) * 1.25).toFixed(2)}rem`;
    return `<div class="voice-col ${side}">
      <h3>${title}</h3><p class="sub">${fmtInt(n)} comments</p>
      <ul class="phrases">${list.map((p) => `<li><span class="pt" lang="pt-BR" style="font-size:${size(p.share)}">${esc(p.phrase)}</span>
        <span class="en">${esc(p.en || "")}</span><span class="count">${fmtInt(p.comments)}</span></li>`).join("")}</ul>
      <div class="quotes">${v.voices.filter((q) => q.side === quotesSide).map((q) => `<figure class="quote">
        <blockquote lang="pt-BR">“${esc(q.text_pt)}”</blockquote><p class="en">“${esc(q.text_en)}”</p>
        <figcaption>${esc(titleCase(q.customer_city))}, ${STATE_NAMES[q.customer_state]}. ${q.side === "late" ? `${q.days_vs_promise} days late` : `${-q.days_vs_promise} days early`}, ${q.review_score} of 5 stars</figcaption></figure>`).join("")}</div>
    </div>`;
  };
  return `<section class="panel span-12" aria-labelledby="voices-title"><div class="panel-head"><div><h2 id="voices-title">What customers write</h2>
    <p class="sub">The phrases most typical of each group, from every review comment on a delivered order; the number is how many customers wrote it. Portuguese originals, my translations.</p></div></div>
    <div class="voice-cols">${col("late", "When the order arrives late", "late")}${col("on_time_5", "When it arrives on time and gets 5 stars", "early")}</div>
  </section>`;
}

/* the signature: the queue of orders the risk model flagged, with what actually happened to them */
async function watchList() {
  const el = document.getElementById("watch-body");
  let ob;
  try { ob = await orderBook(); } catch (err) {
    el.innerHTML = `<div class="error"><h2>The flagged orders didn't load.</h2><p>Check your connection and reload. (${esc(err.message)})</p></div>`; return;
  }
  if (!document.body.contains(el)) return;
  const m = month.slice(0, 7);
  if (m < ob.window.from.slice(0, 7) || m > ob.window.to.slice(0, 7)) {
    el.innerHTML = `<p class="empty">The late-risk model scores the orders of April to July 2018, the months it was tested on, so ${monthLong(month)} has no flagged orders. Pick one of those months to see the queue.</p>
      <button class="btn" type="button" id="go-jul">Show July 2018</button>`;
    document.getElementById("go-jul").addEventListener("click", () => { month = "2018-07-01"; render(); });
    return;
  }
  const rows = ob.rows.filter((r) => r.month === m && r.band === "high").sort((a, b) => b.risk - a.risk);
  const done = rows.filter((r) => r.status === "Late" || r.status === "On time");
  const lateShare = done.length ? done.filter((r) => r.status === "Late").length / done.length : null;
  const top = rows.slice(0, 6);
  el.innerHTML = `<div class="watch-figure"><span class="n">${fmtInt(rows.length)}</span><span class="t">orders flagged in ${monthLong(month)}</span></div>
    <p class="watch-note">${lateShare != null ? `${fmtPct(lateShare, 0)} of them did arrive late, against ${fmtPct(ob.bandLate.rest, 0)} of the other orders. ` : ""}A heads-up message costs almost nothing, and “nobody told me” is what late customers complain about. The six riskiest:</p>
    <div class="table-wrap"><table><thead><tr><th>Order</th><th>Customer</th><th>Category</th><th class="num">Chance of delay</th><th class="num">Promised days, Olist vs. engine</th><th>What happened</th></tr></thead>
    <tbody>${top.map((r) => `<tr data-id="${r.id}" tabindex="0" aria-label="Order ${r.id}, open details">
      <td><span class="oid">#${r.id}</span><div class="cell-sub">${dayLabel(r.purchased)}</div></td>
      <td>${esc(titleCase(r.city))}<div class="cell-sub">${STATE_NAMES[r.state] || r.state}</div></td>
      <td>${esc(cap(pretty(r.category)))}</td>
      <td class="num"><span class="risk high">${fmtPct(r.risk, 0)}</span></td>
      <td class="num">${r.olist ?? "n/a"} d${r.engine != null ? ` <span class="muted">to</span> <b>${r.engine} d</b>` : ""}</td>
      <td><span class="badge b-${STATUS_CLASS[r.status]}">${r.status}</span></td></tr>`).join("")}</tbody></table></div>
    <div class="watch-foot"><p class="watch-note">Open an order to see its promise against its real delivery, and the message to send.</p>
      <button class="btn primary" type="button" id="see-risk">See all ${fmtInt(rows.length)} flagged orders</button></div>`;
  const open = (tr) => { const r = ob.rows.find((x) => x.id === tr.dataset.id); if (r) openDrawer(r, ob, tr); };
  const body = el.querySelector("tbody");
  body.addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) open(tr); });
  body.addEventListener("keydown", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); open(tr); } });
  document.getElementById("see-risk").addEventListener("click", () => {
    Object.assign(ORD, freshFilters(), { month: m, risk: "high" });
    location.hash = `orders?${ordQuery()}`;
  });
}

/* ================= managers: order list ================= */
let OB = null;
function orderBook() {
  if (!OB) OB = fetch("data/orders.json").then((r) => { if (!r.ok) throw new Error(`orders.json: HTTP ${r.status}`); return r.json(); }).then((d) => {
    const ix = Object.fromEntries(d.columns.map((c, i) => [c, i]));
    const cut = d.risk_cutoffs;
    const rows = d.rows.map((a) => {
      const risk = a[ix.risk];
      return { id: a[ix.id], purchased: a[ix.purchased], month: a[ix.purchased].slice(0, 7), state: a[ix.state],
        city: d.cities[a[ix.city]], category: d.categories[a[ix.category]], items: a[ix.items], value: a[ix.value],
        status: a[ix.status], olist: a[ix.olist_promise], engine: a[ix.engine_promise], days: a[ix.delivery_days],
        review: a[ix.review], risk, band: risk == null ? null : risk >= cut.high ? "high" : risk >= cut.medium ? "medium" : "low" };
    });
    const sortedRisk = rows.map((r) => r.risk).filter((v) => v != null).sort((a, b) => a - b);
    const lateIn = (f) => { const x = rows.filter((r) => (r.status === "Late" || r.status === "On time") && f(r)); return x.filter((r) => r.status === "Late").length / x.length; };
    return { rows, sortedRisk, window: d.window, cutoffs: cut,
      bandLate: { high: lateIn((r) => r.band === "high"), medium: lateIn((r) => r.band === "medium"), low: lateIn((r) => r.band === "low"), rest: lateIn((r) => r.band !== "high") },
      months: [...new Set(rows.map((r) => r.month))].sort(),
      states: [...new Set(rows.map((r) => r.state))].sort(),
      categories: [...new Set(rows.map((r) => r.category))].sort() };
  });
  return OB;
}
const STATUS = [["On time", "ontime"], ["Late", "late"], ["In transit", "transit"], ["Processing", "processing"], ["Canceled", "canceled"]];
const STATUS_CLASS = Object.fromEntries(STATUS);
const freshFilters = () => ({ q: "", status: "", state: "", category: "", risk: "", month: "", page: 0 });
const ORD = Object.assign(freshFilters(), { sort: { key: "purchased", dir: -1 } });
const PAGE_SIZE = 25;
const URL_KEYS = ["q", "status", "state", "category", "risk", "month", "page"];
/* filters live in the URL (#orders?status=Late&risk=high), so a view can be shared or reloaded */
function ordQuery() {
  const p = new URLSearchParams();
  URL_KEYS.forEach((k) => { const v = ORD[k]; if (v !== "" && v !== 0 && v != null) p.set(k, String(k === "page" ? v + 1 : v)); });
  if (ORD.sort.key !== "purchased" || ORD.sort.dir !== -1) p.set("sort", `${ORD.sort.dir === 1 ? "" : "-"}${ORD.sort.key}`);
  return p.toString();
}
function readOrdQuery() {
  const q = location.hash.split("?")[1];
  if (!q) return;
  const p = new URLSearchParams(q);
  Object.assign(ORD, freshFilters());
  URL_KEYS.forEach((k) => { if (p.has(k)) ORD[k] = k === "page" ? Math.max(0, Number(p.get(k)) - 1 || 0) : p.get(k); });
  const sort = p.get("sort");
  if (sort) ORD.sort = { key: sort.replace(/^-/, ""), dir: sort.startsWith("-") ? -1 : 1 };
  if (!SORTS[ORD.sort.key]) ORD.sort = { key: "purchased", dir: -1 };
}
const writeOrdQuery = () => { const q = ordQuery(); history.replaceState(null, "", `#orders${q ? `?${q}` : ""}`); };
const SORTS = { purchased: (r) => r.purchased, value: (r) => r.value, olist: (r) => r.olist, days: (r) => r.days, risk: (r) => r.risk, review: (r) => r.review };

function filtered(ob, { ignoreStatus = false } = {}) {
  const q = ORD.q.trim().toLowerCase();
  return ob.rows.filter((r) => (!ORD.month || r.month === ORD.month) && (ignoreStatus || !ORD.status || r.status === ORD.status)
    && (!ORD.state || r.state === ORD.state) && (!ORD.category || r.category === ORD.category) && (!ORD.risk || r.band === ORD.risk)
    && (!q || r.id.includes(q) || r.city.includes(q) || pretty(r.category).includes(q)));
}

async function orders() {
  const view = document.getElementById("view");
  document.getElementById("controls").innerHTML = "";
  view.innerHTML = `<div class="skeleton"></div><div class="skeleton"></div>`;
  let ob;
  try { ob = await orderBook(); } catch (err) {
    showError("The order list didn't load.", `Check your connection and reload. (${esc(err.message)})`); return;
  }
  if (currentPage() !== "orders") return;
  readOrdQuery();
  document.getElementById("controls").innerHTML = `<label for="o-month">Month</label>
    <select id="o-month"><option value="">April to July 2018</option>${ob.months.map((m) => `<option value="${m}" ${ORD.month === m ? "selected" : ""}>${monthLong(`${m}-01`)}</option>`).join("")}</select>
    <button class="btn primary" type="button" id="o-export">Export CSV</button>`;
  const opt = (list, cur, fmt = (x) => x) => list.map((v) => `<option value="${esc(v)}" ${cur === v ? "selected" : ""}>${esc(fmt(v))}</option>`).join("");
  view.innerHTML = `<div class="seg" id="o-cards" role="group" aria-label="Filter by status"></div>
    <div class="toolbar">
      <div class="search"><input type="search" id="o-q" placeholder="Search order ID, city or category" aria-label="Search orders" value="${esc(ORD.q)}"></div>
      <select id="o-state" aria-label="Customer state"><option value="">All states</option>${opt(ob.states, ORD.state, (s) => `${STATE_NAMES[s]} (${s})`)}</select>
      <select id="o-cat" aria-label="Category"><option value="">All categories</option>${opt(ob.categories, ORD.category, (c) => cap(pretty(c)))}</select>
      <select id="o-risk" aria-label="Chance of delay"><option value="">Any chance of delay</option>${opt(["high", "medium", "low"], ORD.risk, (b) => `${cap(b)} chance of delay`)}</select>
    </div>
    <div class="filters" id="o-filters"></div>
    <div class="orders-table"><div class="table-wrap"><table>
      <thead><tr id="o-head"></tr></thead><tbody id="o-body"></tbody></table></div>
      <div class="pager" id="o-pager"></div></div>
    <p class="note">Chance of delay is the model's score at checkout (a logistic regression trained on orders up to January 2018). High is the riskiest 10% of orders, which arrived late ${fmtPct(ob.bandLate.high, 0)} of the time; medium is the next 20% (${fmtPct(ob.bandLate.medium, 0)}); low is the rest (${fmtPct(ob.bandLate.low, 0)}). The engine promise is what the promise engine would have told the customer.</p>`;

  const set = (patch) => { Object.assign(ORD, patch, { page: patch.page ?? 0 }); draw(ob); writeOrdQuery(); };
  let t;
  document.getElementById("o-q").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => set({ q: e.target.value }), 150); });
  document.getElementById("o-state").addEventListener("change", (e) => set({ state: e.target.value }));
  document.getElementById("o-cat").addEventListener("change", (e) => set({ category: e.target.value }));
  document.getElementById("o-risk").addEventListener("change", (e) => set({ risk: e.target.value }));
  document.getElementById("o-month").addEventListener("change", (e) => set({ month: e.target.value }));
  document.getElementById("o-export").addEventListener("click", () => exportCsv(ob));
  document.getElementById("o-cards").addEventListener("click", (e) => {
    const b = e.target.closest("[data-status]"); if (b) set({ status: ORD.status === b.dataset.status ? "" : b.dataset.status });
  });
  document.getElementById("o-filters").addEventListener("click", (e) => {
    const b = e.target.closest("[data-clear]"); if (!b) return;
    if (b.dataset.clear === "all") { Object.assign(ORD, freshFilters()); history.replaceState(null, "", "#orders"); render(); return; }
    set({ [b.dataset.clear]: "" });
    const ctl = { state: "o-state", category: "o-cat", risk: "o-risk", month: "o-month", q: "o-q" }[b.dataset.clear];
    if (ctl) document.getElementById(ctl).value = "";
  });
  document.getElementById("o-head").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sort]"); if (!b) return;
    const k = b.dataset.sort;
    set({ sort: { key: k, dir: ORD.sort.key === k ? -ORD.sort.dir : -1 } });
  });
  const open = (tr) => { const r = ob.rows.find((x) => x.id === tr.dataset.id); if (r) openDrawer(r, ob, tr); };
  const body = document.getElementById("o-body");
  body.addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) open(tr); });
  body.addEventListener("keydown", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); open(tr); } });
  document.getElementById("o-pager").addEventListener("click", (e) => {
    const b = e.target.closest("[data-page]"); if (b) { set({ page: ORD.page + Number(b.dataset.page) }); document.querySelector(".orders-table").scrollIntoView({ block: "nearest" }); }
  });
  draw(ob);
  writeOrdQuery();
}

function draw(ob) {
  // status cards count every filter except status itself, so they work as a breakdown
  const base = filtered(ob, { ignoreStatus: true });
  const counts = Object.fromEntries(STATUS.map(([s]) => [s, 0]));
  base.forEach((r) => { counts[r.status] += 1; });
  document.getElementById("o-cards").innerHTML = `<button type="button" data-status="" aria-pressed="${!ORD.status}">All <span class="n">${fmtInt(base.length)}</span></button>`
    + STATUS.map(([s]) => `<button type="button" data-status="${s}" aria-pressed="${ORD.status === s}" title="${base.length ? fmtPct(counts[s] / base.length, 1) : "0%"} of these orders">${s} <span class="n">${fmtInt(counts[s])}</span></button>`).join("");

  const rows = filtered(ob);
  const f = SORTS[ORD.sort.key], dir = ORD.sort.dir;
  rows.sort((a, b) => { const x = f(a), y = f(b); if (x == null) return 1; if (y == null) return -1; return (x < y ? -1 : x > y ? 1 : 0) * dir; });
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  ORD.page = Math.min(ORD.page, pages - 1);
  const slice = rows.slice(ORD.page * PAGE_SIZE, ORD.page * PAGE_SIZE + PAGE_SIZE);

  const chips = [];
  if (ORD.q.trim()) chips.push(["q", `“${esc(ORD.q.trim())}”`]);
  if (ORD.month) chips.push(["month", monthLong(`${ORD.month}-01`)]);
  if (ORD.status) chips.push(["status", ORD.status]);
  if (ORD.state) chips.push(["state", STATE_NAMES[ORD.state]]);
  if (ORD.category) chips.push(["category", cap(pretty(ORD.category))]);
  if (ORD.risk) chips.push(["risk", `${cap(ORD.risk)} chance of delay`]);
  document.getElementById("o-filters").innerHTML = `<span class="count">${fmtInt(rows.length)} orders</span>
    ${chips.map(([k, label]) => `<span class="fchip">${label}<button type="button" data-clear="${k}" aria-label="Remove filter ${esc(label)}">×</button></span>`).join("")}
    ${chips.length ? `<button type="button" class="linkbtn" data-clear="all">Clear all</button>` : ""}`;

  const th = (label, key, num) => {
    const sorted = ORD.sort.key === key ? (ORD.sort.dir === 1 ? "ascending" : "descending") : "none";
    return key ? `<th class="sortable ${num ? "num" : ""}" aria-sort="${sorted}"><button type="button" data-sort="${key}">${label}<span class="arrow" aria-hidden="true">${sorted === "ascending" ? "▲" : "▼"}</span></button></th>`
      : `<th class="${num ? "num" : ""}">${label}</th>`;
  };
  document.getElementById("o-head").innerHTML = th("Order", "purchased") + th("Customer") + th("Category") + th("Value", "value", true)
    + th("Promised days, Olist vs. engine", "olist", true) + th("Delivered in", "days", true) + th("Status") + th("Chance of delay", "risk") + th("Review", "review");

  const stars = (n) => (n == null ? `<span class="muted">none</span>` : `<span class="stars" aria-label="${n} of 5 stars">${"★".repeat(n)}<span class="off">${"★".repeat(5 - n)}</span></span>`);
  document.getElementById("o-body").innerHTML = slice.length ? slice.map((r) => `<tr data-id="${r.id}" tabindex="0" aria-label="Order ${r.id}, open details">
      <td><span class="oid">#${r.id}</span><div class="cell-sub">${dayLabel(r.purchased)}</div></td>
      <td><span class="cell-main">${esc(titleCase(r.city))}</span><div class="cell-sub">${STATE_NAMES[r.state] || r.state}</div></td>
      <td>${esc(cap(pretty(r.category)))}<div class="cell-sub">${r.items} item${r.items > 1 ? "s" : ""}</div></td>
      <td class="num">${fmtMoney(r.value)}</td>
      <td class="num">${r.olist ?? "n/a"} d${r.engine != null ? ` <span class="muted">to</span> <b>${r.engine} d</b>` : ""}</td>
      <td class="num">${r.days != null ? `${r.days} d` : `<span class="muted">not yet</span>`}</td>
      <td><span class="badge b-${STATUS_CLASS[r.status]}">${r.status}</span></td>
      <td>${r.band ? `<span class="risk ${r.band}"><span class="bars" aria-hidden="true"><i></i><i></i><i></i></span>${cap(r.band)} ${fmtPct(r.risk, 0)}</span>` : `<span class="muted">n/a</span>`}</td>
      <td>${stars(r.review)}</td></tr>`).join("")
    : `<tr><td colspan="9"><p class="empty">No orders match these filters. Remove one of the filters above, or <button type="button" class="linkbtn" data-clear="all">clear them all</button>.</p></td></tr>`;
  document.querySelector("#o-body .linkbtn")?.addEventListener("click", () => { Object.assign(ORD, freshFilters()); render(); });

  const from = rows.length ? ORD.page * PAGE_SIZE + 1 : 0;
  document.getElementById("o-pager").innerHTML = `<span>${fmtInt(from)} to ${fmtInt(Math.min(rows.length, (ORD.page + 1) * PAGE_SIZE))} of ${fmtInt(rows.length)}</span>
    <span>Page ${ORD.page + 1} of ${fmtInt(pages)}</span>
    <div class="btns"><button type="button" class="btn" data-page="-1" ${ORD.page === 0 ? "disabled" : ""}>Previous</button>
    <button type="button" class="btn" data-page="1" ${ORD.page >= pages - 1 ? "disabled" : ""}>Next</button></div>`;
}

function exportCsv(ob) {
  const rows = filtered(ob);
  const head = ["order_id", "purchased", "state", "city", "category", "items", "value_brl", "status", "olist_promise_days", "engine_promise_days", "delivery_days", "review", "late_risk", "risk_band"];
  const q = (v) => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const lines = [head.join(","), ...rows.map((r) => [r.id, r.purchased, r.state, r.city, r.category, r.items, r.value, r.status, r.olist, r.engine, r.days, r.review, r.risk, r.band].map(q).join(","))];
  const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `orders${ORD.month ? `-${ORD.month}` : ""}.csv` });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------- order detail drawer ---------- */
let lastFocus = null;
function openDrawer(r, ob, from) {
  lastFocus = from;
  const d = document.getElementById("drawer");
  const maxDay = Math.max(r.olist ?? 0, r.engine ?? 0, r.days ?? 0) + 4;
  const x = (v) => `${(v / maxDay) * 100}%`;
  const below = (n) => { let lo = 0, hi = ob.sortedRisk.length; while (lo < hi) { const m = (lo + hi) >> 1; if (ob.sortedRisk[m] < n) lo = m + 1; else hi = m; } return lo / ob.sortedRisk.length; };
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

  let story = "";
  if (r.days != null && r.olist != null) {
    const gap = r.olist - r.days;
    story += r.status === "Late" ? `Delivered in <b>${r.days} days</b>, after the date Olist promised (${r.olist} days).`
      : `Delivered in <b>${r.days} days</b>, ${gap > 0 ? `${plural(gap, "day")} before` : "on"} the date Olist promised.`;
    if (r.engine != null) {
      const shorter = r.olist - r.engine;
      const lateBy = r.days - r.engine;
      story += ` The promise engine would have said <b>${r.engine} days</b>${shorter > 0 ? `, ${plural(shorter, "day")} shorter` : shorter < 0 ? `, ${plural(-shorter, "day")} longer` : ", the same"}, and the order would have arrived ${lateBy > 0 ? `<b>${plural(lateBy, "day")} late</b>` : "<b>on time</b>"}.`;
    }
  } else {
    story = r.status === "Canceled" ? "This order was canceled." : `This order hadn't been delivered when the data was exported (status: ${r.status.toLowerCase()}).`;
  }
  const riskText = r.risk == null ? "No risk score: the order is missing data the model needs." :
    `Scored <b>${fmtPct(r.risk, 1)}</b> at checkout, higher than ${fmtPct(below(r.risk), 0)} of orders: <b>${r.band} risk</b>. Orders in this band arrived late ${fmtPct(ob.bandLate[r.band], 0)} of the time.${r.band === "high" ? " The message below costs almost nothing to send." : ""}`;

  d.innerHTML = `<div class="drawer-card">
    <div class="drawer-head"><div><h2 id="drawer-title">Order #${r.id}</h2><p>Bought on ${dayLabel(r.purchased)} in ${esc(titleCase(r.city))}, ${STATE_NAMES[r.state] || r.state}</p></div>
      <button type="button" class="close" id="d-close" aria-label="Close order details">×</button></div>
    <div><span class="badge b-${STATUS_CLASS[r.status]}">${r.status}</span></div>
    <dl class="facts">
      <div class="fact"><dt>Value</dt><dd>${fmtMoney(r.value)}</dd></div>
      <div class="fact"><dt>Items</dt><dd>${r.items}</dd></div>
      <div class="fact"><dt>Category</dt><dd>${esc(cap(pretty(r.category)))}</dd></div>
      <div class="fact"><dt>Review</dt><dd>${r.review != null ? `${r.review} ★` : "None yet"}</dd></div>
    </dl>
    ${r.olist != null ? `<div><p class="section-title">Promise vs. reality</p>
      <div class="promise-line" role="img" aria-label="Olist promised ${r.olist} days, engine ${r.engine ?? "n/a"} days, delivered in ${r.days ?? "n/a"} days">
        <div class="axis"></div>
        <span class="pin olist up" style="left:${x(r.olist)}"><span>Olist ${r.olist} d</span></span>
        ${r.engine != null ? `<span class="pin engine" style="left:${x(r.engine)}"><span>Engine ${r.engine} d</span></span>` : ""}
        ${r.days != null ? `<span class="actual ${r.status === "Late" ? "late" : "ok"}" style="left:${x(r.days)}" title="Delivered in ${r.days} days"></span>` : ""}
      </div></div>` : ""}
    <p class="explain">${story}</p>
    <div><p class="section-title">Chance of delay</p><p class="explain">${riskText}</p></div>
    ${r.band === "high" ? `<div class="msg"><p class="section-title">Heads-up message to send at checkout</p>
      <p class="msg-text" id="msg-text">Hi! Thanks for your order. Deliveries to ${esc(titleCase(r.city))} sometimes take a few extra days, so we'll send you the tracking code as soon as it ships and keep you posted until it arrives.</p>
      <button type="button" class="btn" id="msg-copy">Copy message</button></div>` : ""}
  </div>`;
  d.hidden = false;
  document.body.style.overflow = "hidden";
  document.getElementById("d-close").addEventListener("click", closeDrawer);
  document.getElementById("msg-copy")?.addEventListener("click", async (e) => {
    const b = e.currentTarget;
    try { await navigator.clipboard.writeText(document.getElementById("msg-text").textContent); b.textContent = "Copied to clipboard"; }
    catch { b.textContent = "Select the text to copy it"; }
  });
  document.getElementById("d-close").focus();
}
function closeDrawer() {
  const d = document.getElementById("drawer");
  if (d.hidden) return;
  d.hidden = true; d.innerHTML = ""; document.body.style.overflow = "";
  lastFocus?.focus();
}
document.addEventListener("keydown", (e) => {
  const d = document.getElementById("drawer");
  if (d.hidden) return;
  if (e.key === "Escape") closeDrawer();
  if (e.key === "Tab") { // keep focus inside the dialog
    const f = [...d.querySelectorAll("button, a[href]")]; if (!f.length) return;
    if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
  }
});
document.addEventListener("click", (e) => { if (e.target.id === "drawer") closeDrawer(); });

/* ================= analysts ================= */
function overview() {
  monthPicker();
  const months = D.overview.months;
  const i = months.findIndex((m) => m.month === month);
  const cur = months[i], prev = months[i - 1] || null;
  const vs = prev ? `vs. ${monthShort(prev.month)}` : "";
  const kpis = `<div class="kpis span-12">
    ${kpi("GMV (item sales)", fmtBRL(cur.gmv), deltaChip(cur.gmv, prev?.gmv), vs, true)}
    ${kpi("Orders", fmtInt(cur.orders), deltaChip(cur.orders, prev?.orders), vs)}
    ${kpi("Average order", fmtBRL(cur.avg_order_value), deltaChip(cur.avg_order_value, prev?.avg_order_value), vs)}
    ${kpi("Delivered on time", fmtPct(1 - cur.late_rate), deltaChip(1 - cur.late_rate, prev ? 1 - prev.late_rate : null, { points: true }), vs)}
    ${kpi("Average review", `${fmtNum(cur.avg_review, 2)} ★`, deltaChip(cur.avg_review, prev?.avg_review), vs)}
    ${kpi("New customers", fmtInt(cur.new_customers), deltaChip(cur.new_customers, prev?.new_customers), vs)}
  </div>`;

  const acts = D.overview.actions.filter((a) => a.month === month);
  const actionsHtml = acts.length ? `<div class="actions">${acts.map((a) => `<div class="action">
      <span class="sev ${a.severity}">${a.severity}</span>
      <div><h3>${esc(a.title)}</h3><p class="owner">${esc(a.owner)}</p><p>${esc(a.detail)}</p></div></div>`).join("")}</div>`
    : `<p class="empty">No alerts this month: every monitored metric is within its normal range.</p>`;

  const states = D.overview.states.filter((s) => s.month === month);
  document.getElementById("view").innerHTML = `<div class="grid">
    ${kpis}
    ${panel(7, "Recommended actions", `${acts.length} for ${monthLabel(month)}. Each rule compares the month with the 3 before it.`, actionsHtml)}
    ${panel(5, "Late deliveries by customer state", monthLabel(month), tileMap(states, "late_rate", lateColour, (v) => fmtPct(v, 0)) + lateLegend)}
    ${panel(8, "Monthly GMV and late-delivery rate", "Selected month highlighted. Peaks in demand come with late deliveries.", `<div class="chart" id="c-trend"></div>`)}
    ${panel(4, "Where the money is", "Seller concentration of GMV", `<div class="statement" style="margin-top:6px">
        <div><p class="big blue">${fmtPct(D.overview.seller_concentration.top_10pct_share, 0)}</p><p class="big-label">of GMV comes from the top 10% of ${fmtInt(D.overview.sellers_active)} sellers</p></div>
        <div><p class="big">${fmtPct(D.overview.seller_concentration.top_1pct_share, 0)}</p><p class="big-label">from the top 1%: losing one of them is a business event</p></div></div>`)}
  </div>`;

  chart("c-trend", {
    legend: { textStyle: { color: C.muted }, top: 0, right: 0, itemWidth: 12, itemHeight: 8 },
    grid: { left: 58, right: 52, top: 34, bottom: 30 },
    xAxis: axis({ type: "category", data: months.map((m) => monthLabel(m.month)) }),
    yAxis: [axis({ type: "value", axisLabel: { color: C.muted, fontSize: 11, formatter: (v) => fmtBRL(v) } }),
            pctAxis({ type: "value", splitLine: { show: false }, max: 0.25 })],
    tooltip: tip({ trigger: "axis", valueFormatter: (v) => (v < 1 ? fmtPct(v) : fmtBRL(v)) }),
    series: [
      { name: "GMV", type: "bar", data: months.map((m) => ({ value: m.gmv, itemStyle: { color: m.month === month ? C.blueText : C.blueDim, borderRadius: [5, 5, 0, 0] } })), barWidth: "60%" },
      { name: "Late deliveries", type: "line", yAxisIndex: 1, data: months.map((m) => m.late_rate), smooth: false, symbolSize: 5,
        lineStyle: { color: C.amber, width: 2 }, itemStyle: { color: C.amber } },
    ],
  });
}

function delivery() {
  const d = D.delivery, s = d.engine_summary, ol = d.olist_test;
  const chosen = s.find((r) => r.policy === "Promise engine (GBM)" && r.late_target === d.chosen_target);
  const atOlist = d.frontier_at_olist["Promise engine (GBM)"];
  const curve = (pol) => s.filter((r) => r.policy === pol).sort((a, b) => a.late_rate - b.late_rate).map((r) => [r.late_rate, r.avg_promise]);

  const maxDays = 45;
  const rows = d.examples.slice(0, 16).map((e) => {
    const x = (v) => `${Math.min(v, maxDays) / maxDays * 100}%`;
    const late = e.delivery_days > e.promise;
    return `<div class="ruler-row"><span>${esc(e.customer_state)}</span><div class="ruler-track" title="Delivered in ${e.delivery_days} days; Olist promised ${e.olist}, the engine ${e.promise}">
      <span class="mark olist" style="left:${x(e.olist)}"></span><span class="mark engine" style="left:${x(e.promise)}"></span>
      <span class="dot ${late ? "late" : "ok"}" style="left:${x(e.delivery_days)}"></span></div></div>`;
  }).join("");

  document.getElementById("controls").innerHTML = "";
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(12, "", "", `<div class="statement">
      <div><p class="big blue">${fmtNum(ol.avg_promise - chosen.avg_promise, 1)} days</p><p class="big-label">shorter promise on average (${fmtNum(chosen.avg_promise, 1)} vs. Olist's ${fmtNum(ol.avg_promise, 1)})</p></div>
      <div><p class="big blue">${fmtPct(chosen.late_rate)}</p><p class="big-label">late deliveries, vs. ${fmtPct(ol.late_rate)} with Olist's promise</p></div>
      <div><p class="big">${fmtNum(ol.avg_promise - atOlist, 1)} days</p><p class="big-label">shorter at exactly Olist's late rate (${fmtPct(ol.late_rate)})</p></div>
      <div><p class="big">${fmtInt(ol.orders)}</p><p class="big-label">test orders, Apr to Jul 2018, promised month by month as in production</p></div></div>
      <p class="note">Each month the engine is trained on older data, calibrated on the 3 months before last (split-conformal) and then sets every order's promise. The month in between is skipped because its deliveries haven't finished yet. Every order's promise is in <a href="#orders">Orders</a>.</p>`)}
    ${panel(7, "Promise length vs. late deliveries", "Average days promised (up) against the share delivered late (across). Lower and further left is better; each point is a late-rate target.", `<div class="chart tall" id="c-frontier"></div>`)}
    ${panel(5, "16 test orders", "Grey: Olist's promise. Blue: the engine's. Dot: actual delivery (amber if after the engine's promise). Scale 0 to 45 days.", `<div class="ruler">${rows}</div>`)}
    ${panel(7, "Late deliveries by customer state", "Olist's promise is reliable in the south-east and not in the north-east. The engine evens it out.", `<div class="chart tall" id="c-states"></div>`)}
    ${panel(5, "Why not just promise less?", "", `<p class="callout">Customers reward early arrival. Orders that arrived <b>7 to 13 days early scored ${fmtNum(d.promise_gap.find((b) => b.bucket === "7-13 days early").avg_review, 2)}</b> on average; those arriving 0 to 6 days early, <b>${fmtNum(d.promise_gap.find((b) => b.bucket === "0-6 days early").avg_review, 2)}</b>. The most distinctive words in 5-star comments are “antes do prazo” (before the deadline).</p>
      <p class="callout" style="margin-top:10px">So the engine trims the excess buffer, not all of it: ${fmtPct(chosen.early_3plus, 0)} of orders still arrive 3+ days before the new promise.</p>
      ${table([{ key: "bucket", label: "Arrival vs. promise" }, { key: "share", label: "Orders", num: true, fmt: (v) => fmtPct(v) }, { key: "avg_review", label: "Avg review", num: true, fmt: (v) => fmtNum(v, 2) }, { key: "bad_review_rate", label: "1 to 2 ★", num: true, fmt: (v) => fmtPct(v, 0) }], d.promise_gap)}`)}
    ${panel(12, "Where late deliveries come from", "Seller hand-over vs. carrier transit, delivered orders Jan 2017 to Jul 2018", table([
      { key: "seller", label: "Seller hand-over" }, { key: "orders", label: "Orders", num: true, fmt: fmtInt },
      { key: "late_rate", label: "Late rate", num: true, fmt: (v) => fmtPct(v) }, { key: "share_of_late", label: "Share of all late orders", num: true, fmt: (v) => fmtPct(v, 0) },
      { key: "avg_handling_days", label: "Days to hand over", num: true, fmt: (v) => fmtNum(v) }, { key: "avg_transit_days", label: "Days in transit", num: true, fmt: (v) => fmtNum(v) }], d.late_attribution)
      + `<p class="note">Most late orders (${fmtPct(d.late_attribution.find((r) => r.seller === "Seller on time").share_of_late, 0)}) had a seller who shipped on time: the carrier leg is where promises break. Sellers who ship late, though, are 4× as likely to be late.</p>`)}
  </div>`;

  const pts = (pol, color, symbol) => ({ name: pol, type: "line", data: curve(pol), symbol, symbolSize: 7,
    lineStyle: { color, width: 2 }, itemStyle: { color } });
  chart("c-frontier", {
    legend: { textStyle: { color: C.muted }, top: 0, left: 0, itemWidth: 12, itemHeight: 8 },
    grid: { left: 48, right: 18, top: 44, bottom: 42 },
    tooltip: tip({ trigger: "item", formatter: (p) => `${esc(p.seriesName)}<br>${fmtPct(p.value[0])} late, ${fmtNum(p.value[1])} days promised` }),
    xAxis: pctAxis({ type: "value", name: "Late deliveries", nameLocation: "middle", nameGap: 26, nameTextStyle: { color: C.muted }, max: 0.1 }),
    yAxis: axis({ type: "value", min: 15, axisLabel: { color: C.muted, fontSize: 11, formatter: (v) => `${v} d` } }),
    series: [pts("Promise engine (GBM)", C.blueText, "circle"), pts("Route table", C.light, "diamond"), pts("One promise for all", C.grey, "triangle"),
      { name: "Olist today", type: "scatter", data: [[ol.late_rate, ol.avg_promise]], symbolSize: 13, itemStyle: { color: C.amber } }],
  });
  const st = d.by_state.slice(0, 12);
  chart("c-states", {
    legend: { textStyle: { color: C.muted }, top: 0, right: 0, itemWidth: 12, itemHeight: 8 },
    grid: { left: 40, right: 18, top: 34, bottom: 28 },
    xAxis: axis({ type: "category", data: st.map((r) => r.customer_state) }),
    yAxis: pctAxis({ type: "value" }),
    tooltip: tip({ trigger: "axis", valueFormatter: (v) => fmtPct(v) }),
    series: [{ name: "Olist's promise", type: "bar", data: st.map((r) => r.olist_late_rate), itemStyle: { color: C.amber, borderRadius: [4, 4, 0, 0] }, barGap: "10%" },
             { name: "Engine", type: "bar", data: st.map((r) => r.engine_late_rate), itemStyle: { color: C.blueText, borderRadius: [4, 4, 0, 0] } }],
  });
}

function risk() {
  const r = D.risk;
  const best = r.models.find((m) => m.model === r.chosen_model);
  const sweep = r.cost_sweep;
  const breakEven = sweep.filter((s) => s.test_net_savings > 0).map((s) => s.action_cost).pop();
  document.getElementById("controls").innerHTML = "";
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(12, "", "", `<div class="statement">
      <div><p class="big blue">${fmtNum(best.lift_top_10pct, 1)}×</p><p class="big-label">late rate in the riskiest 10% of orders vs. average (${fmtPct(best.precision_top_10pct)} vs. ${fmtPct(best.late_rate)})</p></div>
      <div><p class="big">${fmtPct(best.recall_top_10pct, 0)}</p><p class="big-label">of all late orders sit in that top 10%</p></div>
      <div><p class="big">${fmtNum(best.roc_auc, 2)}</p><p class="big-label">ROC-AUC on Apr to Jul 2018 (0.5 = random)</p></div>
      <div><p class="big orange">≤ R$${fmtNum(breakEven, 2)}</p><p class="big-label">cost per action at which acting on the score pays off</p></div></div>
      <p class="note">See the scored orders one by one in <a href="#orders">Orders</a>, filtered by late risk.</p>`)}
    ${panel(6, "Late rate by risk decile", "Test months. Decile 10 = the riskiest orders.", `<div class="chart" id="c-deciles"></div>`)}
    ${panel(6, "Do the probabilities mean what they say?", "Predicted vs. observed late rate, test months", `<div class="chart" id="c-rel"></div>`)}
    ${panel(6, "Model selection", `Chosen on the validation months (${r.split.valid.from} to ${r.split.valid.to}), then tested once on Apr to Jul 2018.`, table([
      { key: "model", label: "Model" }, { key: "roc_auc", label: "ROC-AUC", num: true, fmt: (v) => fmtNum(v, 3) },
      { key: "pr_auc", label: "PR-AUC", num: true, fmt: (v) => fmtNum(v, 3) }, { key: "brier", label: "Brier", num: true, fmt: (v) => fmtNum(v, 4) },
      { key: "mean_predicted", label: "Mean predicted", num: true, fmt: (v) => fmtPct(v) }], r.models)
      + `<p class="note">The tuned gradient boosting lost to a plain logistic regression on validation and on test, so the simpler model ships. Calibrating on Feb to Mar 2018, a disruption with 3 to 4× the usual late rate, made the probabilities worse (mean 12% predicted vs. 4% observed): calibration data has to look like the months it will be used in.</p>`)}
    ${panel(6, "When is acting worth it?", `A late order is assumed to cost R$${r.assumptions.cost_late}; an action avoids ${fmtPct(r.assumptions.effectiveness, 0)} of it. Thresholds picked on validation, results on test.`, table([
      { key: "action_cost", label: "Cost / action", fmt: (v) => `R$${fmtNum(v, 2)}` },
      { key: "flagged_share", label: "Flagged", num: true, fmt: (v) => fmtPct(v, 0) },
      { key: "late_caught", label: "Late caught", num: true, fmt: (v) => fmtPct(v, 0) },
      { key: "per_1000_orders", label: "Net / 1k orders", num: true, fmt: (v) => `<span class="${v > 0 ? "good" : "bad"}">${v > 0 ? "+" : "−"}R$${fmtNum(Math.abs(v), 0)}</span>` }], sweep)
      + `<p class="note">Use the score to trigger near-free actions (an automatic “your order may take longer” message, a carrier follow-up), not discounts or paid upgrades.</p>`)}
    ${panel(12, "What the model looks at", "Permutation importance on the test months: drop in PR-AUC when the column is shuffled", `<div class="chart" id="c-imp"></div>`)}
  </div>`;

  const dec = r.deciles;
  chart("c-deciles", {
    xAxis: axis({ type: "category", data: dec.map((x) => `${10 - dec.indexOf(x)}`).reverse() }),
    yAxis: pctAxis({ type: "value" }),
    tooltip: tip({ trigger: "axis", valueFormatter: (v) => fmtPct(v) }),
    series: [{ type: "bar", name: "Late rate", data: dec.map((x) => x.late_rate).reverse().map((v, i) => ({ value: v, itemStyle: { color: i >= 9 ? C.amber : C.blueDim, borderRadius: [5, 5, 0, 0] } })), barWidth: "62%" }],
  });
  chart("c-rel", {
    grid: { left: 48, right: 18, top: 20, bottom: 42 },
    xAxis: pctAxis({ type: "value", name: "Predicted", nameLocation: "middle", nameGap: 26, nameTextStyle: { color: C.muted }, max: 0.25 }),
    yAxis: pctAxis({ type: "value", max: 0.25 }),
    tooltip: tip({ trigger: "item", formatter: (p) => `${esc(p.seriesName)}<br>predicted ${fmtPct(p.value[0])}, observed ${fmtPct(p.value[1])}` }),
    series: [{ name: "Perfect calibration", type: "line", data: [[0, 0], [0.25, 0.25]], symbol: "none", lineStyle: { color: C.grey, type: "dashed" } },
      { name: r.chosen_model, type: "line", data: r.reliability.map((x) => [x.mean_predicted, x.observed_late_rate]), symbolSize: 6, lineStyle: { color: C.blueText }, itemStyle: { color: C.blueText } },
      { name: "Boosting calibrated on Feb to Mar", type: "line", data: r.reliability_gbm_calibrated.map((x) => [x.mean_predicted, x.observed_late_rate]), symbolSize: 6, lineStyle: { color: C.amber }, itemStyle: { color: C.amber } }],
  });
  const imp = [...r.importance].reverse();
  chart("c-imp", {
    grid: { left: 190, right: 24, top: 10, bottom: 24 },
    xAxis: axis({ type: "value" }),
    yAxis: axis({ type: "category", data: imp.map((x) => pretty(x.feature)) }),
    tooltip: tip({ trigger: "axis", valueFormatter: (v) => fmtNum(v, 3) }),
    series: [{ type: "bar", data: imp.map((x) => x.ap_drop), itemStyle: { color: C.blueText, borderRadius: [0, 4, 4, 0] }, barWidth: "60%" }],
  });
}

function customers() {
  const c = D.customers;
  const drv = c.repeat_drivers;
  const late = drv.find((x) => x.level === "Late"), onTime = drv.find((x) => x.level === "On time");
  document.getElementById("controls").innerHTML = "";
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(12, "", "", `<div class="statement">
      <div><p class="big orange">${fmtPct(c.repeat_rate)}</p><p class="big-label">of ${fmtInt(c.customers)} customers bought again on a later day</p></div>
      <div><p class="big">${fmtPct(c.multi_order_rate)}</p><p class="big-label">placed 2+ orders, but a quarter of those were the same cart split across sellers</p></div>
      <div><p class="big">${fmtInt(c.median_days_to_second)} days</p><p class="big-label">median time to a real second purchase</p></div>
      <div><p class="big blue">${fmtPct(late.repeat_rate)} vs ${fmtPct(onTime.repeat_rate)}</p><p class="big-label">repeat rate after a late vs. an on-time first order (6-month window)</p></div></div>
      <p class="note">Growth here comes from acquiring customers, not keeping them: one-time buyers are 98% of the base. A bad first delivery still costs about a fifth of the small repeat business.</p>`)}
    ${panel(7, "Segments and what to do with them", "Built on recency, spend and the last experience. Textbook RFM quintiles don't work when frequency is 1 for almost everyone.", table([
      { key: "segment", label: "Segment" }, { key: "customers", label: "Customers", num: true, fmt: fmtInt },
      { key: "share_of_spend", label: "Spend", num: true, fmt: (v) => fmtPct(v, 0) }, { key: "avg_spend", label: "Avg spend", num: true, fmt: fmtBRL },
      { key: "action", label: "Action", fmt: (v) => `<span class="muted">${esc(v)}</span>` }], c.segments))}
    ${panel(5, "Repeat purchase after the first order", "Within 6 months, with 95% confidence intervals", `<div class="chart" id="c-drivers"></div>`)}
    ${panel(12, "Monthly cohorts", "Share of each month's new customers who bought again k months later", `<div class="chart tall" id="c-cohorts"></div>`)}
  </div>`;

  chart("c-drivers", {
    grid: { left: 92, right: 30, top: 10, bottom: 30 },
    xAxis: pctAxis({ type: "value", max: 0.03 }),
    yAxis: axis({ type: "category", data: drv.map((x) => x.level) }),
    tooltip: tip({ trigger: "axis", formatter: (p) => { const x = drv[p[0].dataIndex]; return `${esc(x.level)}: ${fmtPct(x.repeat_rate, 2)} (95% CI ${fmtPct(x.ci_low, 2)} to ${fmtPct(x.ci_high, 2)}), ${fmtInt(x.customers)} customers`; } }),
    series: [{ type: "bar", data: drv.map((x) => ({ value: x.repeat_rate, itemStyle: { color: ["Late", "1-2 stars"].includes(x.level) ? C.amber : C.blueText, borderRadius: [0, 4, 4, 0] } })), barWidth: "55%" },
      { type: "custom", renderItem: (p, api) => { const y = api.coord([0, api.value(0)])[1]; const lo = api.coord([api.value(1), 0])[0]; const hi = api.coord([api.value(2), 0])[0];
          return { type: "line", shape: { x1: lo, y1: y, x2: hi, y2: y }, style: { stroke: C.text, lineWidth: 1.5 } }; },
        data: drv.map((x, i) => [i, x.ci_low, x.ci_high]), encode: { y: 0 }, z: 3 }],
  });
  const rows = c.cohorts.rows, m = c.cohorts.matrix, data = [];
  m.forEach((r, i) => r.forEach((v, j) => { if (v != null) data.push([j, i, v]); }));
  chart("c-cohorts", {
    grid: { left: 64, right: 24, top: 10, bottom: 36 },
    tooltip: tip({ trigger: "item", formatter: (p) => `${rows[p.value[1]]} cohort, month +${p.value[0] + 1}: ${fmtPct(p.value[2], 2)}` }),
    xAxis: axis({ type: "category", data: m[0].map((_, j) => `+${j + 1}`), splitLine: { show: false } }),
    yAxis: axis({ type: "category", data: rows, inverse: true, splitLine: { show: false } }),
    visualMap: { min: 0, max: 0.008, show: false, inRange: { color: ["#0D1B3D", "#22407F", "#7FA2FF"] } },
    series: [{ type: "heatmap", data, itemStyle: { borderColor: C.panel, borderWidth: 2, borderRadius: 3 } }],
  });
}

function sellers() {
  const f = D.funnel, t = f.totals;
  // channels with under 10 closed deals can't be ranked: list them last, marked
  const ranked = [...f.by_origin.filter((r) => r.won >= 10).sort((a, b) => b.typical_value_per_lead - a.typical_value_per_lead),
                  ...f.by_origin.filter((r) => r.won < 10)];
  document.getElementById("controls").innerHTML = "";
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(12, "", "", `<div class="statement">
      <div><p class="big">${fmtInt(t.leads)}</p><p class="big-label">marketing leads (Jun 2017 to May 2018)</p></div>
      <div><p class="big blue">${fmtPct(t.conversion)}</p><p class="big-label">became sellers, in a median of ${fmtInt(t.median_days_to_close)} days</p></div>
      <div><p class="big orange">${fmtPct(1 - t.activation_rate, 0)}</p><p class="big-label">of signed sellers made no sale in their first 90 days</p></div>
      <div><p class="big">${fmtBRL(t.gmv_90d_total)}</p><p class="big-label">90-day GMV from ${fmtInt(t.won_with_full_window)} deals with a full window</p></div></div>
      <p class="note">The bottleneck is after the signature: onboarding, not sales. Channels are ranked on typical value per lead (conversion × activation × median 90-day GMV of active sellers), because a single large seller can triple a channel's average.</p>`)}
    ${panel(12, "Channels compared on what they bring, not just on conversion", "Channels with fewer than 10 closed deals are listed last: too few to rank.", table([
      { key: "origin", label: "Lead origin", fmt: (v, r) => `${esc(pretty(v))}${r.won < 10 ? ` <span class="pill">${r.won} deals</span>` : ""}` },
      { key: "leads", label: "Leads", num: true, fmt: fmtInt },
      { key: "conversion", label: "Conversion", num: true, fmt: (v) => fmtPct(v) },
      { key: "activation_rate", label: "Sold in 90 days", num: true, fmt: (v, r) => `${fmtPct(v, 0)} <span class="muted">(${fmtPct(r.activation_ci_low, 0)} to ${fmtPct(r.activation_ci_high, 0)})</span>` },
      { key: "median_gmv_90d_active", label: "Median 90-day GMV", num: true, fmt: fmtBRL },
      { key: "typical_value_per_lead", label: "Typical value per lead", num: true, fmt: (v) => `<b>${fmtBRL(v)}</b>` },
      { key: "median_days_to_close", label: "Days to close", num: true, fmt: (v) => fmtNum(v, 0) }], ranked))}
    ${panel(6, "Sales representatives", "Reps with 15+ closed deals. Same lens: do their sellers sell?", table([
      { key: "sr_id", label: "Rep" }, { key: "won", label: "Deals", num: true, fmt: fmtInt },
      { key: "activation_rate", label: "Sold in 90 days", num: true, fmt: (v) => fmtPct(v, 0) },
      { key: "median_gmv_90d_active", label: "Median GMV", num: true, fmt: fmtBRL },
      { key: "median_days_to_close", label: "Days to close", num: true, fmt: (v) => fmtNum(v, 0) }], f.by_sales_rep))}
    ${panel(6, "Business segments", "Segments with 25+ closed deals", table([
      { key: "business_segment", label: "Segment", fmt: (v) => esc(pretty(v)) }, { key: "won", label: "Deals", num: true, fmt: fmtInt },
      { key: "activation_rate", label: "Sold in 90 days", num: true, fmt: (v) => fmtPct(v, 0) },
      { key: "avg_gmv_90d", label: "Avg GMV", num: true, fmt: fmtBRL }], f.by_segment))}
  </div>`;
}

function reviews() {
  const r = D.reviews;
  document.getElementById("controls").innerHTML = "";
  const neg = r.terms.filter((t) => t.side === "negative"), pos = r.terms.filter((t) => t.side === "positive");
  const termList = (list) => `<ul class="plain-list">${list.slice(0, 10).map((t) => `<li><span class="term">${esc(t.term)}</span> ${t.gloss ? `<span class="muted">(${esc(t.gloss)})</span>` : ""}</li>`).join("")}</ul>`;
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(7, "Average review by days early or late", "Delivered orders, Jan 2017 to Jul 2018. The cliff starts on the first day late.", `<div class="chart tall" id="c-delay"></div>`)}
    ${panel(5, "What 1 to 2 star comments are about", `${fmtPct(r.themes[0].coverage_any_theme, 0)} of negative comments match at least one theme (Portuguese keyword rules, auditable in the code)`, `<div class="chart tall" id="c-themes"></div>`)}
    ${panel(6, "Words typical of 1 to 2 star comments", "Weighted log-odds vs. 4 to 5 star comments", termList(neg))}
    ${panel(6, "Words typical of 4 to 5 star comments", "", termList(pos))}
  </div>`;
  const sd = r.score_by_delay.filter((x) => x.orders >= 50);
  chart("c-delay", {
    grid: { left: 40, right: 18, top: 20, bottom: 42 },
    xAxis: axis({ type: "category", data: sd.map((x) => x.days_vs_promise), name: "Days vs. promise (negative = early)", nameLocation: "middle", nameGap: 28, nameTextStyle: { color: C.muted } }),
    yAxis: axis({ type: "value", min: 1, max: 5 }),
    tooltip: tip({ trigger: "axis", formatter: (p) => { const x = sd[p[0].dataIndex]; return `${x.days_vs_promise} days: ${fmtNum(x.avg_review, 2)} ★, ${fmtPct(x.bad_review_rate, 0)} 1 to 2 ★ (${fmtInt(x.orders)} orders)`; } }),
    series: [{ type: "bar", data: sd.map((x) => ({ value: x.avg_review, itemStyle: { color: x.days_vs_promise > 0 ? C.amber : C.blueText, borderRadius: [3, 3, 0, 0] } })), barWidth: "70%" }],
  });
  const th = [...r.themes].reverse();
  chart("c-themes", {
    grid: { left: 160, right: 40, top: 10, bottom: 24 },
    xAxis: pctAxis({ type: "value" }),
    yAxis: axis({ type: "category", data: th.map((x) => x.theme) }),
    tooltip: tip({ trigger: "axis", formatter: (p) => { const x = th[p[0].dataIndex]; return `${esc(x.theme)}: ${fmtPct(x.share_of_negative_comments, 0)} of negative comments; ${fmtPct(x.late_rate, 0)} of those orders were late`; } }),
    series: [{ type: "bar", data: th.map((x) => x.share_of_negative_comments), itemStyle: { color: C.amber, borderRadius: [0, 4, 4, 0] }, barWidth: "55%" }],
  });
}

function forecast() {
  const f = D.forecast;
  document.getElementById("controls").innerHTML = "";
  const weeks = f.weekly.map((w) => w.week), ahead = f.ahead;
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(8, "Weekly orders and the next 8 weeks", `Method: ${pretty(f.best)}, the most accurate in the backtest. Band: 80% range from past errors.`, `<div class="chart tall" id="c-fc"></div>`)}
    ${panel(4, "Backtest accuracy", "16 rolling origins, 4 weeks ahead. WAPE = total error / total orders.", table([
      { key: "method", label: "Method", fmt: (v) => esc(pretty(v)) }, { key: "wape", label: "WAPE", num: true, fmt: (v) => fmtPct(v) },
      { key: "bias", label: "Bias", num: true, fmt: (v) => fmtPct(v) }], f.accuracy)
      + `<p class="note">20 months of history hold one Black Friday and no full second year, so there's no yearly seasonality to learn. Simple methods win; the honest forecast is a range, not a line.</p>`)}
  </div>`;
  chart("c-fc", {
    grid: { left: 52, right: 18, top: 20, bottom: 30 },
    xAxis: axis({ type: "category", data: [...weeks, ...ahead.map((a) => a.week)], axisLabel: { color: C.muted, fontSize: 11, formatter: (v) => v.slice(0, 7) } }),
    yAxis: axis({ type: "value" }),
    series: [
      { name: "Orders", type: "line", data: f.weekly.map((w) => w.orders), symbol: "none", lineStyle: { color: C.blueText, width: 2 } },
      { name: "Low", type: "line", data: [...weeks.map(() => null), ...ahead.map((a) => a.low)], symbol: "none", lineStyle: { opacity: 0 }, stack: "band" },
      { name: "Range", type: "line", data: [...weeks.map(() => null), ...ahead.map((a) => a.high - a.low)], symbol: "none", lineStyle: { opacity: 0 }, stack: "band", areaStyle: { color: "rgba(127,162,255,0.2)" } },
      { name: "Forecast", type: "line", data: [...weeks.map(() => null), ...ahead.map((a) => a.forecast)], symbol: "none", lineStyle: { color: C.amber, type: "dashed", width: 2 } },
    ],
    tooltip: tip({ trigger: "axis", formatter: (p) => { const o = p.find((x) => x.seriesName === "Orders" && x.value != null); const fc = p.find((x) => x.seriesName === "Forecast" && x.value != null);
        return `${p[0].axisValue}<br>${o ? `${fmtInt(o.value)} orders` : `forecast ${fmtInt(fc?.value)}`}`; } }),
  });
}

function quality() {
  const q = D.quality;
  document.getElementById("controls").innerHTML = "";
  const total = q.tables.reduce((s, t) => s + t.rows, 0);
  document.getElementById("view").innerHTML = `<div class="grid">
    ${panel(12, "", "", `<div class="statement">
      <div><p class="big">${fmtInt(total)}</p><p class="big-label">raw rows in ${q.tables.length} CSV files, exactly as downloaded</p></div>
      <div><p class="big orange">${q.checks.filter((c) => c.severity === "high").length}</p><p class="big-label">high-severity problems that would have changed the conclusions</p></div>
      <div><p class="big">${q.checks.length}</p><p class="big-label">automated checks, re-run on every pipeline run</p></div></div>
      <p class="note">This page is the “before”. Every other page is built on the cleaned tables; nothing was dropped silently: impossible timelines are flagged and kept out of the models only.</p>`)}
    ${panel(12, "Findings and how each was handled", "", table([
      { key: "severity", label: "Severity", fmt: (v) => `<span class="sev ${esc(v)}">${esc(v)}</span>` },
      { key: "area", label: "Area" }, { key: "issue", label: "Issue" },
      { key: "rows_affected", label: "Rows", num: true, fmt: fmtInt }, { key: "handling", label: "Handling", fmt: (v) => `<span class="muted">${esc(v)}</span>` }], q.checks))}
  </div>`;
}

const RENDER = { brief, orders, overview, delivery, risk, customers, sellers, reviews, forecast, quality };

/* ---------- routing and states ---------- */
function currentPage() {
  const p = location.hash.replace("#", "").split("?")[0];
  return RENDER[p] ? p : "brief";
}
function render() {
  charts.splice(0).forEach((c) => c.dispose());
  closeDrawer();
  const page = currentPage();
  document.querySelectorAll("nav a").forEach((a) => a.setAttribute("aria-current", a.dataset.page === page ? "page" : "false"));
  document.getElementById("page-title").textContent = PAGES[page].title;
  document.getElementById("page-sub").textContent = PAGES[page].sub;
  document.title = `${PAGES[page].title}, Ops Cockpit`;
  try {
    const out = RENDER[page]();
    if (out && out.catch) out.catch((err) => { console.error(err); showError("This section couldn't be drawn.", "Some of its data is missing or malformed."); });
  } catch (err) {
    console.error(err);
    showError("This section couldn't be drawn.", "Some of its data is missing or malformed. Re-run <code>python run_pipeline.py</code> to regenerate it.");
  }
}
function showError(title, text) {
  document.getElementById("view").innerHTML = `<div class="error"><h2>${title}</h2><p>${text}</p></div>`;
}

async function load() {
  document.getElementById("view").innerHTML = `<div class="skeleton"></div><div class="skeleton"></div>`;
  document.getElementById("status").textContent = "Loading data…";
  try {
    const res = await Promise.all(FILES.map((f) => fetch(`data/${f}.json`).then((r) => { if (!r.ok) throw new Error(`${f}.json: HTTP ${r.status}`); return r.json(); })));
    FILES.forEach((f, i) => { D[f] = res[i]; });
    readTokens();
    document.getElementById("status").textContent = "";
    render();
  } catch (err) {
    document.getElementById("status").textContent = "";
    const local = location.protocol === "file:";
    showError("The data didn't load.", local
      ? "Browsers block reading local files from a page opened by double-click. From the <code>docs</code> folder run <code>python -m http.server</code> and open <code>http://localhost:8000</code>."
      : `Check your connection and reload. (${esc(err.message)})`);
  }
}

window.addEventListener("hashchange", () => { render(); document.getElementById("main").focus({ preventScroll: true }); window.scrollTo(0, 0); });
document.addEventListener("DOMContentLoaded", load);
