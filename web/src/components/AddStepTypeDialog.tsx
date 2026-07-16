import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { BuilderStepType } from "@/lib/builder-state";

const STEP_TYPE_OPTIONS: { value: BuilderStepType; label: string; hint: string }[] = [
  { value: "http", label: "HTTP request", hint: "Call an external API" },
  { value: "delay", label: "Delay", hint: "Wait a fixed duration" },
  { value: "script", label: "Script (expression)", hint: "A safe, sandboxed expression" },
  { value: "conditional", label: "Conditional branch", hint: "Branch on true/false" },
];

// Single dialog for every "+" in the builder (canvas nodes, side list,
// trigger node) -- one Dialog instance, controlled by WorkflowBuilderPage's
// lifted `addStepTarget` state, instead of each "+" owning its own
// popover/open state. See AddStepPopoverButton's comment for why.
export function AddStepTypeDialog({
  open,
  onOpenChange,
  onPick,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onPick: (stepType: BuilderStepType) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add a step</DialogTitle>
        </DialogHeader>
        <div className="flex flex-col gap-1">
          {STEP_TYPE_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              className="flex flex-col items-start gap-0.5 rounded-md border px-3 py-2 text-left hover:bg-muted"
              onClick={() => onPick(opt.value)}
            >
              <span className="text-sm font-medium">{opt.label}</span>
              <span className="text-xs text-muted-foreground">{opt.hint}</span>
            </button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
