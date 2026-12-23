"""Someone who may not write to this Agent can ask to be let in (agentglob/access-requests/README.md).

config.yaml:

    gateway:
      access_requests: [telegram, slack]   # the channels where a stranger can ask

Not set, or not a list of names: nothing changes. Asking never lets anyone in and starts no model run: the request is
written to a file that the AgentGlob dashboard reads, and an owner allows it there. Log lines here never carry an id.
"""
import asyncio
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CHANNELS = frozenset({"telegram", "slack"})
KEEP_SECONDS = 24 * 3600
MOST = 50  # waiting at once per channel; more get no answer
REPLY = "Your request was sent to the owner. You can write here once they allow it."
_OFF: frozenset[str] = frozenset()
_cache: dict[str, tuple[Any, frozenset[str]]] = {}
_lock = threading.Lock()
_tasks: set[asyncio.Task] = set()


def _parse(raw: str) -> frozenset[str]:
    if "access_requests" not in raw:
        return _OFF
    import hermes_yaml
    doc = hermes_yaml.safe_load(raw)
    gateway = doc.get("gateway") if isinstance(doc, dict) else None
    listed = gateway.get("access_requests") if isinstance(gateway, dict) else None
    return CHANNELS & {c for c in listed if isinstance(c, str)} if isinstance(listed, list) else _OFF


def enabled(channel: str) -> bool:
    """Whether strangers can ask on this channel; config.yaml is read again when it changes. Unreadable: they can't."""
    from hermes_constants import get_hermes_home
    home = str(get_hermes_home())
    path = Path(home, "config.yaml")
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if home not in _cache or _cache[home][0] != stamp:
            _cache[home] = (stamp, _OFF)
            _cache[home] = (stamp, _parse(path.read_text(encoding="utf-8-sig")))
        return channel in _cache[home][1]
    except FileNotFoundError:
        return False
    except Exception as err:  # whatever the parser raises: a setting that can't be read is off
        logger.warning("access_requests can't be read (%s), so nobody can ask", type(err).__name__)
        return False


def _file(channel: str) -> Path:
    from hermes_constants import get_hermes_home
    return Path(get_hermes_home(), "access-requests", f"{channel}.json")


def _waiting(path: Path, now: float) -> list[dict[str, Any]]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))["requests"]
        return [r for r in found if isinstance(r, dict) and 0 <= now - r["at"] < KEEP_SECONDS and isinstance(r["id"], str)]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("The access requests file can't be read; it starts again")
        return []


def _clean(name: Any, user_id: str) -> str:
    text = "".join(c for c in str(name or "") if c.isprintable()).strip()[:80]
    return "" if text == user_id else text


def _save(channel: str, user_id: str, name: str = "") -> bool:
    """Puts them on the list, or fills in the name of someone who is on it. True = they are new."""
    path, now = _file(channel), time.time()
    with _lock:
        waiting = _waiting(path, now)
        there = next((r for r in waiting if r["id"] == user_id), None)
        if there is None and len(waiting) >= MOST:
            return False
        if there is not None and (not name or there.get("name") == name):
            return False
        if there is None:
            waiting.append({"id": user_id, "name": name, "at": int(now)})
        else:
            there["name"] = name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            json.dump({"requests": waiting}, out)
        os.replace(part, path)
        return there is None


async def _answer(adapter: Any, channel: str, chat_id: str, user_id: str) -> None:
    try:
        if channel == "slack":  # its events carry no name
            _save(channel, user_id, _clean(await adapter._resolve_user_name(user_id, chat_id), user_id))
        await adapter.send(chat_id, REPLY)
    except Exception as err:
        logger.warning("The answer to an access request on %s failed: %s", channel, type(err).__name__)


def ask(adapter: Any, channel: str, chat_id: Any, user_id: Any, name: Any = "") -> bool:
    """A person who is not let in wrote a direct message. True = this channel takes requests, so nothing else may answer
    them. The first message in 24 hours gets one fixed reply. The message itself is not looked at."""
    if not enabled(channel):
        return False
    who = str(user_id or "")
    try:
        new = bool(who and chat_id) and _save(channel, who, _clean(name, who))
    except OSError as err:
        logger.warning("An access request on %s was not kept: %s", channel, type(err).__name__)
        return True
    if new and adapter is not None:
        task = asyncio.get_running_loop().create_task(_answer(adapter, channel, str(chat_id), who))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return True
