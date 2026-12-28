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

# The install stamp is what `hermes --version` prints. Upstream CI writes it
# before `docker build` (.github/workflows/docker.yml); without it the image
# says "vunknown". PIN is the upstream release this branch sits on (BUILD.md).
PIN="v1.0.8"
PIN_SHA=$(git rev-parse "$PIN^{commit}")
git merge-base --is-ancestor "$PIN_SHA" HEAD || { echo "REFUSED: $PIN is not in this branch" >&2; exit 1; }
python3 scripts/write_install_stamp.py --output install-stamp.json \
  --distribution docker --update-mechanism external --source ci \
  --commit "$PIN_SHA" --base-version "${PIN#v}" --display-version "${PIN#v}" --distance 0
trap 'rm -f "$ROOT/install-stamp.json"' EXIT

echo "Building hermes-agent:$TAG from $SHA ($PIN)"
docker build -t "hermes-agent:$TAG-upstream" .
# Our WhatsApp changes (whatsapp-router/README.md). Nothing is pushed unless its check passes.
docker build --build-arg "BASE=hermes-agent:$TAG-upstream" -t "hermes-agent:$TAG-whatsapp" agentglob/whatsapp-router
# Who may use all tools in a chat (limited-users/README.md).
docker build --build-arg "BASE=hermes-agent:$TAG-whatsapp" -t "hermes-agent:$TAG-limited" agentglob/limited-users
# A notes file per person in a chat, off until an Agent sets it (subscriber-notes/README.md).
docker build --build-arg "BASE=hermes-agent:$TAG-limited" -t "hermes-agent:$TAG-notes" agentglob/subscriber-notes
# Someone who is not let in can ask, off until an Agent sets it (access-requests/README.md).
docker build --build-arg "BASE=hermes-agent:$TAG-notes" -t "hermes-agent:$TAG-access" agentglob/access-requests
# PDFs shared by the members of a board, off until an Agent sets it (board-files/README.md).
docker build --build-arg "BASE=hermes-agent:$TAG-access" -t "hermes-agent:$TAG" agentglob/board-files
agentglob/whatsapp-router/check.sh "hermes-agent:$TAG"
agentglob/limited-users/check.sh "hermes-agent:$TAG"
agentglob/subscriber-notes/check.sh "hermes-agent:$TAG"
agentglob/access-requests/check.sh "hermes-agent:$TAG"
agentglob/board-files/check.sh "hermes-agent:$TAG"
docker rmi "hermes-agent:$TAG-upstream" "hermes-agent:$TAG-whatsapp" "hermes-agent:$TAG-limited" "hermes-agent:$TAG-notes" "hermes-agent:$TAG-access" >/dev/null

if [ "$MODE" = "--local" ]; then
  echo "Built hermes-agent:$TAG locally (source $SHA); not pushed."
  exit 0
fi

docker tag "hermes-agent:$TAG" "$AR:$TAG"
docker push "$AR:$TAG"
echo "Pushed $AR:$TAG (source $SHA)"
echo "Hosts adopt it via scripts/provision-hermes-host.sh (openclaw-dashboard)."
