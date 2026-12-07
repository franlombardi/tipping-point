// Turns the run state into thinking-map nodes and edges. Pure, so live runs and replays draw the same map.

import type { Edge, Node } from "@xyflow/react";

import { hostname, type AgentState, type RunState } from "./events";

export type NodeStatus = "active" | "done" | "failed" | "waiting";
export type NodeKind = "question" | "agent" | "you" | "search" | "answer";

export type MapNodeData = {
  kind: NodeKind;
  title: string;
  subtitle?: string;
  meta?: string;
  status: NodeStatus;
  selected?: boolean;
};

export type MapNode = Node<MapNodeData, "step">;

export const NODE_WIDTH = 230;
const COLUMN = 260;
const ROW = 120;
const SEARCH_ROW = 74;

const ROLE_LABEL: Record<string, string> = {
  intake: "Intake",
  planner: "Planner",
  writer: "Writer",
};

export function agentLabel(id: string): string {
  if (ROLE_LABEL[id]) return ROLE_LABEL[id];
  const n = id.match(/^researcher-(\d+)$/)?.[1];
  return n ? `Researcher ${n}` : id;
}

function shortModel(model: string | null): string {
  return model ? model.replace(/^claude-/, "") : "";
}

function agentMeta(a: AgentState): string {
  const parts: string[] = [];
  if (a.model) parts.push(shortModel(a.model));
  if (a.costUsd > 0) parts.push(`$${a.costUsd.toFixed(3)}`);
  if (a.latencyMs) parts.push(`${(a.latencyMs / 1000).toFixed(1)}s`);
  return parts.join(" · ");
}

function node(id: string, x: number, y: number, data: MapNodeData, selectedId: string | null): MapNode {
  return { id, type: "step", position: { x: x - NODE_WIDTH / 2, y }, data: { ...data, selected: id === selectedId } };
}

function edge(source: string, target: string, active = false): Edge {
  return { id: `${source}->${target}`, source, target, animated: active };
}

export function buildGraph(state: RunState, selectedId: string | null): { nodes: MapNode[]; edges: Edge[] } {
  const nodes: MapNode[] = [];
  const edges: Edge[] = [];
  if (state.status === "idle") return { nodes, edges };

  let y = 0;
  nodes.push(node("question", 0, y, { kind: "question", title: "Your question", subtitle: state.question, status: "done" }, selectedId));
  let previous = "question";

  const addAgent = (id: string, subtitle: string) => {
    const a = state.agents[id];
    if (!a) return false;
    y += ROW;
    nodes.push(
      node(id, 0, y, { kind: "agent", title: agentLabel(id), subtitle, meta: agentMeta(a), status: a.status }, selectedId),
    );
    edges.push(edge(previous, id, a.status === "active"));
    previous = id;
    return true;
  };

  const intake = state.agents.intake;
  addAgent(
    "intake",
    state.intake ? `Mode: ${state.intake.mode}${state.intake.sensitive ? " · sensitive" : ""}` : "Understanding the question",
  );

  if (intake && state.intake && state.intake.questions.length > 0) {
    y += ROW;
    const waiting = state.status === "waiting";
    const answered = state.answers !== null;
    nodes.push(
      node(
        "you",
        0,
        y,
        {
          kind: "you",
          title: "You",
          subtitle: waiting
            ? `${state.intake.questions.length} question${state.intake.questions.length > 1 ? "s" : ""} for you`
            : state.answersSkipped
              ? "Skipped, agents state assumptions"
              : answered
                ? "Answered"
                : "Waiting",
          status: waiting ? "waiting" : "done",
        },
        selectedId,
      ),
    );
    edges.push(edge(previous, "you", waiting));
    previous = "you";
  }

  addAgent("planner", state.plan.length ? `${state.plan.length} sub-questions` : "Splitting the question");

  // Researchers fan out side by side; each one's searches stack underneath it.
  const researchers = state.plan.map((s) => `researcher-${s.id.slice(1)}`).filter((id) => state.agents[id]);
  let bottom = y;
  if (researchers.length) {
    const top = y + ROW;
    researchers.forEach((id, i) => {
      const a = state.agents[id];
      const sub = state.plan[i];
      const x = (i - (researchers.length - 1) / 2) * COLUMN;
      nodes.push(
        node(id, x, top, { kind: "agent", title: agentLabel(id), subtitle: sub?.question ?? a.task, meta: agentMeta(a), status: a.status }, selectedId),
      );
      edges.push(edge(previous, id, a.status === "active"));
      let above = id;
      a.searches.forEach((s, j) => {
        const sid = `${id}:s${j}`;
        const sy = top + ROW + j * SEARCH_ROW;
        nodes.push(
          node(
            sid,
            x,
            sy,
            {
              kind: "search",
              title: s.query,
              meta:
                s.status === "searching"
                  ? "Searching"
                  : s.error === "max_uses_exceeded"
                    ? "Skipped: search limit reached"
                    : s.status === "error"
                      ? `Failed: ${s.error}`
                      : `${s.results.length} results · ${[...new Set(s.results.map((r) => hostname(r.url)))].slice(0, 2).join(", ")}`,
              status:
                s.status === "searching"
                  ? "active"
                  : s.status === "error" && s.error !== "max_uses_exceeded"
                    ? "failed"
                    : "done",
            },
            selectedId,
          ),
        );
        edges.push(edge(above, sid, s.status === "searching"));
        above = sid;
        bottom = Math.max(bottom, sy);
      });
      bottom = Math.max(bottom, top);
    });
    y = bottom;
  }

  const writer = state.agents.writer;
  if (writer) {
    y += ROW;
    nodes.push(
      node("writer", 0, y, { kind: "agent", title: "Writer", subtitle: "Combining the findings", meta: agentMeta(writer), status: writer.status }, selectedId),
    );
    for (const id of researchers) {
      const last = state.agents[id].searches.length - 1;
      edges.push(edge(last >= 0 ? `${id}:s${last}` : id, "writer", writer.status === "active"));
    }
    previous = "writer";
  }

  if (state.answer) {
    y += ROW;
    nodes.push(
      node(
        "answer",
        0,
        y,
        {
          kind: "answer",
          title: "Answer",
          subtitle: state.answer.answer.headline,
          meta: `${state.answer.sources.length} sources · ${state.answer.unsupported_citations} invented citations removed`,
          status: "done",
        },
        selectedId,
      ),
    );
    edges.push(edge(previous, "answer"));
  }

  return { nodes, edges };
}
