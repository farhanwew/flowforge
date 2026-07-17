import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { queryKeys } from "@/lib/query-keys";
import type { paths } from "@/api/schema";

type WorkflowCreateBody = NonNullable<
  paths["/api/workflows"]["post"]["requestBody"]
>["content"]["application/json"];

type WorkflowPatchBody = NonNullable<
  paths["/api/workflows/{workflow_id}"]["patch"]["requestBody"]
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

/** Edit path -- copy-forward versioning, same as rollback (branch 04):
 * PATCH never mutates an existing version in place, it mints a new one.
 * expected_lock_version enforces optimistic concurrency. */
export function useUpdateWorkflow(workflowId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: WorkflowPatchBody) => {
      const { data, error } = await api.PATCH("/api/workflows/{workflow_id}", {
        params: { path: { workflow_id: workflowId } },
        body,
      });
      if (error) throw error;
      return data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.workflow(workflowId), data);
      // Covers is_active/name/description toggles showing up on the list
      // page -- setQueryData above only updates this one workflow's own
      // cache entry, not the separate cached list query.
      void queryClient.invalidateQueries({ queryKey: ["workflows"], exact: false });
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

/** Full version history, not just the current one -- powers the rollback
 * UI (Prompts/08-workflow-completeness.md item 2). */
export function useWorkflowVersions(workflowId: string | null) {
  return useQuery({
    queryKey: [...queryKeys.workflow(workflowId ?? ""), "versions"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/workflows/{workflow_id}/versions", {
        params: { path: { workflow_id: workflowId! }, query: { limit: 50 } },
      });
      if (error) throw error;
      return data;
    },
    enabled: workflowId !== null,
  });
}

export function useRollback(workflowId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (targetVersion: number) => {
      const { data, error } = await api.POST("/api/workflows/{workflow_id}/rollback", {
        params: { path: { workflow_id: workflowId } },
        body: { target_version: targetVersion },
      });
      if (error) throw error;
      return data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.workflow(workflowId), data);
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.workflow(workflowId), "versions"] });
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.workflow(workflowId), "current-version"] });
    },
  });
}

/** Only ever succeeds for a non-current version with zero runs against it
 * -- the backend enforces both (409 otherwise); this hook just surfaces
 * whatever the server decides. See docs/workflow-crud.md. */
export function useDeleteVersion(workflowId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (versionNumber: number) => {
      const { error } = await api.DELETE(
        "/api/workflows/{workflow_id}/versions/{version_number}",
        { params: { path: { workflow_id: workflowId, version_number: versionNumber } } },
      );
      if (error) throw error;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.workflow(workflowId), "versions"] });
    },
  });
}

export function useDeleteWorkflow() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (workflowId: string) => {
      const { error } = await api.DELETE("/api/workflows/{workflow_id}", {
        params: { path: { workflow_id: workflowId } },
      });
      if (error) throw error;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.workflows() });
    },
  });
}
