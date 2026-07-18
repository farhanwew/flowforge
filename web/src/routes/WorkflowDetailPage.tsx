import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Code2, Eye, Info } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CodeView } from "@/components/CodeView";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { DagCanvas } from "@/components/DagCanvas";
import type { DagDefinition, DagStep } from "@/components/DagCanvas";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import type { StepInfo } from "@/components/StepInfoDialog";
import { StepInfoContent } from "@/components/StepInfoDialog";
import {
  useCurrentVersion,
  useDeleteVersion,
  useDeleteWorkflow,
  useRollback,
  useUpdateWorkflow,
  useWorkflow,
  useWorkflowVersions,
} from "@/hooks/useWorkflows";
import { useTriggerRun } from "@/hooks/useRuns";
import { useNextFireTime, useSchedules, useToggleSchedule } from "@/hooks/useTriggerSetup";
import { useAuth } from "@/lib/auth-context";
import { formatCountdown } from "@/lib/format";
import { useLiveCountdown } from "@/lib/useLiveCountdown";

function LiveCountdown({ nextFireAt }: { nextFireAt: string }) {
  const remaining = useLiveCountdown(nextFireAt);
  return <>{formatCountdown(remaining)}</>;
}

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
  const updateWorkflow = useUpdateWorkflow(workflowId);
  const deleteVersion = useDeleteVersion(workflowId);
  const trigger = useTriggerRun();
  const schedules = useSchedules(workflowId);
  const nextFire = useNextFireTime(workflowId);
  const toggleSchedule = useToggleSchedule();
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [rollbackTarget, setRollbackTarget] = useState<number | null>(null);
  const [deleteVersionTarget, setDeleteVersionTarget] = useState<number | null>(null);
  const [clickedStep, setClickedStep] = useState<StepInfo | null>(null);
  const [viewMode, setViewMode] = useState<"visual" | "code">("visual");

  const stepsById = useMemo(() => {
    const steps = (version.data?.dag_definition?.steps as DagStep[] | undefined) ?? [];
    return new Map(steps.map((s) => [s.id, s as DagStep]));
  }, [version.data?.dag_definition]);

  // A workflow can have more than one schedule row (no DB uniqueness
  // constraint -- see schedules_router.py), but the common case is one;
  // showing the first is enough for this summary line.
  const primarySchedule = schedules.data?.[0] ?? null;

  async function onRollback() {
    if (rollbackTarget == null) return;
    await rollback.mutateAsync(rollbackTarget);
    setRollbackTarget(null);
  }

  async function onDelete() {
    await deleteWorkflow.mutateAsync(workflowId);
    navigate("/");
  }

  async function onTrigger() {
    const run = await trigger.mutateAsync(workflowId);
    navigate(`/runs/${run.id}`);
  }

  function onToggleActive() {
    if (!workflow.data) return;
    updateWorkflow.mutate({
      expected_lock_version: workflow.data.lock_version,
      is_active: !workflow.data.is_active,
    });
  }

  async function onDeleteVersion() {
    if (deleteVersionTarget == null) return;
    await deleteVersion.mutateAsync(deleteVersionTarget);
    setDeleteVersionTarget(null);
  }

  if (workflow.isLoading || version.isLoading) return <Skeleton className="h-96 w-full" />;
  if (workflow.isError) return <ErrorState message={errorMessage(workflow.error)} />;
  if (!workflow.data) return null;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-semibold">{workflow.data.name}</h1>
            <Badge variant={workflow.data.is_active ? "default" : "secondary"}>
              {workflow.data.is_active ? "Active" : "Inactive"}
            </Badge>
          </div>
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
              onClick={onToggleActive}
              disabled={updateWorkflow.isPending}
            >
              {workflow.data.is_active ? "Deactivate" : "Activate"}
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
              onClick={() => setDeleteConfirmOpen(true)}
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

      {/* Trigger indicator -- covers all three trigger types, not just
          schedule. Previously this block only rendered for scheduled
          workflows, so a manual- or webhook-triggered workflow showed no
          indication anywhere of how it actually fires (not a Viewer-only
          gap -- every role saw the same nothing). */}
      <div className="flex items-center gap-2 text-sm">
        <span className="text-xs uppercase text-muted-foreground">Trigger:</span>
        {primarySchedule ? (
          <>
            <Badge variant={primarySchedule.active ? "default" : "secondary"}>
              {primarySchedule.active ? "Active" : "Paused"}
            </Badge>
            <span className="font-mono text-xs text-muted-foreground">
              {primarySchedule.cron_expr} ({primarySchedule.timezone})
            </span>
            {primarySchedule.active && nextFire.data?.next_fire_at && (
              <span className="text-xs text-muted-foreground">
                · Next run <LiveCountdown nextFireAt={nextFire.data.next_fire_at} />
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
          </>
        ) : workflow.data.webhook_token ? (
          <>
            <Badge variant="outline">Webhook</Badge>
            <span className="font-mono text-xs text-muted-foreground">
              {window.location.origin}/api/webhooks/{workflow.data.webhook_token}
            </span>
          </>
        ) : (
          <Badge variant="outline">Manual</Badge>
        )}
      </div>

      {trigger.isError && <ErrorState message={errorMessage(trigger.error)} />}
      {deleteWorkflow.isError && <ErrorState message={errorMessage(deleteWorkflow.error)} />}
      {toggleSchedule.isError && <ErrorState message={errorMessage(toggleSchedule.error)} />}
      {updateWorkflow.isError && <ErrorState message={errorMessage(updateWorkflow.error)} />}

      <Card className="h-[500px]">
        <CardHeader className="flex-row items-center justify-between gap-2 space-y-0">
          <div className="flex items-center gap-1.5">
            <CardTitle className="text-sm">Current version DAG</CardTitle>
            <Tooltip>
              <TooltipTrigger type="button">
                <Info className="size-3.5 text-muted-foreground" />
              </TooltipTrigger>
              <TooltipContent side="right" className="max-w-xs">
                <p className="text-[10px]">
                  Trigger settings (manual/schedule/webhook) are separate from this JSON -- see
                  the "Trigger" row above.
                </p>
              </TooltipContent>
            </Tooltip>
          </div>
          {version.data && (
            <div className="flex shrink-0 items-center gap-1">
              <Button
                type="button"
                variant={viewMode === "visual" ? "secondary" : "ghost"}
                size="icon"
                title="Visual mode"
                disabled={viewMode === "visual"}
                onClick={() => setViewMode("visual")}
              >
                <Eye className="size-4" />
              </Button>
              <Button
                type="button"
                variant={viewMode === "code" ? "secondary" : "ghost"}
                size="icon"
                title="Code mode"
                disabled={viewMode === "code"}
                onClick={() => setViewMode("code")}
              >
                <Code2 className="size-4" />
              </Button>
            </div>
          )}
        </CardHeader>
        <CardContent className="h-[420px]">
          {version.data ? (
            viewMode === "visual" ? (
              <DagCanvas
                dagDefinition={version.data.dag_definition as unknown as DagDefinition}
                onNodeClick={(nodeId) => {
                  const s = stepsById.get(nodeId);
                  if (s) setClickedStep({
                    id: s.id, type: s.type,
                    config: (s as unknown as Record<string, unknown>).config as Record<string, unknown> ?? {},
                    depends_on: (s as unknown as Record<string, unknown>).depends_on as string[] ?? [],
                  });
                }}
              />
            ) : (
              // Read-only here -- unlike the builder's Code mode, this page
              // has no local draft state to parse edits back into (it
              // renders the server's already-saved version). Editing a
              // workflow's definition still goes through the Edit page.
              <CodeView
                value={JSON.stringify(version.data.dag_definition, null, 2)}
                onChange={() => {}}
                readOnly
              />
            )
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
          {deleteVersion.isError && <ErrorState message={errorMessage(deleteVersion.error)} />}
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
                      <div className="flex shrink-0 gap-1">
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={rollback.isPending}
                          onClick={() => setRollbackTarget(v.version_number)}
                        >
                          Roll back to this version
                        </Button>
                        {/* Not pre-disabled based on whether this version
                            has runs against it -- that'd need a per-version
                            run-count query just to render a button state.
                            The backend enforces the real guard (409 if any
                            run references it) and the error surfaces above
                            via deleteVersion.isError -- attempt-and-report,
                            not a client-side precheck. */}
                        {canEdit && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={deleteVersion.isPending}
                            onClick={() => setDeleteVersionTarget(v.version_number)}
                          >
                            Delete
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </ScrollArea>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={deleteConfirmOpen}
        onOpenChange={setDeleteConfirmOpen}
        title="Delete workflow"
        message={`Delete "${workflow.data?.name}"? This cannot be undone.`}
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={onDelete}
        loading={deleteWorkflow.isPending}
      />
      <ConfirmDialog
        open={rollbackTarget !== null}
        onOpenChange={(open) => !open && setRollbackTarget(null)}
        title="Roll back"
        message={`Roll back to version ${rollbackTarget}? This makes it the current version again -- it won't create a new version.`}
        confirmLabel="Roll back"
        onConfirm={onRollback}
        loading={rollback.isPending}
      />
      <ConfirmDialog
        open={deleteVersionTarget !== null}
        onOpenChange={(open) => !open && setDeleteVersionTarget(null)}
        title="Delete version"
        message={`Delete version ${deleteVersionTarget}? This cannot be undone. Only possible if no run has ever used it.`}
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={onDeleteVersion}
        loading={deleteVersion.isPending}
      />
      {clickedStep && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="fixed inset-0 bg-black/20" onClick={() => setClickedStep(null)} />
          <div className="relative z-50 h-full w-[400px] overflow-auto bg-popover p-4 shadow-lg border-l">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-base font-semibold">Step Details</h2>
              <button
                onClick={() => setClickedStep(null)}
                className="text-xl leading-none text-muted-foreground hover:text-foreground"
              >
                &times;
              </button>
            </div>
            <StepInfoContent step={clickedStep} />
          </div>
        </div>
      )}
    </div>
  );
}
