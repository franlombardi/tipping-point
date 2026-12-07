"use client";

import { useEffect, useReducer, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import {
  EVENT_TYPES,
  answerMarkdown,
  applyEvent,
  initialRunState,
  type RunEvent,
  type RunState,
} from "@/lib/events";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const EXAMPLES = [
  "Should I lease or buy an EV in Georgia?",
  "How does the Fed set interest rates?",
  "Is it worth refinancing a 7% mortgage right now?",
];

type Action = { kind: "reset"; question: string } | { kind: "event"; event: RunEvent } | { kind: "error"; message: string };

function reducer(state: RunState, action: Action): RunState {
  if (action.kind === "reset") return { ...initialRunState, status: "starting", question: action.question };
  if (action.kind === "error") return { ...state, status: "failed", error: action.message };
  return applyEvent(state, action.event);
}

function useElapsed(state: RunState): number {
  // Starts at 0 and is only updated from a timer, so the clock is never read during render.
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (state.status !== "running") return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [state.status]);
  if (!state.startedAt) return 0;
  return Math.max(0, ((state.finishedAt ?? now) - state.startedAt) / 1000);
}

export default function Home() {
  const [question, setQuestion] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [state, dispatch] = useReducer(reducer, initialRunState);
  const sourceRef = useRef<EventSource | null>(null);
  const elapsed = useElapsed(state);
  const busy = state.status === "starting" || state.status === "running";

  useEffect(() => () => sourceRef.current?.close(), []);

  async function start(q: string) {
    const trimmed = q.trim();
    if (trimmed.length < 3) {
      setInputError("Type a question first (at least 3 characters).");
      return;
    }
    setInputError(null);
    sourceRef.current?.close();
    dispatch({ kind: "reset", question: trimmed });
    try {
      const res = await fetch(`${API_URL}/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: trimmed }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
      }
      const { run_id } = (await res.json()) as { run_id: string };
      const source = new EventSource(`${API_URL}/runs/${run_id}/events`);
      sourceRef.current = source;
      for (const type of EVENT_TYPES) {
        source.addEventListener(type, (e) => {
          const event = JSON.parse((e as MessageEvent).data) as RunEvent;
          dispatch({ kind: "event", event });
          if (type === "run.finished" || type === "run.failed") source.close();
        });
      }
      source.onerror = () => {
        if (source.readyState === EventSource.CLOSED) return;
        source.close();
        dispatch({ kind: "error", message: "Lost connection to the backend." });
      };
    } catch (err) {
      dispatch({
        kind: "error",
        message: err instanceof Error ? err.message : "Backend not reachable. Is it running on port 8000?",
      });
    }
  }

  const answer = state.segments ? answerMarkdown(state.segments) : null;

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 p-6 sm:p-10">
      <header>
        <h1 className="text-2xl font-medium">Decision Agent</h1>
        <p className="text-zinc-600 dark:text-zinc-400">
          Ask a question. A researcher agent searches the web and answers with sources. You see every step live.
        </p>
      </header>

      <form
        className="flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void start(question);
        }}
      >
        <div className="flex gap-2">
          <input
            aria-label="Your question"
            className="h-11 flex-1 rounded-lg border border-zinc-300 bg-white px-3 outline-none focus:border-zinc-500 dark:border-zinc-700 dark:bg-zinc-900"
            placeholder="Should I lease or buy an EV in Georgia?"
            value={question}
            onChange={(e) => {
              setQuestion(e.target.value);
              setInputError(null);
            }}
            maxLength={500}
          />
          <button
            type="submit"
            disabled={busy}
            className="h-11 rounded-lg bg-zinc-900 px-5 text-white disabled:opacity-60 dark:bg-zinc-100 dark:text-zinc-900"
          >
            {busy ? "Researching…" : "Research"}
          </button>
        </div>
        {inputError && <p className="text-sm text-red-600">{inputError}</p>}
        <div className="flex flex-wrap gap-2 text-sm">
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              disabled={busy}
              onClick={() => {
                setQuestion(ex);
                void start(ex);
              }}
              className="rounded-full border border-zinc-300 px-3 py-1 text-zinc-700 hover:bg-zinc-100 disabled:opacity-60 dark:border-zinc-700 dark:text-zinc-300 dark:hover:bg-zinc-800"
            >
              {ex}
            </button>
          ))}
        </div>
      </form>

      {state.status !== "idle" && (
        <>
          <section className="grid grid-cols-3 gap-3">
            <Metric label="Time" value={`${elapsed.toFixed(0)}s`} />
            <Metric label="Searches" value={String(state.steps.length || state.searches)} />
            <Metric label="Cost" value={`$${state.costUsd.toFixed(3)}`} />
          </section>

          <section className="rounded-xl border border-zinc-200 p-4 dark:border-zinc-800">
            <h2 className="mb-3 font-medium">What the agent is doing</h2>
            <ol className="flex flex-col gap-2 text-sm">
              <StepRow done={state.status !== "starting"} label="Question received" />
              {state.steps.map((step, i) => (
                <li key={i} className="flex flex-col gap-1">
                  <div className="flex items-center gap-2">
                    <Dot status={step.status === "searching" ? "active" : step.status === "error" ? "error" : "done"} />
                    <span>
                      Searching <span className="font-medium">“{step.query}”</span>
                    </span>
                  </div>
                  {step.status === "done" && (
                    <p className="ml-5 text-zinc-500">
                      {step.results.length} results
                      {step.results.length > 0 && `: ${step.results.slice(0, 3).map((r) => hostname(r.url)).join(", ")}${step.results.length > 3 ? "…" : ""}`}
                    </p>
                  )}
                  {step.status === "error" && <p className="ml-5 text-red-600">Search failed: {step.error}</p>}
                </li>
              ))}
              {state.status === "running" && state.liveText && !state.segments && (
                <StepRow done={false} label="Writing the answer" />
              )}
              {state.segments && <StepRow done label="Answer ready, with sources" />}
            </ol>
          </section>

          {state.error && (
            <section className="rounded-xl border border-red-300 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
              {state.error}
            </section>
          )}

          {(answer || state.liveText) && (
            <section className="rounded-xl border border-zinc-200 p-5 dark:border-zinc-800">
              <h2 className="mb-3 font-medium">Answer</h2>
              <div className="prose-answer text-[15px] leading-7">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    a: ({ href, children }) => (
                      <a href={href} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline dark:text-blue-400">
                        {children}
                      </a>
                    ),
                  }}
                >
                  {answer ? answer.markdown : state.liveText}
                </ReactMarkdown>
              </div>
              {answer && answer.cited.length > 0 && (
                <div className="mt-5 border-t border-zinc-200 pt-3 text-sm dark:border-zinc-800">
                  <h3 className="mb-2 font-medium">Sources</h3>
                  <ol className="flex flex-col gap-1">
                    {answer.cited.map((c, i) => (
                      <li key={c.url}>
                        <span className="text-zinc-500">[{i + 1}]</span>{" "}
                        <a href={c.url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline dark:text-blue-400">
                          {c.title}
                        </a>{" "}
                        <span className="text-zinc-500">({hostname(c.url)})</span>
                      </li>
                    ))}
                  </ol>
                </div>
              )}
              {state.model && <p className="mt-3 text-xs text-zinc-500">Model: {state.model}</p>}
            </section>
          )}
        </>
      )}
    </main>
  );
}

function hostname(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-zinc-100 px-4 py-3 dark:bg-zinc-900">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="text-xl font-medium tabular-nums">{value}</div>
    </div>
  );
}

function Dot({ status }: { status: "active" | "done" | "error" }) {
  const color =
    status === "active" ? "bg-amber-500 animate-pulse" : status === "error" ? "bg-red-500" : "bg-emerald-500";
  return <span aria-hidden className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${color}`} />;
}

function StepRow({ done, label }: { done: boolean; label: string }) {
  return (
    <li className="flex items-center gap-2">
      <Dot status={done ? "done" : "active"} />
      <span>{label}</span>
    </li>
  );
}
