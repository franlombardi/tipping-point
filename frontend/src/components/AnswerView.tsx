import { hostname, type FinalAnswer } from "@/lib/events";

/** The writer's structured answer. Every [n] links to a source a researcher actually cited. */
export default function AnswerView({ final }: { final: FinalAnswer }) {
  const { answer, sources } = final;
  const byId = new Map(sources.map((s) => [s.id, s]));

  return (
    <section className="flex flex-col gap-5 rounded-xl border border-zinc-200 p-5 dark:border-zinc-800">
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
                {p.source_ids.map((id) => {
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
              </li>
            ))}
          </ul>
        </div>
      ))}

      {answer.caveats.length > 0 && (
        <div className="rounded-lg bg-amber-50 p-3 text-sm dark:bg-amber-950/40">
          <h3 className="mb-1 font-medium">Keep in mind</h3>
          <ul className="flex list-disc flex-col gap-1 pl-5">
            {answer.caveats.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      )}

      {answer.next_steps.length > 0 && (
        <div className="text-sm">
          <h3 className="mb-1 font-medium">Next steps</h3>
          <ol className="flex list-decimal flex-col gap-1 pl-5">
            {answer.next_steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
        </div>
      )}

      {sources.length > 0 && (
        <div className="border-t border-zinc-200 pt-3 text-sm dark:border-zinc-800">
          <h3 className="mb-2 font-medium">Sources</h3>
          <ol className="flex flex-col gap-1">
            {sources.map((s) => (
              <li key={s.id}>
                <span className="text-zinc-500">[{s.id}]</span>{" "}
                <a href={s.url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline dark:text-blue-400">
                  {s.title}
                </a>{" "}
                <span className="text-zinc-500">
                  ({hostname(s.url)}
                  {s.page_age ? `, ${s.page_age}` : ""})
                </span>
              </li>
            ))}
          </ol>
          <p className="mt-3 text-xs text-zinc-500">
            Citation check: {final.unsupported_citations} invented citation{final.unsupported_citations === 1 ? "" : "s"} removed
            {final.uncited_points > 0 && ` · ${final.uncited_points} point${final.uncited_points === 1 ? "" : "s"} without a source`}
          </p>
        </div>
      )}
    </section>
  );
}
