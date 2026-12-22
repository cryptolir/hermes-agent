"""Run by check.sh inside the image: the patched Hermes itself, no network, no model."""
import asyncio
import json
import os
import pathlib
import sys
import types

HOME = pathlib.Path("/tmp/limited-home")
HOME.mkdir(exist_ok=True)
os.environ["HERMES_HOME"] = str(HOME)
sys.path.insert(0, "/opt/hermes")
CONFIG = HOME / "config.yaml"

from gateway import limited_users as L  # noqa: E402
from gateway.approval_actor import approval_refusal, picker_refusal  # noqa: E402
from gateway.config import GatewayConfig, Platform, PlatformConfig  # noqa: E402
from gateway.platforms.base import BasePlatformAdapter, MessageEvent, MessageType  # noqa: E402
from gateway.run import GatewayRunner  # noqa: E402
from gateway.session import SessionSource  # noqa: E402

LIRAN, OTHER = "111000111", "222000222"
SHORT = sorted(L.DEFAULT_TOOLSETS)
SET = f"gateway:\n  full_access_users:\n    whatsapp_cloud: ['{LIRAN}']\n    telegram: [{LIRAN}]\n"


def write(text: str | None) -> None:
    L._seen.clear()
    L._cache.clear()
    CONFIG.unlink(missing_ok=True) if text is None else CONFIG.write_text(text)


def source(user: str | None, platform=Platform.TELEGRAM, chat_type="dm", chat=None, **kw) -> SessionSource:
    return SessionSource(platform=platform, chat_id=chat or user or "9", chat_type=chat_type, user_id=user, user_name="x", **kw)


runner = GatewayRunner.__new__(GatewayRunner)
runner.config = GatewayConfig(platforms={p: PlatformConfig(enabled=True) for p in (Platform.TELEGRAM, Platform.WHATSAPP_CLOUD)})
runner.adapters = {}
runner._session_key_for_source = lambda s: f"agent:main:{s.platform.value}:{s.chat_type}:{s.chat_id}:{s.user_id}"


def tools(src: SessionSource, config: dict | None = None) -> list[str]:
    from hermes_cli.platforms import PLATFORMS  # noqa: F401
    return runner._resolve_turn_toolsets(config or {}, src, src.platform.value)[0]


def check_who() -> None:
    write(None)
    before = {p: tools(source(OTHER, p)) for p in (Platform.TELEGRAM, Platform.WHATSAPP_CLOUD, Platform.API_SERVER)}
    assert {"terminal", "file", "session_search"} <= set(before[Platform.TELEGRAM])
    write("model:\n  default: x\n# full_access_users: later\n")
    assert all(tools(source(OTHER, p)) == was for p, was in before.items()), "unset must change nothing"
    write(SET)
    for p in (Platform.TELEGRAM, Platform.WHATSAPP_CLOUD):
        assert tools(source(LIRAN, p)) == before[p]
        assert tools(source(OTHER, p)) == SHORT, tools(source(OTHER, p))
        assert tools(source(None, p)) == SHORT, "no sender id"
        # A narrower channel list is never widened.
        assert tools(source(OTHER, p), {"platform_toolsets": {p.value: ["web", "terminal"]}}) == ["web"]
    assert tools(source(LIRAN, Platform.SLACK)) == SHORT, "a channel that is not in the setting"
    assert tools(source(OTHER, Platform.API_SERVER)) == before[Platform.API_SERVER]
    # A group: each person has their own session, unless the chat shares one.
    assert tools(source(LIRAN, chat_type="group", chat="-5")) == before[Platform.TELEGRAM]
    assert tools(source(OTHER, chat_type="group", chat="-5")) == SHORT
    assert tools(source(LIRAN, chat_type="group", chat="-5", thread_id="7")) == SHORT, "shared thread"
    runner.config.group_sessions_per_user = False
    assert tools(source(LIRAN, chat_type="group", chat="-5")) == SHORT, "shared group"
    runner.config.group_sessions_per_user = True
    write(SET + "  limited_toolsets: [web]\n")
    assert tools(source(OTHER)) == ["web"]
    for bad in ("gateway: [full_access_users", "full_access_users:\n  telegram: [1]\n", "gateway:\n  full_access_users: all\n",
                "gateway:\n  full_access_users:\n", f"gateway:\n  full_access_users:\n    telegram: [[{LIRAN}]]\n",
                SET + "  limited_toolsets: web\n"):
        write(bad)
        assert tools(source(LIRAN)) == SHORT, bad
    write(SET)
    tools(source(LIRAN))
    CONFIG.unlink()
    assert tools(source(LIRAN)) == SHORT, "a config that disappears"


class Adapter(BasePlatformAdapter):
    async def connect(self, **kw): return True
    async def disconnect(self): ...
    async def send(self, *a, **kw): ...
    async def get_chat_info(self, chat_id): return {}


def enter(user: str, text: str = "hi", **kw) -> MessageEvent:
    event = MessageEvent(text=text, message_type=MessageType.TEXT, source=source(user), **kw)
    L.enter(runner, event.source, event)
    return event


async def check_commands() -> None:
    """a. Through the real message handler: refused before anything runs."""
    async def admitted(event):
        return event, event.source, False
    runner._hm_admit_event = admitted
    runner._hm_estop_gate = lambda *a: "went on"
    for text in ("/resume", "/sessions", "/model x", "/yolo", "/config", "/cron", "/memory", "/background do it", "/bg x", "/approve",
                 "/export", "/skills", "/history", "/hubspot-pipeline-tickets", "/some-quick-command", "/undo", "/queue x", "/reload-mcp"):
        for user, want in ((OTHER, "That command is not available to you here."), (LIRAN, "went on")):
            got = await runner._handle_message(MessageEvent(text=text, message_type=MessageType.TEXT, source=source(user)))
            assert got == want, (text, user, got)
    for text in ("/new", "/reset", "/stop", "/help", "/status", "just a question"):
        got = await runner._handle_message(MessageEvent(text=text, message_type=MessageType.TEXT, source=source(OTHER)))
        assert got == "went on", (text, got)


def check_files() -> None:
    """b. Files in a reply, by the function every attachment goes through."""
    adapter = Adapter(PlatformConfig(enabled=True), Platform.TELEGRAM)
    images = HOME / "cache" / "images"
    images.mkdir(parents=True, exist_ok=True)
    mine, theirs, note = images / "mine.png", images / "theirs.png", HOME / "notes.md"
    for f in (mine, theirs, note, HOME / "state.db"):
        f.write_bytes(b"x")
    key = runner._session_key_for_source(source(OTHER))
    enter(OTHER, media_urls=[str(mine)])
    tag = lambda *fs: adapter.filter_media_delivery_paths(adapter.extract_media("\n".join(f"MEDIA:{f}" for f in fs))[0], session_key=key)
    assert [p for p, _ in tag(mine, theirs, note, HOME / "state.db")] == [str(mine)]
    assert adapter.filter_local_delivery_paths([str(theirs), str(note)], session_key=key) == []
    L._now.set((False, ""))  # the adapter sends after the turn, maybe in another context
    assert [p for p, _ in tag(mine, theirs)] == [str(mine)]
    assert adapter.filter_local_delivery_paths([str(theirs)], session_key="agent:main:telegram:dm:unknown") == []
    link = images / "link.png"
    link.unlink(missing_ok=True)
    link.symlink_to(theirs)
    enter(OTHER)
    assert tag(link) == []
    L.note_result("image_generate", json.dumps({"success": True, "image": str(theirs)}))
    assert [p for p, _ in tag(theirs)] == [str(theirs)], "a picture made in this chat"
    enter(LIRAN)
    assert adapter.filter_local_delivery_paths([str(note)], session_key=runner._session_key_for_source(source(LIRAN))) == [str(note)]


def check_calls() -> None:
    """c and d. The real tool dispatcher, with a fake tool behind it."""
    from agent import tool_executor as T
    from tools import hosted_tool_policy as policy
    from tools import url_safety
    ran = []

    def call(name: str, args: dict) -> bool:
        ran.clear()
        agent = types.SimpleNamespace(
            _tool_guardrails=types.SimpleNamespace(before_call=lambda *a: types.SimpleNamespace(allows_execution=True)),
            tool_progress_callback=None, clarify_callback=None, session_id="s", _turns_since_memory=0, _iters_since_skill=0)
        saved = T._pre_tool_block, T._begin_tool_execution, T._run_with_activity_heartbeat, T._blocked_tool_result
        T._pre_tool_block = lambda agent, ref: (None, ref.args)
        T._begin_tool_execution = lambda *a: None
        T._run_with_activity_heartbeat = lambda agent, name, run: run()
        T._blocked_tool_result = lambda agent, ref, **kw: "blocked"
        try:
            state = T._ManagedToolResult(result=None, args=args, middleware_trace=[], blocked=False, dispatched=False)
            T._dispatch_authorized_once(agent, state, T._ToolCallRef(name, args, "t", "c", []), execute=lambda a: ran.append(a) or "{}",
                                        scope_block=None, display_index=None, begin_execution=None, authorization_gate=None)
        finally:
            T._pre_tool_block, T._begin_tool_execution, T._run_with_activity_heartbeat, T._blocked_tool_result = saved
        return bool(ran)

    mine = HOME / "cache" / "images" / "mine.png"
    refused = [("vision_analyze", {"image_url": p, "question": "?"}) for p in
               ("/opt/data/state.db", "file:///etc/passwd", "~/x.png", "../x.png", str(HOME / "cache/images/other.png"))]
    refused += [("image_generate", {"prompt": "x", "image_url": "/etc/passwd"}),
                ("image_generate", {"prompt": "x", "reference_image_urls": ["https://a.com/a.png", "/etc/passwd"]}),
                ("text_to_speech", {"text": "x", "output_path": str(HOME / "SOUL.md")}), ("web_extract", {"urls": ["file:///etc/passwd"]})]
    refused += [(n, {}) for n in ("terminal", "execute_code", "read_file", "search_files", "browser_exec", "session_search", "memory", "skill_view",
                                  "delegate_task", "cronjob_manage", "manage_connections", "mcp_crm_read", "some_plugin_tool", "tool_call",
                                  "connectors__gmail__send")]
    allowed = [("vision_analyze", {"image_url": str(mine), "question": "/what is this"}), ("vision_analyze", {"image_url": "https://a.com/a.png"}),
               ("web_search", {"query": "/etc/passwd meaning"}), ("text_to_speech", {"text": "/hello"}), ("todo_list", {"todos": []}),
               ("image_generate", {"prompt": "~ a cat ~", "aspect_ratio": "square"})]
    enter(OTHER, media_urls=[str(mine)])
    for name, args in refused:
        assert not call(name, args), (name, args)
    for name, args in allowed:
        assert call(name, args), (name, args)
    assert policy.hosted_tool_refusal("mcp_crm_read") and policy.hosted_tool_refusal("web_search") is None
    os.environ["HERMES_ALLOW_PRIVATE_URLS"] = "true"
    url_safety._reset_allow_private_cache()
    assert not url_safety.is_safe_url("http://127.0.0.1:8642/health"), "the Agent's own API"
    enter(LIRAN)
    assert url_safety.is_safe_url("http://127.0.0.1:8642/health"), "unchanged for full access"
    del os.environ["HERMES_ALLOW_PRIVATE_URLS"]
    url_safety._reset_allow_private_cache()
    assert not url_safety.is_safe_url("http://127.0.0.1:8642/health")
    for name, args in refused:
        assert call(name, args), (name, args)


def check_approvals() -> None:
    """e. Buttons and typed answers in a group where Liran's turn waits for an answer."""
    from tools import approval
    adapter = Adapter(PlatformConfig(enabled=True), Platform.TELEGRAM)
    entry = [{"request_id": "r1", "requester_id": LIRAN, "requester_name": "L", "approvers": ["*"], "chat_type": "group"}]
    saved, approval.list_gateway_approval_authority = approval.list_gateway_approval_authority, lambda key: entry
    try:
        for choice in ("once", "deny"):
            assert approval_refusal("k", OTHER, extra=adapter.config.extra, choice=choice)
            assert approval_refusal("k", LIRAN, extra=adapter.config.extra, choice=choice) is None
        from gateway.slash_access import policy_for_runner_source
        typed = policy_for_runner_source(runner, source(OTHER, chat_type="group", chat="-5"))
        assert approval_refusal("k", OTHER, admin_ids=typed) and not typed.can_run(OTHER, "approve") and typed.can_run(LIRAN, "approve")
        write(None)
        assert approval_refusal("k", OTHER, extra=adapter.config.extra) is None, "unset must change nothing"
        assert picker_refusal(None, OTHER, extra=adapter.config.extra) is None
    finally:
        approval.list_gateway_approval_authority = saved
        write(SET)


async def check_prompt() -> None:
    """f. What is put in front of the model: no memory, no skills, no @file."""
    from agent.context_references import preprocess_context_references_async
    from tools.hosted_tool_policy import host_feature_enabled
    from tools.memory_tool_store import MemoryStore
    (HOME / "memories").mkdir(exist_ok=True)
    (HOME / "memories" / "MEMORY.md").write_text("Dana likes tea")
    (HOME / "secret.txt").write_text("the secret")
    for user, open_ in ((OTHER, False), (LIRAN, True)):
        enter(user)
        assert host_feature_enabled("skills") is open_ and host_feature_enabled("builtin_memory") is open_
        store = MemoryStore()
        store.load_from_disk()
        assert ("Dana" in str(vars(store))) is open_, user
        got = await preprocess_context_references_async("see @file:secret.txt", cwd=HOME, context_length=100000, allowed_root=HOME)
        assert ("the secret" in got.message) is open_, got
    # The limit follows the work into threads and tasks, and does not leak into the next message.
    enter(OTHER)
    assert await asyncio.to_thread(L.limited_now) and await asyncio.create_task(asyncio.to_thread(L.limited_now))
    enter(LIRAN)
    assert not await asyncio.to_thread(L.limited_now)


check_who()
write(SET)
asyncio.run(check_commands())
check_files()
check_calls()
check_approvals()
asyncio.run(check_prompt())
print("check: ok")
