import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useWorkflows } from "@/hooks/useWorkflows";

export function WorkflowListPage() {
  const { data, isLoading, isError, error } = useWorkflows({ limit: 50 });

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Workflows</h1>

      {isLoading && <Skeleton className="h-40 w-full" />}
      {isError && <ErrorState message={errorMessage(error)} />}

      {data && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Status</TableHead>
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
                  <Badge variant={wf.is_active ? "default" : "secondary"}>
                    {wf.is_active ? "Active" : "Inactive"}
                  </Badge>
                </TableCell>
                <TableCell className="text-muted-foreground">
                  {new Date(wf.updated_at).toLocaleString()}
                </TableCell>
              </TableRow>
            ))}
            {data.items.length === 0 && (
              <TableRow>
                <TableCell colSpan={3} className="text-center text-muted-foreground">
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
