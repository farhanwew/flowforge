import { useNavigate, useParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { DagCanvas } from "@/components/DagCanvas";
import type { DagDefinition } from "@/components/DagCanvas";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useCurrentVersion, useWorkflow } from "@/hooks/useWorkflows";
import { useTriggerRun } from "@/hooks/useRuns";

export function WorkflowDetailPage() {
  const { workflowId = "" } = useParams();
  const navigate = useNavigate();
  const workflow = useWorkflow(workflowId);
  const version = useCurrentVersion(workflowId);
  const trigger = useTriggerRun(workflowId);

  async function onTrigger() {
    const run = await trigger.mutateAsync();
    // Optimistic: jump straight to the live view -- the run shows "pending"
    // instantly there since DagCanvas renders from dag_definition, not
    // waiting on the first run_steps row. See Prompts/06-realtime-dashboard.md.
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
        </div>
        <Button onClick={onTrigger} disabled={trigger.isPending}>
          {trigger.isPending ? "Triggering..." : "Trigger run"}
        </Button>
      </div>

      {trigger.isError && <ErrorState message={errorMessage(trigger.error)} />}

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
    </div>
  );
}
