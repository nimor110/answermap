/* AnswerMap interface. Works in two modes:
   - live: served by `answermap serve`, talks to /api/*
   - demo: static files with a data.json next to them (read-only)
   Five fixed sections. Each opens with a short written reading of its data, then the data. */
(function () {
  const S = {live: false, status: null, runId: null, data: null, mapTopic: null, page: "overview",
             filter: {q: "", topic: "", stage: "", sort: "score-asc"}};
  const RUN_PAGES = ["overview", "content", "topics", "visibility", "actions", "method"];
  const $ = sel => document.querySelector(sel);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const scoreColor = p => p == null ? "var(--none)" : p >= 60 ? "var(--good)" : p >= 40 ? "var(--mid)" : "var(--bad)";
  const LEVEL = {0: "Missing", 1: "Partial", 2: "Good"};
  const EV_LABEL = {established_practice: "established practice", external_study: "external study", hypothesis: "hypothesis"};
  const STATUS_LABEL = {pending_llm: "needs the AI reading", missing_data: "needs more data (Search Console or Google AI answers)", not_applicable: "not applicable to this source"};
  const SHORT = {title_clarity: "Specific title", key_takeaways: "Key takeaways", question_headings: "Question headings",
                 faq_section: "FAQ", structured_data: "Structured data", sourced_statistics: "Sourced stats",
                 neutrality: "Not promotional", comparison_tables: "Tables", definitions_examples: "Definitions and examples",
                 answer_first: "Answer first", internal_links: "Internal links", external_sources: "External sources", scannable_structure: "Easy to scan",
                 query_match: "Search query match", ai_overview_coverage: "Covers the AI answer"};
  const similarWords = s => s >= 0.92 ? "almost the same" : s >= 0.89 ? "very similar" : "similar";
  const SUGGESTION = {rewrite: "Remove copied text", merge: "Merge", differentiate: "Differentiate", keep: "Keep both"};
  const pairKind = p => p.details && p.details.kind === "copied_text"
    ? `<span class="pill sug-merge">Copied text</span>` : `<span class="pill">Same topic, ${similarWords(p.similarity)}</span>`;
  const pct = (a, b) => b ? Math.round(100 * a / b) + "%" : "n/a";
  const pc = x => Math.round(100 * (x || 0));
  const list = xs => xs.length <= 1 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1];
  const NUM = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
  const num = n => NUM[n] || String(n);
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  const fmtDate = d => { if (!d) return ""; const x = new Date(d.slice(0, 10)); return isNaN(x) ? d.slice(0, 10) : x.toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}); };
  // a label with an explanation shown on hover or focus
  const tip = (label, text) => `<span class="has-tip" tabindex="0" data-tip="${esc(text)}">${label}</span>`;

  // ---------- data helpers ----------
  const included = () => S.data.articles.filter(a => a.included);
  const topics = () => (S.data.map ? S.data.map.clusters : []);
  const realTopics = () => topics().filter(c => c.size > 1).slice().sort((a, b) => b.size - a.size);
  const topicName = cid => { const c = topics()[cid]; return c ? (c.name || c.label) : ""; };
  const inTopic = a => a.cluster != null && topics()[a.cluster] && topics()[a.cluster].size > 1;
  const color = cid => S.data.map ? AnswerMapGraph.topicColor(S.data.map, cid) : "#b9b9bd";
  const byId = id => S.data.articles.find(a => a.id === id);
  const scorePct = a => a && a.summary ? a.summary.score_pct : null;
  const roleLabel = a => a.role === "pillar" ? "Pillar" : inTopic(a) ? "Cluster article" : "Not in a topic";
  const levelChip = s => `<span class="chip ${s == null ? "sn" : "s" + s}">${s == null ? "Not scored" : LEVEL[s]}</span>`;
  const avgScore = c => { const v = c.members.map(m => scorePct(byId(m))).filter(x => x != null); return v.length ? Math.round(v.reduce((a, b) => a + b, 0) / v.length) : null; };
  const avgAll = () => { const v = included().map(scorePct).filter(x => x != null); return v.length ? Math.round(v.reduce((a, b) => a + b, 0) / v.length) : null; };
  const settings = () => (S.data.audits || {}).settings || {};
  const topicAudits = () => Object.entries(S.data.audits || {}).filter(([k]) => k.startsWith("topic:")).map(([, v]) => v);
  const brandName = () => settings().brand || ((S.data.audits || {}).brand && S.data.audits.brand.baseline[0] && S.data.audits.brand.baseline[0].query) || "";
  const shortName = c => SHORT[c.id] || c.name;
  const lower = s => /^[A-Z]{2}/.test(s) ? s : s.charAt(0).toLowerCase() + s.slice(1);
  const noSources = () => (S.data.criteria.find(c => c.id === "external_sources") || {}).weight === 0 ? []
    : included().filter(a => a.checks && a.checks.external_sources && a.checks.external_sources.score === 0);

  function distribution(cid, arts = included()) {
    const d = {0: 0, 1: 0, 2: 0, n: 0};
    for (const a of arts) { const r = a.checks && a.checks[cid]; if (r && r.score != null) d[r.score]++; else d.n++; }
    return d;
  }
  const scoredCriteria = () => S.data.criteria.filter(c => (c.weight ?? 1) > 0 && distribution(c.id).n < included().length);
  // weights the user can choose per criterion (advanced analysis); 0 leaves the criterion out of the score
  const WEIGHT_OPTS = [[0, "Off"], [0.5, "Low"], [1, "Normal"], [1.5, "High"], [2, "Very high"]];
  const weightsGrid = (criteria, current) => `<div class="weights">${criteria.map(c => {
    const v = current[c.id] ?? c.default_weight ?? 1;
    return `<label><span class="${v === 0 ? "off" : ""}">${tip(esc(c.name), (c.description || "").trim())}</span>
      <select data-w="${c.id}">${WEIGHT_OPTS.map(([w, l]) => `<option value="${w}" ${w === v ? "selected" : ""}>${l}${w === (c.default_weight ?? 1) ? " (default)" : ""}</option>`).join("")}</select></label>`;
  }).join("")}</div>`;
  const readWeights = root => Object.fromEntries([...root.querySelectorAll("select[data-w]")].map(s => [s.dataset.w, +s.value]));
  const bindWeights = root => root.querySelectorAll("select[data-w]").forEach(s => s.addEventListener("change", () =>
    s.closest("label").querySelector("span").classList.toggle("off", +s.value === 0)));
  const goodShare = (cid, arts) => { const d = distribution(cid, arts), s = d[0] + d[1] + d[2]; return s ? Math.round(100 * d[2] / s) : null; };

  async function api(path, body) {
    const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"},
                                        body: JSON.stringify(body)} : {});
    return r.json();
  }

  // ---------- boot and navigation ----------
  async function boot() {
    try {
      const r = await fetch("/api/status");
      if (!r.ok) throw new Error();
      S.status = await r.json();
      S.live = true;
    } catch (e) { S.live = false; }
    document.querySelectorAll(".live-only").forEach(e => e.hidden = !S.live);
    $("#mode-tag").hidden = S.live;
    document.querySelectorAll("[data-page]").forEach(b => b.addEventListener("click", () => show(b.dataset.page)));
    $("#drawer-close").addEventListener("click", closeDrawer);
    $("#drawer-back").addEventListener("click", drawerBack);
    $("#scrim").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", e => { if (e.key === "Escape") closeDrawer(); });
    if (S.live) {
      fillRunPicker();
      renderAnalyze(); renderSettings();
      const last = S.status.runs[S.status.runs.length - 1];
      if (last) await loadRun(last.id); else show("analyze");
      if (S.status.job && S.status.job.state === "running") show("analyze");
    } else {
      S.data = await (await fetch("data.json?v=aded42e7d3")).json();
      renderAll(); show("overview");
      $("#about-btn").hidden = false;
      $("#about-btn").addEventListener("click", openAbout);
      if (!sessionStorage.getItem("am-about")) { sessionStorage.setItem("am-about", "1"); openAbout(); }
    }
  }

  function fillRunPicker() {
    const sel = $("#run-select");
    sel.innerHTML = S.status.runs.slice().reverse().map(r =>
      `<option value="${r.id}">${esc(r.label || r.source.replace(/^https?:\/\/(www\.)?/, ""))}, ${esc(fmtDate(r.created_at))}</option>`).join("");
    sel.onchange = () => loadRun(+sel.value);
  }
  async function loadRun(id) {
    S.runId = id; $("#run-select").value = id;
    S.data = await api(`/api/run/${id}`);
    S.mapTopic = null;
    renderAll(); show("overview");
  }
  function renderRunBox() {
    const src = S.data.run.source || {};
    $("#run-site").textContent = (src.site || src.folder || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
    $("#run-date").textContent = `${src.include ? src.include.replace(/^\/|\/$/g, "") + " · " : ""}${fmtDate(S.data.run.created_at)}`;
  }
  function show(page) {
    if (!S.data && RUN_PAGES.includes(page)) page = "analyze";
    S.page = page;
    document.querySelectorAll("[data-page]").forEach(b => b.classList.toggle("on", b.dataset.page === page));
    document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-" + page));
    if (page === "analyze") refreshSearches();
    window.dispatchEvent(new CustomEvent("am:section", {detail: page}));
    window.scrollTo(0, 0);
  }
  function renderAll() { renderRunBox(); renderOverview(); renderContent(); renderTopics(); renderAI(); renderFixes(); renderMethod(); }
  function bindLinks(root) {
    root.querySelectorAll("[data-article]").forEach(e => {
      if (e.tagName === "TR" || e.dataset.bound) return;
      e.dataset.bound = 1;
      e.addEventListener("click", ev => { ev.preventDefault(); openArticle(e.dataset.article); });
    });
    root.querySelectorAll("[data-goto]").forEach(e => e.addEventListener("click", ev => { ev.preventDefault(); goTo(e.dataset.goto); }));
    root.querySelectorAll("[data-pair]").forEach(e => { if (e.tagName !== "TR") e.addEventListener("click", ev => { ev.preventDefault(); openCompare(+e.dataset.pair); }); });
    root.querySelectorAll("[data-topic-open]").forEach(e => e.addEventListener("click", ev => { ev.preventDefault(); closeDrawer(); openTopic(+e.dataset.topicOpen); }));
  }
  // "actions#fx-links": open the section, then scroll to that part
  function goTo(target) {
    const [page, anchor] = target.split("#");
    show(page);
    if (anchor) { const t = document.getElementById(anchor); if (t) setTimeout(() => t.scrollIntoView({behavior: "smooth"}), 30); }
  }
  const pageHead = (crumb, title, reading) => `<header class="page-head"><div class="crumb">${crumb}</div><h1>${title}</h1>${reading ? `<p class="reading">${reading}</p>` : ""}</header>`;
  // marks values estimated by the AI model, which can be wrong
  const AI_TAG = `<span class="ai-tag has-tip" tabindex="0" data-tip="Estimated by an AI model, not measured. It can be wrong: check it before relying on it.">AI estimate</span>`;
  const sourceList = items => `<div class="list">${items.map(s => `<div class="item small"><a href="${esc(s.link)}" target="_blank" rel="noopener">${esc(s.title)}</a>
    <span class="pill">${esc(s.label === "Official" ? "Official body" : "Media")}</span>${AI_TAG} <span class="muted">${esc(s.domain)} &middot; cited for "${esc(s.query)}"</span></div>`).join("")}</div>`;
  const artLink = id => `<a href="#" data-article="${id}">${esc(byId(id).title)}</a>`;
  const artLinkOut = id => { const a = byId(id); return a && a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">Read it on the site</a>` : ""; };

  // ---------- findings: written readings of the data, ordered by priority ----------
  function findings() {
    const arts = included(), N = arts.length, out = [], m = S.data.map, audits = S.data.audits || {}, brand = brandName() || "the brand";
    if (m && (m.copied || []).length) {
      const c = m.copied, c0 = c[0], ids = new Set(c.flatMap(x => [x.a, x.b]));
      out.push({pri: "high",
        title: c.length === 1 ? "Two articles publish the same passages" : `${cap(num(c.length))} pairs of articles publish the same passages`,
        text: `"${c0.a_title}" and "${c0.b_title}" share ${c0.words} words verbatim${c.length > 1 ? `, and ${c.length === 2 ? "another pair repeats" : `${num(c.length - 1)} other pairs repeat`} shorter passages` : ""}. When two pages carry the same text, Google usually shows only one of them, and an AI answer cites at most one. Rewriting the repeated passages in the weaker article, or merging the two, removes the overlap.`,
        meta: `${ids.size} articles affected`, link: ["Compare the pairs", "actions#fx-copied"]});
    }
    for (const a of topicAudits()) {
      const s = a.summary, r = rankVsCited(a);
      if (!s.with_ai_overview || s.brand_cited / s.with_ai_overview >= 0.5) continue;
      const missing = [...new Set(Object.values(a.coverage || {}).flatMap(c => c.subtopics.filter(x => x.status === "missing").map(x => x.subtopic)))].slice(0, 3);
      const nArts = Object.keys(a.coverage || {}).length;
      const lead = r.leadAbsent ? `; ${r.leadAbsent[0]} is cited in ${r.leadAbsent[1]} of them` : "";
      out.push({pri: "high",
        title: r.followsRank ? `On ${a.topic.name}, AI Overviews cite ${brand} only where it ranks on page one` : `AI Overviews on ${a.topic.name} rarely cite ${brand}`,
        text: `${brand} is cited in ${s.brand_cited} of the ${s.with_ai_overview} AI Overviews${r.followsRank && s.brand_cited ? `, each time in a search where it also ranks in the top 10` : ""}${r.rankedNotCited ? `, and ranks without being cited in ${r.rankedNotCited} more` : ""}. In the ${r.absent} searches where it is not in the top 10, it is not cited${lead}. Being cited goes with ranking here, so the opening is in the searches the blog does not reach yet.${missing.length ? ` The answers cover points the articles leave out, such as ${list(missing.map(lower))}.` : ""}`,
        meta: `${nArts ? nArts + " articles, " : ""}1 topic checked`, link: ["View the searches", "visibility#ai-t" + a.topic.id]});
    }
    const ns = noSources().length;
    if (N && ns / N >= 0.5)
      out.push({pri: "medium", title: ns / N >= 0.9 ? "Almost no article cites an outside source" : "Most articles cite no outside source",
        text: `${ns} of the ${N} articles link to no study, standard, public body or trade publication. Claims without a source are harder to verify, for readers and for AI systems, and research on generative search (Aggarwal et al., 2024) found that citing sources improves visibility in AI answers.${Object.keys(S.data.sources || {}).length ? " The sources Google already cites on these topics are a practical starting point." : ""}`,
        meta: `${ns} articles affected`, link: ["Suggested sources", "actions#fx-sources"]});
    const b = audits.brand;
    if (b && b.baseline[0] && (b.baseline[0].brand_share || 0) < 0.5 && b.qualifier_ranking[0]) {
      const base = b.baseline[0], best = b.qualifier_ranking[0], vc = Object.keys(b.visibility_competitors);
      out.push({pri: "medium", title: `On its own, "${base.query}" is not read as the company`,
        text: `${pc(base.brand_share) ? `Only ${pc(base.brand_share)}% of the results` : "None of the results"} for the bare name concern ${brand}${vc.length ? `; most are about ${list(vc.slice(0, 2).map(cap))}` : ""}. With "${best.query}", ${pc(best.brand_share)}% of the results point to the company. Titles and opening sentences that use the longer form avoid the ambiguity.`,
        meta: "Brand-wide", link: ["View the name check", "visibility#ai-brand"]});
    }
    if (m) {
      const ts = realTopics(), np = ts.filter(c => c.missing_pillar);
      if (np.length)
        out.push({pri: "medium", title: `${cap(num(np.length))} of ${ts.length} topics have no pillar page`,
          text: `Topics such as "${np[0].name || np[0].label}"${np[1] ? ` and "${np[1].name || np[1].label}"` : ""} group several articles, but none of them is a broad guide the others can link to. A pillar page per topic gives readers a starting point and gives search engines one clear page for the topic as a whole.`,
          meta: `${np.reduce((x, c) => x + c.size, 0)} articles in these topics`, link: ["View the topics", "topics"]});
    }
    const gap = scoredCriteria().filter(c => c.id !== "external_sources").map(c => ({c, d: distribution(c.id)})).sort((x, y) => y.d[0] - x.d[0])[0];
    if (gap && gap.d[0] > N / 2)
      out.push({pri: "medium", title: `${gap.d[0]} of ${N} articles lack ${lower(shortName(gap.c))}`,
        text: `${(gap.c.description || "").trim()} ${gap.c.fix || ""}`, meta: `${gap.d[0]} articles affected`, link: ["View the criteria", "content"]});
    return out.sort((x, y) => (x.pri === "high" ? 0 : 1) - (y.pri === "high" ? 0 : 1));
  }

  // where the brand ranks vs where the AI answers cite it, search by search
  function rankVsCited(a) {
    const res = (a.results || []).filter(r => r.aio_present);
    const cited = res.filter(r => r.brand_cited), absentR = res.filter(r => !r.brand_organic_position && !r.brand_cited);
    const comp = {};
    absentR.forEach(r => (r.competitors_cited || []).forEach(c => comp[c] = (comp[c] || 0) + 1));
    const leadAbsent = Object.entries(comp).sort((x, y) => y[1] - x[1])[0] || null;
    return {followsRank: cited.length > 0 && cited.every(r => r.brand_organic_position) && absentR.length > 0,
            rankedNotCited: res.filter(r => r.brand_organic_position && !r.brand_cited).length,
            absent: absentR.length, leadAbsent};
  }

  function headline() {
    const brand = brandName(), m = S.data.map;
    const a = topicAudits().find(x => x.summary.with_ai_overview && x.summary.brand_cited / x.summary.with_ai_overview < 0.5);
    if (a && brand)
      return rankVsCited(a).followsRank
        ? `Google's AI answers cite ${brand} where it already ranks, and leave it out where it does not.`
        : `Google's AI answers rarely cite ${brand}.`;
    if (m && (m.copied || []).length) return `The blog repeats itself: ${num(m.copied.length)} pairs of articles publish the same passages.`;
    const avg = avgAll();
    return avg != null && avg >= 60 ? "The blog is in good shape for search and AI answers." : "The blog covers its field, but rarely in the form AI answers draw on.";
  }
  function lede() {
    const N = included().length, m = S.data.map, weak = [];
    if ((goodShare("key_takeaways") ?? 100) < 10) weak.push("few summaries");
    const ns = noSources().length;
    if (N && ns / N >= 0.5) weak.push(ns / N >= 0.9 ? "almost no outside sources" : "few outside sources");
    if ((goodShare("question_headings") ?? 100) < 25) weak.push("few headings phrased as questions");
    if (m && (m.copied || []).length) weak.push("several articles that repeat each other");
    if (!weak.length) return `The ${N} articles meet most structural criteria. The findings below are where to work next.`;
    return `The blog covers its field in depth, but in a form that AI answers rarely draw on: ${list(weak.slice(0, 3))}. The findings below account for most of the gap.`;
  }

  // ---------- share of voice in AI Overviews ----------
  const SOV_GROUPS = [["brand", null, "#16181d"], ["comp", "Named competitors", "#c2410c"], ["vendor", "Other vendors", "#e0a25a"],
                      ["creator", "Creators, video and forums", "#7d8ba6"], ["media", "Media and reference", "#b4bdcf"], ["official", "Official bodies", "#cfcfc8"]];
  function shareOfVoice() {
    const g = Object.fromEntries(SOV_GROUPS.map(([k]) => [k, {n: 0, names: {}}]));
    let total = 0;
    for (const a of topicAudits()) for (const r of a.results || []) for (const ref of r.references || []) {
      const k = ref.label === "Brand" ? "brand" : ref.competitor ? "comp" : ref.label === "Commercial" ? "vendor"
        : ["Creator", "UGC"].includes(ref.label) ? "creator" : ref.label === "Media" ? "media" : "official";
      const name = ref.competitor || ref.company || ref.source || ref.domain;
      g[k].n++; g[k].names[name] = (g[k].names[name] || 0) + 1; total++;
    }
    return {g, total};
  }
  function sovCard() {
    const {g, total} = shareOfVoice();
    if (!total) return "";
    const brand = brandName() || "Brand", share = k => Math.round(100 * g[k].n / total);
    const label = k => k === "brand" ? brand : SOV_GROUPS.find(x => x[0] === k)[1];
    const others = SOV_GROUPS.map(x => x[0]).filter(k => k !== "brand").sort((a, b) => g[b].n - g[a].n);
    const top2 = others.slice(0, 2);
    const reading = `${label(top2[0])} and ${lower(label(top2[1]))} account for ${share(top2[0]) + share(top2[1])}% of the citations.`
      + (top2.includes("comp") ? ` ${brand} holds ${share("brand")}%.` : ` Named competitors hold ${share("comp")}%, ${brand} ${share("brand")}%.`);
    const topics = topicAudits().map(a => a.topic.name);
    return `<section class="card" id="sov">
      <div class="card-head"><h2>Share of voice in AI Overviews</h2><span class="muted">${esc(list(topics))} &middot; ${total} cited sources</span></div>
      <p class="reading-sm">${esc(reading)}</p>
      <div class="sov-bar" role="img" aria-label="Share of voice">${SOV_GROUPS.map(([k, , col]) => g[k].n ? `<span style="width:${100 * g[k].n / total}%;background:${col}" title="${esc(label(k))}: ${g[k].n}"></span>` : "").join("")}</div>
      <table class="plain"><thead><tr><th>Group</th><th>Largest sources</th><th class="r">Citations</th><th class="r">Share</th></tr></thead><tbody>
      ${SOV_GROUPS.filter(([k]) => g[k].n).map(([k, , col]) => {
        const names = Object.entries(g[k].names).sort((a, b) => b[1] - a[1]);
        const shown = k === "brand" ? "" : names.slice(0, 3).map(([n, c]) => `${esc(n)} ${c}`).join(", ") + (names.length > 3 ? `, and ${names.length - 3} more` : "");
        return `<tr><td><span class="sw" style="background:${col}"></span>${esc(label(k))}</td><td class="muted">${shown}</td><td class="r">${g[k].n}</td><td class="r">${share(k)}%</td></tr>`;
      }).join("")}</tbody></table>
      <p class="note">Source groups are assigned by an AI model and checked against your competitor list. <a href="#" data-goto="visibility">View every search</a></p>
    </section>`;
  }

  // ---------- heatmap ----------
  const bin = v => v == null ? "vn" : v === 0 ? "v0" : v < 30 ? "v1" : v < 50 ? "v2" : v < 75 ? "v3" : "v4";
  // sort and column visibility of the topics x criteria table
  const HM = {sort: "size", dir: -1, hidden: new Set()};
  function heatmap(cols, limit) {
    const artsOf = t => t.members.map(byId).filter(a => a && a.included);
    const val = t => HM.sort === "size" ? t.size : HM.sort === "name" ? (t.name || t.label).toLowerCase()
      : HM.sort === "score" ? (avgScore(t) ?? -1) : (goodShare(HM.sort, artsOf(t)) ?? -1);
    const ts = realTopics().slice().sort((a, b) => { const x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * HM.dir; }).slice(0, limit || 99);
    const th = (key, inner) => `<th class="sortable${HM.sort === key ? " on" : ""}" data-hsort="${key}">${inner}<span class="arrow">${HM.sort === key ? (HM.dir > 0 ? "▲" : "▼") : ""}</span></th>`;
    return `<div class="hm-wrap"><table class="hm"><thead><tr>${th("name", "Topic")}${th("size", "Articles")}${th("score", tip("Score", "Average content score of the topic's articles, out of 100"))}${cols.map(c => th(c.id, tip(esc(shortName(c)), (c.description || "").trim()))).join("")}</tr></thead><tbody>
      ${ts.map(t => {
        const arts = artsOf(t);
        return `<tr data-topic-row="${t.id}" class="${S.mapTopic === t.id ? "sel" : ""}"><td class="t">${esc(t.name || t.label)}${t.missing_pillar ? `<span class="flag">NO PILLAR</span>` : ""}</td>
          <td>${t.size}</td><td><b>${avgScore(t) ?? "n/a"}</b></td>
          ${cols.map(c => { const v = goodShare(c.id, arts); return `<td class="${bin(v)}" title="${esc(c.name)}: ${v == null ? "not scored" : v + "% of the articles meet it in full"}">${v == null ? "n/a" : v + "%"}</td>`; }).join("")}</tr>`;
      }).join("")}</tbody></table></div>`;
  }
  const legend = `<div class="hm-legend" aria-label="Legend">none <span class="v0"></span><span class="v1"></span><span class="v2"></span><span class="v3"></span><span class="v4"></span> all articles</div>`;
  function bindHeatmap(root) {
    root.querySelectorAll("[data-topic-row]").forEach(tr => tr.addEventListener("click", () => openTopic(+tr.dataset.topicRow)));
    root.querySelectorAll("th[data-hsort]").forEach(h => h.addEventListener("click", () => {
      const k = h.dataset.hsort;
      if (HM.sort === k) HM.dir = -HM.dir; else { HM.sort = k; HM.dir = k === "name" ? 1 : -1; }
      renderTopics();
    }));
    root.querySelectorAll("[data-hcol]").forEach(cb => cb.addEventListener("change", () => {
      if (cb.checked) HM.hidden.delete(cb.dataset.hcol); else HM.hidden.add(cb.dataset.hcol);
      renderTopics();
      const d = $("#hm-cols"); if (d) d.open = true;
    }));
  }
  const colPicker = cols => `<details class="colpick" id="hm-cols"><summary>Criteria shown (${cols.filter(c => !HM.hidden.has(c.id)).length} of ${cols.length})</summary>
    <div class="colpick-list">${cols.map(c => `<label><input type="checkbox" data-hcol="${c.id}" ${HM.hidden.has(c.id) ? "" : "checked"}> ${esc(shortName(c))}</label>`).join("")}</div></details>`;
  function heatNotes(cols) {
    const ts = realTopics().slice(0, 12);
    if (!ts.length || !cols.length) return "";
    const cell = (t, c) => goodShare(c.id, t.members.map(byId).filter(a => a && a.included));
    const allZero = cols.filter(c => ts.every(t => (cell(t, c) ?? 0) === 0));
    const weakestCol = cols.map(c => ({c, v: goodShare(c.id)})).filter(x => x.v != null).sort((a, b) => a.v - b.v)[0];
    const habit = allZero.length
      ? `No topic has ${list(allZero.slice(0, 2).map(c => lower(shortName(c))))}. This is a writing habit across the blog rather than a gap in single articles.`
      : weakestCol ? `${shortName(weakestCol.c)} is the weakest habit: ${weakestCol.v}% of the articles meet it.` : "";
    const scored = ts.filter(t => avgScore(t) != null);
    const weak = scored.slice().sort((a, b) => avgScore(a) - avgScore(b))[0];
    const zeros = t => cols.filter(c => cell(t, c) === 0).map(c => lower(shortName(c)));
    const goods = t => cols.filter(c => (cell(t, c) ?? 0) >= 60).map(c => lower(shortName(c)));
    const weakTxt = weak ? `${weak.name || weak.label} has the lowest score (${avgScore(weak)})${zeros(weak).length ? `: none of its articles has ${list(zeros(weak).slice(0, 3))}` : ""}${weak.missing_pillar ? ", and it has no pillar page" : ""}.` : "";
    const win = scored.filter(t => t !== weak && goods(t).length && zeros(t).length).sort((a, b) => avgScore(b) - avgScore(a))[0];
    const winTxt = win ? `${win.name || win.label} already does well on ${list(goods(win).slice(0, 2))}; adding ${zeros(win)[0]} to its ${win.size} articles would lift it quickly.` : "";
    return `<div class="notes3">
      ${habit ? `<div><div class="k">Across the blog</div>${esc(habit)}</div>` : ""}
      ${weakTxt ? `<div><div class="k">Weakest topic</div>${esc(weakTxt)}</div>` : ""}
      ${winTxt ? `<div><div class="k">Quick win</div>${esc(winTxt)}</div>` : ""}</div>`;
  }

  // ---------- overview ----------
  function renderOverview() {
    const N = included().length, m = S.data.map, ts = realTopics(), avg = avgAll();
    const a = topicAudits()[0], brand = brandName() || "the brand", fs = findings();
    const searches = topicAudits().reduce((x, t) => x + (t.summary.queries || 0), 0);
    const kpi = (v, small, label, goto, linkLabel, hot) => `<a href="#" class="kcard" data-goto="${goto}"><div class="v"${hot ? ` style="color:var(--hot)"` : ""}>${v}<small>${small}</small></div><div class="l">${label}</div><div class="go">${linkLabel}</div></a>`;
    // no overall score here: it depends on weights the reader may not share, so the cards show counts
    const ns = noSources().length;
    const cards = [];
    if (a) cards.push(kpi(a.summary.brand_cited, ` of ${a.summary.with_ai_overview}`, `AI Overviews citing ${esc(brand)}`, "visibility", "AI search visibility", a.summary.brand_cited / Math.max(1, a.summary.with_ai_overview) < 0.5));
    cards.push(kpi(ns, ` of ${N}`, "Articles without outside sources", "actions#fx-sources", "Action plan", ns / Math.max(1, N) >= 0.5));
    if (m) cards.push(kpi((m.copied || []).length, "", "Pairs of duplicated passages", "actions#fx-copied", "Action plan", (m.copied || []).length > 0));
    if (m) cards.push(kpi(ts.filter(c => c.missing_pillar).length, ` of ${ts.length}`, tip("Topics without a pillar page", "Topics are groups of articles the tool finds by meaning; a pillar is a broad guide the others can link to. The grouping is the tool's reading, not the team's own plan."), "topics", "Topics and links", false));
    const shown = fs.slice(0, 4);
    $("#tab-overview").innerHTML = `
      ${pageHead(`Overview &middot; ${N} articles${ts.length ? `, ${ts.length} topics` : ""}${searches ? `, ${searches} Google searches` : ""}`, esc(headline()), esc(lede()))}
      <section class="kgrid">${cards.join("")}</section>
      ${shown.length ? `<section class="card">
        <div class="card-head"><h2>Key findings</h2><span class="muted">Ordered by expected impact</span></div>
        ${shown.map((f, i) => `<article class="fd"><div class="n">${i + 1}</div>
          <div><h3>${esc(f.title)}</h3><p>${esc(f.text)}</p></div>
          <div class="meta"><span class="pri ${f.pri}">${f.pri === "high" ? "High" : "Medium"} priority</span><br>${esc(f.meta)}<br><a href="#" data-goto="${f.link[1]}"><b>${esc(f.link[0])}</b></a></div></article>`).join("")}
        ${fs.length > shown.length ? `<p class="note">${fs.length - shown.length} more in the <a href="#" data-goto="actions">Action plan</a>.</p>` : ""}
      </section>` : ""}
      ${sovCard()}
      <p class="note foot">Structure checked by code${settings().parts && !settings().parts.judge ? "" : "; reading judged by an AI model that must quote the article"}${m ? "; topics found by a language model running on this computer" : ""}${a ? `; Google results collected on ${esc(fmtDate(S.data.run.created_at))}` : ""}. The tool suggests, the editor decides. <a href="#" data-goto="method">Method</a> &middot; <a href="#" id="print-btn">Print or save as PDF</a></p>`;
    bindLinks($("#tab-overview"));
    $("#print-btn").addEventListener("click", e => { e.preventDefault(); window.print(); });
  }

  // ---------- content quality ----------
  function renderContent() {
    const N = included().length, avg = avgAll();
    const rows = scoredCriteria().map(c => ({c, d: distribution(c.id), g: goodShare(c.id)}));
    // criteria measured on only part of the articles (e.g. AI Overview coverage) would skew the reading
    const byGood = rows.filter(x => x.d.n < N / 2).sort((a, b) => b.g - a.g);
    const strong = byGood.slice(0, 2), weak = byGood.slice(-2).reverse(), wmax = Math.max(...weak.map(x => x.g));
    const reading = byGood.length >= 4 ? `The articles are strongest on ${list(strong.map(x => lower(shortName(x.c))))}, and weakest on ${list(weak.map(x => lower(shortName(x.c))))}, ${wmax === 0 ? "which no article meets in full" : `which no more than ${wmax}% of the articles meet in full`}.` : "";
    const count = key => { const o = {}; included().forEach(a => { const v = a.judgment && a.judgment[key]; if (v) o[v] = (o[v] || 0) + 1; }); return o; };
    const stages = count("stage"), intents = count("intent");
    const STAGE = [["awareness", "Awareness", "The reader is discovering a problem or a concept, for example \"What is an AMR?\""],
                   ["consideration", "Consideration", "The reader compares approaches or types of solution, for example \"AGV vs AMR\""],
                   ["decision", "Decision", "The reader is choosing a vendor or a product, for example \"How to choose an AMR supplier\""]];
    const INTENT = {informational: "Wants to learn about a subject", comparative: "Weighs options against each other", commercial: "Looks at products, prices and offers"};
    $("#tab-content").innerHTML = `
      ${pageHead("Content quality", "How the articles are written", esc(reading))}
      <section class="card">
        <div class="card-head"><h2>Criteria</h2><div class="legend-inline"><span><i class="b0"></i>Missing</span><span><i class="b1"></i>Partial</span><span><i class="b2"></i>Good</span><span><i class="bn"></i>Not scored</span></div></div>
        <table class="plain crit-table"><thead><tr><th>Criterion</th><th>Articles</th><th class="r">Good</th><th class="r">Missing</th></tr></thead><tbody>
        ${rows.sort((a, b) => a.g - b.g).map(({c, d, g}) => {
          const w = k => (100 * d[k] / (N || 1)).toFixed(1) + "%";
          return `<tr style="cursor:default"><td>${tip(esc(c.name), `${(c.description || "").trim()} Evidence: ${EV_LABEL[c.evidence_level] || ""}.`)}</td>
            <td><div class="bar" title="Missing ${d[0]}, Partial ${d[1]}, Good ${d[2]}, not scored ${d.n}"><span class="b0" style="width:${w(0)}"></span><span class="b1" style="width:${w(1)}"></span><span class="b2" style="width:${w(2)}"></span><span class="bn" style="width:${w("n")}"></span></div></td>
            <td class="r">${g}%</td><td class="r">${d[0]}</td></tr>`;
        }).join("")}</tbody></table>
      </section>
      ${Object.keys(stages).length ? `<section class="card">
        <div class="card-head"><h2>${tip("Buyer journey", "The moment of the purchase each article serves. A B2B blog needs articles for every stage.")} ${AI_TAG}</h2></div>
        <div class="journey">${STAGE.map(([k, label, ex]) => `<div class="stage"><div class="stage-n">${stages[k] || 0}</div><div class="stage-l">${tip(label, ex)}</div>
          <div class="bar"><span style="width:${N ? 100 * (stages[k] || 0) / N : 0}%;background:var(--ink)"></span></div></div>`).join("")}</div>
        <p class="small" style="margin:16px 0 0">Reader intent: ${Object.entries(intents).map(([k, v]) => tip(`<span class="pill">${esc(k)} ${v}</span>`, INTENT[k] || k)).join(" ")}</p>
      </section>` : ""}
      <section class="card" id="content-articles"></section>`;
    renderArticles();
  }

  // ---------- data: articles ----------
  function weakest(a) {
    const f = a.summary && a.summary.top_fixes && a.summary.top_fixes[0];
    if (!f) return `<span class="muted small">none</span>`;
    return `<span class="small"><span class="lvl l${f.score}"></span>${esc(f.name)}</span>`;
  }

  const STAGE_ORDER = {awareness: 1, consideration: 2, decision: 3};
  const ART_COLS = [
    ["title", "Article", a => a.title.toLowerCase()],
    ["topic", "Topic", a => inTopic(a) ? topicName(a.cluster).toLowerCase() : "￿"],
    ["stage", "Stage", a => STAGE_ORDER[(a.judgment || {}).stage] || 9],
    ["words", "Words", a => a.words],
    ["published", "Published", a => a.published || ""],
    ["score", "Score", a => scorePct(a) ?? -1],
    ["weak", "Weakest point", a => { const f = a.summary && a.summary.top_fixes && a.summary.top_fixes[0]; return f ? f.name.toLowerCase() : "￿"; }],
  ];
  const GROUPS = {topic: a => inTopic(a) ? topicName(a.cluster) : "Not in a topic",
                  stage: a => (a.judgment || {}).stage ? cap(a.judgment.stage) : "Not classified",
                  role: a => roleLabel(a)};

  function renderArticles() {
    const f = S.filter;
    f.sortKey = f.sortKey || "score"; f.dir = f.dir || 1; f.group = f.group || "";
    const opts = (vals, cur, label) => `<option value="">${label}</option>` + vals.map(v => `<option value="${esc(v[0])}" ${String(v[0]) === String(cur) ? "selected" : ""}>${esc(v[1])}</option>`).join("");
    const tl = realTopics().map(c => [c.id, c.name || c.label]);
    $("#content-articles").innerHTML = `
      <div class="card-head"><h2>Articles</h2><span class="muted">Click a column title to sort, an article to open it</span></div>
      <div class="toolbar">
        <input id="f-q" placeholder="Search titles" value="${esc(f.q)}" aria-label="Search titles">
        <select id="f-topic" aria-label="Topic">${opts(tl, f.topic, "All topics")}</select>
        <select id="f-stage" aria-label="Stage">${opts([["awareness", "Awareness"], ["consideration", "Consideration"], ["decision", "Decision"]], f.stage, "All stages")}</select>
        <select id="f-group" aria-label="Group by">${opts([["topic", "Group by topic"], ["stage", "Group by stage"], ["role", "Group by role"]], f.group, "No grouping")}</select>
        <span class="muted" id="f-count"></span>
      </div>
      <div id="art-table"></div>`;
    const bind = (id, key) => $(id).addEventListener("input", e => { S.filter[key] = e.target.value; drawTable(); });
    bind("#f-q", "q"); bind("#f-topic", "topic"); bind("#f-stage", "stage"); bind("#f-group", "group");
    drawTable();
  }

  function drawTable() {
    const f = S.filter;
    const rows = included().filter(a =>
      (!f.q || a.title.toLowerCase().includes(f.q.toLowerCase())) &&
      (f.topic === "" || String(a.cluster) === f.topic) &&
      (!f.stage || (a.judgment && a.judgment.stage === f.stage)));
    const key = (ART_COLS.find(c => c[0] === f.sortKey) || ART_COLS[4])[2];
    const cmp = (a, b) => { const x = key(a), y = key(b); return (x < y ? -1 : x > y ? 1 : 0) * f.dir; };
    rows.sort(cmp);
    $("#f-count").textContent = `${rows.length} articles`;
    const row = a => {
      const p = scorePct(a), j = a.judgment || {};
      return `<tr data-article="${a.id}">
        <td class="title-cell">${esc(a.title)}${a.role === "pillar" ? ` <span class="pill">Pillar</span>` : ""}</td>
        <td>${inTopic(a) ? `<span class="small">${esc(topicName(a.cluster))}</span>` : `<span class="muted small">none</span>`}</td>
        <td class="small">${esc(j.stage || "")}</td>
        <td class="muted">${a.words}</td>
        <td class="muted small" style="white-space:nowrap">${a.published ? esc(fmtDate(a.published)) : "n/a"}</td>
        <td><span class="score"><span class="track"><span style="width:${p || 0}%;background:${scoreColor(p)}"></span></span>${p ?? "n/a"}</span></td>
        <td>${weakest(a)}</td></tr>`;
    };
    let body;
    if (f.group && GROUPS[f.group]) {
      const groups = {};
      rows.forEach(a => (groups[GROUPS[f.group](a)] = groups[GROUPS[f.group](a)] || []).push(a));
      const order = f.group === "stage" ? ["Awareness", "Consideration", "Decision", "Not classified"] : null;
      const names = Object.keys(groups).sort((x, y) => order ? order.indexOf(x) - order.indexOf(y)
        : (x.startsWith("Not ") ? 1 : 0) - (y.startsWith("Not ") ? 1 : 0) || groups[y].length - groups[x].length || x.localeCompare(y));
      body = names.map(n => {
        const g = groups[n], sc = g.map(scorePct).filter(x => x != null);
        const avg = sc.length ? Math.round(sc.reduce((s, x) => s + x, 0) / sc.length) : "n/a";
        return `<tr class="grp"><td colspan="7"><b>${esc(n)}</b> <span class="muted">${g.length} articles &middot; average score ${avg}</span></td></tr>${g.map(row).join("")}`;
      }).join("");
    } else body = rows.map(row).join("");
    const th = ([k, label]) => `<th class="sortable${f.sortKey === k ? " on" : ""}" data-sort="${k}" aria-sort="${f.sortKey === k ? (f.dir > 0 ? "ascending" : "descending") : "none"}">${label}<span class="arrow">${f.sortKey === k ? (f.dir > 0 ? "▲" : "▼") : "↕"}</span></th>`;
    $("#art-table").innerHTML = `<table class="arts"><thead><tr>${ART_COLS.map(th).join("")}</tr></thead><tbody>${body}</tbody></table>`;
    document.querySelectorAll("#art-table tbody tr[data-article]").forEach(tr => tr.addEventListener("click", () => openArticle(tr.dataset.article)));
    document.querySelectorAll("#art-table th[data-sort]").forEach(h => h.addEventListener("click", () => {
      if (f.sortKey === h.dataset.sort) f.dir = -f.dir; else { f.sortKey = h.dataset.sort; f.dir = ["words", "score", "published"].includes(h.dataset.sort) ? -1 : 1; }
      drawTable();
    }));
  }

  // ---------- drawer: article ----------
  // panels opened from inside a panel stack up; "Back" returns to the previous one at the same scroll
  const drawerStack = [];
  let currentView = null, goingBack = false;
  function drawerBack() {
    const prev = drawerStack.pop();
    if (!prev) return;
    goingBack = true; prev.view(); goingBack = false;
    $("#drawer").scrollTop = prev.scroll;
  }
  function openDrawer(html, wide = false) {
    const view = S.nextView; S.nextView = null;
    if (!goingBack && !$("#drawer").hidden && currentView) drawerStack.push({view: currentView, scroll: $("#drawer").scrollTop});
    currentView = view;
    $("#drawer-back").hidden = !drawerStack.length;
    $("#drawer-body").innerHTML = html;
    $("#drawer").classList.toggle("wide", wide);
    bindLinks($("#drawer-body"));
    $("#drawer-body").querySelectorAll("[data-jump]").forEach(e => e.addEventListener("click", ev => {
      ev.preventDefault(); const t = $("#drawer-body").querySelector("#" + e.dataset.jump);
      if (t) $("#drawer").scrollTo({top: t.offsetTop - 60, behavior: "smooth"});
    }));
    $("#drawer").hidden = false; $("#scrim").hidden = false; $("#drawer").scrollTop = 0;
  }
  // public demo: who made it, what the reader is looking at, where to go next
  const REPO = "https://github.com/nimor110/answermap";
  function openAbout() {
    S.nextView = openAbout;
    const site = ((S.data.run.source || {}).site || "").replace(/^https?:\/\/(www\.)?/, "");
    const n = included().length, ta = topicAudits();
    const searches = ta.reduce((x, t) => x + (t.summary.queries || 0), 0);
    const audit = searches ? `, and ${searches} Google searches on ${ta.length === 1 ? "one topic" : ta.length + " topics"} to see whom the AI Overviews cite` : "";
    const go = (page, label) => `<a href="#" data-go="${page}">${label}</a>`;
    openDrawer(`
      <div class="kicker">About this demo</div>
      <h1>AnswerMap: a content audit for AI search</h1>
      <p class="sub">Google now answers many searches with an AI Overview that quotes a few sources. A company can rank in the top 10 and still be left out of that answer. AnswerMap checks why: whether a blog's articles are written in a form an AI answer can quote, and whom Google's AI answers cite instead.</p>
      <h2>What you are looking at</h2>
      <p>A read-only audit of the ${esc(site || "analysed")} blog: ${n} articles scored against ${S.data.criteria.length} criteria, every score with the evidence it rests on${audit}.</p>
      <ul>
        <li>${go("overview", "Overview")}: the main findings, in order of impact.</li>
        <li>${go("visibility", "AI search visibility")}: who gets cited, and what the answers cover that the articles do not.</li>
        <li>${go("method", "Method")}: how each score is made and how much it weighs.</li>
      </ul>
      <h2>Background</h2>
      <p>I built AnswerMap from the method of my MSc thesis on how Google's AI Overviews choose their sources. I designed the criteria and the interface and checked the scores against my own reading; the code was written with Claude Code. It is an independent project, not affiliated with the companies analysed.</p>
      <p><a href="${REPO}/blob/main/CASE_STUDY.md" target="_blank" rel="noopener">Read the case study</a> &middot; <a href="${REPO}" target="_blank" rel="noopener">Source code</a></p>`);
    $("#drawer-body").querySelectorAll("[data-go]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); closeDrawer(); show(a.dataset.go); }));
  }

  function closeDrawer() { $("#drawer").hidden = true; $("#scrim").hidden = true; drawerStack.length = 0; currentView = null; }

  function openArticle(id) {
    S.nextView = () => openArticle(id);
    const a = byId(id); if (!a) return;
    const j = a.judgment || {}, m = S.data.map, s = a.summary || {};
    const all = S.data.criteria.map(c => ({c, r: (a.checks || {})[c.id] || {status: "pending_llm", evidence: []}}));
    const group = lvl => all.filter(x => x.r.score === lvl);
    const unscored = all.filter(x => x.r.score == null);
    const crit = ({c, r}, open) => `<details class="crit" ${open ? "open" : ""}><summary>${levelChip(r.score)}<b>${esc(c.name)}</b>
        <span class="ev ${c.evidence_level}">${EV_LABEL[c.evidence_level] || ""}</span></summary>
        <div class="crit-body">
          ${r.score != null ? `<div class="muted small">${LEVEL[r.score]} means: ${esc((c.scale || {})[r.score] || "")}</div>` : `<div class="muted small">${esc(STATUS_LABEL[r.status] || r.status)}</div>`}
          ${(r.evidence || []).length ? `<ul>${r.evidence.map(e => `<li>${esc(e)}</li>`).join("")}</ul>` : ""}
          ${r.score != null && r.score < 2 && c.fix ? `<div class="small"><b>How to fix:</b> ${esc(c.fix)}</div>` : ""}
        </div></details>`;
    const out = m ? m.suggestions.filter(x => x.source === id) : [];
    const pairs = m ? m.cannibalization.map((p, i) => ({p, i})).filter(({p}) => p.a === id || p.b === id) : [];
    const srcs = (S.data.sources || {})[id] || [];
    const sections = [
      ["d-fixes", "What to fix", (s.top_fixes || []).length],
      ["d-missing", "Missing", group(0).length], ["d-partial", "Partial", group(1).length], ["d-good", "Good", group(2).length],
      ["d-links", "Links to add", out.length], ["d-sources", "Sources to cite", srcs.length], ["d-similar", "Competes with", pairs.length], ["d-unscored", "Not scored", unscored.length],
    ].filter(x => x[2]);
    openDrawer(`
      <div class="kicker">Article</div>
      <h1>${esc(a.title)}</h1>
      <a href="${esc(a.url)}" target="_blank" rel="noopener" class="small">${esc(a.url)}</a>
      <div class="kv">
        <div>Score</div><div><b style="color:${scoreColor(s.score_pct)}">${s.score_pct ?? "n/a"}/100</b> <span class="muted">share of the criteria met (${s.criteria_scored ?? 0} criteria scored)</span></div>
        <div>Topic</div><div>${inTopic(a) ? `<a href="#" data-topic-open="${a.cluster}">${esc(topicName(a.cluster))}</a> &middot; ${roleLabel(a)}` : "Not in a topic"}</div>
        <div>Reader</div><div>${esc(j.stage || "n/a")} stage, ${esc(j.intent || "n/a")} intent ${j.stage ? AI_TAG : ""}</div>
        <div>Length</div><div>${a.words} words &middot; last updated ${esc((a.lastmod || "unknown").slice(0, 10))}</div>
        <div>Links</div><div>${a.inlinks ?? 0} articles link here, it links to ${a.outlinks ?? 0}</div>
        ${j.topic ? `<div>About</div><div>${esc(j.topic)}</div>` : ""}
      </div>
      <nav class="jump">${sections.map(([sid, label, n]) => `<a href="#" data-jump="${sid}">${label} <span>${n}</span></a>`).join("")}</nav>
      ${(s.top_fixes || []).length ? `<h2 id="d-fixes">What to fix first</h2>${s.top_fixes.map((f, i) => `<div class="fix"><b>${i + 1}. ${esc(f.name)}</b><div class="small">${esc(f.fix)}</div><div class="muted small">${esc(f.why)}</div></div>`).join("")}` : ""}
      ${group(0).length ? `<h2 id="d-missing">Missing (${group(0).length})</h2>${group(0).map(x => crit(x, true)).join("")}` : ""}
      ${group(1).length ? `<h2 id="d-partial">Partial (${group(1).length})</h2>${group(1).map(x => crit(x, false)).join("")}` : ""}
      ${group(2).length ? `<h2 id="d-good">Good (${group(2).length})</h2>${group(2).map(x => crit(x, false)).join("")}` : ""}
      ${out.length ? `<h2 id="d-links">Internal links to add</h2><div class="list">${out.map(x => `<div class="item">&rarr; ${artLink(x.target)} <span class="muted small">${{cluster_to_pillar: "its pillar page", pillar_to_cluster: "a cluster article of this pillar", cluster_to_cluster: "a closely related article"}[x.type]}</span></div>`).join("")}</div>` : ""}
      ${srcs.length ? `<h2 id="d-sources">External sources to cite</h2><p class="muted small">Pages that Google's AI answers cite for this article's own searches: official bodies and media only, never competitors or other vendors. Check each one before linking it.</p>${sourceList(srcs)}` : ""}
      ${pairs.length ? `<h2 id="d-similar">Competes with</h2><div class="list">${pairs.map(({p, i}) => { const o = p.a === id ? p.b : p.a; return `<div class="item">${artLink(o)} ${pairKind(p)} <a href="#" data-pair="${i}" class="small">compare side by side</a></div>`; }).join("")}</div>` : ""}
      ${unscored.length ? `<h2 id="d-unscored">Not scored yet</h2>${unscored.map(x => crit(x, false)).join("")}` : ""}
      ${(j.entities || []).length ? `<h2>Key concepts</h2><div class="tags">${j.entities.map(e => `<span class="pill">${esc(e)}</span>`).join("")}</div>` : ""}`);
  }

  // ---------- drawer: compare two articles ----------
  // ---------- drawer: two articles side by side ----------
  const plain = s => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

  // word-level diff: words present only on one side are marked
  function diffWords(a, b) {
    const A = a.split(/\s+/).filter(Boolean), B = b.split(/\s+/).filter(Boolean);
    const ka = A.map(plain), kb = B.map(plain);
    if (A.length * B.length > 160000) return [esc(a), esc(b)];
    const L = Array.from({length: A.length + 1}, () => new Uint16Array(B.length + 1));
    for (let i = A.length - 1; i >= 0; i--) for (let j = B.length - 1; j >= 0; j--)
      L[i][j] = ka[i] === kb[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const inA = new Array(A.length).fill(false), inB = new Array(B.length).fill(false);
    let i = 0, j = 0;
    while (i < A.length && j < B.length) {
      if (ka[i] === kb[j]) { inA[i] = inB[j] = true; i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) i++; else j++;
    }
    // punctuation-only tokens (bullets, dashes, emoji) are not differences
    const render = (W, keep, K) => W.map((w, k) => keep[k] || !K[k] ? esc(w) : `<mark class="diff">${esc(w)}</mark>`).join(" ");
    return [render(A, inA, ka), render(B, inB, kb)];
  }

  function matchCard(m, n) {
    const [ha, hb] = m.type === "heading" ? [esc(m.a), esc(m.b)] : diffWords(m.a, m.b);
    const same = plain(m.a) === plain(m.b);
    const label = m.type === "copied"
      ? (same ? "Copied, identical word for word" : `Copied, ${Math.round(100 * m.sim)}% identical`)
      : m.type === "similar" ? `Similar paragraph, same point in different words` : "Section titles on the same point";
    return `<div class="match ${m.type}"><div class="match-head"><span class="match-n">${n}</span>${label}
        ${!same && m.type !== "heading" ? `<span class="muted small">highlighted words appear on one side only</span>` : ""}</div>
      <div class="match-cols"><div>${ha}</div><div>${hb}</div></div></div>`;
  }

  function fullText(id, marks) {
    const blocks = (S.data.texts || {})[id];
    if (!blocks) return S.data.public_demo
      ? `<p class="muted small">The public demo shows only the passages above, not the full articles. ${artLinkOut(id)}</p>`
      : `<p class="muted small">Full text not available for this analysis.</p>`;
    return blocks.map(([k, t]) => {
      const p = plain(t), m = marks.find(x => x.keys.includes(p));
      const cls = m ? ` class="hl ${m.type}"` : "";
      const badge = m ? `<span class="match-n">${m.n}</span>` : "";
      if (k === "h") return `<h4${cls}>${badge}${esc(t)}</h4>`;
      if (k === "l") return `<ul${cls}>${badge}${t.split("\n").map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
      if (k === "t") return `<p class="muted small">${esc(t)}</p>`;
      return `<p${cls}>${badge}${esc(t)}</p>`;
    }).join("");
  }

  function openPair(A, B, info) {
    const matches = [
      ...info.copied.map(b => ({type: "copied", a: b.text, b: b.text_b || b.text, sim: b.similarity ?? 1})),
      ...info.headings.filter(h => !info.copied.some(c => plain(c.text) === plain(h.a))).map(h => ({type: "heading", a: h.a, b: h.b})),
      ...info.similar.filter(x => !info.copied.some(c => plain(c.text) === plain(x.a))).map(x => ({type: "similar", a: x.a, b: x.b})),
    ].map((m, k) => ({...m, n: k + 1}));
    const marksA = matches.map(m => ({n: m.n, type: m.type, keys: [plain(m.a)]}));
    const marksB = matches.map(m => ({n: m.n, type: m.type, keys: [plain(m.b)]}));
    const head = (art, d) => `<div><b>${artLink(art.id)}</b><div class="muted small">${art.words} words &middot; score ${scorePct(art) ?? "n/a"}${d && d.stage ? ` &middot; ${esc(d.stage)} stage, ${esc(d.intent || "")} intent` : ""}</div></div>`;
    openDrawer(`
      <div class="kicker">${esc(info.kicker)}</div>
      <h1>${esc(info.title)}</h1>
      <p class="sub">${info.lede}</p>
      ${info.verdict ? `<div class="fix"><b>${esc(info.verdict)}</b><div class="small">${esc(info.why)}</div></div>` : ""}
      <div class="match-cols names">${head(A, info.da)}${head(B, info.db)}</div>
      <h2>Passage by passage (${matches.length})</h2>
      <div class="legend-inline"><span><i style="background:var(--h0)"></i>Copied</span><span><i style="background:#f8e7c8"></i>Same point, different words</span><span><i style="background:var(--soft);border:1px solid var(--line-strong)"></i>Same section title</span></div>
      ${matches.length ? matches.map(m => matchCard(m, m.n)).join("") : `<p class="muted">No passage matches closely: the two articles overlap in topic rather than in wording.</p>`}
      ${(info.entities || []).length ? `<h2>Concepts both articles are about</h2><div class="tags">${info.entities.map(e => `<span class="pill">${esc(e)}</span>`).join("")}</div>` : ""}
      <h2>Both articles in full</h2>
      <p class="muted small">The numbers match the passages above.</p>
      <div class="match-cols full"><div class="fulltext">${fullText(A.id, marksA)}</div><div class="fulltext">${fullText(B.id, marksB)}</div></div>
      <p class="muted small">Passages that appear in 3 or more articles (standard calls to action, product boilerplate) are not counted as copied.</p>`, true);
  }

  function openCopied(i) {
    S.nextView = () => openCopied(i);
    const c = S.data.map.copied[i], A = byId(c.a), B = byId(c.b);
    const p = S.data.map.cannibalization.find(x => (x.a === c.a && x.b === c.b) || (x.a === c.b && x.b === c.a));
    const d = (p && p.details) || {}, flip = p && p.a !== c.a;
    const swap = xs => (xs || []).map(x => flip ? {a: x.b, b: x.a} : x);
    openPair(A, B, {kicker: "Copied text", title: "The same text in two articles",
      lede: `These passages appear in both articles <b>word for word</b> (spacing, punctuation and capitals ignored): duplicate content, not just a similar topic.`,
      verdict: `${c.words} words repeated, about ${Math.round(100 * c.share)}% of the shorter article`,
      why: "Rewrite the passage in one of the two articles for its own angle, or remove it and link to the other article instead.",
      copied: c.blocks, headings: swap(d.shared_headings), similar: swap(d.similar_paragraphs), entities: d.shared_entities,
      da: flip ? d.b : d.a, db: flip ? d.a : d.b});
  }

  function openCompare(i) {
    S.nextView = () => openCompare(i);
    const p = S.data.map.cannibalization[i], d = p.details || {};
    openPair(byId(p.a), byId(p.b), {kicker: "Two articles that compete",
      title: d.kind === "copied_text" ? "Same topic, and copied text" : "Same topic, different words",
      lede: d.kind === "copied_text" ? `They share <b>text copied word for word</b>, on top of covering the same topic.`
        : `They are <b>${similarWords(p.similarity)}</b> in topic, but no text is copied: search engines and AI answers may not know which one to show.`,
      verdict: d.suggestion ? `Suggestion: ${SUGGESTION[d.suggestion]}` : "", why: d.why || "",
      copied: (d.copied || {}).blocks || [], headings: d.shared_headings || [], similar: d.similar_paragraphs || [],
      entities: d.shared_entities, da: d.a, db: d.b});
  }
  // ---------- data: topics (heatmap + one topic as a solar system) ----------
  function openTopic(cid) {
    S.mapTopic = cid;
    renderTopics();
    show("topics");
    const t = $("#topic-detail"); if (t) setTimeout(() => t.scrollIntoView({behavior: "smooth"}), 30);
  }

  function renderTopics() {
    const m = S.data.map, el = $("#tab-topics");
    if (!m) { el.innerHTML = pageHead("Topics and links", "Topics and links", "This analysis did not group the articles into topics."); return; }
    const cols = scoredCriteria(), ts = realTopics();
    const loose = topics().filter(c => c.size === 1);
    const np = ts.filter(c => c.missing_pillar).length, copied = (m.copied || []).length;
    const reading = `The ${included().length} articles form ${ts.length} topics. ${cap(num(np))} of them have no pillar page, ${m.orphans.length} articles receive no link from any other article, and ${m.cannibalization.length} pairs cover the same ground${copied ? `, ${num(copied)} of them with copied passages` : ""}.`;
    const stat = (n, label, goto) => `<a href="#" class="stat" data-goto="${goto}"><b>${n}</b> ${label}</a>`;
    el.innerHTML = `
      ${pageHead("Topics and links", "How the articles fit together", esc(reading))}
      <div class="stats">${stat(m.suggestions.length, "internal links to add", "actions#fx-links")}${stat(m.cannibalization.length, "pairs that compete", "actions#fx-compete")}${stat(copied, "pairs with copied text", "actions#fx-copied")}${stat(m.orphans.length, "articles nobody links to", "actions#fx-orphans")}</div>
      <section class="card">
        <div class="card-head"><h2>${tip("Topics &times; criteria", "A topic is a group of articles about the same subject; its central article is the pillar page. Each cell is the share of the topic's articles that meet the criterion in full. Click a column title to sort, a topic to open it.")}</h2>
          <div class="hm-tools">${colPicker(cols)}${legend}</div></div>
        ${heatmap(cols.filter(c => !HM.hidden.has(c.id)))}
        ${heatNotes(cols)}
        ${loose.length ? `<p class="note">${loose.length} articles do not belong to any topic: ${loose.map(c => artLink(c.members[0])).join(", ")}</p>` : ""}
      </section>
      <section class="card" id="topic-detail" ${S.mapTopic == null ? "hidden" : ""}></section>`;
    bindLinks(el); bindHeatmap(el);
    if (S.mapTopic == null) return;
    const c = topics()[S.mapTopic], det = $("#topic-detail");
    const sugg = m.suggestions.filter(s => c.members.includes(s.source));
    det.innerHTML = `<div class="card-head"><h2>${esc(c.name || c.label)}</h2><a href="#" id="topic-close" class="small">Close</a></div>
      <div class="map-wrap"><div id="map-canvas"></div><aside id="map-side">
        ${c.description ? `<p class="small" style="margin-top:0;color:var(--body)">${esc(c.description.replace(/\bcluster\b/gi, "topic"))}</p>` : ""}
        <div class="legend-solar small">
          <div><i class="sun"></i>Pillar page, at the centre</div><div><i class="planet"></i>Cluster article; closer = closer to the pillar's subject</div>
          <div><i class="ln solid"></i>Existing link</div><div><i class="ln dashed"></i>Link to add</div><div><i class="ln red"></i>Articles that compete</div>
        </div>
        <p class="small"><b>Pillar:</b> ${c.pillar ? artLink(c.pillar) : "none"}${c.pillar && !c.declared ? ` <span class="muted">(chosen by the tool)</span>` : ""}</p>
        ${c.missing_pillar ? `<p class="warn">${esc(c.missing_pillar_reason || "No strong pillar")}. Consider writing a broad guide for this topic.</p>` : ""}
        <h3 style="margin-top:18px">Articles</h3>
        <div class="list">${c.members.map(id => `<div class="item small">${artLink(id)} <span class="muted">${scorePct(byId(id)) ?? "n/a"}</span></div>`).join("")}</div>
        ${sugg.length ? `<h3 style="margin-top:18px">Links to add (${sugg.length})</h3><div class="list">${sugg.map(s => `<div class="item small">${esc(byId(s.source).title)} &rarr; ${artLink(s.target)}</div>`).join("")}</div>` : ""}
      </aside></div>`;
    AnswerMapGraph.solar($("#map-canvas"), m, S.mapTopic, {esc, score: id => scorePct(byId(id)), title: id => byId(id).title, onArticle: openArticle});
    $("#topic-close").addEventListener("click", e => { e.preventDefault(); S.mapTopic = null; renderTopics(); });
    bindLinks(det);
  }

  // ---------- data: fix list ----------
  function renderFixes() {
    const m = S.data.map;
    if (!m) { $("#tab-actions").innerHTML = pageHead("Action plan", "Action plan", "This analysis did not group the articles into topics, so there is no action plan."); return; }
    const groups = {};
    m.suggestions.forEach(s => (groups[s.source] = groups[s.source] || []).push(s));
    const ordered = Object.entries(groups).sort((a, b) => b[1].length - a[1].length);
    const typeLabel = {cluster_to_pillar: "its pillar page", pillar_to_cluster: "a cluster article", cluster_to_cluster: "a related article"};
    const noPillar = realTopics().filter(c => c.missing_pillar);
    const copied = m.copied || [];
    const srcMap = S.data.sources || {};
    const noSources = included().filter(a => a.checks && a.checks.external_sources && a.checks.external_sources.score === 0);
    const withSugg = Object.keys(srcMap).filter(id => byId(id));
    const sections = [["fx-copied", "Copied text", copied.length, "high"], ["fx-compete", "Articles that compete", m.cannibalization.length, "high"], ["fx-pillar", "Topics without a pillar", noPillar.length, "medium"],
                      ["fx-links", "Internal links to add", m.suggestions.length, "medium"], ["fx-sources", "External sources", noSources.length, "medium"],
                      ["fx-orphans", "Articles nobody links to", m.orphans.length, "low"]];
    const total = copied.length + m.cannibalization.length + noPillar.length + noSources.length + m.suggestions.length + m.orphans.length;
    const PRI = {high: "High priority", medium: "Medium priority", low: "Low priority"};
    const head = (id, title) => { const s = sections.find(x => x[0] === id); return `<div class="card-head"><h2>${title}</h2><span class="pri ${s[3]}">${PRI[s[3]]}</span></div>`; };
    $("#tab-actions").innerHTML = `
      ${pageHead("Action plan", "What to change, in order", esc(`${total} changes across the blog, grouped by type and ordered by priority. Copied text and competing articles come first because they affect how Google treats whole pages; links and sources can be added article by article.`))}
      <div class="with-side">
        <nav class="side-nav" aria-label="Action plan sections">${sections.map(([id, label, n, p]) => `<a href="#${id}"><span class="dot ${p}"></span>${label}<span>${n}</span></a>`).join("")}</nav>
        <div>
          <section class="card" id="fx-copied">${head("fx-copied", `Copied text (${copied.length})`)}
          <p class="muted">The same passage published twice, word for word. Standard text repeated in many articles on purpose is not counted.</p>
          ${copied.length ? `<table><thead><tr><th>Article A</th><th>Article B</th><th>Repeated</th><th></th></tr></thead><tbody>
            ${copied.map((c, i) => `<tr data-copied="${i}"><td>${esc(c.a_title)}</td><td>${esc(c.b_title)}</td>
              <td class="small"><b>${c.words} words</b> <span class="muted">(${c.blocks.length} passages)</span></td><td class="small"><a href="#">See the text</a></td></tr>`).join("")}</tbody></table>`
            : `<p>No copied text found.</p>`}</section>
          <section class="card" id="fx-compete">${head("fx-compete", `Articles that compete (${m.cannibalization.length})`)}
          <p class="muted">So similar in topic that they may compete for the same searches. Open a pair to see where they overlap.</p>
          <table><thead><tr><th>Article A</th><th>Article B</th><th>Problem</th><th>Suggestion</th><th></th></tr></thead><tbody>
            ${m.cannibalization.map((p, i) => `<tr data-pair="${i}"><td>${esc(p.a_title)}</td><td>${esc(p.b_title)}</td>
              <td class="small">${pairKind(p)}</td><td>${p.details ? `<span class="pill sug-${p.details.suggestion}">${SUGGESTION[p.details.suggestion]}</span>` : ""}</td>
              <td class="small"><a href="#">Compare</a></td></tr>`).join("")}</tbody></table></section>
          <section class="card" id="fx-pillar">${head("fx-pillar", `Topics without a pillar page (${noPillar.length})`)}
          <p class="muted">Topics with several articles but no broad guide that ties them together: each is a content gap.</p>
          <div class="list rule">${noPillar.map(c => `<div class="item"><a href="#" data-topic-open="${c.id}"><b>${esc(c.name || c.label)}</b></a> <span class="muted small">${c.size} articles. ${esc(c.missing_pillar_reason)}</span></div>`).join("")}</div></section>
          <section class="card" id="fx-links">${head("fx-links", `Internal links to add (${m.suggestions.length})`)}
          <p class="muted">Links that do not exist yet: between each cluster article and its pillar page, and between articles of the same topic that are very close in subject. At most 3 new links per article; topics without a real pillar get no pillar links until one is written.</p>
          <div class="list rule">${ordered.map(([src, items]) => `<div class="item"><b>${artLink(src)}</b><div class="small">${items.map(s => `&rarr; ${artLink(s.target)} <span class="muted">(${typeLabel[s.type]})</span>`).join("<br>")}</div></div>`).join("")}</div></section>
          <section class="card" id="fx-sources">${head("fx-sources", `External sources (${noSources.length} articles without any)`)}
          <p class="muted">Linking claims to studies, standards, public bodies or trade media makes them verifiable, for readers and for AI answers. Links to social networks and competitors are not counted.</p>
          ${withSugg.length ? `<h3 style="margin-top:20px">Sources Google's AI answers already cite</h3>
            <p class="muted small">Real pages from the AI answers on the topics checked on Google, official bodies and media only. A starting point to check by hand, not a list to copy.</p>
            <div class="list rule">${withSugg.map(id => `<div class="item"><b>${artLink(id)}</b>${sourceList(srcMap[id])}</div>`).join("")}</div>` : ""}
          ${noSources.length ? `<h3 style="margin-top:20px">Articles with no external source</h3>
            <div class="list rule">${noSources.slice(0, 200).map(a => `<div class="item small">${artLink(a.id)}</div>`).join("")}</div>` : ""}</section>
          <section class="card" id="fx-orphans">${head("fx-orphans", `Articles nobody links to (${m.orphans.length})`)}
          <p class="muted">No other article of the blog links to these: readers and search engines find them less easily.</p>
          <div class="list rule">${m.orphans.map(id => `<div class="item">${artLink(id)}</div>`).join("")}</div></section>
        </div>
      </div>`;
    bindLinks($("#tab-actions"));
    document.querySelectorAll("#tab-actions tr[data-pair]").forEach(tr => tr.addEventListener("click", () => openCompare(+tr.dataset.pair)));
    document.querySelectorAll("#tab-actions tr[data-copied]").forEach(tr => tr.addEventListener("click", () => openCopied(+tr.dataset.copied)));
  }

  // ---------- data: AI visibility ----------
  const LABEL_COLOR = {Brand: "#16181d", Competitor: "#c2410c", Official: "#1f7a4d", Commercial: "#a1a19b",
                       Media: "#5b6b8c", Creator: "#b7791f", UGC: "#8c6b5b"};

  function renderAI() {
    const audits = S.data.audits || {};
    const tAudits = topicAudits();
    const brand = audits.brand;
    if (!tAudits.length && !brand) {
      $("#tab-visibility").innerHTML = pageHead("AI search visibility", "Google's AI answers",
        "This analysis did not query Google. Select \"Google AI answers\" or \"Brand name check\" in a new analysis to see which sources the AI Overviews cite.");
      return;
    }
    const sections = [];
    if (tAudits.length) sections.push(["sov", "Share of voice"]);
    if (brand) sections.push(["ai-brand", "Brand name"]);
    tAudits.forEach(a => sections.push(["ai-t" + a.topic.id, a.topic.name]));
    const bname = brandName() || "the brand";
    const readParts = tAudits.map(a => `On ${a.topic.name}, ${a.summary.with_ai_overview} of ${a.summary.queries} searches show an AI Overview and ${a.summary.brand_cited} of them cite ${bname}.`);
    if (brand && brand.baseline[0]) readParts.push(`For the bare name "${brand.baseline[0].query}", ${pc(brand.baseline[0].brand_share)}% of the results concern the company.`);
    let h = `${pageHead("AI search visibility", "What Google's AI answers show", esc(readParts.join(" ") + " Results are a snapshot: AI Overviews change from day to day and with small changes in wording."))}
      <div class="with-side"><nav class="side-nav" aria-label="AI search visibility sections">${sections.map(([id, l]) => `<a href="#${id}">${esc(l)}</a>`).join("")}</nav><div>
      ${sovCard()}`;
    if (brand) {
      const base = brand.baseline[0], best = brand.qualifier_ranking[0];
      const vc = Object.entries(brand.visibility_competitors);
      h += `<section class="card" id="ai-brand"><div class="card-head"><h2>Brand name check</h2></div>
        <p>${base ? `Searching <b>"${esc(base.query)}"</b> alone: <b style="color:${(base.brand_share || 0) < .5 ? "var(--bad)" : "var(--good)"}">${Math.round(100 * (base.brand_share || 0))}%</b> of the results are about the brand.` : ""}
          ${vc.length ? ` Other meanings of the name: ${vc.map(([mm]) => `<span class="pill">${esc(cap(mm))}</span>`).join(" ")}.` : ""}
          ${best ? ` With <b>"${esc(best.query)}"</b>, ${Math.round(100 * (best.brand_share || 0))}% of the results concern the brand.` : ""}</p>
        <table><thead><tr><th>Search</th><th>Results about the brand</th><th>Google's AI answer</th><th>What else the name means</th></tr></thead><tbody>
        ${brand.rows.map(r => `<tr style="cursor:default"><td><b>${esc(r.query)}</b></td>
          <td><span class="score"><span class="track"><span style="width:${100 * (r.brand_share || 0)}%;background:${(r.brand_share || 0) >= .8 ? "var(--good)" : (r.brand_share || 0) >= .4 ? "var(--mid)" : "var(--bad)"}"></span></span>${Math.round(100 * (r.brand_share || 0))}%</span></td>
          <td class="small">${!r.aio_present ? "none" : r.aio_relation === "main_topic" ? `<span class="ok">about the brand</span>` : r.aio_relation === "mentioned" ? `about ${esc(r.aio_meaning)}; brand only mentioned` : r.aio_relation === "absent" ? `<span style="color:var(--bad)">about ${esc(r.aio_meaning)}</span>` : "shown, text not available"}</td>
          <td class="small">${Object.keys(r.other_meanings).map(esc).join(", ") || "none"}</td></tr>`).join("")}
        </tbody></table></section>`;
    }
    for (const a of tAudits) {
      const s = a.summary, comps = Object.entries(s.competitors_cited).sort((x, y) => y[1] - x[1]);
      const fig = (v, l, hot) => `<div><div class="mv"${hot ? ` style="color:var(--hot)"` : ""}>${v}</div><div class="ml">${l}</div></div>`;
      h += `<section class="card" id="ai-t${a.topic.id}"><div class="card-head"><h2>${esc(a.topic.name)}</h2><span class="muted">Google ${esc((a.market || {}).gl || "")}/${esc((a.market || {}).hl || "")}, ${s.queries} searches</span></div>
        <div class="minis">
          ${fig(`${s.with_ai_overview} of ${s.queries}`, "searches show an AI Overview")}
          ${fig(`${s.brand_cited} of ${s.with_ai_overview}`, `AI Overviews cite ${esc(bname)}`, s.brand_cited / Math.max(1, s.with_ai_overview) < .5)}
          ${fig(`${s.brand_in_top10} of ${s.queries}`, tip(`searches with ${esc(bname)} in the top 10`, "Classic organic results, below the AI Overview"))}
          ${fig(comps.slice(0, 2).map(([k, n]) => `${esc(k)} ${n}`).join(", ") || "none", "competitors cited most")}
        </div>
        ${s.suggested_competitors.length ? `<p class="note">Vendors of similar products cited but not in the competitor list: ${s.suggested_competitors.map(c => esc(c.company)).join(", ")} ${AI_TAG}</p>` : ""}
        <h3>Searches</h3>
        <table class="plain"><thead><tr><th>Search</th><th>${esc(bname)} in the AI Overview</th><th>${esc(bname)} in top 10</th><th>Competitors cited</th></tr></thead><tbody>
        ${a.results.map(r => `<tr style="cursor:default"><td>${esc(r.query)}${r.kind === "variant" ? ` <span class="muted small">(rephrased)</span>` : ""}</td>
          <td>${!r.aio_present ? `<span class="muted small">no AI Overview</span>` : r.brand_cited ? `<span class="ok">cited</span> <span class="muted small">source ${r.brand_ref_rank}</span>` : r.brand_named_in_text ? "named, not cited" : `<span style="color:var(--bad)">not cited</span>`}</td>
          <td>${r.brand_organic_position ? "#" + r.brand_organic_position : `<span class="muted">no</span>`}</td>
          <td class="small">${r.competitors_cited.map(esc).join(", ") || `<span class="muted">none</span>`}</td></tr>`).join("")}
        </tbody></table>
        <h3>Points the AI Overviews cover and the articles do not</h3>
        <div class="list">${Object.entries(a.coverage).map(([aid, c]) => {
          const miss = c.subtopics.filter(x => x.status !== "covered");
          return `<div class="item">${artLink(aid)} <span class="muted small">covers ${Math.round(100 * c.share)}% of the points</span> ${AI_TAG}
            ${miss.length ? `<ul class="small" style="margin:6px 0 0">${miss.map(x => `<li><b>${x.status === "missing" ? "Missing" : "Partial"}:</b> ${esc(x.subtopic)}${x.note ? ` <span class="muted">${esc(x.note)}</span>` : ""}</li>`).join("")}</ul>` : ""}</div>`;
        }).join("")}</div>
        ${a.stability.length ? `<h3>${tip("Stability", "The same question asked with different words. A low overlap means single results should be read with care.")}</h3><div class="list">${a.stability.map(x =>
          `<div class="item small">"${esc(x.query)}" and "${esc(x.variant)}": ${x.source_overlap != null ? Math.round(100 * x.source_overlap) + "% of the sources in common" : "n/a"}</div>`).join("")}</div>` : ""}
      </section>`;
    }
    $("#tab-visibility").innerHTML = h + `</div></div>`;
    bindLinks($("#tab-visibility"));
  }

  // ---------- data: method ----------
  function renderMethod() {
    $("#tab-method").innerHTML = `
      ${pageHead("Method", "How AnswerMap reaches its conclusions", "Each number comes either from code, from data collected on Google, or from an AI model. AI estimates are marked as such. The tool suggests; the editor decides.")}
      <section class="card" id="weights-card">
        <div class="card-head"><h2>Weights in this analysis</h2>${Object.keys(settings().weights || {}).length ? `<span class="pill">Custom</span>` : `<span class="muted">Standard</span>`}</div>
        <p class="small" style="margin:0 0 6px;color:var(--body)">The content score of an article is the share of points it gets, each criterion counting with its weight. A criterion set to Off is left out of the score and of the findings.${S.live ? " Change the weights and apply them: scores are recalculated, nothing is downloaded again." : ""}</p>
        ${S.live ? `${weightsGrid(S.data.criteria, Object.fromEntries(S.data.criteria.map(c => [c.id, c.weight])))}
          <p style="margin:14px 0 0"><button class="btn secondary" id="w-apply" type="button">Apply weights</button> <button class="linkbtn" id="w-reset" type="button">Back to standard</button> <span class="muted" id="w-msg"></span></p>`
        : `<div class="weights">${S.data.criteria.map(c => `<label><span class="${c.weight === 0 ? "off" : ""}">${esc(c.name)}</span><span class="muted">${(WEIGHT_OPTS.find(w => w[0] === c.weight) || [0, c.weight])[1]}</span></label>`).join("")}</div>`}
      </section>
      <section class="card">
      <div class="list rule">
        <div class="item"><b>1. Read the blog</b><div class="small">Articles are found from the sitemap and the blog index, fetched politely (robots.txt respected), and stripped of menus and widgets. Other languages, news posts and very short pages are set aside.</div></div>
        <div class="item"><b>2. Automatic checks</b><div class="small">What code can verify exactly: headings, FAQ, tables, statistics and their sources, internal links, links to external sources, structured data.</div></div>
        <div class="item"><b>3. Reading by AI</b><div class="small">An AI model scores what needs reading comprehension (neutrality, definitions, answer-first writing) and must quote the article. Quotes are checked against the text; invented ones are flagged.</div></div>
        <div class="item"><b>4. Topics</b><div class="small">A small language model running on this computer measures how similar articles are. Similar articles form a topic; the broadest, most central one is the pillar candidate. Very similar pairs are flagged as competing, and passages copied word for word are flagged separately.</div></div>
        <div class="item"><b>5. Google AI answers</b><div class="small">Google is searched (through a search API) for each article's target questions. Every source the AI answer cites is labelled, competitors are counted, and the answer is compared with the article.</div></div>
        <div class="item"><b>6. Levels and evidence</b><div class="small">Each criterion is <b>Missing</b>, <b>Partial</b> or <b>Good</b>: three clearly described levels give repeatable judgements. Each criterion also says where it comes from: established practice, an external study, or a hypothesis still to be tested.</div></div>
      </div></section>
      <section class="card"><div class="card-head"><h2>Criteria</h2></div>
      <table class="plain"><thead><tr><th>Criterion</th><th>Scored by</th><th>Evidence</th><th>Missing / Partial / Good</th></tr></thead><tbody>
      ${S.data.criteria.map(c => `<tr style="cursor:default"><td><b>${esc(c.name)}</b><div class="muted small">${esc(c.source)}</div></td>
        <td class="small">${{code: "code", llm: "AI", "code+llm": "code, checked by AI"}[c.method]}${(c.needs || []).length ? `<div class="muted">needs ${esc(c.needs.join(", "))}</div>` : ""}</td>
        <td><span class="ev ${c.evidence_level}">${EV_LABEL[c.evidence_level]}</span></td>
        <td class="small">${[0, 1, 2].map(k => `<div><span class="lvl l${k}"></span><b>${LEVEL[k]}:</b> ${esc((c.scale || {})[k] || "")}</div>`).join("")}</td></tr>`).join("")}
      </tbody></table></section>`;
    if (!S.live) return;
    const card = $("#weights-card");
    bindWeights(card);
    const apply = async weights => {
      $("#w-msg").textContent = "Recalculating...";
      await api(`/api/run/${S.runId}/weights`, {weights});
      const keep = S.page;
      S.data = await api(`/api/run/${S.runId}`);
      renderAll(); show(keep);
    };
    $("#w-apply").addEventListener("click", () => {
      // only weights that differ from the default are stored
      const w = readWeights(card), d = Object.fromEntries(S.data.criteria.map(c => [c.id, c.default_weight]));
      apply(Object.fromEntries(Object.entries(w).filter(([k, v]) => v !== d[k])));
    });
    $("#w-reset").addEventListener("click", () => apply({}));
  }

  // ---------- new analysis (live) ----------
  const MARKETS = [["us", "en", "United States, English"], ["gb", "en", "United Kingdom, English"], ["dk", "da", "Denmark, Danish"],
                   ["dk", "en", "Denmark, English"], ["de", "de", "Germany, German"], ["it", "it", "Italy, Italian"],
                   ["fr", "fr", "France, French"], ["se", "sv", "Sweden, Swedish"]];

  function renderAnalyze() {
    const st = S.status, b = st.brand || {}, gem = st.has_gemini_key, serp = st.has_serp_key;
    const mk = MARKETS.findIndex(m => m[0] === (b.gl || "us") && m[1] === (b.hl || "en"));
    const site = (b.domains || [])[0] ? `https://www.${b.domains[0]}/blog` : "";
    const mod = (name, title, text, cost, {checked = true, disabled = false, extra = "", why = ""} = {}) =>
      `<label class="mod${disabled ? " off" : ""}"><input type="checkbox" name="${name}" ${checked && !disabled ? "checked" : ""} ${disabled ? "disabled" : ""}>
        <div><b>${title}</b><p>${text}${why ? ` <span class="warn">${why}</span>` : ""}</p>${extra}</div><div class="c">${cost}</div></label>`;
    $("#tab-analyze").innerHTML = `
      ${pageHead("New analysis", "Analyse a blog", "Choose where the articles are and which parts to run. Each part adds time; the estimate at the bottom updates as you choose.")}
      <section class="card">
      <form id="an-form">
        <h2>1. What to read</h2>
        <div class="seg" role="group" aria-label="Source"><button type="button" class="on" data-src="site">Website</button><button type="button" data-src="folder">Folder on this computer</button></div>
        <div class="fields">
          <label class="f src-site">Blog address<input name="site" value="${esc(site)}" placeholder="https://www.example.com/blog"><small>The address of the blog index page</small></label>
          <label class="f src-folder" hidden>Folder<input name="folder" placeholder="C:\\Users\\me\\OneDrive\\Blog articles"><small>Word, Markdown or HTML files. A subfolder is a topic; "pillar" in a file name marks the pillar page.</small></label>
          <label class="f">Brand name<input name="brand" value="${esc(b.name || "")}"><small>As people type it in Google</small></label>
          <label class="f">Market<select name="market">${MARKETS.map((m, i) => `<option value="${i}" ${i === (mk < 0 ? 0 : mk) ? "selected" : ""}>${m[2]}</option>`).join("")}</select><small>Which Google to ask, and the language of the articles</small></label>
          <label class="f">Known competitors (optional)<input name="competitors" value="${esc((b.competitors || []).join(", "))}"><small>Separated by commas. Others are found in the results.</small></label>
          <label class="f src-site">Published since (optional)<input name="since" type="date"><small>Older articles are skipped. The date is read from each page; articles without one are kept.</small></label>
          <label class="f src-site">Maximum number of articles<input name="limit" type="number" min="1" placeholder="All"><small>The most recently updated articles are kept first</small></label>
          <label class="f">Name for this analysis<input name="label" placeholder="Optional"><small>Shown in Past analyses</small></label>
        </div>

        <h2>2. What to analyse</h2>
        ${mod("structure", "Article structure", "Takeaways, question headings, FAQ, tables, statistics, links. Checked by code, always included.", "<strong>About 2 s per article</strong>free", {disabled: false})}
        ${mod("judge", "Reading by AI", "Is the title specific, is the answer up front, are claims sourced, is the tone neutral. The AI must quote the article for every judgement.", "<strong>About 12 s per article</strong>free, Gemini", {disabled: !gem, why: gem ? "" : "Add a Gemini key in Settings first."})}
        ${mod("map", "Topics and pillar pages", "Groups the articles into topics, picks the pillar page, finds missing links, overlaps and copied text.", "<strong>About 1 min</strong>free, on this computer")}
        ${mod("ai", "Google AI answers", "Asks Google the questions each topic should answer and records who the AI Overview cites: you, competitors, media.",
              "<strong>About 3 min per topic</strong>up to 14 searches per topic",
              {checked: false, disabled: !(gem && serp), why: !serp ? "Add a SerpApi key in Settings first." : !gem ? "Needs the Gemini key too." : "",
               extra: `<div class="sub-opt">Check the <select name="ai_topics">${[1, 2, 3].map(n => `<option value="${n}">${n}</option>`).join("")}</select> largest topics</div>`})}
        ${mod("brand_check", "Brand name check", "Does the bare name lead to you, or to something else with the same name? Finds the words that make it unambiguous.",
              `<strong>Under 1 min</strong>up to ${b.brand_searches || 3} searches`, {checked: false, disabled: !(gem && serp), why: !serp ? "Add a SerpApi key in Settings first." : ""})}
        ${mod("gsc", "Search Console queries", "Matches your real Google queries to the articles and shows the queries with no article. Needs a CSV export.", "<strong>Coming soon</strong>", {disabled: true})}

        <h2>3. How to score</h2>
        <div class="seg mode-seg" role="group" aria-label="Scoring"><button type="button" class="on" data-mode="standard">Standard</button><button type="button" data-mode="advanced">Advanced</button></div>
        <p class="small muted" id="mode-help">Every criterion with its default weight, as described in Method.</p>
        <div id="weights-box" hidden>${weightsGrid(st.criteria || [], {})}</div>

        <section class="estimate" aria-label="Estimate and start">
          <div class="nums">
            <div><div class="big" id="est-time">n/a</div><div class="small" id="est-time-l">estimated time</div></div>
            <div><div class="big" id="est-search">0</div><div class="small" id="est-search-l">searches</div></div>
            <div><div class="big">0 &euro;</div><div class="small">cost</div></div>
          </div>
          <button class="btn" type="submit">Start analysis</button>
        </section>
      </form></section>
      <section class="card" id="an-progress" hidden><div class="card-head"><h2>Progress</h2></div><pre class="log" id="an-log"></pre></section>`;
    let src = "site";
    const form = $("#an-form");
    document.querySelectorAll(".seg [data-src]").forEach(btn => btn.addEventListener("click", () => {
      src = btn.dataset.src;
      document.querySelectorAll(".seg [data-src]").forEach(x => x.classList.toggle("on", x === btn));
      document.querySelectorAll(".src-site").forEach(e => e.hidden = src !== "site");
      document.querySelectorAll(".src-folder").forEach(e => e.hidden = src !== "folder");
      estimate();
    }));
    form.structure.checked = true; form.structure.disabled = true;
    let advanced = false;
    bindWeights(form);
    form.querySelectorAll("[data-mode]").forEach(btn => btn.addEventListener("click", () => {
      advanced = btn.dataset.mode === "advanced";
      form.querySelectorAll("[data-mode]").forEach(x => x.classList.toggle("on", x === btn));
      $("#weights-box").hidden = !advanced;
      $("#mode-help").textContent = advanced
        ? "Give each criterion the weight it has for this company. Off leaves it out of the score, for example FAQs if the company does not use them."
        : "Every criterion with its default weight, as described in Method.";
    }));
    form.ai.addEventListener("change", () => { if (form.ai.checked) form.map.checked = true; });
    form.map.addEventListener("change", () => { if (!form.map.checked) form.ai.checked = false; });
    form.addEventListener("input", estimate); form.addEventListener("change", estimate);
    function estimate() {
      const n = +form.limit.value || 60, known = !!+form.limit.value || src === "folder";
      let s = (src === "site" ? 2 : 0.2) * n + 5, q = 0;
      if (form.judge.checked) s += 12 * n;
      if (form.map.checked) s += 60;
      if (form.ai.checked) { s += 180 * +form.ai_topics.value; q += 14 * +form.ai_topics.value; }
      if (form.brand_check.checked) { s += 40; q += b.brand_searches || 3; }
      const min = Math.max(1, Math.round(s / 60));
      $("#est-time").textContent = `~${min} min`;
      $("#est-time-l").textContent = known ? "estimated time" : "estimated time, for about 60 articles";
      const left = S.searchesLeft;
      $("#est-search").innerHTML = left != null ? `${q}<small> of ${left}</small>` : String(q);
      $("#est-search-l").textContent = left != null ? "searches, of those left this month" : "searches at most (cached ones are free)";
    }
    S.estimate = estimate; estimate();
    form.addEventListener("submit", async e => {
      e.preventDefault();
      const fd = new FormData(form), m = MARKETS[+fd.get("market")];
      const body = {lang: m[1], gl: m[0], hl: m[1], label: fd.get("label"), brand: fd.get("brand"), competitors: fd.get("competitors"),
                    judge: form.judge.checked, map: form.map.checked, ai_topics: form.ai.checked ? +fd.get("ai_topics") : 0,
                    brand_check: form.brand_check.checked,
                    weights: advanced ? Object.fromEntries(Object.entries(readWeights(form)).filter(([k, v]) => v !== ((st.criteria || []).find(c => c.id === k) || {}).default_weight)) : {}};
      if (src === "site") { body.site = fd.get("site"); body.limit = fd.get("limit"); body.since = fd.get("since"); } else body.folder = fd.get("folder");
      const r = await api("/api/analyze", body);
      if (r.error) { alert(r.error); return; }
      form.querySelector("button[type=submit]").disabled = true;
      $("#an-progress").hidden = false;
      $("#an-progress").scrollIntoView({behavior: "smooth"});
      poll();
    });
    if (st.job && st.job.state === "running") { $("#an-progress").hidden = false; poll(); }
  }
  async function refreshSearches() {
    if (!S.live || !S.status.has_serp_key) return;
    try { S.searchesLeft = (await api("/api/searches")).searches_left; } catch (e) { S.searchesLeft = null; }
    if (S.estimate) S.estimate();
  }
  async function poll() {
    const job = await api("/api/job");
    const log = $("#an-log");
    log.textContent = job.log.join("\n"); log.scrollTop = log.scrollHeight;
    if (job.state === "running") { setTimeout(poll, 1500); return; }
    S.status = await api("/api/status");
    fillRunPicker();
    const btn = $("#an-form button[type=submit]"); if (btn) btn.disabled = false;
    if (job.state === "done" && job.run_id) await loadRun(job.run_id);
  }

  // ---------- settings (live) ----------
  function renderSettings() {
    const st = S.status;
    const keyField = (name, label, has, help) => `<div class="field"><label for="k-${name}">${label}</label>
      <input id="k-${name}" type="password" name="${name}" placeholder="${has ? "A key is saved. Paste a new one to replace it." : "Paste your key"}" autocomplete="off">
      <div class="help">${help} ${has ? `<span class="ok">Key saved</span>` : ""}</div></div>`;
    $("#tab-settings").innerHTML = `
      ${pageHead("Settings", "Keys and criteria", "Keys stay on this computer, in the .env file of the project, and are never shown again.")}
      <section class="card">
      <form id="set-form">
        ${keyField("gemini_api_key", "Gemini API key", st.has_gemini_key, "Free key from Google AI Studio (aistudio.google.com). Used for the reading by AI.")}
        ${keyField("serpapi_api_key", "SerpApi key", st.has_serp_key, "Free plan at serpapi.com (250 searches a month). Used to ask Google.")}
        <button class="btn" type="submit">Save</button> <span id="set-msg" class="muted"></span>
      </form></section>
      <section class="card"><div class="card-head"><h2>Scoring criteria</h2></div>
      <p style="margin:0">Criteria, levels and weights live in <code>principles.yaml</code>; brand, competitors and market defaults live in <code>brand.yaml</code>. Edit them and run a new analysis: no code changes needed.</p></section>`;
    $("#set-form").addEventListener("submit", async e => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {gemini_api_key: fd.get("gemini_api_key"), serpapi_api_key: fd.get("serpapi_api_key")};
      if (!body.gemini_api_key && !body.serpapi_api_key) return;
      await api("/api/settings", body);
      S.status = await api("/api/status");
      renderSettings(); renderAnalyze();
      $("#set-msg").textContent = "Saved.";
    });
  }

  boot();
})();
