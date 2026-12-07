// @ts-check
/**
 * Draws an exported decision and keeps its sliders live. Runs with engine.js inlined above it.
 *
 * Safety: much of the data came from web pages (titles, notes, quotes). Everything is put on
 * the page as text (textContent), never as HTML, and only http(s) links become clickable.
 * The page's Content-Security-Policy also blocks every network request.
 */
/* global analyze */

const DATA = JSON.parse(/** @type {HTMLElement} */ (document.getElementById("decision-data")).textContent || "{}");

const CONFIDENCE = {
  verified: ["Verified", "An official or primary source states this number."],
  likely: ["Likely", "A reputable source supports it."],
  uncertain: ["Uncertain", "Sources don't fully support it, disagree, or may be out of date."],
  user: ["You said", "From the asker's answers."],
  assumed: ["Assumed", "A typical value nobody researched. Adjust it to your situation."],
};

/**
 * Create an element. Children are text or elements; text is always inserted as text.
 * @param {string} tag
 * @param {Record<string, string> | null} attrs
 * @param {...(Node | string | null | false | undefined)} children
 */
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  for (const c of children) if (c || c === "") el.append(typeof c === "string" ? document.createTextNode(c) : c);
  return el;
}

function safeLink(/** @type {string} */ url, /** @type {string} */ text, title = "") {
  if (!/^https?:\/\//i.test(url)) return h("span", null, text);
  return h("a", { href: url, target: "_blank", rel: "noreferrer noopener", title }, text);
}

function hostname(/** @type {string} */ url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** Mirrors frontend/src/lib/events.ts formatValue(). */
function formatValue(/** @type {number} */ value, /** @type {string} */ unit) {
  const n = (/** @type {number} */ d) => value.toLocaleString("en-US", { maximumFractionDigits: d });
  const sign = value < 0 ? "-" : "";
  const money = (/** @type {number} */ d) =>
    `${sign}$${Math.abs(value).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
  switch (unit) {
    case "usd":
      return money(0);
    case "usd_per_month":
      return `${money(0)}/mo`;
    case "usd_per_year":
      return `${money(0)}/yr`;
    case "usd_per_mile":
      return `${money(2)}/mi`;
    case "percent":
      return `${n(2)}%`;
    case "years":
      return `${n(1)} yr`;
    case "miles_per_year":
      return `${n(0)} mi/yr`;
    default:
      return n(1);
  }
}

const decision = DATA.decision;
const original = structuredClone(decision.spec);
let spec = structuredClone(decision.spec);
const isMoney = spec.template !== "weighted";
const sources = new Map((decision.sources || []).map((/** @type {any} */ s) => [s.id, s]));

function cite(/** @type {number[]} */ ids) {
  const out = h("span", { class: "cites" });
  for (const id of ids || []) {
    const s = sources.get(id);
    if (s) out.append(" ", safeLink(s.url, `[${id}]`, s.title || ""));
  }
  return out;
}

function resultSentence(/** @type {any} */ ev) {
  if (ev.winner < 0) return "It's a tie.";
  const winner = ev.options[ev.winner].name;
  if (!isMoney) {
    const [a, b] = ev.options.map((/** @type {any} */ o) => o.total.toFixed(0));
    return `${winner} scores higher: ${a} vs ${b} out of 100.`;
  }
  const amount = formatValue(ev.margin, "usd");
  return ev.better === "lower"
    ? `${winner} costs ${amount} less (${ev.metric.toLowerCase()}).`
    : `${winner} is worth ${amount} more (${ev.metric.toLowerCase()}).`;
}

const show = (/** @type {number} */ x) => (isMoney ? formatValue(x, "usd") : x.toFixed(1));

/** The parts that change when a slider moves. */
function renderResults() {
  const analysis = /** @type {any} */ (analyze(spec));
  const ev = analysis.evaluation;
  const changed = spec.variables.some((/** @type {any} */ v, /** @type {number} */ i) => v.value !== original.variables[i].value);

  const top = h(
    "div",
    { class: "result-head" },
    h("div", null, h("p", { class: "eyebrow" }, "Decision model · computed in this page by tested code"), h("p", { class: "result" }, resultSentence(ev))),
  );
  if (changed) {
    const reset = h("button", { type: "button" }, "Reset to researched values");
    reset.addEventListener("click", () => {
      spec = structuredClone(original);
      renderAll();
    });
    top.append(reset);
  }

  const cards = h("div", { class: "cards" });
  ev.options.forEach((/** @type {any} */ o, /** @type {number} */ i) => {
    const list = h("ul", null);
    for (const item of o.breakdown) list.append(h("li", null, h("span", null, item.label), h("span", { class: "num" }, show(item.amount))));
    cards.append(
      h(
        "div",
        { class: i === ev.winner ? "card winner" : "card" },
        h("div", { class: "card-head" }, h("strong", null, o.name), h("span", { class: "num big" }, isMoney ? formatValue(o.total, "usd") : `${o.total.toFixed(0)} / 100`)),
        list,
      ),
    );
  });

  const tips = h("div", null, h("h3", null, "Tipping points"));
  if (analysis.tipping_points.length === 0) {
    tips.append(h("p", { class: "muted" }, "None. The answer holds across every slider's range."));
  } else {
    const ul = h("ul", { class: "plain" });
    for (const t of analysis.tipping_points.slice(0, 5)) {
      // Say what flips the answer, from where the input is now (mirrors DecisionView flipText).
      const [winner, direction] = t.current > t.value ? [t.winner_below, "drops below"] : [t.winner_above, "rises above"];
      ul.append(
        h("li", null, h("strong", null, winner), ` wins if ${t.label.toLowerCase()} ${direction} `, h("strong", null, formatValue(t.value, t.unit)), h("span", { class: "muted" }, ` (now ${formatValue(t.current, t.unit)})`)),
      );
    }
    tips.append(ul);
  }

  const maxSwing = Math.max(1, ...analysis.sensitivity.map((/** @type {any} */ s) => s.swing));
  const matters = h("div", null, h("h3", null, "What matters most"));
  const ul = h("ul", { class: "plain" });
  for (const s of analysis.sensitivity) {
    const bar = h("div", { class: "bar" }, h("div", { style: `width:${(s.swing / maxSwing) * 100}%` }));
    ul.append(h("li", null, h("div", { class: "row" }, h("span", null, s.label), h("span", { class: "muted num" }, `±${show(s.swing / 2)}`)), bar));
  }
  matters.append(ul);

  /** @type {HTMLElement} */ (document.getElementById("results")).replaceChildren(top, cards, h("div", { class: "two" }, tips, matters));
}

function renderSliders() {
  const checks = DATA.checks || [];
  const head = h("div", { class: "row" }, h("h3", null, "The numbers (move any slider)"));
  if (checks.length) {
    const count = (/** @type {string} */ v) => checks.filter((/** @type {any} */ c) => c.verdict === v).length;
    head.append(h("span", { class: "muted small" }, `Fact-checker: ${count("verified")} verified, ${count("likely")} likely, ${count("uncertain")} uncertain`));
  }
  const list = h("ul", { class: "sliders" });
  for (const v of spec.variables) {
    const value = h("span", { class: "num strong" }, formatValue(v.value, v.unit));
    const input = /** @type {HTMLInputElement} */ (
      h("input", { type: "range", id: `v-${v.key}`, min: String(v.min), max: String(v.max), step: String(v.step), value: String(v.value), "aria-label": v.label })
    );
    input.addEventListener("input", () => {
      v.value = Number(input.value);
      value.textContent = formatValue(v.value, v.unit);
      renderResults();
    });
    const [label, explain] = CONFIDENCE[/** @type {keyof typeof CONFIDENCE} */ (v.confidence)] || CONFIDENCE.uncertain;
    const meta = h("div", { class: "meta" }, h("span", { class: `badge ${v.confidence}`, title: explain }, label));
    for (const id of v.source_ids || []) {
      const s = sources.get(id);
      if (s) meta.append(safeLink(s.url, `[${id}] ${hostname(s.url)}`, s.title || ""));
    }
    if (v.note) meta.append(h("span", { class: "note", title: v.note }, v.note));
    list.append(h("li", null, h("div", { class: "row" }, h("label", { for: `v-${v.key}`, title: v.help || v.label }, v.label), value), input, meta));
  }
  /** @type {HTMLElement} */ (document.getElementById("sliders")).replaceChildren(head, list);
}

function renderStatic() {
  const header = /** @type {HTMLElement} */ (document.getElementById("header"));
  header.append(
    h("p", { class: "eyebrow" }, "Decision Agent · shared decision"),
    h("h1", null, DATA.question || spec.title),
    h("p", { class: "muted small" }, `Researched ${DATA.run_date || ""} · exported ${DATA.exported_at || ""}. Everything here runs in your browser. The page makes no network requests.`),
  );

  const extra = /** @type {HTMLElement} */ (document.getElementById("extra"));
  const adv = DATA.advocate;
  if (adv) {
    const pts = h("ul", null);
    for (const p of adv.advocacy.points) pts.append(h("li", null, p.text, cite(p.source_ids)));
    const box = h("section", { class: "advocate" }, h("p", { class: "eyebrow" }, `Devil's advocate · the case for ${adv.case_for}`), h("p", { class: "strong" }, adv.advocacy.headline), pts);
    if (adv.advocacy.what_would_change_it.length) {
      const w = h("ul", null);
      for (const x of adv.advocacy.what_would_change_it) w.append(h("li", null, x));
      box.append(h("h3", null, `${adv.case_for} wins if`), w);
    }
    extra.append(box);
  }

  const ans = DATA.answer;
  if (ans) {
    const box = h("section", { class: "answer" }, h("p", { class: "eyebrow" }, "The researched answer · written for the researched values, it doesn't change with the sliders"), h("p", { class: "strong" }, ans.headline));
    for (const sec of ans.sections || []) {
      const ul = h("ul", null);
      for (const p of sec.points) ul.append(h("li", null, p.text, cite(p.source_ids)));
      box.append(h("h3", null, sec.heading), ul);
    }
    if ((ans.caveats || []).length) {
      const ul = h("ul", null);
      for (const c of ans.caveats) ul.append(h("li", null, c));
      box.append(h("h3", null, "Caveats"), ul);
    }
    extra.append(box);
  }

  if (sources.size) {
    const ol = h("ul", { class: "plain sources" });
    for (const s of sources.values()) {
      ol.append(h("li", null, `[${s.id}] `, safeLink(s.url, s.title || hostname(s.url)), h("span", { class: "muted" }, ` · ${hostname(s.url)}${s.page_age ? ` · ${s.page_age}` : ""}`)));
    }
    extra.append(h("section", null, h("h3", null, "Sources"), ol));
  }
}

function renderAll() {
  renderResults();
  renderSliders();
}

renderStatic();
renderAll();
