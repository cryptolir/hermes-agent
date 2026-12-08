#!/usr/bin/env bash
# Build (and optionally push) the hermes agent image from THIS checkout.
# The checkout is the pin — see agentglob/BUILD.md. Run from any dir.
#
#   agentglob/build-and-push.sh <tag>          build + push to Artifact Registry
#   agentglob/build-and-push.sh <tag> --local  build only (verification)
#
# Refuses the tag "v1": the live tag is immutable (BUILD.md).
set -euo pipefail

TAG="${1:?usage: build-and-push.sh <tag> [--local]}"
MODE="${2:-push}"
AR="europe-west1-docker.pkg.dev/gold-verve-459312-e7/openclaw-gateway/hermes"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

SHA=$(git rev-parse --short=10 HEAD)
if [ "$TAG" = "v1" ] && [ "$MODE" != "--local" ]; then
  echo "REFUSED: v1 is the live immutable tag — build it only with --local" >&2
  exit 1
fi

echo "Building hermes-agent:$TAG from $SHA"
docker build -t "hermes-agent:$TAG" .

if [ "$MODE" = "--local" ]; then
  echo "Built hermes-agent:$TAG locally (source $SHA); not pushed."
  exit 0
fi

docker tag "hermes-agent:$TAG" "$AR:$TAG"
docker push "$AR:$TAG"
echo "Pushed $AR:$TAG (source $SHA)"
echo "Hosts adopt it via scripts/provision-hermes-host.sh (openclaw-dashboard)."
