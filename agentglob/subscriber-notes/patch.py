"""Puts subscriber_notes.py into Hermes and calls it. Stops the build when upstream, or the limited-users
layer this one sits on, moved a line it needs."""
import pathlib
import py_compile
import shutil
import sys

ROOT = pathlib.Path(sys.argv[1])


def change(place: str, *pairs: tuple[str, str], end: str = "") -> None:
    path = ROOT / place
    text = path.read_text()
    for old, new in pairs:
        if text.count(old) != 1:
            sys.exit(f"patch: {place} no longer has this line exactly once: {old.strip().splitlines()[0]}")
        text = text.replace(old, new)
    path.write_text(text + end)
    py_compile.compile(str(path), doraise=True)


def needs(place: str, *lines: str) -> None:
    text = (ROOT / place).read_text()
    for line in lines:
        if text.count(line) != 1:
            sys.exit(f"patch: {place} no longer has: {line}")


if (ROOT / "tools/subscriber_note_tool.py").exists():
    sys.exit("patch: tools/subscriber_note_tool.py is already there")
shutil.copy(pathlib.Path(__file__).with_name("subscriber_notes.py"), ROOT / "gateway/subscriber_notes.py")
py_compile.compile(str(ROOT / "gateway/subscriber_notes.py"), doraise=True)

# The tool. Up to 0.23 Hermes imported every tools/*.py that registers a tool; since 1.0 it imports only the
# modules on a fixed list, so ours goes on that list. Without it the tool is silently never there.
needs("tools/registry.py", "def no_cache_check_fn(fn: Callable) -> Callable:", "def tool_error(message, **extra) -> str:",
      "    for mod_name in _TOOL_MODULES:\n")
change("tools/registry.py", ("_TOOL_MODULES: tuple[str, ...] = (\n", '_TOOL_MODULES: tuple[str, ...] = (\n    "tools.subscriber_note_tool",\n'))
(ROOT / "tools/subscriber_note_tool.py").write_text('''"""subscriber_note and owner_report: agentglob/subscriber-notes/README.md. Listed only when gateway.subscriber_notes is true."""
from gateway.subscriber_notes import REPORT_SCHEMA, REPORT_TOOL, SCHEMA, TOOL, TOOLSET, enabled, report, run
from tools.registry import no_cache_check_fn, registry

registry.register(name=TOOL, toolset=TOOLSET, schema=SCHEMA, check_fn=no_cache_check_fn(enabled),
                  handler=lambda args, **kw: run(args))
registry.register(name=REPORT_TOOL, toolset=TOOLSET, schema=REPORT_SCHEMA, check_fn=enabled,
                  handler=lambda args, **kw: report(args))
''')
py_compile.compile(str(ROOT / "tools/subscriber_note_tool.py"), doraise=True)

# Its toolset, so a turn can be given it by name.
needs("tools/toolsets.py", "def _ts(description, tools=(), includes=(), **extra):", "\nTOOLSETS = {")
change("tools/toolsets.py", end='''

TOOLSETS["subscriber_notes"] = _ts("The note about the person in this chat (gateway.subscriber_notes)", ["subscriber_note", "owner_report"])
''')

# In view like a core tool, not behind tool_search, unless tools.tool_search.defer names it.
needs("tools/deferral.py", "def is_deferrable_tool_name(name: str, defer_tools: Optional[frozenset] = None) -> bool:")
change("tools/deferral.py", end='''

_agentglob_deferrable = is_deferrable_tool_name


def is_deferrable_tool_name(name: str, defer_tools: Optional[frozenset] = None) -> bool:
    if name in ("subscriber_note", "owner_report") and name not in (defer_tools or ()):
        return False
    return _agentglob_deferrable(name, defer_tools)
''')

# The tools of a chat turn: the limited-users layer's line, with the notes toolset added.
change("gateway/run_turn.py", (
    "        from gateway import limited_users\n"
    "        return limited_users.turn_toolsets(self, source, enabled), disabled\n",
    "        from gateway import limited_users, subscriber_notes\n"
    "        return subscriber_notes.with_toolset(source, limited_users.turn_toolsets(self, source, enabled)), disabled\n"))

# Someone on the short list may still keep their own note; nothing else is added to it.
needs("gateway/limited_users.py", "def _tool_names() -> set[str]:", "    if not limited_now() or name in _tool_names():\n")
change("gateway/limited_users.py", end='''

_agentglob_tool_names = _tool_names


def _tool_names() -> set[str]:
    from gateway.subscriber_notes import tool_names
    return _agentglob_tool_names() | tool_names()
''')

# The prompt: the sender's own note after memory and USER.md. Its own part, so it stays for a limited
# person, whose memory the limited-users layer leaves out.
change("agent/system_prompt.py", (
    "    volatile_parts: list[str] = [skills_prompt, *_memory_parts(agent)]\n",
    "    from gateway.subscriber_notes import prompt_part as _subscriber_note\n"
    "    volatile_parts: list[str] = [skills_prompt, *_memory_parts(agent), _subscriber_note()]\n"))

# Who the sender is: the ids the gateway binds for each turn.
needs("gateway/session_context.py", "def bound_session_env(name: str) -> str:",
      '"HERMES_SESSION_USER_ID", "HERMES_SESSION_USER_ID_ALT", "HERMES_SESSION_USER_NAME",',
      '"HERMES_SESSION_ACTOR_ID", "HERMES_SESSION_ACTOR_NAME",')
print("patch: ok")
