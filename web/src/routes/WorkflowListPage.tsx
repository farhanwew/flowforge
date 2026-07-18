import { useState } from "react";
import { Link } from "react-router-dom";
import { MoreHorizontal } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { CursorPagination } from "@/components/CursorPagination";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCursorPagination } from "@/hooks/useCursorPagination";
import { useDeleteWorkflow, useUpdateWorkflow, useWorkflows } from "@/hooks/useWorkflows";
import type { components } from "@/api/schema";
import { useAuth } from "@/lib/auth-context";

type WorkflowOut = components["schemas"]["WorkflowOut"];

// Purely derived from what's already on WorkflowOut -- separate from the
// is_active badge (manual enqueue-gate, unrelated to trigger config). If a
// workflow somehow has both a schedule and a webhook, the schedule wins the
// display -- it's the more "actively wired" of the two possible signals.
// has_paused_schedule matters here: without checking it, pausing a
// schedule made this badge fall back to "Manual only" -- indistinguishable
// from a workflow that never had a schedule, reading as if pausing had
// silently deleted the trigger rather than just suspended it.
function triggerLabel(wf: WorkflowOut): string {
  if (wf.has_active_schedule) return "Scheduled";
  if (wf.has_paused_schedule) return "Scheduled (paused)";
  if (wf.webhook_token) return "Webhook";
  return "Manual only";
}

// Rename-only PATCH -- reuses useUpdateWorkflow (already sends
// expected_lock_version + name and skips minting a new version since
// dag_definition stays omitted, see docs/workflow-crud.md).
function RenameDialog({
  workflow,
  open,
  onOpenChange,
}: {
  workflow: WorkflowOut;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [name, setName] = useState(workflow.name);
  const updateWorkflow = useUpdateWorkflow(workflow.id);

  async function onSave() {
    await updateWorkflow.mutateAsync({
      expected_lock_version: workflow.lock_version,
      name,
    });
    onOpenChange(false);
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) setName(workflow.name);
        onOpenChange(next);
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rename workflow</DialogTitle>
        </DialogHeader>
        <div className="space-y-1">
          <Label>Name</Label>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        {updateWorkflow.isError && <ErrorState message={errorMessage(updateWorkflow.error)} />}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={onSave} disabled={!name.trim() || updateWorkflow.isPending}>
            {updateWorkflow.isPending ? "Saving..." : "Save"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function WorkflowListPage() {
  const pagination = useCursorPagination();
  const { data, isLoading, isError, error } = useWorkflows({ cursor: pagination.cursor, limit: 20 });
  const { role } = useAuth();
  const canCreate = role === "editor" || role === "admin";
  const canEdit = role === "editor" || role === "admin";
  const canDelete = role === "admin";

  const [renameTarget, setRenameTarget] = useState<WorkflowOut | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<WorkflowOut | null>(null);
  const deleteWorkflow = useDeleteWorkflow();

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Workflows</h1>
        {canCreate && <Button render={<Link to="/workflows/new">New workflow</Link>} />}
      </div>

      {isLoading && <Skeleton className="h-40 w-full" />}
      {isError && <ErrorState message={errorMessage(error)} />}
      {deleteWorkflow.isError && <ErrorState message={errorMessage(deleteWorkflow.error)} />}

      {data && (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Created by</TableHead>
                <TableHead>Updated</TableHead>
                {(canEdit || canDelete) && <TableHead />}
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map((wf) => (
                <TableRow key={wf.id}>
                  <TableCell>
                    <Link to={`/workflows/${wf.id}`} className="font-medium hover:underline">
                      {wf.name}
                    </Link>
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap items-center gap-1">
                      <Badge variant={wf.is_active ? "default" : "secondary"}>
                        {wf.is_active ? "Active" : "Inactive"}
                      </Badge>
                      <Badge variant="outline">{triggerLabel(wf)}</Badge>
                    </div>
                  </TableCell>
                  <TableCell className="text-muted-foreground">{wf.created_by_email}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(wf.updated_at).toLocaleString()}
                  </TableCell>
                  {(canEdit || canDelete) && (
                    <TableCell className="w-8">
                      <DropdownMenu>
                        <DropdownMenuTrigger
                          render={
                            <Button variant="ghost" size="icon">
                              <MoreHorizontal className="size-4" />
                            </Button>
                          }
                        />
                        <DropdownMenuContent>
                          {canEdit && (
                            <DropdownMenuItem onClick={() => setRenameTarget(wf)}>
                              Rename
                            </DropdownMenuItem>
                          )}
                          {canDelete && (
                            <DropdownMenuItem variant="destructive" onClick={() => setDeleteTarget(wf)}>
                              Delete
                            </DropdownMenuItem>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  )}
                </TableRow>
              ))}
              {data.items.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5} className="text-center text-muted-foreground">
                    No workflows yet.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>

          <CursorPagination
            hasPrevious={pagination.pageIndex > 0}
            hasNext={!!data.next_cursor}
            onPrevious={pagination.previous}
            onNext={() => data.next_cursor && pagination.next(data.next_cursor)}
          />
        </>
      )}

      {renameTarget && (
        <RenameDialog
          workflow={renameTarget}
          open={renameTarget !== null}
          onOpenChange={(open) => !open && setRenameTarget(null)}
        />
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
        title="Delete workflow"
        message={`Delete "${deleteTarget?.name}"? This cannot be undone.`}
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={() => deleteTarget && deleteWorkflow.mutate(deleteTarget.id)}
        loading={deleteWorkflow.isPending}
      />
    </div>
  );
}
