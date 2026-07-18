import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { queryKeys } from "@/lib/query-keys";
import type { paths } from "@/api/schema";

type RunListParams = NonNullable<paths["/api/runs"]["get"]["parameters"]["query"]>;

/** Tenant-wide run history -- GET /runs, distinct from the per-workflow
 * GET /workflows/{id}/runs used on the workflow-detail view. */
export function useRuns(params: RunListParams = {}) {
  return useQuery({
    queryKey: queryKeys.runs(params),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/runs", { params: { query: params } });
      if (error) throw error;
      return data;
    },
  });
}

export function useRun(runId: string | null) {
  return useQuery({
    queryKey: queryKeys.run(runId ?? ""),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/runs/{run_id}", {
        params: { path: { run_id: runId! } },
      });
      if (error) throw error;
      return data;
    },
    enabled: runId !== null,
  });
}

export function useRunSteps(runId: string | null) {
  return useQuery({
    queryKey: queryKeys.runSteps(runId ?? ""),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/runs/{run_id}/steps", {
        params: { path: { run_id: runId! } },
      });
      if (error) throw error;
      return data;
    },
    enabled: runId !== null,
  });
}

export function useRunLogs(runId: string | null, params: { cursor?: string; limit?: number } = {}) {
  return useQuery({
    queryKey: queryKeys.runLogs(runId ?? "", params),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/runs/{run_id}/logs", {
        params: { path: { run_id: runId! }, query: params },
      });
      if (error) throw error;
      return data;
    },
    enabled: runId !== null,
    refetchInterval: 2000,
  });
}

/** Trigger a run. Optimistic: the caller (LiveRunPage's "Trigger" button)
 * navigates to the new run immediately on the server's 201 response --
 * TanStack Query's optimistic-update path here is a cache seed for the
 * run-history list so a just-triggered run appears instantly, reconciled
 * once the list next refetches. See Prompts/06-realtime-dashboard.md
 * "Caching/optimistic" decision. */
// workflowId travels through mutate() variables, not a hook-level arg -- so
// a single instance can trigger runs across different workflows (needed by
// the health panel's tenant-wide upcoming-schedules list, where each row's
// "Run now" targets a different workflow).
/** Editor+admin, terminal-status runs only -- backend 409s on
 * pending/running (the worker may still be writing to it). */
export function useDeleteRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (runId: string) => {
      const { error } = await api.DELETE("/api/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (error) throw error;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs() });
    },
  });
}

export function useTriggerRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (workflowId: string) => {
      const { data, error } = await api.POST("/api/workflows/{workflow_id}/runs", {
        params: { path: { workflow_id: workflowId } },
      });
      if (error) throw error;
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.runs() });
    },
  });
}
