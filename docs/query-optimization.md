# Query Optimization — Run History Hot Query

The dashboard's run-history view is the highest-traffic read in the system: for
a given workflow, fetch its most recent runs, newest first, paginated. This is
exactly the query pattern `Prompts/01-data-layer.md` calls out for an
EXPLAIN-proven optimization.

## The query

```sql
SELECT id, status, started_at FROM runs
WHERE tenant_id = :tenant_id
  AND workflow_id = :workflow_id
ORDER BY started_at DESC
LIMIT 20;
```

## The index

```sql
CREATE INDEX ix_runs_tenant_workflow_started
ON runs (tenant_id, workflow_id, started_at);
```

Composite, in this column order: `tenant_id` and `workflow_id` are the
equality filters (every query has both — tenant scoping is mandatory, and the
dashboard is always viewing one workflow's history), `started_at` is the sort
key. This lets Postgres walk the index directly in the already-sorted order
and stop after 20 rows, instead of reading everything and sorting.

## Methodology

Seeded 50,000 synthetic `runs` rows for one workflow (`generate_series`,
randomized `status`/`started_at` over a 90-day window) to get a realistic
volume — at seed-script scale (a handful of rows) the planner sequential-scans
regardless of indexes, which would make a before/after comparison meaningless.
Ran `EXPLAIN (ANALYZE, BUFFERS)` with the index dropped, then recreated it and
ran the identical query again. Synthetic data was truncated afterward; this
document is the durable record.

## Before — no index (sequential scan)

Setup:

```sql
DROP INDEX ix_runs_tenant_workflow_started;
ANALYZE runs;
```

Same query, run against the index-less table:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, status, started_at FROM runs
WHERE tenant_id = '6db86873-b22d-4500-8a35-1055cd957be5'
  AND workflow_id = 'd04fd478-7fd4-495d-bd93-e03d058de34a'
ORDER BY started_at DESC
LIMIT 20;
```

```
Limit  (cost=2900.48..2900.53 rows=20 width=28) (actual time=9.083..9.085 rows=20 loops=1)
  Buffers: shared hit=823
  ->  Sort  (cost=2900.48..3025.48 rows=50000 width=28) (actual time=9.081..9.082 rows=20 loops=1)
        Sort Key: started_at DESC
        Sort Method: top-N heapsort  Memory: 27kB
        Buffers: shared hit=823
        ->  Seq Scan on runs  (cost=0.00..1570.00 rows=50000 width=28) (actual time=0.008..5.108 rows=50000 loops=1)
              Filter: ((tenant_id = '...'::uuid) AND (workflow_id = '...'::uuid))
              Buffers: shared hit=820
Planning Time: 0.620 ms
Execution Time: 9.227 ms
```

Every row is read and filtered (`Seq Scan`, 50,000 rows), then all matching
rows are sorted in memory to find the top 20 (`Sort`, top-N heapsort). 823
buffer accesses, 9.227ms execution.

## After — with the composite index (backward index scan)

Setup:

```sql
CREATE INDEX ix_runs_tenant_workflow_started
ON runs (tenant_id, workflow_id, started_at);
ANALYZE runs;
```

Identical query, run again:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, status, started_at FROM runs
WHERE tenant_id = '6db86873-b22d-4500-8a35-1055cd957be5'
  AND workflow_id = 'd04fd478-7fd4-495d-bd93-e03d058de34a'
ORDER BY started_at DESC
LIMIT 20;
```

```
Limit  (cost=0.41..2.16 rows=20 width=28) (actual time=0.031..0.097 rows=20 loops=1)
  Buffers: shared hit=20 read=3
  ->  Index Scan Backward using ix_runs_tenant_workflow_started on runs  (cost=0.41..4354.35 rows=50000 width=28) (actual time=0.030..0.094 rows=20 loops=1)
        Index Cond: ((tenant_id = '...'::uuid) AND (workflow_id = '...'::uuid))
        Buffers: shared hit=20 read=3
Planning Time: 0.881 ms
Execution Time: 0.143 ms
```

The planner walks the index **backward** (since `started_at DESC` matches the
index's natural ascending order read in reverse), filters on the leading
columns via `Index Cond`, and stops the moment it has 20 rows — no separate
sort step, no full scan.

## Result

| Metric | Before | After | Improvement |
|---|---|---|---|
| Plan | Seq Scan + Sort | Index Scan Backward | — |
| Buffer accesses | 823 | 23 (20 hit + 3 read) | ~36x fewer |
| Execution time | 9.227 ms | 0.143 ms | ~65x faster |

At 50k rows this is already a meaningful difference for a hot, frequently-hit
query; the gap widens as run history grows — the sequential scan's cost scales
linearly with table size, while the index scan's cost stays close to constant
for a fixed page size.

## Addendum (branch 04) — keyset cursor pagination changes the sort key

`GET /workflows/{id}/runs` (`Prompts/04-workflow-crud.md`) paginates this same
hot query, but with an important correction: **`started_at` is nullable and
non-unique** (pending runs have no `started_at`; two runs can share a
timestamp), so a keyset cursor built on it alone can silently skip or
duplicate rows across pages. The cursor instead orders by
**`(created_at DESC, id DESC)`** — `created_at` is `NOT NULL` and monotonic,
`id` is the unique tiebreaker. This needs its own index (migration 0005):

```sql
CREATE INDEX ix_runs_tenant_workflow_created
ON runs (tenant_id, workflow_id, created_at, id);
```

The keyset predicate for "older than the last row on the previous page":

```sql
SELECT * FROM runs
WHERE tenant_id = :tenant_id AND workflow_id = :workflow_id
  AND (created_at < :cursor_created_at
       OR (created_at = :cursor_created_at AND id < :cursor_id))
ORDER BY created_at DESC, id DESC
LIMIT :limit + 1;
```

Verified with `EXPLAIN (ANALYZE, BUFFERS)` against ~20,000 synthetic rows for
one workflow (seeded via `generate_series`, truncated afterward):

```
Limit  (cost=0.41..2.96 rows=21 width=144) (actual time=0.020..0.026 rows=21 loops=1)
  Buffers: shared hit=6
  ->  Index Scan Backward using ix_runs_tenant_workflow_created on runs  (cost=0.41..2423.36 rows=19994 width=144) (actual time=0.019..0.024 rows=21 loops=1)
        Index Cond: ((tenant_id = '...'::uuid) AND (workflow_id = '...'::uuid))
        Buffers: shared hit=6
Planning Time: 1.229 ms
Execution Time: 0.084 ms
```

6 buffer hits, 0.084ms — the composite `(tenant_id, workflow_id, created_at,
id)` index is walked backward directly in cursor order, same shape as the
`started_at` index above, just on the corrected sort key. `GET /workflows`
rides an analogous `ix_workflows_tenant_created (tenant_id, created_at, id)`
index for the same reason.
