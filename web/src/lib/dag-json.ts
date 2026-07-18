// Pure serialize/parse for the code-view side of the Visual <-> Code
// toggle (WorkflowBuilderPage). Kept dependency-free and separately
// unit-testable, same reasoning as builder-state.ts and dag-validate.ts.

import type { BuilderStep } from "./builder-state";

// Shown in Code mode instead of an empty `{"steps": []}` when the builder
// canvas has no steps yet -- a brand-new user hand-writing JSON has nothing
// else teaching them the shape (id/type/depends_on/config per step type,
// how conditional branches and cross-step expression references work).
// Deliberately not real config a user would want to keep as-is; the id
// pattern here (`fetch_1`, `wait_2`, ...) mirrors the visual builder's
// auto-generated `{type}_{counter}` ids as a readable convention, not a
// requirement -- ids are validated server-side only for non-empty +
// uniqueness (see docs/workflow-crud.md).
export const EXAMPLE_DAG_JSON = JSON.stringify(
  {
    name: "my-workflow",
    steps: [
      {
        id: "fetch_1",
        type: "http",
        depends_on: [],
        config: { method: "GET", url: "https://example.com" },
      },
      {
        id: "wait_2",
        type: "delay",
        depends_on: ["fetch_1"],
        config: { duration_ms: 1000 },
      },
      {
        id: "check_3",
        type: "conditional",
        depends_on: ["wait_2"],
        config: {
          expression: 'steps["fetch_1"]["output"]["status_code"] == 200',
          if_true: [],
          if_false: [],
        },
      },
    ],
  },
  null,
  2,
);

export function serializeDag(name: string, steps: BuilderStep[]): string {
  const dagDefinition = {
    name: name || "workflow",
    steps: steps.map((s) => ({
      id: s.id,
      type: s.type,
      name: s.name,
      depends_on: s.depends_on,
      config: s.config,
      retry: s.retry,
      timeout_ms: s.timeout_ms,
    })),
  };
  return JSON.stringify(dagDefinition, null, 2);
}

export type ParseDagResult =
  | { ok: true; name: string; steps: BuilderStep[] }
  | { ok: false; error: string };

// Deliberately loose shape validation (not the full validateDag pass) --
// this only needs to guarantee the parsed JSON is safe to dispatch into
// builderReducer's "reset" action (a BuilderStep[] array of the right
// rough shape). Real semantic checks (dangling depends_on, cycles, missing
// config fields) still run through validateDag on Save, same as edits made
// in visual mode -- duplicating that here would just be two places to keep
// in sync.
export function parseDag(json: string): ParseDagResult {
  let parsed: unknown;
  try {
    parsed = JSON.parse(json);
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Invalid JSON." };
  }

  if (typeof parsed !== "object" || parsed === null) {
    return { ok: false, error: "Expected a JSON object with 'name' and 'steps'." };
  }
  const obj = parsed as Record<string, unknown>;

  if (!Array.isArray(obj.steps)) {
    return { ok: false, error: "'steps' must be an array." };
  }

  const steps: BuilderStep[] = [];
  for (const [index, raw] of obj.steps.entries()) {
    if (typeof raw !== "object" || raw === null) {
      return { ok: false, error: `Step at index ${index} must be an object.` };
    }
    const step = raw as Record<string, unknown>;
    if (typeof step.id !== "string" || step.id.trim() === "") {
      return { ok: false, error: `Step at index ${index} is missing a string 'id'.` };
    }
    if (typeof step.type !== "string") {
      return { ok: false, error: `Step '${step.id}' is missing a string 'type'.` };
    }
    if (step.depends_on !== undefined && !Array.isArray(step.depends_on)) {
      return { ok: false, error: `Step '${step.id}': 'depends_on' must be an array.` };
    }
    if (step.config !== undefined && (typeof step.config !== "object" || step.config === null)) {
      return { ok: false, error: `Step '${step.id}': 'config' must be an object.` };
    }
    steps.push({
      id: step.id,
      type: step.type,
      name: typeof step.name === "string" ? step.name : undefined,
      depends_on: (step.depends_on as string[] | undefined) ?? [],
      config: (step.config as Record<string, unknown> | undefined) ?? {},
      retry: step.retry as BuilderStep["retry"],
      timeout_ms: typeof step.timeout_ms === "number" ? step.timeout_ms : undefined,
    });
  }

  const name = typeof obj.name === "string" ? obj.name : "";
  return { ok: true, name, steps };
}
