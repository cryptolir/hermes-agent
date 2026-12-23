"""Who may use all of Hermes' tools in a chat, and what everyone else gets (agentglob/limited-users/README.md).

config.yaml:

    gateway:
      full_access_users: {whatsapp_cloud: ["9725..."], telegram: ["123"]}
      limited_toolsets: [web, vision, image_gen, tts, todo, clarify]   # optional, this is the default

Not set: nothing changes. Set but wrong or unreadable: nobody has full access. Over the API server (the web chat,
apps, andy) there is no person, so the session id is what has to be listed: api_server: ["andy-liran"]. Cron and the
command line are not chats and keep what they have. Log lines here never carry an id.
"""
import json
import logging
import os
import re
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator, NamedTuple, Optional

logger = logging.getLogger(__name__)

DEFAULT_TOOLSETS = ("web", "vision", "image_gen", "tts", "todo", "clarify")
NOT_CHATS = frozenset({"cron", "local", "cli"})
API = "api_server"
SAFE_COMMANDS = frozenset({"help", "whoami", "new", "stop", "status", "start"})
# Features outside the tool list that would show or change what belongs to other chats.
FEATURES_OFF = frozenset({
    "builtin_memory", "session_recall", "background_review", "context_references", "skills", "skill_inline_shell",
    "subdirectory_hints", "workspace_snapshot", "checkpoints", "delegation"})
_KEYS = ("full_access_users", "limited_toolsets")
# Arguments that are the person's own words. In any other one, a local path is a file to open or write.
_WORDS = frozenset({"prompt", "text", "question", "questions", "query", "instructions", "content", "choices", "todos"})
_PATH = re.compile(r"^(?:file:|[/~\\]|\.{1,2}[/\\]|[A-Za-z]:[/\\])", re.I)
# A name with a folder in it or a file ending is a file too, also when nothing by that name exists: a tool may
# make it, or open a file whose name only looks the same (another kind of space or accent).
_NAME = re.compile(r"[/\\]|\.[A-Za-z][A-Za-z0-9]{1,4}$")
_FILE_KEYS = ("image", "images", "file_path", "file_paths")
_PAGES = frozenset({"url", "urls"})
_MAKES_FILES = frozenset({"image_generate", "text_to_speech"})


class Limits(NamedTuple):
    users: dict[str, frozenset[str]]  # channel -> ids with full access
    toolsets: tuple[str, ...]


NOBODY = Limits({}, DEFAULT_TOOLSETS)
_seen: set[str] = set()  # homes whose config had the setting: a config that disappears later is broken, not unset
_warned: set[str] = set()
_cache: dict[str, tuple[Any, Optional[Limits]]] = {}
_now: ContextVar[tuple[bool, str]] = ContextVar("agentglob_limited", default=(False, ""))
_sessions: OrderedDict[str, bool] = OrderedDict()
_files: OrderedDict[str, set[str]] = OrderedDict()


def _broken(home: str, why: str) -> Limits:
    if why not in _warned:
        _warned.add(why)
        logger.error("full_access_users: %s. Nobody has full access in chats until this is fixed", why)
    _seen.add(home)
    return NOBODY


def _has_key(doc: Any) -> bool:
    if isinstance(doc, dict):
        return any(k in _KEYS or _has_key(v) for k, v in doc.items())
    return isinstance(doc, list) and any(map(_has_key, doc))


def _parse(raw: str, home: str) -> Optional[Limits]:
    if not any(k in raw for k in _KEYS):
        return None
    import hermes_yaml
    try:
        doc = hermes_yaml.safe_load(raw)
    except Exception:  # whatever the parser raises, the setting is there and can't be read
        return _broken(home, "config.yaml is not valid YAML")
    if not _has_key(doc):
        return None  # only in a comment
    gateway = doc.get("gateway") if isinstance(doc, dict) else None
    if not isinstance(gateway, dict) or not any(k in gateway for k in _KEYS):
        return _broken(home, "the setting is not under gateway")
    listed = gateway.get("full_access_users")
    if not isinstance(listed, dict):
        return _broken(home, "it is not a list of ids per channel")
    users = {}
    for channel, ids in listed.items():
        ids = ids if isinstance(ids, list) else [ids]
        if any(isinstance(i, bool) or not isinstance(i, (str, int)) for i in ids):
            return _broken(home, "an id is not a number or text")
        users[str(channel)] = frozenset(s for s in (str(i).strip().lstrip("+") for i in ids) if s)
    toolsets = gateway.get("limited_toolsets", list(DEFAULT_TOOLSETS))
    if not isinstance(toolsets, list) or not all(isinstance(t, str) for t in toolsets):
        return _broken(home, "limited_toolsets is not a list of names")
    _seen.add(home)
    return Limits(users, tuple(toolsets))


def limits() -> Optional[Limits]:
    """The setting of the active home, read again when config.yaml changes; None when it is not set."""
    from hermes_constants import get_hermes_home
    home = str(get_hermes_home())
    path = Path(home, "config.yaml")
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if home not in _cache or _cache[home][0] != stamp:
            _cache[home] = (stamp, _parse(path.read_text(encoding="utf-8-sig"), home))
        return _cache[home][1]
    except FileNotFoundError:
        return _broken(home, "config.yaml is gone") if home in _seen else None
    except (OSError, ValueError):
        return _broken(home, "config.yaml can't be read")


def _channel(source: Any) -> str:
    platform = getattr(source, "platform", None)
    return str(getattr(platform, "value", platform) or "")


def api_limited(session_id: Any) -> bool:
    """A turn over the API server: full tools only for a session id that is listed, letter for letter. The caller
    (our dashboard, andy) chooses the id; the dashboard never lets a visitor choose one."""
    found = limits()
    return found is not None and str(session_id or "") not in found.users.get(API, ())


def is_limited(source: Any, runner: Any = None) -> bool:
    """Whether a turn for ``source`` gets the short list. A chat where several people share one session is
    limited for all of them: one turn there can hold messages of more than one person."""
    if _channel(source) == API:
        return api_limited(getattr(source, "chat_id", None))
    if _channel(source) in NOT_CHATS or (found := limits()) is None:
        return False
    user = str(getattr(source, "user_id", None) or "").strip().lstrip("+")
    if not user or user not in found.users.get(_channel(source), ()):
        return True
    if getattr(source, "chat_type", None) == "dm":
        return False
    from gateway.session import is_shared_multi_user_session
    config = getattr(runner, "config", None)
    return is_shared_multi_user_session(
        source, group_sessions_per_user=getattr(config, "group_sessions_per_user", True) is True,
        thread_sessions_per_user=getattr(config, "thread_sessions_per_user", False) is True)


def _keep(table: OrderedDict, key: str, value: Any) -> None:
    table[key] = value
    table.move_to_end(key)
    while len(table) > 2000:
        table.popitem(last=False)


def enter(runner: Any, source: Any, event: Any = None) -> bool:
    """Bind the answer to this message or turn. Files the person attached stay readable for them."""
    limited = is_limited(source, runner)
    key = ""
    try:
        key = str(runner._session_key_for_source(source))
    except Exception:
        logger.debug("no session key for this message", exc_info=True)
    if _channel(source) == API:  # one name for the session in every way in, so its own pictures are found again
        key = _api_key(getattr(source, "chat_id", None))
    _now.set((limited, key))
    if key:
        _keep(_sessions, key, limited)
    if limited:
        _allow_files(key, getattr(event, "media_urls", None) or ())
    return limited


def _api_key(session_id: Any) -> str:
    return f"{API}:{session_id or ''}"


@contextmanager
def api_turn(session_id: Any) -> Iterator[bool]:
    """Bind the answer for one API turn, or for the pictures in its answer, and take it off again: these run on
    shared worker threads, which keep what was set in them for the next caller."""
    limited, key = api_limited(session_id), _api_key(session_id)
    _keep(_sessions, key, limited)
    token = _now.set((limited, key))
    try:
        yield limited
    finally:
        _now.reset(token)


def api_toolsets(enabled: list) -> list:
    return sorted(set(enabled) & set((limits() or NOBODY).toolsets)) if limited_now() else enabled


def limited_now() -> bool:
    return _now.get()[0]


def turn_toolsets(runner: Any, source: Any, enabled: list) -> list:
    if not enter(runner, source):
        return enabled
    found = limits() or NOBODY
    return sorted(set(enabled) & set(found.toolsets))


def _tool_names() -> set[str]:
    from tools.toolsets import resolve_toolset, validate_toolset
    return {tool for name in (limits() or NOBODY).toolsets if validate_toolset(name)
            for tool in resolve_toolset(name, include_registry=False)}


def tool_refusal(name: str) -> Optional[str]:
    """Any tool that isn't on the short list, however it was added: MCP, plugin, connector, memory, search."""
    if not limited_now() or name in _tool_names():
        return None
    return f"{name} is not available to this person."


def feature_off(feature: str) -> bool:
    return limited_now() and feature in FEATURES_OFF


def _real(path: Any) -> str:
    text = str(path).strip()
    if text.lower().startswith("file://"):
        text = text[len("file://"):]
    return os.path.realpath(os.path.expanduser(text))


def _allow_files(key: str, paths: Any) -> None:
    mine = _files.get(key) or set()
    mine.update(_real(p) for p in paths if isinstance(p, str) and _PATH.match(p.strip()))
    if mine:
        _keep(_files, key, mine)


def _own_file(key: str, path: Any) -> bool:
    return bool(key) and _real(path) in _files.get(key, ())


def _foreign_path(value: Any, key: str, names: bool = True) -> bool:
    if isinstance(value, dict):
        # url/urls are pages to fetch: "example.com" there is a site, not a file ending.
        return any(_foreign_path(v, key, names and k not in _PAGES) for k, v in value.items() if k not in _WORDS)
    if isinstance(value, (list, tuple)):
        return any(_foreign_path(v, key, names) for v in value)
    if not isinstance(value, str) or value.strip().lower().startswith(("http://", "https://", "data:")):
        return False
    # "state.db" with no slash is a file too when the working folder has one.
    text = value.strip()
    return bool(_PATH.match(text) or (names and _NAME.search(text)) or os.path.lexists(text)) and not _own_file(key, value)


def call_refusal(name: str, args: Any) -> Optional[str]:
    if (refused := tool_refusal(name)) is not None or not limited_now():
        return refused
    if _foreign_path(args if isinstance(args, dict) else {}, _now.get()[1]):
        return "Only files from this chat can be used here. Leave out any path of your own."
    return None


def note_result(name: str, result: Any) -> Any:
    """Remember the files a limited turn made itself, so they can be sent back."""
    if limited_now() and name in _MAKES_FILES:
        try:
            made = json.loads(result) if isinstance(result, str) else result
            for field in _FILE_KEYS if isinstance(made, dict) else ():
                value = made.get(field)
                _allow_files(_now.get()[1], value if isinstance(value, list) else [value])
        except ValueError:
            pass
    return result


def delivery_refused(path: Any, session_key: str = "") -> bool:
    """A reply of a limited turn may only attach files the person sent or the turn made."""
    limited, key = _now.get()
    if session_key:
        key = session_key
        if key in _sessions:
            limited = _sessions[key]
        elif not limited and limits() is not None:
            limited = not NOT_CHATS & set(key.split(":"))
    return limited and not _own_file(key, path)


def command_refusal(event: Any) -> Optional[str]:
    """Built-in, quick, plugin and skill commands alike: only the harmless ones."""
    command = event.get_command() if limited_now() else None
    if not command:
        return None
    from hermes_cli.commands import resolve_command
    found = resolve_command(command)
    if (found.name if found else command) in SAFE_COMMANDS:
        return None
    return "That command is not available to you here."


def slash_policy(channel: str) -> Any:
    """Who may run commands and answer approvals and pickers; None when the setting is not set."""
    if channel in NOT_CHATS or channel == API or (found := limits()) is None:
        return None
    from gateway.slash_access import SlashAccessPolicy
    return SlashAccessPolicy(True, found.users.get(channel, frozenset()), SAFE_COMMANDS)


def clarify_refusal(clarify_id: Any, actor_id: Any, extra: Any = None) -> Optional[str]:
    """A question a turn asked is answered by the person it asked, or by someone with full access. Hermes lets
    anyone in the chat answer it."""
    channel = str(extra.get("_agentglob_channel", "")) if isinstance(extra, dict) else ""
    policy = slash_policy(channel) if channel else None
    if limits() is None or (policy is None and not limited_now()):
        return None
    from approval.clarify_gateway import get_pending
    authority = getattr(get_pending(clarify_id), "authority", None)
    requester = str(authority.get("requester_id") or "").strip().lstrip("+") if isinstance(authority, dict) else ""
    actor = str(actor_id or "").strip().lstrip("+")
    if not requester or (actor and (actor == requester or (policy is not None and actor in policy.admin_user_ids))):
        return None
    return "\0no-requester"
