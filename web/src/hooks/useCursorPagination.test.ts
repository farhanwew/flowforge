import { describe, expect, it } from "vitest";

import {
  cursorPaginationReducer,
  initialCursorPaginationState,
} from "./useCursorPagination";
import type { CursorPaginationState } from "./useCursorPagination";

function run(actions: Parameters<typeof cursorPaginationReducer>[1][]): CursorPaginationState {
  return actions.reduce(cursorPaginationReducer, initialCursorPaginationState());
}

describe("cursorPaginationReducer", () => {
  it("starts on page 0 with an undefined cursor", () => {
    const state = initialCursorPaginationState();
    expect(state.pageIndex).toBe(0);
    expect(state.cursors[state.pageIndex]).toBeUndefined();
  });

  it("next advances the page and records the cursor", () => {
    const state = run([{ type: "next", cursor: "cursor-1" }]);
    expect(state.pageIndex).toBe(1);
    expect(state.cursors[state.pageIndex]).toBe("cursor-1");
  });

  it("previous replays a cached cursor without needing a fresh value", () => {
    let state = run([
      { type: "next", cursor: "cursor-1" },
      { type: "next", cursor: "cursor-2" },
    ]);
    expect(state.cursors[state.pageIndex]).toBe("cursor-2");

    state = cursorPaginationReducer(state, { type: "previous" });
    expect(state.pageIndex).toBe(1);
    expect(state.cursors[state.pageIndex]).toBe("cursor-1");

    state = cursorPaginationReducer(state, { type: "previous" });
    expect(state.pageIndex).toBe(0);
    expect(state.cursors[state.pageIndex]).toBeUndefined();
  });

  it("previous at page 0 is a no-op", () => {
    const state = cursorPaginationReducer(initialCursorPaginationState(), { type: "previous" });
    expect(state.pageIndex).toBe(0);
  });

  it("re-visiting a page via next after going back doesn't lose history", () => {
    let state = run([
      { type: "next", cursor: "cursor-1" },
      { type: "next", cursor: "cursor-2" },
    ]);
    state = cursorPaginationReducer(state, { type: "previous" });
    // Same next_cursor value the page would hand back again.
    state = cursorPaginationReducer(state, { type: "next", cursor: "cursor-2" });
    expect(state.pageIndex).toBe(2);
    expect(state.cursors[state.pageIndex]).toBe("cursor-2");
    expect(state.cursors).toEqual([undefined, "cursor-1", "cursor-2"]);
  });

  it("reset returns to page 0", () => {
    const state = run([{ type: "next", cursor: "cursor-1" }, { type: "reset" }]);
    expect(state.pageIndex).toBe(0);
    expect(state.cursors[state.pageIndex]).toBeUndefined();
  });
});
