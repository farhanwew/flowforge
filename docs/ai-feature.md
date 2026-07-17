# AI Feature: Natural-Language → DAG Builder

Section G. A plain-English description becomes a **valid** DAG via an LLM, gated by the
same DAG validator the engine already uses (`app/engine/validator.py`) — no unvalidated DAG
is ever persisted. See [ADR 0003](./adr/0003-ai-feature.md) for why this feature (over
failure analysis / smart scheduling) and its addendum for the calling-convention decision
below.

## Endpoint

`POST /api/ai/generate-dag { description }` — Editor+, tenant-scoped, rate-limited (reuses
the branch 04 token-bucket limiter). Returns a validated draft `dag_definition`; nothing is
persisted here — saving is a separate call to the existing `POST /workflows` (branch 04).

## Provider: OpenAI-compatible transport, Anthropic model

Called via the `openai` Python SDK pointed at an OpenAI-compatible gateway (OpenRouter,
`https://openrouter.ai/api/v1`, model `anthropic/claude-sonnet-4.5` by default — see
`AI_BASE_URL`/`AI_MODEL`/`AI_API_KEY` in `.env.example`), using OpenAI-style function
calling rather than a provider-native SDK. The model choice (Claude) is unchanged from ADR
0003; only the transport changed, so the underlying model is swappable via config, not code.
See `app/ai/provider.py`.

`DagProvider` is a `Protocol` — the router and the generate-and-validate loop
(`app/ai/service.py`) depend on the interface, never the concrete
`OpenAICompatibleDagProvider`, so tests swap in a mock via
`app.dependency_overrides[get_dag_provider]`. No live API call happens in CI.

## Prompt engineering approach

- **System prompt** (`app/ai/prompts.py`) states the exact DAG JSON shape, the four step
  types and their per-type config, and the hard rules (unique ids, `depends_on` must
  reference existing ids, acyclic, conditional branch targets must declare
  `depends_on: [conditional_id]`).
- **Few-shot:** two examples (http→delay chain; http→conditional branching) rendered as
  text into the system prompt rather than simulated assistant tool-call turns — OpenAI-style
  chat APIs expect every `tool_calls` message to be followed by a matching `tool`-role
  response per call id, which hypothetical examples don't have. Text examples sidestep that
  turn-pairing requirement at no real cost to few-shot effectiveness.
- **Output contract:** OpenAI-style function calling
  (`tools=[{"type": "function", "function": {...}}]`, `tool_choice` forced to `emit_dag`) so
  the model returns schema-shaped JSON, never prose to parse.
- **Determinism:** `temperature=0` for structural consistency.

## Token-limit handling

- Input `description` capped at 2000 chars (422 on oversize) — the one open-ended part of
  the budget; everything else is fixed.
- System prompt + few-shots are small and constant — known, bounded cost per call.
- Repair-retry feedback is the validator's own error string, not an open-ended transcript —
  bounded by construction, not truncation logic.

## Malformed-output guards: generate → validate → repair-retry → fail clean

```mermaid
flowchart LR
    Gen["provider.generate()"] --> Val{"parse_and_validate()<br/>(branch 02, reused verbatim)"}
    Val -->|valid| Return["return draft DAG"]
    Val -->|invalid| Repair{"attempts left?"}
    Repair -->|yes| Gen
    Repair -->|no, exhausted| Fail422["422: DagGenerationExhaustedError"]
    Gen -->|provider itself fails| Fail502["502: AIProviderFailedError<br/>(not counted as a repair attempt)"]
```

The guard is **an existing invariant, not new trust**: "malformed LLM output" is defined
precisely as "fails the same checks a human-authored DAG would," and it's the identical
validator path `POST /workflows` already runs. A provider failure (timeout, rate limit,
malformed response) is deliberately *not* retried against the repair budget — retrying an
identical broken call wouldn't help, so it fails immediately as a distinct 502.

**Prompt injection:** the description is treated as inert data throughout — passed as a
plain string argument, never interpolated into anything executed. The system prompt states
this explicitly and instructs the model to still only ever call `emit_dag`, never comply
with embedded instructions. Containment is structural, not trust-based: even if a model
somehow complied with injected instructions, the output still has to pass
`parse_and_validate` — there is no path from "attacker text in the description" to anything
other than "a validated DAG or a clean failure." Tested in
`test_prompt_injection_in_description_is_passed_through_as_inert_data`.

**Output is data, never code**: the generated DAG is validated then rendered/saved; nothing
in the response is ever executed, matching the same "script steps run a sandboxed expression
evaluator, never arbitrary code" invariant the engine already holds — see
[`docs/engine.md`](./engine.md)'s "Sandboxed expression evaluation" section.

## Scope revision: an interactive builder, not just a static preview

The originally planned UI was AI-generate → **read-only** DAG preview → Save. Mid-session,
this was expanded to an **interactive builder**, then expanded again after a round of real
browser testing (below). This is explicitly **beyond spec section G**, taken on as an
intentional addition, not a requirement.

Current shape:

- **Start node** (canvas anchor, not a DAG step) — clicking it picks the trigger: Manual /
  Schedule (cron) / Webhook. Never reaches `dag_definition`; on Save, schedule and webhook
  are separate calls (`POST /workflows/{id}/schedules`, the rotate-secret endpoint) made
  *after* the workflow itself is created. See `lib/trigger-config.ts`.
- **Every step node** has `+` (http/delay/script: one button, opens a step-type dialog and
  appends a child) or, for `conditional`, **two** `+` buttons (if-true / if-false, each
  appending to the matching `config.if_true`/`if_false` array *and* setting the new step's
  `depends_on` to the conditional's id in one reducer action). `−` deletes a node,
  reconnecting its children to the deleted node's own parents ("skip-connect").
- **Steps panel**: a collapsible, trace-style tree (Langfuse-inspired) synced to the canvas
  — same `state.steps` array, indentation by depth, chevron per parent, branch labels, a
  per-type icon, and a one-line summary (not fake execution timing — this is an unsaved,
  never-run draft). Clicking either the canvas or the panel opens the config sheet,
  highlights both, and centers the canvas via React Flow's `fitView`.
- **Step naming and "Save & Run"** — an optional per-step display name, and a second save
  button that triggers a run immediately after saving.

The AI-generate entry point (textarea + Generate button) was **removed from the UI**
mid-session to reduce clutter while the manual builder was being fixed up — the backend
endpoint and the `useGenerateDag` hook are untouched and still fully functional, just not
currently wired to a button.

Client-side validation is deliberately **not** a full mirror of the branch-02 validator —
the server validator (via `POST /workflows`) remains the sole authority; a client-side bug
must never be able to persist an invalid DAG. This trades instant inline feedback for a
smaller, less drift-prone surface. Drag-to-connect / manual edge editing (an n8n-style
free-form canvas) was discussed and deliberately not built — this builder stays
guided/button-driven.

Frontend layer shape (`web/src/`): `lib/builder-state.ts` (a pure, dependency-free reducer —
same pattern as branch 06's `run-events.ts` — so add/delete/reconnect/rename logic is
directly unit-tested), `lib/dag-layout.ts` (dagre layout shared with branch 06's
`DagCanvas`), `lib/trigger-config.ts`, `components/BuilderStepNode.tsx` /
`TriggerStartNode.tsx` (canvas nodes), `components/BuilderStepList.tsx` (the tree panel),
`components/AddStepTypeDialog.tsx` (the step-type picker — a `Dialog`, not a popover; see
"the real bug" below), `components/StepConfigSheet.tsx` / `TriggerConfigSheet.tsx`,
`routes/WorkflowBuilderPage.tsx` (`/workflows/new`).

## Verification performed

Backend: 12 tests (`test_ai_service.py`, `test_ai_integration.py`) against a mocked
provider — valid-first-try, invalid-then-repaired, permanently-invalid, provider-error,
prompt-injection-contained, RBAC denial, oversized-input rejection. Full suite: 123 passing.

Frontend: `tsc -b` / `vite build` / `vitest run` all pass; 20 `lib/*.test.ts` cases total
(`builder-state.ts` covers add-child off the root anchor and off a real step, id-collision
no-op, conditional if-true/if-false wiring, delete-leaf, delete-middle-reconnects,
delete-root, delete-conditional-branch-target, delete-nonexistent-noop, update-config,
rename, reset, plus `defaultConfigFor`).

Live-stack (`docker compose up --build`, real Postgres, no mocks): `POST /workflows` with a
builder-shaped `dag_definition` succeeded end-to-end — the Save path is contract-compatible
with the real backend. `POST /ai/generate-dag` with no `AI_API_KEY` configured returned a
clean `502`, not a crash.

**The interactive canvas was manually browser-tested by the user** across several rounds
(not by this agent — no browser automation tool is available in this environment). First
pass surfaced a config-seeding bug (a brand-new step's `config: {}` failed server validation
immediately on Save) — fixed via `defaultConfigFor(type)`. A later, more consequential round
found that `+` and delete didn't work **at all** on the canvas once a node had more than one
child (branching). Several wrong theories were chased (drag swallowing the tap, dagre
spacing too tight causing sibling overlap — real but not *the* bug, stayed fixed, a
hand-rolled popover with a `document`-level `mousedown` listener — also real, replaced by a
centralized `AddStepTypeDialog`) before the actual root cause: **React Flow v12 sets
`pointer-events: none` on a node when it has no `isSelectable`/`isDraggable`/`onClick`** —
true here, since selection is handled manually via `selectedId` state, not React Flow's
built-in mechanism. Every button inside every node was silently unclickable at the CSS
level, regardless of which popover implementation was used. Fixed with a no-op
`onNodeClick={() => {}}` on `<ReactFlow>`. Confirmed working by the user afterward.

This is the clearest evidence yet for the "logic is unit-tested, DOM wiring wasn't verified"
caveat: `builder-state.ts`'s reducer logic was correct the whole time (still is, 20/20
tests) — the bug was entirely in a CSS side effect no unit test or `vite build` could catch.
Real-browser testing is not optional for this kind of UI; it found the one bug class that
static checks structurally cannot.

### CI gap found and fixed

Separately, `.github/workflows/ci.yml`'s `web` job only ran `typecheck` + `build` —
`npm run test` (vitest) was never actually wired into CI, on this branch *or* branch 06.
Every "vitest passes" claim in this doc and in `docs/realtime.md` was true locally but not
enforced by CI. Fixed: added a `Test` step (`npm run test`) to the `web` job, ordered before
`build` so a broken build can't mask a failing test. Retroactively noted in
`docs/realtime.md`.
