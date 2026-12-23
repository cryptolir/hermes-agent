#!/usr/bin/env bash
# Runs the check with no network, as the user the gateway runs as.
#   check.sh <image>             an image built with this layer (agentglob/build-and-push.sh)
#   check.sh --on <base image>   an image without it: patch.py is applied in a throwaway container first
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = "--on" ]; then
  docker run --rm --network none --user 0 --entrypoint sh -w /opt/hermes -e HOME=/tmp -v "$DIR:/tmp/ar:ro" "${2:?usage: check.sh --on <base image>}" -c \
    "python3 /tmp/ar/patch.py /opt/hermes && setpriv --reuid 1000 --regid 1000 --clear-groups /opt/hermes/.venv/bin/python /tmp/ar/check.py"
  exit 0
fi
IMAGE="${1:?usage: check.sh <image> | --on <base image>}"
[ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.access-requests"}}' "$IMAGE")" = 1 ] || { echo "no access-requests label" >&2; exit 1; }
docker run --rm --network none --user 1000:1000 --entrypoint /opt/hermes/.venv/bin/python -w /opt/hermes \
  -v "$DIR/check.py:/tmp/check.py:ro" "$IMAGE" /tmp/check.py
