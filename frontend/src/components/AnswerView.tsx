import {
  Caveats,
  Cites,
  Disagreements,
  InformBanner,
  NextSteps,
  ProfessionalQuestions,
  SourceList,
} from "@/components/AnswerParts";
import type { FinalAnswer, SensitiveKind } from "@/lib/events";

/** The writer's answer for decide (and track) runs. Every [n] links to a real source. */
export default function AnswerView({ final, kind }: { final: FinalAnswer; kind: SensitiveKind }) {
  const { answer, sources } = final;
  const byId = new Map(sources.map((s) => [s.id, s]));

  return (
    <section className="flex flex-col gap-5 rounded-xl border border-zinc-200 p-5 dark:border-zinc-800">
      {final.inform_only && <InformBanner kind={kind} />}
      <div>
        <h2 className="mb-1 text-xs uppercase tracking-wide text-zinc-500">Answer</h2>
        <p className="text-lg font-medium leading-snug">{answer.headline}</p>
      </div>

      {answer.sections.map((section) => (
        <div key={section.heading}>
          <h3 className="mb-1.5 font-medium">{section.heading}</h3>
          <ul className="flex list-disc flex-col gap-1.5 pl-5 text-[15px] leading-6">
            {section.points.map((p, i) => (
              <li key={i}>
                {p.text}
                <Cites ids={p.source_ids} byId={byId} />
              </li>
            ))}
          </ul>
        </div>
      ))}

      <Disagreements points={answer.disagreements ?? []} byId={byId} />
      <Caveats caveats={answer.caveats} />
      <ProfessionalQuestions questions={answer.professional_questions ?? []} kind={kind} />
      <NextSteps steps={answer.next_steps} />
      <SourceList final={final} />
    </section>
  );
}
