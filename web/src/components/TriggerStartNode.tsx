import { Handle, Position } from "@xyflow/react";

import { AddStepPopoverButton } from "@/components/AddStepPopoverButton";
import { cn } from "@/lib/utils";
import type { TriggerConfig } from "@/lib/trigger-config";

export interface TriggerStartNodeData {
  trigger: TriggerConfig;
  onConfigureTrigger: () => void;
  onRequestAddStep: () => void;
  isSelected: boolean;
}

const TRIGGER_LABEL: Record<TriggerConfig["type"], string> = {
  manual: "Manual",
  schedule: "Schedule",
  webhook: "Webhook",
};

// Visually distinct from BuilderStepNode (rounded pill, no delete button --
// a workflow always has exactly one trigger) -- this represents *how the
// workflow gets triggered*, not a DAG step. Its config never reaches
// dag_definition; see lib/trigger-config.ts and WorkflowBuilderPage's save
// flow (schedule/webhook are separate API calls after the workflow itself
// is created).
export function TriggerStartNode({ data }: { data: TriggerStartNodeData }) {
  return (
    <div className="relative">
      <button
        type="button"
        onClick={data.onConfigureTrigger}
        className={cn(
          "nodrag nopan flex w-full flex-col items-start gap-0.5 rounded-full border-2 border-primary bg-primary/5 px-4 py-2 text-left shadow-sm hover:bg-primary/10",
          data.isSelected && "ring-2 ring-primary/40",
        )}
      >
        <span className="text-xs uppercase text-muted-foreground">Trigger</span>
        <span className="truncate text-sm font-medium">{TRIGGER_LABEL[data.trigger.type]}</span>
      </button>

      <AddStepPopoverButton
        onClick={data.onRequestAddStep}
        className="absolute -bottom-2 -right-2 rounded-full"
        ariaLabel="Add the first step"
      />

      <Handle type="source" position={Position.Right} />
    </div>
  );
}
