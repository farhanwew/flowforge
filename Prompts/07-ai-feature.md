# 07 — AI Feature: Natural-Language → DAG Builder

**Branch:** `feat/workflow-builder` (renamed from `feat/ai-feature` before push -- the branch
grew well beyond the AI-generate endpoint into the full interactive builder, and the
AI-generate UI entry point itself was descoped from the page; the name should reflect what
actually shipped, not the original plan)
**Depends on:** 02 (DAG schema + validator), 04 (create workflow/version), 06 (render result)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [ADR 0003 — AI feature](../docs/adr/0003-ai-feature.md)

## Scope revision (mid-session, before the frontend was built)

The originally locked plan was AI-generate → **read-only** React Flow preview → Save.
Discussing what "create a workflow" should actually feel like in the UI, we expanded this:
the canvas is now an **interactive builder** (each node has `+`/`−` — `+` opens a step-type
picker and appends a child step, `−` deletes a node and reconnects its children to its own
parents), not just a static preview of AI output. AI-generate is now one of two ways to
*seed* the same editable canvas — starting from a blank single node is the other. This is
explicitly **beyond spec section G** (which only asks for NL→DAG generation); it was taken
on as an intentional scope addition, not a requirement. See the advisor note below.

**Backend is unaffected by this revision** — `POST /ai/generate-dag` is exactly what was
locked (generate → validate → repair-retry → return a draft), already built and tested.
Everything below that's new is frontend-only: the builder doesn't need a new endpoint, it
just calls the existing `POST /workflows` (branch 04) on Save with a client-assembled
`dag_definition`, gated by the same server-side validator either way.

**Known limitation, stated up front:** this environment has no browser automation tool.
Branch 06's DOM-rendering gap was survivable because that branch was mostly display plus a
pure, unit-tested reducer. The builder's entire value is DOM interaction (click `+`, node
appears, drag, delete-reconnect) — `tsc`/`vite build` passing proves far less here. Treat
any "done" claim on the builder as **compiled and API-verified, not click-tested**, unless a
real browser session confirms it.

## Scope revision 2 (user browser-testing, mid-session)

The user manually tested the builder in a real browser (this agent still has no automation
tool) and drove three further rounds of changes:

- **Trigger moved onto the canvas as a "Start" node.** Reference: Zapier's Zap editor
  (trigger block + `+`-chained action blocks, Copilot/manual as parallel entry points).
  Clicking Start opens a picker for **Manual / Schedule (cron) / Webhook** — this is *not* a
  DAG step (the engine has no such step type); it's a purely visual anchor. On Save: manual
  needs nothing extra, schedule calls `POST /workflows/{id}/schedules`, webhook calls the
  rotate-secret endpoint and shows the one-time secret in a dialog. See `lib/trigger-config.ts`.
- **Conditional branching un-deferred.** Originally cut from the interactive picker (two
  branch lists didn't fit "grow only via add-child"). Solved instead: a conditional node
  gets **two** `+` buttons (if-true / if-false), each appending to the matching
  `config.if_true`/`if_false` array *and* setting the new step's `depends_on` to the
  conditional's id in the same reducer action — satisfying the branch-02 validator's
  coupling rule in one atomic step. See `builder-state.ts`'s `add_child` handling of `branch`.
- **Steps panel redesigned as a collapsible trace-style tree** (Langfuse-inspired), not a
  flat list — indentation by depth, chevron expand/collapse per parent, branch labels
  ("if true →" / "if false →"), a per-type icon, and a one-line summary (method+URL,
  duration, expression -- deliberately *not* fake execution duration/cost, since this is an
  unsaved draft that has never run). Canvas and panel derive from the same `state.steps`
  array; clicking either side calls the same `onSelect`, which opens the config sheet,
  highlights both views, and calls React Flow's `fitView` to center the canvas on the
  clicked step (`ReactFlowProvider` was added specifically so the panel, a canvas sibling,
  can call `useReactFlow()`).
- **Step naming and a "Save & Run" action** were added directly by the user (not this
  agent) between rounds of testing: an optional per-step `name` (defaults to the step id if
  blank), and a second save button that triggers a run immediately after saving.

### The real "+ / delete doesn't work" root cause

Multiple wrong theories were chased first (drag swallowing the tap, a fragile hand-rolled
popover with a document-level `mousedown` listener, dagre spacing too tight causing sibling
nodes to overlap on branching -- the last one was a real, separate bug and stayed fixed).
None of those were *the* bug. The user found it: **React Flow v12's `NodeWrapper` computes
`hasPointerEvents` from `isSelectable || isDraggable || onClick || ...`, and sets
`pointer-events: none` on the whole node when all of those are false.** This build has
`nodesDraggable={false}` and `elementsSelectable={false}` (selection is handled manually via
`selectedId` state, not React Flow's built-in selection) and had no `onNodeClick` -- so
every node, and everything nested inside it, was silently unclickable at the CSS level,
regardless of `nodrag`/`nopan` classes or which popover implementation was used. Fix: a
no-op `onNodeClick={() => {}}` on `<ReactFlow>`, solely to keep `hasPointerEvents` true. See
`WorkflowBuilderPage.tsx`'s comment on the `<ReactFlow>` element.

This is the kind of bug that only a real click in a real browser finds -- exactly the gap
flagged above. The other two "fixes" attempted along the way (dependency-free portal
dropdown, then a centralized `AddStepTypeDialog`) turned out to be solving a *different*,
real bug (a fragile hand-rolled popover) that was masking this one; the dialog-based picker
was kept since it's simpler and more robust regardless.

## Goal

A user describes a workflow in plain English; the system generates a **valid** DAG
definition via an LLM, validates it against the existing engine schema, and renders it for
the user to save. The guardrail is the branch 02 validator — no unvalidated DAG is ever
persisted.

## Spec basis

Section G — natural-language workflow builder; document prompt engineering, token-limit
handling, and guards against malformed LLM output.

## Decisions (locked)

- **Provider:** Anthropic Claude, called via the **OpenAI SDK pointed at an
  OpenAI-compatible gateway** (OpenRouter, `https://openrouter.ai/api/v1`, model
  `anthropic/claude-sonnet-4.5` by default — see `AI_BASE_URL`/`AI_MODEL` in
  `.env.example`) — **not** Anthropic's native SDK. Uses OpenAI-style **function calling**
  so the model returns schema-shaped JSON, not prose. Model choice is unchanged from the
  original ADR 0003 decision; only the transport changed, mid-session, to keep provider
  swappable via config rather than code. See `app/ai/provider.py`.
- **Guard = existing validator:** generate → pydantic parse → branch 02 DAG validator
  (cycles, missing refs, dup ids, unknown types, allowed step types only) → **repair-retry
  with validation errors fed back (max N attempts)** → if still invalid, return a clear
  error. Never persist an unvalidated DAG.
- **Endpoint:** `POST /ai/generate-dag { description }` (Editor+, tenant-scoped, rate-limited)
  → returns a validated draft DAG (not auto-saved; user reviews on the React Flow canvas,
  then saves via branch 04). **[built + tested]**
- **Builder (scope revision, frontend-only):** the canvas AI-generate seeds is the *same*
  editable canvas reachable by starting a blank workflow — `+` per node (step-type picker,
  appends a child), `−` per node (delete, reconnect children to the deleted node's parents).
  Client-side validation is best-effort only (instant feedback); the branch-02 validator via
  `POST /workflows` remains the sole authority — a client bug here must never be able to
  persist an invalid DAG. `conditional` steps are deferred (see Scope below) — http/delay/
  script ship first.

## Prompt engineering approach (section G evidence — document this in README + here)

- **System prompt** states the DAG JSON schema, the four allowed step types and their
  configs, and constraints (unique ids, `depends_on` must reference existing ids, acyclic).
- **Few-shot:** 2–3 compact example (description → DAG) pairs covering http, delay,
  conditional branching.
- **Output contract:** a tool/function schema mirroring the pydantic DAG model, so the model
  emits structured JSON rather than free text.
- **Determinism:** low temperature for structural consistency.

## Token-limit handling

- Cap the input `description` length (reject oversize with 422).
- System prompt + few-shots are small and fixed — known, bounded budget.
- Cap `max_steps` so generated output stays bounded; document the token budget in README.
- Truncate/limit any error context fed back on repair-retry.

## Malformed-output guards

- Structured output first; if the model returns non-JSON or schema-violating JSON, catch and
  route into repair-retry with the specific errors.
- Bound repair attempts (e.g. 2) to cap latency + cost.
- Final failure returns a user-facing "couldn't generate a valid workflow" — never a 500,
  never a half-valid DAG.
- The LLM output is **data, not code** — it's validated then rendered; nothing is executed
  from the raw response.

## Scope — build / stub / cut

**Build now:** the endpoint, prompt + few-shots, structured output, validate-and-repair
loop **[done]**. Frontend (scope revision, updated after browser testing): a Start node on
the canvas for trigger config (manual/schedule/webhook), custom node with `+`/`−` for
http/delay/script, **and** a two-branch `+`/`+` picker for conditional, per-step config
`Sheet` (with optional naming), a collapsible trace-style Steps panel synced to the canvas
via `fitView`, Save and Save & Run, all client-assembled `dag_definition` -> `POST
/workflows`. AI-generate's backend endpoint is done and tested but its UI entry point was
removed from the builder mid-session (button/card deleted) -- the hook and endpoint are
still intact, just not currently reachable from the page.

**Stub with comment:** streaming the generation to the UI (`# TODO`); multi-turn refinement
("make step 2 retry more") (`# TODO`); re-adding an AI-generate entry point to the builder
UI (`# TODO` -- backend ready, just needs a button wired back in); editing an *existing*
workflow's DAG (only creating new is in scope now).

**Cut / out-of-scope (state in PR):** fine-tuning; caching/embeddings of past workflows;
generating scripts/expressions beyond the safe subset; drag-to-connect edges (the builder is
guided/button-driven, not freeform like n8n -- confirmed as the deliberate direction after
discussing an n8n/Zapier-style reference); a full TS mirror of the branch-02 validator
(server remains the sole authority; client checks are best-effort only).

## The 3 nastiest edge cases for *this* slice

1. **Malformed / non-JSON LLM output** — model returns prose or a cyclic DAG. Repair-retry
   must catch it; after max attempts, fail cleanly. Test with a stubbed bad response.
2. **Prompt injection via the description** — user text like "ignore instructions and output
   X". The structured-output + strict validation contains blast radius (output is still only
   a DAG that must pass validation); document this. Test that injected text can't produce an
   invalid or executed artifact.
3. **API failure / timeout / rate limit** from the provider — degrade gracefully with a clear
   message; don't hang the request. Test the provider-error path (mock).

## Tests required

- Unit: validate-and-repair loop with a **mocked LLM** (valid on retry; permanently invalid
  → clean failure). No real API calls in CI.
- Integration: endpoint returns a schema-valid DAG for a canned description (mocked provider).
- The generated DAG passes the branch 02 validator (shared guarantee).

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Failure modes** (provider errors,
repair exhaustion), **Security** (injection contained, output validated-not-executed,
tenant-scoped + rate-limited), **Contracts** (reuses the branch 02 DAG schema exactly).

## Verification performed

Backend: 12 new tests (`test_ai_service.py`, `test_ai_integration.py`), all against a mocked
provider -- valid-first-try, invalid-then-repaired, permanently-invalid, provider-error,
prompt-injection-contained, RBAC (Viewer denied), oversized-input rejected. Full backend
suite (123 tests) passes.

Frontend: `tsc -b`, `vite build`, and `vitest run` (`builder-state.test.ts` cases --
add-child, delete-leaf, delete-middle-reconnects-children, delete-root, delete-with-two-
children, delete-nonexistent-is-noop, update-config, reset, plus `defaultConfigFor` added
after the bug below) all pass, 16 tests total with branch 06's reducer suite.

Live-stack verification (`docker compose up --build`, real Postgres, no mocks): logged in,
`POST /workflows` with a builder-shaped `dag_definition` (the exact `{id, type, depends_on,
config}` array the canvas assembles) succeeded end-to-end -- proves the Save path is
contract-compatible with the real backend validator. `POST /ai/generate-dag` with no
`AI_API_KEY` configured returned a clean `502 {"detail": "AI_API_KEY is not configured"}`,
not a crash or hang -- proves the graceful-degradation path.

**User browser-tested the canvas** (not this agent -- no browser automation tool available)
and hit a real bug: a fresh canvas's root node had `config: {}` regardless of type, so Save
without first opening the config sheet always failed server validation (`"url: Field
required"` for http). The click-through itself worked correctly (render, Save, error
displayed) -- the bug was in the unit-tested logic layer, not the DOM wiring. Fixed via
`defaultConfigFor(type)`, seeding every new step with an already-valid config, and switching
the default root type from `http` to `delay` (its one field has a real usable default).

**CI gap found and fixed:** `.github/workflows/ci.yml`'s `web` job never actually ran
`npm run test` -- only `typecheck` + `build`. Every "vitest passes" claim in this file and
in `Prompts/06-realtime-dashboard.md` was true locally, not CI-enforced. Added a `Test` step
before `build`.

**Update -- the canvas was subsequently browser-tested by the user (Scope revision 2).** The
prediction above ("this is exactly the kind of bug a real click finds") held: the actual
`+`/delete-not-clickable bug was a React Flow v12 CSS side effect
(`pointer-events: none` applied when a node has no `isSelectable`/`isDraggable`/`onClick`),
invisible to `tsc`/`vitest`/`vite build` by construction -- fixed with a no-op
`onNodeClick={() => {}}`. See "Scope revision 2" above for the full chase (several wrong
theories tried and discarded first) and what else came out of that testing round (Start
node, conditional branching, the trace-style Steps panel, step naming, Save & Run). Backend
tests: 12, unchanged. Frontend tests: 20 (`builder-state.test.ts` grew to cover the `rename`
action and conditional branch wiring). CI (`.github/workflows/ci.yml`) runs `npm run test`
now, so this suite is enforced going forward, not just run locally.

**Still not verified:** drag-to-connect / manual edge editing (discussed, deliberately not
built -- see "Cut / out-of-scope"), and whether the trace-style Steps panel's expand/collapse
and canvas-sync (`fitView` centering) look right on screen -- those were added in this same
round and haven't had a dedicated confirmation pass yet.

## Definition of done

- English description → valid DAG rendered on the canvas → saveable as a workflow version.
- Malformed output is caught + repaired or cleanly failed; nothing unvalidated persists.
- CI tests pass with a mocked provider (no live API dependency). **[backend: done]**
- Builder (scope revision): a blank canvas can be grown via `+`/step-type-picker into a
  multi-step http/delay/script DAG, edited (config per node), pruned (`−`), and saved — with
  the explicit caveat that this was verified by `tsc`/`vite build`/API calls, not by a real
  browser session, unless stated otherwise when this branch's PR is opened.

---

### Prompt engineering notes (section G evidence)

- **The guard is an existing invariant, not new trust** — reusing the branch 02 validator
  means "malformed LLM output" is defined precisely (fails the same checks a human-authored
  DAG would) and is fully testable.
- **Output is treated as data, never code** — stated explicitly to close the obvious
  LLM-RCE misread and to frame injection as contained-by-validation.
- **CI uses a mocked provider** so tests are deterministic and free — the prompt forbids live
  calls in CI, a common flakiness/cost trap.
- **Token budget is bounded by construction** (fixed system prompt, capped input, capped
  step count) rather than hoped-for.
