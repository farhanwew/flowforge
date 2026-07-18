import { useState } from "react";
import { Link } from "react-router-dom";
import { MoreHorizontal } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { CursorPagination } from "@/components/CursorPagination";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { RunLogsSheet } from "@/components/RunLogsSheet";
import { RunStepsSheet } from "@/components/RunStepsSheet";
import { StatusBadge } from "@/components/StatusBadge";
import { useCursorPagination } from "@/hooks/useCursorPagination";
import { useDeleteRun, useRuns } from "@/hooks/useRuns";
import { useAuth } from "@/lib/auth-context";

const STATUS_TABS = ["all", "running", "succeeded", "failed"] as const;
const TERMINAL_STATUSES = new Set(["succeeded", "failed", "timed_out", "cancelled", "interrupted"]);

export function RunHistoryPage() {
  const [statusFilter, setStatusFilter] = useState<(typeof STATUS_TABS)[number]>("all");
  const pagination = useCursorPagination();
  const [logsRunId, setLogsRunId] = useState<string | null>(null);
  const [stepsRunId, setStepsRunId] = useState<string | null>(null);
  const [deleteRunTarget, setDeleteRunTarget] = useState<string | null>(null);
  const { role } = useAuth();
  const canEdit = role === "editor" || role === "admin";
  const deleteRun = useDeleteRun();

  const runs = useRuns({
    status: statusFilter === "all" ? undefined : statusFilter,
    cursor: pagination.cursor,
    limit: 20,
  });

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Run history</h1>

      <Tabs
        value={statusFilter}
        onValueChange={(v) => {
          setStatusFilter(v as (typeof STATUS_TABS)[number]);
          pagination.reset();
        }}
      >
        <TabsList>
          {STATUS_TABS.map((tab) => (
            <TabsTrigger key={tab} value={tab} className="capitalize">
              {tab}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {runs.isLoading && <Skeleton className="h-64 w-full" />}
      {runs.isError && <ErrorState message={errorMessage(runs.error)} />}
      {deleteRun.isError && <ErrorState message={errorMessage(deleteRun.error)} />}

      {runs.data && (
        <>
          <Table>
            <TableHeader>
              <TableRow>
              <TableHead>Workflow</TableHead>
              <TableHead>Run</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Trigger</TableHead>
              <TableHead>Started</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {runs.data.items.map((run) => (
                <TableRow key={run.id}>
                  <TableCell>
                    <Link
                      to={`/workflows/${run.workflow_id}`}
                      className="text-sm hover:underline"
                    >
                      {run.workflow_name}
                    </Link>
                    {run.version_number > 0 && (
                      <span className="ml-1 text-xs text-muted-foreground">
                        v{run.version_number}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <Link to={`/runs/${run.id}`} className="font-mono text-xs hover:underline">
                      {run.id.slice(0, 8)}
                    </Link>
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={run.status} />
                  </TableCell>
                  <TableCell className="capitalize">{run.trigger_type}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {run.started_at ? new Date(run.started_at).toLocaleString() : "--"}
                  </TableCell>
                  <TableCell className="flex items-center gap-1">
                    <Button variant="ghost" size="sm" onClick={() => setStepsRunId(run.id)}>
                      Steps
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => setLogsRunId(run.id)}>
                      Logs
                    </Button>
                    {canEdit && TERMINAL_STATUSES.has(run.status) && (
                      <DropdownMenu>
                        <DropdownMenuTrigger
                          render={
                            <Button variant="ghost" size="icon">
                              <MoreHorizontal className="size-4" />
                            </Button>
                          }
                        />
                        <DropdownMenuContent>
                          <DropdownMenuItem
                            variant="destructive"
                            onClick={() => setDeleteRunTarget(run.id)}
                          >
                            Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    )}
                  </TableCell>
                </TableRow>
              ))}
              {runs.data.items.length === 0 && (
                <TableRow>
                  <TableCell colSpan={6} className="text-center text-muted-foreground">
                    No runs match this filter.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>

          <CursorPagination
            hasPrevious={pagination.pageIndex > 0}
            hasNext={!!runs.data.next_cursor}
            onPrevious={pagination.previous}
            onNext={() => runs.data!.next_cursor && pagination.next(runs.data!.next_cursor)}
          />
        </>
      )}

      {logsRunId && (
        <RunLogsSheet
          runId={logsRunId}
          open={logsRunId !== null}
          onOpenChange={(open) => !open && setLogsRunId(null)}
        />
      )}

      {stepsRunId && (
        <RunStepsSheet
          runId={stepsRunId}
          open={stepsRunId !== null}
          onOpenChange={(open) => !open && setStepsRunId(null)}
        />
      )}

      <ConfirmDialog
        open={deleteRunTarget !== null}
        onOpenChange={(open) => !open && setDeleteRunTarget(null)}
        title="Delete run"
        message="Delete this run? This cannot be undone."
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={() => deleteRunTarget && deleteRun.mutate(deleteRunTarget)}
        loading={deleteRun.isPending}
      />
    </div>
  );
}
