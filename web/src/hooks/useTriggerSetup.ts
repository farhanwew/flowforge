import { useMutation, useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";

/** Used by the edit-workflow flow to detect an existing schedule trigger
 * (there's no dedicated "does this workflow have a schedule" field on
 * WorkflowOut -- a workflow can have zero or more schedules, so the list
 * is the source of truth). See Prompts/08-workflow-completeness.md item 4. */
export function useSchedules(workflowId: string | null) {
  return useQuery({
    queryKey: ["schedules", workflowId],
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
