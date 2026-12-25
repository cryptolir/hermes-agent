# Someone who is not let in can ask

With an allow list set, Hermes gives a stranger no answer, so nobody hears that they wrote. This setting lets them ask.
An owner or admin allows them in the AgentGlob dashboard ("Waiting for access"). Plan: openclaw-dashboard
`docs/plans/active/agent-access.md` §4.12.

```yaml
gateway:
  access_requests: [telegram, slack]
```

- **Off, missing, or not a list of names:** nothing changes. `config.yaml` is read again when it changes, no restart.
- A direct message from a person who is not let in is written down: id, name, time. **Never the message**, except an
  email address in it.
- They get one fixed reply in 24 hours, which asks for their email: "This Agent answers only people who are invited. To ask for an
  invitation, reply here with your email address. The owner then decides." The first email gets one thanks. The address isn't checked:
  the owner sees it beside the request, and a yes sends the invitation there.
- **Asking gives nothing.** It stops at the adapter's first check, before a file is downloaded and before any model run.
- Groups, channels and bots can't ask.
- At most 50 wait per channel. One more gets no answer and is not written down.

The file is `<HERMES_HOME>/access-requests/<channel>.json`, written whole and renamed:

```json
{"requests": [{"id": "123456", "name": "Dana", "at": 1766500000, "email": "dana@example.com"}]}
```

An entry goes after 24 hours. The dashboard collects them every 10 minutes and keeps its own list.

## Why not Hermes' own pairing codes

- A code can be approved from the Agent's own terminal. Here there is no code, and a made-up entry in the file only shows
  up as someone who waits.
- Approving writes a second allow list and `.env`, which beats the list the dashboard manages.
- In pairing mode a stranger's files are downloaded, and a sticker starts a paid image call.

So while the setting is on for a channel, Hermes offers no pairing code there, also when its own
`unauthorized_dm_behavior` is `pair`. Codes approved before still count: Hermes' own list is not touched.

## Not covered

WhatsApp: the AgentGlob router asks there, before a message reaches the Agent.
