# A notes file per person who chats with the Agent

One Agent can talk to several people. Hermes' own memory (`MEMORY.md`, `USER.md`) is one for the whole Agent and is in
every chat's prompt, so what one person said reaches the others. This setting gives each person a small notes file
of their own instead. Plan: openclaw-dashboard `docs/plans/active/propi-subscriber-memory.md`.

```yaml
gateway:
  subscriber_notes: true
  full_access_users:                 # limited-users layer; the people here are the owners
    whatsapp_cloud: ["<number, digits only>"]
```

- **Off, missing, or anything but `true`:** nothing changes. No tool, no prompt text. A value that is not `true`/`false`,
  or the key at the top level instead of under `gateway`, is logged once and stays off.
- `config.yaml` is read again when it changes, so it applies from the next message (the prompt: from the next chat).

What it does, in a direct chat with a known sender (WhatsApp, Telegram, ...; not groups, the API server, cron or the
command line):

- A tool `subscriber_note`: `read` the note, or `write` it (replaces the whole note; empty clears it).
  At most 4096 bytes UTF-8; a longer write is **refused** with an error and the note stays as it was.
- The note of the person who is writing goes in that chat's prompt, under "What you know about this person".
  It is read when the chat's prompt is built (when the chat starts, and again after compression), like `USER.md`:
  Hermes keeps the prompt the same during a chat so the provider's cache holds. A note changed during a chat is
  in the tool's answer at once, and in the prompt from the next chat. Empty or no file: nothing is added.
- The person is the sender id the channel adapter gives the gateway for the turn (WhatsApp Cloud: the number in
  Meta's signed webhook). The text of a message never chooses whose note is used. The session's person and the
  sender of the turn must be the same, otherwise the tool refuses and nothing is added.
- Only an owner (in `gateway.full_access_users` for that channel, and not limited in this chat) may pass `person`
  (a number; only its digits count) to read or write someone else's note, e.g. "next step: ...". Anyone else who
  passes `person` is refused. Without `full_access_users` nobody is an owner.
- With the limited-users layer, people on the short list also get `subscriber_note` (only that tool is added) and the
  note is in their prompt, though their memory is not. They still have no `memory`, `session_search`, terminal or
  file tools.
- The tool is shown directly, not behind `tool_search`, unless `tools.tool_search.defer` names it.

## owner_report: a report for the owner

The same switch also gives the tool `owner_report` (one argument, `text`), for a lead report at the end of each
onboarding stage. The Agent often can't write to the owner itself (WhatsApp's 24 hour window, and a limited turn has
no `send_message`), so the tool only leaves the report in an outbox folder; a job on the host forwards it.

- In a direct chat with a known sender, for people on the short list and for owners alike. There is no person
  argument: the sender is the one from `current()`, as for notes. The person never sees the report.
- `text` must not be empty and is at most 2048 bytes UTF-8; anything else is refused and nothing is written.
- At most 5 reports per person in a rolling hour (counted in `outbox/owner-reports-sent/<key>.json`, so it still
  counts after the collector took the files), and at most 50 unsent reports in the outbox in all. Over that: refused
  with a clear error, nothing written (a full outbox is also logged, as an error).

Outbox: one file per report, `<HERMES_HOME>/outbox/owner-reports/<UTC yyyymmddTHHMMSSZ>-<key>-<6 hex>.json`,
folder 0700, file 0600, written to a `.tmp-*.part` file first and then renamed, so a collector only ever sees whole
`*.json` files:

```json
{"at": "2026-12-22T04:30:00Z", "channel": "whatsapp_cloud", "from_key": "<the same key as the note file>",
 "from_name": "<the name the person chose on the channel, display only, at most 80 characters>", "text": "..."}
```

Never the number: `from_name` drops control characters, and is left empty when it holds the sender's id. The
owner finds the person with `subscriber_note` and the key, or from the text. **A collector reads `*.json` only and
deletes a file only after it was forwarded.**

## Files

Notes: `<HERMES_HOME>/subscribers/<key>.md`, `key = sha256("<channel>:<sender id>")[:16]` in hex. The plan said
`sha256(user_id)[:16]`; the channel is added because ids of two channels can be the same digits (a Telegram id and a
phone number), and a person on one channel must not get the note of someone on another. Files are written whole
(temp file, then rename). Log lines carry the key, never a number.

| Rule (plan) | Where |
|---|---|
| PM-I1 a subscriber reads and writes only their own note | `run()`: the target is the bound sender; `person` only for an owner |
| PM-I2 the file name comes only from the trusted id, hashed | `current()` reads the gateway's bound session ids; `key()` |
| PM-I3 subscribers have no memory, session_search, terminal, file tools | limited-users layer; this one adds only `subscriber_note` |
| PM-I4 over-cap writes are refused, not cut | `run()` |
| PM-I5 other Agents are unchanged | the switch is off unless `true` |
| reports carry no number and have no person argument | `report()`: `current()`, `key()`, `_display_name()` |

Not covered: notes are plain files in the Agent's folder, so a host backup or anyone with access to the host can read
them, like the rest of the Agent's data. The tool's description shows `person` to everyone; it is refused for anyone
but an owner (a per-person tool list would break Hermes' cache of tool lists).

`patch.py` puts `subscriber_notes.py` in, writes `tools/subscriber_note_tool.py`, and changes five upstream files. It sits on
the limited-users layer and the build stops when upstream or that layer moved a line it needs.
`check.sh` runs two checks with no network: each rule on its own (`check.py`, PM-T1..T10), and real turns of three people through the
real gateway with a fake model (`check_turn.py`). `check.sh --on <image with limited-users>` runs them in a throwaway
container with `patch.py` applied, without building anything.
