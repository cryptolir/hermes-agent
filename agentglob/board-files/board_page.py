"""Propi's side of the board page (claude-skills andy/PLAN-propi-shared-space.md, agentglob propi-board/).

config.yaml, next to the boards of board_files.py:

    gateway:
      board_files:
        boards:
          board-1:
            members: ["1555...", "1555..."]
            page:                                  # Rev 3, all optional
              emails: {"1555...": a@example.com}   # a member's Google email, for "Sign in with Google"
              web: [c@example.com]                 # on the page only, not in the WhatsApp board
              approver: "1555..."                  # a member; says yes or no to people who ask to join
        page: {url: "https://propi-board.example.com", tasks: false, google: false}

Not set: nothing changes. Set but wrong, or no keys yet: off (one error line in the log). A key this code does not
know is left out with one warning, never turns the page off; ``check`` prints what is read.

- **The link.** A member writes exactly "board page" (or /board) in their own words. This code answers before the
  turn, so the model sees neither the ask nor the link. The link holds a token after "#", signed with an Ed25519 key
  that exists only in ``boards/.page/`` (0600). The page holds only the public key.
- **Member ids.** The page and the job never see a phone number: a member is an HMAC of the number (or, for a member on
  the page only, of the email) with a second key in the same folder.
- **The waiting folder.** ``python -m gateway.board_page put`` (run by the DevAgents job in this container, as the
  Agent's user) checks a PDF from the page and puts it in ``boards/.incoming/<board>/``. Only the running gateway takes
  it into the board (``take_in``, on any message, at most once a minute), under board_files' lock.
- **The export.** ``state`` prints, signed with the same key for the purpose ``propi-board-state`` and with a counter,
  per board the members (id, SHA-256 of the Google email, Google's ``sub`` once pinned), file names and dates, the
  answers for page uploads and asks, and (with ``tasks: true``) the tasks. ``export`` is the unsigned Rev 2 form.
- **Ask to join.** ``ask`` takes asks from the page into ``boards/.page/asks.json``. When the board's approver writes,
  this code (not the model) sends each open ask as a question with two buttons; only the approver's own press, with
  the token of that question, lets someone in (``joined.json``, each entry with an HMAC, so a file written by hand lets
  nobody in). ``remove <id>`` takes a let-in person out, ``unpin <id>`` clears a member's Google ``sub``.

Log lines hold counts, sizes and keys, never a number, an email, a name or a title.
"""
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import stat
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from gateway import board_files as B

logger = logging.getLogger(__name__)

AUDIENCE = "propi-board"
LINK_SECONDS = 30 * 60
LINK_GAP = 60  # one new link a minute; within it the same answer (the durable queue runs a message twice)
LINKS_A_DAY = 5
TAKE_GAP = 60
WAIT_DAYS = 3
RESULT_DAYS = 7
MAX_WAITING = 200 * 1024 * 1024
ASKS = frozenset({"board page", "/board", "my board page", "open my board page"})
_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_SUB = re.compile(r"[A-Za-z0-9_-]{1,255}")
_PRESS = re.compile(r"pbask:(yes|no):([0-9a-f]{32})")
STATE_PURPOSE = "propi-board-state"
ASK_DAYS = 7
NO_DAYS = 30
ASKS_OPEN = 20
ASKS_AT_ONCE = 3
ASKS_AN_HOUR = 10
MAX_IN = 64 * 1024

_settings: dict[str, tuple[Any, Optional[dict]]] = {}
_links: dict[str, list[float]] = {}
_last: dict[str, str] = {}
_taken = [0.0]
_take = threading.Lock()
_problem = [""]
_ignored: set[str] = set()


# ---------------------------------------------------------------- setting and keys

def _off(why: str) -> None:
    _problem[0] = why
    if why not in B._warned:
        B._warned.add(why)
        logger.error("board_page: %s. The board page is off until this is fixed", why)


def _left_out(where: str, keys: Any) -> None:
    """A key this code doesn't know: left out, one warning. The key's name only if it is a plain word."""
    for key in sorted(str(k) for k in keys):
        shown = key if re.fullmatch(r"[a-z_]{1,24}", key) else "a key"
        _ignored.add(f"{where}.{shown}")
        if f"left out {where}.{shown}" not in B._warned:
            B._warned.add(f"left out {where}.{shown}")
            logger.warning("board_page: the setting %s.%s is not known and is left out", where, shown)


def _number(value: Any) -> str:
    return str(value).strip().lstrip("+") if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _email(value: Any) -> str:
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if len(text) <= 254 and _EMAIL.fullmatch(text) else ""


def _parse(raw: str) -> Optional[dict]:
    _problem[0] = ""
    _ignored.clear()
    if "page" not in raw:
        return None
    import hermes_yaml
    try:
        doc = hermes_yaml.safe_load(raw)
        setting = doc["gateway"]["board_files"]
        page = setting.get("page")
    except Exception:  # no gateway.board_files, or not YAML: board_files.py says so
        return None
    if page is None:
        return None
    if not isinstance(page, dict):
        return _off("page needs url, and tasks and google true or false")
    _left_out("page", set(page) - {"url", "tasks", "google"})
    if not isinstance(page.get("tasks", False), bool) or not isinstance(page.get("google", False), bool):
        return _off("page needs url, and tasks and google true or false")
    url = page.get("url")
    parts = urlsplit(url) if isinstance(url, str) else None
    if (not parts or parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query
            or parts.fragment or parts.username or parts.password or not re.fullmatch(r"[a-z0-9.-]+(:[0-9]+)?", parts.netloc)):
        return _off("page url must be https://<host>, no path")
    boards: dict[str, dict] = {}
    seen: set[str] = set()
    for board, value in (setting.get("boards") or {}).items() if isinstance(setting.get("boards"), dict) else ():
        numbers = {_number(n) for n in value.get("members") or []} if isinstance(value, dict) else set()
        own = value.get("page") if isinstance(value, dict) else None
        entry: dict[str, Any] = {"emails": {}, "web": [], "approver": ""}
        if own is not None:
            if not isinstance(own, dict):
                return _off("a board's page needs emails, web or approver")
            _left_out(f"boards.{board}.page" if B._NAME.fullmatch(str(board)) else "a board's page", set(own) - {"emails", "web", "approver"})
            emails, web = own.get("emails", {}) or {}, own.get("web", []) or []
            if not isinstance(emails, dict) or not isinstance(web, list):
                return _off("a board's page emails must be a map of member to email, web a list of emails")
            for number, email in emails.items():
                if _number(number) not in numbers:
                    return _off("a page email belongs to someone who is not a member of that board")
                if not _email(email) or _email(email) in seen:
                    return _off("a page email is not an email, or is listed twice")
                seen.add(_email(email))
                entry["emails"][_number(number)] = _email(email)
            for email in web:
                if not _email(email) or _email(email) in seen:
                    return _off("a page email is not an email, or is listed twice")
                seen.add(_email(email))
                entry["web"].append(_email(email))
            if own.get("approver") is not None:
                if _number(own["approver"]) not in numbers:
                    return _off("a board's approver must be one of its members")
                entry["approver"] = _number(own["approver"])
        boards[str(board)] = entry
    return {"url": f"https://{parts.netloc}", "tasks": page.get("tasks", False), "google": page.get("google", False),
            "boards": boards}


def setting() -> Optional[dict]:
    """{"url", "tasks", "google", "boards"} when the page is on: boards are set, page is set, and the keys are there."""
    if not B.members():
        return None
    from hermes_constants import get_hermes_home
    path = Path(get_hermes_home(), "config.yaml")
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        if _settings.get("c", (None,))[0] != stamp:
            _settings["c"] = (stamp, _parse(path.read_text(encoding="utf-8-sig")))
        found = _settings["c"][1]
    except (OSError, ValueError):
        return None
    if found and _keys() is None:
        _off("no keys: run python -m gateway.board_page keygen as the Agent's user")
        return None
    return found


def _asks_board(page: dict) -> str:
    """The one board people can ask to join: the only one with an approver. None or more: nobody can ask."""
    found = [b for b, e in page["boards"].items() if e["approver"] and b in B.members().values()]
    return found[0] if page["google"] and len(found) == 1 else ""


def _dir() -> Path:
    return B._root() / ".page"


def _read_secret(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077:
            raise ValueError("a key file must be a plain file, mode 0600")
        return f.read()


def _keys() -> Optional[tuple[Any, bytes]]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    try:
        seed, ids = _read_secret(_dir() / "signing.key"), _read_secret(_dir() / "ids.key")
        if len(seed) != 32 or len(ids) != 32:
            raise ValueError("a key has the wrong length")
        return Ed25519PrivateKey.from_private_bytes(seed), ids
    except (OSError, ValueError):
        return None


def keygen() -> str:
    """Makes the two keys once. Never overwrites: a new key is a deliberate act (delete the folder first)."""
    folder = _dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ("signing.key", "ids.key"):
        try:
            fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    return "keys are in place"


def public_key() -> str:
    """Not a secret: the page's BOARD_PUBLIC_KEY."""
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    keys = _keys()
    if keys is None:
        raise SystemExit("no keys: run keygen first")
    return _b64(keys[0].public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def member_id(number: str) -> str:
    keys = _keys()
    if keys is None:
        raise ValueError("no keys")
    return hmac.new(keys[1], f"propi-board member:{number}".encode(), hashlib.sha256).hexdigest()[:32]


def email_id(email: str) -> str:
    """The id of a member on the page only (Liran, or someone the approver let in): no number, so a keyed email hash."""
    keys = _keys()
    if keys is None:
        raise ValueError("no keys")
    return hmac.new(keys[1], f"propi-board email:{email}".encode(), hashlib.sha256).hexdigest()[:32]


def _sha(email: str) -> str:
    return hashlib.sha256(email.encode()).hexdigest()


def _mac(*parts: str) -> str:
    keys = _keys()
    if keys is None:
        raise ValueError("no keys")
    return hmac.new(keys[1], "\n".join(("propi-board joined", *parts)).encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- files of the page's own state, in boards/.page/

@contextlib.contextmanager
def _held():
    """One writer at a time: the gateway and the job's commands run in different processes."""
    import fcntl
    _dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(_dir() / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _load(name: str, empty: dict) -> dict:
    try:
        found = json.loads(_read_plain(_dir() / name, 4 * 1024 * 1024))
    except FileNotFoundError:
        return empty
    if not isinstance(found, dict):
        raise ValueError(f"{name} is damaged")
    return {**empty, **found}


def _save(name: str, value: dict) -> None:
    B._write(_dir() / name, json.dumps(value, ensure_ascii=False, sort_keys=True).encode())


def _joined() -> dict[str, dict[str, dict]]:
    """board -> member id -> {email, sub, at}. Only entries whose HMAC is right: written by this code after a press."""
    out: dict[str, dict[str, dict]] = {}
    bad = 0
    for board, people in _load("joined.json", {}).items():
        for mid, e in (people.items() if isinstance(people, dict) else ()):
            ok = (isinstance(e, dict) and isinstance(e.get("email"), str) and isinstance(e.get("sub"), str)
                  and _ID.fullmatch(str(mid)) and hmac.compare_digest(str(e.get("mac", "")), _mac(board, e["email"], e["sub"]))
                  and mid == email_id(e["email"]))
            if ok:
                out.setdefault(board, {})[mid] = e
            else:
                bad += 1
    if bad and "joined bad" not in B._warned:
        B._warned.add("joined bad")
        logger.error("board_page: %d entries in joined.json have no valid mark and let nobody in", bad)
    return out


def people(board: str, page: Optional[dict] = None) -> dict[str, dict]:
    """member id -> {"number"} (a WhatsApp member), or {"email"} (on the page only), with "email" and "sub" when set.
    Who is a member comes only from here: the config (Liran) and joined.json (after the approver's press)."""
    page = page or setting()
    if page is None:
        return {}
    own = page["boards"].get(board, {"emails": {}, "web": [], "approver": ""})
    out: dict[str, dict] = {}
    for number, b in B.members().items():
        if b == board:
            out[member_id(number)] = {"number": number, **({"email": own["emails"][number]} if number in own["emails"] else {})}
    taken = {e["email"] for e in out.values() if "email" in e} | set(own["web"])
    for email in own["web"]:
        out[email_id(email)] = {"email": email}
    if page["google"]:
        everywhere = {e for b in page["boards"].values() for e in (*b["emails"].values(), *b["web"])}
        for mid, e in _joined().get(board, {}).items():
            if e["email"] not in taken and e["email"] not in everywhere and mid not in out:
                out[mid] = {"email": e["email"], "sub": e["sub"], "joined": True}
    pins = _load("pins.json", {})
    for mid, e in out.items():
        pin = pins.get(mid)
        if "sub" not in e and "email" in e and isinstance(pin, dict) and pin.get("email") == _sha(e["email"]) and _SUB.fullmatch(str(pin.get("sub"))):
            e["sub"] = pin["sub"]
    return out


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token(board: str, member: str, now: Optional[float] = None) -> str:
    keys = _keys()
    if keys is None:
        raise ValueError("no keys")
    body = {"v": 1, "aud": AUDIENCE, "b": board, "m": member, "exp": int((now or time.time()) + LINK_SECONDS),
            "n": secrets.token_hex(16)}
    payload = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    return f"{payload}.{_b64(keys[0].sign(payload.encode()))}"


# ---------------------------------------------------------------- the link, by code, before the turn

def _ask(text: str) -> bool:
    return " ".join(str(text or "").lower().split()).rstrip(".!?") in ASKS


def answer(source: Any, event: Any) -> Optional[str]:
    """The gateway's reply for "board page", or None for every other message. Runs after board_files.receive."""
    try:
        page = setting()
        user = B._source_person(source) if page else ""
        if not user or not _ask(getattr(event, "text", "")) or not _ask(B._said.get(user, "")):
            return None  # a forward, a file's caption or anything else: the turn goes on as before
        if B.locked(user):
            return ("This chat read a board file, so I can't send a web address here. Send /new, then write: board page")
        now = time.time()
        recent = [t for t in _links.get(user, []) if t > now - 86400]
        if recent and recent[-1] > now - LINK_GAP and user in _last:
            return _last[user]
        if len(recent) >= LINKS_A_DAY:
            return f"You asked for {LINKS_A_DAY} links today. Try again tomorrow, or use your name and password."
        board = B.members()[user]
        reply = (f"Your board page link. It works once, in the next 30 minutes:\n{page['url']}/#t="
                 f"{make_token(board, member_id(user), now)}\n"
                 "Don't pass it on. Questions about a file still come here.")
        _links[user], _last[user] = [*recent, now], reply
        if len(_links) > 2000:
            _links.clear()
            _last.clear()
        logger.info("board_page: link sent to %s", B._key(user))
        return reply
    except Exception:
        logger.exception("board_page: no link")
        return None


# ---------------------------------------------------------------- the waiting folder

def _incoming(board: str = "") -> Path:
    return B._root() / ".incoming" / board if board else B._root() / ".incoming"


def _read_plain(path: Path, most: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("not a file")
        data = f.read(most + 1)
    if len(data) > most:
        raise ValueError("too big")
    return data


def put(board: str, upload: str, member: str, digest: str, name: str, data: bytes) -> str:
    """One PDF from the page into the waiting folder. Never into a board's own folder. Returns "ok" or why not."""
    if setting() is None:
        return "off"
    if not B._NAME.fullmatch(board) or board not in B.members().values():
        return "no board"
    if not _ID.fullmatch(upload) or not _ID.fullmatch(member) or not _SHA.fullmatch(digest):
        return "bad id"
    if member not in people(board):
        return "not a member"
    if len(data) > B.MAX_FILE or not data.startswith(b"%PDF-") or hashlib.sha256(data).hexdigest() != digest:
        return "not the same PDF"
    folder = _incoming(board)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (folder / f"{upload}.json").exists() or (folder / f"{upload}.result").exists():
        return "ok"  # the job asks again after a lost answer
    waiting = sum(p.stat().st_size for p in _incoming().glob("*/*.pdf") if p.is_file() and not p.is_symlink())
    if waiting + len(data) > MAX_WAITING:
        return "full"
    meta = {"by": member, "sha256": digest, "size": len(data), "name": B._clean_name(name), "at": time.time()}
    B._write(folder / f"{upload}.pdf", data)
    B._write(folder / f"{upload}.json", json.dumps(meta, ensure_ascii=False).encode())  # last: the sign it is whole
    logger.info("board_page: upload waiting, %d bytes", len(data))
    return "ok"


def _result(folder: Path, upload: str, result: dict) -> None:
    B._write(folder / f"{upload}.result", json.dumps({**result, "at": time.time()}).encode())
    for ending in (".pdf", ".json"):
        (folder / f"{upload}{ending}").unlink(missing_ok=True)


def take_in(force: bool = False) -> int:
    """In the gateway only: waiting PDFs into their boards, with board_files' own checks. Returns how many."""
    if not _take.acquire(blocking=False):
        return 0
    try:
        if (not force and time.time() - _taken[0] < TAKE_GAP) or setting() is None or not _incoming().is_dir():
            return 0
        _taken[0] = time.time()
        done = 0
        for folder in _incoming().iterdir():
            if not B._NAME.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
                continue
            numbers = people(folder.name)
            for marker in sorted(folder.glob("*.json")):
                upload = marker.stem
                if not _ID.fullmatch(upload):
                    continue
                try:
                    done += _take_one(folder, upload, numbers)
                except Exception:
                    logger.exception("board_page: an upload could not be taken in")
            for old in folder.glob("*.result"):
                if old.stat().st_mtime < time.time() - RESULT_DAYS * 86400:
                    old.unlink(missing_ok=True)
        if done:
            logger.info("board_page: took in %d uploads", done)
        return done
    except Exception:
        logger.exception("board_page: the waiting folder could not be read")
        return 0
    finally:
        _take.release()


def _take_one(folder: Path, upload: str, numbers: dict[str, dict]) -> int:
    meta = json.loads(_read_plain(folder / f"{upload}.json", 4096))
    if not isinstance(meta, dict) or not isinstance(meta.get("at"), (int, float)):
        _result(folder, upload, {"status": "refused", "why": "damaged"})
        return 0
    if meta["at"] < time.time() - WAIT_DAYS * 86400:
        _result(folder, upload, {"status": "refused", "why": "not taken in time; send it again"})
        return 0
    who = numbers.get(str(meta.get("by")))
    number = who.get("number", "") if who else ""
    if who is None or (number and B.members().get(number) != folder.name):
        _result(folder, upload, {"status": "refused", "why": "the sender is no longer a member"})
        return 0
    data = _read_plain(folder / f"{upload}.pdf", B.MAX_FILE)
    if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
        _result(folder, upload, {"status": "refused", "why": "damaged"})
        return 0
    try:  # a member on the page only has no number: the file is from "page:<id>"
        file, _new = B.keep_bytes(number, data, B._clean_name(meta.get("name")), board=folder.name,
                                  by="" if number else f"page:{meta['by']}")
    except B.Refused as why:
        _result(folder, upload, {"status": "refused", "why": str(why)})
        return 0
    _result(folder, upload, {"status": "taken", "file": int(file)})
    return 1


# ---------------------------------------------------------------- the export

def export() -> dict:
    """What the page may show, per board. Reads only. No phone number, no note, no file text."""
    page = setting()
    if page is None:
        return {"v": 1, "on": False}
    from gateway import board_tasks as T
    boards: dict[str, dict] = {}
    for board in sorted(set(B.members().values())):
        numbers = people(board, page)
        by = {(B._key(e["number"]) if "number" in e else f"page:{m}"): m for m, e in numbers.items()}
        index = B._index(board) if (B._root() / board).is_dir() else {"files": {}}
        files = [{"file": int(n), "name": f.get("name", ""), "at": int(f.get("at", 0)), "by": by.get(f.get("by"), "")}
                 for n, f in index["files"].items() if f.get("at", 0) >= time.time() - B.KEEP_DAYS * 86400]
        uploads = {}
        folder = _incoming(board)
        if folder.is_dir() and not folder.is_symlink():
            for path in folder.glob("*.result"):
                if _ID.fullmatch(path.stem):
                    try:
                        found = json.loads(_read_plain(path, 4096))
                        uploads[path.stem] = {k: found[k] for k in ("status", "file", "why") if k in found}
                    except (OSError, ValueError):
                        continue
            for path in folder.glob("*.json"):
                if _ID.fullmatch(path.stem):
                    uploads.setdefault(path.stem, {"status": "waiting"})
        entry = {"members": sorted(numbers), "files": files, "uploads": uploads}
        if page["tasks"]:
            rows = []
            for n, t in T._load(board)["tasks"].items():
                if t["status"] != "open":
                    continue
                row = T._short(n, t)
                row.pop("shared", None)
                if t["file"]:  # words from a chat with a board file: only the number, as in an open chat
                    row = {"task": row["task"], "hidden": True}
                rows.append(row)
            entry["tasks"] = sorted(rows, key=lambda r: (r.get("next_due") or "9999", r["task"]))
            entry["today"] = T._today().isoformat()
        boards[board] = entry
    return {"v": 1, "on": True, "at": int(time.time()), "boards": boards}


def state() -> dict:
    """The export, signed for the page (plan §12.3.4): {"v": 2, "p": payload, "s": signature}. The page takes it only
    with the right signature, at most 15 minutes old, and with a higher counter than the last one it took. The purpose
    is in the signed bytes, so a state can never pass as a link, nor a link as a state."""
    page = setting()
    keys = _keys()
    if keys is None:
        return {"v": 1, "on": False}
    body = export()
    if page is not None:
        asks_to = _asks_board(page)
        asks = _tidy(_load("asks.json", {"asks": {}}))["asks"] if asks_to else {}
        for board, entry in body["boards"].items():
            rows = []
            for mid, e in sorted(people(board, page).items()):
                row = {"id": mid}
                if page["google"] and "email" in e:
                    row["email"] = _sha(e["email"])
                    if _SUB.fullmatch(str(e.get("sub", ""))):
                        row["sub"] = e["sub"]
                rows.append(row)
            entry["people"] = rows
            if board == asks_to:
                entry["asks"] = {k: ("open" if a.get("status") == "sent" else a.get("status"))
                                 for k, a in asks.items() if isinstance(a, dict) and a.get("board") == board and _ID.fullmatch(k)
                                 and a.get("status") in ("open", "sent", "yes", "no", "closed")}
        body["google"], body["asks_to"] = page["google"], asks_to or None
    with _held():
        last = _load("counter.json", {"n": 0}).get("n", 0)
        n = max((last if isinstance(last, int) else 0) + 1, int(time.time() * 1000))
        _save("counter.json", {"n": n})
    body.update({"v": 2, "purpose": STATE_PURPOSE, "at": int(time.time()), "n": n})
    payload = _b64(json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode())
    return {"v": 2, "p": payload, "s": _b64(keys[0].sign(f"{STATE_PURPOSE}\n{payload}".encode()))}


# ---------------------------------------------------------------- ask to join, and the approver's press

CLOSED_TEXT = "This question is closed. Nobody was let in."
ANSWERED_TEXT = "This question was answered already."
_pressed: dict[str, str] = {}


def _tidy(data: dict) -> dict:
    now = time.time()
    asks = data.get("asks") if isinstance(data.get("asks"), dict) else {}
    for k in list(asks):
        a = asks[k]
        if not isinstance(a, dict) or not isinstance(a.get("at"), (int, float)) or a["at"] < now - (ASK_DAYS + NO_DAYS) * 86400:
            del asks[k]
        elif a.get("status") in ("open", "sent") and a["at"] < now - ASK_DAYS * 86400:
            a.update({"status": "closed", "email": "", "name": ""})
            a.pop("token", None)
    data["asks"] = asks
    data["no"] = [n for n in data.get("no", []) if isinstance(n, dict) and isinstance(n.get("until"), (int, float)) and n["until"] > now]
    data["times"] = [x for x in data.get("times", []) if isinstance(x, (int, float)) and x > now - 3600]
    return data


def _ask_name(value: Any) -> str:
    text = " ".join("".join(c for c in str(value or "") if not unicodedata.category(c).startswith("C")).split())
    ok = 3 <= len(text) <= 40 and all(c.isalpha() or c in " .'-" for c in text) and sum(c.isalpha() for c in text) >= 2
    return text if ok else ""


def take_asks(items: Any) -> dict:
    """Asks from the page (by the job). Each is data for the approver, nothing more: nobody gets in here."""
    page = setting()
    if page is None or not page["google"]:
        return {"ok": False, "why": "off"}
    board = _asks_board(page)
    if not board:
        return {"ok": False, "why": "no approver"}
    if not isinstance(items, list) or len(items) > ASKS_OPEN:
        return {"ok": False, "why": "bad"}
    known_emails, known_subs = set(), set()
    for b in set(B.members().values()):
        for e in people(b, page).values():
            if "email" in e:
                known_emails.add(e["email"])
            if e.get("sub"):
                known_subs.add(e["sub"])
    now, counts = time.time(), {"open": 0, "closed": 0, "bad": 0}
    with _held():
        data = _tidy(_load("asks.json", {"asks": {}, "no": [], "times": []}))
        for item in items:
            ask_id = str(item.get("id", "")) if isinstance(item, dict) else ""
            email = _email(item.get("email")) if isinstance(item, dict) else ""
            name = _ask_name(item.get("name")) if isinstance(item, dict) else ""
            sub = str(item.get("sub", "")) if isinstance(item, dict) else ""
            if not _ID.fullmatch(ask_id) or not email or not _SUB.fullmatch(sub):
                counts["bad"] += 1
                continue
            if ask_id in data["asks"]:
                continue  # the job sends again after a lost answer
            live = [a for a in data["asks"].values() if a.get("status") in ("open", "sent")]
            if (not name or email in known_emails or sub in known_subs  # no self-approval: a member, or the approver
                    or any(a.get("email") == email or a.get("sub") == sub for a in live)):
                status = "closed"
            elif any(n.get("email") == _sha(email) or n.get("sub") == sub for n in data["no"]):
                status = "no"
            elif len(live) >= ASKS_OPEN:
                status = "closed"
            else:
                status = "open"
            counts["open" if status == "open" else "closed"] += 1
            keep = {"email": email, "name": name, "sub": sub} if status == "open" else {"email": "", "name": "", "sub": sub}
            data["asks"][ask_id] = {"board": board, "at": now, "status": status, **keep}
        _save("asks.json", data)
    logger.info("board_page: asks taken in, %d open, %d closed, %d bad", counts["open"], counts["closed"], counts["bad"])
    return {"ok": True, **counts}


def waiting() -> dict:
    """For the approver's daily message: how many wait, per board. No email, no name."""
    page = setting()
    board = _asks_board(page) if page else ""
    if not board:
        return {}
    data = _tidy(_load("asks.json", {"asks": {}}))
    return {board: sum(1 for a in data["asks"].values() if a.get("status") in ("open", "sent"))}


def _due(user: str) -> list[dict]:
    """The questions to send the approver now, marked as sent. At most 3 unanswered at a time and 10 an hour."""
    page = setting()
    board = _asks_board(page) if page and user else ""
    if not board or page["boards"][board]["approver"] != user:
        return []
    now, out = time.time(), []
    with _held():
        data = _tidy(_load("asks.json", {"asks": {}, "no": [], "times": []}))
        unanswered = sum(1 for a in data["asks"].values() if a.get("status") == "sent" and a.get("board") == board)
        room = min(ASKS_AT_ONCE - unanswered, ASKS_AN_HOUR - len(data["times"]))
        for _k, a in sorted(data["asks"].items(), key=lambda kv: kv[1]["at"]):
            if room <= 0:
                break
            if a.get("status") == "open" and a.get("board") == board:
                a.update({"status": "sent", "token": secrets.token_hex(16), "sent": now})
                data["times"].append(now)
                out.append({"token": a["token"], "name": a["name"], "email": a["email"]})
                room -= 1
        if out:
            _save("asks.json", data)
    return out


def _unsend(token: str) -> None:
    with _held():
        data = _load("asks.json", {"asks": {}})
        for a in data["asks"].values():
            if a.get("token") == token and a.get("status") == "sent":
                a["status"] = "open"
                a.pop("token", None)
        _save("asks.json", data)


def question(to: str, q: dict) -> dict:
    """The question, in Meta's shape. The name and email are plain text in the body; buttons carry only the token."""
    body = (f"Someone wants to see the board page.\n\nName they give: {q['name']}\nGoogle email: {q['email']}\n\n"
            "Let them in? Say yes only if you know who this is.")
    button = lambda choice, title: {"type": "reply", "reply": {"id": f"pbask:{choice}:{q['token']}", "title": title}}  # noqa: E731
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "interactive",
            "interactive": {"type": "button", "body": {"text": body}, "action": {"buttons": [button("yes", "Let them in"), button("no", "No")]}}}


def _press(event: Any) -> Optional[tuple[bool, str]]:
    """(yes?, token) for a press on one of our buttons; (False, "") for a pbask: id that is not well formed; None else."""
    raw = getattr(event, "raw_message", None)
    if not isinstance(raw, dict) or raw.get("type") != "interactive":
        return None
    inner = raw.get("interactive")
    reply = inner.get("button_reply") if isinstance(inner, dict) and inner.get("type") == "button_reply" else None
    pressed = str(reply.get("id") or "") if isinstance(reply, dict) else ""
    if not pressed.startswith("pbask:"):
        return None
    hit = _PRESS.fullmatch(pressed)
    return (hit.group(1) == "yes", hit.group(2)) if hit else (False, "")


def answer_press(user: str, allow: bool, token: str) -> str:
    """Counts only from the board's approver (the sender Meta signed), with the token of a question sent to them that is
    still open. Yes: the person is in joined.json and gets in at the next export. No: closed, no new ask for 30 days."""
    if token in _pressed:
        return _pressed[token]  # the durable queue runs a message twice: the same answer, nothing more
    page = setting()
    if page is None or not user or not _ID.fullmatch(token):
        return CLOSED_TEXT
    board = _asks_board(page)
    with _held():
        data = _tidy(_load("asks.json", {"asks": {}, "no": [], "times": []}))
        ask = next((a for a in data["asks"].values() if isinstance(a.get("token"), str) and hmac.compare_digest(a["token"], token)), None)
        if ask is None:
            return CLOSED_TEXT
        if ask.get("status") in ("yes", "no"):
            return ANSWERED_TEXT
        if ask.get("status") != "sent" or ask.get("board") != board or page["boards"][board]["approver"] != user:
            return CLOSED_TEXT
        email, sub, now = ask["email"], ask["sub"], time.time()
        if allow:
            joined = _load("joined.json", {})
            joined.setdefault(board, {})[email_id(email)] = {"email": email, "sub": sub, "at": now, "mac": _mac(board, email, sub)}
            _save("joined.json", joined)
            reply = "Done: they can open the board page now. Liran can take them out again."
        else:
            data["no"].append({"email": _sha(email), "sub": sub, "until": now + NO_DAYS * 86400})
            reply = "Done: not let in. They can't ask again for 30 days."
        ask.update({"status": "yes" if allow else "no", "done": now, "email": "", "name": ""})
        ask.pop("token", None)
        _save("asks.json", data)
    _pressed[token] = reply
    if len(_pressed) > 200:
        _pressed.clear()
    logger.info("board_page: the approver %s", "let someone in" if allow else "did not let someone in")
    return reply


async def before_turn(runner: Any, source: Any, event: Any) -> Optional[str]:
    """In the gateway, before the turn: a press on our buttons (never reaches the model), the link, and the approver's
    open questions (sent by code; the approver's own message then goes on to the turn as always)."""
    import asyncio
    press = _press(event)
    if press is not None:
        try:
            return await asyncio.to_thread(answer_press, B._source_person(source), *press)
        except Exception:
            logger.exception("board_page: a press could not be read")
            return CLOSED_TEXT
    link = await asyncio.to_thread(answer, source, event)
    if link is not None:
        return link
    try:
        user = B._source_person(source)
        due = await asyncio.to_thread(_due, user) if user else []
        if due:
            adapter = runner._delivery_adapter_for(source)
            for q in due:
                _ids, err = await adapter._post_messages(question(user, q), fail_log="board_page: a question could not be sent",
                                                         reject_log="board_page: a question was refused (%d): %s")
                if err is not None:
                    await asyncio.to_thread(_unsend, q["token"])
                else:
                    logger.info("board_page: a question went to the approver")
    except Exception:
        logger.exception("board_page: the questions could not be sent")
    return None


def take_pins(items: Any) -> dict:
    """Google's sub of a member, from the page's checked sign-in (by the job). The first one counts; another sub for the
    same email is refused (plan §12.5); a new email in the config clears it."""
    page = setting()
    if page is None or not page["google"] or not isinstance(items, list) or len(items) > 200:
        return {"ok": False, "why": "off" if page is None or not page["google"] else "bad"}
    counts = {"pinned": 0, "refused": 0}
    with _held():
        pins = _load("pins.json", {})
        for item in items:
            board, mid, sub = (str(item.get(k, "")) for k in ("board", "member", "sub")) if isinstance(item, dict) else ("", "", "")
            who = people(board, page).get(mid) if B._NAME.fullmatch(board) and _ID.fullmatch(mid) and _SUB.fullmatch(sub) else None
            if who is None or "email" not in who or who.get("joined"):
                counts["refused"] += 1
                continue
            if who.get("sub"):
                counts["pinned" if who["sub"] == sub else "refused"] += 1
                continue
            pins[mid] = {"sub": sub, "email": _sha(who["email"]), "at": time.time()}
            counts["pinned"] += 1
        _save("pins.json", pins)
    if counts["refused"]:
        logger.warning("board_page: %d sign-in pins refused", counts["refused"])
    return {"ok": True, **counts}


def remove(member: str) -> str:
    """Liran, on a card: someone the approver let in goes out. Members in the config are changed in the config."""
    if not _ID.fullmatch(member):
        return "bad id"
    with _held():
        joined = _load("joined.json", {})
        found = any(isinstance(v, dict) and v.pop(member, None) is not None for v in joined.values())
        _save("joined.json", joined)
        pins = _load("pins.json", {})
        pins.pop(member, None)
        _save("pins.json", pins)
    return "removed" if found else "not found"


def unpin(member: str) -> str:
    if not _ID.fullmatch(member):
        return "bad id"
    with _held():
        pins = _load("pins.json", {})
        found = pins.pop(member, None) is not None
        _save("pins.json", pins)
    return "unpinned" if found else "not found"


def check() -> dict:
    """What this code reads from the config, for Liran's card before a restart. Counts only: no number, no email."""
    page = setting()
    if page is None:
        return {"on": False, "why": _problem[0] or "page or boards not set", "left_out": sorted(_ignored)}
    joined = _joined()
    return {"on": True, "url": page["url"], "tasks": page["tasks"], "google": page["google"],
            "asks_to": _asks_board(page) or None, "left_out": sorted(_ignored),
            "boards": {b: {"chat_members": sum(1 for x in B.members().values() if x == b), "emails": len(e["emails"]),
                           "page_only": len(e["web"]), "approver": bool(e["approver"]), "let_in": len(joined.get(b, {}))}
                       for b, e in sorted(page["boards"].items()) if b in B.members().values()}}


def _stdin_json() -> Any:
    raw = sys.stdin.buffer.read(MAX_IN + 1)
    if len(raw) > MAX_IN:
        raise ValueError("too large")
    return json.loads(raw)


def _main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "keygen" and len(argv) == 1:
        print(keygen())
    elif command == "public-key" and len(argv) == 1:
        print(public_key())
    elif command == "export" and len(argv) == 1:
        json.dump(export(), sys.stdout, ensure_ascii=False)
        print()
    elif command == "state" and len(argv) == 1:
        json.dump(state(), sys.stdout)
        print()
    elif command == "check" and len(argv) == 1:
        found = check()
        print(json.dumps(found, indent=1))
        return 0 if found["on"] else 1
    elif command == "waiting" and len(argv) == 1:
        print(json.dumps(waiting()))
    elif command in ("ask", "pin") and len(argv) == 1:
        try:
            items = _stdin_json()
        except ValueError:
            items = None
        found = (take_asks if command == "ask" else take_pins)(items)
        print(json.dumps(found))
        return 0 if found.get("ok") else 2
    elif command in ("remove", "unpin") and len(argv) == 2:
        print((remove if command == "remove" else unpin)(argv[1]))
    elif command == "put" and len(argv) == 6:
        board, upload, member, digest, name = argv[1:]
        try:
            name = base64.urlsafe_b64decode(name + "=" * (-len(name) % 4)).decode("utf-8")[:200]
        except ValueError:
            name = ""
        data = sys.stdin.buffer.read(B.MAX_FILE + 1)
        why = put(board, upload, member, digest, name, data)
        print(json.dumps({"ok": why == "ok", "why": why}))
        return 0 if why == "ok" else 2
    else:
        print("usage: python -m gateway.board_page keygen | public-key | check | export | state | waiting | ask | pin"
              " | remove <id> | unpin <id> | put <board> <upload> <member> <sha256> <name>", file=sys.stderr)
        return 64
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(_main(sys.argv[1:]))
