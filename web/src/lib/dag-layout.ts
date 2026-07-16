// Shared dagre auto-layout, used by both the read-only DagCanvas (branch 06)
// and the interactive WorkflowBuilderPage (branch 07) -- one layout
// implementation, not two copies that drift.

import type { Edge, Node } from "@xyflow/react";
import dagre from "dagre";

export interface DagStep {
  id: string;
  type: string;
  depends_on?: string[];
}

export interface DagDefinition {
  name?: string;
  timeout_ms?: number;
  steps: DagStep[];
}

export const NODE_WIDTH = 180;
export const NODE_HEIGHT = 56;

export function layoutDag(steps: DagStep[]): { nodes: Node[]; edges: Edge[] } {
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
