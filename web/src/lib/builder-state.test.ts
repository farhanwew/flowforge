import { describe, expect, it } from "vitest";

import { builderReducer, initialBuilderState } from "./builder-state";

describe("builderReducer", () => {
  it("starts with a single root step", () => {
    const state = initialBuilderState("root", "http");
    expect(state.steps).toEqual([{ id: "root", type: "http", depends_on: [], config: {} }]);
  });

  it("add_child appends a step depending on the clicked node", () => {
    const state = builderReducer(initialBuilderState("root", "http"), {
      type: "add_child",
      parentId: "root",
      newId: "child",
      stepType: "delay",
    });
    expect(state.steps).toHaveLength(2);
    expect(state.steps[1]).toEqual({
      id: "child",
      type: "delay",
      depends_on: ["root"],
      config: {},
    });
  });

  it("add_child is a no-op on an id collision", () => {
    const state = builderReducer(initialBuilderState("root", "http"), {
      type: "add_child",
      parentId: "root",
      newId: "root",
      stepType: "delay",
    });
    expect(state.steps).toHaveLength(1);
  });

  it("deleting a leaf just removes it", () => {
    let state = initialBuilderState("root", "http");
    state = builderReducer(state, {
      type: "add_child",
      parentId: "root",
      newId: "leaf",
      stepType: "delay",
    });
    state = builderReducer(state, { type: "delete", id: "leaf" });
    expect(state.steps.map((s) => s.id)).toEqual(["root"]);
  });

  it("deleting a middle node reconnects its children to its own parents (skip-connect)", () => {
    // root -> mid -> leaf
    let state = initialBuilderState("root", "http");
    state = builderReducer(state, {
      type: "add_child",
      parentId: "root",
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

    expect(state.steps.map((s) => s.id).sort()).toEqual(["leaf", "root"]);
    const leaf = state.steps.find((s) => s.id === "leaf")!;
    // leaf depended on "mid"; "mid" depended on "root" -- leaf should now
    // depend directly on "root", not be left dangling on a dead id.
    expect(leaf.depends_on).toEqual(["root"]);
  });

  it("deleting a root drops the edge -- its children become new roots", () => {
    let state = initialBuilderState("root", "http");
    state = builderReducer(state, {
      type: "add_child",
      parentId: "root",
      newId: "child",
      stepType: "delay",
    });
    state = builderReducer(state, { type: "delete", id: "root" });

    expect(state.steps).toEqual([{ id: "child", type: "delay", depends_on: [], config: {} }]);
  });

  it("deleting a node with two children reconnects both, without duplicating an existing edge", () => {
    // root -> mid -> a
    //           \--> b (b also already depends on root directly)
    let state = initialBuilderState("root", "http");
    state = builderReducer(state, {
      type: "add_child",
      parentId: "root",
      newId: "mid",
      stepType: "delay",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "mid",
      newId: "a",
      stepType: "script",
    });
    state = builderReducer(state, {
      type: "add_child",
      parentId: "mid",
      newId: "b",
      stepType: "script",
    });

    state = builderReducer(state, { type: "delete", id: "mid" });

    const a = state.steps.find((s) => s.id === "a")!;
    const b = state.steps.find((s) => s.id === "b")!;
    expect(a.depends_on).toEqual(["root"]);
    expect(b.depends_on).toEqual(["root"]);
  });

  it("deleting a nonexistent id is a no-op", () => {
    const state = initialBuilderState("root", "http");
    expect(builderReducer(state, { type: "delete", id: "ghost" })).toEqual(state);
  });

  it("update_config replaces only the target step's config", () => {
    let state = initialBuilderState("root", "http");
    state = builderReducer(state, {
      type: "add_child",
      parentId: "root",
      newId: "child",
      stepType: "delay",
    });
    state = builderReducer(state, {
      type: "update_config",
      id: "child",
      config: { duration_ms: 5000 },
    });

    expect(state.steps.find((s) => s.id === "child")!.config).toEqual({ duration_ms: 5000 });
    expect(state.steps.find((s) => s.id === "root")!.config).toEqual({});
  });

  it("reset replaces the whole tree (used when AI-generate seeds the canvas)", () => {
    const generated = [
      { id: "a", type: "http" as const, depends_on: [], config: { url: "https://x" } },
      { id: "b", type: "delay" as const, depends_on: ["a"], config: { duration_ms: 1 } },
    ];
    const state = builderReducer(initialBuilderState("root", "http"), {
      type: "reset",
      steps: generated,
    });
    expect(state.steps).toEqual(generated);
  });
});
