# 16 — AI Streaming Chat Panel

**Branch:** `feat/ai-streaming-chat`
**Depends on:** 07 (AI NL→DAG generation endpoint), 06 (React Flow DAG canvas)
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [docs/ai-feature.md](../docs/ai-feature.md)

## What

A chat-style UI panel in the workflow builder that streams AI reasoning in real time,
generates DAGs in the background, and renders step summaries with markdown formatting.

User types a plain-English description → reasoning streams token-by-token via SSE →
DAG is generated and validated → user clicks "Apply to Canvas" to load the steps into
the interactive builder.

If the panel is closed mid-generation, the request keeps running and the completed
result appears as a persistent toast notification with an "Apply" action.

## Decisions (locked)

1. **Two-step generation (reasoning → DAG):** The model first produces a step-by-step
   reasoning analysis (plain text, streamed via SSE), then the DAG is generated in a
   separate call. The reasoning is shown to the user as a collapsible "Show reasoning"
   section with markdown formatting. Controlled by `AI_ENABLE_REASONING=true` (env var);
   setting it to `false` falls back to a single direct-to-DAG call.
2. **SSE for streaming, not POST-polling:** `POST /api/ai/reason-stream` returns `text/event-stream`
   chunks of reasoning text. The frontend uses `@microsoft/fetch-event-source` (already
   a production dependency from branch 06's run-logs SSE) with `openWhenHidden: true`
   so the stream survives panel close.
3. **Panel always mounted, slide-in/out with CSS:** The panel lives in a `position: fixed`
   div with `translate-x-full` → `translate-x-0` transition. It is never unmounted,
   so the streaming SSE connection and mutation state survive panel close. This enables
   background generation without lifting state to the parent.
4. **Background completion → sonner toast:** If the panel is hidden when generation
   completes, a `sonner` toast appears: "AI generated N steps — [Apply]". Clicking
   "Apply" loads the DAG onto the canvas identically to clicking "Apply to Canvas" in
   the open panel.
5. **Markdown rendering for reasoning text:** A lightweight inline renderer handles
   `**bold**`, `` `inline code` ``, `- bullet`, `1. numbered`, and `### heading`.
   No heavy markdown library — the reasoning is typically structured plain text,
   and full CommonMark support would add ~200KB to the bundle for no material benefit.
6. **Structured output via function calling, not `text.format`:** The DAG generation
   step continues using OpenAI-style function calling (`tool_choice` forced to `emit_dag`)
   rather than `response_format` with a Pydantic schema — this works across providers
   (OpenRouter, Claude, GPT) while `json_schema` strict mode is GPT-specific.
7. **Expression syntax taught in prompts:** The system prompt and few-shot examples
   explain that conditional/script expressions use dot notation
   (`steps.<id>.output.<field>`), available functions (`len`), and built-in modules
   (`json`, `datetime`, `math`, `re`, `random`). The few-shot inventory example was
   changed from `"expression": "count > 10"` (invalid — `count` is an invented variable)
   to `"expression": "len(steps.check_inventory.output.body) > 10"`.
8. **No new dependencies:** Reasoning streaming uses the existing `openai` SDK with
   `stream=True`. Frontend uses `@microsoft/fetch-event-source` (already present) and
   `sonner` (already present). No `react-markdown`, no `@ai-sdk/react`.

## Implementation

### Backend

| File | What |
|------|------|
| `config.py` | `ai_timeout_seconds=60`, `ai_enable_reasoning=True` |
| `prompts.py` | `REASONING_SYSTEM_PROMPT`, expression syntax rules in `SYSTEM_PROMPT`, updated few-shot example |
| `provider.py` | `reason_stream()` — async generator yielding text chunks via `stream=True` |
| `service.py` | `generate_and_validate()` accepts optional `reasoning` param (skip internal reason() call) |
| `schemas.py` | `GenerateDagRequest.reasoning: str \| None` |
| `router.py` | `POST /api/ai/reason-stream` — SSE endpoint; `generate_dag` passes `body.reasoning` |

Flow:
```
POST /api/ai/reason-stream { description }
  → SSE chunks: "Step 1: Fetch...", "Step 2: Wait...", "[DONE]"

POST /api/ai/generate-dag { description, reasoning: "<accumulated text>" }
  → { dag_definition: {...}, reasoning: "<text>" }
```

### Frontend

| File | What |
|------|------|
| `AiChatPanel.tsx` | Streaming SSE → markdown rendering → step summary list → Apply button |
| `useAiGenerateDag.ts` | Mutation accepts `{ description, reasoning? }` |
| `WorkflowBuilderPage.tsx` | Panel always mounted (`open` prop), `onGenerateComplete` → `toast()`, edit-mode save stays on builder |

### Components

**`AiChatPanel`** props: `open`, `onClose`, `onApplyDag`, `onGenerateComplete`

Internal state machine:
```
idle → streaming (SSE reasoning chunks arriving) → generating (POST generate-dag) → done (DAG ready)
                                                                                    → error (displayed inline)
```

The panel manages `streamAbortRef` to clean up SSE on unmount.

**`StreamMarkdown`** component: parses reasoning text line-by-line, producing
`strong`, `code`, and properly indented bullet/numbered items.

**`StepSummaryList`** component: renders each generated step as a row with
index number, type icon, monospace ID, and type badge.

## Tests required

- [ ] Backend unit: stream provider returns chunks correctly
- [ ] Backend unit: `reason_stream()` raises `ProviderError` on API failure
- [ ] Backend integration: SSE endpoint streams text and terminates with `[DONE]`
- [ ] Backend integration: `generate_dag` with pre-computed reasoning skips internal `reason()` call
- [ ] Frontend unit: `StreamMarkdown` renders bold, code, bullets, headings correctly
- [ ] Frontend unit: `StepSummaryList` renders steps with icons and badges

Existing tests that must still pass:
- `test_ai_service.py` (8 tests — validate-and-repair loop, reasoning toggle)
- `test_ai_integration.py` (5 tests — RBAC, error mapping, input validation)

## Verification

- [ ] `POST /api/ai/reason-stream` streams reasoning chunks (test with curl)
- [ ] `POST /api/ai/generate-dag` with `reasoning` field produces valid DAG
- [ ] Panel opens via ✨ button in header, closes via X
- [ ] Reasoning streams in real time (visible token-by-token)
- [ ] "Show reasoning" expands/collapses markdown-formatted text
- [ ] Step summary list shows step IDs, types, and icons
- [ ] "Apply to Canvas" loads DAG, auto-fills name if empty, panel closes
- [ ] Close panel mid-generation → toast appears on completion → "Apply" loads DAG
- [ ] Save after AI apply stays on builder page (edit mode)
