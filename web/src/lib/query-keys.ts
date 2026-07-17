// Central query-key factory so every hook and cache-invalidation call agrees
// on key shape -- avoids the classic bug of one hook using ["run", id] and
// another using ["runs", id] and neither ever invalidating the other.
export const queryKeys = {
  workflows: (params?: unknown) => ["workflows", params] as const,
  workflow: (id: string) => ["workflow", id] as const,
  runs: (params?: unknown) => ["runs", params] as const,
  run: (id: string) => ["run", id] as const,
  runSteps: (id: string) => ["run", id, "steps"] as const,
  runLogs: (id: string, params?: unknown) => ["run", id, "logs", params] as const,
  healthSummary: () => ["health-summary"] as const,
  users: () => ["users"] as const,
  schedules: (workflowId: string) => ["schedules", workflowId] as const,
  nextFire: (workflowId: string) => ["schedules", workflowId, "next"] as const,
  upcomingSchedules: (limit?: number) => ["schedules-upcoming", limit] as const,
};
