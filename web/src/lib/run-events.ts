// Pure reducer for the run-events SSE stream: snapshot -> delta -> node
// recolor. Kept dependency-free (no React, no fetch) so it's directly unit
// testable -- see src/lib/run-events.test.ts -- and so the actual SSE
// wiring (useRunEvents.ts) is a thin, hard-to-get-wrong shell around it.
//
// The server (app/runs/sse.py) already resolves the snapshot/delta ordering
// race with its own LISTEN-then-snapshot-then-flush sequence and "terminal
// step wins" rule -- see Prompts/06-realtime-dashboard.md. This reducer's
// job is simpler: SSE preserves arrival order, so it just applies events as
// they land, snapshot first (full replace) then deltas (partial merge).

export interface StepState {
  status: string;
  attempts: number;
}

export interface RunEventsState {
  runId: string | null;
  runStatus: string | null;
  steps: Record<string, StepState>;
}

export const initialRunEventsState: RunEventsState = {
  runId: null,
  runStatus: null,
  steps: {},
};

interface SnapshotStepPayload {
  step_key: string;
  status: string;
  attempts: number;
}

interface SnapshotPayload {
  run_id: string;
  run_status: string | null;
  steps: SnapshotStepPayload[];
}

interface DeltaPayload {
  run_id: string;
  step_key?: string;
  status?: string;
  run_status?: string;
}

export type RunEventsAction =
  | { type: "snapshot"; payload: SnapshotPayload }
  | { type: "delta"; payload: DeltaPayload };

export function runEventsReducer(
  state: RunEventsState,
  action: RunEventsAction,
): RunEventsState {
  switch (action.type) {
    case "snapshot": {
      const steps: Record<string, StepState> = {};
      for (const s of action.payload.steps) {
        steps[s.step_key] = { status: s.status, attempts: s.attempts };
      }
      return { runId: action.payload.run_id, runStatus: action.payload.run_status, steps };
    }
    case "delta": {
      const { payload } = action;
      // Run-level terminal event: {run_id, run_status} -- no step_key.
      if (payload.run_status !== undefined && payload.step_key === undefined) {
        return { ...state, runStatus: payload.run_status };
      }
      // Step-level event: {run_id, step_key, status} -- no attempts field
      // on the live delta (only the snapshot carries it), so preserve
      // whatever attempts count is already known for that step.
      if (payload.step_key !== undefined && payload.status !== undefined) {
        const existing = state.steps[payload.step_key];
        return {
          ...state,
          steps: {
            ...state.steps,
            [payload.step_key]: { status: payload.status, attempts: existing?.attempts ?? 0 },
          },
        };
      }
      return state;
    }
    default:
      return state;
  }
}

/** Parses one raw SSE `data: {...}` payload string into the shape the
 * reducer expects, tagging it with the `event:` field's type. */
export function parseRunEvent(eventType: string, data: string): RunEventsAction | null {
  const parsed = JSON.parse(data) as SnapshotPayload | DeltaPayload;
  if (eventType === "snapshot") return { type: "snapshot", payload: parsed as SnapshotPayload };
  if (eventType === "delta") return { type: "delta", payload: parsed as DeltaPayload };
  return null;
}
