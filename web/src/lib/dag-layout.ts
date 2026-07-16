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
// The builder's node card renders +/- buttons hanging outside its own box
// via negative offsets (-bottom-2, -top-2, and for conditional's two-branch
// buttons, -left-6/-right-2), so its real on-screen footprint is bigger
// than the 56px the card content alone needs. Sized generously (not just
// content height + a small pad) specifically so that with 2+ siblings at
// the same dagre rank (branching), their overhanging buttons don't overlap
// into each other's clickable area -- that overlap was making + and delete
// "not work" on branched nodes: the click was landing on the neighboring
// node's card instead.
export const NODE_HEIGHT = 88;

export function layoutDag(steps: DagStep[]): { nodes: Node[]; edges: Edge[] } {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  // nodesep is the gap dagre leaves between siblings at the same rank --
  // widened alongside NODE_HEIGHT for the same overhang reason above.
  g.setGraph({ rankdir: "LR", nodesep: 64, ranksep: 96 });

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
