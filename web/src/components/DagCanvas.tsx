import { Background, Controls, ReactFlow, useEdgesState, useNodesState } from "@xyflow/react";
import type { Node, NodeTypes } from "@xyflow/react";
import { useEffect, useMemo } from "react";

import { DagViewNode } from "@/components/DagViewNode";
import type { DagViewNodeData } from "@/components/DagViewNode";
import { layoutDag } from "@/lib/dag-layout";
import type { DagDefinition } from "@/lib/dag-layout";
import { stepStatusStyle } from "@/lib/status";
import type { StepState } from "@/lib/run-events";

import "@xyflow/react/dist/style.css";

export type { DagDefinition, DagStep } from "@/lib/dag-layout";

const nodeTypes: NodeTypes = { dagView: DagViewNode };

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

export function DagCanvas({ dagDefinition, stepStates }: DagCanvasProps) {
  const { nodes: baseNodes, edges: baseEdges } = useMemo(
    () => layoutDag(dagDefinition.steps ?? []),
    [dagDefinition],
  );

  const styledNodes = useMemo<Node[]>(
    () =>
      baseNodes.map((node) => {
        const state = stepStates?.[node.id];
        const status = state?.status ?? "pending";
        const style = stepStatusStyle(status);
        const stepType = String((node.data as { stepType?: string })?.stepType ?? "");
        const data: DagViewNodeData = {
          stepId: node.id,
          stepType,
          status,
          nodeColor: style.nodeColor,
        };
        // Same Node.data typing note as BuilderStepNode -- see that file's
        // comment on the cast.
        return { ...node, type: "dagView", data } as unknown as Node;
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
        nodeTypes={nodeTypes}
        fitView
        nodesConnectable={false}
        nodesDraggable={true}
        elementsSelectable={false}
        // Same v12 quirk as WorkflowBuilderPage -- see that file's comment
        // on onNodeClick. No visible effect here (nothing to click), just
        // consistency/insurance against the same pointer-events trap if
        // interaction is ever added to this view.
        onNodeClick={() => {}}
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
