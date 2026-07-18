# Infrastructure design — production on AWS

> Spec section E asks for a brief infra design doc for a production AWS/GCP deployment,
> separate from the local Docker Compose stack described in
> [`deployment.md`](./deployment.md) (which only covers building/publishing images to GHCR).
> This is deliberately **not built** — the interview scope is the local stack — but the
> design below is what changes and why, chosen for concreteness (AWS) over an abstract
> "any cloud" description.

## Diagram

```text
                                   Route 53 (DNS)
                                        |
                                   CloudFront (CDN)
                                   /            \
                     S3 (static web build)   ALB (HTTPS, api.flowforge.example)
                                                    |
                                        +-----------+-----------+
                                        |                       |
                              ECS Fargate: api           ECS Fargate: worker
                              (autoscale on CPU +        (autoscale on queued-run
                               ALB request count)         depth via custom CloudWatch
                                        |                  metric, see below)
                                        +-----------+-----------+
                                                    |
                                     RDS PostgreSQL 16 (Multi-AZ,
                                     read replica for reporting queries)
                                                    |
                                     Secrets Manager (DB creds, JWT
                                     secret, AI API key) -- injected
                                     as ECS task secrets, never in
                                     the image or task definition env
```

## Component choices

| Local (this repo) | AWS equivalent | Why |
|---|---|---|
| `web` container (nginx serving the Vite build) | S3 + CloudFront | Static SPA build has no server-side logic to run — S3+CDN is cheaper and scales infinitely without a compute fleet, versus keeping it on ECS just to serve static files. |
| `api` container | ECS Fargate service behind an ALB | No servers to patch; scales on request count/CPU. Fargate over EC2-backed ECS/EKS — this workload doesn't need custom AMIs, GPU, or k8s-specific tooling, and Fargate's per-task billing fits bursty interview-demo-scale traffic better than always-on EC2 capacity. |
| `worker` container | Separate ECS Fargate service, same image, different entrypoint (as today) | Decoupled scaling from `api` — run volume and request volume don't correlate, so they shouldn't share an autoscaling policy. |
| `db` (Postgres in Compose) | RDS PostgreSQL, Multi-AZ | Managed failover, automated backups/PITR, and patching, instead of operating Postgres ourselves. Multi-AZ specifically because Postgres is also the run queue (`SKIP LOCKED`) and the SSE pub/sub bus (`LISTEN`/`NOTIFY`) — see [ADR 0002](./adr/0002-execution-model.md) — so DB downtime stops runs *and* live dashboards, not just reads. |
| GHCR (`ghcr.io/farhanwew/flowforge-*`) | Amazon ECR | Keeps image pulls inside the AWS network (lower latency, no public registry dependency for a production pull); `docker-publish.yml`'s `docker/build-push-action` step would just point at an ECR login instead of GHCR — the dual build-or-pull `docker-compose.yml` pattern (see [`deployment.md`](./deployment.md)) is unaffected. |
| `.env` file | AWS Secrets Manager, referenced as ECS task secrets | Never bake `JWT_SECRET_KEY`/`DATABASE_URL`/`AI_API_KEY` into the image or a plaintext task-definition env var; ECS resolves secrets at task-start from Secrets Manager, and rotation doesn't require a redeploy. |

## Load balancing & auto-scaling

- **ALB** in front of the `api` ECS service only (the `worker` service has no inbound HTTP
  traffic — it polls the DB for claimable runs, so it needs no load balancer, just outbound
  access to RDS).
- **`api` autoscaling**: target-tracking on ALB `RequestCountPerTarget` plus a CPU
  floor — the API is mostly I/O-bound (DB queries, SSE connections held open), so request
  count is the more meaningful signal than CPU alone.
- **`worker` autoscaling**: target-tracking on a **custom CloudWatch metric** — count of
  `runs` rows in `status = 'queued'`, published by a small periodic Lambda (or by the worker
  itself on each poll cycle) — not CPU. `SELECT ... FOR UPDATE SKIP LOCKED` already makes
  concurrent worker replicas safe (no double-claim), so this scales runners directly against
  the actual backlog instead of a proxy metric.
- **RDS read replica**: the 24h health-panel aggregate queries and run-history list reads
  are read-heavy and latency-tolerant relative to the write path (run/step status updates,
  which must stay on the primary) — routing them to a replica keeps the primary's connection
  pool free for the write-heavy claim/execute/notify loop.

## What stays identical to local

The application code, migrations, and Docker images are unchanged — the same
multi-stage `backend/Dockerfile` and `web/Dockerfile` that run in Compose run in ECS Fargate
unmodified. This is the point of the 12-factor/env-var-configured design already in place
(`app/config.py`'s `Settings`): promoting from local Compose to AWS is an infrastructure
change, not a code change.

## Not done here (would do with more time)

- Terraform/CDK for the above (currently a diagram + rationale, not IaC).
- A CI stage that deploys to ECS on merge to `main` (currently CI only builds/tests/publishes
  images — see `.github/workflows/`).
- WAF in front of the ALB and VPC-level network segmentation (private subnets for RDS/ECS,
  public only for the ALB) — assumed but not diagrammed above for brevity.
