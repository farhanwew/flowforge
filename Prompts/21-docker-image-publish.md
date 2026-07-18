# 21 — Docker Image Build/Publish (GHCR)

**Branch:** `main` (directly — infra-only, no app code touched)
**Depends on:** none
**Prerequisite read:** [`_SHARED-CONTEXT.md`](./_SHARED-CONTEXT.md), [docs/deployment.md](../docs/deployment.md)

## What

Every FlowForge image (`api`/`worker` share one build, `web` separate) can now be built
locally from source **or** pulled pre-built from GHCR, from the same `docker-compose.yml` —
no second compose file. Plus a GitHub Actions workflow that publishes both images to GHCR on
every push to `main`.

## Decisions (locked)

1. **One compose file, both `build:` and `image:` on each service.** Considered a separate
   `docker-compose.prod.yml` (build-free, image-only override file) — rejected as unnecessary
   indirection. Compose already treats `build:` + `image:` together as "build, then tag with
   this name" — `docker compose build` uses the Dockerfile, `docker compose pull` fetches the
   registry image instead, and neither has to know about the other.
2. **`api` and `worker` resolve to the same image name.** They're both built from
   `./backend`'s one Dockerfile; `worker` only overrides the container `entrypoint:` to run
   the poll loop instead of `uvicorn`. No reason to publish two identical images under
   different names.
3. **Publish workflow is separate from `ci.yml`, triggered only on `main`.** A docs-only
   commit or an in-progress feature branch shouldn't push a GHCR image — publishing is a
   deploy-adjacent action with its own permission scope (`packages: write`) that `ci.yml`'s
   test/lint jobs don't need.
4. **Push is opt-in in the local script, never automatic.** `scripts/build-images.sh` builds
   by default; `--push` is a separate explicit flag. Running the script bare can never publish
   anything by accident.
5. **`REGISTRY`/`IMAGE_TAG` are env-overridable**, defaulting to
   `ghcr.io/farhanwew/flowforge` / `latest` — a fork or a pinned version doesn't need to edit
   `docker-compose.yml`.

## Implementation

| File | What |
|------|------|
| `docker-compose.yml` | `image:` added to `api`/`worker`/`web`, alongside existing `build:` |
| `.github/workflows/docker-publish.yml` | New — two jobs (`backend`, `web`), `docker/build-push-action`, pushes `:latest` + `:<sha>` to GHCR on push to `main` + manual dispatch |
| `scripts/build-images.sh` | New — `docker compose build` wrapper, `--push` opt-in |
| `docs/deployment.md` | New — build-vs-pull explanation, script usage, CI workflow notes |

## Verification

- [x] `docker compose config --images` resolves all three service image names correctly
- [x] `docker compose build web` tags the result as `ghcr.io/farhanwew/flowforge-web:latest`
      (confirmed via `docker images`)
- [x] `docker compose up -d` still starts the full stack normally after the `image:` addition
      (curl to `localhost:8080` → 200)
- [ ] `docker compose pull` against a real published GHCR image (needs the workflow to have
      actually run on `main` at least once first)
