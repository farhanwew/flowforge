import { Plus } from "lucide-react";

// A plain trigger button -- all the "which picker is open" state now lives
// in one place (WorkflowBuilderPage's addStepTarget), rendered through a
// single AddStepTypeDialog. This used to own its own open/close state via a
// hand-rolled portal + outside-click listener, which was unreliable (opened
// then immediately closed, in both the canvas AND the plain-DOM side list --
// so it was never a React Flow pointer-event issue, it was this component's
// own custom logic). Reusing the same Dialog primitive that already works
// elsewhere in this app (StepConfigSheet, the webhook-reveal dialog)
// eliminates that whole fragile surface instead of debugging it further.
export function AddStepPopoverButton({
  onClick,
  className,
  ariaLabel,
  icon,
}: {
  onClick: () => void;
  className: string;
  ariaLabel: string;
  icon?: React.ReactNode;
}) {
  return (
    <button
      type="button"
      // nodrag nopan: keeps React Flow from hijacking the pointer for its
      // own drag/pan gesture when this button sits inside a canvas node.
      className={`nodrag nopan inline-flex size-6 items-center justify-center rounded-full border bg-background hover:bg-muted ${className}`}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      aria-label={ariaLabel}
    >
      {icon ?? <Plus className="size-3" />}
    </button>
  );
}
