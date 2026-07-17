# UX Audit — FlowForge Dashboard

## Critical

### 1. Auth flash/redirect on page refresh
**Files:** `web/src/components/RequireAuth.tsx`, `web/src/lib/auth-context.tsx`

On page reload, `isAuthenticated` starts as `false` (access token is null until `refresh()` completes). `RequireAuth` immediately renders `<Navigate to="/login" />`. Once `AuthProvider.refresh()` finishes, `isAuthenticated = true`, and `LoginPage` redirects back to the original path. Result: user sees the login page flash for a split second on every reload.

**Fix:** Add an `isAuthResolved` state flag in `AuthProvider`. `RequireAuth` should render a loading spinner (not a redirect) until `isAuthResolved = true`, then decide whether to show children or redirect to login.

---

### 2. TriggerConfigSheet has no scroll
**File:** `web/src/components/TriggerConfigSheet.tsx`

The sheet content has no `overflow-auto` or `<ScrollArea>`. When content is long (Custom cron mode, timezone input, weekday presets, "Done" button), it gets clipped on shorter viewports.

**Fix:** Wrap sheet content in `<ScrollArea className="max-h-[70vh]">`.

---

### 3. StepConfigSheet dispatches rename on every keystroke
**File:** `web/src/components/StepConfigSheet.tsx` (~line 634)

```tsx
onChange={(e) => {
  setNameDraft(e.target.value);
  onRename?.(step.id, e.target.value);  // dispatches on every character
}}
```

Every character typed triggers a `rename` reducer dispatch → full state re-render → React Flow node re-layout. Heavy perf cost for no reason.

**Fix:** Only call `onRename` when the "Save" button is clicked (alongside `onSave`), not on every keystroke. Or debounce with a `useRef` timer.

---

## Medium

### 4. UserManagement delete without confirmation
**File:** `web/src/routes/UserManagementPage.tsx`

```tsx
<Button onClick={() => deleteUser.mutate(user.id)} ... />
```

Clicking `×` immediately deletes the user — no `window.confirm()` or `<Dialog>`. One misclick = user gone.

**Fix:** Wrap with a `<Dialog>` confirmation: "Delete user {email}?" with Cancel/Delete buttons.

---

### 5. `window.confirm()` instead of shadcn Dialog
**File:** `web/src/routes/WorkflowDetailPage.tsx`

```tsx
if (!confirm(`Roll back to version ${targetVersion}?`)) return;
if (!confirm(`Delete "${workflow.data?.name}"?`)) return;
```

Rollback and Delete use native `window.confirm()` — inconsistent with `<Dialog>` used elsewhere for Invite User, Version History, Webhook Reveal, Step Config, and Trigger Config.

**Fix:** Create a reusable `<ConfirmDialog>` component (title + message + onConfirm/onCancel), triggered via state: `const [confirm, setConfirm] = useState(null)`.

---

### 6. Blank page when data is null
**Files:** `web/src/routes/WorkflowDetailPage.tsx`, `web/src/routes/LiveRunPage.tsx`

```tsx
if (!workflow.data) return null;  // blank page
if (!run.data) return null;       // blank page
```

When a workflow/run is deleted from another tab, the page renders blank — no ErrorState, no redirect, no message.

**Fix:** Show `<ErrorState message="Workflow not found." />` or redirect to `/`.

**File:** `web/src/routes/UserManagementPage.tsx`

```tsx
if (role !== "admin") return null;  // blank for non-admin
```

Non-admin users who navigate to `/users` see an empty content area with no explanation.

**Fix:** Show `<ErrorState message="Access denied. Admin role required." />`.

---

### 7. No ScrollArea on main pages
**Files:** All route pages

Only the version history dialog uses `<ScrollArea>`. All tables/lists in WorkflowList, RunHistory, Builder, and HealthPanel rely on browser-native scroll (`overflow-auto`).

**Fix:** Wrap overflow-prone content areas with `<ScrollArea className="max-h-[calc(100vh-12rem)]">`.

---

### 8. No back/breadcrumb navigation
**Files:** `WorkflowDetailPage`, `WorkflowBuilderPage`, `LiveRunPage`

No "Back" button or breadcrumb. Users must use the sidebar to navigate.

**Fix:** Add `<Button variant="ghost" onClick={() => navigate(-1)}>` or breadcrumb pattern.

---

## Low

### 9. No success toast on mutations
**Files:** `HealthPanelPage` (Run now), `UserManagementPage` (create/delete)

After triggering a run or creating/deleting a user, there is no success feedback — data just refreshes silently.

**Fix:** Call `toast.success("User created")` from `sonner` in mutation `onSuccess`.

---

### 10. LoginPage flashes even with valid refresh token
**File:** `web/src/routes/LoginPage.tsx`

Side effect of issue #1. While a valid refresh token exists, the login form is briefly rendered before redirecting.

**Fix:** Same as #1 — add `isAuthResolved` guard.

---

### 11. StepConfigSheet Save button at the very bottom
**File:** `web/src/components/StepConfigSheet.tsx`

The HTTP form is very long (curl import, method, URL, auth, headers, body, retry, timeout). The "Save" button sits at the absolute bottom — users must scroll all the way down every time.

**Fix:** Make the Save button sticky, floating, or visible at the top as well.

---

### 12. Webhook reveal dialog error is silent
**File:** `web/src/routes/WorkflowBuilderPage.tsx`

After saving a webhook workflow, the secret dialog appears. If the user dismisses it and the `runAfterDismiss` API call fails, the error is swallowed — no ErrorState or toast.

**Fix:** Add error handling with ErrorState inside the dialog body.

---

### 13. Global `isPending` blocks all rows
**Files:** `WorkflowDetailPage` (toggleSchedule, rollback), `HealthPanelPage` (toggleSchedule)

Mutation `isPending` is used to disable all buttons across all rows, not just the one being clicked.

**Fix:** Track `pendingId` per component and disable only the clicked button.

---

## Non-issues (keep as-is)

| Item | Reason |
|------|--------|
| Active runs stays 0 after cron fire | Not a bug. The cron workflow completes in <1 second. |
| Cron doesn't fire immediately on creation | By design. It waits for the next cron window. |
| Scheduled Heartbeat expression error | `simpleeval` doesn't support f-strings. Tracked as a fix task. |
