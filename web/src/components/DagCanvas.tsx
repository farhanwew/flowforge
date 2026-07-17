import { Background, Controls, ReactFlow, useEdgesState, useNodesState } from "@xyflow/react";
import type { Node, NodeTypes } from "@xyflow/react";
import { useEffect, useMemo, useRef } from "react";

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
  stepStates?: Record<string, StepState>;
  onNodeClick?: (nodeId: string) => void;
}

export function DagCanvas({ dagDefinition, stepStates, onNodeClick }: DagCanvasProps) {
  const onNodeClickRef = useRef(onNodeClick);
  onNodeClickRef.current = onNodeClick;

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
          onClick: (stepId: string) => onNodeClickRef.current?.(stepId),
        };
        return { ...node, type: "dagView", data } as unknown as Node;
      }),
    [baseNodes, stepStates],
  );

  const [nodes, setNodes, onNodesChange] = useNodesState(styledNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);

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
        nodesDraggable={false}
        elementsSelectable={false}
        onNodeClick={() => {}}
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
