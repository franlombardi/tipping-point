// Mirrors backend/app/runs.py and backend/app/providers/base.py.

export type Source = { url: string; title: string; page_age?: string | null };
export type Citation = { url: string; title: string; cited_text: string };
export type AnswerSegment = { text: string; citations: Citation[] };

export type RunEvent = {
  run_id: string;
  seq: number;
  ts: string;
  type:
    | "run.started"
    | "agent.started"
    | "search.started"
    | "search.results"
    | "answer.delta"
    | "cost.updated"
    | "agent.finished"
    | "run.finished"
    | "run.failed";
  agent: string | null;
  data: Record<string, unknown>;
};

export const EVENT_TYPES: RunEvent["type"][] = [
  "run.started",
  "agent.started",
  "search.started",
  "search.results",
  "answer.delta",
  "cost.updated",
  "agent.finished",
  "run.finished",
  "run.failed",
];

export type Step = {
  query: string;
  status: "searching" | "done" | "error";
  results: Source[];
  error?: string | null;
};

export type RunState = {
  status: "idle" | "starting" | "running" | "finished" | "failed";
  question: string;
  startedAt: number | null;
  finishedAt: number | null;
  steps: Step[];
  liveText: string;
  segments: AnswerSegment[] | null;
  sources: Source[];
  costUsd: number;
  searches: number;
  model: string | null;
  error: string | null;
};

export const initialRunState: RunState = {
  status: "idle",
  question: "",
  startedAt: null,
  finishedAt: null,
  steps: [],
  liveText: "",
  segments: null,
  sources: [],
  costUsd: 0,
  searches: 0,
  model: null,
  error: null,
};

/** Pure reducer: folds one event into the run state. Easy to test and to replay. */
export function applyEvent(state: RunState, event: RunEvent): RunState {
  const d = event.data;
  switch (event.type) {
    case "run.started":
      return { ...state, status: "running", startedAt: Date.parse(event.ts) };
    case "search.started":
      return {
        ...state,
        steps: [...state.steps, { query: String(d.query ?? ""), status: "searching", results: [] }],
      };
    case "search.results": {
      const steps = [...state.steps];
      const i = steps.findLastIndex((s) => s.query === d.query && s.status === "searching");
      const update: Step = {
        query: String(d.query ?? ""),
        status: d.error ? "error" : "done",
        results: (d.results as Source[]) ?? [],
        error: (d.error as string | null) ?? null,
      };
      if (i >= 0) steps[i] = update;
      else steps.push(update);
      return { ...state, steps };
    }
    case "answer.delta":
      return { ...state, liveText: state.liveText + String(d.text ?? "") };
    case "cost.updated": {
      const usage = d.usage as { web_searches?: number } | undefined;
      return {
        ...state,
        costUsd: state.costUsd + Number(d.cost_usd ?? 0),
        searches: state.searches + (usage?.web_searches ?? 0),
        model: String(d.model ?? state.model),
      };
    }
    case "agent.finished":
      return {
        ...state,
        segments: (d.segments as AnswerSegment[]) ?? [],
        sources: (d.sources as Source[]) ?? [],
      };
    case "run.finished":
      return { ...state, status: "finished", finishedAt: Date.parse(event.ts) };
    case "run.failed":
      return {
        ...state,
        status: "failed",
        finishedAt: Date.parse(event.ts),
        error: String(d.error ?? "Unknown error"),
      };
    default:
      return state;
  }
}

/** Builds markdown with numbered citation links, numbering sources by first use. */
export function answerMarkdown(segments: AnswerSegment[]): {
  markdown: string;
  cited: Citation[];
} {
  const cited: Citation[] = [];
  const indexOf = (url: string) => cited.findIndex((c) => c.url === url);
  const markdown = segments
    .map((seg) => {
      const markers = seg.citations
        .map((c) => {
          let i = indexOf(c.url);
          if (i < 0) {
            cited.push(c);
            i = cited.length - 1;
          }
          return `[[${i + 1}]](${c.url})`;
        })
        .filter((m, i, all) => all.indexOf(m) === i)
        .join("");
      return seg.text + markers;
    })
    .join("");
  return { markdown, cited };
}
