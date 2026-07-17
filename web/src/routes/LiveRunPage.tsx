import { useMemo, useState } from "react";
import { useParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { DagCanvas } from "@/components/DagCanvas";
import type { DagDefinition, DagStep } from "@/components/DagCanvas";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { RunLogsSheet } from "@/components/RunLogsSheet";
import { StepInfoDialog } from "@/components/StepInfoDialog";
import type { StepInfo } from "@/components/StepInfoDialog";
import { StatusBadge } from "@/components/StatusBadge";
import { useRun } from "@/hooks/useRuns";
import { useRunEvents } from "@/lib/useRunEvents";
import { isTerminalRunStatus } from "@/lib/status";

export function LiveRunPage() {
  const { runId = "" } = useParams();
  const run = useRun(runId);
  const { state: liveState, connection } = useRunEvents(runId);
  const [logsOpen, setLogsOpen] = useState(false);
  const [clickedStep, setClickedStep] = useState<StepInfo | null>(null);

  const stepsById = useMemo(() => {
    const dagDef = run.data?.dag_definition as Record<string, unknown> | undefined;
    const steps = (dagDef?.steps as DagStep[] | undefined) ?? [];
    return new Map(steps.map((s) => [s.id, s]));
  }, [run.data?.dag_definition]);

  if (run.isLoading) return <Skeleton className="h-96 w-full" />;
  if (run.isError) return <ErrorState message={errorMessage(run.error)} />;
  if (!run.data) return null;

  // The SSE stream is the live-truth source once connected; before that
  // (or if it drops) the REST snapshot from useRun still renders a correct,
  // just-not-live picture -- this is why an SSE failure is a banner, not a
  // full-page error. See Prompts/06-realtime-dashboard.md edge case 3 and
  // the "data flow, one direction" architecture note.
  const runStatus = liveState.runStatus ?? run.data.status;
  const terminal = isTerminalRunStatus(runStatus);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              Run <span className="font-mono text-sm text-muted-foreground">{run.data.id}</span>
              <StatusBadge status={runStatus} />
            </CardTitle>
            <p className="mt-1 text-sm text-muted-foreground">
              Triggered via {run.data.trigger_type}
              {run.data.started_at && ` · started ${new Date(run.data.started_at).toLocaleString()}`}
            </p>
          </div>
          <Button variant="outline" onClick={() => setLogsOpen(true)}>
            View logs
          </Button>
        </CardHeader>
        <CardContent>
          {connection === "error" && !terminal && (
            <Badge variant="outline" className="border-amber-400 text-amber-700">
              Live updates interrupted -- reconnecting...
            </Badge>
          )}
          {run.data.error && <ErrorState message={run.data.error} />}
        </CardContent>
      </Card>

      <Card className="h-[500px]">
        <CardHeader>
          <CardTitle className="text-sm">Live execution</CardTitle>
        </CardHeader>
        <CardContent className="h-[420px]">
          <DagCanvas
            dagDefinition={run.data.dag_definition as unknown as DagDefinition}
            stepStates={liveState.steps}
            onNodeClick={(nodeId) => {
              const s = stepsById.get(nodeId);
              if (s) setClickedStep({
                id: s.id, type: s.type,
                config: (s as unknown as Record<string, unknown>).config as Record<string, unknown> ?? {},
                depends_on: (s as unknown as Record<string, unknown>).depends_on as string[] ?? [],
                status: liveState.steps?.[nodeId]?.status,
              });
            }}
          />
        </CardContent>
      </Card>

      <RunLogsSheet runId={runId} open={logsOpen} onOpenChange={setLogsOpen} />
      <StepInfoDialog
        step={clickedStep}
        open={clickedStep !== null}
        onOpenChange={(open) => !open && setClickedStep(null)}
      />
    </div>
  );
}
