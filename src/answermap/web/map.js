/* Content map view. No dependencies. (The overview of all topics is the heatmap in app.js.)
   - solar(): one topic as a solar system: pillar = sun, cluster articles = planets.
     Orbit distance = how far the article is from the pillar's subject, planet size = length,
     colour = score, solid line = existing link, dashed line = link to add. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["#2f5bd3", "#e0662d", "#2a9d6f", "#c23b7a", "#7a5af5", "#b58900", "#1f8fb3",
                   "#8c564b", "#d9466a", "#5b8c2a", "#6f6fbf", "#c77c11"];

  const topicColor = (map, cid) => (map.clusters[cid] && map.clusters[cid].size > 1) ? PALETTE[cid % PALETTE.length] : "#b9b9bd";
  const scoreColor = p => p == null ? "#b5b5ba" : p >= 60 ? "#1f7a4d" : p >= 40 ? "#b7791f" : "#c2410c";
  const el = (name, attrs = {}, parent) => {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  };
  const short = (t, n = 34) => t.length > n ? t.slice(0, n - 1) + "…" : t;

  function solar(container, map, cid, opts) {
    container.innerHTML = "";
    const topic = map.clusters[cid];
    const nodes = Object.fromEntries(map.nodes.filter(n => n.cluster === cid).map(n => [n.id, n]));
    const W = 760, H = 640, cx = W / 2, cy = H / 2;
    const svg = el("svg", {viewBox: `0 0 ${W} ${H}`, class: "solar"}, container);
    const sunId = topic.pillar;
    const planets = topic.members.filter(m => m !== sunId);
    // orbit radius from closeness: closer subject -> inner orbit
    const close = planets.map(m => nodes[m].closeness);
    const lo = Math.min(...close, 0.6), hi = Math.max(...close, 0.95);
    const radius = m => 120 + (1 - (nodes[m].closeness - lo) / Math.max(0.01, hi - lo)) * 160;
    const pos = {};
    if (sunId) pos[sunId] = [cx, cy];
    planets.forEach((m, k) => {
      const a = -Math.PI / 2 + 2 * Math.PI * k / Math.max(1, planets.length);
      const r = sunId ? radius(m) : 190;
      pos[m] = [cx + r * Math.cos(a), cy + r * Math.sin(a)];
    });
    // orbits
    [...new Set(planets.map(m => Math.round(sunId ? radius(m) : 190)))].forEach(r =>
      el("circle", {cx, cy, r, fill: "none", stroke: "#e4e4df", "stroke-dasharray": "2 4"}, svg));
    // links
    const inTopic = l => pos[l.source] && pos[l.target];
    map.links.filter(inTopic).forEach(l => {
      const [x1, y1] = pos[l.source], [x2, y2] = pos[l.target];
      el("line", {x1, y1, x2, y2, stroke: "#8a8a90", "stroke-width": 1.4, opacity: .7}, svg);
    });
    map.suggestions.filter(inTopic).forEach(s => {
      const [x1, y1] = pos[s.source], [x2, y2] = pos[s.target];
      el("line", {x1, y1, x2, y2, stroke: "#16181d", "stroke-width": 1.4, "stroke-dasharray": "5 5", opacity: .8}, svg);
    });
    map.cannibalization.filter(c => pos[c.a] && pos[c.b]).forEach(c => {
      const [x1, y1] = pos[c.a], [x2, y2] = pos[c.b];
      el("line", {x1, y1, x2, y2, stroke: "#c2410c", "stroke-width": 3, opacity: .55}, svg);
    });
    // bodies
    const draw = (id, isSun) => {
      const n = nodes[id], [x, y] = pos[id], p = opts.score(id);
      const g = el("g", {class: "body", tabindex: 0}, svg);
      const r = isSun ? 30 : 8 + Math.min(14, n.words / 250);
      if (isSun) el("circle", {cx: x, cy: y, r: r + 10, fill: scoreColor(p), opacity: .15}, g);
      el("circle", {cx: x, cy: y, r, fill: scoreColor(p), stroke: "#fff", "stroke-width": 2}, g);
      if (isSun) {
        const t = el("text", {x, y: y + 4, "text-anchor": "middle", class: "sun-score"}, g);
        t.textContent = p != null ? p + "%" : "";
      }
      const label = el("text", {x, y: y + r + 15, "text-anchor": "middle", class: isSun ? "sun-label" : "planet-label"}, g);
      label.textContent = short(n.title, isSun ? 46 : 30);
      const tip = el("title", {}, g);
      tip.textContent = `${n.title}\n${p != null ? p + "% score, " : ""}${n.words} words`;
      g.addEventListener("click", () => opts.onArticle(id));
    };
    planets.forEach(m => draw(m, false));
    if (sunId) draw(sunId, true);
    if (!sunId) {
      const t = el("text", {x: cx, y: cy, "text-anchor": "middle", class: "planet-label"}, svg);
      t.textContent = "No pillar: this topic has no central article";
    }
  }

  window.AnswerMapGraph = {solar, topicColor, scoreColor};
})();
