/* Read-only four-model review tab. Does not import, modify or publish user picks. */
(function () {
  "use strict";
  const nav = document.querySelector("nav");
  const main = document.querySelector("main");
  if (!nav || !main) return;
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Four Models";
  button.dataset.tab = "four-model-review";
  const section = document.createElement("section");
  section.id = "four-model-review";
  section.hidden = true;
  section.innerHTML = '<h2>Four-model Wednesday report</h2>' +
    '<div class="note">REVIEW ONLY · NOT OFFICIAL · NO BET. A and B use different weights for recent games. C and C-QB are variants of the same baseline rule unless a sourced adjustment applies. Existing pool picks and frozen records are unchanged.</div>' +
    '<div class="card"><div class="row"><h3>A / B / C / C-QB</h3><button type="button" id="refreshFourModelReview">Refresh</button></div>' +
    '<p id="fourModelReviewStatus" role="status">No verified report loaded.</p>' +
    '<div id="fourModelReviewContent"></div></div>';
  nav.appendChild(button);
  main.appendChild(section);
  const status = section.querySelector("#fourModelReviewStatus");
  const content = section.querySelector("#fourModelReviewContent");
  const models = ["A", "B", "C", "C-QB"];
  const show = value => value === undefined || value === null || value === "" ? "NOT AVAILABLE" : String(value);
  const textNode = (tag, value) => {
    const node = document.createElement(tag);
    node.textContent = show(value);
    return node;
  };
  const next = document.createElement("button");
  next.id = "fe-next";
  next.type = "button";
  next.setAttribute("aria-controls", section.id);
  const hint = textNode("span", "Check delivery →");
  next.append("Next Step", hint);
  document.body.appendChild(next);
  let verified = false;
  let busy = false;
  function wednesday(value) {
    const parts = new Intl.DateTimeFormat("en-US", {timeZone:"America/New_York",
      year:"numeric", month:"2-digit", day:"2-digit"}).formatToParts(new Date(value));
    const part = type => Number(parts.find(p => p.type === type).value);
    const date = new Date(Date.UTC(part("year"), part("month")-1, part("day")));
    date.setUTCDate(date.getUTCDate() - (date.getUTCDay()+4)%7);
    return date.toISOString().slice(0,10);
  }
  window.forecastEdgeWednesday = wednesday;
  let shownDay;
  function isCurrent(report) {
    const receipt = report.receipt;
    const day = wednesday(Date.now());
    const ids = new Set();
    return !report.stale && receipt?.status === "VERIFIED" && receipt.day === day &&
      /^[a-f0-9]{64}$/.test(receipt.sha256) && receipt.sha256 === report.archiveSHA256 &&
      Date.parse(receipt.published_at) <= Date.now() && wednesday(receipt.published_at) === day &&
      Date.parse(report.sourceGeneratedAt) <= Date.parse(receipt.published_at) &&
      wednesday(report.sourceGeneratedAt) === day &&
      report.games.every(g => {
        if (!g.id || ids.has(String(g.id)) || wednesday(g.date) !== day) return false;
        ids.add(String(g.id));
        return models.every(m => g.models?.[m]?.wagerStatus === "NO BET" &&
          [g.home,g.away].includes(g.models[m].winner));
      });
  }
  function updateStep() {
    if (verified && shownDay !== wednesday(Date.now())) {
      verified = false;
      content.replaceChildren();
      status.textContent = "A new Wednesday cycle has started. Check delivery again.";
    }
    next.disabled = busy && !section.hidden;
    hint.textContent = section.hidden ? "Check delivery →" : busy ? "Checking…" :
      verified ? "Print report →" : "Check again →";
  }
  next.addEventListener("click", () => {
    updateStep();
    if (!section.hidden && verified) { window.print(); return; }
    button.click();
    section.scrollIntoView({block:"start"});
  });
  new MutationObserver(updateStep).observe(section, {attributes:true, attributeFilter:["hidden"]});
  window.addEventListener("pageshow", updateStep);
  document.addEventListener("visibilitychange", updateStep);
  setInterval(updateStep, 60000);
  async function fetchJson(url) {
    const response = await fetch(url, {cache: "no-store", signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw Error("HTTP " + response.status);
    return response.json();
  }
  async function loadCurrent() {
    try {
      const report = await fetchJson("./data/four-model-review-latest.json?refresh=" + Date.now());
      if (report.status !== "REVIEW_ONLY_INCOMPLETE" || !Array.isArray(report.games) || !report.games.length)
        throw Error("Unexpected report status or empty slate");
      if (!isCurrent(report)) throw Error("Waiting for a verified report for this Wednesday");
      return {report, archived: false};
    } catch (currentError) {
      try {
        const card = await fetchJson("./data/four-model-head-to-head/2026-week-8.json?refresh=" + Date.now());
        if (!Array.isArray(card.games) || !card.games.length) throw Error("Archived card is empty");
        return {
          report: {
            season: card.season, week: card.week, status: card.status,
            sourceFrozenAt: card.frozenAt,
            games: card.games.map(game => ({
              id: game.id, date: game.date, away: game.away, home: game.home,
              models: Object.fromEntries(models.map(model => [model, {
                winner: (game.picks || {})[model], spread: "NOT AVAILABLE", overUnder: "NOT AVAILABLE",
                projectedAway: "NOT AVAILABLE", projectedHome: "NOT AVAILABLE", confidence: "NOT AVAILABLE",
                wagerStatus: "NO BET", projectionStatus: "ARCHIVED_FROZEN_CARD"
              }]))
            }))
          },
          archived: true
        };
      } catch (archiveError) {
        throw Error("No current review report (" + currentError.message + ") and no archived card (" + archiveError.message + ")");
      }
    }
  }
  async function refresh() {
    if (busy) return;
    busy = true;
    verified = false;
    updateStep();
    status.textContent = "Checking review-only report…";
    content.replaceChildren();
    try {
      const {report, archived} = await loadCurrent();
      if (archived) {
        const note = document.createElement("div");
        note.className = "note";
        note.textContent = "ARCHIVED Week " + show(report.week) + " frozen card (not current). No fresh four-model review report is published yet.";
        content.appendChild(note);
      }
      const title = textNode("p", "Season " + show(report.season) + " · Week " + show(report.week) +
        " · Original snapshot: " + show(report.sourceFrozenAt || report.sourceGeneratedAt) + (archived ? " · ARCHIVED" : " · NOT OFFICIAL"));
      content.appendChild(title);
      for (const game of report.games) {
        if (!game.models || models.some(model => !game.models[model]))
          throw Error("Incomplete four-model row; refusing partial display");
        const article = document.createElement("article");
        article.className = "card";
        article.appendChild(textNode("h3", show(game.away) + " @ " + show(game.home)));
        article.appendChild(textNode("small", "Kickoff " + show(game.date) + " · ID " + show(game.id)));
        for (const model of models) {
          const row = game.models[model];
          const p = document.createElement("p");
          p.appendChild(textNode("b", model + ": " + show(row.winner)));
          p.appendChild(textNode("small", " · Spread: " + show(row.spread) +
            " · O/U: " + show(row.overUnder) + " · Projected away–home: " +
            show(row.projectedAway) + "–" + show(row.projectedHome) +
            " · Confidence: " + show(row.confidence) +
            " · " + show(row.wagerStatus) + " · " + show(row.projectionStatus)));
          article.appendChild(p);
        }
        content.appendChild(article);
      }
      verified = !archived;
      shownDay = report.receipt?.day;
      const print = document.createElement("button");
      print.type = "button";
      print.textContent = "Print review report";
      print.addEventListener("click", () => window.print());
      if (verified) content.appendChild(print);
      status.textContent = report.games.length + " matchups · 4 model rows each · " +
        (archived ? "ARCHIVED FROZEN CARD" : "REVIEW ONLY / INCOMPLETE") + " · NO BET";
    } catch (error) {
      verified = false;
      content.replaceChildren();
      status.textContent = "Four-model review unavailable: " + error.message + ". Existing picks unchanged.";
    } finally { busy = false; updateStep(); }
  }
  button.addEventListener("click", () => {
    document.querySelectorAll("nav button").forEach(item => item.classList.toggle("active", item === button));
    document.querySelectorAll("main section").forEach(item => { item.hidden = item !== section; });
    refresh();
  });
  section.querySelector("#refreshFourModelReview").addEventListener("click", refresh);
})();
