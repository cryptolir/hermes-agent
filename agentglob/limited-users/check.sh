#!/usr/bin/env bash
# Runs both checks inside a built image, with no network, as the user the gateway runs as.
set -euo pipefail
IMAGE="${1:?usage: check.sh <image>}"
DIR="$(cd "$(dirname "$0")" && pwd)"
[ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.limited-users"}}' "$IMAGE")" = 1 ] || { echo "no limited-users label" >&2; exit 1; }
for check in check.py check_turn.py; do
  docker run --rm --network none --user 1000:1000 --entrypoint /opt/hermes/.venv/bin/python -w /opt/hermes \
    -v "$DIR/$check:/tmp/$check:ro" "$IMAGE" "/tmp/$check"
done
