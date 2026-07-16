import { ChevronDown, ChevronRight, Clock, Code2, GitBranch, Globe, Trash2 } from "lucide-react";
import { useState } from "react";

import { AddStepPopoverButton } from "@/components/AddStepPopoverButton";
import type { BuilderStep } from "@/lib/builder-state";
import { ROOT_ANCHOR_ID } from "@/lib/builder-state";
import { cn } from "@/lib/utils";
import type { TriggerConfig } from "@/lib/trigger-config";

const TRIGGER_LABEL: Record<TriggerConfig["type"], string> = {
  manual: "Manual",
  schedule: "Schedule",
  webhook: "Webhook",
};

const STEP_ICON: Record<string, typeof Globe> = {
  http: Globe,
  delay: Clock,
  script: Code2,
  conditional: GitBranch,
};

/** A short, honest one-line summary of what this step does -- shown muted,
 * under the step id, the way a trace viewer shows a span's key detail.
 * Deliberately NOT execution duration/cost: this is a not-yet-saved draft,
 * nothing has run, so there is no real timing/cost data to show. Faking
 * placeholder numbers would be worse than not showing a metadata line at
 * all -- this shows the one real thing available pre-execution instead. */
function stepSummary(step: BuilderStep): string | null {
  switch (step.type) {
    case "http": {
      const method = String(step.config.method ?? "GET");
      const url = String(step.config.url ?? "");
      return url ? `${method} ${url}` : `${method} (no URL set)`;
    }
    case "delay":
      return `${step.config.duration_ms ?? 0}ms`;
    case "script": {
      const expr = String(step.config.expression ?? "");
      return expr || "(no expression set)";
    }
    case "conditional": {
      const expr = String(step.config.expression ?? "");
      return expr || "(no condition set)";
    }
    default:
      return null;
  }
}

interface BuilderStepListProps {
  steps: BuilderStep[];
  trigger: TriggerConfig;
  selectedId: string | null;
  onRequestAddStep: (parentId: string, branch?: "if_true" | "if_false") => void;
  onDelete: (id: string) => void;
  onSelect: (id: string) => void;
  onConfigureTrigger: () => void;
}

function StepRow({
  step,
  depth,
  branchLabel,
  isSelected,
  isCollapsed,
  hasChildren,
  onToggleCollapse,
  onRequestAddStep,
  onDelete,
  onSelect,
}: {
  step: BuilderStep;
  depth: number;
  branchLabel?: "if_true" | "if_false";
  isSelected: boolean;
  isCollapsed: boolean;
  hasChildren: boolean;
  onToggleCollapse: () => void;
  onRequestAddStep: BuilderStepListProps["onRequestAddStep"];
  onDelete: BuilderStepListProps["onDelete"];
  onSelect: BuilderStepListProps["onSelect"];
}) {
  const Icon = STEP_ICON[step.type] ?? Globe;
  const summary = stepSummary(step);

  return (
    <div style={{ marginLeft: depth * 20 }}>
      {branchLabel && (
        <div
          className={cn(
            "px-1 text-[10px] font-medium uppercase",
            branchLabel === "if_true" ? "text-green-600" : "text-red-600",
          )}
        >
          {branchLabel === "if_true" ? "if true →" : "if false →"}
        </div>
      )}
      <div
        className={cn(
          "group flex items-start gap-1.5 rounded-md border px-2 py-1.5",
          isSelected && "border-primary bg-primary/5",
        )}
      >
        <button
          type="button"
          onClick={onToggleCollapse}
          className={cn(
            "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded hover:bg-muted",
            !hasChildren && "invisible",
          )}
          aria-label={isCollapsed ? "Expand" : "Collapse"}
        >
          {isCollapsed ? <ChevronRight className="size-3" /> : <ChevronDown className="size-3" />}
        </button>

        <button
          type="button"
          onClick={() => onSelect(step.id)}
          className="min-w-0 flex-1 text-left"
        >
          <div className="flex items-center gap-1.5">
            <Icon className="size-3.5 shrink-0 text-muted-foreground" />
            <span className="truncate text-sm">{step.name || step.id}</span>
            {step.name && (
              <span className="truncate font-mono text-xs text-muted-foreground">{step.id}</span>
            )}
          </div>
          {summary && (
            <div className="truncate pl-5 text-xs text-muted-foreground">{summary}</div>
          )}
        </button>

        <div className="flex shrink-0 items-center gap-1 opacity-0 group-hover:opacity-100">
          {step.type === "conditional" ? (
            <>
              <AddStepPopoverButton
                onClick={() => onRequestAddStep(step.id, "if_true")}
                className="border-green-400 text-green-600"
                ariaLabel={`Add step for the "true" branch of ${step.id}`}
              />
              <AddStepPopoverButton
                onClick={() => onRequestAddStep(step.id, "if_false")}
                className="border-red-400 text-red-600"
                ariaLabel={`Add step for the "false" branch of ${step.id}`}
              />
            </>
          ) : (
            <AddStepPopoverButton
              onClick={() => onRequestAddStep(step.id)}
              className=""
              ariaLabel={`Add step after ${step.id}`}
            />
          )}
          <button
            type="button"
            onClick={() => onDelete(step.id)}
            className="inline-flex size-6 items-center justify-center rounded-full hover:bg-muted"
            aria-label={`Delete step ${step.id}`}
          >
            <Trash2 className="size-3" />
          </button>
        </div>
      </div>
    </div>
  );
}

function StepSubtree({
  stepsById,
  id,
  depth,
  branchLabel,
  visited,
  collapsed,
  onToggleCollapse,
  ...rest
}: {
  stepsById: Map<string, BuilderStep>;
  id: string;
  depth: number;
  branchLabel?: "if_true" | "if_false";
  visited: Set<string>;
  collapsed: Set<string>;
  onToggleCollapse: (id: string) => void;
  selectedId: string | null;
  onRequestAddStep: BuilderStepListProps["onRequestAddStep"];
  onDelete: BuilderStepListProps["onDelete"];
  onSelect: BuilderStepListProps["onSelect"];
}) {
  const step = stepsById.get(id);
  // Guards a cycle (shouldn't be reachable through the builder's own
  // actions, but this is rendering, not validation -- never hang the page
  // on unexpected state) and a dangling branch reference to an id that no
  // longer exists.
  if (!step || visited.has(id)) return null;
  const nextVisited = new Set(visited).add(id);

  const ifTrue = Array.isArray(step.config.if_true) ? (step.config.if_true as string[]) : [];
  const ifFalse = Array.isArray(step.config.if_false) ? (step.config.if_false as string[]) : [];
  const genericChildren =
    step.type === "conditional"
      ? []
      : [...stepsById.values()].filter((s) => s.depends_on.includes(id));
  const hasChildren = ifTrue.length + ifFalse.length + genericChildren.length > 0;
  const isCollapsed = collapsed.has(id);

  return (
    <div className="space-y-1">
      <StepRow
        step={step}
        depth={depth}
        branchLabel={branchLabel}
        isSelected={rest.selectedId === id}
        isCollapsed={isCollapsed}
        hasChildren={hasChildren}
        onToggleCollapse={() => onToggleCollapse(id)}
        onRequestAddStep={rest.onRequestAddStep}
        onDelete={rest.onDelete}
        onSelect={rest.onSelect}
      />
      {!isCollapsed && (
        <>
          {ifTrue.map((childId) => (
            <StepSubtree
              key={childId}
              stepsById={stepsById}
              id={childId}
              depth={depth + 1}
              branchLabel="if_true"
              visited={nextVisited}
              collapsed={collapsed}
              onToggleCollapse={onToggleCollapse}
              {...rest}
            />
          ))}
          {ifFalse.map((childId) => (
            <StepSubtree
              key={childId}
              stepsById={stepsById}
              id={childId}
              depth={depth + 1}
              branchLabel="if_false"
              visited={nextVisited}
              collapsed={collapsed}
              onToggleCollapse={onToggleCollapse}
              {...rest}
            />
          ))}
          {genericChildren.map((child) => (
            <StepSubtree
              key={child.id}
              stepsById={stepsById}
              id={child.id}
              depth={depth + 1}
              visited={nextVisited}
              collapsed={collapsed}
              onToggleCollapse={onToggleCollapse}
              {...rest}
            />
          ))}
        </>
      )}
    </div>
  );
}

// A nested/collapsible trace-style view of the DAG (inspired by
// observability trace viewers like Langfuse) instead of a flat list --
// same branch structure the canvas draws, indented by depth, with a
// chevron toggle per parent. Both this panel and the canvas derive from
// the same `steps` array (single source of truth); this component only
// decides how to lay it out as a tree.
export function BuilderStepList({
  steps,
  trigger,
  selectedId,
  onRequestAddStep,
  onDelete,
  onSelect,
  onConfigureTrigger,
}: BuilderStepListProps) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const stepsById = new Map(steps.map((s) => [s.id, s] as const));
  const roots = steps.filter((s) => s.depends_on.length === 0);

  function toggleCollapse(id: string) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div className="space-y-2 overflow-auto">
      <div
        className={cn(
          "flex items-center justify-between rounded-md border bg-primary/5 px-3 py-2",
          selectedId === ROOT_ANCHOR_ID && "border-primary",
        )}
      >
        <button type="button" onClick={onConfigureTrigger} className="text-left">
          <div className="text-xs uppercase text-muted-foreground">Trigger</div>
          <div className="text-sm font-medium">{TRIGGER_LABEL[trigger.type]}</div>
        </button>
        <AddStepPopoverButton
          onClick={() => onRequestAddStep(ROOT_ANCHOR_ID)}
          className="shrink-0"
          ariaLabel="Add the first step"
        />
      </div>

      {roots.map((root) => (
        <StepSubtree
          key={root.id}
          stepsById={stepsById}
          id={root.id}
          depth={0}
          visited={new Set()}
          collapsed={collapsed}
          onToggleCollapse={toggleCollapse}
          selectedId={selectedId}
          onRequestAddStep={onRequestAddStep}
          onDelete={onDelete}
          onSelect={onSelect}
        />
      ))}

      {steps.length === 0 && (
        <p className="px-1 text-xs text-muted-foreground">
          No steps yet -- use the + next to Trigger to add the first one.
        </p>
      )}
    </div>
  );
}
