import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { StatusBadge } from "@/components/StatusBadge";
import { useHealthSummary } from "@/hooks/useHealthSummary";
import { useRuns, useTriggerRun } from "@/hooks/useRuns";
import { useToggleSchedule, useUpcomingSchedules } from "@/hooks/useTriggerSetup";
import { useAuth } from "@/lib/auth-context";
import { formatCountdown, formatElapsed } from "@/lib/format";
import { useLiveCountdown, useLiveElapsedSeconds } from "@/lib/useLiveCountdown";
import { useTenantActivity } from "@/lib/useTenantActivity";

function LiveCountdown({ nextFireAt }: { nextFireAt: string }) {
  const remaining = useLiveCountdown(nextFireAt);
  return <>{formatCountdown(remaining)}</>;
}

function LiveTimeAgo({ since }: { since: string | null }) {
  const elapsed = useLiveElapsedSeconds(since);
  return <>{formatElapsed(elapsed)}</>;
}

function StatTile({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-normal text-muted-foreground">{label}</CardTitle>
      </CardHeader>
      <CardContent className="text-2xl font-semibold">{value}</CardContent>
    </Card>
  );
}

export function HealthPanelPage() {
  useTenantActivity();
  const { data, isLoading, isError, error } = useHealthSummary();
  // Prompts/08-workflow-completeness.md item 7: a monitoring page pairing
  // aggregate stats with no recent-activity view was an odd gap -- reuses
  // the existing useRuns hook, no new endpoint.
  const recentRuns = useRuns({ limit: 8 });
  const upcoming = useUpcomingSchedules(8);
  const toggleSchedule = useToggleSchedule();
  const triggerRun = useTriggerRun();
  const { role } = useAuth();
  const canEdit = role === "editor" || role === "admin";

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">24h health</h1>

      {isLoading && <Skeleton className="h-32 w-full" />}
      {isError && <ErrorState message={errorMessage(error)} />}

      {data && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          <StatTile label="Active runs" value={String(data.active_runs)} />
          <StatTile
            label="Success rate (24h)"
            value={
              data.success_rate_24h === null ? "--" : `${Math.round(data.success_rate_24h * 100)}%`
            }
          />
          <StatTile label="Succeeded (24h)" value={String(data.succeeded_24h)} />
          <StatTile label="Failed (24h)" value={String(data.failed_24h)} />
          <StatTile
            label="Avg duration (24h)"
            value={
              data.avg_duration_seconds_24h === null
                ? "--"
                : `${Math.round(data.avg_duration_seconds_24h)}s`
            }
          />
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">Upcoming schedules</CardTitle>
        </CardHeader>
        <CardContent>
          {upcoming.isLoading && <Skeleton className="h-32 w-full" />}
          {upcoming.isError && <ErrorState message={errorMessage(upcoming.error)} />}
          {toggleSchedule.isError && <ErrorState message={errorMessage(toggleSchedule.error)} />}
          {triggerRun.isError && <ErrorState message={errorMessage(triggerRun.error)} />}
          {upcoming.data && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Workflow</TableHead>
                  <TableHead>Cron</TableHead>
                  <TableHead>Last run</TableHead>
                  <TableHead>Next run</TableHead>
                  {canEdit && <TableHead />}
                </TableRow>
              </TableHeader>
              <TableBody>
                {upcoming.data.map((s) => (
                  <TableRow key={s.schedule_id}>
                    <TableCell>
                      <Link
                        to={`/workflows/${s.workflow_id}`}
                        className="text-sm hover:underline"
                      >
                        {s.workflow_name}
                      </Link>
                    </TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {s.cron_expr} ({s.timezone})
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      <LiveTimeAgo since={s.last_fired_at} />
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      <LiveCountdown nextFireAt={s.next_fire_at} />
                    </TableCell>
                    {canEdit && (
                      <TableCell className="flex justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={toggleSchedule.isPending}
                          onClick={() =>
                            toggleSchedule.mutate({
                              scheduleId: s.schedule_id,
                              workflowId: s.workflow_id,
                              active: false,
                            })
                          }
                        >
                          Pause
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={triggerRun.isPending}
                          onClick={() => triggerRun.mutate(s.workflow_id)}
                        >
                          Run now
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
                {upcoming.data.length === 0 && (
                  <TableRow>
                    <TableCell
                      colSpan={canEdit ? 5 : 4}
                      className="text-center text-muted-foreground"
                    >
                      No active schedules.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">Recent runs</CardTitle>
        </CardHeader>
        <CardContent>
          {recentRuns.isLoading && <Skeleton className="h-32 w-full" />}
          {recentRuns.isError && <ErrorState message={errorMessage(recentRuns.error)} />}
          {recentRuns.data && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Run</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Trigger</TableHead>
                  <TableHead>Started</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {recentRuns.data.items.map((run) => (
                  <TableRow key={run.id}>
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
                  </TableRow>
                ))}
                {recentRuns.data.items.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={4} className="text-center text-muted-foreground">
                      No runs yet.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
