"use client";

import { useCallback, useEffect, useState } from "react";

import type { ProfileFact } from "@/lib/events";

const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

/**
 * What the agent remembers about you: answers you gave to clarifying questions.
 * You can see, edit or delete every fact. Intake reads them so it never asks twice.
 */
export default function ProfilePanel({ apiUrl, refreshKey }: { apiUrl: string; refreshKey: unknown }) {
  const [facts, setFacts] = useState<ProfileFact[]>([]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${apiUrl}/profile`);
      if (res.ok) setFacts((await res.json()) as ProfileFact[]);
    } catch {
      // Backend down: the panel just stays as it was.
    }
  }, [apiUrl]);

  useEffect(() => {
    // Reload when a run ends, since it may have saved new answers.
    void load(); // eslint-disable-line react-hooks/set-state-in-effect
  }, [load, refreshKey]);

  async function call(path: string, init: RequestInit) {
    setError(null);
    const res = await fetch(`${apiUrl}${path}`, init).catch(() => null);
    if (!res || !res.ok) setError("Could not save that change. Is the backend running?");
    await load();
  }

  async function save(id: number) {
    const answer = draft.trim();
    if (!answer) return;
    await call(`/profile/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answer }),
    });
    setEditing(null);
  }

  return (
    <section className="flex flex-col gap-2 text-sm">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex items-center justify-between font-medium"
      >
        <span>What I remember about you ({facts.length})</span>
        <span aria-hidden className="text-zinc-500">
          {open ? "Hide" : "Show"}
        </span>
      </button>
      {open && (
        <div className="flex flex-col gap-2">
          {facts.length === 0 ? (
            <p className="text-zinc-500">
              Nothing yet. When you answer a clarifying question, I remember the answer so I don&apos;t ask again.
            </p>
          ) : (
            <ul className="flex flex-col gap-2">
              {facts.map((f) => (
                <li key={f.id} className="rounded-md border border-zinc-200 p-2 dark:border-zinc-800">
                  <p className="text-zinc-500">{f.question}</p>
                  {editing === f.id ? (
                    <form
                      className="mt-1 flex gap-1"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void save(f.id);
                      }}
                    >
                      <input
                        aria-label={`New answer for: ${f.question}`}
                        value={draft}
                        maxLength={500}
                        onChange={(e) => setDraft(e.target.value)}
                        className="h-8 flex-1 rounded border border-zinc-300 bg-white px-2 dark:border-zinc-700 dark:bg-zinc-900"
                      />
                      <button type="submit" className="rounded bg-zinc-900 px-2 text-white dark:bg-zinc-100 dark:text-zinc-900">
                        Save
                      </button>
                      <button type="button" onClick={() => setEditing(null)} className="px-1 text-zinc-500">
                        Cancel
                      </button>
                    </form>
                  ) : (
                    <p>
                      You told me <span className="font-medium">{f.answer}</span>{" "}
                      <span className="text-xs text-zinc-500">({fmtDate(f.updated_at)})</span>
                    </p>
                  )}
                  {editing !== f.id && (
                    <div className="mt-1 flex gap-3 text-xs">
                      <button
                        type="button"
                        onClick={() => {
                          setEditing(f.id);
                          setDraft(f.answer);
                        }}
                        className="text-blue-600 hover:underline dark:text-blue-400"
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => void call(`/profile/${f.id}`, { method: "DELETE" })}
                        className="text-red-600 hover:underline dark:text-red-400"
                      >
                        Delete
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          {facts.length > 0 && (
            <button
              type="button"
              onClick={() => {
                if (window.confirm("Forget everything I remember about you? This can't be undone."))
                  void call("/profile", { method: "DELETE" });
              }}
              className="self-start text-xs text-red-600 hover:underline dark:text-red-400"
            >
              Forget everything
            </button>
          )}
          {error && <p className="text-xs text-red-600">{error}</p>}
        </div>
      )}
    </section>
  );
}
