# Prompts — Index

Every feature in FlowForge started as a written prompt here *before* any code was written —
scope, constraints, and acceptance criteria decided by the author, then handed to Claude
Code to implement. This folder is the paper trail: read top to bottom for the build in the
order it actually happened. This doubles as the **"AI prompt" submission requirement** — see
the root [`README.md`](../README.md#ai-assisted-build-process).

**Read these two first** — every other file in this folder assumes them:

- [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md) — domain terms, conventions, and constraints
  every prompt inherits (tenancy model, RLS, tech stack decisions already locked).
- [`BUILD-PROTOCOL.md`](./BUILD-PROTOCOL.md) — the process rules: one feature branch per
  prompt, tests before merge, self-review before opening a PR.

## Two numbering styles, on purpose

Files `00`–`09` and `16`–`22` are **formal per-feature prompts** (`# NN — Title`, one per
spec section or major feature, each maps 1:1 to a feature branch and PR). Files `10`–`15`
and the second `10-viewer-step-detail.md` are **informal task-level plans** (`# Plan: ...`)
written for smaller, mid-stream UX fixes discovered during manual testing rather than
planned from the spec up front — hence the looser format and the numbering collision (both
`10-trigger-ux.md` and `10-viewer-step-detail.md` were in flight around the same point).
Files are never renamed after the fact — several source-code comments reference these exact
paths (e.g. `app/engine/expressions.py` -> `Prompts/13-builtin-modules.md`), so numbers are
stable identifiers, not a strict read order guarantee for `10`–`15`.

## Index

| File | Branch | What |
|---|---|---|
| [`00-walking-skeleton.md`](./00-walking-skeleton.md) | `feat/walking-skeleton` | Empty-but-real stack: Docker Compose, health check, CI skeleton, first migration |
| [`01-data-layer.md`](./01-data-layer.md) | `feat/data-layer` | Relational schema (tenants/users/workflows/versions/runs), RLS setup, migrations |
| [`02-dag-engine.md`](./02-dag-engine.md) | `feat/dag-engine` | DAG parse/validate/topo-sort, dependency-driven executor, retry+backoff, timeout |
| [`03-api-auth.md`](./03-api-auth.md) | `feat/api-auth` | JWT auth, RBAC (Admin/Editor/Viewer), tenant-scoped sessions |
| [`04-workflow-crud.md`](./04-workflow-crud.md) | `feat/workflow-crud` | Workflow CRUD, versioning/rollback, cursor pagination, rate limiting |
| [`05-triggers.md`](./05-triggers.md) | `feat/triggers` | Manual/cron/webhook triggers, shared enqueue path, HMAC signing |
| [`06-realtime-dashboard.md`](./06-realtime-dashboard.md) | `feat/realtime-dashboard` | SSE live execution status, DAG visualization, run history, health panel |
| [`07-ai-feature.md`](./07-ai-feature.md) | `feat/workflow-builder` | NL -> DAG generation via LLM function-calling, validated output, interactive canvas |
| [`08-workflow-completeness.md`](./08-workflow-completeness.md) | `feat/workflow-completeness` | Gaps found in manual testing: missing endpoints, edge cases |
| [`09-infra-ci-docs.md`](./09-infra-ci-docs.md) | `feat/infra-ci-docs` | Multi-stage Dockerfile, CI pipeline, architecture docs |
| [`10-trigger-ux.md`](./10-trigger-ux.md) | `feat/trigger-ux-conditional-builder` | Trigger UX polish, visual conditional builder, health panel polish |
| [`10-viewer-step-detail.md`](./10-viewer-step-detail.md) | (UX fix) | Step-detail popup for Viewer-role read-only DAG inspection |
| [`11-confirm-dialog.md`](./11-confirm-dialog.md) | (UX fix) | Replace native `confirm()` with a shadcn Dialog |
| [`12-webhook-ux.md`](./12-webhook-ux.md) | (UX fix) | Webhook trigger error handling and empty states |
| [`13-builtin-modules.md`](./13-builtin-modules.md) | (feature) | Plan for exposing `json`/`datetime`/`math`/`re`/`random` in script expressions — implementation bug fixed later in [`22`](./22-webhook-trigger-payload.md) |
| [`14-code-editor-pause-fix.md`](./14-code-editor-pause-fix.md) | (fix) | Python syntax highlighting in the script editor; a pause-schedule bug |
| [`15-conditional-operators.md`](./15-conditional-operators.md) | (feature) | More comparison operators for the visual conditional builder |
| [`16-ai-streaming-chat.md`](./16-ai-streaming-chat.md) | `feat/ai-streaming-chat` | Streaming chat panel for the AI DAG builder (replaces one-shot generation UX) |
| [`17-visual-code-toggle.md`](./17-visual-code-toggle.md) | `feat/visual-code-toggle` | Toggle between visual step editor and raw DAG JSON code view |
| [`18-pagination-row-actions.md`](./18-pagination-row-actions.md) | `feat/list-pagination-row-actions` | Cursor pagination and row actions across list views |
| [`19-tenant-activity-sse.md`](./19-tenant-activity-sse.md) | `feat/tenant-activity-sse` | Tenant-wide realtime list updates (not just single-run SSE) |
| [`20-httponly-refresh-cookie.md`](./20-httponly-refresh-cookie.md) | `feat/httponly-refresh-cookie` | Refresh token moved from `localStorage` to an HttpOnly cookie — fixes a rapid-refresh forced-logout bug |
| [`21-docker-image-publish.md`](./21-docker-image-publish.md) | `main` (infra-only) | GHCR image publish workflow, dual build-or-pull `docker-compose.yml` |
| [`22-webhook-trigger-payload.md`](./22-webhook-trigger-payload.md) | `main` (hardening pass) | Webhook payload threaded into expressions as `trigger`, `simpleeval` module-sandbox fix, log ordering, AI prompt hardening, CI buildx fix |

Also present but not itself a prompt: [`review/full-codebase-audit`](../REVIEW.md) — a
full-codebase self-review pass (PR into `main`), logged in [`REVIEW.md`](../REVIEW.md) at
the repo root rather than here, since it's the spec's required code-review deliverable
(section F), not a new-feature prompt.
