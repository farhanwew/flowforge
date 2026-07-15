# Code Review

> Review of the deliberately flawed snippet provided as part of the FlowForge take-home
> (section F). Written as feedback on a teammate's pull request: grouped by severity,
> most-critical first, each finding with the concrete problem, why it matters, and a
> suggested fix.
>
> ⚠ **PENDING** — waiting on the flawed code snippet from the evaluator ("provided
> separately"). Fill each section against the real snippet; delete this note when done.

**File under review:** `<path/to/snippet>`
**Summary verdict:** _<Approve / Request changes / Comment>_ — _<one-line reason>_

---

## 🔴 Critical (must fix before merge — security / data loss / correctness)

**1. <Title> (line X)**
- **Problem:** <what's wrong>
- **Impact:** <why it matters — e.g. cross-tenant leak, RCE, SQL injection>
- **Fix:** <concrete suggested change>

<!-- Watch for: SQL injection / string-built queries, missing tenant scoping,
     auth/authz gaps, secrets in code, unvalidated input, unsafe eval/exec. -->

---

## 🟠 High (should fix — performance / reliability / significant bugs)

**2. <Title> (line X)**
- **Problem:** …
- **Impact:** …
- **Fix:** …

<!-- Watch for: N+1 queries, in-app pagination over full result sets, missing
     error handling, race conditions, unbounded resource use, blocking I/O. -->

---

## 🟡 Medium (worth fixing — maintainability / minor correctness)

**3. <Title> (line X)**
- **Problem:** …
- **Fix:** …

<!-- Watch for: missing input validation, SELECT *, magic numbers, no timeouts,
     poor separation of concerns, missing tests for the core behavior. -->

---

## 🔵 Nitpicks (non-blocking — style / naming / docs)

- <e.g. non-descriptive variable names>
- <e.g. missing type hints / docstrings>
- <e.g. inconsistent formatting — should be auto-handled by the linter>

---

## What's good (call out the positives too)

- <something the author did well — keeps the review balanced and collaborative>

---

## Closing note

<1–2 sentences: overall assessment, what blocks merge, offer to pair. Keep the tone
constructive — this is a teammate's PR, not a gotcha exercise.>
