import { Handle, Position } from "@xyflow/react";
import { Check, Globe, Trash2, X } from "lucide-react";

import { AddStepPopoverButton } from "@/components/AddStepPopoverButton";
import { Button } from "@/components/ui/button";
import { STEP_TYPE_ICON } from "@/lib/step-icons";
import { cn } from "@/lib/utils";

export interface BuilderStepNodeData {
  stepId: string;
  stepName?: string;
  stepType: string;
  onRequestAddStep: (parentId: string, branch?: "if_true" | "if_false") => void;
  onDelete: (id: string) => void;
  onConfigure: (id: string) => void;
  isSelected: boolean;
}

export function BuilderStepNode({ data }: { data: BuilderStepNodeData }) {
  const isConditional = data.stepType === "conditional";
  const Icon = STEP_TYPE_ICON[data.stepType] ?? Globe;

  return (
    <div className="relative">
      <Handle type="target" position={Position.Left} />

      <button
        type="button"
        onClick={() => data.onConfigure(data.stepId)}
        className={cn(
          "nodrag nopan flex w-full flex-col items-start gap-0.5 rounded-lg border bg-card px-3 py-2 text-left shadow-sm hover:border-primary",
          data.isSelected && "border-primary ring-2 ring-primary/40",
        )}
      >
        <span className="flex items-center gap-1 text-xs uppercase text-muted-foreground">
          <Icon className="size-3" /> {data.stepType}
        </span>
        <span className="truncate text-sm font-medium">{data.stepName || data.stepId}</span>
      </button>

      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        className="nodrag nopan absolute -top-2 -right-2 rounded-full border bg-background"
        onClick={(e) => {
          e.stopPropagation();
          data.onDelete(data.stepId);
        }}
        aria-label={`Delete step ${data.stepId}`}
      >
        <Trash2 className="size-3" />
      </Button>

      {/* Conditional steps branch two ways -- one button per branch,
          instead of the single generic "+" every other step type gets. */}
      {isConditional ? (
        <>
          <AddStepPopoverButton
            onClick={() => data.onRequestAddStep(data.stepId, "if_true")}
            className="absolute -bottom-2 left-6 rounded-full border-green-400 text-green-600"
            ariaLabel={`Add step for the "true" branch of ${data.stepId}`}
            icon={<Check className="size-3" />}
          />
          <AddStepPopoverButton
            onClick={() => data.onRequestAddStep(data.stepId, "if_false")}
            className="absolute -bottom-2 -right-2 rounded-full border-red-400 text-red-600"
            ariaLabel={`Add step for the "false" branch of ${data.stepId}`}
            icon={<X className="size-3" />}
          />
        </>
      ) : (
        <AddStepPopoverButton
          onClick={() => data.onRequestAddStep(data.stepId)}
          className="absolute -bottom-2 -right-2 rounded-full"
          ariaLabel={`Add step after ${data.stepId}`}
        />
      )}

      <Handle type="source" position={Position.Right} />
    </div>
  );
}
