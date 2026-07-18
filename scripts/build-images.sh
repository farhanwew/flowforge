#!/usr/bin/env bash
# Builds every FlowForge image locally via docker compose and tags them
# under the GHCR names docker-compose.yml's `image:` fields already
# reference (api and worker share one image -- same ./backend build
# context, only the entrypoint differs; web is separate). Push is opt-in
# and requires already being logged into ghcr.io (`docker login ghcr.io`,
# see docs/deployment.md) -- this script never pushes on its own, so
# running it locally can't accidentally publish.
#
# Usage:
#   ./scripts/build-images.sh            # build only
#   ./scripts/build-images.sh --push     # build, then push to GHCR
set -euo pipefail

cd "$(dirname "$0")/.."

echo "==> Building images via docker compose..."
docker compose build

echo "==> Built images:"
docker compose config --images

if [[ "${1:-}" == "--push" ]]; then
  echo "==> Pushing images to GHCR (requires docker login ghcr.io already)..."
  docker compose push
fi
