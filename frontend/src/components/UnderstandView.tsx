import {
  Caveats,
  Cites,
  Disagreements,
  InformBanner,
  NextSteps,
  ProfessionalQuestions,
  SourceList,
} from "@/components/AnswerParts";
import { isOfficial, type FinalAnswer, type SensitiveKind } from "@/lib/events";

/** The Understand result: a cited explainer, read top to bottom as numbered key ideas. */
export default function UnderstandView({ final, kind }: { final: FinalAnswer; kind: SensitiveKind }) {
  const { answer, sources } = final;
  const byId = new Map(sources.map((s) => [s.id, s]));
  const official = sources.filter((s) => isOfficial(s.url)).length;

  return (
    <section className="flex flex-col gap-5 rounded-xl border border-zinc-200 p-5 dark:border-zinc-800">
      {final.inform_only && <InformBanner kind={kind} />}
      <div>
        <h2 className="mb-1 text-xs uppercase tracking-wide text-zinc-500">In short</h2>
        <p className="text-lg font-medium leading-snug">{answer.headline}</p>
        <p className="mt-1 text-xs text-zinc-500">
          Based on {sources.length} source{sources.length === 1 ? "" : "s"}
          {official > 0 && `, ${official} of them official (government or university)`}.
        </p>
      </div>

      <ol className="flex flex-col gap-4">
        {answer.sections.map((section, n) => (
          <li key={section.heading} className="flex gap-3">
            <span
              aria-hidden
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-sm font-medium text-white dark:bg-zinc-100 dark:text-zinc-900"
            >
              {n + 1}
            </span>
            <div className="flex-1">
              <h3 className="mb-1 font-medium">{section.heading}</h3>
              <ul className="flex flex-col gap-1.5 text-[15px] leading-6">
                {section.points.map((p, i) => (
                  <li key={i}>
                    {p.text}
                    <Cites ids={p.source_ids} byId={byId} />
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ol>

      <Disagreements points={answer.disagreements ?? []} byId={byId} />
      <Caveats caveats={answer.caveats} />
      <ProfessionalQuestions questions={answer.professional_questions ?? []} kind={kind} />
      <NextSteps steps={answer.next_steps} />
      <SourceList final={final} />
    </section>
  );
}
