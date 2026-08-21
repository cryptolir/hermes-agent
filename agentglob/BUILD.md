# AgentGlob hermes-agent build — pin + provenance

This branch (`agentglob-v1`) is the **repo source of truth** for the
`hermes-agent:v1` image the AgentGlob estate runs. Before this branch
existed, the image had no Dockerfile, no pin and no build path in any
repo — the OB-43 failure class.

## The pin

Base commit: **`b5f95d0890`** (upstream `nousresearch/hermes-agent` main,
2026-08-19 12:24 UTC — "fix(relay): drop replayed inbounds"). Version
0.20.4. Upstream's own `Dockerfile` builds the image; nothing is patched.

## Why this commit (evidence, measured 2026-08-21)

The running image (`hermes-agent:v1`, created 2026-08-19T13:07Z on the
prod hosts) was matched to upstream by content, not memory:

| Artifact in image | sha256 (first 16) | Matches |
|---|---|---|
| `Dockerfile` | `a11fc9fc39eadcaf` | v2026.8.18 AND b5f95d0890 |
| `docker/entrypoint-dispatch.sh` | `d6f8e569fd2bfbf8` | v2026.8.18 AND b5f95d0890 |
| `pyproject.toml` version | 0.20.4 | both |
| `agent/relay_llm.py` (discriminator) | `367bb67c9beb4476` | **b5f95d0890 only** (v2026.8.18 has `0748423b928bc376`) |

`agent/relay_llm.py` changed between the tag and the pin, so it
discriminates: the image is from `b5f95d0890`, built ~40 min after that
commit landed. The image's `build.log` confirms upstream's Dockerfile
(25.73kB) built it with the pinned uv base
(`ghcr.io/astral-sh/uv:0.11.6-python3.13-trixie@sha256:b3c543b6...`).

## Rules

- **Never rebuild-and-push `v1`.** The live tag is immutable; hosts pulled
  it and the estate treats it as fixed. New builds get NEW tags through
  the release flow the dashboard's hermes plans define (#404 Phase E /
  #419).
- **Moving the pin is a deliberate act**: new branch (`agentglob-v2` at
  the new upstream commit), new image tag, its own review. Never
  fast-forward this branch onto upstream main casually.
- Hosts pull via `scripts/provision-hermes-host.sh` in
  `cryptolir/openclaw-dashboard` — that script and this branch must agree
  on the Artifact Registry path.

## Build

    agentglob/build-and-push.sh <tag>          # build + push to AR
    agentglob/build-and-push.sh <tag> --local  # build only, no push
