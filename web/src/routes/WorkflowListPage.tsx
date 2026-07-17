import { Link } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useWorkflows } from "@/hooks/useWorkflows";
import { useAuth } from "@/lib/auth-context";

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
                  <Badge variant={wf.is_active ? "default" : "secondary"}>
                    {wf.is_active ? "Active" : "Inactive"}
                  </Badge>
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
