// How a workflow being built gets triggered -- separate from the DAG
// entirely (see builder-state.ts's ROOT_ANCHOR_ID comment). Manual has no
// extra data; schedule needs a cron expression + timezone (sent to
// POST /workflows/{id}/schedules after the workflow is created); webhook
// needs nothing up front (the token/secret are minted by the rotate
// endpoint, also after creation).
export type TriggerConfig =
  | { type: "manual" }
  | { type: "schedule"; cronExpr: string; timezone: string }
  | { type: "webhook" };

export const DEFAULT_TRIGGER: TriggerConfig = { type: "manual" };
