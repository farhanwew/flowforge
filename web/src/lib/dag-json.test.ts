import { describe, expect, it } from "vitest";

import type { BuilderStep } from "./builder-state";
import { EXAMPLE_DAG_JSON, parseDag, serializeDag } from "./dag-json";
import { validateDag } from "./dag-validate";

const STEPS: BuilderStep[] = [
  { id: "fetch", type: "http", depends_on: [], config: { method: "GET", url: "https://x" } },
  { id: "wait", type: "delay", depends_on: ["fetch"], config: { duration_ms: 500 } },
];

describe("serializeDag", () => {
  it("produces pretty-printed JSON with name and steps", () => {
    const json = serializeDag("my-flow", STEPS);
    const parsed = JSON.parse(json);
    expect(parsed.name).toBe("my-flow");
    expect(parsed.steps).toHaveLength(2);
    expect(json).toContain("\n  ");
  });

  it("falls back to 'workflow' for an empty name", () => {
    const parsed = JSON.parse(serializeDag("", STEPS));
    expect(parsed.name).toBe("workflow");
  });
});

describe("parseDag", () => {
  it("round-trips serializeDag's output", () => {
    const result = parseDag(serializeDag("my-flow", STEPS));
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.name).toBe("my-flow");
      expect(result.steps).toHaveLength(2);
      expect(result.steps[0].id).toBe("fetch");
      expect(result.steps[1].depends_on).toEqual(["fetch"]);
    }
  });

  it("rejects invalid JSON without throwing", () => {
    const result = parseDag("{ not valid json");
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toBeTruthy();
  });

  it("rejects a JSON value that isn't an object", () => {
    const result = parseDag("[]");
    expect(result.ok).toBe(false);
  });

  it("rejects a missing 'steps' array", () => {
    const result = parseDag('{"name": "x"}');
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toMatch(/steps/);
  });

  it("rejects a step missing 'id'", () => {
    const result = parseDag('{"name": "x", "steps": [{"type": "http"}]}');
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toMatch(/id/);
  });

  it("defaults missing depends_on/config to safe empties", () => {
    const result = parseDag('{"steps": [{"id": "a", "type": "delay"}]}');
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.steps[0].depends_on).toEqual([]);
      expect(result.steps[0].config).toEqual({});
    }
  });
});

describe("EXAMPLE_DAG_JSON", () => {
  it("parses successfully with 3 chained steps", () => {
    const result = parseDag(EXAMPLE_DAG_JSON);
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.steps).toHaveLength(3);
      expect(result.steps[1].depends_on).toEqual([result.steps[0].id]);
      expect(result.steps[2].depends_on).toEqual([result.steps[1].id]);
    }
  });

  it("passes full DAG validation as-is (directly saveable)", () => {
    const result = parseDag(EXAMPLE_DAG_JSON);
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(validateDag(result.steps)).toEqual({ ok: true, errors: [] });
    }
  });
});
