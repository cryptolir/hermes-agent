#!/usr/bin/env bash
# Runs both checks with no network, as the user the gateway runs as.
#   check.sh <image>             an image built with this layer (agentglob/build-and-push.sh)
#   check.sh --on <base image>   an image with the subscriber-notes layer: patch.py is applied in a throwaway
#                                container first, so nothing is built
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = "--on" ]; then
  BASE="${2:?usage: check.sh --on <base image>}"
  [ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.subscriber-notes"}}' "$BASE")" = 1 ] || { echo "no subscriber-notes label" >&2; exit 1; }
  for check in check.py check_turn.py check_page.py; do
    docker run --rm --network none --user 0 --entrypoint sh -w /opt/hermes -e HOME=/tmp -v "$DIR:/tmp/bf:ro" "$BASE" -c \
      "python3 /tmp/bf/patch.py /opt/hermes && setpriv --reuid 1000 --regid 1000 --clear-groups /opt/hermes/.venv/bin/python /tmp/bf/$check"
  done
  exit 0
fi
IMAGE="${1:?usage: check.sh <image> | --on <base image>}"
[ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.board-files"}}' "$IMAGE")" = 1 ] || { echo "no board-files label" >&2; exit 1; }
for check in check.py check_turn.py check_page.py; do
  docker run --rm --network none --user 1000:1000 --entrypoint /opt/hermes/.venv/bin/python -w /opt/hermes \
    -v "$DIR:/tmp/bf:ro" "$IMAGE" "/tmp/bf/$check"
done
