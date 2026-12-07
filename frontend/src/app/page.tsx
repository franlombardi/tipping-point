"use client";

import { useEffect, useState } from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Health = {
  status: string;
  provider: string;
  preset: string;
  models: Record<string, string>;
  anthropic_key_configured: boolean;
};

export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_URL}/health`)
      .then((res) => res.json())
      .then(setHealth)
      .catch(() => setError("Backend not reachable. Start it on port 8000."));
  }, []);

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 p-8">
      <h1 className="text-2xl font-medium">Decision Agent</h1>
      <p className="text-zinc-600 dark:text-zinc-400">
        Phase 0 skeleton. The research team arrives in phase 1.
      </p>
      <section className="rounded-xl border border-zinc-200 p-4 text-sm dark:border-zinc-800">
        <h2 className="mb-2 font-medium">Backend status</h2>
        {error && <p className="text-red-600">{error}</p>}
        {!error && !health && <p>Checking…</p>}
        {health && (
          <ul className="space-y-1">
            <li>Status: {health.status}</li>
            <li>
              Provider: {health.provider} ({health.preset} preset)
            </li>
            <li>
              Models: {Object.entries(health.models).map(([tier, model]) => `${tier} = ${model}`).join(", ")}
            </li>
            <li>API key configured: {health.anthropic_key_configured ? "yes" : "not yet"}</li>
          </ul>
        )}
      </section>
    </main>
  );
}
