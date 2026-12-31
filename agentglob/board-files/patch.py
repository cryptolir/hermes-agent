"""Puts board_files.py into Hermes and calls it. Stops the build when upstream, or a layer this one sits on,
moved a line it needs."""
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


REV2_HOOK = "            if (_board_link := await asyncio.to_thread(board_page.answer, source, event)) is not None:\n"
HOOK = "            if (_board_link := await board_page.before_turn(self, source, event)) is not None:\n"
if (ROOT / "tools/board_file_tool.py").exists():
    # One new layer on a running release (BUILD.md): the layer is there with the Rev 2 board page. Everything of it
    # stays as it is but the four modules and the one hook line, which is all this version changes.
    if (ROOT / "gateway/run_inbound.py").read_text().count(REV2_HOOK) != 1:
        sys.exit("patch: tools/board_file_tool.py is already there, and not from the Rev 2 board page")
    change("gateway/run_inbound.py", (REV2_HOOK, HOOK))
    for name in ("board_files.py", "board_files_reader.py", "board_tasks.py", "board_page.py"):
        shutil.copy(pathlib.Path(__file__).with_name(name), ROOT / "gateway" / name)
        py_compile.compile(str(ROOT / "gateway" / name), doraise=True)
    print("patch: ok (on the Rev 2 layer)")
    sys.exit(0)
for name in ("board_files.py", "board_files_reader.py", "board_tasks.py", "board_page.py"):
    shutil.copy(pathlib.Path(__file__).with_name(name), ROOT / "gateway" / name)
    py_compile.compile(str(ROOT / "gateway" / name), doraise=True)

# The tool, on Hermes' fixed list of tool modules, and its toolset.
change("tools/registry.py", ("_TOOL_MODULES: tuple[str, ...] = (\n", '_TOOL_MODULES: tuple[str, ...] = (\n    "tools.board_file_tool",\n'))
(ROOT / "tools/board_file_tool.py").write_text('''"""board_file and board_task: agentglob/board-files/README.md. Listed only when gateway.board_files is set."""
from gateway import board_tasks
from gateway.board_files import SCHEMA, TOOL, TOOLSET, enabled, run
from tools.registry import no_cache_check_fn, registry

registry.register(name=TOOL, toolset=TOOLSET, schema=SCHEMA, check_fn=no_cache_check_fn(enabled),
                  handler=lambda args, **kw: run(args))
registry.register(name=board_tasks.TOOL, toolset=TOOLSET, schema=board_tasks.SCHEMA, check_fn=no_cache_check_fn(enabled),
                  handler=lambda args, **kw: board_tasks.run(args))
''')
py_compile.compile(str(ROOT / "tools/board_file_tool.py"), doraise=True)
change("tools/toolsets.py", end='''

TOOLSETS["board_files"] = _ts("PDF files and tasks shared by the members of a board (gateway.board_files)", ["board_file", "board_task"])
''')
change("tools/deferral.py", ('    if name in ("subscriber_note", "owner_report") and',
                             '    if name in ("subscriber_note", "owner_report", "board_file", "board_task") and'))

# The tools of a chat turn, and the short list of a limited person.
change("gateway/run_turn.py", (
    "        from gateway import limited_users, subscriber_notes\n"
    "        return subscriber_notes.with_toolset(source, limited_users.turn_toolsets(self, source, enabled)), disabled\n",
    "        from gateway import board_files, limited_users, subscriber_notes\n"
    "        return board_files.with_toolset(source, subscriber_notes.with_toolset(\n"
    "            source, limited_users.turn_toolsets(self, source, enabled))), disabled\n"))
change("gateway/limited_users.py", (
    "    return _agentglob_tool_names() | tool_names()\n",
    "    from gateway import board_files\n"
    "    return _agentglob_tool_names() | tool_names() | board_files.tool_names()\n"))

# The PDFs of a member, before anything else: a caption that starts with "/" would lose the file. Then the board page,
# by code: a press on its buttons, the link, and the approver's questions; the model sees none of them (board_page.py).
change("gateway/run_inbound.py", (
    "        limited_users.enter(self, source, event)\n",
    "        limited_users.enter(self, source, event)\n"
    "        if not is_internal:\n"
    "            from gateway import board_files, board_page\n"
    "            await asyncio.to_thread(board_files.receive, source, event)\n"
    + HOOK +
    "                return _board_link\n"))

# The lock: every tool call, everything that goes out on WhatsApp, and /new, which opens it.
change("agent/tool_executor.py", (
    '        block_message, block_error_type = limited_users.call_refusal(ref.name, ref.args), "limited_user"\n',
    '        block_message, block_error_type = limited_users.call_refusal(ref.name, ref.args), "limited_user"\n'
    "    if block_message is None:\n"
    "        from gateway import board_files\n"
    '        block_message, block_error_type = board_files.call_refusal(ref.name, ref.args), "board_files"\n'))
change("plugins/platforms/whatsapp_cloud/adapter.py", (
    '        """POST one /messages payload. Returns ``(response messages[], None)`` or ``([], error)``."""\n',
    '        """POST one /messages payload. Returns ``(response messages[], None)`` or ``([], error)``."""\n'
    "        from gateway import board_files\n"
    "        payload = board_files.outgoing(payload)\n"
    "        if payload is None:\n"
    '            return [], "held back: no web addresses in this chat"\n'))
change("gateway/slash_commands_session.py", (
    '        return EphemeralReply(f"{body}{_tip_line}")\n',
    "        from gateway import board_files\n"
    "        board_files.new_chat(source)\n"
    '        return EphemeralReply(f"{body}{_tip_line}")\n'))

change("agent/system_prompt.py", (
    "    volatile_parts: list[str] = [skills_prompt, *_memory_parts(agent), _subscriber_note()]\n",
    "    from gateway.board_files import prompt_part as _board_files\n"
    "    volatile_parts: list[str] = [skills_prompt, *_memory_parts(agent), _subscriber_note(), _board_files()]\n"))
print("patch: ok")
