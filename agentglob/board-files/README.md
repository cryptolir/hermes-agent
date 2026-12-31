# board-files: PDFs shared by the members of a board

Off until `config.yaml` sets it, so no other Agent changes:

```yaml
gateway:
  board_files:
    boards:
      board-1: {members: ["15550000001", "15550000002"]}
```

Anything wrong in the setting turns it off for everyone (one error line in the log). WhatsApp Cloud direct chats
only. It needs the `limited-users` and `subscriber-notes` layers.

- **Save.** A PDF from a member goes to `$HERMES_HOME/boards/<board>/<n>.pdf` by code, before the turn, and the
  copy in the media folder is removed. The person is the sender in Meta's signed webhook. Limits: 20 MB a file,
  200 MB a board, 2 GB must stay free on the disk. Kept 13 months.
- **Tool `board_file`:** `list`, `read` (in parts), `search`, `delete`. It takes a file number, never a path. A
  delete needs "delete" and the number in the person's own last message, so a file's text can't ask for it.
- **Reader** (`board_files_reader.py`): its own process, one at a time, 120 seconds, 768 MB, 200 pages, 2 MB of
  text, none of the Agent's keys in its environment. It runs as the same user and it can reach the network: a bug in
  the PDF library is a rest risk. No OCR: a file that is mostly pictures is refused, and pages without text are named.
- **Masks** run in the reader. Account and card numbers keep their last 4 digits before the model sees them. A help,
  not a wall: a number in an unusual form without "account" in front can stay.
- **The lock.** From the first `read` or `search`, that chat can't send data to an address outside, until the
  person sends `/new`: only `board_file`, `todo`, `clarify`, `text_to_speech` and reading the note still work, web
  addresses are cut or broken up in replies, WhatsApp's link preview is off (Meta opens the address), and no picture or file
  goes out by address. It is a file on disk (`boards/.locks/`), so a restart keeps it. Rest risks: someone with full
  access can open the files with other tools and `/resume` an old chat, so keep members off that list; a voice
  answer is made by the voice provider, which then hears the numbers.

## Tasks

`board_task` (`board_tasks.py`): one task list per board, for the same members, in `boards/<board>/tasks.json`. A task has
a date, steps with their own dates, notes (who and when) and "done". Code works out what is late (New York time).

- **Share.** A task is between the members until one of them writes "share task 3" in their own message. Then
  `python -m gateway.board_tasks <board>` (as the gateway's user) prints it (title, dates, steps; no notes, no names, no web
  addresses) for the daily update in the group. A task made or changed in a locked chat is never shared.
- **Delete** needs "delete task 3" in the person's own message. A forwarded message or a file's text is not their word. Done tasks go after 13 months.
- **The lock travels.** A task written in a locked chat locks the chat of whoever opens it with `show`; `list` leaves its title out: a PDF's hidden text can't
  move to the other member's open chat inside a task.
- The Agent can't write first on a date. It names due tasks when a member writes.

Log lines hold the file or task number, sizes and a key; never a number, a file name or text.

## Board page

`board_page.py`: Propi's side of a small page where members upload PDFs and see the board's list (plan: claude-skills
`andy/PLAN-propi-shared-space.md`; the page and its DevAgents job: agentglob `propi-board/`). Off until the setting is
there **and** the keys are made:

```yaml
gateway:
  board_files:
    boards: {...}
    page: {url: "https://propi-board.example.com", tasks: false}
```

`python -m gateway.board_page keygen` (once, as the Agent's user) writes `boards/.page/signing.key` and `ids.key`, 0600;
it never overwrites. `public-key` prints the page's `BOARD_PUBLIC_KEY` (not a secret).

- **Link.** A member writes exactly "board page" or `/board`, in their own words. Code answers before the turn with a
  link that works once, for 30 minutes; the model sees neither. One new link a minute, 5 a day. A locked chat gets
  "send /new" instead. The token (after `#`) is signed with Ed25519: version, audience, board, member id, end, nonce.
- **Member ids** are an HMAC of the number with `ids.key`: no phone number leaves Propi.
- **`put <board> <upload> <member> <sha256> <name-b64>`**, PDF on stdin: the job's way in. Checks the board, the member,
  the hash, `%PDF-`, 20 MB, 200 MB waiting; writes only `boards/.incoming/<board>/`. The gateway takes waiting files in
  on any message, at most once a minute, through `keep_bytes` and the board's lock; after 3 days they are refused.
- **`export`**: per board the member ids, file names and dates, the answers for uploads and, with `tasks: true`, the
  open tasks (a task from a file chat is its number only). Reads only.

**Rev 3 (plan §12): Google sign-in, and the approver lets new people in.** All optional, per board:

```yaml
      board-1:
        members: ["15550000001", "15550000002"]
        page:
          emails: {"15550000001": a@example.com}   # a member's Google email
          web: [c@example.com]                      # on the page only: not in the WhatsApp board
          approver: "15550000001"                   # a member; the only one who says yes or no
    page: {url: "https://propi-board.example.com", tasks: false, google: true}
```

- **`state`**: the export, signed with the same Ed25519 key over `propi-board-state\n<payload>` (so it never passes as a
  link), with the time and a counter (max(last + 1, time in ms)). Per board the members as `{id, email: SHA-256, sub}`;
  no number and no plain email. `export` stays the unsigned Rev 2 form.
- **`ask`** (JSON list on stdin, by the job): asks from the page into `boards/.page/asks.json`. An ask from a member's
  email or `sub`, the approver's, or another open ask's is closed at once; after a no, the same email or `sub` is "no"
  for 30 days; 20 open at most; an ask ends after 7 days. Asks go to the one board with an `approver` (none or two:
  nobody can ask).
- **The question, by code.** When the approver writes, open asks go to them before the turn as WhatsApp buttons
  (`pbask:yes|no:<128-bit token>`), at most 3 unanswered and 10 an hour; their message then goes on to the turn. Every
  `pbask:` press is answered by code and never reaches the model; it counts only from the approver's number, with the
  token of a question sent to them. Yes: `boards/.page/joined.json`, each entry with an HMAC (`ids.key`), so an entry
  written by hand lets nobody in.
- **`pin`** (by the job): a member's Google `sub` after their first sign-in. The first counts; a new email in the config
  clears it. **`remove <id>`** and **`unpin <id>`** are for Liran's card. **`waiting`** gives the count of open asks for
  the approver's daily message. **`check`** prints what is read from the config (counts only) and exits 1 when off.
- A key under `page:` this code doesn't know is left out with one warning, it no longer turns the page off.
- On a running release that has this layer with the Rev 2 board page, `patch.py` only puts in the new modules and the
  one changed hook line (BUILD.md, "One new layer on a running release").

Check: `check_page.py` (in `check.sh`); the press end to end in `check_turn.py`.

Checks: `check.sh <image>`, or `check.sh --on <image with the layers below>` without a build. `check_turn.py` runs
the real gateway with a PDF that asks for the balance to be sent out.

Plan: openclaw-dashboard `docs/plans/active/propi-board-files.md`.
