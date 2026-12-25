"""Run by check.sh inside the image: the patched Hermes itself, no network, no model."""
import asyncio
import json
import os
import pathlib
import sys
import types
from unittest.mock import AsyncMock

HOME = pathlib.Path("/tmp/access-requests-home")
HOME.mkdir(exist_ok=True)
os.environ["HERMES_HOME"] = str(HOME)
os.environ["TELEGRAM_ALLOWED_USERS"] = "111"
os.environ["SLACK_ALLOWED_USERS"] = "U0OWNER"
sys.path.insert(0, os.environ.get("HERMES_ROOT", "/opt/hermes"))
CONFIG = HOME / "config.yaml"

from gateway import access_requests as A  # noqa: E402
from gateway.config import GatewayConfig, Platform, PlatformConfig  # noqa: E402
from gateway.platforms.base import MessageEvent, MessageType  # noqa: E402
from gateway.run import GatewayRunner  # noqa: E402
from gateway.session import SessionSource  # noqa: E402
from plugins.platforms.slack.adapter import SlackAdapter  # noqa: E402
from plugins.platforms.telegram.adapter import TelegramAdapter  # noqa: E402

ON = "gateway:\n  access_requests: [telegram, slack]\n"


def write(text: str | None) -> None:
    A._cache.clear()
    CONFIG.unlink(missing_ok=True) if text is None else CONFIG.write_text(text)
    for f in (HOME / "access-requests").glob("*"):
        f.unlink()


def waiting(channel: str) -> list[dict]:
    path = HOME / "access-requests" / f"{channel}.json"
    return json.loads(path.read_text())["requests"] if path.exists() else []


runner = GatewayRunner.__new__(GatewayRunner)
runner.config = GatewayConfig(platforms={p: PlatformConfig(enabled=True) for p in (Platform.TELEGRAM, Platform.SLACK)})
runner.pairing_store = types.SimpleNamespace(is_approved=lambda *a, **kw: False)
runner.adapters = {}


def telegram() -> TelegramAdapter:
    a = object.__new__(TelegramAdapter)
    a.platform, a.config = Platform.TELEGRAM, PlatformConfig(enabled=True, token="t")
    a._bot = types.SimpleNamespace(id=999, username="bot")
    a._message_handler = runner._handle_message
    a.send, a.handle_message = AsyncMock(), AsyncMock()
    a._mention_patterns, a._active_sessions, a._pending_messages = [], {}, {}
    a._handle_sticker = a._cache_inbound_document = a._route_photo_event = AsyncMock(side_effect=AssertionError("a stranger's file was read"))
    a._enqueue_text_event = lambda event: (_ for _ in ()).throw(AssertionError("a stranger's text went on"))
    return a


def message(user: int, kind: str = "private", bot: bool = False, **kw) -> types.SimpleNamespace:
    fields = dict.fromkeys(("text", "caption", "photo", "video", "audio", "voice", "document", "sticker", "video_note", "location", "venue",
                            "contact", "media_group_id", "reply_to_message", "date", "message_thread_id", "sender_chat"))
    fields |= {"message_id": 1, "entities": [], "caption_entities": [], "is_topic_message": False,
               "chat": types.SimpleNamespace(id=user if kind == "private" else -5, type=kind, title="T", is_forum=False),
               "from_user": types.SimpleNamespace(id=user, username=None, full_name="Dana\n R", is_bot=bot)}
    return types.SimpleNamespace(**(fields | kw))


async def on_telegram() -> None:
    write(ON)
    a = telegram()
    send = lambda handler, m: handler(types.SimpleNamespace(update_id=1, message=m, effective_message=m, channel_post=None, edited_message=None), None)
    for handler, more in ((a._handle_media_message, {"sticker": object()}), (a._handle_media_message, {"photo": [object()]}),
                          (a._handle_media_message, {"document": object()}), (a._handle_text_message, {"text": "let me in"}),
                          (a._handle_command, {"text": "/start"}), (a._handle_location_message, {"location": object()})):
        await send(handler, message(77, **more))
    await asyncio.sleep(0.05)
    assert [(r["id"], r["name"]) for r in waiting("telegram")] == [("77", "Dana R")], waiting("telegram")
    a.send.assert_awaited_once_with("77", A.REPLY)
    a.handle_message.assert_not_awaited()
    assert "let me in" not in (HOME / "access-requests" / "telegram.json").read_text()
    await send(a._handle_text_message, message(78, "group", text="hi"))
    await send(a._handle_text_message, message(79, bot=True, text="hi"))
    assert len(waiting("telegram")) == 1, "a group and a bot can't ask"
    assert a._is_user_authorized_from_message(message(111, text="hi")), "someone on the list"
    assert not a._is_user_authorized_from_message(message(77, text="hi")), "asking lets nobody in"
    # No more than fit, and room again after a day.
    for i in range(1000, 1100):
        a._is_user_authorized_from_message(message(i, text="hi"))
    assert len(waiting("telegram")) == A.MOST
    path = HOME / "access-requests" / "telegram.json"
    path.write_text(json.dumps({"requests": [r | {"at": r["at"] - A.KEEP_SECONDS} for r in waiting("telegram")]}))
    a._is_user_authorized_from_message(message(77, text="hi"))
    assert [r["id"] for r in waiting("telegram")] == ["77"]
    path.write_text("{broken")
    a._is_user_authorized_from_message(message(77, text="hi"))
    assert [r["id"] for r in waiting("telegram")] == ["77"]
    # An email they send is kept, thanked for once, and nothing else of the message.
    await asyncio.sleep(0.05)
    a.send.reset_mock()
    for text in ("it is Dana@Example.com. My secret is 1234", "hello?", "sorry, dana@example.org", "a@example.com b@example.com"):
        a._is_user_authorized_from_message(message(77, text=text))
    await asyncio.sleep(0.05)
    a.send.assert_awaited_once_with("77", A.THANKS)
    assert [(r["id"], r["email"]) for r in waiting("telegram")] == [("77", "dana@example.org")], waiting("telegram")
    assert "1234" not in path.read_text()


def emails() -> None:
    for text in ("email=dana@x.com", "'dana@x.com'", "*Dana@x.com*", "_dana@x.com_", "Dana (dana@x.com).", "<mailto:dana@x.com|dana@x.com>"):
        assert A.email_in(text) == "dana@x.com", text
    for text in ("müller@x.com", "dana@x.com2", "me @ home", "a@x.com b@x.com", None):
        assert A.email_in(text) == "", text


async def on_slack() -> None:
    write(ON)
    a = object.__new__(SlackAdapter)
    a.platform, a.config = Platform.SLACK, PlatformConfig(enabled=True, token="t")
    a._message_handler, a.send = runner._handle_message, AsyncMock()
    a._resolve_user_name = AsyncMock(return_value="Sam")
    assert a._early_reject_unauthorized("U0STRANGE", "D1", True) and a._early_reject_unauthorized("U0STRANGE", "D1", True)
    assert a._early_reject_unauthorized("U0OTHER", "C1", False) and a._early_reject_unauthorized("U0OTHER", "G1", True)
    assert a._early_reject_unauthorized("U0BOT", "D2", True, is_bot=True)
    assert not a._early_reject_unauthorized("U0OWNER", "D3", True)
    await asyncio.sleep(0.05)
    assert [(r["id"], r["name"]) for r in waiting("slack")] == [("U0STRANGE", "Sam")]
    a.send.assert_awaited_once_with("D1", A.REPLY)
    assert a._early_reject_unauthorized("U0STRANGE", "D1", True, text="<mailto:sam@example.com|sam@example.com>")
    await asyncio.sleep(0.05)
    a.send.assert_awaited_with("D1", A.THANKS)
    assert waiting("slack")[0]["email"] == "sam@example.com" and waiting("slack")[0]["name"] == "Sam"


async def no_code() -> None:
    """Hermes offers no pairing code where strangers can ask, also when its own setting says so."""
    runner.config.platforms[Platform.TELEGRAM].extra["unauthorized_dm_behavior"] = "pair"
    offered = runner._hm_offer_pairing_code = AsyncMock()
    adapter = types.SimpleNamespace(send=AsyncMock())
    runner._delivery_adapter_for = lambda source: adapter
    runner._queue_startup_restore_event = runner._scale_to_zero_note_real_inbound = lambda *a: None
    runner._is_user_authorized_for_source = lambda source: False

    async def same(event, source):
        return event
    runner._hm_pre_gateway_dispatch_hook = same
    event = lambda: MessageEvent(text="hi", message_type=MessageType.TEXT, source=SessionSource(
        platform=Platform.TELEGRAM, chat_id="80", chat_type="dm", user_id="80", user_name="Kim"))
    write(ON)
    assert await runner._hm_admit_event(event()) is None
    await asyncio.sleep(0.05)
    offered.assert_not_awaited()
    assert [r["id"] for r in waiting("telegram")] == ["80"] and adapter.send.await_count == 1
    write(None)
    assert await runner._hm_admit_event(event()) is None
    assert offered.await_count == 1 and not waiting("telegram"), "off: as upstream"
    del runner.config.platforms[Platform.TELEGRAM].extra["unauthorized_dm_behavior"]


def off() -> None:
    """Not set, or not a list of names: nobody can ask, and nothing is written."""
    a = telegram()
    for text in (None, "model: x\n", "# access_requests: [telegram]\n", "access_requests: [telegram]\n", "gateway:\n  access_requests: true\n",
                 "gateway:\n  access_requests: telegram\n", "gateway:\n  access_requests: []\n", "gateway:\n  access_requests: [slack]\n",
                 "gateway: [access_requests\n", "gateway:\n  access_requests: [[telegram]]\n"):
        write(text)
        assert not A.enabled("telegram"), text
        assert not a._is_user_authorized_from_message(message(77, text="hi")), "still refused"
        assert not waiting("telegram"), text
    write("gateway:\n  access_requests: [telegram, whatsapp_cloud]\n")
    assert A.enabled("telegram") and not A.enabled("whatsapp_cloud") and not A.enabled("slack")


emails()
asyncio.run(on_telegram())
asyncio.run(on_slack())
asyncio.run(no_code())
off()
print("access-requests: ok")
