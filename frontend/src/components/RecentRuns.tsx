export type RunSummary = {
  id: string;
  question: string;
  created_at: string;
  status: string;
  mode: string | null;
  total_cost_usd: number;
};

/** Past runs saved in SQLite. Clicking one replays it on the map, step by step. */
export default function RecentRuns({
  runs,
  activeId,
  disabled,
  onReplay,
}: {
  runs: RunSummary[];
  activeId: string | null;
  disabled: boolean;
  onReplay: (id: string) => void;
}) {
  if (runs.length === 0) return null;
  return (
    <section className="flex flex-col gap-2 text-sm">
      <h2 className="font-medium">Recent runs</h2>
      <ul className="flex flex-col gap-1">
        {runs.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onReplay(r.id)}
              className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-zinc-100 disabled:opacity-60 dark:hover:bg-zinc-900 ${
                r.id === activeId ? "bg-zinc-100 dark:bg-zinc-900" : ""
              }`}
            >
              <span
                aria-hidden
                className={`h-2 w-2 shrink-0 rounded-full ${
                  r.status === "finished" ? "bg-emerald-500" : r.status === "failed" ? "bg-red-500" : "bg-amber-500"
                }`}
              />
              <span className="flex-1 truncate">{r.question}</span>
              <span className="shrink-0 text-xs text-zinc-500 tabular-nums">
                {r.mode ? `${r.mode} · ` : ""}${r.total_cost_usd.toFixed(3)}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
