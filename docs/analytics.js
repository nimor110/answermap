/* Visit statistics for the public demo only. build-demo adds this script to the page when it is
   given an --analytics id; the local app never loads it. Nothing is requested from Google and no
   cookie is set until the visitor accepts. */
(() => {
  const ID = document.currentScript.dataset.id, KEY = "am-consent";
  const read = () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } };
  const save = v => { try { localStorage.setItem(KEY, v); } catch (e) { /* private mode: ask again next time */ } };
  let on = false, section = "overview";
  // links such as /answermap/?ref=example say where the visit came from: a company or a document,
  // never a person. Reported as the campaign name, so it shows in the standard acquisition reports.
  const ref = ((new URLSearchParams(location.search).get("ref") || "").toLowerCase().match(/^[a-z0-9-]{1,40}$/) || [])[0];

  function gtag() { window.dataLayer.push(arguments); }
  const report = () => gtag("event", "section_view", {section});

  function start() {
    if (on) return;
    on = true;
    window.dataLayer = window.dataLayer || [];
    gtag("consent", "default", {analytics_storage: "granted", ad_storage: "denied", ad_user_data: "denied", ad_personalization: "denied"});
    if (ref) gtag("set", {campaign_source: "shared-link", campaign_medium: "referral", campaign_name: ref});
    gtag("js", new Date());
    const s = document.createElement("script");
    s.async = true;
    s.src = "https://www.googletagmanager.com/gtm.js?id=" + encodeURIComponent(ID);
    document.head.appendChild(s);
    report();
  }

  // the demo is a single page: each section opened is reported as an event
  window.addEventListener("am:section", e => { section = e.detail; if (on) report(); });

  function ask() {
    if (document.getElementById("consent")) return;
    const box = document.createElement("div");
    box.id = "consent"; box.className = "consent";
    box.setAttribute("role", "region"); box.setAttribute("aria-label", "Cookie choice");
    box.innerHTML = `<p>May this demo use Google Analytics cookies to count visits, see which link they came from and which sections are opened? It works the same either way. <a href="https://policies.google.com/technologies/partner-sites" target="_blank" rel="noopener">How Google uses the data</a></p>
      <div><button type="button" data-v="no">Decline</button><button type="button" data-v="yes">Accept</button></div>`;
    box.addEventListener("click", e => {
      const v = e.target.dataset && e.target.dataset.v;
      if (!v) return;
      save(v); box.remove();
      if (v === "yes") start();
      else if (on) {                                  // consent withdrawn: remove the cookies and stop
        document.cookie.split(";").map(c => c.split("=")[0].trim()).filter(n => n.startsWith("_ga")).forEach(n => {
          for (const d of ["", "; domain=" + location.hostname, "; domain=." + location.hostname])
            document.cookie = `${n}=; path=/; max-age=0${d}`;
        });
        location.reload();
      }
    });
    document.body.appendChild(box);
  }

  const again = document.createElement("button");
  again.type = "button"; again.className = "cookie-link"; again.textContent = "Cookie settings";
  again.addEventListener("click", ask);
  document.querySelector(".nav-foot").appendChild(again);

  const v = read();
  if (v === "yes") start(); else if (v !== "no") ask();
})();
