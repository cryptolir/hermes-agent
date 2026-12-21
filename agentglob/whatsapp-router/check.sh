#!/usr/bin/env bash
# T17: the adapter in a built image sends to the router address, and never to Meta.
# Runs in a container with NO network, so a call to Meta could not get out even by mistake.
set -euo pipefail
IMAGE="${1:?usage: check.sh <image>}"
DIR="$(cd "$(dirname "$0")" && pwd)"
[ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.whatsapp-router"}}' "$IMAGE")" = 1 ] || { echo "no label" >&2; exit 1; }
[ "$(docker image inspect -f '{{index .Config.Labels "com.agentglob.whatsapp-contact"}}' "$IMAGE")" = 1 ] || { echo "no contact label" >&2; exit 1; }
docker run --rm --network none --entrypoint /opt/hermes/.venv/bin/python -w /opt/hermes \
  -e WHATSAPP_CLOUD_GRAPH_BASE=http://127.0.0.1:8977/api/runtime/whatsapp/ \
  -v "$DIR/check.py:/tmp/check.py:ro" "$IMAGE" /tmp/check.py
