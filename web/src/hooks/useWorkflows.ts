import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { queryKeys } from "@/lib/query-keys";
import type { paths } from "@/api/schema";

type WorkflowCreateBody = NonNullable<
  paths["/api/workflows"]["post"]["requestBody"]
>["content"]["application/json"];

export function useWorkflows(params: { name?: string; cursor?: string; limit?: number } = {}) {
  return useQuery({
    queryKey: queryKeys.workflows(params),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/workflows", { params: { query: params } });
      if (error) throw error;
      return data;
    },
  });
}

export function useWorkflow(workflowId: string | null) {
  return useQuery({
    queryKey: queryKeys.workflow(workflowId ?? ""),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/workflows/{workflow_id}", {
        params: { path: { workflow_id: workflowId! } },
      });
      if (error) throw error;
      return data;
    },
    enabled: workflowId !== null,
  });
}

export function useCreateWorkflow() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: WorkflowCreateBody) => {
      const { data, error } = await api.POST("/api/workflows", { body });
      if (error) throw error;
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.workflows() });
    },
  });
}

/** `current_version_id` always points at the most-recently-minted version
 * (copy-forward versioning never mutates in place -- Prompts/04), which is
 * also always the highest version_number. The versions list is ordered
 * version_number DESC, so limit=1 with no cursor reliably returns the
 * current version without a dedicated "get one version" endpoint. */
export function useCurrentVersion(workflowId: string | null) {
  return useQuery({
    queryKey: [...queryKeys.workflow(workflowId ?? ""), "current-version"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/workflows/{workflow_id}/versions", {
        params: { path: { workflow_id: workflowId! }, query: { limit: 1 } },
      });
      if (error) throw error;
      return data.items[0] ?? null;
    },
    enabled: workflowId !== null,
  });
}
