"use client";

import { useEffect, useMemo } from "react";
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/style.css";

import { NODE_WIDTH, type MapNode, type NodeKind, type NodeStatus } from "@/lib/graph";

const KIND_LABEL: Record<NodeKind, string> = {
  question: "Question",
  agent: "Agent",
  you: "Your input",
  search: "Web search",
  code: "Tested code",
  answer: "Result",
};

const STATUS_STYLE: Record<NodeStatus, string> = {
  active: "border-amber-400 shadow-[0_0_0_3px_rgba(251,191,36,0.25)]",
  done: "border-zinc-300 dark:border-zinc-700",
  failed: "border-red-400",
  waiting: "border-blue-400 shadow-[0_0_0_3px_rgba(96,165,250,0.3)]",
};

const DOT_STYLE: Record<NodeStatus, string> = {
  active: "bg-amber-500 animate-pulse",
  done: "bg-emerald-500",
  failed: "bg-red-500",
  waiting: "bg-blue-500 animate-pulse",
};

function StepNode({ data }: NodeProps<MapNode>) {
  const small = data.kind === "search";
  return (
    <div
      style={{ width: NODE_WIDTH }}
      className={`rounded-lg border bg-white px-3 text-left dark:bg-zinc-900 ${small ? "py-1.5" : "py-2"} ${
        STATUS_STYLE[data.status]
      } ${data.selected ? "ring-2 ring-zinc-900 dark:ring-zinc-100" : ""} ${
        data.kind === "answer"
          ? "bg-emerald-50 dark:bg-emerald-950"
          : data.kind === "code"
            ? "bg-violet-50 dark:bg-violet-950"
            : ""
      }`}
    >
      <Handle type="target" position={Position.Top} className="!opacity-0" />
      <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide text-zinc-500">
        <span className={`inline-block h-2 w-2 rounded-full ${DOT_STYLE[data.status]}`} />
        {KIND_LABEL[data.kind]}
      </div>
      <div className={`font-medium leading-snug ${small ? "line-clamp-2 text-xs" : "text-sm"}`}>{data.title}</div>
      {data.subtitle && <div className="line-clamp-2 text-xs text-zinc-600 dark:text-zinc-400">{data.subtitle}</div>}
      {data.meta && <div className="mt-0.5 truncate text-[11px] text-zinc-500">{data.meta}</div>}
      <Handle type="source" position={Position.Bottom} className="!opacity-0" />
    </div>
  );
}

const nodeTypes = { step: StepNode };

// Approximate box height; boxes are NODE_WIDTH wide.
const NODE_HEIGHT = 90;

function layoutBounds(nodes: MapNode[]) {
  if (nodes.length === 0) return { x: 0, y: 0, width: 0, height: 0 };
  const xs = nodes.map((n) => n.position.x);
  const ys = nodes.map((n) => n.position.y);
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  return { x, y, width: Math.max(...xs) + NODE_WIDTH - x, height: Math.max(...ys) + NODE_HEIGHT - y };
}

function MapCanvas({ nodes, edges, onSelect }: { nodes: MapNode[]; edges: Edge[]; onSelect: (id: string) => void }) {
  const { fitBounds } = useReactFlow();
  const bounds = useMemo(() => layoutBounds(nodes), [nodes]);
  const key = `${bounds.x},${bounds.y},${bounds.width},${bounds.height}`;

  // Re-frame the map whenever it grows, so every agent stays in view. The layout code already
  // knows where every box is, so we fit to those positions instead of waiting for measurements.
  useEffect(() => {
    if (bounds.width > 0) void fitBounds(bounds, { padding: 0.08, duration: 300 });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refit only when the bounds change
  }, [key, fitBounds]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodeClick={(_, n) => onSelect(n.id)}
      nodesDraggable={false}
      nodesConnectable={false}
      minZoom={0.2}
      fitView
    >
      <Background gap={20} />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}

export default function ThinkingMap(props: { nodes: MapNode[]; edges: Edge[]; onSelect: (id: string) => void }) {
  return (
    <ReactFlowProvider>
      <MapCanvas {...props} />
    </ReactFlowProvider>
  );
}
