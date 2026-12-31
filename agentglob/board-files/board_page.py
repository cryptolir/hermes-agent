"""Propi's side of the board page (claude-skills andy/PLAN-propi-shared-space.md, agentglob propi-board/).

config.yaml, next to the boards of board_files.py:

    gateway:
      board_files:
        boards: {...}
        page: {url: "https://propi-board.example.com", tasks: false}

Not set: nothing changes. Set but wrong, or no keys yet: off (one error line in the log).

- **The link.** A member writes exactly "board page" (or /board) in their own words. This code answers before the
  turn, so the model sees neither the ask nor the link. The link holds a token after "#", signed with an Ed25519 key
  that exists only in ``boards/.page/`` (0600). The page holds only the public key.
- **Member ids.** The page and the job never see a phone number: a member is an HMAC of the number with a second key
  in the same folder.
- **The waiting folder.** ``python -m gateway.board_page put`` (run by the DevAgents job in this container, as the
  Agent's user) checks a PDF from the page and puts it in ``boards/.incoming/<board>/``. Only the running gateway takes
  it into the board (``take_in``, on any message, at most once a minute), under board_files' lock.
- **The export.** ``python -m gateway.board_page export`` prints, per board, member ids, file names and dates, the
  answers for page uploads and (with ``tasks: true``) the tasks. It reads only; files are replaced whole.

Log lines hold counts, sizes and keys, never a number, a name or a title.
"""
import base64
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

_settings: dict[str, tuple[Any, Optional[dict]]] = {}
_links: dict[str, list[float]] = {}
_last: dict[str, str] = {}
_taken = [0.0]
_take = threading.Lock()


# ---------------------------------------------------------------- setting and keys

def _off(why: str) -> None:
    if why not in B._warned:
        B._warned.add(why)
        logger.error("board_page: %s. The board page is off until this is fixed", why)


def _parse(raw: str) -> Optional[dict]:
    if "page" not in raw:
        return None
    import hermes_yaml
    try:
        doc = hermes_yaml.safe_load(raw)
        page = doc["gateway"]["board_files"].get("page")
    except Exception:  # no gateway.board_files, or not YAML: board_files.py says so
        return None
    if page is None:
        return None
    if not isinstance(page, dict) or set(page) - {"url", "tasks"} or not isinstance(page.get("tasks", False), bool):
        return _off("page needs url, and tasks true or false")
    url = page.get("url")
    parts = urlsplit(url) if isinstance(url, str) else None
    if (not parts or parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query
            or parts.fragment or parts.username or parts.password or not re.fullmatch(r"[a-z0-9.-]+(:[0-9]+)?", parts.netloc)):
        return _off("page url must be https://<host>, no path")
    return {"url": f"https://{parts.netloc}", "tasks": page.get("tasks", False)}


def setting() -> Optional[dict]:
    """{"url", "tasks"} when the page is on: boards are set, page is set, and the keys are there."""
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


def _numbers_of(board: str) -> dict[str, str]:
    """member id -> number, for the members of one board now."""
    return {member_id(n): n for n, b in B.members().items() if b == board}


def put(board: str, upload: str, member: str, digest: str, name: str, data: bytes) -> str:
    """One PDF from the page into the waiting folder. Never into a board's own folder. Returns "ok" or why not."""
    if setting() is None:
        return "off"
    if not B._NAME.fullmatch(board) or board not in B.members().values():
        return "no board"
    if not _ID.fullmatch(upload) or not _ID.fullmatch(member) or not _SHA.fullmatch(digest):
        return "bad id"
    if member not in _numbers_of(board):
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
            numbers = _numbers_of(folder.name)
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


def _take_one(folder: Path, upload: str, numbers: dict[str, str]) -> int:
    meta = json.loads(_read_plain(folder / f"{upload}.json", 4096))
    if not isinstance(meta, dict) or not isinstance(meta.get("at"), (int, float)):
        _result(folder, upload, {"status": "refused", "why": "damaged"})
        return 0
    if meta["at"] < time.time() - WAIT_DAYS * 86400:
        _result(folder, upload, {"status": "refused", "why": "not taken in time; send it again"})
        return 0
    number = numbers.get(str(meta.get("by")))
    if number is None or B.members().get(number) != folder.name:
        _result(folder, upload, {"status": "refused", "why": "the sender is no longer a member"})
        return 0
    data = _read_plain(folder / f"{upload}.pdf", B.MAX_FILE)
    if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
        _result(folder, upload, {"status": "refused", "why": "damaged"})
        return 0
    try:
        file, _new = B.keep_bytes(number, data, B._clean_name(meta.get("name")))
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
        numbers = _numbers_of(board)
        by = {B._key(n): m for m, n in numbers.items()}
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


def _main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "keygen" and len(argv) == 1:
        print(keygen())
    elif command == "public-key" and len(argv) == 1:
        print(public_key())
    elif command == "export" and len(argv) == 1:
        json.dump(export(), sys.stdout, ensure_ascii=False)
        print()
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
        print("usage: python -m gateway.board_page keygen | public-key | export | put <board> <upload> <member> <sha256> <name>",
              file=sys.stderr)
        return 64
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(_main(sys.argv[1:]))
