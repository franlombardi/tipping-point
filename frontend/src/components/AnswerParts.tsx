import { hostname, isOfficial, type FinalAnswer, type Point, type SensitiveKind, type SourceRef } from "@/lib/events";

/** Superscript [n] links. Every number is a source a researcher actually cited. */
export function Cites({ ids, byId }: { ids: number[]; byId: Map<number, SourceRef> }) {
  return (
    <>
      {ids.map((id) => {
        const s = byId.get(id);
        return s ? (
          <a
            key={id}
            href={s.url}
            target="_blank"
            rel="noreferrer"
            title={s.title}
            className="ml-0.5 align-super text-[11px] text-blue-600 hover:underline dark:text-blue-400"
          >
            [{id}]
          </a>
        ) : null;
      })}
    </>
  );
}

const PROFESSIONAL: Record<SensitiveKind, string> = {
  health: "a doctor or pharmacist",
  legal: "a lawyer",
  money: "a financial adviser",
  none: "a professional",
};

/** Shown on health, legal and large-money topics: the agent informs, it doesn't pick. */
export function InformBanner({ kind }: { kind: SensitiveKind }) {
  return (
    <div
      role="note"
      className="rounded-lg border border-sky-300 bg-sky-50 p-3 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-950/50 dark:text-sky-100"
    >
      <p className="font-medium">Information, not advice</p>
      <p>
        This is a {kind === "none" ? "sensitive" : kind} topic, so the agent lays out what the evidence says and what it
        depends on, without deciding for you. Check anything important with {PROFESSIONAL[kind]}.
      </p>
    </div>
  );
}

export function ProfessionalQuestions({ questions, kind }: { questions: string[]; kind: SensitiveKind }) {
  if (questions.length === 0) return null;
  return (
    <div className="rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-800">
      <h3 className="mb-1 font-medium">Questions to ask {PROFESSIONAL[kind]}</h3>
      <ul className="flex list-disc flex-col gap-1 pl-5">
        {questions.map((q) => (
          <li key={q}>{q}</li>
        ))}
      </ul>
    </div>
  );
}

export function Disagreements({ points, byId }: { points: Point[]; byId: Map<number, SourceRef> }) {
  if (points.length === 0) return null;
  return (
    <div className="rounded-lg border border-violet-200 bg-violet-50 p-3 text-sm dark:border-violet-900 dark:bg-violet-950/40">
      <h3 className="mb-1 font-medium">Where experts disagree</h3>
      <ul className="flex list-disc flex-col gap-1 pl-5">
        {points.map((p, i) => (
          <li key={i}>
            {p.text}
            <Cites ids={p.source_ids} byId={byId} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Caveats({ caveats }: { caveats: string[] }) {
  if (caveats.length === 0) return null;
  return (
    <div className="rounded-lg bg-amber-50 p-3 text-sm dark:bg-amber-950/40">
      <h3 className="mb-1 font-medium">Keep in mind</h3>
      <ul className="flex list-disc flex-col gap-1 pl-5">
        {caveats.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
    </div>
  );
}

export function NextSteps({ steps }: { steps: string[] }) {
  if (steps.length === 0) return null;
  return (
    <div className="text-sm">
      <h3 className="mb-1 font-medium">Next steps</h3>
      <ol className="flex list-decimal flex-col gap-1 pl-5">
        {steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
    </div>
  );
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export function SourceList({ final }: { final: FinalAnswer }) {
  const { sources } = final;
  if (sources.length === 0) return null;
  const removed = final.removed_links ?? 0;
  const unquoted = final.unquoted_figures ?? 0;
  return (
    <div className="border-t border-zinc-200 pt-3 text-sm dark:border-zinc-800">
      <h3 className="mb-2 font-medium">Sources</h3>
      <ol className="flex flex-col gap-1">
        {sources.map((s) => (
          <li key={s.id}>
            <span className="text-zinc-500">[{s.id}]</span>{" "}
            <a href={s.url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline dark:text-blue-400">
              {s.title}
            </a>{" "}
            {isOfficial(s.url) && (
              <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[11px] font-medium text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">
                official
              </span>
            )}{" "}
            <span className="text-zinc-500">
              ({hostname(s.url)}
              {s.page_age ? `, ${s.page_age}` : ""})
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-xs text-zinc-500">
        Checks by code: {plural(final.unsupported_citations, "invented citation")} removed
        {final.uncited_points > 0 && `, ${plural(final.uncited_points, "point")} without a source`}
        {removed > 0 && `, ${plural(removed, "unknown link")} removed`}
        {unquoted > 0 && `, ${plural(unquoted, "cited point")} with a figure its quotes don't show`}
      </p>
    </div>
  );
}
