// Client-side DAG validation mirroring the server-side validator
// (backend/app/engine/validator.py). Pure functions, no network —
// unit-testable identically to builder-state.ts. Catches errors before
// the user hits Save, instead of surfacing them only after the server
// responds with a 422.
//
// Prompts/08-workflow-completeness.md — extra item (not in the 13 spec
// items, but surfaced as a prerequisite for a reliable builder UX).

import type { BuilderStep } from "./builder-state";

const ALLOWED_TYPES = new Set(["http", "delay", "script", "conditional"]);

export interface ValidationResult {
  ok: boolean;
  errors: string[];
}

export function ok(): ValidationResult {
  return { ok: true, errors: [] };
}

export function fail(errors: string[]): ValidationResult {
  return { ok: false, errors };
}

export function validateDag(steps: BuilderStep[]): ValidationResult {
  const errors: string[] = [];

  // Empty DAG
  if (steps.length === 0) {
    errors.push("Add at least one step before saving. Click the + button next to the trigger node to add your first step.");
  }

  // Duplicate IDs
  const ids = new Set<string>();
  for (const step of steps) {
    if (ids.has(step.id)) {
      errors.push(`Duplicate step id: '${step.id}'.`);
    }
    ids.add(step.id);
  }

  // Invalid step type
  for (const step of steps) {
    if (!ALLOWED_TYPES.has(step.type)) {
      errors.push(`Step '${step.id}': unknown type '${step.type}'.`);
    }
  }

  // Missing dependency references + cycle detection (Kahn's algorithm)
  const stepById = new Map<string, BuilderStep>();
  for (const step of steps) stepById.set(step.id, step);

  const inDegree = new Map<string, number>();
  const dependents = new Map<string, string[]>();
  for (const step of steps) {
    inDegree.set(step.id, 0);
    dependents.set(step.id, []);
  }

  for (const step of steps) {
    for (const depId of step.depends_on) {
      if (!stepById.has(depId)) {
        errors.push(`Step '${step.id}' depends on unknown step '${depId}'.`);
        continue;
      }
      inDegree.set(step.id, (inDegree.get(step.id) ?? 0) + 1);
      dependents.get(depId)?.push(step.id);
    }
  }

  // Kahn's algorithm for cycle detection
  const ready: string[] = [];
  for (const [id, deg] of inDegree) {
    if (deg === 0) ready.push(id);
  }
  ready.sort();
  const order: string[] = [];

  while (ready.length > 0) {
    ready.sort();
    const current = ready.shift()!;
    order.push(current);
    for (const depId of dependents.get(current) ?? []) {
      const newDeg = (inDegree.get(depId) ?? 1) - 1;
      inDegree.set(depId, newDeg);
      if (newDeg === 0) ready.push(depId);
    }
  }

  if (order.length !== steps.length) {
    const remaining = new Set(steps.map((s) => s.id));
    for (const id of order) remaining.delete(id);
    errors.push(`Cycle detected involving step(s): ${[...remaining].sort().join(", ")}.`);
  }

  // Per-type config validation
  for (const step of steps) {
    const cfg = step.config;
    switch (step.type) {
      case "http": {
        if (!cfg.url || typeof cfg.url !== "string" || cfg.url.trim() === "") {
          errors.push(`Step '${step.id}': HTTP config requires a non-empty 'url'.`);
        }
        if (cfg.method && !["GET", "POST", "PUT", "PATCH", "DELETE"].includes(String(cfg.method))) {
          errors.push(
            `Step '${step.id}': HTTP method '${cfg.method}' must be one of GET/POST/PUT/PATCH/DELETE.`,
          );
        }
        break;
      }
      case "delay": {
        if (cfg.duration_ms === undefined || typeof cfg.duration_ms !== "number" || cfg.duration_ms < 0) {
          errors.push(`Step '${step.id}': delay config requires non-negative 'duration_ms'.`);
        }
        break;
      }
      case "script": {
        if (cfg.expression === undefined || typeof cfg.expression !== "string") {
          errors.push(`Step '${step.id}': script config requires a string 'expression'.`);
        }
        break;
      }
      case "conditional": {
        if (cfg.expression === undefined || typeof cfg.expression !== "string") {
          errors.push(`Step '${step.id}': conditional config requires a string 'expression'.`);
        }
        // Branch coupling: targets listed in if_true/if_false must declare
        // depends_on on the conditional step.
        const ifTrue: string[] = Array.isArray(cfg.if_true) ? cfg.if_true : [];
        const ifFalse: string[] = Array.isArray(cfg.if_false) ? cfg.if_false : [];
        for (const targetId of [...ifTrue, ...ifFalse]) {
          if (!stepById.has(targetId)) {
            errors.push(
              `Step '${step.id}': conditional branches to unknown step '${targetId}'.`,
            );
          } else {
            const target = stepById.get(targetId)!;
            if (!target.depends_on.includes(step.id)) {
              errors.push(
                `Step '${targetId}' is a branch target of conditional '${step.id}' but does not declare depends_on: ['${step.id}'].`,
              );
            }
          }
        }
        break;
      }
    }
  }

  if (errors.length > 0) return fail(errors);
  return ok();
}
