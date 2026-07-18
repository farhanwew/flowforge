# Plan: Python Code Editor + Pause Schedule Bug Fix

## Goal 1: Python syntax highlighting di Script step

Ganti `<Textarea>` biasa di ScriptForm jadi code editor dengan Python syntax highlighting.

### Changes

#### 1. `web/package.json` — install dependencies

```bash
npm install react-simple-code-editor prismjs
npm install -D @types/prismjs
```

#### 2. `web/src/components/StepConfigSheet.tsx` — ganti Textarea di ScriptForm

```tsx
// Import
import Editor from "react-simple-code-editor";
import { highlight, languages } from "prismjs";
import "prismjs/components/prism-python";

// Di ScriptForm, ganti <Textarea>:
<Editor
  value={expression}
  onValueChange={setExpression}
  highlight={(code) => highlight(code, languages.python, "python")}
  padding={10}
  className="rounded-md border font-mono text-xs"
  style={{
    minHeight: 80,
    background: "hsl(var(--muted) / 0.3)",
    color: "hsl(var(--foreground))",
  }}
  placeholder="e.g. json.dumps({'count': len(steps['fetch']['output']['body'])})"
/>

// + hint text built-in modules:
<p className="text-[10px] text-muted-foreground">
  Built-in: json, datetime, math, re, random -- use directly (e.g. json.dumps(...), datetime.now())
</p>
```

#### 3. `web/src/components/StepConfigSheet.tsx` — ganti Textarea di ConditionalForm juga

Sama kaya ScriptForm — biar conditional expression juga dapet highlighting.

---

## Goal 2: Fix bug -- Pause schedule tidak update di workflow list

### Root cause

`useToggleSchedule()` di `web/src/hooks/useTriggerSetup.ts` — onSuccess invalidates `schedules`, `nextFire`, `upcomingSchedules`, tapi **tidak** invalidate `workflows`. 

`WorkflowListPage` baca `wf.has_active_schedule` dari `WorkflowOut` — field ini berubah saat schedule di-pause, tapi cache workflows tidak direfresh.

### Fix: 1 baris

```ts
// web/src/hooks/useTriggerSetup.ts — useToggleSchedule onSuccess
onSuccess: (_data, variables) => {
  void queryClient.invalidateQueries({ queryKey: queryKeys.schedules(variables.workflowId) });
  void queryClient.invalidateQueries({ queryKey: queryKeys.nextFire(variables.workflowId) });
  void queryClient.invalidateQueries({ queryKey: queryKeys.upcomingSchedules() });
  void queryClient.invalidateQueries({ queryKey: queryKeys.workflows() });  // ADD THIS
},
```

## Files changed

| File | Perubahan |
|------|-----------|
| `web/package.json` | Tambah react-simple-code-editor + prismjs |
| `web/src/components/StepConfigSheet.tsx` | Ganti Textarea → Editor (ScriptForm + ConditionalForm) |
| `web/src/hooks/useTriggerSetup.ts` | 1 baris — invalidate workflows saat toggle schedule |

## Estimasi

~15 menit, 3 file.
