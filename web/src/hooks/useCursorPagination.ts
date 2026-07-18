import { useReducer } from "react";

// Client-side bookkeeping for the backend's keyset (cursor) pagination
// contract (`Page[T] = {items, next_cursor}`, ordered by (created_at, id)
// DESC -- see docs/workflow-crud.md). There's no way to jump to an
// arbitrary page N with a keyset cursor, only "the page after this one" --
// so this only ever supports Previous/Next, not numbered pages.
//
// Pure reducer + thin hook wrapper, same split as builder-state.ts --
// directly unit-testable without rendering a component.
export interface CursorPaginationState {
  cursors: (string | undefined)[];
  pageIndex: number;
}

export function initialCursorPaginationState(): CursorPaginationState {
  return { cursors: [undefined], pageIndex: 0 };
}

export type CursorPaginationAction =
  | { type: "next"; cursor: string }
  | { type: "previous" }
  | { type: "reset" };

export function cursorPaginationReducer(
  state: CursorPaginationState,
  action: CursorPaginationAction,
): CursorPaginationState {
  switch (action.type) {
    case "next": {
      const { cursors, pageIndex } = state;
      const nextCursors = pageIndex + 1 < cursors.length ? cursors : [...cursors, action.cursor];
      return { cursors: nextCursors, pageIndex: pageIndex + 1 };
    }
    case "previous":
      return { ...state, pageIndex: Math.max(0, state.pageIndex - 1) };
    case "reset":
      return initialCursorPaginationState();
    default:
      return state;
  }
}

// `next(cursor)` takes the cursor as a call-time argument rather than a
// hook constructor prop, specifically to avoid a circular dependency: the
// caller doesn't know `data.next_cursor` until *after* it has already
// called the hook to get the `cursor` to fetch. `previous()` just replays
// an already-seen cursor from local history, so paging backward never
// needs a fresh network round trip for a cursor value it already has.
export function useCursorPagination() {
  const [state, dispatch] = useReducer(cursorPaginationReducer, undefined, initialCursorPaginationState);

  return {
    cursor: state.cursors[state.pageIndex],
    pageIndex: state.pageIndex,
    next: (cursor: string) => dispatch({ type: "next", cursor }),
    previous: () => dispatch({ type: "previous" }),
    reset: () => dispatch({ type: "reset" }),
  };
}
