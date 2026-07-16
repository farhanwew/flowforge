// Single source of truth for status -> color across the whole app -- every
// view that colors a node or badge imports from here, never a local copy.
// See Prompts/06-realtime-dashboard.md: "DAG node status vocabulary".

// RunStep vocabulary (branch 02) -- what a DAG node can show.
export type StepStatus =
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "skipped"
  | "timed_out";

// Run vocabulary (branch 05) -- includes two run-level-only statuses with
// no single-node representation; surfaced as a run-level banner instead.
export type RunStatus =
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "timed_out"
  | "cancelled"
  | "interrupted";

interface StatusStyle {
  /** Tailwind classes for a shadcn <Badge>. */
  badgeClass: string;
  /** Hex color for a React Flow node fill (can't use Tailwind classes
   * inside inline SVG/canvas styling the way React Flow renders borders). */
  nodeColor: string;
  label: string;
}

const STEP_STYLES: Record<StepStatus, StatusStyle> = {
  pending: { badgeClass: "bg-muted text-muted-foreground", nodeColor: "#94a3b8", label: "Pending" },
  running: { badgeClass: "bg-blue-100 text-blue-700", nodeColor: "#3b82f6", label: "Running" },
  succeeded: { badgeClass: "bg-green-100 text-green-700", nodeColor: "#22c55e", label: "Succeeded" },
  failed: { badgeClass: "bg-red-100 text-red-700", nodeColor: "#ef4444", label: "Failed" },
  skipped: { badgeClass: "bg-slate-100 text-slate-500", nodeColor: "#cbd5e1", label: "Skipped" },
  timed_out: { badgeClass: "bg-amber-100 text-amber-700", nodeColor: "#f59e0b", label: "Timed out" },
};

// Run-level-only statuses reuse a step-shaped style for the banner; they
// never appear as a node color since a run isn't a node.
const RUN_ONLY_STYLES: Record<"cancelled" | "interrupted", StatusStyle> = {
  cancelled: { badgeClass: "bg-slate-200 text-slate-600", nodeColor: "#94a3b8", label: "Cancelled" },
  interrupted: { badgeClass: "bg-orange-100 text-orange-700", nodeColor: "#fb923c", label: "Interrupted" },
};

export function stepStatusStyle(status: string): StatusStyle {
  return (STEP_STYLES as Record<string, StatusStyle>)[status] ?? STEP_STYLES.pending;
}

export function runStatusStyle(status: string): StatusStyle {
  return (
    (STEP_STYLES as Record<string, StatusStyle>)[status] ??
    (RUN_ONLY_STYLES as Record<string, StatusStyle>)[status] ??
    STEP_STYLES.pending
  );
}

export function isTerminalRunStatus(status: string): boolean {
  return status !== "pending" && status !== "running";
}
