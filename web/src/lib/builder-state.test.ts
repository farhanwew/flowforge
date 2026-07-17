import { describe, expect, it } from "vitest";

import {
  ROOT_ANCHOR_ID,
  builderReducer,
  defaultConfigFor,
  initialBuilderState,
} from "./builder-state";

describe("defaultConfigFor", () => {
  it("seeds a config that would pass server validation for each type", () => {
    expect(defaultConfigFor("http")).toEqual({ method: "GET", url: "" });
    expect(defaultConfigFor("delay")).toEqual({ duration_ms: 1000 });
    expect(defaultConfigFor("script")).toEqual({ expression: "" });
    expect(defaultConfigFor("conditional")).toEqual({
      expression: "",
      if_true: [],
      if_false: [],
    });
  });
});

describe("builderReducer", () => {
  it("starts empty -- the trigger/Start node is not a step", () => {
    expect(initialBuilderState()).toEqual({ steps: [] });
  });

  it("add_child off the root anchor creates a true DAG root (depends_on: [])", () => {
    const state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    expect(state.steps).toEqual([
      { id: "a", type: "http", depends_on: [], config: defaultConfigFor("http") },
    ]);
  });

  it("add_child off a real step depends on that step", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "delay",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "a",
      newId: "b",
      stepType: "script",
    });
    expect(state.steps).toHaveLength(2);
    expect(state.steps[1]).toEqual({
      id: "b",
      type: "script",
      depends_on: ["a"],
      config: defaultConfigFor("script"),
    });
  });

  it("add_child is a no-op on an id collision", () => {
    const state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    const again = builderReducer(state, {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "delay",
    });
    expect(again.steps).toHaveLength(1);
  });

  it("a conditional's + if-true / + if-false append to the matching branch list", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "check",
      stepType: "conditional",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "check",
      newId: "on_true",
      stepType: "http",
      branch: "if_true",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "check",
      newId: "on_false",
      stepType: "http",
      branch: "if_false",
    });

    const check = state.steps.find((s) => s.id === "check")!;
    expect(check.config.if_true).toEqual(["on_true"]);
    expect(check.config.if_false).toEqual(["on_false"]);
    // Both branch targets must declare depends_on: [conditional_id] -- the
    // branch-02 validator's coupling rule.
    expect(state.steps.find((s) => s.id === "on_true")!.depends_on).toEqual(["check"]);
    expect(state.steps.find((s) => s.id === "on_false")!.depends_on).toEqual(["check"]);
  });

  it("deleting a leaf just removes it", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "a",
      newId: "leaf",
      stepType: "delay",
    });
    state = builderReducer(state, { type: "delete", id: "leaf" });
    expect(state.steps.map((s) => s.id)).toEqual(["a"]);
  });

  it("deleting a middle node reconnects its children to its own parents (skip-connect)", () => {
    // a -> mid -> leaf
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "a",
      newId: "mid",
      stepType: "delay",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "mid",
      newId: "leaf",
      stepType: "script",
    });

    state = builderReducer(state, { type: "delete", id: "mid" });

    expect(state.steps.map((s) => s.id).sort()).toEqual(["a", "leaf"]);
    const leaf = state.steps.find((s) => s.id === "leaf")!;
    expect(leaf.depends_on).toEqual(["a"]);
  });

  it("deleting a root drops the edge -- its children become new roots", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "a",
      newId: "child",
      stepType: "delay",
    });
    state = builderReducer(state, { type: "delete", id: "a" });

    expect(state.steps).toEqual([
      { id: "child", type: "delay", depends_on: [], config: defaultConfigFor("delay") },
    ]);
  });

  it("deleting a conditional's branch target strips it from the conditional's config too", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "check",
      stepType: "conditional",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "check",
      newId: "on_true",
      stepType: "http",
      branch: "if_true",
    });

    state = builderReducer(state, { type: "delete", id: "on_true" });

    const check = state.steps.find((s) => s.id === "check")!;
    expect(check.config.if_true).toEqual([]);
    expect(state.steps.find((s) => s.id === "on_true")).toBeUndefined();
  });

  it("deleting a nonexistent id is a no-op", () => {
    const state = initialBuilderState();
    expect(builderReducer(state, { type: "delete", id: "ghost" })).toEqual(state);
  });

  it("update_config replaces only the target step's config", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "a",
      newId: "child",
      stepType: "delay",
    });
    state = builderReducer(state, {
      type: "update_config",
      id: "child",
      config: { duration_ms: 5000 },
    });

    expect(state.steps.find((s) => s.id === "child")!.config).toEqual({ duration_ms: 5000 });
    expect(state.steps.find((s) => s.id === "a")!.config).toEqual(defaultConfigFor("http"));
  });

  it("reset replaces the whole tree (e.g. an AI-generated draft)", () => {
    const generated = [
      { id: "a", type: "http" as const, depends_on: [], config: { url: "https://x" } },
      { id: "b", type: "delay" as const, depends_on: ["a"], config: { duration_ms: 1 } },
    ];
    const state = builderReducer(initialBuilderState(), { type: "reset", steps: generated });
    expect(state.steps).toEqual(generated);
  });

  it("rename sets the step name", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    state = builderReducer(state, { type: "rename", id: "a", name: "Fetch user" });
    expect(state.steps[0].name).toBe("Fetch user");
  });

  it("rename with empty string clears the name", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    state = builderReducer(state, { type: "rename", id: "a", name: "Named" });
    state = builderReducer(state, { type: "rename", id: "a", name: "" });
    expect(state.steps[0].name).toBeUndefined();
  });

  it("update_retry_timeout sets retry/timeout_ms without touching config", () => {
    let state = builderReducer(initialBuilderState(), {
      type: "add_child",
      parentId: ROOT_ANCHOR_ID,
      newId: "a",
      stepType: "http",
    });
    const retry = {
      max_attempts: 5,
      backoff: "fixed" as const,
      initial_delay_ms: 2000,
      max_delay_ms: 10000,
    };
    state = builderReducer(state, {
      type: "update_retry_timeout",
      id: "a",
      retry,
      timeout_ms: 15000,
    });
    expect(state.steps[0].retry).toEqual(retry);
    expect(state.steps[0].timeout_ms).toBe(15000);
    expect(state.steps[0].config).toEqual(defaultConfigFor("http"));
  });
});
