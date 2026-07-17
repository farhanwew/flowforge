import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { DagCanvas } from "@/components/DagCanvas";
import type { DagDefinition } from "@/components/DagCanvas";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useCurrentVersion, useDeleteWorkflow, useRollback, useWorkflow, useWorkflowVersions } from "@/hooks/useWorkflows";
import { useTriggerRun } from "@/hooks/useRuns";
import { useNextFireTime, useSchedules, useToggleSchedule } from "@/hooks/useTriggerSetup";
import { useAuth } from "@/lib/auth-context";
import { formatCountdown } from "@/lib/format";

export function WorkflowDetailPage() {
  const { workflowId = "" } = useParams();
  const navigate = useNavigate();
  const { role } = useAuth();
  const canEdit = role === "editor" || role === "admin";
  const canDelete = role === "admin";
  const workflow = useWorkflow(workflowId);
  const version = useCurrentVersion(workflowId);
  const versions = useWorkflowVersions(workflowId);
  const rollback = useRollback(workflowId);
  const deleteWorkflow = useDeleteWorkflow();
  const trigger = useTriggerRun();
  const schedules = useSchedules(workflowId);
  const nextFire = useNextFireTime(workflowId);
  const toggleSchedule = useToggleSchedule();
  const [versionsOpen, setVersionsOpen] = useState(false);

  // A workflow can have more than one schedule row (no DB uniqueness
  // constraint -- see schedules_router.py), but the common case is one;
  // showing the first is enough for this summary line.
  const primarySchedule = schedules.data?.[0] ?? null;

  async function onRollback(targetVersion: number) {
    if (!confirm(`Roll back to version ${targetVersion}? This creates a new version copied from it.`)) {
      return;
    }
    await rollback.mutateAsync(targetVersion);
  }

  async function onDelete() {
    if (!confirm(`Delete "${workflow.data?.name}"? This cannot be undone.`)) {
      return;
    }
    await deleteWorkflow.mutateAsync(workflowId);
    navigate("/");
  }

  async function onTrigger() {
    const run = await trigger.mutateAsync(workflowId);
    navigate(`/runs/${run.id}`);
  }

  if (workflow.isLoading || version.isLoading) return <Skeleton className="h-96 w-full" />;
  if (workflow.isError) return <ErrorState message={errorMessage(workflow.error)} />;
  if (!workflow.data) return null;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">{workflow.data.name}</h1>
          {workflow.data.description && (
            <p className="text-sm text-muted-foreground">{workflow.data.description}</p>
          )}
          <p className="text-xs text-muted-foreground">
            Created by {workflow.data.created_by_email}
            {version.data && version.data.created_by_email !== workflow.data.created_by_email && (
              <> - last edited by {version.data.created_by_email}</>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {version.data && (
            <Button variant="outline" onClick={() => setVersionsOpen(true)}>
              Versions ({versions.data?.items.length ?? 0})
            </Button>
          )}
          {canEdit && (
            <Button
              variant="outline"
              render={<Link to={`/workflows/${workflowId}/edit`}>Edit</Link>}
            />
          )}
          {canDelete && (
            <Button
              variant="destructive"
              onClick={onDelete}
              disabled={deleteWorkflow.isPending}
            >
              Delete
            </Button>
          )}
          <Button onClick={onTrigger} disabled={trigger.isPending}>
            {trigger.isPending ? "Triggering..." : "Trigger run"}
          </Button>
        </div>
      </div>

      {primarySchedule && (
        <div className="flex items-center gap-2 text-sm">
          <Badge variant={primarySchedule.active ? "default" : "secondary"}>
            {primarySchedule.active ? "Active" : "Paused"}
          </Badge>
          <span className="font-mono text-xs text-muted-foreground">
            {primarySchedule.cron_expr} ({primarySchedule.timezone})
          </span>
          {primarySchedule.active && nextFire.data?.in_seconds != null && (
            <span className="text-xs text-muted-foreground">
              · Next run {formatCountdown(nextFire.data.in_seconds)}
            </span>
          )}
          {canEdit && (
            <Button
              variant="ghost"
              size="sm"
              disabled={toggleSchedule.isPending}
              onClick={() =>
                toggleSchedule.mutate({
                  scheduleId: primarySchedule.id,
                  workflowId,
                  active: !primarySchedule.active,
                })
              }
            >
              {primarySchedule.active ? "Pause" : "Resume"}
            </Button>
          )}
        </div>
      )}

      {trigger.isError && <ErrorState message={errorMessage(trigger.error)} />}
      {deleteWorkflow.isError && <ErrorState message={errorMessage(deleteWorkflow.error)} />}
      {toggleSchedule.isError && <ErrorState message={errorMessage(toggleSchedule.error)} />}

      <Card className="h-[500px]">
        <CardHeader>
          <CardTitle className="text-sm">Current version DAG</CardTitle>
        </CardHeader>
        <CardContent className="h-[420px]">
          {version.data ? (
            <DagCanvas dagDefinition={version.data.dag_definition as unknown as DagDefinition} />
          ) : (
            <p className="text-sm text-muted-foreground">No version yet.</p>
          )}
        </CardContent>
      </Card>

      <Dialog open={versionsOpen} onOpenChange={setVersionsOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Version history</DialogTitle>
          </DialogHeader>
          {rollback.isError && <ErrorState message={errorMessage(rollback.error)} />}
          {versions.isLoading && <Skeleton className="h-24 w-full" />}
          <ScrollArea className="max-h-[400px]">
            <div className="space-y-2 pr-2">
              {versions.data?.items.map((v) => {
                const isCurrent = v.id === workflow.data!.current_version_id;
                return (
                  <div
                    key={v.id}
                    className="flex items-center justify-between rounded-md border px-3 py-2"
                  >
                    <div>
                      <span className="text-sm font-medium">Version {v.version_number}</span>
                      {isCurrent && (
                        <Badge className="ml-2" variant="default">
                          Current
                        </Badge>
                      )}
                      {v.source_version_id && (
                        <span className="ml-2 text-xs text-muted-foreground">
                          (rolled back from another version)
                        </span>
                      )}
                      <p className="text-xs text-muted-foreground">
                        {v.created_by_email} - {new Date(v.created_at).toLocaleString()}
                      </p>
                    </div>
                    {!isCurrent && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={rollback.isPending}
                        onClick={() => onRollback(v.version_number)}
                      >
                        Roll back to this version
                      </Button>
                    )}
                  </div>
                );
              })}
            </div>
          </ScrollArea>
        </DialogContent>
      </Dialog>
    </div>
  );
}
