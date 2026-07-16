import { Background, Controls, ReactFlow, useEdgesState, useNodesState } from "@xyflow/react";
import type { Edge, Node } from "@xyflow/react";
import dagre from "dagre";
import { useEffect, useMemo } from "react";

import { stepStatusStyle } from "@/lib/status";
import type { StepState } from "@/lib/run-events";

import "@xyflow/react/dist/style.css";

export interface DagStep {
  id: string;
  type: string;
  depends_on?: string[];
}

export interface DagDefinition {
  steps: DagStep[];
}

interface DagCanvasProps {
  dagDefinition: DagDefinition;
  /** Per-step live status overlay -- absent entirely until the worker
   * claims the run and starts inserting run_steps rows (branch 02). Nodes
   * with no entry here render as "pending": the node SET comes from
   * dag_definition, never from run_steps, so a freshly triggered run shows
   * the full graph immediately instead of a blank canvas. See
   * Prompts/06-realtime-dashboard.md "DAG structure comes from
   * dag_definition". */
  stepStates?: Record<string, StepState>;
}

const NODE_WIDTH = 180;
const NODE_HEIGHT = 56;

function layout(steps: DagStep[]): { nodes: Node[]; edges: Edge[] } {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: "LR", nodesep: 40, ranksep: 80 });

  for (const step of steps) {
    g.setNode(step.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  }
  const edges: Edge[] = [];
  for (const step of steps) {
    for (const depId of step.depends_on ?? []) {
      g.setEdge(depId, step.id);
      edges.push({ id: `${depId}->${step.id}`, source: depId, target: step.id });
    }
  }
  dagre.layout(g);

  const nodes: Node[] = steps.map((step) => {
    const pos = g.node(step.id);
    return {
      id: step.id,
      data: { label: step.id, stepType: step.type },
      position: { x: pos.x - NODE_WIDTH / 2, y: pos.y - NODE_HEIGHT / 2 },
      style: { width: NODE_WIDTH },
    };
  });

  return { nodes, edges };
}

export function DagCanvas({ dagDefinition, stepStates }: DagCanvasProps) {
  const { nodes: baseNodes, edges: baseEdges } = useMemo(
    () => layout(dagDefinition.steps ?? []),
    [dagDefinition],
  );

  const styledNodes = useMemo<Node[]>(
    () =>
      baseNodes.map((node) => {
        const state = stepStates?.[node.id];
        const style = stepStatusStyle(state?.status ?? "pending");
        return {
          ...node,
          data: { ...node.data, status: state?.status ?? "pending" },
          style: {
            ...node.style,
            background: style.nodeColor,
            color: "#fff",
            border: "1px solid rgba(0,0,0,0.1)",
            borderRadius: 8,
          },
        };
      }),
    [baseNodes, stepStates],
  );

  const [nodes, setNodes, onNodesChange] = useNodesState(styledNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);

  // React Flow's node state is locally owned (for drag/pan interactions),
  // so status recoloring has to be pushed in via setNodes whenever the SSE
  // overlay changes -- it won't pick up new `styledNodes` on its own after
  // the initial render.
  useEffect(() => {
    setNodes(styledNodes);
  }, [styledNodes, setNodes]);
  useEffect(() => {
    setEdges(baseEdges);
  }, [baseEdges, setEdges]);

  return (
    <div className="h-full w-full min-h-[320px]">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        fitView
        nodesConnectable={false}
        nodesDraggable={true}
        elementsSelectable={false}
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
