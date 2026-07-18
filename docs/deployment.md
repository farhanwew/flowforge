# Docker image build/publish

Every image FlowForge runs (`api`/`worker` share one, plus `web`) can either be built locally
from source or pulled pre-built from GHCR — the same `docker-compose.yml` supports both, no
separate compose file needed. See
[`Prompts/21-docker-image-publish.md`](../Prompts/21-docker-image-publish.md) for the full
design rationale.

## Build vs. pull, from the same compose file

Every buildable service in `docker-compose.yml` has **both** a `build:` and an `image:` key:

```yaml
api:
  build: ./backend
  image: ${REGISTRY:-ghcr.io/farhanwew/flowforge}-backend:${IMAGE_TAG:-latest}
```

Docker Compose treats these as two independent instructions, not a conflict:

- `docker compose build` (or `up --build`) — builds from `build:`'s Dockerfile/context and
  tags the result with `image:`'s name. This is the existing dev workflow, unchanged.
- `docker compose pull` — fetches `image:`'s name from the registry instead, no build step at
  all. Follow with a plain `docker compose up` (no `--build`) to run the pulled images.

`api` and `worker` resolve to the **same** image name — they're both built from
`./backend`'s single Dockerfile; `worker` just overrides the entrypoint to run the poll loop
instead of `uvicorn`. Pulling/building once covers both.

## Local build script

```bash
./scripts/build-images.sh          # build only, tag as ghcr.io/farhanwew/flowforge-{backend,web}:latest
./scripts/build-images.sh --push   # build, then push (needs `docker login ghcr.io` first)
```

Push is opt-in and separate from build on purpose — running the script without `--push` can
never publish anything by accident.

## CI publish (`.github/workflows/docker-publish.yml`)

Builds and pushes both images to GHCR on every push to `main`, plus a manual
`workflow_dispatch` trigger for re-publishing without a new commit. Uses the repo's own
`GITHUB_TOKEN` (via `permissions: packages: write`) to authenticate to `ghcr.io` — no extra
secret to configure. Each image gets two tags: `:latest` and `:<commit-sha>`, so a specific
past build stays pullable even after `latest` moves on.

Runs as a separate workflow from `ci.yml`, not a job appended to it — publishing an image is
a deploy-adjacent action with its own permission scope (`packages: write`), and keeping it
separate means a docs-only or feature-branch push never triggers a GHCR push at all (this
workflow only fires on `main`).

## `REGISTRY`/`IMAGE_TAG` overrides

Both are read from the environment with fallbacks (`ghcr.io/farhanwew/flowforge` /
`latest`), so a fork or a different tag can be used without editing `docker-compose.yml`:

```bash
REGISTRY=ghcr.io/someoneelse/flowforge IMAGE_TAG=v1.2.3 docker compose pull
```
