import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useWorkflows } from "@/hooks/useWorkflows";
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

export function WorkflowListPage() {
  const { data, isLoading, isError, error } = useWorkflows({ limit: 50 });
  const { role } = useAuth();
  const canCreate = role === "editor" || role === "admin";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Workflows</h1>
        {canCreate && <Button render={<Link to="/workflows/new">New workflow</Link>} />}
      </div>

      {isLoading && <Skeleton className="h-40 w-full" />}
      {isError && <ErrorState message={errorMessage(error)} />}

      {data && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Created by</TableHead>
              <TableHead>Updated</TableHead>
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
              </TableRow>
            ))}
            {data.items.length === 0 && (
              <TableRow>
                <TableCell colSpan={4} className="text-center text-muted-foreground">
                  No workflows yet.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
