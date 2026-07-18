import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { queryKeys } from "@/lib/query-keys";
import type { components } from "@/api/schema";

type ScheduleOut = components["schemas"]["ScheduleOut"];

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
    onSuccess: (data, variables) => {
      // setQueryData, not just invalidateQueries -- WorkflowDetailPage's
      // "Next run" countdown reads straight off the `schedules` cache
      // (`primarySchedule = schedules.data?.[0]`), and relying on
      // invalidate-triggers-refetch left a window (reported live: a paused
      // schedule's countdown kept ticking for 5+ seconds) where the UI
      // still showed the pre-mutation row. Patching the array in place is
      // synchronous with this same render pass, no round trip needed.
      queryClient.setQueryData(
        queryKeys.schedules(variables.workflowId),
        (old: ScheduleOut[] | undefined) => old?.map((s) => (s.id === data.id ? data : s)),
      );
      void queryClient.invalidateQueries({ queryKey: queryKeys.nextFire(variables.workflowId) });
      // queryKeys.upcomingSchedules() with no arg produces
      // ["schedules-upcoming", undefined] -- a structural mismatch against
      // the actually-cached ["schedules-upcoming", 8] (HealthPanelPage
      // calls useUpcomingSchedules(8)), so that call was a silent no-op:
      // the Upcoming Schedules row (and its ticking countdown) stayed
      // stale until the 30s refetchInterval caught up. exact: false with
      // just the string prefix matches any limit.
      void queryClient.invalidateQueries({ queryKey: ["schedules-upcoming"], exact: false });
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
    onSuccess: (data, variables) => {
      // Same setQueryData reasoning as useUpdateSchedule above -- this is
      // the mutation that actually reproduced the stale-countdown report.
      queryClient.setQueryData(
        queryKeys.schedules(variables.workflowId),
        (old: ScheduleOut[] | undefined) => old?.map((s) => (s.id === data.id ? data : s)),
      );
      // Pausing: we know the answer without a round trip -- zero active
      // schedules means the backend's own next_fire_time replies with
      // nulls (see next_schedule_fire), so set that directly instead of
      // leaving the old countdown's target in cache until refetch lands.
      // Resuming: the new next_fire_at needs the backend's cron math, so
      // that direction still goes through invalidate -> refetch.
      if (!variables.active) {
        queryClient.setQueryData(queryKeys.nextFire(variables.workflowId), {
          schedule_id: null,
          next_fire_at: null,
          in_seconds: null,
        });
      } else {
        void queryClient.invalidateQueries({ queryKey: queryKeys.nextFire(variables.workflowId) });
      }
      void queryClient.invalidateQueries({ queryKey: ["schedules-upcoming"], exact: false });
      void queryClient.invalidateQueries({ queryKey: ["workflows"], exact: false });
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
