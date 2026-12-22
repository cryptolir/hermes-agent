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

Files: `<HERMES_HOME>/subscribers/<key>.md`, `key = sha256("<channel>:<sender id>")[:16]` in hex. The plan said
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

Not covered: notes are plain files in the Agent's folder, so a host backup or anyone with access to the host can read
them, like the rest of the Agent's data. The tool's description shows `person` to everyone; it is refused for anyone
but an owner (a per-person tool list would break Hermes' cache of tool lists).

`patch.py` puts `subscriber_notes.py` in, writes `tools/subscriber_note_tool.py`, and changes five upstream files. It sits on
the limited-users layer and the build stops when upstream or that layer moved a line it needs.
`check.sh` runs two checks with no network: each rule on its own (`check.py`), and real turns of three people through the
real gateway with a fake model (`check_turn.py`). `check.sh --on <image with limited-users>` runs them in a throwaway
container with `patch.py` applied, without building anything.
