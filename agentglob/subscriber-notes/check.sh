#!/usr/bin/env bash
# Runs both checks with no network, as the user the gateway runs as.
#   check.sh <image>             an image built with this layer (agentglob/build-and-push.sh)
#   check.sh --on <base image>   an image with the limited-users layer: patch.py is applied in a throwaway
#                                container first, so nothing is built
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = "--on" ]; then
  BASE="${2:?usage: check.sh --on <base image>}"
  [ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.limited-users"}}' "$BASE")" = 1 ] || { echo "no limited-users label" >&2; exit 1; }
  for check in check.py check_turn.py; do
    docker run --rm --network none --user 0 --entrypoint sh -w /opt/hermes -e HOME=/tmp -v "$DIR:/tmp/sn:ro" "$BASE" -c \
      "python3 /tmp/sn/patch.py /opt/hermes && setpriv --reuid 1000 --regid 1000 --clear-groups /opt/hermes/.venv/bin/python /tmp/sn/$check"
  done
  exit 0
fi
IMAGE="${1:?usage: check.sh <image> | --on <base image>}"
[ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.subscriber-notes"}}' "$IMAGE")" = 1 ] || { echo "no subscriber-notes label" >&2; exit 1; }
for check in check.py check_turn.py; do
  docker run --rm --network none --user 1000:1000 --entrypoint /opt/hermes/.venv/bin/python -w /opt/hermes \
    -v "$DIR/$check:/tmp/$check:ro" "$IMAGE" "/tmp/$check"
done
