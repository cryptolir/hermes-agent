# Who may use all of Hermes' tools in a chat

One Agent can talk to several people. Without this, everyone allowed to write to it can use everything it
has: open its files and its database of all chats, read its mail, change tickets. This setting names the people who may;
everyone else gets a short list of tools that reach nothing of anyone else's.

```yaml
gateway:
  full_access_users:
    whatsapp_cloud: ["<number, digits only>"]
    telegram: ["<numeric id>"]
    api_server: ["andy-liran"]     # session ids, letter for letter
  limited_toolsets: [web, vision, image_gen, tts, todo, clarify]   # optional, this is the default
```

- **Not set:** nothing changes.
- **Set, but wrong or unreadable, or a channel that is not named, or no sender id:** the short list. The log says why, without ids.
- `config.yaml` is read again when it changes, so it applies from the next message.
- **The API server** (the web chat, apps with an App key, andy): a request has no person, so the session id is what has to
  be listed. Every other session gets the short list, also when `api_server` is not named at all. A visitor of the web
  chat can't choose the id: our dashboard makes it (`anon:…`). Whoever holds the API key can, so keep the key secret.
- Cron and the command line are not chats. They keep what they have.
- **A chat where people share one session** (a Telegram thread, or `group_sessions_per_user: false`) gets the
  short list for everyone, also for someone with full access: one turn there can hold messages of several people.
- Put only tools that reach nothing private in `limited_toolsets`. `terminal`, `file`, `code_execution`, `session_search`,
  `memory`, `skills`, `cronjob` and `delegation` each open other people's chats again.

What else is closed for someone on the short list:

| Way | Now |
|---|---|
| Commands, also quick, plugin and skill commands | only `/help /whoami /new /stop /status /start` |
| `MEDIA:/path` or a bare path in a reply | only files they sent, or that image or voice tools made in that chat |
| A path or `file://` given to a tool | the same; `text_to_speech` can't choose where it writes |
| The same in an answer over the API, where Hermes puts the picture itself in the text | the same |
| Addresses inside the server | always refused, also with `security.allow_private_urls` |
| Tools from MCP, plugins, connectors, a memory provider | refused by name at the one place every call passes |
| Approvals, confirmations and pickers in a shared group | only full access people can answer |
| Memory, skills, home chats, `@file:` and the review after a turn | not in the prompt, not expanded, not run |

Not covered: `SOUL.md` and the other instruction files are still in everyone's prompt, so keep private things out of them.
In a group, everyone sees the answer to a question of someone with full access.

`patch.py` puts `limited_users.py` in and calls it from twelve files. The build stops when upstream moved one of them.
`check.sh` runs two checks with no network: each rule on its own, and real turns of two
people, a web chat visitor and andy through the real gateway with a fake model.

## On Hermes 1.0.x

- The wrappers sit on the files upstream moved the code to (`tools/context.py`, `tools/schemas.py`,
  `utils/url_safety.py`); see `../BUILD.md`.
- Upstream's command policy can now treat two forms of one WhatsApp id as the same person (a group "LID" and
  a phone number, for the WhatsApp Web bridge). This layer does not use that: an id has full access only
  when it is listed letter for letter, for tools and for commands alike. AgentGlob Agents use the WhatsApp
  Cloud API, which always gives the phone number. An Agent on the WhatsApp Web bridge would need its own
  check first.
- Not yet read for another way in: the folders upstream added in 1.0 (voice, the session inbox, the device
  bridge, the new cron path). Until that is done, a release from this branch is a pilot, not a default.
- Closed on this branch (found by the review of the move, 2026-12-23; both were already there on 0.23.5):
  a file name with no leading `/` or `./` that does not exist yet, or only looks like an existing one, now
  counts as a file (except under `url`/`urls`, which are pages); and a question a turn asks (`clarify`) can be
  answered only by the person it asked or by someone with full access.
- Known and left as they are: a turn in a linked room gets the room's tool list after ours, so only the
  by-name gate holds there (no AgentGlob Agent uses rooms); files a person sent before a restart are
  refused afterwards; `video_read` is refused by name.

## No code arrives by itself

Hermes 1.0 fetches code without being asked: "default" plugins from a live catalog at start (four on 1.0.8:
`google`, `hermes-mobile-app-connector`, `qqbot`, `weixin`), a plugin update check every 24 hours that applies
what it finds, and packages a feature installs on first use. An Agent that talks to the public should run only
what was in the image when it was checked. So this layer turns all three off:

- `plugins.auto_update_check_hours` defaults to `0` and `plugins.auto_apply` to `false` (patch.py). An Agent's own
  `config.yaml` can still set them.
- The image sets `HERMES_DISABLE_LAZY_INSTALLS=1` (Dockerfile). To let one Agent install on demand, set it to `0`
  in that Agent's own environment; better, build what it needs into the image.
- The image carries the label `com.agentglob.no-self-update=1`.

Tried on a copy of a real Agent's data (2026-12-24): with these off it starts as fast, loads every channel and
all four layers, and fetches nothing. Not tried: a feature that installs on first use (browser, web search).
An older Hermes started on data where the four default plugins were installed warns about two of them; with
this layer they are never installed.

## Voice messages never use the local tool

Hermes 1.0 turns a voice message into text with a local Whisper model when no voice provider is set, and
also when the set provider fails. That model is downloaded at run time, keeps about 250 MB of memory, and
returns made-up text for languages it does not know. In this image the local tool is off: such a voice
message stays an audio note and the Agent says it could not hear it. `check.py` holds this
(`check_no_local_voice`). The image carries the label `com.agentglob.no-local-voice=1`. An Agent that
wants the local tool sets `AGENTGLOB_LOCAL_STT=1`.

## Voice defaults are the safe ones

Hermes 1.0 hands the voice provider's key to a web client when `voice.client_direct` is not set, and picks a
paid live voice mode by itself when `voice.voice_chat_mode` is not set. In this image both are off when not
set (`check_voice_defaults`). The dashboard's gate strips any other value from an Agent's config.
