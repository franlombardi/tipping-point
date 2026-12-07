import { describe, expect, it } from "vitest";

import { applyEvent, formatValue, initialRunState, isOfficial, totalSearches, type RunEvent, type RunState } from "./events";
import { buildGraph } from "./graph";

let seq = 0;
function ev(type: RunEvent["type"], data: Record<string, unknown> = {}, agent: string | null = null): RunEvent {
  seq += 1;
  return { run_id: "r1", seq, ts: new Date(Date.UTC(2026, 11, 6, 12, 0, seq)).toISOString(), type, agent, data };
}

function fold(events: RunEvent[]): RunState {
  return events.reduce(applyEvent, initialRunState);
}

describe("formatValue", () => {
  it("puts the minus sign before the dollar sign", () => {
    expect(formatValue(-16265.4, "usd")).toBe("-$16,265");
    expect(formatValue(499, "usd_per_month")).toBe("$499/mo");
    expect(formatValue(0.25, "usd_per_mile")).toBe("$0.25/mi");
  });

  it("formats other units", () => {
    expect(formatValue(6.35, "percent")).toBe("6.35%");
    expect(formatValue(12000, "miles_per_year")).toBe("12,000 mi/yr");
    expect(formatValue(3.5, "years")).toBe("3.5 yr");
  });
});

describe("applyEvent", () => {
  it("follows a run from start to finish, the same way live and in replay", () => {
    const state = fold([
      ev("run.started", { question: "Lease or buy?" }),
      ev("agent.started", { task: "Research", tier: "fast" }, "researcher-1"),
      ev("search.started", { query: "ev lease" }, "researcher-1"),
      ev("search.results", { query: "ev lease", results: [{ url: "https://a.com", title: "A" }] }, "researcher-1"),
      ev("cost.updated", { model: "m", cost_usd: 0.02, latency_ms: 900, run_total_usd: 0.02 }, "researcher-1"),
      ev("agent.finished", {}, "researcher-1"),
      ev("run.finished", { total_cost_usd: 0.3 }),
    ]);
    expect(state.status).toBe("finished");
    expect(state.costUsd).toBe(0.3);
    expect(state.agents["researcher-1"].status).toBe("done");
    expect(state.agents["researcher-1"].searches[0].status).toBe("done");
    expect(totalSearches(state)).toBe(1);
  });

  it("pauses for clarifying questions and resumes", () => {
    const waiting = fold([ev("run.started", { question: "q" }), ev("run.waiting")]);
    expect(waiting.status).toBe("waiting");
    const resumed = applyEvent(waiting, ev("intake.answered", { answers: {}, skipped: true }));
    expect(resumed.status).toBe("running");
    expect(resumed.answersSkipped).toBe(true);
  });

  it("marks a failed search as an error, not a crash", () => {
    const state = fold([
      ev("run.started", { question: "q" }),
      ev("agent.started", { task: "t" }, "researcher-1"),
      ev("search.started", { query: "x" }, "researcher-1"),
      ev("search.results", { query: "x", results: [], error: "max_uses_exceeded" }, "researcher-1"),
    ]);
    expect(state.agents["researcher-1"].searches[0].status).toBe("error");
  });

  it("ignores events for agents it never saw start", () => {
    const state = fold([ev("run.started", { question: "q" }), ev("agent.finished", {}, "ghost")]);
    expect(state.agents.ghost).toBeUndefined();
  });

  it("records a failed run with its error", () => {
    const state = fold([ev("run.started", { question: "q" }), ev("run.failed", { error: "Budget reached" })]);
    expect(state.status).toBe("failed");
    expect(state.error).toBe("Budget reached");
  });
});

describe("buildGraph", () => {
  it("draws the question, the agents and their searches", () => {
    const state = fold([
      ev("run.started", { question: "Lease or buy?" }),
      ev("agent.started", { task: "Understand", tier: "balanced" }, "intake"),
      ev("agent.finished", {}, "intake"),
      // Researchers are placed from the plan, one column per sub-question.
      ev("plan.ready", { sub_questions: [{ id: "r1", question: "EV lease prices?", why: "" }] }, "planner"),
      ev("agent.started", { task: "Research", tier: "fast" }, "researcher-1"),
      ev("search.started", { query: "ev lease" }, "researcher-1"),
    ]);
    const { nodes, edges } = buildGraph(state, null);
    const kinds = nodes.map((n) => n.data.kind);
    expect(kinds).toContain("question");
    expect(kinds).toContain("agent");
    expect(kinds).toContain("search");
    // Every edge connects two nodes that exist.
    const ids = new Set(nodes.map((n) => n.id));
    for (const e of edges) {
      expect(ids.has(e.source) && ids.has(e.target)).toBe(true);
    }
  });
});

describe("phase 5", () => {
  it("records the facts a run reused from memory", () => {
    const fact = {
      id: 1,
      key: "annual_miles",
      question: "Miles a year?",
      answer: "12,000",
      source_run_id: "r0",
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
    };
    const state = fold([ev("run.started", { question: "Lease?" }), ev("memory.used", { facts: [fact] })]);
    expect(state.remembered).toEqual([fact]);
  });

  it("marks government and university sources as official", () => {
    expect(isOfficial("https://www.irs.gov/credits")).toBe(true);
    expect(isOfficial("https://dor.georgia.gov/x")).toBe(true);
    expect(isOfficial("https://www.gov.uk/vehicle-tax")).toBe(true);
    expect(isOfficial("https://www.nhs.uk/medicines")).toBe(true);
    expect(isOfficial("https://mit.edu/paper")).toBe(true);
    expect(isOfficial("https://govdeals.com")).toBe(false);
    expect(isOfficial("https://example.com/gov")).toBe(false);
  });
});
