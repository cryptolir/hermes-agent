# AgentGlob hermes-agent build — pin + provenance

This branch is the source of the Hermes release images `hermes-vY.M.D.N` built on upstream **1.0.x**.
The images the AgentGlob estate runs up to `hermes-v2026.12.23.1` come from branch `agentglob-v2`
(upstream `v0.23.5`); `v1` stays on branch `agentglob-v1` (upstream `b5f95d0890`, Hermes 0.20.4). Neither
is ever rebuilt.

## The pin

Base: upstream tag **`v1.0.8`** = commit **`a6a705983d`** (released 2026-12-20). Upstream's own
`Dockerfile` builds the image. Five small layers go on top, each off until an Agent's config sets it, each
with its own check that the build runs before anything is pushed:

- [`whatsapp-router/`](whatsapp-router/README.md): the address WhatsApp sends to, the contact for a person,
  masked phone numbers in the log.
- [`limited-users/`](limited-users/README.md): who may use all tools in a chat.
- [`subscriber-notes/`](subscriber-notes/README.md): a notes file per person in a chat.
- [`access-requests/`](access-requests/README.md): someone who is not let in can ask.
- [`board-files/`](board-files/README.md): PDFs shared by the members of a board.

Nothing else is patched.

## Why this tag

Rule (openclaw-dashboard `docs/plans/active/hermes-upgrade-and-sync.md`): the newest upstream release that
has been out 7 days on build day; a release whose notes name a security fix is taken at once. `v1.0.8` is
7 days old on 2026-12-27: **do not build a release image from this branch before that day**, unless the
rule's security clause applies. A `--local` build for the checks is fine at any time.

## What moved between 0.23.5 and 1.0.8 (for the next move)

- Upstream moved code and left forwarders under the old names: `tools/hosted_tool_policy.py` →
  `tools/context.py`, `model_tools.py` → `tools/schemas.py`, `tools/url_safety.py` → `utils/url_safety.py`,
  `toolsets.py` → `tools/toolsets.py`, `tools/tool_search.py` → `tools/deferral.py`. Our wrappers go on the
  **new** file; the old name then gets them too, because it hands out the same module.
- Tools are no longer found by looking through `tools/*.py`. Hermes imports a fixed list
  (`_TOOL_MODULES` in `tools/registry.py`), so `subscriber-notes/patch.py` adds our module to it. Every
  line of `patch.py` was still found without this; only the check showed that the tool was gone. **A patch
  that applies is not a layer that works: run the checks.**
- The checks also run without an image: `git archive <tag>` into a folder, run the `patch.py` files in the order of build-and-push.sh on it,
  `uv sync --frozen --no-install-project --python 3.14` there, link the folder as `/opt/hermes`, run each
  `check.py` / `check_turn.py` (the router one with `WHATSAPP_CLOUD_GRAPH_BASE` set as in its `check.sh`).
  Clear `/tmp/*-home` between runs: a home left by another check makes the turn checks time out.

## Rules

- **Tags are immutable.** Never rebuild-and-push an existing tag. A new
  build gets a new `hermes-vY.M.D.N` (our build date + build number).
- **Moving the pin is a deliberate act**: move this branch to the new
  upstream tag, update this file, build a new tag. Steps:
  openclaw-dashboard `docs/ops/hermes-upgrade-runbook.md`.
- A new image is registered on the dashboard as a Hermes release and
  piloted on one Agent before it is promoted.

## Build

    agentglob/build-and-push.sh <tag>          # build + push to AR
    agentglob/build-and-push.sh <tag> --local  # build only, no push

Each layer has a `check.sh` that build-and-push.sh runs on the built image before it pushes. The
subscriber-notes and access-requests checks can also run without a build, on an image that has the layers before it:

    agentglob/subscriber-notes/check.sh --on hermes-agent:<tag>
    agentglob/access-requests/check.sh --on hermes-agent:<tag>
    agentglob/board-files/check.sh --on hermes-agent:<tag>

## One new layer on a running release

When only the top layer is new, build it from the release that runs, not from scratch. A host that has that release
then downloads a few MB instead of 5.8 GB (1stClaw has little disk). `hermes-v2026.12.28.2` was made this way:

    docker build --build-arg BASE=<registry>/hermes:<running tag> -t <registry>/hermes:<new tag> agentglob/board-files

Run every layer's `check.sh` on it before the push.
