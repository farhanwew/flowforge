# 09 — Infrastructure, CI & Docs

**Branch:** `feat/infra-ci-docs`
**Depends on:** all prior branches (this packages + documents the whole system), including
the new 08 — Workflow Management Completeness phase
**Renumbered from 08 to 09** to make room for `08-workflow-completeness.md` — closing real
backend-ready/UI-missing gaps (rollback, per-step run history, execution log writing, edit,
retry/timeout config) found by manual review after branch 07, ahead of this infra/docs pass.
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md)

## Goal

Make the system runnable anywhere with one command, gate quality in CI, and produce the
required documents: infra design (portable-first), `REVIEW.md`, and `README.md`.

## Spec basis

Section E (Dockerfile multi-stage, docker-compose for the whole stack, CI that lints/tests/
builds/produces an artifact, infra design doc) + Section F (`REVIEW.md`, `README.md`).

## Decisions (locked)

- **CI:** GitHub Actions. **Portability:** cloud-agnostic 12-factor — config via env vars,
  Postgres the only stateful dependency, stateless services, same images run on a private
  machine / VPS / any container platform. **Infra doc:** portability is the thesis; AWS is a
  worked example (GCP one-liner equivalent).

## Deliverables

### Real / runnable (the star — "deploy anywhere, including your machine")
- **Multi-stage Dockerfile** for the backend: builder stage → slim runtime, **non-root**
  user, no build tools in the final image.
- **Frontend build** → static assets served by nginx (its own small image).
- **`docker-compose.yml`** spinning up the entire stack: `db` (Postgres), `api` (FastAPI),
  `worker` (engine + scheduler), `web` (nginx static). Healthchecks + `depends_on`
  conditions. (No broker — Postgres is queue + pub/sub per ADR 0002.)
- **`.env.example`** documenting every config var; nothing hardcoded, no secrets in images.

### CI — quality gates on every push/PR, merge-gated (three-layer model)
- **Pre-commit config:** ruff format + prettier, quick lint, secret scan (gitleaks).
- **CI jobs (fail-fast, cheap first):**
  1. lint + format check (ruff, eslint, prettier --check) — parallel
  2. type check (mypy, tsc)
  3. security: dependency audit (pip-audit, npm audit), SAST (bandit), secret scan
  4. tests (pytest + vitest/playwright)
  5. build: Docker images build; **push to GHCR = the deployable artifact**
- **Branch protection note** in README: `main` requires green CI + PR review before merge.

### Paper docs
- **`docs/infra-design.md`** — "cloud-agnostic by design" headline; a diagram; then the AWS
  mapping (ALB → ECS Fargate API+worker scaled independently → RDS Postgres Multi-AZ →
  Secrets Manager → CloudWatch), a one-line GCP equivalent (Cloud Run + Cloud SQL), and where
  scale-path pieces (Redis, ClickHouse/S3) slot in. Explains load balancing, auto-scaling,
  managed services.
- **`REVIEW.md`** — ⚠ **DECISION PENDING: requires the deliberately flawed code snippet
  ("provided separately" per section F). Not yet supplied.** When provided: review it as a
  teammate's PR — correctness, security, performance, tests, style — grouped and prioritized,
  with concrete suggested fixes.
- **`README.md`** — setup instructions (`docker compose up`), architecture overview (link the
  ADRs), and a **trade-offs / what-I'd-improve-with-more-time** section (name the stubs and
  scale paths recorded across all branch prompts).

## Scope — build / stub / cut

**Build now:** everything under Deliverables except `REVIEW.md` (pending snippet).

**Stub with comment:** CI deploy step (no real environment) — build+push artifact only,
`# TODO: deploy job wired to a target`. Matrix testing across versions (`# TODO`).

**Cut / out-of-scope (state in README):** actual cloud deployment, IaC (Terraform),
canary/blue-green — documented as "with more time," consistent with the paper-only infra doc.

## The 3 nastiest edge cases for *this* slice

1. **Fresh-clone reproducibility** — `git clone` → `cp .env.example .env` → `docker compose
   up` must work with zero hidden local state. Test on a clean checkout.
2. **Secrets leakage** — no JWT/LLM keys baked into images or committed; `.env` gitignored;
   secret scan green. Verify.
3. **Startup ordering** — api/worker must wait for a *ready* Postgres (healthcheck), and
   migrations must run before the app serves. Define the entrypoint order.

## Tests required

- CI itself is the test surface: the pipeline runs green on a clean branch.
- A smoke test that `docker compose up` reaches a healthy state (compose healthchecks pass).

## Review pass

Run the `_SHARED-CONTEXT.md` checklist. Emphasis: **Scope sanity** (paper design stays
paper; don't build Terraform), **Security** (no secrets in images, non-root container),
**Contracts** (README trade-offs section must reflect the real stubs/cuts from every branch).

## Definition of done

- `docker compose up` from a clean clone brings up the full stack, healthy.
- CI green: lint, format, type, security, tests, build+push artifact.
- `docs/infra-design.md` + `README.md` complete; `REVIEW.md` done once the snippet arrives.

---

### Prompt engineering notes (section G evidence)

- **Portability is framed as the design thesis, with AWS as a worked example** — satisfying
  section E's literal "draw it on AWS/GCP" while scoring the higher-order operational point.
- **Quality gates are specified as an ordered, fail-fast pipeline** rather than "add CI," so
  the build session gets cheap-checks-first economics right.
- **The pending REVIEW.md is explicitly flagged, not guessed** — the flawed snippet is an
  external input; inventing one would fabricate the exercise.
- **Reproducibility is a named, tested edge case** (clean-clone `up`), the most common
  "works on my machine" failure for a take-home reviewer.
