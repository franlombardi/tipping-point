// @ts-check
/**
 * The decision engine for exported share pages: a line-by-line port of backend/app/engine.
 *
 * A share page must recompute when a slider moves, with no backend running, so the math has
 * to run in the page. Python stays the source of truth: share/fixtures.json holds answers the
 * Python engine computed, a backend test fails if they go stale, and a frontend test fails if
 * this file disagrees with them. Change a template in Python, regenerate, then port it here.
 */

const TIE = 1e-6; // a difference smaller than this counts as a tie
const GRID = 80; // samples across each input's range when looking for tipping points
const BISECT_STEPS = 40;

/** @typedef {{label: string, amount: number}} LineItem */
/** @typedef {Record<string, number>} Values */
/** @typedef {{key: string, label: string, unit: string, value: number, min: number, max: number, step: number}} Variable */
/** @typedef {{template: string, title: string, options: string[], variables: Variable[]}} Spec */

/** Python's round(): a half goes to the even neighbour (2.5 -> 2, 3.5 -> 4). */
export function pyRound(/** @type {number} */ x) {
  const r = Math.round(x);
  if (Math.abs(x % 1) !== 0.5) return r;
  return r % 2 === 0 ? r : r - 1;
}

function roundTo(/** @type {number} */ x, /** @type {number} */ digits) {
  const f = 10 ** digits;
  return pyRound(x * f) / f;
}

const sum = (/** @type {number[]} */ xs) => xs.reduce((a, b) => a + b, 0);
const range = (/** @type {number} */ n) => Array.from({ length: n }, (_, i) => i);

// Loan math (finance.py) -------------------------------------------------------------------

export function monthlyPayment(/** @type {number} */ principal, /** @type {number} */ ratePct, /** @type {number} */ years) {
  const months = pyRound(years * 12);
  if (principal <= 0 || months <= 0) return 0;
  const r = ratePct / 1200;
  if (r === 0) return principal / months;
  return (principal * r) / (1 - (1 + r) ** -months);
}

export function balanceAfter(
  /** @type {number} */ principal,
  /** @type {number} */ ratePct,
  /** @type {number} */ years,
  /** @type {number} */ monthsPaid,
) {
  const months = pyRound(years * 12);
  if (principal <= 0 || months <= 0 || monthsPaid >= months) return 0;
  const r = ratePct / 1200;
  const payment = monthlyPayment(principal, ratePct, years);
  if (r === 0) return Math.max(0, principal - payment * monthsPaid);
  const grown = (1 + r) ** monthsPaid;
  return Math.max(0, principal * grown - (payment * (grown - 1)) / r);
}

// Templates (templates.py) -----------------------------------------------------------------

const item = (/** @type {string} */ label, /** @type {number} */ amount) => ({ label, amount });
const years = (/** @type {Values} */ v, key = "horizon_years") => Math.max(1, pyRound(v[key]));

/** @param {Values} v @returns {[LineItem[], LineItem[]]} */
function leaseVsBuy(v) {
  const h = years(v);
  const price = v.purchase_price;
  const down = Math.min(v.down_payment, price);
  const financed = price - down;

  let payments, payoff, loanLabel;
  if (v.loan_years >= 1) {
    const months = Math.min(h * 12, pyRound(v.loan_years * 12));
    payments = monthlyPayment(financed, v.loan_rate, v.loan_years) * months;
    payoff = balanceAfter(financed, v.loan_rate, v.loan_years, months);
    loanLabel = "Loan payments";
  } else {
    [payments, payoff, loanLabel] = [financed, 0, "Rest of the price, paid in cash"];
  }
  const resale = price * (1 - v.annual_depreciation / 100) ** h;

  const buy = [
    item("Down payment", down),
    item("Sales or title tax", (price * v.sales_tax) / 100),
    item(loanLabel, payments),
  ];
  if (payoff > 0) buy.push(item("Loan payoff when you sell", payoff));
  buy.push(item(`Resale value after ${h} years`, -resale));

  const leases = Math.ceil(h / Math.max(1, pyRound(v.lease_term_years)) - 1e-9);
  const leasePayments = v.monthly_lease_payment * 12 * h;
  const signing = v.lease_due_at_signing * leases;
  const lease = [
    item("Monthly lease payments", leasePayments),
    item(`Due at signing (${leases} lease${leases > 1 ? "s" : ""})`, signing),
    item("Tax on lease payments", ((leasePayments + signing) * v.lease_tax) / 100),
    item("Extra-mileage charges", Math.max(0, v.annual_miles - v.lease_mile_cap) * v.overage_per_mile * h),
  ];
  return [lease, buy];
}

/** @param {Values} v @returns {[LineItem[], LineItem[]]} */
function rentVsBuy(v) {
  const h = years(v);
  const price = v.home_price;
  const down = (price * v.down_payment_pct) / 100;
  const closing = (price * v.closing_cost_pct) / 100;
  const loan = price - down;
  const months = Math.min(h * 12, pyRound(v.mortgage_years * 12));
  const payments = monthlyPayment(loan, v.mortgage_rate, v.mortgage_years) * months;
  const payoff = balanceAfter(loan, v.mortgage_rate, v.mortgage_years, months);
  const growth = 1 + v.home_appreciation / 100;
  const valueSum = sum(range(h).map((t) => price * growth ** t));
  const sale = price * growth ** h * (1 - v.selling_cost_pct / 100);
  const lostReturns = (down + closing) * ((1 + v.investment_return / 100) ** h - 1);

  const buy = [
    item("Down payment", down),
    item("Closing costs", closing),
    item("Mortgage payments", payments),
    item("Property tax", (valueSum * v.property_tax_rate) / 100),
    item("Maintenance", (valueSum * v.maintenance_rate) / 100),
    item("Insurance and HOA", (v.home_insurance + v.hoa_monthly * 12) * h),
    item("Investment returns lost on cash put down", lostReturns),
    item("Mortgage payoff when you sell", payoff),
    item(`Sale price after ${h} years, minus selling costs`, -sale),
  ];
  const rentGrowth = 1 + v.rent_growth / 100;
  const rent = [
    item("Rent", sum(range(h).map((t) => v.monthly_rent * 12 * rentGrowth ** t))),
    item("Renter's insurance", v.renters_insurance * h),
  ];
  return [rent, buy];
}

/** @param {Values} v @returns {[LineItem[], LineItem[]]} */
function refinance(v) {
  const h = years(v);
  const balance = v.loan_balance;
  const loanCost = (/** @type {number} */ rate, /** @type {number} */ term) => {
    const months = Math.min(h * 12, pyRound(term * 12));
    return [monthlyPayment(balance, rate, term) * months, balanceAfter(balance, rate, term, months)];
  };
  const [keepPaid, keepLeft] = loanCost(v.current_rate, v.years_left);
  const [newPaid, newLeft] = loanCost(v.new_rate, v.new_term_years);
  const keep = [item("Payments on the current loan", keepPaid), item(`Still owed after ${h} years`, keepLeft)];
  const refi = [
    item("Closing costs", v.closing_costs),
    item("Payments on the new loan", newPaid),
    item(`Still owed after ${h} years`, newLeft),
  ];
  return [keep, refi];
}

/** @param {Values} v @returns {[LineItem[], LineItem[]]} */
function jobOffer(v) {
  const keepEquity = 1 - v.equity_haircut / 100;
  const offer = (/** @type {string} */ p) => {
    const col = Math.max(v[`${p}_cost_of_living`], 1) / 100;
    const items = [
      item("Salary", v[`${p}_salary`]),
      item("Bonus", v[`${p}_bonus`]),
      item("Equity, after risk discount", v[`${p}_equity_per_year`] * keepEquity),
      item("Benefits", v[`${p}_benefits`]),
      item("Commute cost", -v[`${p}_commute_cost`]),
    ];
    const cash = sum(items.map((i) => i.amount));
    items.push(item("Cost-of-living adjustment", cash / col - cash));
    return items;
  };
  return [offer("a"), offer("b")];
}

const criteriaCount = (/** @type {Values} */ v) => Object.keys(v).filter((k) => k.startsWith("weight_")).length;

/** @param {Values} v @returns {[LineItem[], LineItem[]]} */
function weighted(v) {
  const n = criteriaCount(v);
  const totalWeight = sum(range(n).map((i) => v[`weight_${i}`])) || 1;
  // Score out of 100: weighted average of 0-10 scores, times 10.
  const option = (/** @type {string} */ p) =>
    range(n).map((i) => item(`Criterion ${i + 1}`, (v[`weight_${i}`] * v[`${p}_score_${i}`] * 10) / totalWeight));
  return [option("a"), option("b")];
}

/** @type {Record<string, {better: "lower" | "higher", compute: (v: Values) => [LineItem[], LineItem[]], metric: (v: Values) => string}>} */
export const TEMPLATES = {
  lease_vs_buy: { better: "lower", compute: leaseVsBuy, metric: (v) => `Total cost over ${years(v)} years` },
  rent_vs_buy: { better: "lower", compute: rentVsBuy, metric: (v) => `Net cost over ${years(v)} years` },
  refinance: { better: "lower", compute: refinance, metric: (v) => `Paid plus still owed after ${years(v)} years` },
  job_offer: { better: "higher", compute: jobOffer, metric: () => "Yearly value, adjusted for cost of living" },
  weighted: { better: "higher", compute: weighted, metric: () => "Weighted score out of 100" },
};

// Analysis (analysis.py) -------------------------------------------------------------------

function templateFor(/** @type {Spec} */ spec) {
  const t = TEMPLATES[spec.template];
  if (!t) throw new Error(`Unknown template ${spec.template}`);
  return t;
}

/** @param {Spec} spec @returns {Values} */
export function valuesOf(spec) {
  return Object.fromEntries(spec.variables.map((v) => [v.key, v.value]));
}

function advantage(/** @type {ReturnType<typeof templateFor>} */ t, /** @type {Values} */ values) {
  const [a, b] = t.compute(values).map((items) => sum(items.map((i) => i.amount)));
  return t.better === "lower" ? b - a : a - b;
}

/** Weighted template: replace "Criterion 1" with the criterion's name. */
function nameCriteria(/** @type {Spec} */ spec, /** @type {LineItem[]} */ items) {
  const labels = Object.fromEntries(spec.variables.map((v) => [v.key, v.label]));
  return items.map((it, i) => {
    const label = labels[`a_score_${i}`] ?? it.label;
    const at = label.indexOf(": ");
    return item(at >= 0 ? label.slice(at + 2) : label, it.amount);
  });
}

export function evaluate(/** @type {Spec} */ spec) {
  const t = templateFor(spec);
  const values = valuesOf(spec);
  let [a, b] = t.compute(values);
  if (spec.template === "weighted") [a, b] = [nameCriteria(spec, a), nameCriteria(spec, b)];
  const options = [a, b].map((items, i) => ({
    name: spec.options[i],
    total: roundTo(sum(items.map((x) => x.amount)), 2),
    breakdown: items.map((x) => item(x.label, roundTo(x.amount, 2))),
  }));
  const adv = advantage(t, values);
  return {
    metric: t.metric(values),
    better: t.better,
    options,
    winner: Math.abs(adv) < TIE ? -1 : adv > 0 ? 0 : 1,
    margin: roundTo(Math.abs(adv), 2),
  };
}

function bisect(/** @type {(x: number) => number} */ f, /** @type {number} */ lo, /** @type {number} */ hi, /** @type {number} */ fLo) {
  for (let i = 0; i < BISECT_STEPS; i++) {
    const mid = (lo + hi) / 2;
    const fMid = f(mid);
    if (fMid > 0 === fLo > 0) [lo, fLo] = [mid, fMid];
    else hi = mid;
  }
  return (lo + hi) / 2;
}

/** For each input, the value where the winner flips (nearest to today's value), if any. */
export function tippingPoints(/** @type {Spec} */ spec) {
  const t = templateFor(spec);
  const base = valuesOf(spec);
  const found = [];
  for (const v of spec.variables) {
    if (v.max <= v.min) continue;
    const advAt = (/** @type {number} */ x) => advantage(t, { ...base, [v.key]: x });
    const crossings = [];
    /** @type {[number, number] | null} */
    let last = null;
    for (let i = 0; i <= GRID; i++) {
      const x = v.min + ((v.max - v.min) * i) / GRID;
      const y = advAt(x);
      if (Math.abs(y) <= TIE) continue;
      if (last !== null && last[1] > 0 !== y > 0) crossings.push(bisect(advAt, last[0], x, last[1]));
      last = [x, y];
    }
    if (crossings.length === 0) continue;
    let x = crossings[0];
    for (const c of crossings) if (Math.abs(c - v.value) < Math.abs(x - v.value)) x = c;
    const below = advAt(Math.max(v.min, x - (v.max - v.min) / GRID / 2));
    found.push({
      key: v.key,
      label: v.label,
      unit: v.unit,
      value: roundTo(x, 4),
      current: v.value,
      winner_below: below > 0 ? spec.options[0] : spec.options[1],
      winner_above: below > 0 ? spec.options[1] : spec.options[0],
    });
  }
  // Closest flips (relative to each input's range) first: those are the fragile ones.
  const byKey = Object.fromEntries(spec.variables.map((v) => [v.key, v]));
  const closeness = (/** @type {{key: string, value: number, current: number}} */ p) =>
    Math.abs(p.value - p.current) / (byKey[p.key].max - byKey[p.key].min);
  return found.sort((p, q) => closeness(p) - closeness(q));
}

/** Inputs ranked by how much they move the result across their range. */
export function sensitivity(/** @type {Spec} */ spec, top = 6) {
  const t = templateFor(spec);
  const base = valuesOf(spec);
  const rows = [];
  for (const v of spec.variables) {
    const lo = advantage(t, { ...base, [v.key]: v.min });
    const hi = advantage(t, { ...base, [v.key]: v.max });
    const swing = Math.abs(hi - lo);
    if (swing > TIE) {
      rows.push({
        key: v.key,
        label: v.label,
        unit: v.unit,
        advantage_at_min: roundTo(lo, 2),
        advantage_at_max: roundTo(hi, 2),
        swing: roundTo(swing, 2),
      });
    }
  }
  return rows.sort((p, q) => q.swing - p.swing).slice(0, top);
}

export function analyze(/** @type {Spec} */ spec) {
  return { evaluation: evaluate(spec), tipping_points: tippingPoints(spec), sensitivity: sensitivity(spec) };
}
