"use client";

import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";

import AdvocateCard from "@/components/AdvocateCard";
import AnswerView from "@/components/AnswerView";
import ClarifyingQuestions from "@/components/ClarifyingQuestions";
import DecisionView from "@/components/DecisionView";
import ModelSettings, { type Setup } from "@/components/ModelSettings";
import NodeDetails from "@/components/NodeDetails";
import ProfilePanel from "@/components/ProfilePanel";
import RecentRuns, { type RunSummary } from "@/components/RecentRuns";
import ThinkingMap from "@/components/ThinkingMap";
import TrackPanel, { AlertBanner, KeepTrackButton } from "@/components/TrackPanel";
import UnderstandView from "@/components/UnderstandView";
import {
  EVENT_TYPES,
  applyEvent,
  initialRunState,
  totalSearches,
  type Alert,
  type RunEvent,
  type RunState,
} from "@/lib/events";
import { buildGraph } from "@/lib/graph";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const EXAMPLES = [
  "Should I lease or buy an EV in Georgia?",
  "How does the Fed set interest rates?",
  "Is it worth refinancing a 7% mortgage right now?",
];

type Action =
  | { kind: "reset"; question: string; replay: boolean; runId: string | null }
  | { kind: "event"; event: RunEvent }
  | { kind: "error"; message: string };

function reducer(state: RunState, action: Action): RunState {
  if (action.kind === "reset")
    return { ...initialRunState, status: "starting", question: action.question, replay: action.replay, runId: action.runId };
  if (action.kind === "error") return { ...state, status: "failed", error: action.message };
  return applyEvent({ ...state, runId: action.event.run_id }, action.event);
}

function useElapsed(state: RunState): number {
  // The clock is only read inside a timer, never during render.
  const [now, setNow] = useState(0);
  const live = !state.replay && (state.status === "running" || state.status === "waiting");
  useEffect(() => {
    if (!live) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [live]);
  if (!state.startedAt) return 0;
  const end = state.finishedAt ?? (state.replay ? state.lastEventAt : now) ?? state.startedAt;
  return Math.max(0, (end - state.startedAt) / 1000);
}

async function errorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => ({}));
  return typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`;
}

export default function Home() {
  const [question, setQuestion] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [state, dispatch] = useReducer(reducer, initialRunState);
  const [selected, setSelected] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [trackVersion, setTrackVersion] = useState(0);
  const sourceRef = useRef<EventSource | null>(null);
  const elapsed = useElapsed(state);
  // A replay never blocks starting a new run.
  const busy =
    !state.replay && (state.status === "starting" || state.status === "running" || state.status === "waiting");

  useEffect(() => () => sourceRef.current?.close(), []);

  // Refresh the saved runs on load and whenever a run ends.
  const finished = state.status === "finished" || state.status === "failed";
  useEffect(() => {
    let cancelled = false;
    fetch(`${API_URL}/runs`)
      .then((res) => (res.ok ? (res.json() as Promise<RunSummary[]>) : null))
      .then((data) => {
        if (!cancelled && data) setRuns(data);
      })
      .catch(() => {
        // The backend is down; the start button reports that.
      });
    return () => {
      cancelled = true;
    };
  }, [finished]);

  const openStream = useCallback((runId: string, replay: boolean) => {
    const source = new EventSource(`${API_URL}/runs/${runId}/events${replay ? "?replay=true" : ""}`);
    sourceRef.current = source;
    for (const type of EVENT_TYPES) {
      source.addEventListener(type, (e) => {
        dispatch({ kind: "event", event: JSON.parse((e as MessageEvent).data) as RunEvent });
        if (type === "run.finished" || type === "run.failed") source.close();
      });
    }
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) return;
      source.close();
      dispatch({ kind: "error", message: "Lost connection to the backend." });
    };
  }, []);

  async function start(q: string) {
    const trimmed = q.trim();
    if (trimmed.length < 3) {
      setInputError("Type a question first (at least 3 characters).");
      return;
    }
    setInputError(null);
    setSelected(null);
    sourceRef.current?.close();
    dispatch({ kind: "reset", question: trimmed, replay: false, runId: null });
    try {
      const res = await fetch(`${API_URL}/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: trimmed, ...(setup ?? {}) }),
      });
      if (!res.ok) throw new Error(await errorMessage(res));
      const { run_id } = (await res.json()) as { run_id: string };
      openStream(run_id, false);
    } catch (err) {
      dispatch({
        kind: "error",
        message: err instanceof Error ? err.message : "Backend not reachable. Is it running on port 8000?",
      });
    }
  }

  /** Show a run on the map: live if it is still running, else replayed step by step. */
  function openRun(runId: string, question: string, live: boolean) {
    sourceRef.current?.close();
    setSelected(null);
    dispatch({ kind: "reset", question, replay: !live, runId });
    openStream(runId, !live);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function markAlertsSeen() {
    await fetch(`${API_URL}/alerts/seen`, { method: "POST" }).catch(() => null);
    setAlerts([]);
    setTrackVersion((v) => v + 1);
  }

  function replay(run: RunSummary) {
    sourceRef.current?.close();
    setSelected(null);
    setQuestion(run.question);
    dispatch({ kind: "reset", question: run.question, replay: true, runId: run.id });
    openStream(run.id, true);
  }

  async function submitAnswers(answers: Record<string, string>) {
    if (!state.runId) return;
    const res = await fetch(`${API_URL}/runs/${state.runId}/answers`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    });
    if (!res.ok) dispatch({ kind: "error", message: await errorMessage(res) });
  }

  const graph = useMemo(() => buildGraph(state, selected), [state, selected]);
  const showQuestions = state.status === "waiting" && !state.replay && state.intake;
  const sensitiveKind = state.intake?.sensitive_kind ?? "none";

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 p-6 sm:p-8">
      <header>
        <h1 className="text-2xl font-medium">Decision Agent</h1>
        <p className="text-zinc-600 dark:text-zinc-400">
          Ask a question. A team of AI agents asks about your situation, splits the question, researches the parts in
          parallel and writes a cited answer. Watch every step on the map.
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
            {busy ? "Working…" : "Research"}
          </button>
        </div>
        {inputError && <p className="text-sm text-red-600">{inputError}</p>}
        <ModelSettings apiUrl={API_URL} value={setup} onChange={setSetup} disabled={busy} />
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

      <AlertBanner alerts={alerts} onSeen={() => void markAlertsSeen()} />

      {state.status !== "idle" && (
        <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Metric label="Time" value={`${elapsed.toFixed(0)}s`} />
          <Metric label="Agents" value={String(Object.keys(state.agents).length)} />
          <Metric label="Searches" value={String(totalSearches(state))} />
          <Metric label="Cost" value={`$${state.costUsd.toFixed(3)}`} />
        </section>
      )}

      {state.error && (
        <section className="rounded-xl border border-red-300 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          {state.error}
        </section>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <section className="h-[620px] overflow-hidden rounded-xl border border-zinc-200 dark:border-zinc-800">
          {state.status === "idle" ? (
            <div className="flex h-full items-center justify-center p-8 text-center text-sm text-zinc-500">
              The thinking map appears here. Each box is an agent or a web search. Click one to see what it did.
            </div>
          ) : (
            <ThinkingMap nodes={graph.nodes} edges={graph.edges} onSelect={setSelected} />
          )}
        </section>

        <aside className="flex flex-col gap-4">
          {state.replay && state.status !== "idle" && (
            <p className="rounded-lg bg-zinc-100 px-3 py-2 text-sm text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
              Replaying a saved run{state.status === "finished" || state.status === "failed" ? " (done)" : "…"}
            </p>
          )}
          {state.remembered.length > 0 && (
            <div className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-100">
              <p className="font-medium">Using what you told me before</p>
              <ul className="list-disc pl-5">
                {state.remembered.map((f) => (
                  <li key={f.id}>
                    {f.question}: <span className="font-medium">{f.answer}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {showQuestions && state.intake && <ClarifyingQuestions intake={state.intake} onSubmit={submitAnswers} />}
          {selected ? (
            <NodeDetails state={state} nodeId={selected} />
          ) : (
            state.status !== "idle" &&
            !showQuestions && <p className="text-sm text-zinc-500">Click any box on the map to see its details.</p>
          )}
          <RecentRuns runs={runs} activeId={state.runId} disabled={busy} onReplay={(id) => {
            const run = runs.find((r) => r.id === id);
            if (run) replay(run);
          }} />
          <ProfilePanel apiUrl={API_URL} refreshKey={finished} />
        </aside>
      </div>

      {state.recheck && (
        <section
          className={`rounded-xl border p-4 text-sm ${
            state.recheck.alert
              ? "border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/50"
              : "border-zinc-200 dark:border-zinc-800"
          }`}
        >
          <h2 className="mb-1 font-medium">{state.recheck.alert ? "Alert: re-check result" : "Re-check result"}</h2>
          <p>{state.recheck.message}</p>
        </section>
      )}
      {state.watchCreated && (
        <p className="rounded-lg bg-zinc-100 px-3 py-2 text-sm text-zinc-700 dark:bg-zinc-900 dark:text-zinc-300">
          {state.watchCreated.watch_id
            ? `Saved to Keep track. First re-check on ${new Date(state.watchCreated.next_check_at ?? "").toLocaleDateString("en-US", { month: "short", day: "numeric" })}.`
            : `Not saved to Keep track: ${state.watchCreated.reason}`}
        </p>
      )}
      {state.decision && <DecisionView key={state.runId} decision={state.decision} checks={state.checks} />}
      {state.decision &&
        state.status === "finished" &&
        state.runId &&
        state.recheckOf === null &&
        !state.watchCreated && (
          <KeepTrackButton
            key={`track-${state.runId}`}
            apiUrl={API_URL}
            runId={state.runId}
            onSaved={() => setTrackVersion((v) => v + 1)}
          />
        )}
      {state.decision && state.status === "finished" && state.runId && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <a
            href={`${API_URL}/runs/${state.runId}/share`}
            download
            className="rounded-lg border border-zinc-300 px-3 py-1.5 hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
          >
            Share as a web page
          </a>
          <span className="text-zinc-500">
            Downloads one file with the sliders, sources and devil&apos;s advocate. It opens in any browser, without this app.
          </span>
        </div>
      )}
      {state.advocate && state.decision && <AdvocateCard advocate={state.advocate} sources={state.decision.sources} />}
      {state.answer &&
        (state.intake?.mode === "understand" ? (
          <UnderstandView final={state.answer} kind={sensitiveKind} />
        ) : (
          <AnswerView final={state.answer} kind={sensitiveKind} />
        ))}

      <TrackPanel
        apiUrl={API_URL}
        refreshKey={`${finished}-${trackVersion}`}
        busy={busy}
        onCheckStarted={(runId, q) => openRun(runId, q, true)}
        onOpenRun={(runId) => openRun(runId, "", false)}
        onAlerts={setAlerts}
      />
    </main>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-zinc-100 px-4 py-3 dark:bg-zinc-900">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="text-xl font-medium tabular-nums">{value}</div>
    </div>
  );
}
