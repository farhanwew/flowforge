import { describe, expect, it } from "vitest";

import { ok, validateDag } from "./dag-validate";
import type { BuilderStep } from "./builder-state";

function step(
  id: string,
  type: string,
  dependsOn: string[] = [],
  config: Record<string, unknown> = {},
): BuilderStep {
  return { id, type, depends_on: dependsOn, config };
}

describe("validateDag", () => {
  it("accepts a valid linear DAG", () => {
    const steps = [
      step("a", "http", [], { url: "https://x.test" }),
      step("b", "delay", ["a"], { duration_ms: 100 }),
    ];
    expect(validateDag(steps)).toEqual(ok());
  });

  it("rejects empty steps array", () => {
    expect(validateDag([]).errors.some((e) => e.includes("Add at least one step"))).toBe(true);
  });

  it("rejects duplicate step ids", () => {
    const steps = [
      step("a", "delay", [], { duration_ms: 1 }),
      step("a", "delay", [], { duration_ms: 1 }),
    ];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("Duplicate"))).toBe(true);
  });

  it("rejects unknown step type", () => {
    const steps = [step("a", "carrier_pigeon", [], {})];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("unknown type"))).toBe(true);
  });

  it("rejects reference to missing step", () => {
    const steps = [step("a", "delay", ["ghost"], { duration_ms: 1 })];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("unknown step"))).toBe(true);
  });

  it("rejects a cycle", () => {
    const steps = [
      step("a", "delay", ["b"], { duration_ms: 1 }),
      step("b", "delay", ["a"], { duration_ms: 1 }),
    ];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("Cycle detected"))).toBe(true);
  });

  it("rejects http step without url", () => {
    const steps = [step("a", "http", [], {})];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("url"))).toBe(true);
  });

  it("rejects delay step without duration_ms", () => {
    const steps = [step("a", "delay", [], {})];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("duration_ms"))).toBe(true);
  });

  it("rejects script step without expression", () => {
    const steps = [step("a", "script", [], {})];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("expression"))).toBe(true);
  });

  it("rejects conditional step without expression", () => {
    const steps = [step("a", "conditional", [], {})];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("expression"))).toBe(true);
  });

  it("rejects conditional branch target without depends_on", () => {
    const steps = [
      step("check", "conditional", [], { expression: "True", if_true: ["yes"], if_false: [] }),
      step("yes", "script", [], { expression: "1" }),
    ];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("branch target"))).toBe(true);
  });

  it("accepts correctly coupled conditional DAG", () => {
    const steps = [
      step("a", "delay", [], { duration_ms: 1 }),
      step("branch", "conditional", ["a"], { expression: "True", if_true: ["yes"], if_false: ["no"] }),
      step("yes", "script", ["branch"], { expression: "1" }),
      step("no", "script", ["branch"], { expression: "0" }),
    ];
    expect(validateDag(steps)).toEqual(ok());
  });

  it("accepts convergence (multi-parent node)", () => {
    const steps = [
      step("a", "http", [], { url: "https://x.test" }),
      step("b", "delay", [], { duration_ms: 100 }),
      step("c", "script", ["a", "b"], { expression: "1" }),
    ];
    expect(validateDag(steps)).toEqual(ok());
  });

  it("rejects negative duration_ms", () => {
    const steps = [step("a", "delay", [], { duration_ms: -5 })];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("duration_ms"))).toBe(true);
  });

  it("rejects invalid HTTP method", () => {
    const steps = [step("a", "http", [], { url: "https://x.test", method: "HEAD" })];
    const result = validateDag(steps);
    expect(result.ok).toBe(false);
    expect(result.errors.some((e) => e.includes("method"))).toBe(true);
  });

  it("accepts empty string expression (minimal valid script)", () => {
    const steps = [step("a", "script", [], { expression: "" })];
    expect(validateDag(steps)).toEqual(ok());
  });
});
