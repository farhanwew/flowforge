# Plan: Webhook UX — Error Handling & Empty State

## Goal

User memilih webhook trigger, klik Save tanpa menambah step → error `"At least one step is required."` dari `dag-validate.ts`. Dialog webhook reveal tidak muncul karena `saveWorkflow()` throw sebelum `afterSave()` dipanggil.

## Root cause

```
User:  Select Webhook trigger → Done → Save (no steps added)
Code:  saveWorkflow() → validateDag([]) → throw Error → afterSave() never runs
       → rotateWebhookSecret never called → webhook dialog never shown
```

Bukan bug webhook, tapi UX empty state yg buruk.

## Changes

### 1. `web/src/routes/WorkflowBuilderPage.tsx` — disable Save tanpa step

```tsx
// Baris ~460, tombol Save workflow & Save & Run
<Button onClick={onSave} disabled={isSaving || !name || state.steps.length === 0}>
  {isSaving ? "Saving..." : "Save workflow"}
</Button>
<Button onClick={onSaveAndRun} disabled={isSaving || !name || state.steps.length === 0}>
  {isSaving ? "Saving..." : "Save & Run"}
</Button>
```

### 2. `web/src/lib/dag-validate.ts` — error lebih informatif

```ts
// Baris validateDag, empty DAG check
if (steps.length === 0) {
  errors.push(
    "At least one step is required. Click the + button next to the trigger node to add your first step.",
  );
}
```

### 3. `web/src/routes/WorkflowBuilderPage.tsx` — auto-scroll to trigger saar empty save

```tsx
async function saveWorkflow() {
  const validation = validateDag(state.steps);
  if (!validation.ok) {
    if (state.steps.length === 0) {
      // Auto-scroll to trigger node, highlight "add first step"
      fitView({ nodes: [{ id: ROOT_ANCHOR_ID }], duration: 300, maxZoom: 1.2 });
    }
    throw new Error(validation.errors.join(" "));
  }
  // ...
}
```

## Tidak berubah

- TriggerConfigSheet (webhook section tetap informatif)
- Webhook reveal dialog (dipanggil dari afterSave, gak berubah)
- Backend (rotate endpoint gak disentuh)
- DAG validator logic (tetap sama, cuma pesan error diperbaiki)

## Estimasi

~5 menit, 2 file.
