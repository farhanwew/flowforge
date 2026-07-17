// Pure reducer for the interactive DAG builder canvas (branch 07 scope
// revision -- see Prompts/07-ai-feature.md). Kept dependency-free like
// run-events.ts, for the same reason: directly unit-testable
// (builder-state.test.ts), so the actual React Flow wiring
// (WorkflowBuilderPage) is a thin shell around it.
//
// Deliberately does NOT generate ids itself (add_child's newId is supplied
// by the caller) -- a reducer that calls crypto.randomUUID() internally
// isn't pure and can't be asserted against deterministically.

export type BuilderStepType = "http" | "delay" | "script" | "conditional";

export interface RetryConfig {
  max_attempts: number;
  backoff: "exponential" | "fixed";
  initial_delay_ms: number;
  max_delay_ms: number;
}

export interface BuilderStep {
  id: string;
  type: string;
  name?: string;
  depends_on: string[];
  config: Record<string, unknown>;
  // Step-level, not part of `config` -- has existed in the engine schema
  // since branch 02 (StepDefinition.retry/timeout_ms), but nothing in the
  // builder ever exposed it, so every step silently got the server's
  // defaults (max_attempts: 1, timeout_ms: 30000) with no way to change
  // them. Left undefined (omitted from the saved dag_definition -- the
  // server fills in its own defaults) unless the user actually edits them.
  // See Prompts/08-workflow-completeness.md item 5.
  retry?: RetryConfig;
  timeout_ms?: number;
}

export interface BuilderState {
  steps: BuilderStep[];
}

// "start" is never a BuilderStep -- it's a purely visual anchor for the
// canvas's trigger-config node (WorkflowBuilderPage renders it separately,
// outside `state.steps`, and it never reaches dag_definition). Adding a
// child to this id produces a true DAG root (depends_on: []), not a step
// that depends on a nonexistent "start" step -- the server validator would
// reject a depends_on reference to an id that isn't in `steps`.
export const ROOT_ANCHOR_ID = "start";

// Every newly created step starts with a config that already passes the
// server's per-type validation -- an empty {} looks harmless client-side
// but fails immediately on Save ("url: Field required" / "duration_ms:
// Field required"), and nothing before this forced the user to open the
// config sheet first. url/expression default to "" (a syntactically
// valid, if useless, string) since neither has a safe non-empty default;
// duration_ms defaults to a real usable value.
export function defaultConfigFor(type: BuilderStepType): Record<string, unknown> {
  switch (type) {
    case "http":
      return { method: "GET", url: "" };
    case "delay":
      return { duration_ms: 1000 };
    case "script":
      return { expression: "" };
    case "conditional":
      return { expression: "", if_true: [], if_false: [] };
  }
}

export function initialBuilderState(): BuilderState {
  return { steps: [] };
}

export type BuilderAction =
  | { type: "reset"; steps: BuilderStep[] }
  | {
      type: "add_child";
      parentId: string;
      newId: string;
      stepType: BuilderStepType;
      // Required when the parent is a conditional step -- which of its two
      // branch lists (config.if_true / config.if_false) the new step joins.
      // The branch-02 validator requires a branch target to declare
      // depends_on: [conditional_id], which every add_child already does,
      // AND the conditional to list the target's id in the matching branch
      // array -- this is the other half of that coupling.
      branch?: "if_true" | "if_false";
    }
  | { type: "delete"; id: string }
  | { type: "update_config"; id: string; config: Record<string, unknown> }
  | { type: "rename"; id: string; name: string }
  | { type: "update_retry_timeout"; id: string; retry: RetryConfig; timeout_ms: number };

function stripBranchReferences(step: BuilderStep, removedId: string): BuilderStep {
  if (step.type !== "conditional") return step;
  const ifTrue = Array.isArray(step.config.if_true) ? (step.config.if_true as string[]) : [];
  const ifFalse = Array.isArray(step.config.if_false) ? (step.config.if_false as string[]) : [];
  if (!ifTrue.includes(removedId) && !ifFalse.includes(removedId)) return step;
  return {
    ...step,
    config: {
      ...step.config,
      if_true: ifTrue.filter((id) => id !== removedId),
      if_false: ifFalse.filter((id) => id !== removedId),
    },
  };
}

export function builderReducer(state: BuilderState, action: BuilderAction): BuilderState {
  switch (action.type) {
    case "reset":
      return { steps: action.steps };

    case "add_child": {
      if (state.steps.some((s) => s.id === action.newId)) return state; // id collision guard
      const parent = state.steps.find((s) => s.id === action.parentId);
      const newStep: BuilderStep = {
        id: action.newId,
        type: action.stepType,
        depends_on: action.parentId === ROOT_ANCHOR_ID ? [] : [action.parentId],
        config: defaultConfigFor(action.stepType),
      };
      let steps = [...state.steps, newStep];
      if (parent?.type === "conditional" && action.branch) {
        steps = steps.map((s) => {
          if (s.id !== parent.id) return s;
          const existing = Array.isArray(s.config[action.branch!])
            ? (s.config[action.branch!] as string[])
            : [];
          return { ...s, config: { ...s.config, [action.branch!]: [...existing, action.newId] } };
        });
      }
      return { steps };
    }

    case "delete": {
      const target = state.steps.find((s) => s.id === action.id);
      if (!target) return state;
      const remaining = state.steps
        .filter((s) => s.id !== action.id)
        .map((s) => {
          const cleaned = stripBranchReferences(s, action.id);
          if (!cleaned.depends_on.includes(action.id)) return cleaned;
          // Skip-connect: the deleted node's own parents take its place in
          // every child's depends_on, so removing a middle node doesn't
          // orphan the subtree below it. Deleting a root (depends_on: [])
          // just drops the edge -- its children become new roots.
          const reconnected = new Set(cleaned.depends_on.filter((d) => d !== action.id));
          for (const parentId of target.depends_on) reconnected.add(parentId);
          return { ...cleaned, depends_on: [...reconnected] };
        });
      return { steps: remaining };
    }

    case "update_config": {
      return {
        steps: state.steps.map((s) =>
          s.id === action.id ? { ...s, config: action.config } : s,
        ),
      };
    }

    case "rename": {
      return {
        steps: state.steps.map((s) =>
          s.id === action.id ? { ...s, name: action.name || undefined } : s,
        ),
      };
    }

    case "update_retry_timeout": {
      return {
        steps: state.steps.map((s) =>
          s.id === action.id
            ? { ...s, retry: action.retry, timeout_ms: action.timeout_ms }
            : s,
        ),
      };
    }

    default:
      return state;
  }
}
