# 17 — Visual ↔ Code Toggle

**Branch:** `feat/visual-code-toggle`
**Depends on:** 06 (React Flow DAG canvas), 08 (workflow edit mode)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [docs/workflow-crud.md](../docs/workflow-crud.md)

## What

An Eye/Code2 icon toggle in the DAG card header (both the builder and the read-only detail
page) that swaps the React Flow canvas for a raw-JSON view of the same DAG definition.

## Decisions (locked)

1. **Editable in the builder, read-only on the detail page.** The builder has local draft
   state (`builderReducer`) to parse edits back into; the detail page only renders the
   server's already-saved current version, so its Code mode is inspection only
   (`CodeView`'s `readOnly` prop). Editing a saved workflow's definition still goes through
   `/workflows/:id/edit`.
2. **Full `dag_definition` ({name, steps}), not just `steps[]`.** Self-contained — the JSON
   shown/edited is directly copy-pasteable as a workflow definition.
3. **Sync on tab switch only, not real-time.** Parsing on every keystroke would reset the
   canvas or flash an error on every incomplete edit. Switching Visual → Code re-serializes
   from the latest builder state every time (never a stale snapshot). Switching Code → Visual
   re-parses and shape-validates first — an invalid edit stays in Code mode with an inline
   error instead of silently discarding the user's typing or crashing the canvas.
4. **`parseDag` does shape validation only, not semantic validation.** It only checks what's
   needed to safely become `BuilderStep[]` (ids are strings, `depends_on`/`config` are the
   right JS types). Dangling `depends_on`, cycles, and per-type config requirements are
   `validateDag`'s job and still run at Save time, same as edits made in visual mode —
   duplicating that here would just be two places to keep in sync.
5. **No new dependencies beyond the editor itself.** `react-simple-code-editor` + `prismjs`
   (JSON grammar only, `prism.css` default theme). No Monaco/CodeMirror — the JSON here is
   never large enough to need a virtualized editor.
6. **Trigger config is deliberately out of the JSON.** `dag_definition` only ever contains
   `{name, steps}` — trigger (manual/schedule/webhook) is separate state, persisted via its
   own endpoints, not part of the DAG. Rather than expanding scope to include it, Code mode
   just surfaces an `(i)` tooltip next to the toggle explaining trigger settings live
   elsewhere, so a new user reading the JSON isn't left assuming it's the full picture.
7. **Empty-canvas scaffold, not an empty array.** A brand-new user has nothing else teaching
   them the JSON shape (id pattern, `depends_on` chaining, per-type `config`, cross-step
   expression references). Switching the *builder* to Code mode with zero steps shows
   `EXAMPLE_DAG_JSON` (a 3-step http → delay → conditional chain, itself valid and directly
   Save-able) instead of `{"steps": []}`. Only applies when the canvas is genuinely empty —
   any existing draft still serializes as-is.

## Implementation

| File | What |
|------|------|
| `web/package.json` | `react-simple-code-editor`, `prismjs` (+ `@types/prismjs`) |
| `web/src/lib/dag-json.ts` | `serializeDag(name, steps) -> string`, `parseDag(json) -> ParseDagResult`, `EXAMPLE_DAG_JSON` — pure, unit-tested like `builder-state.ts`/`dag-validate.ts` |
| `web/src/components/CodeView.tsx` | Thin wrapper around `react-simple-code-editor`, JSON syntax highlighting via `prismjs`, optional `readOnly` |
| `web/src/routes/WorkflowBuilderPage.tsx` | `viewMode` state, `onSwitchToCode`/`onSwitchToVisual` handlers, toggle buttons in the canvas `CardHeader`, conditional `ReactFlow` / `CodeView` render |
| `web/src/routes/WorkflowDetailPage.tsx` | Same toggle UI, `viewMode` state; Code mode renders `JSON.stringify(version.data.dag_definition, null, 2)` read-only |

## Tests required

- [x] `dag-json.test.ts`: `serializeDag` produces pretty JSON with name/steps; `parseDag`
      round-trips `serializeDag`'s output; rejects invalid JSON, non-object JSON, missing
      `steps`, a step missing `id`, without throwing; defaults missing `depends_on`/`config`
      to safe empties; `EXAMPLE_DAG_JSON` parses to 3 correctly-chained steps and passes
      `validateDag` as-is.

## Verification

- [x] `npm run typecheck` / `npm run test -- --run` (77 tests) / `npm run build` all pass
- [x] Bundle contains the new strings/deps after `docker compose up -d --build web`
- [ ] Manual: open an existing workflow's edit page, switch to Code, edit a step's `config`,
      switch back to Visual, confirm the canvas reflects the change and Save still validates
      normally
- [ ] Manual: switch to Code, type invalid JSON, switch back to Visual — confirm it stays in
      Code mode with an inline error instead of resetting the canvas
- [ ] Manual: open the detail page as a Viewer-role user, confirm Code mode is visible and
      read-only (no way to persist an edit from there)
