"use client";

import { useCallback, useEffect, useState } from "react";

import { formatValue, type Alert, type Check, type Watch } from "@/lib/events";

const SCHEDULES: [number, string][] = [
  [1, "Daily"],
  [7, "Weekly"],
  [30, "Monthly"],
];

const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

const fmtGap = (w: { money: boolean }, value: number) => (w.money ? formatValue(value, "usd") : `${value} points`);

function answerLine(w: Watch): string {
  return w.winner ? `${w.winner} wins by ${fmtGap(w, w.margin)}` : "A tie";
}

/** Unread alerts, shown at the top of the page. */
export function AlertBanner({ alerts, onSeen }: { alerts: Alert[]; onSeen: () => void }) {
  if (alerts.length === 0) return null;
  return (
    <section
      role="alert"
      className="flex flex-col gap-2 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">
          {alerts.length === 1 ? "A saved decision changed" : `${alerts.length} saved decisions changed`}
        </h2>
        <button type="button" onClick={onSeen} className="text-xs underline">
          Mark as read
        </button>
      </div>
      <ul className="flex flex-col gap-1.5">
        {alerts.map((a) => (
          <li key={a.id}>
            <span className="font-medium">{a.title}:</span> {a.message}{" "}
            <span className="text-xs opacity-70">({fmtDate(a.checked_at)})</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CheckItem({ check, onOpenRun }: { check: Check; onOpenRun: (runId: string) => void }) {
  return (
    <li className="flex gap-2">
      <span
        aria-hidden
        className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
          check.error ? "bg-red-500" : check.alert ? "bg-amber-500" : "bg-emerald-500"
        }`}
      />
      <div className="flex-1">
        <p>
          <span className="text-zinc-500">{fmtDate(check.checked_at)}</span>
          {check.alert && (
            <span className="ml-1.5 rounded bg-amber-100 px-1.5 text-[11px] font-medium text-amber-900 dark:bg-amber-900 dark:text-amber-100">
              alert
            </span>
          )}{" "}
          {check.message}
        </p>
        <p className="text-xs text-zinc-500">
          ${check.cost_usd.toFixed(3)}
          {check.error && ` · ${check.error}`}
          {check.run_id && (
            <>
              {" · "}
              <button type="button" onClick={() => onOpenRun(check.run_id!)} className="text-blue-600 hover:underline dark:text-blue-400">
                See it on the map
              </button>
            </>
          )}
        </p>
      </div>
    </li>
  );
}

function WatchCard({
  watch,
  apiUrl,
  busy,
  onChanged,
  onCheck,
  onOpenRun,
}: {
  watch: Watch;
  apiUrl: string;
  busy: boolean;
  onChanged: () => void;
  onCheck: (watch: Watch) => void;
  onOpenRun: (runId: string) => void;
}) {
  const [error, setError] = useState<string | null>(null);

  async function send(path: string, init: RequestInit) {
    setError(null);
    const res = await fetch(`${apiUrl}${path}`, init).catch(() => null);
    if (!res || !res.ok) setError("Could not save that change. Is the backend running?");
    onChanged();
  }
  const patch = (body: object) =>
    send(`/watches/${watch.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

  return (
    <li className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-medium">{watch.title}</h3>
          <p className="text-sm text-zinc-500">{watch.question}</p>
        </div>
        <p className="text-sm font-medium">{answerLine(watch)}</p>
      </div>

      <div className="text-sm">
        <p className="text-zinc-500">Re-checked each time:</p>
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {watch.watched.map((w) => (
            <li key={w.key}>
              {w.label}: <span className="font-medium">{formatValue(w.value, w.unit)}</span>
            </li>
          ))}
        </ul>
        <p className="mt-1 text-xs text-zinc-500">
          Alerts when the answer flips, or the gap moves by {fmtGap(watch, watch.threshold)} or more.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-1.5">
          <span className="text-zinc-500">Re-check</span>
          <select
            value={watch.every_days}
            onChange={(e) => void patch({ every_days: Number(e.target.value) })}
            className="h-8 rounded border border-zinc-300 bg-white px-1 dark:border-zinc-700 dark:bg-zinc-900"
          >
            {SCHEDULES.map(([days, label]) => (
              <option key={days} value={days}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <span className="text-zinc-500">
          {watch.active ? `Next: ${fmtDate(watch.next_check_at)}` : "Paused"}
          {watch.last_checked_at && ` · Last: ${fmtDate(watch.last_checked_at)}`}
        </span>
        <div className="ml-auto flex gap-3">
          <button
            type="button"
            disabled={busy}
            onClick={() => onCheck(watch)}
            className="rounded-md bg-zinc-900 px-3 py-1 text-white disabled:opacity-60 dark:bg-zinc-100 dark:text-zinc-900"
          >
            Check now
          </button>
          <button type="button" onClick={() => void patch({ active: !watch.active })} className="text-zinc-600 hover:underline dark:text-zinc-400">
            {watch.active ? "Pause" : "Resume"}
          </button>
          <button
            type="button"
            onClick={() => {
              if (window.confirm(`Stop keeping track of "${watch.title}"? Its check history is deleted too.`))
                void send(`/watches/${watch.id}`, { method: "DELETE" });
            }}
            className="text-red-600 hover:underline dark:text-red-400"
          >
            Stop tracking
          </button>
        </div>
      </div>

      {watch.checks.length > 0 ? (
        <ol className="flex flex-col gap-2 border-t border-zinc-200 pt-3 text-sm dark:border-zinc-800">
          {watch.checks.map((c) => (
            <CheckItem key={c.id} check={c} onOpenRun={onOpenRun} />
          ))}
        </ol>
      ) : (
        <p className="text-xs text-zinc-500">No re-checks yet. Saved {fmtDate(watch.created_at)}.</p>
      )}
      {error && <p className="text-xs text-red-600">{error}</p>}
    </li>
  );
}

/** Keep track: saved decisions, their re-check history, and controls. */
export default function TrackPanel({
  apiUrl,
  refreshKey,
  busy,
  onCheckStarted,
  onOpenRun,
  onAlerts,
}: {
  apiUrl: string;
  refreshKey: unknown;
  busy: boolean;
  onCheckStarted: (runId: string, question: string) => void;
  onOpenRun: (runId: string) => void;
  onAlerts: (alerts: Alert[]) => void;
}) {
  const [watches, setWatches] = useState<Watch[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [w, a] = await Promise.all([fetch(`${apiUrl}/watches`), fetch(`${apiUrl}/alerts`)]);
      if (w.ok) setWatches((await w.json()) as Watch[]);
      if (a.ok) onAlerts((await a.json()) as Alert[]);
    } catch {
      // Backend down: keep what we have.
    }
  }, [apiUrl, onAlerts]);

  useEffect(() => {
    void load(); // eslint-disable-line react-hooks/set-state-in-effect
    // Scheduled re-checks run in the background, so look for new alerts every minute.
    const id = setInterval(() => void load(), 60_000);
    return () => clearInterval(id);
  }, [load, refreshKey]);

  async function check(watch: Watch) {
    setError(null);
    const res = await fetch(`${apiUrl}/watches/${watch.id}/check`, { method: "POST" }).catch(() => null);
    if (!res || !res.ok) {
      const body = res ? await res.json().catch(() => ({})) : {};
      setError(typeof body.detail === "string" ? body.detail : "Could not start the re-check.");
      return;
    }
    const { run_id } = (await res.json()) as { run_id: string };
    onCheckStarted(run_id, `Re-check: ${watch.title}`);
  }

  return (
    <section className="flex flex-col gap-3">
      <div>
        <h2 className="text-lg font-medium">Keep track</h2>
        <p className="text-sm text-zinc-500">
          Saved decisions are re-checked on a schedule while the app is running. Only the inputs that matter most are
          researched again (a few cents each time), and code decides whether the answer changed.
        </p>
      </div>
      {watches.length === 0 ? (
        <p className="text-sm text-zinc-500">
          Nothing saved yet. After a decision, click &quot;Keep track of this decision&quot;, or ask something like
          &quot;Watch my refinance opportunity&quot;.
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {watches.map((w) => (
            <WatchCard
              key={w.id}
              watch={w}
              apiUrl={apiUrl}
              busy={busy}
              onChanged={() => void load()}
              onCheck={(x) => void check(x)}
              onOpenRun={onOpenRun}
            />
          ))}
        </ul>
      )}
      {error && <p className="text-sm text-red-600">{error}</p>}
    </section>
  );
}

/** Under a finished decision: save it so the agent keeps checking it. */
export function KeepTrackButton({ apiUrl, runId, onSaved }: { apiUrl: string; runId: string; onSaved: () => void }) {
  const [state, setState] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setState("saving");
    setError(null);
    const res = await fetch(`${apiUrl}/watches`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: runId }),
    }).catch(() => null);
    if (res && (res.ok || res.status === 409)) {
      setState("saved");
      onSaved();
      return;
    }
    const body = res ? await res.json().catch(() => ({})) : {};
    setError(typeof body.detail === "string" ? body.detail : "Could not save. Is the backend running?");
    setState("idle");
  }

  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <button
        type="button"
        disabled={state !== "idle"}
        onClick={() => void save()}
        className="rounded-lg border border-zinc-300 px-3 py-1.5 hover:bg-zinc-100 disabled:opacity-60 dark:border-zinc-700 dark:hover:bg-zinc-800"
      >
        {state === "saved" ? "Saved to Keep track" : state === "saving" ? "Saving…" : "Keep track of this decision"}
      </button>
      <span className="text-zinc-500">
        {state === "saved"
          ? "It will be re-checked weekly. Change that below, under Keep track."
          : "Re-checks the key figures on a schedule and alerts you if the answer changes."}
      </span>
      {error && <span className="text-red-600">{error}</span>}
    </div>
  );
}
