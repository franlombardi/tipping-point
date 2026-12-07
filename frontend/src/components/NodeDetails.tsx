import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { hostname, type RunState } from "@/lib/events";
import { agentLabel } from "@/lib/graph";

/** What the selected map node did: its task, model, cost, searches and findings. */
export default function NodeDetails({ state, nodeId }: { state: RunState; nodeId: string }) {
  if (nodeId === "question") {
    return (
      <Panel title="Your question">
        <p>{state.question}</p>
        {state.intake && <p className="text-zinc-500">Restated: {state.intake.restated_question}</p>}
      </Panel>
    );
  }

  if (nodeId === "you" && state.intake) {
    return (
      <Panel title="Your answers">
        {state.answersSkipped && <p className="text-zinc-500">You skipped the questions.</p>}
        <ul className="flex flex-col gap-2">
          {state.intake.questions.map((q) => (
            <li key={q.id}>
              <div className="font-medium">{q.question}</div>
              <div className="text-zinc-600 dark:text-zinc-400">{state.answers?.[q.id] || "No answer"}</div>
            </li>
          ))}
        </ul>
      </Panel>
    );
  }

  if (nodeId === "answer") {
    return (
      <Panel title="Answer">
        <p>The full answer with sources is below the map.</p>
      </Panel>
    );
  }

  const [agentId, searchPart] = nodeId.split(":s");
  const agent = state.agents[agentId];
  if (!agent) return null;

  if (searchPart !== undefined) {
    const search = agent.searches[Number(searchPart)];
    if (!search) return null;
    return (
      <Panel title={`Web search by ${agentLabel(agentId)}`}>
        <p className="font-medium">“{search.query}”</p>
        {search.error && <p className="text-red-600">Failed: {search.error}</p>}
        <ul className="flex flex-col gap-1.5">
          {search.results.map((r) => (
            <li key={r.url}>
              <a href={r.url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline dark:text-blue-400">
                {r.title}
              </a>
              <span className="text-zinc-500"> ({hostname(r.url)})</span>
            </li>
          ))}
        </ul>
      </Panel>
    );
  }

  const findings = agent.segments.map((s) => s.text).join("").trim();
  return (
    <Panel title={agentLabel(agentId)}>
      <p>{agent.task}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-zinc-600 dark:text-zinc-400">
        <dt>Status</dt>
        <dd>{agent.status}</dd>
        {agent.tier && (
          <>
            <dt>Tier</dt>
            <dd>{agent.tier}</dd>
          </>
        )}
        {agent.model && (
          <>
            <dt>Model</dt>
            <dd>{agent.model}</dd>
          </>
        )}
        {agent.costUsd > 0 && (
          <>
            <dt>Cost</dt>
            <dd>${agent.costUsd.toFixed(4)}</dd>
          </>
        )}
        {agent.latencyMs !== null && (
          <>
            <dt>Time</dt>
            <dd>{(agent.latencyMs / 1000).toFixed(1)}s</dd>
          </>
        )}
      </dl>
      {agent.error && <p className="text-red-600">{agent.error}</p>}
      {agentId === "planner" && state.plan.length > 0 && (
        <ol className="flex list-decimal flex-col gap-1.5 pl-5">
          {state.plan.map((s) => (
            <li key={s.id}>
              {s.question} <span className="text-zinc-500">({s.why})</span>
            </li>
          ))}
        </ol>
      )}
      {agentId === "fact-checker" && state.checks && (
        <ul className="flex flex-col gap-2">
          {state.checks.map((c) => (
            <li key={c.key}>
              <div>
                <span className="font-medium">{c.label}</span>{" "}
                <span className="text-zinc-500">
                  {c.verdict}
                  {c.before !== c.after && `, corrected ${c.before} to ${c.after}`}
                </span>
              </div>
              <div className="text-zinc-600 dark:text-zinc-400">{c.reason}</div>
            </li>
          ))}
          {state.checks.length === 0 && <li className="text-zinc-500">No sourced numbers to check.</li>}
        </ul>
      )}
      {agentId === "engine" && state.decision && (
        <p className="text-zinc-600 dark:text-zinc-400">
          Plain Python, no AI: it computed {state.decision.analysis.evaluation.metric.toLowerCase()} for each option, found{" "}
          {state.decision.analysis.tipping_points.length} tipping points and ranked what matters most. The sliders below call the
          same code.
        </p>
      )}
      {findings && (
        <div>
          <h4 className="mb-1 font-medium">Findings</h4>
          <div className="prose-answer text-zinc-700 dark:text-zinc-300">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{findings}</ReactMarkdown>
          </div>
        </div>
      )}
      {agent.sources.length > 0 && (
        <p className="text-zinc-500">
          Read {agent.sources.length} pages: {[...new Set(agent.sources.map((s) => hostname(s.url)))].slice(0, 5).join(", ")}
        </p>
      )}
    </Panel>
  );
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2 rounded-xl border border-zinc-200 p-4 text-sm dark:border-zinc-800">
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  );
}
