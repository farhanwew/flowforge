import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useAuth } from "@/lib/auth-context";
import { useCreateUser, useDeleteUser, useUsers } from "@/hooks/useUsers";

function RoleBadge({ role }: { role: string }) {
  const color =
    role === "admin" ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-600";
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium capitalize ${color}`}>
      {role}
    </span>
  );
}

export function UserManagementPage() {
  const { role } = useAuth();
  const users = useUsers();
  const createUser = useCreateUser();
  const deleteUser = useDeleteUser();

  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newRole, setNewRole] = useState<"editor" | "viewer">("editor");
  const [deleteUserId, setDeleteUserId] = useState<string | null>(null);

  const deleteEmail = deleteUserId
    ? users.data?.find((u) => u.id === deleteUserId)?.email ?? ""
    : "";

  if (role !== "admin") return null;

  function resetAndClose() {
    setEmail("");
    setPassword("");
    setNewRole("editor");
    setOpen(false);
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Users</h1>
        <Button onClick={() => setOpen(true)}>Invite user</Button>
      </div>

      {createUser.error && <ErrorState message={errorMessage(createUser.error)} />}
      {deleteUser.error && <ErrorState message={errorMessage(deleteUser.error)} />}

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">Tenant members</CardTitle>
        </CardHeader>
        <CardContent>
          {users.isLoading && <Skeleton className="h-32 w-full" />}
          {users.isError && <ErrorState message={errorMessage(users.error)} />}
          {users.data && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Email</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead className="w-16" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.data.map((user) => (
                  <TableRow key={user.id}>
                    <TableCell className="font-mono text-sm">{user.email}</TableCell>
                    <TableCell>
                      <RoleBadge role={user.role} />
                    </TableCell>
                    <TableCell className="text-muted-foreground text-sm">
                      {new Date(user.created_at).toLocaleDateString()}
                    </TableCell>
                    <TableCell>
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        onClick={() => setDeleteUserId(user.id)}
                        disabled={deleteUser.isPending}
                        aria-label={`Delete user ${user.email}`}
                        className="text-red-500 hover:text-red-700"
                      >
                        &times;
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
                {users.data.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={4} className="text-center text-muted-foreground">
                      No users yet.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Invite user</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1">
              <Label>Email</Label>
              <Input
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="editor@flowforge.test"
              />
            </div>
            <div className="space-y-1">
              <Label>Password</Label>
              <Input
                type="text"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Set a password"
              />
            </div>
            <div className="space-y-1">
              <Label>Role</Label>
              <Select value={newRole} onValueChange={(v) => v && setNewRole(v)}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="editor">Editor</SelectItem>
                  <SelectItem value="viewer">Viewer</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button
              onClick={() => {
                createUser.mutate({ email, password, role: newRole });
                resetAndClose();
              }}
              disabled={!email || !password || createUser.isPending}
            >
              {createUser.isPending ? "Creating..." : "Create"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={deleteUserId !== null}
        onOpenChange={(open) => !open && setDeleteUserId(null)}
        title="Delete user"
        message={`Delete ${deleteEmail}? This cannot be undone.`}
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={() => {
          if (deleteUserId) deleteUser.mutate(deleteUserId);
          setDeleteUserId(null);
        }}
        loading={deleteUser.isPending}
      />
    </div>
  );
}
