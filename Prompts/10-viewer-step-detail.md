# Plan: Viewer Step Detail Popup

## Goal

Saat ini Viewer (dan semua role) bisa lihat DAG canvas tapi tidak bisa klik node untuk lihat detail step (config, method, URL, expression, dll). Setiap node di DAG harus bisa di-klik untuk menampilkan informasi read-only tentang step tersebut.

## Files to change

### 1. `web/src/components/DagViewNode.tsx`

- Tambah `nodrag nopan` + `cursor-pointer` ke card
- Tambah `hover:brightness-90` effect

### 2. `web/src/components/DagCanvas.tsx`

- Ubah `onNodeClick={() => {}}` menjadi prop: `onNodeClick?: (event, node) => void`
- Terima dari parent

### 3. `web/src/components/StepInfoDialog.tsx` (new)

```
Dialog berisi:
  - Step ID + type dengan icon (Globe/Clock/Code2/GitBranch)
  - HTTP: method + URL
  - Delay: duration_ms
  - Script: expression
  - Conditional: expression
  - depends_on: list step dependency
  - Status badge (jika ada status dari LiveRunPage)

Props:
  step: { id, type, config, depends_on } | null
  open, onOpenChange
  status?: string (optional, dari LiveRunPage SSE)
```

### 4. `web/src/routes/WorkflowDetailPage.tsx`

- Import `StepInfoDialog`
- State: `const [clickedStep, setClickedStep] = useState<...>(null)`
- Map `dagDefinition.steps` ke `stepsById`
- Pass `onNodeClick` ke `DagCanvas` → set `clickedStep`
- Render `<StepInfoDialog>` di bawah

### 5. `web/src/routes/LiveRunPage.tsx`

- Sama seperti WorkflowDetailPage
- Additional: pass step status dari SSE ke StepInfoDialog

## Tidak berubah

- `StepConfigSheet` (tetap punya builder)
- `BuilderStepNode` (tetap seperti sekarang)
- Backend (tidak ada perubahan)

## Estimasi

~20 menit, 5 file.
