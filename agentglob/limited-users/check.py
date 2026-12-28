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
ANDY, VISITOR = "andy-liran", "anon:0123456789abcdef"
SHORT = sorted(L.DEFAULT_TOOLSETS)
SET = f"gateway:\n  full_access_users:\n    whatsapp_cloud: ['{LIRAN}']\n    telegram: [{LIRAN}]\n    api_server: [{ANDY}]\n"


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
    # Over the API the session id counts (the queue puts it in chat_id), never who the caller says he is.
    api = lambda sid: tools(source("api", Platform.API_SERVER, chat=sid))
    assert api(ANDY) == before[Platform.API_SERVER]
    for sid in (VISITOR, "member:a@b.c:1", "app:shop:9", "Andy-Liran", ANDY + ":x", "agent:main:" + ANDY, "+" + ANDY, " " + ANDY, LIRAN):
        assert api(sid) == sorted(set(before[Platform.API_SERVER]) & set(SHORT)), sid
    assert api(None) == api(VISITOR) == tools(source(LIRAN, Platform.API_SERVER))
    write(SET.replace(f"    api_server: [{ANDY}]\n", ""))
    assert api(ANDY) == api(VISITOR), "not listed"
    write(SET)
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
    # A name that is not there yet, or only looks like one that is (another kind of space): still a file.
    refused += [("vision_analyze", {"image_url": "sub/id\u00a0card.png", "question": "?"}), ("vision_analyze", {"image_url": "card.png"}),
                ("text_to_speech", {"text": "x", "output_path": "newdir/out.mp3"}), ("text_to_speech", {"text": "x", "output_path": "out.mp3"})]
    refused += [(n, {}) for n in ("terminal", "execute_code", "read_file", "search_files", "browser_exec", "session_search", "memory", "skill_view",
                                  "delegate_task", "cronjob_manage", "manage_connections", "mcp_crm_read", "some_plugin_tool", "tool_call",
                                  "connectors__gmail__send")]
    allowed = [("vision_analyze", {"image_url": str(mine), "question": "/what is this"}), ("vision_analyze", {"image_url": "https://a.com/a.png"}),
               ("web_search", {"query": "/etc/passwd meaning"}), ("text_to_speech", {"text": "/hello"}), ("todo_list", {"todos": []}),
               ("image_generate", {"prompt": "~ a cat ~", "aspect_ratio": "square"}), ("web_extract", {"urls": ["example.com", "example.com/a.html"]}),
               ("image_generate", {"prompt": "a file named report.pdf", "aspect_ratio": "16:9"})]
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
        # A question Liran's turn asked: Hermes lets anyone in the chat answer it.
        from approval import clarify_gateway
        from gateway.approval_actor import clarify_refusal
        asked = types.SimpleNamespace(authority={"requester_id": LIRAN, "requester_name": "L", "approvers": ["*"], "chat_type": "group"})
        kept, clarify_gateway.get_pending = clarify_gateway.get_pending, lambda clarify_id: asked
        try:
            assert clarify_refusal("c1", OTHER, extra=adapter.config.extra) and clarify_refusal("c1", "", extra=adapter.config.extra)
            assert clarify_refusal("c1", LIRAN, extra=adapter.config.extra) is None
            asked.authority["requester_id"] = OTHER  # their own question, in their own limited turn
            assert clarify_refusal("c1", OTHER, extra=adapter.config.extra) is None
            assert clarify_refusal("c1", LIRAN, extra=adapter.config.extra) is None, "full access may answer for them"
            enter(OTHER)  # a typed answer comes with no adapter settings, only the turn's flag
            asked.authority["requester_id"] = LIRAN
            assert clarify_refusal("c1", OTHER) and clarify_refusal("c1", LIRAN) is None
            write(None)
            assert clarify_refusal("c1", OTHER, extra=adapter.config.extra) is None, "unset must change nothing"
        finally:
            clarify_gateway.get_pending = kept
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


def check_api() -> None:
    """g. The turns the API server runs itself, on one shared worker thread and on two at a time."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch

    import run_agent
    from gateway.platforms import api_server, api_server_runs
    from gateway.platforms.api_server import APIServerAdapter
    seen, meet = [], None

    class Agent:
        def __init__(self, **kw):
            self.made = L.limited_now()
            self.toolsets, self.session_id = kw["enabled_toolsets"], kw["session_id"]

        def run_conversation(self, **kw):
            if meet:
                meet.wait(20)
            seen.append((self.session_id, self.made, L.limited_now(), L.tool_refusal("terminal") is not None,
                         "terminal" in self.toolsets, L.tool_refusal("web_search") is None))
            return {"final_response": "ok", "messages": []}

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return None

    adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={"key": "k" * 40}))
    adapter.gateway_runner = None
    runtime = {"model": "fake", "provider": "custom", "api_key": "x", "base_url": "http://127.0.0.1:9/v1"}

    def runs_turn(sid: str) -> None:
        run = types.SimpleNamespace(session_id=sid, run_id="run_1", request_profile=None, approval_session_key="run_1", turn_author=None,
                                    session_history_delivery="", user_message="hi", conversation_history=[], declared_selected=False,
                                    agent_kwargs={"session_id": sid, "room_dispatch": None, "room_execution_policy": None})
        agent = adapter._create_agent(**run.agent_kwargs)
        api_server_runs._run_agent_sync(adapter, run, agent, lambda data: None, _api_server=api_server)

    async def chat(*sids: str) -> None:
        await asyncio.gather(*(adapter._run_agent(user_message="hi", conversation_history=[], session_id=sid) for sid in sids))

    async def all_ways() -> None:
        nonlocal meet
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(1))
        for sid in (VISITOR, ANDY, VISITOR, ANDY):
            await chat(sid)
            assert not await loop.run_in_executor(None, L.limited_now), "left behind on the worker thread"
            await loop.run_in_executor(None, runs_turn, sid)
            assert not await loop.run_in_executor(None, L.limited_now), "left behind on the worker thread"
        loop.set_default_executor(ThreadPoolExecutor(4))
        meet = threading.Barrier(2)
        await chat(VISITOR, ANDY)

    want = {VISITOR: (True, True, True, False, True), ANDY: (False, False, False, True, True)}
    with patch.object(run_agent, "AIAgent", Agent), patch("gateway.run._resolve_runtime_agent_kwargs", lambda *a, **k: dict(runtime)):
        write(SET)
        L._now.set((False, ""))
        asyncio.run(all_ways())
        assert len(seen) == 10 and all(tuple(got) == want[sid] for sid, *got in seen), seen
        meet = None
        for text, limited in ((None, False), ("gateway:\n  full_access_users: all\n", True)):
            write(text)
            seen.clear()
            asyncio.run(chat(ANDY, VISITOR))
            assert {s[2] for s in seen} == {limited}, (text, seen)
    write(SET)
    # Pictures in an answer, resolved after the turn: only what this session made itself, by either way in.
    folder = HOME / "cache" / "images"
    folder.mkdir(parents=True, exist_ok=True)
    made, theirs = folder / "made.png", folder / "someone.png"
    for f in (made, theirs):
        f.write_bytes(b"x")
    shown = lambda f, sid: "data:image" in api_server._resolve_media_to_data_urls(f"Here\nMEDIA:{f}", sid)
    for way in ("own", "queue"):
        L._files.clear()
        if way == "own":
            with L.api_turn(VISITOR):
                L.note_result("image_generate", json.dumps({"image": str(made)}))
        else:
            L.enter(runner, source("api", Platform.API_SERVER, chat=VISITOR))
            L.note_result("image_generate", json.dumps({"image": str(made)}))
            L._now.set((False, ""))
        assert shown(made, VISITOR) and not shown(theirs, VISITOR), way
        assert not shown(made, "anon:someone-else-00001") and not shown(made, None) and shown(theirs, ANDY)
        assert not L.limited_now()
    write(None)
    assert shown(theirs, VISITOR) and shown(theirs, None), "unset must change nothing"
    write(SET)
    # Files in a reply: a session nobody saw since the start is a visitor's.
    L._sessions.clear()
    assert L.delivery_refused("/etc/passwd", "agent:main:api_server:dm:x")


def check_no_self_update():
    """Nothing is fetched or applied unless the Agent's config asks for it."""
    from hermes_cli import plugins_cadence
    from hermes_cli.config_defaults import DEFAULT_CONFIG
    unset = lambda section, key: None
    assert plugins_cadence.check_interval_hours(unset) == 0
    assert plugins_cadence.auto_apply_enabled(unset) is False
    assert plugins_cadence.auto_apply_enabled(lambda section, key: True) is True
    assert DEFAULT_CONFIG["plugins"]["auto_update_check_hours"] == 0 and DEFAULT_CONFIG["plugins"]["auto_apply"] is False
    if os.environ.get("HERMES_DISABLE_LAZY_INSTALLS") == "1":  # set by the image; absent when run on a bare tree
        import pathlib
        from hermes_cli.default_plugins import fetch_policy
        assert fetch_policy(pathlib.Path(os.environ.get("HERMES_HOME", "/tmp"))) == "denied"


def check_no_local_voice():
    """A voice message never reaches the local Whisper tool: not when no provider is set, not as a fall back."""
    from speech.transcription import transcriber
    assert transcriber._HAS_FASTER_WHISPER is False
    assert transcriber._detect_local_backend() is None
    assert transcriber._get_provider({}) in ("none", "openai"), transcriber._get_provider({})
    assert transcriber._get_provider({"provider": "local"}) == "none"
    import tempfile, wave
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as clip:
        with wave.open(clip, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 16000)
    result = transcriber.transcribe_audio_local_fallback(clip.name)
    os.unlink(clip.name)
    assert result.get("success") is False, result


def check_voice_defaults():
    """With nothing set, no client gets the voice provider's key and no live voice mode is picked."""
    from hermes_cli.config_defaults_voice import VOICE_DEFAULTS
    from speech.voice import client_config, live_engines
    assert VOICE_DEFAULTS["client_direct"] is False and VOICE_DEFAULTS["voice_chat_mode"] == "chained"
    assert client_config._client_direct_enabled() is False
    assert live_engines.voice_chat_mode({}) == live_engines.CHAINED_MODE
    assert live_engines.voice_chat_mode({"voice_chat_mode": ""}) == live_engines.CHAINED_MODE
    assert live_engines.voice_chat_mode({"voice_chat_mode": "chained"}) == live_engines.CHAINED_MODE


check_who()
write(SET)
check_api()
asyncio.run(check_commands())
check_files()
check_calls()
check_approvals()
asyncio.run(check_prompt())
check_no_self_update()
check_no_local_voice()
check_voice_defaults()
print("check: ok")
