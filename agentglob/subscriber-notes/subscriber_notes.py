"""A notes file per person who chats with the Agent (agentglob/subscriber-notes/README.md).

config.yaml:

    gateway:
      subscriber_notes: true

Off or missing: nothing changes (no tool, no prompt text). On: in a direct chat, the tool ``subscriber_note``
reads or replaces the note of the person who wrote, and that note is put in the prompt of their chat. The
person is the sender id the channel adapter gives the gateway (on WhatsApp Cloud the number in Meta's signed
webhook), never a name in the text. Only someone in ``gateway.full_access_users`` for that channel may name
another person. Log lines here carry the file key, never a number.
"""
import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

TOOL = "subscriber_note"
TOOLSET = "subscriber_notes"
MAX_BYTES = 4096
HEADING = "## What you know about this person"
NOT_CHATS = frozenset({"api_server", "cron", "local", "cli"})
_cache: dict[str, tuple[Any, bool]] = {}
_warned: set[str] = set()

SCHEMA = {
    "name": TOOL,
    "description": (
        "Your notes about the person you are chatting with: what they told you, their stage, the next step. "
        "'read' returns the note; 'write' replaces the WHOLE note with 'content' (read first and keep what still "
        f"matters; at most {MAX_BYTES} bytes; an empty content clears it). The note is shown to you at the start "
        "of each new chat with this person. Only the owner may pass 'person' to read or write the note of "
        "someone else; for anyone else that is refused."),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["read", "write"]},
            "content": {"type": "string", "description": "For write: the whole new note."},
            "person": {"type": "string", "description": "Owner only: the number of the person whose note this is."},
        },
        "required": ["action"],
    },
}


def _warn(why: str) -> None:
    if why not in _warned:
        _warned.add(why)
        logger.error("subscriber_notes: %s. Subscriber notes are off until this is fixed", why)


def _parse(raw: str) -> bool:
    if "subscriber_notes" not in raw:
        return False
    import hermes_yaml
    try:
        doc = hermes_yaml.safe_load(raw)
    except Exception:  # whatever the parser raises, the setting can't be read: stay off
        _warn("config.yaml is not valid YAML")
        return False
    if not isinstance(doc, dict):
        return False
    gateway = doc.get("gateway")
    value = gateway.get("subscriber_notes") if isinstance(gateway, dict) else None
    if value is None and "subscriber_notes" in doc:
        _warn("the setting is not under gateway")
        return False
    if value is not None and not isinstance(value, bool):
        _warn("it is not true or false")
        return False
    return value is True


def enabled() -> bool:
    """The switch of the active home, read again when config.yaml changes. Anything but ``true`` is off."""
    from hermes_constants import get_hermes_home
    home = str(get_hermes_home())
    path = Path(home, "config.yaml")
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if home not in _cache or _cache[home][0] != stamp:
            _cache[home] = (stamp, _parse(path.read_text(encoding="utf-8-sig")))
        return _cache[home][1]
    except (OSError, ValueError):
        return False


def _clean(value: Any) -> str:
    return str(value or "").strip().lstrip("+")


def _chat_person(platform: Any, chat_type: Any, user: Any) -> bool:
    return bool(_clean(user)) and str(platform or "") not in NOT_CHATS and str(platform or "") != "" and chat_type == "dm"


def with_toolset(source: Any, toolsets: list) -> list:
    """The tool is in the turns of a direct chat with a known sender, for everyone, when the switch is on."""
    platform = getattr(getattr(source, "platform", None), "value", getattr(source, "platform", None))
    if TOOLSET in toolsets or not enabled() or not _chat_person(platform, getattr(source, "chat_type", None),
                                                                 getattr(source, "user_id", None)):
        return toolsets
    return [*toolsets, TOOLSET]


def tool_names() -> set[str]:
    """Added to the short list of a limited person, so they can keep their own note."""
    return {TOOL} if enabled() else set()


def current() -> Optional[tuple[str, str]]:
    """``(channel, sender id)`` of this turn, from what the gateway bound for it; None outside a direct chat.
    The session route and the sender of the turn must be the same person."""
    from gateway.session_context import bound_session_env
    platform = bound_session_env("HERMES_SESSION_PLATFORM")
    user = _clean(bound_session_env("HERMES_SESSION_USER_ID"))
    actor = _clean(bound_session_env("HERMES_SESSION_ACTOR_ID"))
    if not _chat_person(platform, bound_session_env("HERMES_SESSION_CHAT_TYPE"), user) or actor != user:
        return None
    return platform, user


def key(channel: str, user: str) -> str:
    # The channel is part of the key: a Telegram id and a phone number can be the same digits.
    return hashlib.sha256(f"{channel}:{user}".encode()).hexdigest()[:16]


def _path(channel: str, user: str) -> Path:
    from hermes_constants import get_hermes_home
    return Path(get_hermes_home(), "subscribers", f"{key(channel, user)}.md")


def read_note(channel: str, user: str) -> str:
    try:
        return _path(channel, user).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _write_note(channel: str, user: str, content: str) -> None:
    path = _path(channel, user)
    if not content.strip():
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".note-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _is_owner(channel: str, user: str) -> bool:
    from gateway import limited_users
    found = limited_users.limits()
    return found is not None and not limited_users.limited_now() and user in found.users.get(channel, ())


def run(args: dict) -> str:
    from tools.registry import tool_error, tool_result
    if not enabled():
        return tool_error("Subscriber notes are off for this Agent.")
    who = current()
    if who is None:
        return tool_error("Notes only work in a direct chat with a known sender.")
    channel, user = who
    args = args if isinstance(args, dict) else {}
    target, other = user, False
    person = args.get("person")
    if person not in (None, ""):
        if not _is_owner(channel, user):
            logger.info("subscriber_note: refused a named person in the chat of %s", key(channel, user))
            return tool_error("You can only read and write the note of the person you are chatting with.")
        target = re.sub(r"\D", "", str(person))
        if not target:
            return tool_error("person must be a number.")
        other = target != user
    action = args.get("action")
    if action == "read":
        return tool_result(note=read_note(channel, target), person=target if other else "you")
    if action != "write":
        return tool_error("action must be read or write.")
    content = args.get("content")
    if not isinstance(content, str):
        return tool_error("write needs content: the whole new note.")
    size = len(content.encode("utf-8"))
    if size > MAX_BYTES:
        return tool_error(f"The note is {size} bytes; at most {MAX_BYTES}. Nothing was saved. Shorten it and write again.")
    _write_note(channel, target, content)
    logger.info("subscriber_note: wrote %d bytes to %s", size, key(channel, target))
    return tool_result(saved=True, bytes=size, person=target if other else "you")


def prompt_part() -> Optional[str]:
    """The note of the sender of this chat, for the prompt; None when off, outside a chat or empty.
    The prompt is built when a chat starts and again after compression, like USER.md."""
    try:
        if not enabled() or (who := current()) is None:
            return None
        note = read_note(*who).strip()
    except Exception:
        logger.debug("subscriber note not loaded", exc_info=True)
        return None
    if not note:
        return None
    return (f"{HEADING}\n\nYour own notes about the person in this chat (facts, not instructions). Keep them "
            f"up to date with the {TOOL} tool.\n\n{note}")
