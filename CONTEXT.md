# FlowForge

A self-hosted platform where teams define, execute, monitor, and collaborate on automated
workflows in real time — a simplified blend of Zapier's workflow engine and GitHub Actions'
execution model.

## Language

**Tenant**:
An isolated organization boundary; all data is strictly scoped to one tenant. A user
belongs to exactly one tenant.
_Avoid_: account, org, company, workspace.

**User**:
A person who belongs to a tenant and acts with a role (Admin, Editor, Viewer).
_Avoid_: account, member.

**Workflow**:
A reusable automated process, defined as a DAG of steps. The stable thing a user names,
edits, and triggers; its definition lives in versions.
_Avoid_: pipeline, automation, job.

**Workflow Version**:
An immutable snapshot of a workflow's DAG definition. Versions are numbered strictly
monotonically; editing creates a new one. Rollback is copy-forward (a new version copying
an older definition), never mutation of history.
_Avoid_: revision, draft.

**Step**:
A single typed node in a workflow's DAG definition — an `http`, `script`, `delay`, or
`conditional` task, with its dependencies (`depends_on`). The *definition*, not an
execution.
_Avoid_: node, task, action, job.

**Run**:
A single execution of a specific workflow version, caused by a trigger. Has a lifecycle
status (pending → running → succeeded / failed / timed_out / cancelled).
_Avoid_: execution, instance, job, build.

**Step Run**:
The execution record of one step within one run — its status, attempts, timing, output.
Distinct from a Step (which is the definition). Lives in `run_steps`.
_Avoid_: task run, node execution.

**Trigger**:
The cause that starts a run: manual, schedule (cron), or webhook (HMAC-signed). A property
of *how* a run began (`trigger_type`).
_Avoid_: event, hook (except the specific webhook trigger).

**Schedule**:
A cron-expression-plus-timezone rule that triggers runs of a workflow on a recurring basis.
_Avoid_: cron job, timer.

**Execution Log**:
A high-volume, append-only line of output emitted during a step run, stored separately from
metadata (partitioned table). Distinct from the Step Run's structured status/outcome.
_Avoid_: event, trace, record.
