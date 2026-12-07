"use client";

import { useState } from "react";

import type { Intake } from "@/lib/events";

/** The intake agent's questions. The run is paused until the user answers or skips. */
export default function ClarifyingQuestions({
  intake,
  onSubmit,
}: {
  intake: Intake;
  onSubmit: (answers: Record<string, string>) => Promise<void>;
}) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [sending, setSending] = useState(false);

  async function send(values: Record<string, string>) {
    setSending(true);
    try {
      await onSubmit(values);
    } finally {
      setSending(false);
    }
  }

  return (
    <form
      className="flex flex-col gap-4 rounded-xl border border-blue-300 bg-blue-50/60 p-4 dark:border-blue-900 dark:bg-blue-950/40"
      onSubmit={(e) => {
        e.preventDefault();
        void send(answers);
      }}
    >
      <div>
        <h2 className="font-medium">A few questions first</h2>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          Your answers make the research specific to you. You can also skip them.
        </p>
      </div>
      {intake.questions.map((q) => (
        <fieldset key={q.id} className="flex flex-col gap-1.5">
          <legend className="text-sm font-medium">{q.question}</legend>
          <p className="text-xs text-zinc-500">{q.why}</p>
          {q.options.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {q.options.map((opt) => (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setAnswers((a) => ({ ...a, [q.id]: opt }))}
                  className={`rounded-full border px-3 py-1 text-sm ${
                    answers[q.id] === opt
                      ? "border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-900"
                      : "border-zinc-300 bg-white hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800"
                  }`}
                >
                  {opt}
                </button>
              ))}
            </div>
          )}
          <input
            aria-label={q.question}
            className="h-9 rounded-md border border-zinc-300 bg-white px-2 text-sm outline-none focus:border-zinc-500 dark:border-zinc-700 dark:bg-zinc-900"
            placeholder={q.options.length ? "Or type your own answer" : "Your answer"}
            value={answers[q.id] ?? ""}
            maxLength={500}
            onChange={(e) => setAnswers((a) => ({ ...a, [q.id]: e.target.value }))}
          />
        </fieldset>
      ))}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={sending}
          className="h-9 rounded-lg bg-zinc-900 px-4 text-sm text-white disabled:opacity-60 dark:bg-zinc-100 dark:text-zinc-900"
        >
          Continue
        </button>
        <button
          type="button"
          disabled={sending}
          onClick={() => void send({})}
          className="h-9 rounded-lg border border-zinc-300 px-4 text-sm disabled:opacity-60 dark:border-zinc-700"
        >
          Skip
        </button>
      </div>
    </form>
  );
}
