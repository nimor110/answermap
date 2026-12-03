"""Self-contained HTML view of the content map (no internet needed to open it)."""

from __future__ import annotations

import json

TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AnswerMap: content map</title>
<style>
  :root { --bg:#f7f7f5; --panel:#fff; --ink:#1d1d1f; --muted:#6b6b70; --line:#e3e3e0; --accent:#2f5bd3; --warn:#c2410c; }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; color:var(--ink); background:var(--bg); }
  header { padding:16px 20px; border-bottom:1px solid var(--line); background:var(--panel); display:flex; gap:24px; align-items:baseline; flex-wrap:wrap; }
  h1 { font-size:17px; margin:0; }
  .stat { color:var(--muted); } .stat b { color:var(--ink); font-size:15px; }
  main { display:flex; height:calc(100vh - 58px); }
  #graph { flex:1; position:relative; }
  svg { width:100%; height:100%; display:block; cursor:grab; }
  aside { width:380px; border-left:1px solid var(--line); background:var(--panel); overflow:auto; padding:16px 18px; }
  .controls { position:absolute; top:12px; left:12px; background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:8px 12px; display:flex; gap:14px; font-size:13px; }
  .legend { position:absolute; bottom:12px; left:12px; background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:8px 12px; font-size:12px; color:var(--muted); }
  .legend span { display:inline-flex; align-items:center; gap:6px; margin-right:14px; white-space:nowrap; }
  h2 { font-size:13px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:18px 0 8px; }
  h2:first-child { margin-top:0; }
  .cluster { padding:8px 10px; border:1px solid var(--line); border-radius:8px; margin-bottom:8px; cursor:pointer; }
  .cluster:hover { border-color:#bbb; }
  .dot { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; vertical-align:-1px; }
  .muted { color:var(--muted); font-size:12px; }
  .warn { color:var(--warn); font-size:12px; }
  .item { padding:6px 0; border-bottom:1px solid var(--line); }
  .item:last-child { border-bottom:0; }
  a { color:var(--accent); text-decoration:none; } a:hover { text-decoration:underline; }
  .back { cursor:pointer; color:var(--accent); font-size:13px; margin-bottom:10px; display:inline-block; }
  .tip { position:absolute; pointer-events:none; background:#1d1d1f; color:#fff; padding:6px 8px; border-radius:6px; font-size:12px; max-width:280px; display:none; }
  .score { font-weight:600; }
</style>
</head>
<body>
<header>
  <h1>Content map</h1>
  <span class="stat"><b id="s-art"></b> articles</span>
  <span class="stat"><b id="s-cl"></b> clusters</span>
  <span class="stat"><b id="s-links"></b> internal links</span>
  <span class="stat"><b id="s-sugg"></b> suggested links</span>
  <span class="stat"><b id="s-can"></b> possible cannibalization</span>
  <span class="stat"><b id="s-orph"></b> without incoming links</span>
</header>
<main>
  <div id="graph">
    <svg id="svg"></svg>
    <div class="controls">
      <label><input type="checkbox" id="t-links" checked> existing links</label>
      <label><input type="checkbox" id="t-sugg"> suggested links</label>
      <label><input type="checkbox" id="t-can" checked> cannibalization</label>
    </div>
    <div class="legend">
      <span><svg width="22" height="8"><line x1="0" y1="4" x2="22" y2="4" stroke="#9a9a9f" stroke-width="1.2"/></svg>link</span>
      <span><svg width="22" height="8"><line x1="0" y1="4" x2="22" y2="4" stroke="#2f5bd3" stroke-dasharray="3 3" stroke-width="1.4"/></svg>suggested</span>
      <span><svg width="22" height="8"><line x1="0" y1="4" x2="22" y2="4" stroke="#c2410c" stroke-width="2"/></svg>too similar</span>
      <span><svg width="14" height="14"><circle cx="7" cy="7" r="6" fill="#bbb" stroke="#1d1d1f" stroke-width="1.5"/></svg>pillar candidate</span>
    </div>
    <div class="tip" id="tip"></div>
  </div>
  <aside id="panel"></aside>
</main>
<script>
const DATA = __DATA__;
const SUMMARIES = __SUMMARIES__;
const PALETTE = ["#2f5bd3","#e0662d","#2a9d6f","#c23b7a","#7a5af5","#b58900","#1f8fb3","#8c564b","#d9466a","#5b8c2a","#6f6fbf","#c77c11"];
const byId = Object.fromEntries(DATA.nodes.map(n => [n.id, n]));
const clusterColor = c => DATA.clusters[c].size > 1 ? PALETTE[c % PALETTE.length] : "#b9b9bd";
const esc = s => String(s ?? "").replace(/[&<>"]/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));

document.getElementById("s-art").textContent = DATA.nodes.length;
document.getElementById("s-cl").textContent = DATA.clusters.filter(c => c.size > 1).length;
document.getElementById("s-links").textContent = DATA.links.length;
document.getElementById("s-sugg").textContent = DATA.suggestions.length;
document.getElementById("s-can").textContent = DATA.cannibalization.length;
document.getElementById("s-orph").textContent = DATA.orphans.length;

// ---- layout: simple force simulation, computed once ----
const W = 1000, H = 760;
const multi = DATA.clusters.filter(c => c.size > 1);
const centers = {};
multi.forEach((c, k) => {
  const a = 2 * Math.PI * k / multi.length;
  centers[c.id] = [W/2 + 300 * Math.cos(a), H/2 + 250 * Math.sin(a)];
});
DATA.clusters.filter(c => c.size === 1).forEach((c, k) => { centers[c.id] = [W/2 + (k % 6 - 2.5) * 40, H/2 + (Math.floor(k / 6) - 1) * 40]; });
const nodes = DATA.nodes.map((n, i) => ({...n, x: centers[n.cluster][0] + Math.cos(i) * 30, y: centers[n.cluster][1] + Math.sin(i) * 30, vx: 0, vy: 0}));
const idx = Object.fromEntries(nodes.map((n, i) => [n.id, i]));
for (let it = 0; it < 400; it++) {
  const alpha = 1 - it / 400;
  for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
    const a = nodes[i], b = nodes[j]; let dx = a.x - b.x, dy = a.y - b.y; let d2 = Math.max(dx*dx + dy*dy, 25);
    if (d2 > 40000) continue;
    const f = 60 / d2; a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
  }
  for (const l of DATA.links) {
    const a = nodes[idx[l.source]], b = nodes[idx[l.target]]; if (a.cluster !== b.cluster) continue;
    const dx = b.x - a.x, dy = b.y - a.y; a.vx += dx * 0.004; a.vy += dy * 0.004; b.vx -= dx * 0.004; b.vy -= dy * 0.004;
  }
  for (const n of nodes) {
    const [cx, cy] = centers[n.cluster];
    n.vx += (cx - n.x) * 0.03; n.vy += (cy - n.y) * 0.03;
    const step = Math.hypot(n.vx, n.vy), cap = 12;
    if (step > cap) { n.vx *= cap / step; n.vy *= cap / step; }
    n.x += n.vx * alpha; n.y += n.vy * alpha; n.vx *= 0.6; n.vy *= 0.6;
  }
}
// fit the view to the nodes
const xs = nodes.map(n => n.x), ys = nodes.map(n => n.y), pad = 40;
const box = [Math.min(...xs) - pad, Math.min(...ys) - pad, Math.max(...xs) - Math.min(...xs) + 2 * pad, Math.max(...ys) - Math.min(...ys) + 2 * pad];

// ---- render ----
const NS = "http://www.w3.org/2000/svg";
const svg = document.getElementById("svg");
svg.setAttribute("viewBox", box.join(" "));
const root = document.createElementNS(NS, "g"); svg.appendChild(root);
const layers = {links: g(), sugg: g(), can: g(), nodes: g()};
function g() { const e = document.createElementNS(NS, "g"); root.appendChild(e); return e; }
function line(layer, a, b, attrs) {
  const e = document.createElementNS(NS, "line");
  e.setAttribute("x1", a.x); e.setAttribute("y1", a.y); e.setAttribute("x2", b.x); e.setAttribute("y2", b.y);
  for (const k in attrs) e.setAttribute(k, attrs[k]); layer.appendChild(e); return e;
}
DATA.links.forEach(l => line(layers.links, nodes[idx[l.source]], nodes[idx[l.target]], {stroke:"#9a9a9f", "stroke-width":1, opacity:.55}));
DATA.suggestions.forEach(s => line(layers.sugg, nodes[idx[s.source]], nodes[idx[s.target]], {stroke:"#2f5bd3", "stroke-width":1.2, "stroke-dasharray":"4 4", opacity:.7}));
DATA.cannibalization.forEach(c => line(layers.can, nodes[idx[c.a]], nodes[idx[c.b]], {stroke:"#c2410c", "stroke-width":2.2, opacity:.85}));
layers.sugg.style.display = "none";
const tip = document.getElementById("tip");
for (const n of nodes) {
  const c = document.createElementNS(NS, "circle");
  const r = n.role === "pillar" ? 11 : 5 + Math.min(5, n.words / 600);
  c.setAttribute("cx", n.x); c.setAttribute("cy", n.y); c.setAttribute("r", r);
  c.setAttribute("fill", clusterColor(n.cluster));
  c.setAttribute("stroke", n.role === "pillar" ? "#1d1d1f" : "#fff"); c.setAttribute("stroke-width", n.role === "pillar" ? 2 : 1.2);
  c.style.cursor = "pointer";
  c.addEventListener("mousemove", ev => { tip.style.display = "block"; tip.style.left = (ev.offsetX + 14) + "px"; tip.style.top = (ev.offsetY + 10) + "px"; tip.textContent = n.title; });
  c.addEventListener("mouseleave", () => tip.style.display = "none");
  c.addEventListener("click", () => showArticle(n.id));
  layers.nodes.appendChild(c);
}
for (const [id, layer] of [["t-links","links"],["t-sugg","sugg"],["t-can","can"]])
  document.getElementById(id).addEventListener("change", e => layers[layer].style.display = e.target.checked ? "" : "none");

// pan and zoom
let view = {x:0, y:0, k:1}, drag = null;
const apply = () => root.setAttribute("transform", `translate(${view.x},${view.y}) scale(${view.k})`);
svg.addEventListener("wheel", e => { e.preventDefault(); const k = Math.max(.4, Math.min(4, view.k * (e.deltaY < 0 ? 1.1 : 0.9))); view.k = k; apply(); }, {passive:false});
svg.addEventListener("mousedown", e => drag = {x: e.clientX - view.x, y: e.clientY - view.y});
window.addEventListener("mousemove", e => { if (drag) { view.x = e.clientX - drag.x; view.y = e.clientY - drag.y; apply(); } });
window.addEventListener("mouseup", () => drag = null);

// ---- side panel ----
const panel = document.getElementById("panel");
const score = id => { const s = SUMMARIES[id]; return s && s.score_pct != null ? `<span class="score">${s.score_pct}%</span>` : ""; };
const art = id => `<a href="#" onclick="showArticle('${id}');return false">${esc(byId[id].title)}</a>`;

function showOverview() {
  let h = `<h2>Clusters</h2>`;
  for (const c of DATA.clusters) {
    if (c.size < 2) continue;
    h += `<div class="cluster" onclick="showCluster(${c.id})"><span class="dot" style="background:${clusterColor(c.id)}"></span><b>${esc(c.name || c.label)}</b>${c.name ? `<div class="muted">${esc(c.description || "")}</div>` : ""}
      <div class="muted">${c.size} articles, cohesion ${c.cohesion}</div>
      ${c.missing_pillar ? `<div class="warn">No strong pillar: ${esc(c.missing_pillar_reason || "")}</div>` : ""}</div>`;
  }
  const single = DATA.clusters.filter(c => c.size === 1);
  if (single.length) h += `<h2>Not in a cluster (${single.length})</h2>` + single.map(c => `<div class="item">${art(c.members[0])}</div>`).join("");
  if (DATA.cannibalization.length) {
    h += `<h2>Possible cannibalization</h2>`;
    for (const c of DATA.cannibalization) h += `<div class="item">${art(c.a)}<br>${art(c.b)}<div class="muted">similarity ${c.similarity}</div></div>`;
  }
  panel.innerHTML = h;
}
function showCluster(cid) {
  const c = DATA.clusters[cid];
  let h = `<span class="back" onclick="showOverview()">&larr; all clusters</span><h2><span class="dot" style="background:${clusterColor(cid)}"></span>${esc(c.name || c.label)}</h2>${c.description ? `<div class="muted">${esc(c.description)}</div>` : ""}`;
  h += `<div class="muted">Pillar candidate: ${c.pillar ? art(c.pillar) : "none"} <br>${esc(c.pillar_reason)}</div>`;
  if (c.missing_pillar) h += `<div class="warn">${esc(c.missing_pillar_reason || "No strong pillar")}</div>`;
  h += `<h2>Articles</h2>` + c.members.map(m => `<div class="item">${art(m)} ${score(m)}<div class="muted">${byId[m].inlinks} incoming, ${byId[m].outlinks} outgoing links</div></div>`).join("");
  const sg = DATA.suggestions.filter(s => byId[s.source].cluster === cid);
  if (sg.length) h += `<h2>Suggested links (${sg.length})</h2>` + sg.map(s => `<div class="item">${art(s.source)} &rarr; ${art(s.target)}<div class="muted">${s.type.replaceAll("_"," ")}</div></div>`).join("");
  panel.innerHTML = h;
}
function showArticle(id) {
  const n = byId[id], s = SUMMARIES[id] || {};
  let h = `<span class="back" onclick="showCluster(${n.cluster})">&larr; cluster</span><h2>Article</h2><b>${esc(n.title)}</b>
    <div class="muted"><a href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.url)}</a></div>
    <div class="muted">${n.words} words. Role: ${n.role === "pillar" ? "pillar candidate" : "cluster"}. Score so far: ${s.score_pct ?? "n/a"}% (${s.criteria_scored ?? 0} of ${s.criteria_total ?? 0} criteria)</div>`;
  if (s.top_fixes && s.top_fixes.length) h += `<h2>Top fixes</h2>` + s.top_fixes.map(f => `<div class="item"><b>${esc(f.name)}</b><div class="muted">${esc(f.why)}</div><div>${esc(f.fix)}</div></div>`).join("");
  const out = DATA.suggestions.filter(x => x.source === id);
  if (out.length) h += `<h2>Links to add</h2>` + out.map(x => `<div class="item">&rarr; ${art(x.target)}<div class="muted">${x.type.replaceAll("_"," ")}, similarity ${x.similarity}</div></div>`).join("");
  const can = DATA.cannibalization.filter(c => c.a === id || c.b === id);
  if (can.length) h += `<h2>Too similar to</h2>` + can.map(c => `<div class="item">${art(c.a === id ? c.b : c.a)}<div class="muted">similarity ${c.similarity}</div></div>`).join("");
  panel.innerHTML = h;
}
showOverview();
</script>
</body>
</html>
"""


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def render_map_html(data: dict, summaries: dict) -> str:
    return TEMPLATE.replace("__DATA__", _js(data)).replace("__SUMMARIES__", _js(summaries))
