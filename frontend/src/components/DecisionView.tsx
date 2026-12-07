"use client";

import { useRef, useState } from "react";

import {
  formatValue,
  hostname,
  type Analysis,
  type AppliedCheck,
  type Confidence,
  type Decision,
  type DecisionSpec,
  type Evaluation,
  flipText,
} from "@/lib/events";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const CONFIDENCE: Record<Confidence, { label: string; style: string; explain: string }> = {
  verified: {
    label: "Verified",
    style: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
    explain: "An official or primary source states this number.",
  },
  likely: {
    label: "Likely",
    style: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300",
    explain: "A reputable source supports it.",
  },
  uncertain: {
    label: "Uncertain",
    style: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
    explain: "Sources don't fully support it, disagree, or may be out of date.",
  },
  user: {
    label: "You said",
    style: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-300",
    explain: "From your answers.",
  },
  assumed: {
    label: "Assumed",
    style: "bg-zinc-200 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300",
    explain: "A typical value nobody researched. Adjust it to your situation.",
  },
};

function money(spec: DecisionSpec): boolean {
  return spec.template !== "weighted";
}

function resultSentence(ev: Evaluation, spec: DecisionSpec): string {
  if (ev.winner < 0) return "It's a tie.";
  const winner = ev.options[ev.winner].name;
  if (!money(spec)) {
    const [a, b] = ev.options.map((o) => o.total.toFixed(0));
    return `${winner} scores higher: ${a} vs ${b} out of 100.`;
  }
  const amount = formatValue(ev.margin, "usd");
  return ev.better === "lower"
    ? `${winner} costs ${amount} less (${ev.metric.toLowerCase()}).`
    : `${winner} is worth ${amount} more (${ev.metric.toLowerCase()}).`;
}

/**
 * The live decision model. Sliders change inputs; the backend's decision engine (tested code)
 * recomputes. The browser never does the math itself, so there is one source of truth.
 */
export default function DecisionView({ decision, checks }: { decision: Decision; checks: AppliedCheck[] | null }) {
  const [spec, setSpec] = useState<DecisionSpec>(decision.spec);
  const [analysis, setAnalysis] = useState<Analysis>(decision.analysis);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef(0);
  const sources = new Map(decision.sources.map((s) => [s.id, s]));
  const changed = spec.variables.some((v, i) => v.value !== decision.spec.variables[i]?.value);
  const ev = analysis.evaluation;
  const unit = money(spec) ? "usd" : "score";
  const maxSwing = Math.max(...analysis.sensitivity.map((s) => s.swing), 1);

  function recompute(next: DecisionSpec) {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      const request = ++latest.current;
      try {
        const res = await fetch(`${API_URL}/recompute`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(next),
        });
        if (!res.ok) throw new Error(`Recompute failed (${res.status})`);
        const result = (await res.json()) as Analysis;
        if (request === latest.current) {
          setAnalysis(result);
          setError(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Recompute failed");
      }
    }, 120);
  }

  function setValue(key: string, value: number) {
    const next = { ...spec, variables: spec.variables.map((v) => (v.key === key ? { ...v, value } : v)) };
    setSpec(next);
    recompute(next);
  }

  function reset() {
    if (timer.current) clearTimeout(timer.current);
    latest.current++;
    setSpec(decision.spec);
    setAnalysis(decision.analysis);
    setError(null);
  }

  const corrected = checks?.filter((c) => c.before !== c.after).length ?? 0;

  return (
    <section className="flex flex-col gap-5 rounded-xl border border-zinc-200 p-5 dark:border-zinc-800">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xs uppercase tracking-wide text-zinc-500">Decision model · computed by tested code</h2>
          <p className="text-lg font-medium leading-snug">{resultSentence(ev, spec)}</p>
        </div>
        {changed && (
          <button
            type="button"
            onClick={reset}
            className="h-8 rounded-lg border border-zinc-300 px-3 text-sm dark:border-zinc-700"
          >
            Reset to researched values
          </button>
        )}
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}

      <div className="grid gap-3 sm:grid-cols-2">
        {ev.options.map((o, i) => (
          <div
            key={o.name}
            className={`rounded-lg border p-3 ${
              i === ev.winner ? "border-emerald-400 bg-emerald-50/50 dark:bg-emerald-950/30" : "border-zinc-200 dark:border-zinc-800"
            }`}
          >
            <div className="flex items-baseline justify-between">
              <span className="font-medium">{o.name}</span>
              <span className="text-lg font-medium tabular-nums">
                {money(spec) ? formatValue(o.total, unit) : `${o.total.toFixed(0)} / 100`}
              </span>
            </div>
            <ul className="mt-2 flex flex-col gap-0.5 text-sm text-zinc-600 dark:text-zinc-400">
              {o.breakdown.map((item) => (
                <li key={item.label} className="flex justify-between gap-3">
                  <span>{item.label}</span>
                  <span className="tabular-nums">{money(spec) ? formatValue(item.amount, unit) : item.amount.toFixed(1)}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <div>
          <h3 className="mb-2 font-medium">Tipping points</h3>
          {analysis.tipping_points.length === 0 ? (
            <p className="text-sm text-zinc-500">None. The answer holds across every slider&apos;s range.</p>
          ) : (
            <ul className="flex flex-col gap-1.5 text-sm">
              {analysis.tipping_points.slice(0, 5).map((t) => {
                const flip = flipText(t);
                return (
                  <li key={t.key}>
                    <span className="font-medium">{flip.winner}</span> wins if {t.label.toLowerCase()} {flip.direction}{" "}
                    <span className="font-medium">{formatValue(t.value, t.unit)}</span>{" "}
                    <span className="text-zinc-500">(now {formatValue(t.current, t.unit)})</span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div>
          <h3 className="mb-2 font-medium">What matters most</h3>
          <ul className="flex flex-col gap-1.5 text-sm">
            {analysis.sensitivity.map((s) => (
              <li key={s.key}>
                <div className="flex justify-between gap-2">
                  <span className="truncate">{s.label}</span>
                  <span className="shrink-0 text-zinc-500 tabular-nums">
                    ±{money(spec) ? formatValue(s.swing / 2, "usd") : (s.swing / 2).toFixed(1)}
                  </span>
                </div>
                <div className="h-1.5 rounded bg-zinc-100 dark:bg-zinc-800">
                  <div className="h-1.5 rounded bg-zinc-500" style={{ width: `${(s.swing / maxSwing) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div>
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="font-medium">Your numbers</h3>
          {checks && (
            <p className="text-xs text-zinc-500">
              Fact-checker: {checks.filter((c) => c.verdict === "verified").length} verified,{" "}
              {checks.filter((c) => c.verdict === "likely").length} likely,{" "}
              {checks.filter((c) => c.verdict === "uncertain").length} uncertain
              {corrected > 0 && `, ${corrected} corrected`}
            </p>
          )}
        </div>
        <ul className="grid gap-x-6 gap-y-3 md:grid-cols-2">
          {spec.variables.map((v) => {
            const c = CONFIDENCE[v.confidence];
            return (
              <li key={v.key} className="flex flex-col gap-1">
                <div className="flex items-center justify-between gap-2 text-sm">
                  <label htmlFor={`v-${v.key}`} className="truncate" title={v.help || v.label}>
                    {v.label}
                  </label>
                  <span className="shrink-0 font-medium tabular-nums">{formatValue(v.value, v.unit)}</span>
                </div>
                <input
                  id={`v-${v.key}`}
                  type="range"
                  min={v.min}
                  max={v.max}
                  step={v.step}
                  value={v.value}
                  onChange={(e) => setValue(v.key, Number(e.target.value))}
                  className="w-full accent-zinc-800 dark:accent-zinc-200"
                />
                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-zinc-500">
                  <span className={`rounded px-1.5 py-0.5 font-medium ${c.style}`} title={c.explain}>
                    {c.label}
                  </span>
                  {v.source_ids.map((id) => {
                    const s = sources.get(id);
                    return s ? (
                      <a key={id} href={s.url} target="_blank" rel="noreferrer" title={s.title} className="text-blue-600 hover:underline dark:text-blue-400">
                        [{id}] {hostname(s.url)}
                      </a>
                    ) : null;
                  })}
                  {v.note && (
                    <span className="truncate" title={v.note}>
                      {v.note}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
