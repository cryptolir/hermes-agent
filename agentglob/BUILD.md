# AgentGlob hermes-agent build — pin + provenance

This branch (`agentglob-v2`) is the source of the Hermes release images
`hermes-vY.M.D.N` the AgentGlob estate runs after `v1`. `v1` stays on branch
`agentglob-v1` (upstream `b5f95d0890`, Hermes 0.20.4) and is never rebuilt.

## The pin

Base: upstream tag **`v0.23.5`** = commit **`a428f5344f`** (released
2026-11-28). Upstream's own `Dockerfile` builds the image. Builds after
`hermes-v2026.12.8.1` add one layer with three small WhatsApp changes: the address it sends to, the contact for a person, and masked phone numbers in the log
([`whatsapp-router/`](whatsapp-router/README.md)). Builds after `hermes-v2026.12.21.1` add a second layer: who may use all tools in a chat
([`limited-users/`](limited-users/README.md)), off until an Agent's config sets it. Builds after `hermes-v2026.12.22.1` add a third layer: a notes file per person in a chat ([`subscriber-notes/`](subscriber-notes/README.md)), off until an Agent's config sets `gateway.subscriber_notes: true`. Builds after `hermes-v2026.12.22.4` add a fourth layer: someone who is not let in can ask ([`access-requests/`](access-requests/README.md)), off until an Agent's config sets `gateway.access_requests`. Nothing else is patched.

## Why this tag (2026-12-08)

Rule (openclaw-dashboard `docs/plans/active/hermes-upgrade-and-sync.md`): the
newest upstream release that has been out 7 days; a release that names a
security advisory is taken at once. On 2026-12-08 that is v0.23.5
(v0.23.6 was 6 days old, v1.0.0 was hours old; neither names an advisory).
It also closes GHSA-8hwc-9vw4-p6q9 (fixed in 0.21.1), which 0.20.4 has.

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
