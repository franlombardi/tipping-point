"use client";

import { useEffect, useState } from "react";

type Tier = "fast" | "balanced" | "smart";

type PresetOption = { preset: string; models: Record<Tier, string>; estimated_cost_usd: number };
type ProviderOption = { choice: string; available: boolean; presets: PresetOption[] };
type Options = { default_provider: string; default_preset: string; choices: ProviderOption[] };

export type Setup = { provider: string; preset: string };

const CHOICE_LABEL: Record<string, string> = {
  anthropic: "Claude",
  openai: "OpenAI",
  mixed: "Mixed (Claude researches, OpenAI checks)",
};
const PRESET_LABEL: Record<string, string> = {
  balanced: "Balanced",
  best_quality: "Best quality",
  lowest_cost: "Lowest cost",
};
const TIER_LABEL: Record<Tier, string> = {
  fast: "Researchers",
  balanced: "Intake, planner, checker, advocate",
  smart: "Modeler, writer",
};

const label = (map: Record<string, string>, key: string) => map[key] ?? key;

export default function ModelSettings({
  apiUrl,
  value,
  onChange,
  disabled,
}: {
  apiUrl: string;
  value: Setup | null;
  onChange: (setup: Setup) => void;
  disabled: boolean;
}) {
  const [options, setOptions] = useState<Options | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetch(`${apiUrl}/options`)
      .then((res) => (res.ok ? (res.json() as Promise<Options>) : null))
      .then((data) => {
        if (cancelled || !data) return;
        setOptions(data);
        if (!value) onChange({ provider: data.default_provider, preset: data.default_preset });
      })
      .catch(() => {
        // Backend down: the start button reports it.
      });
    return () => {
      cancelled = true;
    };
    // Load once; `value` and `onChange` only seed the first choice.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiUrl]);

  if (!options || !value) return null;
  const choice = options.choices.find((c) => c.choice === value.provider);
  const preset = choice?.presets.find((p) => p.preset === value.preset) ?? choice?.presets[0];

  return (
    <div className="text-sm text-zinc-600 dark:text-zinc-400">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="hover:underline"
        aria-expanded={open}
      >
        Models: {label(CHOICE_LABEL, value.provider)} · {label(PRESET_LABEL, value.preset)}
        {preset && ` · about $${preset.estimated_cost_usd.toFixed(2)} per decision`} {open ? "▴" : "▾"}
      </button>
      {open && (
        <div className="mt-2 flex flex-col gap-3 rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
          <div className="flex flex-wrap gap-4">
            <label className="flex flex-col gap-1">
              <span className="text-xs text-zinc-500">Provider</span>
              <select
                disabled={disabled}
                value={value.provider}
                onChange={(e) => {
                  const next = options.choices.find((c) => c.choice === e.target.value);
                  const keep = next?.presets.some((p) => p.preset === value.preset);
                  onChange({ provider: e.target.value, preset: keep ? value.preset : (next?.presets[0]?.preset ?? "") });
                }}
                className="rounded border border-zinc-300 bg-white px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              >
                {options.choices.map((c) => (
                  <option key={c.choice} value={c.choice} disabled={!c.available}>
                    {label(CHOICE_LABEL, c.choice)}
                    {c.available ? "" : " (API key missing)"}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-xs text-zinc-500">Preset</span>
              <select
                disabled={disabled}
                value={value.preset}
                onChange={(e) => onChange({ ...value, preset: e.target.value })}
                className="rounded border border-zinc-300 bg-white px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              >
                {choice?.presets.map((p) => (
                  <option key={p.preset} value={p.preset}>
                    {label(PRESET_LABEL, p.preset)} (about ${p.estimated_cost_usd.toFixed(2)})
                  </option>
                ))}
              </select>
            </label>
          </div>
          {preset && (
            <ul className="grid gap-1 text-xs">
              {(Object.keys(TIER_LABEL) as Tier[]).map((tier) => (
                <li key={tier} className="flex justify-between gap-4">
                  <span>{TIER_LABEL[tier]}</span>
                  <span className="font-mono">{preset.models[tier]}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-zinc-500">
            Costs are estimates from a measured decision run. Models are picked by evals, see evals/RESULTS.md.
          </p>
        </div>
      )}
    </div>
  );
}
