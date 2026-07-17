import { Handle, Position } from "@xyflow/react";
import { Globe } from "lucide-react";

import { STEP_TYPE_ICON } from "@/lib/step-icons";

export interface DagViewNodeData {
  stepId: string;
  stepType: string;
  status: string;
  nodeColor: string;
}

// Read-only counterpart to BuilderStepNode -- same card shell (border,
// per-type icon, uppercase type label, id) so "building" and "viewing" a
// workflow read as one visual language instead of two (Prompts/08-
// workflow-completeness.md item 6: DagCanvas used to be a plain colored
// box with React Flow's default node renderer). No +/-, no click handler
// -- this is display only.
export function DagViewNode({ data }: { data: DagViewNodeData }) {
  const Icon = STEP_TYPE_ICON[data.stepType] ?? Globe;

  return (
    <div className="relative">
      <Handle type="target" position={Position.Left} />
      <div
        className="flex w-full flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-white shadow-sm"
        style={{ background: data.nodeColor, borderColor: "rgba(0,0,0,0.1)" }}
      >
        <span className="flex items-center gap-1 text-xs uppercase opacity-90">
          <Icon className="size-3" /> {data.stepType}
        </span>
        <span className="truncate text-sm font-medium">{data.stepId}</span>
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
