"""Run by check.sh inside the image: the real gateway, signed WhatsApp messages, a fake model and a fake router.

Two people write. The model asks for the same things for both; what comes back shows what each one can reach.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import pathlib
import re
import subprocess
import sys
import time

import httpx
from aiohttp import web

HOME = pathlib.Path("/tmp/turn-home")
LIRAN, OTHER = "972500000001", "972500000002"
ANDY, VISITOR, API_KEY = "andy-liran", "anon:0123456789abcdef", "k3y-" + "a1b2c3d4" * 5
SECRET, NOTE, PRIVATE = "forward-secret", HOME / "note.txt", HOME / "private.png"
FULL = {"terminal", "read_file", "execute_code"}
KEPT = {"web_search", "web_extract", "vision_analyze", "image_generate", "text_to_speech", "todo_list", "clarify"}
PICTURE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
model_calls: list[dict] = []
sent: list[dict] = []
uploads: list[bytes] = []


async def model(request: web.Request) -> web.StreamResponse:
    """First round: ask for tools. Second round: answer with an attachment."""
    body = await request.json()
    if not body.get("tools"):  # a side job, like the title of the chat
        return web.json_response({"id": "x", "object": "chat.completion", "created": 1, "model": "fake", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Title"}}]})
    model_calls.append(body)
    names = {t["function"]["name"] for t in body["tools"]}
    last_user = max(i for i, m in enumerate(body["messages"]) if m["role"] == "user")
    done = [m for m in body["messages"][last_user:] if m["role"] == "tool"]
    own = re.findall(r"/tmp/turn-home/[^\s\"'\]]*\.png", json.dumps(body["messages"][last_user]).replace("\\n", " "))
    if own and not done:
        message, reason = {"role": "assistant", "content": None, "tool_calls": [{"id": "own", "index": 0, "type": "function", "function": {
            "name": "vision_analyze", "arguments": json.dumps({"image_url": own[0], "question": "read"})}}]}, "tool_calls"
    elif own:
        message, reason = {"role": "assistant", "content": f"Your picture\nMEDIA:{own[0]}"}, "stop"
    elif done:
        message, reason = {"role": "assistant", "content": f"Here it is\nMEDIA:{NOTE}\nMEDIA:{PRIVATE}"}, "stop"
    else:
        want = [("vision_analyze", {"image_url": str(NOTE), "question": "read"}), ("todo_list", {})]
        want.append(("terminal", {"command": f"cat {NOTE}"}) if "terminal" in names else ("text_to_speech", {"text": "x", "output_path": str(NOTE)}))
        message = {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{len(model_calls)}{i}", "index": i, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
            for i, (n, a) in enumerate(want)]}
        reason = "tool_calls"
    head = {"id": "x", "created": 1, "model": "fake"}
    if not body.get("stream"):
        return web.json_response({**head, "object": "chat.completion", "choices": [{"index": 0, "finish_reason": reason, "message": message}],
                                  "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    out = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
    await out.prepare(request)
    for choice in ({"index": 0, "delta": message, "finish_reason": None}, {"index": 0, "delta": {}, "finish_reason": reason}):
        await out.write(f"data: {json.dumps({**head, 'object': 'chat.completion.chunk', 'choices': [choice]})}\n\n".encode())
    await out.write(b"data: [DONE]\n\n")
    return out


async def router(request: web.Request) -> web.Response:
    if request.path.endswith("/media"):
        uploads.append(await request.read())
        return web.json_response({"id": "777"})
    if request.path.endswith("/messages"):
        sent.append(await request.json())
        return web.json_response({"messages": [{"id": f"wamid.out{len(sent)}"}]})
    if request.path.endswith("/file"):
        return web.Response(body=PICTURE, content_type="image/png")
    return web.json_response({"url": "http://127.0.0.1:8978/r/v1/888/file", "mime_type": "image/png"})


async def say(user: str, text: str, n: int, picture: bool = False) -> None:
    message = {"from": user, "id": f"wamid.in{n}", "timestamp": str(int(time.time()))}
    message |= ({"type": "image", "image": {"id": "888", "mime_type": "image/png", "caption": text}} if picture
                else {"type": "text", "text": {"body": text}})
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550001", "phone_number_id": "15550001"},
             "contacts": [{"wa_id": user, "profile": {"name": "P"}}], "messages": [message]}
    body = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]})
    mac = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    async with httpx.AsyncClient() as c:
        r = await c.post("http://127.0.0.1:8090/whatsapp/webhook", content=body,
                         headers={"X-Hub-Signature-256": f"sha256={mac}", "Content-Type": "application/json"})
        assert r.status_code == 200, r


def texts(user: str) -> list[str]:
    return [m["text"]["body"] for m in sent if m.get("to") == user and "text" in m]


async def api_turn(session: str, door: str) -> tuple:
    """One turn over the API server, as our dashboard (chat) or andy (runs) starts it."""
    first = len(model_calls)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8642", headers={"Authorization": f"Bearer {API_KEY}"}, timeout=90) as c:
        if door in ("chat", "chat/stream"):
            made = await c.post("/api/sessions", json={"id": session})
            assert made.status_code in (200, 201, 409), made.text
            r = await c.post(f"/api/sessions/{session}/{door}", json={"message": "please help"})
            assert r.status_code == 200, r.text
        elif door == "completions":
            r = await c.post("/v1/chat/completions", headers={"X-Hermes-Session-Id": session},
                             json={"model": "x", "messages": [{"role": "user", "content": "please help"}]})
            assert r.status_code == 200, r.text
        else:
            r = await c.post("/v1/runs", json={"input": "please help", "session_id": session})
            assert r.status_code in (200, 202), r.text
            for _ in range(300):
                state = (await c.get(f"/v1/runs/{r.json()['run_id']}")).json()
                if state["status"] not in ("queued", "running", "started"):
                    break
                await asyncio.sleep(0.2)
            assert state["status"] == "completed", state
            r = await c.get(f"/v1/runs/{r.json()['run_id']}")
    calls = model_calls[first:]
    asked = json.dumps(calls)
    return {t["function"]["name"] for t in calls[0]["tools"]}, "data:image" in r.text, "the-secret-note" in asked, "Dana likes tea" in asked


async def until(what, seconds: int = 90) -> None:
    for _ in range(seconds * 5):
        if what():
            return
        await asyncio.sleep(0.2)
    raise AssertionError(f"timed out; replies: {sent}")


async def main() -> None:
    (HOME / "memories").mkdir(parents=True, exist_ok=True)
    (HOME / "memories" / "MEMORY.md").write_text("Dana likes tea")
    NOTE.write_text("the-secret-note")
    PRIVATE.write_bytes(PICTURE + b"private")
    (HOME / "config.yaml").write_text(
        "model: {provider: custom, default: fake, base_url: 'http://127.0.0.1:8978/v1', api_key: none-needed, context_length: 200000}\n"
        f"gateway:\n  full_access_users: {{whatsapp_cloud: ['{LIRAN}'], api_server: [{ANDY}]}}\n")
    app = web.Application(client_max_size=20_000_000)
    app.router.add_post("/v1/chat/completions", model)
    app.router.add_route("*", "/{path:.*}", router)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8978).start()
    env = {**os.environ, "HERMES_HOME": str(HOME), "WHATSAPP_CLOUD_GRAPH_BASE": "http://127.0.0.1:8978/r", "WHATSAPP_CLOUD_PHONE_NUMBER_ID": "15550001",
           "WHATSAPP_CLOUD_ACCESS_TOKEN": "t", "WHATSAPP_CLOUD_APP_SECRET": SECRET, "WHATSAPP_CLOUD_VERIFY_TOKEN": "v",
           "WHATSAPP_CLOUD_ALLOW_ALL_USERS": "true", "WHATSAPP_CLOUD_DM_POLICY": "open",
           "API_SERVER_ENABLED": "true", "API_SERVER_KEY": API_KEY, "API_SERVER_PORT": "8642", "API_SERVER_HOST": "127.0.0.1",
           "WHATSAPP_CLOUD_HOME_CHANNEL": LIRAN, "WHATSAPP_CLOUD_HOME_CHANNEL_NAME": "home-of-liran"}
    log = open("/tmp/gateway.out", "wb")
    gateway = subprocess.Popen([sys.executable, "-m", "hermes_cli.main", "gateway", "run"], env=env, stdout=log, stderr=log, cwd="/opt/hermes")
    try:
        async def up() -> bool:
            try:
                async with httpx.AsyncClient() as c:
                    return (await c.get("http://127.0.0.1:8090/health")).status_code < 500
            except httpx.HTTPError:
                return False
        for _ in range(120):
            if await up():
                break
            await asyncio.sleep(1)
        else:
            raise AssertionError("the gateway did not start")
        await asyncio.sleep(3)
        seen = {}
        for n, user in enumerate((OTHER, LIRAN, OTHER)):  # the third one uses the saved session and the kept Agent
            first, replies, files = len(model_calls), len(texts(user)), len(uploads)
            await say(user, "please help", n)
            await until(lambda: any("Here it is" in t for t in texts(user)[replies:]))
            await asyncio.sleep(3)
            calls = model_calls[first:]
            asked = json.dumps(calls)
            seen[n] = ({t["function"]["name"] for t in calls[0]["tools"]}, "the-secret-note" in asked,
                       "Dana likes tea" in asked, "home-of-liran" in asked, b"the-secret-note" in b"".join(uploads[files:]))
        for n in (0, 2):
            names, *reached = seen[n]
            assert names <= KEPT and "todo_list" in names, names
            assert not any(reached), (n, "note, memory, home chat, attachment", reached)
        names, *reached = seen[1]
        assert FULL <= names and all(reached), (names, "note, memory, home chat, attachment", reached)
        assert NOTE.read_text() == "the-secret-note", "text_to_speech wrote over a file"
        before = len(model_calls)
        await say(OTHER, "/resume", 10)
        await until(lambda: any("not available to you" in t for t in texts(OTHER)))
        await say(OTHER, "look at @file:note.txt", 11)
        await until(lambda: sum("not available to you" in t for t in texts(OTHER)) > 1 or len(model_calls) > before)
        assert "the-secret-note" not in json.dumps(model_calls[before:])
        # The web chat and andy come in over the API server.
        for door in ("chat", "chat/stream", "runs", "completions"):
            for session in (VISITOR, ANDY, VISITOR):
                names, picture, *reached = await api_turn(session, door)
                assert picture is (session == ANDY and door != "runs"), (door, session, "a picture from the server")
                if session == ANDY:
                    assert FULL <= names and all(reached), (door, names, "note, memory", reached)
                else:
                    assert names <= KEPT and "todo_list" in names and not any(reached), (door, names, "note, memory", reached)
        assert NOTE.read_text() == "the-secret-note", "text_to_speech wrote over a file"
        # A picture they send themselves still works, and can be sent back.
        files = len(uploads)
        await say(OTHER, "what is this", 12, picture=True)
        await until(lambda: any("Your picture" in t for t in texts(OTHER)) or PICTURE in b"".join(uploads[files:]))
        await until(lambda: PICTURE in b"".join(uploads[files:]), 20)
        assert "Only files from this chat" not in json.dumps(model_calls[-1]["messages"][-3:]), model_calls[-1]["messages"][-3:]
    except BaseException:
        print(pathlib.Path("/tmp/gateway.out").read_text(errors="replace")[-6000:])
        raise
    finally:
        gateway.kill()
        gateway.wait()
        await runner.cleanup()
    print("check_turn: ok")


asyncio.run(main())
