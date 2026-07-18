# FlowForge Technical Test — Build Protocol

## Source of Truth

`APP_DETAILS.md` is the authoritative spec — read it **fully first**, before writing
anything. It covers 7 sections (A–G): DAG engine, multi-tenant REST API, real-time
dashboard, data layer, infra, code quality, and one AI-powered feature. Don't rely
on this file's summary; the details doc wins on any conflict.

## What "done well" means here

For every component, before calling it finished, account for these — not as a
persona, just as the actual work:

- **Edge cases**: empty/malformed DAGs, cycles, orphan nodes, concurrent runs,
  partial failures mid-execution, timeout-during-retry, tenant isolation leaks.
- **Scale-appropriate design**: high-volume logs vs. low-volume metadata (separate
  stores), connection pooling, N+1 queries, WebSocket fan-out under load.
- **Security**: JWT expiry/refresh, RBAC enforced at the API layer (not just UI),
  input validation, webhook signature verification, SQL injection, tenant scoping
  on *every* query.
- **Integration**: define the contracts between engine / API / real-time / data
  layers before implementing them.

> **Key judgment call**: this is a **4-day MVP take-home**, not a Google-scale
> system. For each concern above, decide explicitly: **implement now / stub with a
> comment / document as out-of-scope**, and state why. Over-engineering wastes the
> budget as much as under-engineering fails the spec.

## Workflow — plan before you build

Do NOT one-shot this. Work in phases and **pause for my feedback** at each gate.

**Phase 0 — Understand & align**
1. Read `APP_DETAILS.md` end to end.
2. List ambiguities, missing constraints, or decisions the spec leaves open.
3. Ask me clarifying questions. Surface assumptions instead of guessing.

**Phase 1 — Plan (get my approval before coding)**
Produce `PLAN.md` covering:
- **Tech stack** + one-line rationale each (fit for 4-day MVP, not resume-driven).
- **Architecture sketch**: how A–G connect; key interfaces/contracts.
- **Data model**: schema for tenants/users/versions/runs + the separate log store.
- **Scope decisions**: fully built vs. stubbed vs. cut, with reasoning.
- **Risk register**: top 5 things most likely to break or eat time + mitigations.
- **4-day sequencing**: what ships each day; walking-skeleton first.
Wait for my sign-off.

**Phase 2 — Build in vertical slices**
- Thin end-to-end walking skeleton before deepening any one section.
- Feature branch + small, reviewable commits (per section F).
- After each slice, run the review pass below and report findings.

**Phase 3 — Review & harden**
- Self-authored PR with a real review (not "LGTM").
- Tests: unit + integration + e2e as F requires.
- Complete `REVIEW.md` (the provided flawed snippet) and `README.md`.

## Review pass (run per component, apply contextually)

Before calling a slice done:
- [ ] **Correctness**: happy path + the 3 nastiest edge cases for *this* component.
- [ ] **Failure modes**: on error/timeout/partial state — recoverable?
- [ ] **Security**: authz server-side? Tenant scoping on every query? Input validated?
- [ ] **Data**: any N+1? Ran `EXPLAIN` on hot queries? Indexes where they matter?
- [ ] **Contracts**: does this break assumptions other components make?
- [ ] **Tests**: does a test actually fail if I break the core behavior?
- [ ] **Scope sanity**: MVP-right amount of engineering, or gold-plating?

Skip a check *explicitly* (one-line reason) when it doesn't apply.

## Interaction rules

- Flag every non-trivial assumption before acting on it.
- On a tradeoff, show options + your recommendation — don't silently pick.
- Prefer simple, working solutions over clever/over-abstracted ones.
- If you're drifting from the spec or the 4-day budget, say so and re-plan.

---