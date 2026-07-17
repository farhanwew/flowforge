import { StatusBadge } from "@/components/StatusBadge";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useRunSteps } from "@/hooks/useRuns";

// Spec section C: "run history view with logs, duration, and outcome per
// step" -- logs already had RunLogsSheet; this is the per-step
// status/attempts/duration half, drilling into GET /runs/{id}/steps
// (built in branch 06, never called from any page until now -- see
// Prompts/08-workflow-completeness.md item 3).
function formatDuration(startedAt: string | null, finishedAt: string | null): string {
  if (!startedAt || !finishedAt) return "--";
  const ms = new Date(finishedAt).getTime() - new Date(startedAt).getTime();
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function RunStepsSheet({
  runId,
  open,
  onOpenChange,
}: {
  runId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const steps = useRunSteps(open ? runId : null);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[480px] sm:max-w-[480px]">
        <SheetHeader>
          <SheetTitle>Step outcomes</SheetTitle>
        </SheetHeader>
        <div className="mt-2 flex-1 overflow-auto px-4 pb-4">
          {steps.isLoading && <Skeleton className="h-40 w-full" />}
          {steps.isError && <ErrorState message={errorMessage(steps.error)} />}
          {steps.data && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Step</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Attempts</TableHead>
                  <TableHead>Duration</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {steps.data.map((s) => (
                  <TableRow key={s.id}>
                    <TableCell className="font-mono text-xs">{s.step_key}</TableCell>
                    <TableCell>
                      <StatusBadge status={s.status} />
                    </TableCell>
                    <TableCell className="text-muted-foreground">{s.attempts}</TableCell>
                    <TableCell className="text-muted-foreground">
                      {formatDuration(s.started_at, s.finished_at)}
                    </TableCell>
                  </TableRow>
                ))}
                {steps.data.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={4} className="text-center text-muted-foreground">
                      No steps yet.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
