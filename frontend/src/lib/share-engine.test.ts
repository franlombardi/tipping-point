import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The share page's engine, a JavaScript port of backend/app/engine (see share/engine.js).
import { analyze, pyRound } from "../../../share/engine.js";

type Item = { label: string; amount: number };
type Case = {
  spec: Parameters<typeof analyze>[0];
  analysis: {
    evaluation: { metric: string; winner: number; margin: number; options: { name: string; total: number; breakdown: Item[] }[] };
    tipping_points: { key: string; value: number; winner_above: string }[];
    sensitivity: { key: string; swing: number }[];
  };
};

// Answers computed by the Python engine (uv run python -m tools.share_fixtures).
const cases: Case[] = JSON.parse(readFileSync(new URL("../../../share/fixtures.json", import.meta.url), "utf8"));
const CENT = 0.011; // both sides round to cents; float rounding can differ by one

describe("share page engine matches the Python engine", () => {
  it("rounds halves to even, like Python", () => {
    expect([0.5, 1.5, 2.5, 3.5, -2.5, -3.5, 2.4, 2.6].map(pyRound)).toEqual([0, 2, 2, 4, -2, -4, 2, 3]);
  });

  it("has cases for every template", () => {
    expect(new Set(cases.map((c) => c.spec.template))).toEqual(
      new Set(["lease_vs_buy", "rent_vs_buy", "refinance", "job_offer", "weighted"]),
    );
  });

  it.each(cases.map((c, i) => [`${i} ${c.spec.template}`, c] as const))("case %s", (_name, c) => {
    const got = analyze(c.spec);
    const want = c.analysis;
    expect(got.evaluation.winner).toBe(want.evaluation.winner);
    expect(got.evaluation.metric).toBe(want.evaluation.metric);
    expect(Math.abs(got.evaluation.margin - want.evaluation.margin)).toBeLessThanOrEqual(CENT);
    got.evaluation.options.forEach((o, i) => {
      const w = want.evaluation.options[i];
      expect(o.name).toBe(w.name);
      expect(Math.abs(o.total - w.total)).toBeLessThanOrEqual(CENT);
      expect(o.breakdown.map((b) => b.label)).toEqual(w.breakdown.map((b) => b.label));
      o.breakdown.forEach((b, j) => expect(Math.abs(b.amount - w.breakdown[j].amount)).toBeLessThanOrEqual(CENT));
    });
    expect(got.tipping_points.map((t) => [t.key, t.winner_above])).toEqual(
      want.tipping_points.map((t) => [t.key, t.winner_above]),
    );
    got.tipping_points.forEach((t, i) => {
      const w = want.tipping_points[i].value;
      expect(Math.abs(t.value - w)).toBeLessThanOrEqual(1e-3 * Math.max(1, Math.abs(w)));
    });
    expect(got.sensitivity.map((s) => s.key)).toEqual(want.sensitivity.map((s) => s.key));
  });
});
