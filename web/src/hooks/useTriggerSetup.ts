import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { queryKeys } from "@/lib/query-keys";

/** Used by the edit-workflow flow to detect an existing schedule trigger
 * (there's no dedicated "does this workflow have a schedule" field on
 * WorkflowOut -- a workflow can have zero or more schedules, so the list
 * is the source of truth). See Prompts/08-workflow-completeness.md item 4. */
export function useSchedules(workflowId: string | null) {
  return useQuery({
    queryKey: queryKeys.schedules(workflowId ?? ""),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/workflows/{workflow_id}/schedules", {
        params: { path: { workflow_id: workflowId! } },
      });
      if (error) throw error;
      return data;
    },
    enabled: workflowId !== null,
  });
}

/** Called once, right after POST /workflows succeeds, if the builder's
 * trigger config was "schedule" -- see WorkflowBuilderPage's save flow. */
export function useCreateSchedule() {
  return useMutation({
    mutationFn: async (params: {
      workflowId: string;
      cronExpr: string;
      timezone: string;
    }) => {
      const { data, error } = await api.POST("/api/workflows/{workflow_id}/schedules", {
        params: { path: { workflow_id: params.workflowId } },
        body: { cron_expr: params.cronExpr, timezone: params.timezone, active: true },
      });
      if (error) throw error;
      return data;
    },
  });
}

/** Called once, right after POST /workflows succeeds, if the builder's
 * trigger config was "webhook" -- mints the token/secret pair. The secret
 * is only ever returned here, immediately after generation (see
 * WebhookSecretOut on the backend) -- the caller must surface it to the
 * user now, since there's no way to read it back later. */
export function useRotateWebhookSecret() {
  return useMutation({
    mutationFn: async (workflowId: string) => {
      const { data, error } = await api.POST("/api/workflows/{workflow_id}/webhook-secret/rotate", {
        params: { path: { workflow_id: workflowId } },
      });
      if (error) throw error;
      return data;
    },
  });
}

/** Update an existing schedule's cron/timezone -- used when saving an
 * edited workflow whose trigger type is (still) "schedule": PATCHes the
 * schedule row the edit started from, rather than minting a new one. See
 * WorkflowBuilderPage's afterSave, edit-mode branch. */
export function useUpdateSchedule() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (params: {
      scheduleId: string;
      workflowId: string;
      cronExpr: string;
      timezone: string;
    }) => {
      const { data, error } = await api.PATCH("/api/schedules/{schedule_id}", {
        params: { path: { schedule_id: params.scheduleId } },
        body: { cron_expr: params.cronExpr, timezone: params.timezone },
      });
      if (error) throw error;
      return data;
    },
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.schedules(variables.workflowId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.nextFire(variables.workflowId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.upcomingSchedules() });
    },
  });
}

/** Pause/resume an existing schedule -- the backend PATCH already supports
 * `active` (branch 05), this just wires it up; nothing new server-side. */
export function useToggleSchedule() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (params: { scheduleId: string; workflowId: string; active: boolean }) => {
      const { data, error } = await api.PATCH("/api/schedules/{schedule_id}", {
        params: { path: { schedule_id: params.scheduleId } },
        body: { active: params.active },
      });
      if (error) throw error;
      return data;
    },
    // workflowId travels through mutate() variables (not a hook-level arg)
    // so a single instance can toggle schedules across different
    // workflows -- needed by the health panel's tenant-wide upcoming list,
    // where each row belongs to a different workflow.
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.schedules(variables.workflowId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.nextFire(variables.workflowId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.upcomingSchedules() });
    },
  });
}

/** Soonest upcoming fire across the workflow's active schedules -- null
 * fields (not an error) when there's no active schedule. Short poll
 * interval so the countdown on WorkflowDetailPage stays roughly live. */
export function useNextFireTime(workflowId: string | null) {
  return useQuery({
    queryKey: queryKeys.nextFire(workflowId ?? ""),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/workflows/{workflow_id}/schedules/next", {
        params: { path: { workflow_id: workflowId! } },
      });
      if (error) throw error;
      return data;
    },
    enabled: workflowId !== null,
    refetchInterval: 30_000,
  });
}

/** Tenant-wide, soonest-first -- powers the health panel's "Upcoming
 * schedules" section. */
export function useUpcomingSchedules(limit = 10) {
  return useQuery({
    queryKey: queryKeys.upcomingSchedules(limit),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/schedules/upcoming", {
        params: { query: { limit } },
      });
      if (error) throw error;
      return data;
    },
    refetchInterval: 30_000,
  });
}
