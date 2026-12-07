// Mirrors backend/app/runs.py and the agents' output schemas.

export type Source = { url: string; title: string; page_age?: string | null };
export type Citation = { url: string; title: string; cited_text: string };
export type AnswerSegment = { text: string; citations: Citation[] };

export const EVENT_TYPES = [
  "run.started",
  "agent.started",
  "intake.questions",
  "run.waiting",
  "intake.answered",
  "memory.used",
  "plan.ready",
  "search.started",
  "search.results",
  "cost.updated",
  "agent.finished",
  "agent.failed",
  "facts.checked",
  "decision.ready",
  "advocate.ready",
  "answer.ready",
  "watch.created",
  "recheck.result",
  "run.finished",
  "run.failed",
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

export type RunEvent = {
  run_id: string;
  seq: number;
  ts: string;
  type: EventType;
  agent: string | null;
  data: Record<string, unknown>;
};

export type Mode = "understand" | "decide" | "track";

export type ClarifyingQuestion = { id: string; question: string; why: string; options: string[] };

export type SensitiveKind = "none" | "health" | "legal" | "money";

export type Intake = {
  mode: Mode;
  restated_question: string;
  sensitive: boolean;
  // Added in phase 5; older saved runs don't have them.
  sensitive_kind?: SensitiveKind;
  used_facts?: string[];
  sensitive_reason: string;
  questions: ClarifyingQuestion[];
};

/** Something the user told the agent once, reused in later runs (backend/app/db.py). */
export type ProfileFact = {
  id: number;
  key: string;
  question: string;
  answer: string;
  source_run_id: string | null;
  created_at: string;
  updated_at: string;
};

export type SubQuestion = { id: string; question: string; why: string };

export type SourceRef = Source & { id: number; quotes: string[] };
export type Point = { text: string; source_ids: number[] };
export type FinalAnswer = {
  answer: {
    headline: string;
    sections: { heading: string; points: Point[] }[];
    caveats: string[];
    next_steps: string[];
    // Added in phase 5; older saved runs don't have them.
    disagreements?: Point[];
    professional_questions?: string[];
  };
  sources: SourceRef[];
  unsupported_citations: number;
  uncited_points: number;
  removed_links?: number;
  unquoted_figures?: number;
  inform_only?: boolean;
};

// Keep track (mirrors backend/app/main.py WatchOut, CheckOut and app/tracking.py Outcome).
export type Change = { key: string; label: string; unit: Unit; before: number; after: number };
export type Check = {
  id: number;
  watch_id: number;
  run_id: string | null;
  checked_at: string;
  changes: Change[];
  winner: string | null;
  margin: number;
  flipped: boolean;
  alert: boolean;
  message: string;
  seen: boolean;
  cost_usd: number;
  error: string | null;
};
export type Alert = Check & { title: string };
export type Watch = {
  id: number;
  run_id: string;
  question: string;
  title: string;
  winner: string | null;
  margin: number;
  money: boolean;
  threshold: number;
  every_days: number;
  active: boolean;
  created_at: string;
  next_check_at: string;
  last_checked_at: string | null;
  watched: { key: string; label: string; unit: Unit; value: number }[];
  checks: Check[];
};
export type RecheckResult = {
  watch_id: number;
  changes: Change[];
  unconfirmed: string[];
  not_found?: string[]; // added in phase 7
  old_winner: string | null;
  new_winner: string | null;
  flipped: boolean;
  alert: boolean;
  message: string;
};
export type WatchCreated = { watch_id: number | null; next_check_at?: string; reason?: string };

// Decision engine (mirrors backend/app/engine/spec.py).
export type Unit =
  | "usd"
  | "usd_per_month"
  | "usd_per_year"
  | "usd_per_mile"
  | "percent"
  | "years"
  | "miles_per_year"
  | "index"
  | "score";
export type Confidence = "verified" | "likely" | "uncertain" | "user" | "assumed";
export type Variable = {
  key: string;
  label: string;
  unit: Unit;
  value: number;
  min: number;
  max: number;
  step: number;
  help: string;
  source_ids: number[];
  confidence: Confidence;
  note: string;
};
export type DecisionSpec = { template: string; title: string; options: string[]; variables: Variable[] };
export type LineItem = { label: string; amount: number };
export type Evaluation = {
  metric: string;
  better: "lower" | "higher";
  options: { name: string; total: number; breakdown: LineItem[] }[];
  winner: number;
  margin: number;
};
export type TippingPoint = {
  key: string;
  label: string;
  unit: Unit;
  value: number;
  current: number;
  winner_below: string;
  winner_above: string;
};
export type Sensitivity = {
  key: string;
  label: string;
  unit: Unit;
  advantage_at_min: number;
  advantage_at_max: number;
  swing: number;
};
export type Analysis = { evaluation: Evaluation; tipping_points: TippingPoint[]; sensitivity: Sensitivity[] };
export type Decision = { spec: DecisionSpec; analysis: Analysis; sources: SourceRef[] };
export type AppliedCheck = {
  key: string;
  label: string;
  verdict: "verified" | "likely" | "uncertain";
  reason: string;
  before: number;
  after: number;
};
export type Advocate = {
  case_for: string;
  advocacy: { headline: string; points: Point[]; what_would_change_it: string[] };
};

export type SearchStep = {
  query: string;
  status: "searching" | "done" | "error";
  results: Source[];
  error?: string | null;
};

export type AgentStatus = "active" | "done" | "failed";

export type AgentState = {
  id: string;
  task: string;
  tier: string | null;
  status: AgentStatus;
  model: string | null;
  costUsd: number;
  latencyMs: number | null;
  searches: SearchStep[];
  segments: AnswerSegment[];
  sources: Source[];
  error: string | null;
};

export type RunStatus = "idle" | "starting" | "running" | "waiting" | "finished" | "failed";

export type RunState = {
  runId: string | null;
  replay: boolean;
  status: RunStatus;
  question: string;
  startedAt: number | null;
  lastEventAt: number | null;
  finishedAt: number | null;
  agents: Record<string, AgentState>;
  intake: Intake | null;
  answers: Record<string, string> | null;
  answersSkipped: boolean;
  remembered: ProfileFact[];
  recheckOf: number | null; // set when this run re-checks a saved decision
  recheck: RecheckResult | null;
  watchCreated: WatchCreated | null;
  plan: SubQuestion[];
  answer: FinalAnswer | null;
  decision: Decision | null;
  checks: AppliedCheck[] | null;
  advocate: Advocate | null;
  costUsd: number;
  error: string | null;
};

export const initialRunState: RunState = {
  runId: null,
  replay: false,
  status: "idle",
  question: "",
  startedAt: null,
  lastEventAt: null,
  finishedAt: null,
  agents: {},
  intake: null,
  answers: null,
  answersSkipped: false,
  remembered: [],
  recheckOf: null,
  recheck: null,
  watchCreated: null,
  plan: [],
  answer: null,
  decision: null,
  checks: null,
  advocate: null,
  costUsd: 0,
  error: null,
};

function updateAgent(state: RunState, id: string, patch: (a: AgentState) => Partial<AgentState>): RunState {
  const current = state.agents[id];
  if (!current) return state;
  return { ...state, agents: { ...state.agents, [id]: { ...current, ...patch(current) } } };
}

/** Pure reducer: folds one event into the run state. The same code drives live runs and replays. */
export function applyEvent(prev: RunState, event: RunEvent): RunState {
  const d = event.data;
  const ts = Date.parse(event.ts);
  const state = { ...prev, lastEventAt: ts };
  const agent = event.agent ?? "";

  switch (event.type) {
    case "run.started":
      return {
        ...state,
        status: "running",
        startedAt: ts,
        question: String(d.question ?? state.question),
        recheckOf: d.mode === "recheck" ? Number(d.watch_id) : null,
      };
    case "agent.started":
      return {
        ...state,
        agents: {
          ...state.agents,
          [agent]: {
            id: agent,
            task: String(d.task ?? ""),
            tier: (d.tier as string | undefined) ?? null,
            status: "active",
            model: null,
            costUsd: 0,
            latencyMs: null,
            searches: [],
            segments: [],
            sources: [],
            error: null,
          },
        },
      };
    case "intake.questions":
      return { ...state, intake: d as unknown as Intake };
    case "run.waiting":
      return { ...state, status: "waiting" };
    case "intake.answered":
      return {
        ...state,
        status: "running",
        answers: (d.answers as Record<string, string>) ?? {},
        answersSkipped: Boolean(d.skipped),
      };
    case "memory.used":
      return { ...state, remembered: (d.facts as ProfileFact[]) ?? [] };
    case "plan.ready":
      return { ...state, plan: (d.sub_questions as SubQuestion[]) ?? [] };
    case "search.started":
      return updateAgent(state, agent, (a) => ({
        searches: [...a.searches, { query: String(d.query ?? ""), status: "searching", results: [] }],
      }));
    case "search.results":
      return updateAgent(state, agent, (a) => {
        const searches = [...a.searches];
        const i = searches.findLastIndex((s) => s.query === d.query && s.status === "searching");
        const step: SearchStep = {
          query: String(d.query ?? ""),
          status: d.error ? "error" : "done",
          results: (d.results as Source[]) ?? [],
          error: (d.error as string | null) ?? null,
        };
        if (i >= 0) searches[i] = step;
        else searches.push(step);
        return { searches };
      });
    case "cost.updated":
      return {
        ...updateAgent(state, agent, (a) => ({
          model: String(d.model ?? a.model),
          costUsd: a.costUsd + Number(d.cost_usd ?? 0),
          latencyMs: Number(d.latency_ms ?? 0),
        })),
        costUsd: Number(d.run_total_usd ?? state.costUsd),
      };
    case "agent.finished":
      return updateAgent(state, agent, () => ({
        status: "done",
        segments: (d.segments as AnswerSegment[] | undefined) ?? [],
        sources: (d.sources as Source[] | undefined) ?? [],
      }));
    case "agent.failed":
      return updateAgent(state, agent, () => ({ status: "failed", error: String(d.error ?? "Failed") }));
    case "facts.checked":
      return { ...state, checks: (d.checks as AppliedCheck[]) ?? [] };
    case "decision.ready":
      return { ...state, decision: d as unknown as Decision };
    case "advocate.ready":
      return { ...state, advocate: d as unknown as Advocate };
    case "answer.ready":
      return { ...state, answer: d as unknown as FinalAnswer };
    case "watch.created":
      return { ...state, watchCreated: d as unknown as WatchCreated };
    case "recheck.result":
      return { ...state, recheck: d as unknown as RecheckResult };
    case "run.finished":
      return { ...state, status: "finished", finishedAt: ts, costUsd: Number(d.total_cost_usd ?? state.costUsd) };
    case "run.failed":
      return { ...state, status: "failed", finishedAt: ts, error: String(d.error ?? "Unknown error") };
    default:
      return state;
  }
}

export function totalSearches(state: RunState): number {
  return Object.values(state.agents).reduce((n, a) => n + a.searches.length, 0);
}

export function hostname(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** Government, education and public-health sites, marked "official" next to a source. */
export function isOfficial(url: string): boolean {
  const host = hostname(url).toLowerCase();
  return /(\.|^)(gov|edu|mil|int)(\.[a-z]{2})?$/.test(host) || /(\.|^)(nhs\.uk|europa\.eu|who\.int)$/.test(host);
}

/** Which option takes over, and which way the input has to move from where it is now. */
export function flipText(t: TippingPoint): { winner: string; direction: string } {
  return t.current > t.value
    ? { winner: t.winner_below, direction: "drops below" }
    : { winner: t.winner_above, direction: "rises above" };
}

/** Mirrors backend/app/engine/summary.py fmt(). */
export function formatValue(value: number, unit: Unit): string {
  const n = (digits: number) => value.toLocaleString("en-US", { maximumFractionDigits: digits });
  // Money puts the minus sign before the dollar sign: -$16,265, not $-16,265.
  const sign = value < 0 ? "-" : "";
  const money = (digits: number) =>
    `${sign}$${Math.abs(value).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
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
