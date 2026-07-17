import { useState } from "react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { RunLogsSheet } from "@/components/RunLogsSheet";
import { RunStepsSheet } from "@/components/RunStepsSheet";
import { StatusBadge } from "@/components/StatusBadge";
import { useRuns } from "@/hooks/useRuns";

const STATUS_TABS = ["all", "running", "succeeded", "failed"] as const;

export function RunHistoryPage() {
  const [statusFilter, setStatusFilter] = useState<(typeof STATUS_TABS)[number]>("all");
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  const [logsRunId, setLogsRunId] = useState<string | null>(null);
  const [stepsRunId, setStepsRunId] = useState<string | null>(null);

  const runs = useRuns({
    status: statusFilter === "all" ? undefined : statusFilter,
    cursor,
    limit: 20,
  });

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Run history</h1>

      <Tabs
        value={statusFilter}
        onValueChange={(v) => {
          setStatusFilter(v as (typeof STATUS_TABS)[number]);
          setCursor(undefined);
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
                  <TableCell className="flex gap-1">
                    <Button variant="ghost" size="sm" onClick={() => setStepsRunId(run.id)}>
                      Steps
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => setLogsRunId(run.id)}>
                      Logs
                    </Button>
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

          <Button
            variant="outline"
            disabled={!runs.data.next_cursor}
            onClick={() => setCursor(runs.data!.next_cursor ?? undefined)}
          >
            Load more
          </Button>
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
    </div>
  );
}
