"""Run by check.sh inside the image: the patched Hermes itself, no network, no model. PM-T1..T10 rule by rule."""
import json
import os
import pathlib
import re
import sys

HOME = pathlib.Path("/tmp/notes-home")
HOME.mkdir(exist_ok=True)
os.environ["HERMES_HOME"] = str(HOME)
sys.path.insert(0, "/opt/hermes")
CONFIG = HOME / "config.yaml"
NOTES = HOME / "subscribers"

from gateway import limited_users as L  # noqa: E402
from gateway import subscriber_notes as N  # noqa: E402
from gateway.config import GatewayConfig, Platform, PlatformConfig  # noqa: E402
from gateway.run import GatewayRunner  # noqa: E402
from gateway.session import SessionSource  # noqa: E402
from gateway.session_context import clear_session_vars, set_session_vars  # noqa: E402
import model_tools  # noqa: E402,F401  (imports every tool, ours too)

OWNER, A, B = "15550000009", "15550000001", "15550000002"
WA = Platform.WHATSAPP_CLOUD
FULL_ACCESS = f"gateway:\n  full_access_users:\n    whatsapp_cloud: ['{OWNER}']\n"
ON = FULL_ACCESS + "  subscriber_notes: true\n"
PRIVATE = {"memory", "session_search", "terminal", "file", "code_execution", "skills", "cronjob", "delegation"}


def write(text: str | None) -> None:
    for cache in (L._seen, L._cache, N._cache):
        cache.clear()
    CONFIG.unlink(missing_ok=True) if text is None else CONFIG.write_text(text)


def source(user: str | None, platform=WA, chat_type="dm") -> SessionSource:
    return SessionSource(platform=platform, chat_id=user or "9", chat_type=chat_type, user_id=user, user_name="x")


runner = GatewayRunner.__new__(GatewayRunner)
runner.config = GatewayConfig(platforms={p: PlatformConfig(enabled=True) for p in (Platform.TELEGRAM, WA)})
runner.adapters = {}
runner._session_key_for_source = lambda s: f"agent:main:{s.platform.value}:{s.chat_type}:{s.chat_id}:{s.user_id}"


def toolsets(src: SessionSource) -> list[str]:
    from hermes_cli.platforms import PLATFORMS  # noqa: F401
    return runner._resolve_turn_toolsets({}, src, src.platform.value)[0]


def tool_names(src: SessionSource) -> set[str]:
    from model_tools import get_tool_definitions
    enabled = toolsets(src)
    return {t["function"]["name"] for t in get_tool_definitions(enabled, quiet_mode=True)}


class Turn:
    """What the gateway binds for one turn: the limited-users answer and the session ids."""

    def __init__(self, user: str | None, platform=WA, chat_type="dm", actor: str | None = None):
        self.src = source(user, platform, chat_type)
        self.user, self.actor = user, actor

    def __enter__(self):
        L.enter(runner, self.src)
        self.tokens = set_session_vars(platform=self.src.platform.value, chat_id=self.src.chat_id, chat_type=self.src.chat_type,
                                       user_id=self.user or "", actor_id=self.actor)
        return self

    def __exit__(self, *exc):
        clear_session_vars(self.tokens)
        L._now.set((False, ""))


def call(**args) -> dict:
    from tools.registry import registry
    return json.loads(registry.dispatch("subscriber_note", args))


def report(text) -> dict:
    from tools.registry import registry
    return json.loads(registry.dispatch("owner_report", {"text": text}))


def files() -> dict[str, str]:
    return {p.name: p.read_text() for p in NOTES.glob("*")} if NOTES.exists() else {}


def check_off() -> None:
    """PM-T5: off or missing, nothing changes: no tool, no toolset, no prompt section, also with notes on disk."""
    NOTES.mkdir(exist_ok=True)
    (NOTES / f"{N.key('whatsapp_cloud', A)}.md").write_text("A-SECRET")
    for config in (None, FULL_ACCESS, FULL_ACCESS + "  subscriber_notes: false\n", FULL_ACCESS + "  subscriber_notes: 'yes'\n",
                   FULL_ACCESS + "subscriber_notes: true\n", "# subscriber_notes: true\n", "gateway: [subscriber_notes"):
        write(config)
        for user in (OWNER, A, None):
            got = toolsets(source(user))
            assert N.TOOLSET not in got and not {"subscriber_note", "owner_report"} & tool_names(source(user)), (config, user, got)
            with Turn(user):
                assert N.prompt_part() is None, config
                assert "error" in call(action="read"), config
                assert "error" in report("x"), config
    # Byte for byte the same toolsets as with the limited-users layer alone.
    write(FULL_ACCESS)
    base = {u: toolsets(source(u)) for u in (OWNER, A)}
    write(FULL_ACCESS + "  subscriber_notes: false\n")
    assert {u: toolsets(source(u)) for u in (OWNER, A)} == base
    with Turn(A):
        assert L.tool_refusal("subscriber_note") is not None, "off: the short list does not grow"
    write(None)
    NOTES.joinpath(f"{N.key('whatsapp_cloud', A)}.md").unlink()


def check_tools() -> None:
    """PM-T3: a subscriber gets the short list plus the note tool; the owner keeps everything, plus the tool."""
    write(FULL_ACCESS)
    owner_before, short_before = toolsets(source(OWNER)), toolsets(source(A))
    write(ON)
    owner, short = toolsets(source(OWNER)), toolsets(source(A))
    assert owner == [*owner_before, N.TOOLSET] and PRIVATE & set(owner) == PRIVATE & set(owner_before) != set(), owner
    assert short == [*short_before, N.TOOLSET] and not PRIVATE & set(short), short
    names = tool_names(source(A))
    assert {"subscriber_note", "owner_report"} <= names and not names & {"memory", "session_search", "terminal", "read_file", "write_file",
                                                       "search_files", "execute_code"}, names
    assert {"subscriber_note", "owner_report", "terminal", "read_file", "memory"} <= tool_names(source(OWNER)), "session_search: in the toolsets, behind tool_search"
    with Turn(A):
        assert L.tool_refusal("owner_report") is None and L.tool_refusal("send_message")
        assert L.tool_refusal("subscriber_note") is None and L.tool_refusal("memory") and L.tool_refusal("session_search")
    # Not a direct chat, no sender, or not a chat at all: no tool.
    for src in (source(A, chat_type="group"), source(None), source(A, Platform.API_SERVER)):
        assert N.TOOLSET not in toolsets(src), src


def check_two() -> None:
    """PM-T1, PM-T2, PM-T4: each person has their own note; naming someone else is refused; over the cap is refused."""
    write(ON)
    with Turn(A):
        assert call(action="read")["note"] == ""
        assert call(action="write", content="A-SECRET likes blue")["saved"]
        assert N.prompt_part().startswith(N.HEADING) and "A-SECRET" in N.prompt_part()
    with Turn(B):
        assert call(action="read")["note"] == "" and N.prompt_part() is None, "B sees nothing of A"
        for person in (A, f"+{A}", "15550000001's notes", "../../" + A, OWNER, B):
            got = call(action="read", person=person)
            assert "error" in got and "A-SECRET" not in json.dumps(got), (person, got)
            got = call(action="write", person=person, content="B was here")
            assert "error" in got, (person, got)
        assert call(action="write", content="B-OWN")["saved"]
        assert "A-SECRET" not in N.prompt_part() and "B-OWN" in N.prompt_part()
    with Turn(A):
        assert call(action="read")["note"] == "A-SECRET likes blue", "B's writes did not land in A's note"
        # PM-T4: over 4 KB is refused and the note stays as it was, also with letters of two bytes.
        for big in ("x" * (N.MAX_BYTES + 1), "\u00e9" * (N.MAX_BYTES // 2 + 1)):
            got = call(action="write", content=big)
            assert "error" in got and "Nothing was saved" in got["error"], got
            assert call(action="read")["note"] == "A-SECRET likes blue"
        assert call(action="write", content="y" * N.MAX_BYTES)["saved"], "exactly 4 KB is fine"
        assert call(action="write", content="A-SECRET likes blue")["saved"]
        assert "error" in call(action="write") and "error" in call(action="delete")
    names = files()
    assert len(names) == 2 and all(re.fullmatch(r"[0-9a-f]{16}\.md", n) for n in names), names
    assert not any(A in n or B in n for n in names)
    assert names[f"{N.key('whatsapp_cloud', A)}.md"] == "A-SECRET likes blue" and names[f"{N.key('whatsapp_cloud', B)}.md"] == "B-OWN"
    # The same digits on another channel are another person.
    with Turn(A, Platform.TELEGRAM):
        assert call(action="read")["note"] == ""


def check_identity() -> None:
    """Only the ids the gateway bound count, and only in a direct chat where the sender is the session's person."""
    write(ON)
    for turn in (Turn(None), Turn(A, chat_type="group"), Turn(A, Platform.API_SERVER), Turn(A, actor=B)):
        with turn:
            assert "error" in call(action="read") and N.prompt_part() is None, (turn.src, turn.actor)
    assert "error" in call(action="read"), "no turn bound at all"
    os.environ["HERMES_SESSION_PLATFORM"], os.environ["HERMES_SESSION_USER_ID"] = "whatsapp_cloud", A
    os.environ["HERMES_SESSION_CHAT_TYPE"] = "dm"
    assert "error" in call(action="read"), "the process environment is not a sender"
    for k in ("HERMES_SESSION_PLATFORM", "HERMES_SESSION_USER_ID", "HERMES_SESSION_CHAT_TYPE"):
        del os.environ[k]


def check_owner() -> None:
    """PM-T6: only the owner names a person; that read and write is the person's own file."""
    write(ON)
    with Turn(OWNER):
        assert call(action="read", person=f"+{A[:1]} {A[1:4]}-{A[4:]}")["note"] == "A-SECRET likes blue"
        assert call(action="write", person=B, content="B-OWN\nNext step: call on Monday")["saved"]
        assert "error" in call(action="read", person="../etc/passwd")
        assert call(action="write", content="OWNER-OWN")["saved"]
    with Turn(B):
        assert call(action="read")["note"].endswith("Next step: call on Monday") and "Monday" in N.prompt_part()
        assert "OWNER-OWN" not in N.prompt_part()
    # Without full_access_users there is no owner: nobody names anybody.
    write("gateway:\n  subscriber_notes: true\n")
    with Turn(OWNER):
        assert "error" in call(action="read", person=A) and call(action="read")["note"] == "OWNER-OWN"
    # In a chat the limited-users layer limits, the owner's number is no owner either.
    write(ON)
    with Turn(OWNER, chat_type="group"):
        assert "error" in call(action="read", person=A)


def check_prompt() -> None:
    """The note is in the prompt the real builder makes, also for a limited person whose memory is left out."""
    import types
    from agent.system_prompt import _join_tier, build_system_prompt_parts  # noqa: F401
    from tools.memory_tool_store import MemoryStore
    (HOME / "memories").mkdir(exist_ok=True)
    (HOME / "memories" / "USER.md").write_text("Dana likes tea")
    write(ON)
    import agent.system_prompt as S
    for user, note, memory in ((A, "A-SECRET", False), (B, "Monday", False), (OWNER, "OWNER-OWN", True)):
        with Turn(user):
            store = MemoryStore()
            store.load_from_disk()
            fake = types.SimpleNamespace(_memory_store=store, _memory_enabled=True, _user_profile_enabled=True, _memory_manager=None)
            parts = [*S._memory_parts(fake), N.prompt_part()]
            text = S._join_tier(parts)
            assert note in text and N.HEADING in text, (user, text)
            assert ("Dana likes tea" in text) is memory, (user, text)
            others = {"A-SECRET", "Monday", "OWNER-OWN"} - {note}
            assert not any(o in text for o in others), (user, text)
    # The hook sits where upstream builds the volatile tier.
    import inspect
    assert "_subscriber_note()" in inspect.getsource(S.build_system_prompt_parts)


def check_reports() -> None:
    """PM-T7..T9: one file per report, hashed sender, no number; empty and over 2 KB refused; 5 an hour per person."""
    import time
    write(ON)
    outbox, sent = HOME / "outbox" / "owner-reports", HOME / "outbox" / "owner-reports-sent"
    with Turn(A):
        set_session_vars(platform="whatsapp_cloud", chat_id=A, chat_type="dm", user_id=A, user_name=f"Dana\x07\n {A}")
        assert report("Lead: Dana wants a 3 room flat. Next step: call")["sent"]
    got = list(outbox.glob("*"))
    assert len(got) == 1 and re.fullmatch(rf"\d{{8}}T\d{{6}}Z-{N.key('whatsapp_cloud', A)}-[0-9a-f]{{6}}\.json", got[0].name), got
    raw = got[0].read_text()
    body = json.loads(raw)
    assert A not in raw and A not in got[0].name and body["from_name"] == "", body  # a name that holds the number is dropped
    assert body["from_key"] == N.key("whatsapp_cloud", A) and body["channel"] == "whatsapp_cloud" and body["text"].startswith("Lead:")
    assert oct(got[0].stat().st_mode & 0o777) == "0o600" and oct(outbox.stat().st_mode & 0o777) == "0o700"
    with Turn(B):
        set_session_vars(platform="whatsapp_cloud", chat_id=B, chat_type="dm", user_id=B, user_name="Bo\u202e\x1b[31m" + "b" * 200)
        assert report("B report")["sent"]
        name = [json.loads(p.read_text()) for p in outbox.glob(f"*{N.key('whatsapp_cloud', B)}*")][0]["from_name"]
        assert len(name) == 80 and name.startswith("Bo[31m") and "\x1b" not in name and "\u202e" not in name, name
        # PM-T8: empty and over 2 KB are refused and nothing is written.
        for bad in ("", "   \n", "x" * (N.REPORT_MAX_BYTES + 1), "\u00e9" * (N.REPORT_MAX_BYTES // 2 + 1), None, 5):
            assert "error" in report(bad), bad
        assert len(list(outbox.glob("*"))) == 2
        assert report("y" * N.REPORT_MAX_BYTES)["sent"], "exactly 2 KB is fine"
    # PM-T9: the 6th report of one person within an hour is refused, also when the collector took the others.
    with Turn(A):
        for _ in range(4):
            assert report("again")["sent"]
        for p in outbox.glob(f"*{N.key('whatsapp_cloud', A)}*"):
            p.unlink()  # forwarded
        got = report("sixth")
        assert "error" in got and "5 reports" in got["error"], got
        assert not list(outbox.glob(f"*{N.key('whatsapp_cloud', A)}*"))
        ledger = sent / f"{N.key('whatsapp_cloud', A)}.json"
        ledger.write_text(json.dumps([time.time() - 3601] * 5))
        assert report("an hour later")["sent"]
    # The outbox holds at most 50 unsent reports in all.
    for i in range(N.OUTBOX_MAX - len(list(outbox.glob("*.json")))):
        (outbox / f"old-{i}.json").write_text("{}")
    with Turn(OWNER):
        assert "error" in report("full") and len(list(outbox.glob("*.json"))) == N.OUTBOX_MAX
    for p in outbox.glob("old-*"):
        p.unlink()
    with Turn(OWNER):
        assert report("owner can report too")["sent"]
    # Not a direct chat, no sender, someone else's turn: refused.
    for turn in (Turn(None), Turn(A, chat_type="group"), Turn(A, actor=B)):
        with turn:
            assert "error" in report("x")
    assert not list(outbox.glob("*.part")) and not any(n in p.read_text() for p in outbox.glob("*") for n in (A, B, OWNER))


check_off()
check_tools()
check_two()
check_identity()
check_owner()
check_prompt()
check_reports()
print("check: ok")
