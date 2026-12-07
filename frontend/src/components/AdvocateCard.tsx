import type { Advocate, SourceRef } from "@/lib/events";

/** The devil's advocate: the strongest honest case for the option that lost. */
export default function AdvocateCard({ advocate, sources }: { advocate: Advocate; sources: SourceRef[] }) {
  const byId = new Map(sources.map((s) => [s.id, s]));
  const { advocacy } = advocate;
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-orange-300 bg-orange-50/60 p-5 dark:border-orange-900 dark:bg-orange-950/30">
      <div>
        <h2 className="text-xs uppercase tracking-wide text-orange-700 dark:text-orange-400">
          Devil&apos;s advocate · the case for {advocate.case_for}
        </h2>
        <p className="font-medium">{advocacy.headline}</p>
      </div>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-[15px] leading-6">
        {advocacy.points.map((p, i) => (
          <li key={i}>
            {p.text}
            {p.source_ids.map((id) => {
              const s = byId.get(id);
              return s ? (
                <a key={id} href={s.url} target="_blank" rel="noreferrer" title={s.title} className="ml-0.5 align-super text-[11px] text-blue-600 hover:underline dark:text-blue-400">
                  [{id}]
                </a>
              ) : null;
            })}
          </li>
        ))}
      </ul>
      {advocacy.what_would_change_it.length > 0 && (
        <div className="text-sm">
          <h3 className="font-medium">{advocate.case_for} wins if</h3>
          <ul className="flex list-disc flex-col gap-1 pl-5">
            {advocacy.what_would_change_it.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
