import { describe, expect, it } from "vitest";

import { initialRunEventsState, parseRunEvent, runEventsReducer } from "./run-events";

const RUN_ID = "11111111-1111-1111-1111-111111111111";

describe("runEventsReducer", () => {
  it("replaces state wholesale on snapshot", () => {
    const snapshot = parseRunEvent(
      "snapshot",
      JSON.stringify({
        run_id: RUN_ID,
        run_status: "running",
        steps: [{ step_key: "a", status: "succeeded", attempts: 1 }],
      }),
    )!;
    const state = runEventsReducer(initialRunEventsState, snapshot);
    expect(state.runId).toBe(RUN_ID);
    expect(state.runStatus).toBe("running");
    expect(state.steps).toEqual({ a: { status: "succeeded", attempts: 1 } });
  });

  it("a step-level delta recolors just that node, preserving its attempts count", () => {
    const afterSnapshot = runEventsReducer(
      initialRunEventsState,
      parseRunEvent(
        "snapshot",
        JSON.stringify({
          run_id: RUN_ID,
          run_status: "running",
          steps: [{ step_key: "a", status: "running", attempts: 2 }],
        }),
      )!,
    );

    const delta = parseRunEvent(
      "delta",
      JSON.stringify({ run_id: RUN_ID, step_key: "a", status: "succeeded" }),
    )!;
    const state = runEventsReducer(afterSnapshot, delta);

    expect(state.steps.a).toEqual({ status: "succeeded", attempts: 2 });
    // Untouched fields are unaffected -- this is the "lights up" contract.
    expect(state.runStatus).toBe("running");
  });

  it("a run-level terminal delta updates runStatus without touching steps", () => {
    const afterSnapshot = runEventsReducer(
      initialRunEventsState,
      parseRunEvent(
        "snapshot",
        JSON.stringify({
          run_id: RUN_ID,
          run_status: "running",
          steps: [{ step_key: "a", status: "succeeded", attempts: 1 }],
        }),
      )!,
    );

    const delta = parseRunEvent(
      "delta",
      JSON.stringify({ run_id: RUN_ID, run_status: "succeeded" }),
    )!;
    const state = runEventsReducer(afterSnapshot, delta);

    expect(state.runStatus).toBe("succeeded");
    expect(state.steps.a).toEqual({ status: "succeeded", attempts: 1 });
  });

  it("connecting mid-run (edge case 1): a snapshot with steps already terminal renders full state immediately, not a blank canvas", () => {
    const snapshot = parseRunEvent(
      "snapshot",
      JSON.stringify({
        run_id: RUN_ID,
        run_status: "running",
        steps: [
          { step_key: "a", status: "succeeded", attempts: 1 },
          { step_key: "b", status: "running", attempts: 1 },
          { step_key: "c", status: "pending", attempts: 0 },
        ],
      }),
    )!;
    const state = runEventsReducer(initialRunEventsState, snapshot);

    expect(Object.keys(state.steps)).toHaveLength(3);
    expect(state.steps.a.status).toBe("succeeded");
    expect(state.steps.b.status).toBe("running");
    expect(state.steps.c.status).toBe("pending");
  });

  it("parseRunEvent ignores an unrecognized event type rather than throwing", () => {
    expect(parseRunEvent("keep-alive", "{}")).toBeNull();
  });
});
