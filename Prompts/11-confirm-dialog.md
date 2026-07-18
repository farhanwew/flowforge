# Plan: Replace native confirm() with shadcn Dialog

## Goal

Rollback dan delete workflow masih pakai `window.confirm()` — inkonsisten dengan Dialog shadcn yang dipakai di tempat lain (Invite User, Version History, Webhook Reveal, Step Config, Trigger Config). User management delete user juga langsung hapus tanpa konfirmasi sama sekali.

## Files to create

### 1. `web/src/components/ConfirmDialog.tsx` (new)

```
Reusable component:
  Props: open, onOpenChange, title, message, confirmLabel, variant, onConfirm, loading
  UI: Dialog + DialogHeader + message text + DialogFooter (Cancel + Confirm)
```

## Files to change

### 2. `web/src/routes/WorkflowDetailPage.tsx`

```
Import ConfirmDialog
State:
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false)
  const [rollbackTarget, setRollbackTarget] = useState<number | null>(null)

Replace:
  confirm("Delete...") → setDeleteConfirmOpen(true)
  confirm("Roll back...") → setRollbackTarget(v.version_number)

OnConfirm:
  onDelete() → deleteWorkflow.mutateAsync + navigate
  onRollback() → rollback.mutateAsync(rollbackTarget)

Add at bottom:
  <ConfirmDialog open={deleteConfirmOpen} ... />
  <ConfirmDialog open={rollbackTarget !== null} ... />
```

### 3. `web/src/routes/UserManagementPage.tsx`

```
Import ConfirmDialog
State:
  const [deleteUserId, setDeleteUserId] = useState<string | null>(null)

Replace:
  onClick={() => deleteUser.mutate(user.id)}  → onClick={() => setDeleteUserId(user.id)}

Add at bottom:
  <ConfirmDialog
    open={deleteUserId !== null}
    title="Delete user"
    message={`Delete ${users.find(...).email}?`}
    confirmLabel="Delete"
    variant="destructive"
    onConfirm={() => { deleteUser.mutate(deleteUserId); setDeleteUserId(null); }}
    loading={deleteUser.isPending}
  />
```

## Tidak berubah

- Rollback function logic (tetap sama)
- Delete function logic (tetap sama)
- Backend (tidak disentuh)

## Estimasi

~10 menit, 3 file.
