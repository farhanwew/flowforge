// Pure reducer for the interactive DAG builder canvas (branch 07 scope
// revision -- see Prompts/07-ai-feature.md). Kept dependency-free like
// run-events.ts, for the same reason: directly unit-testable
// (builder-state.test.ts), so the actual React Flow wiring
// (WorkflowBuilderPage) is a thin shell around it.
//
// Deliberately does NOT generate ids itself (add_child's newId is supplied
// by the caller) -- a reducer that calls crypto.randomUUID() internally
// isn't pure and can't be asserted against deterministically.

// "conditional" is deferred from the *interactive* builder -- its two
// branch lists plus the depends_on coupling (Prompts/07-ai-feature.md)
// don't fit "grow only via add-child", so the `+` picker only offers these
// three. AI generation can still return a conditional step (the backend
// validator supports it), so BuilderStep.type stays a plain `string` below
// rather than this narrower union -- a generated DAG's conditional nodes
// still render on the canvas via `reset` instead of being silently dropped
// or crashing; they're just not editable/addable through the picker.
export type BuilderStepType = "http" | "delay" | "script";

export interface BuilderStep {
  id: string;
  type: string;
  depends_on: string[];
  config: Record<string, unknown>;
}

export interface BuilderState {
  steps: BuilderStep[];
}

export function initialBuilderState(rootId: string, rootType: BuilderStepType): BuilderState {
  return { steps: [{ id: rootId, type: rootType, depends_on: [], config: {} }] };
}

export type BuilderAction =
  | { type: "reset"; steps: BuilderStep[] }
  | { type: "add_child"; parentId: string; newId: string; stepType: BuilderStepType }
  | { type: "delete"; id: string }
  | { type: "update_config"; id: string; config: Record<string, unknown> };

export function builderReducer(state: BuilderState, action: BuilderAction): BuilderState {
  switch (action.type) {
    case "reset":
      return { steps: action.steps };

    case "add_child": {
      if (state.steps.some((s) => s.id === action.newId)) return state; // id collision guard
      const newStep: BuilderStep = {
        id: action.newId,
        type: action.stepType,
        depends_on: [action.parentId],
        config: {},
      };
      return { steps: [...state.steps, newStep] };
    }

    case "delete": {
      const target = state.steps.find((s) => s.id === action.id);
      if (!target) return state;
      const remaining = state.steps
        .filter((s) => s.id !== action.id)
        .map((s) => {
          if (!s.depends_on.includes(action.id)) return s;
          // Skip-connect: the deleted node's own parents take its place in
          // every child's depends_on, so removing a middle node doesn't
          // orphan the subtree below it. Deleting a root (depends_on: [])
          // just drops the edge -- its children become new roots.
          const reconnected = new Set(s.depends_on.filter((d) => d !== action.id));
          for (const parentId of target.depends_on) reconnected.add(parentId);
          return { ...s, depends_on: [...reconnected] };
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

    default:
      return state;
  }
}
