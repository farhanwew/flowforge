import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useRunLogs } from "@/hooks/useRuns";

// Reused between the live-run view and run history: both need a per-step
// log drill-in that slides in without leaving the current view. See
// Prompts/06-realtime-dashboard.md "Overall component architecture".
//
// Log virtualization for very long logs is deliberately stubbed --
// Prompts/06-realtime-dashboard.md "Scope -- stub with comment".
// TODO: virtualize once a run can produce more than a page of logs.
export function RunLogsSheet({
  runId,
  open,
  onOpenChange,
}: {
  runId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const logs = useRunLogs(open ? runId : null, { limit: 100 });

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[480px] sm:max-w-[480px]">
        <SheetHeader>
          <SheetTitle>Execution logs</SheetTitle>
        </SheetHeader>
        <div className="mt-2 flex-1 space-y-1 overflow-auto px-4 pb-4 font-mono text-xs">
          {logs.isLoading && <Skeleton className="h-40 w-full" />}
          {logs.isError && <ErrorState message={errorMessage(logs.error)} />}
          {logs.data?.items.map((log) => (
            <div key={log.id} className="border-b py-1">
              <span className="text-muted-foreground">
                {new Date(log.ts).toLocaleTimeString()}
              </span>{" "}
              <span className="uppercase text-muted-foreground">[{log.level}]</span>{" "}
              <span className="text-muted-foreground">{log.step_key}</span> {log.message}
            </div>
          ))}
          {logs.data?.items.length === 0 && (
            <p className="text-muted-foreground">No logs yet.</p>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
