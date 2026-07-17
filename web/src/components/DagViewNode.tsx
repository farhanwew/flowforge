import { Handle, Position } from "@xyflow/react";
import { Globe } from "lucide-react";

import { STEP_TYPE_ICON } from "@/lib/step-icons";

export interface DagViewNodeData {
  stepId: string;
  stepType: string;
  status: string;
  nodeColor: string;
  onClick?: (stepId: string) => void;
}

export function DagViewNode({ data }: { data: DagViewNodeData }) {
  const Icon = STEP_TYPE_ICON[data.stepType] ?? Globe;

  return (
    <div className="relative">
      <Handle type="target" position={Position.Left} />
      <button
        type="button"
        onClick={() => data.onClick?.(data.stepId)}
        className="nodrag nopan flex w-full flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-white shadow-sm hover:brightness-110 cursor-pointer text-left"
        style={{ background: data.nodeColor, borderColor: "rgba(0,0,0,0.1)" }}
      >
        <span className="flex items-center gap-1 text-xs uppercase opacity-90">
          <Icon className="size-3" /> {data.stepType}
        </span>
        <span className="truncate text-sm font-medium">{data.stepId}</span>
      </button>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
