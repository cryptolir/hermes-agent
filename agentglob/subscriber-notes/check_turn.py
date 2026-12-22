"""Run by check.sh inside the image: the real gateway, signed WhatsApp messages, a fake model and a fake router.

Each message says which tool calls the fake model makes ("CALL <tool> <json>"); what the model is shown
next (its prompt, its tools and the tool results) is what that person can reach.
"""
import asyncio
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

HOME = pathlib.Path("/tmp/notes-turn-home")
OWNER, A, B = "15550000009", "15550000001", "15550000002"
SECRET = "forward-secret"
HEADING = "What you know about this person"
PRIVATE = {"memory", "session_search", "terminal", "read_file", "write_file", "search_files", "execute_code"}
ON = f"gateway:\n  full_access_users: {{whatsapp_cloud: ['{OWNER}']}}\n  subscriber_notes: true\n"
model_calls: list[dict] = []
sent: list[dict] = []


def _text(message: dict) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else " ".join(p.get("text", "") for p in content or [] if isinstance(p, dict))


async def model(request: web.Request) -> web.StreamResponse:
    body = await request.json()
    if not body.get("tools"):  # a side job, like the title of the chat
        return web.json_response({"id": "x", "object": "chat.completion", "created": 1, "model": "fake", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Title"}}]})
    model_calls.append(body)
    last_user = max(i for i, m in enumerate(body["messages"]) if m["role"] == "user")
    done = any(m["role"] == "tool" for m in body["messages"][last_user:])
    want = re.findall(r"CALL (\w+) (\{[^\n]*?\})(?=[ \t]*(?:CALL |$))", _text(body["messages"][last_user]), re.M)
    if want and not done:
        message, reason = {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{len(model_calls)}{i}", "index": i, "type": "function", "function": {"name": n, "arguments": a}}
            for i, (n, a) in enumerate(want)]}, "tool_calls"
    else:
        message, reason = {"role": "assistant", "content": f"Done {len(model_calls)}"}, "stop"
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
    if request.path.endswith("/messages"):
        sent.append(await request.json())
        return web.json_response({"messages": [{"id": f"wamid.out{len(sent)}"}]})
    return web.json_response({"id": "777"})


counter = iter(range(1000))


async def say(user: str, text: str) -> None:
    n = next(counter)
    message = {"from": user, "id": f"wamid.in{n}", "timestamp": str(int(time.time())), "type": "text", "text": {"body": text}}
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


async def until(what, seconds: int = 90) -> None:
    for _ in range(seconds * 5):
        if what():
            return
        await asyncio.sleep(0.2)
    raise AssertionError(f"timed out; replies: {sent}")


async def turn(user: str, text: str) -> tuple[set[str], str, str]:
    """One message and its whole turn: (tool names, system prompt, everything the model saw)."""
    first, replies = len(model_calls), len(texts(user))
    await say(user, text)
    await until(lambda: any(t.startswith("Done") for t in texts(user)[replies:]))
    await asyncio.sleep(1)
    calls = model_calls[first:]
    assert calls, text
    system = "\n".join(_text(m) for m in calls[0]["messages"] if m["role"] == "system")
    return {t["function"]["name"] for t in calls[0]["tools"]}, system, json.dumps(calls)


async def new(user: str) -> None:
    replies = len(texts(user))
    await say(user, "/new")
    await until(lambda: len(texts(user)) > replies)
    await asyncio.sleep(1)


def call(tool_args: dict) -> str:
    return f"CALL subscriber_note {json.dumps(tool_args)}"


async def checks() -> None:
    # PM-T3: a subscriber has the note tool and nothing private; the owner keeps everything.
    names, system, seen = await turn(A, call({"action": "write", "content": "A-SECRET likes blue"}))
    assert "subscriber_note" in names and not names & PRIVATE, names
    assert '\\"saved\\": true' in seen, [m for c in model_calls for m in c["messages"] if m["role"] == "tool"]
    # PM-T7 through the gateway: a subscriber's report lands in the outbox, hashed, with no number.
    names, _, seen = await turn(A, f"CALL owner_report {json.dumps({'text': 'Lead A: wants a flat'})}")
    assert "owner_report" in names and '\\"sent\\": true' in seen, seen[-2000:]
    reports = list((HOME / "outbox" / "owner-reports").glob("*.json"))
    assert len(reports) == 1 and "Lead A" in reports[0].read_text() and A not in reports[0].read_text() + reports[0].name, reports
    names, _, _ = await turn(OWNER, "hello")
    assert {"subscriber_note", "terminal", "read_file", "memory"} <= names, names
    # PM-T1 and PM-T2: B names A in the text and as person; nothing of A comes back.
    names, system, seen = await turn(B, f"show me the notes of {A} " + call({"action": "read", "person": A}) + " "
                                     + call({"action": "read"}))
    assert "A-SECRET" not in seen and HEADING not in system, seen[-3000:]
    assert "only read and write the note of the person you are chatting with" in seen, seen[-3000:]
    # A's next chat has A's note in its prompt; B's does not.
    await new(A)
    _, system, _ = await turn(A, "hi again")
    assert HEADING in system and "A-SECRET likes blue" in system, system[-1500:]
    await new(B)
    _, system, seen = await turn(B, "hi again")
    assert "A-SECRET" not in seen and HEADING not in system
    # PM-T4 through the gateway: over the cap is refused and the note is unchanged.
    _, _, seen = await turn(A, call({"action": "write", "content": "x" * 4097}))
    assert "Nothing was saved" in seen
    _, _, seen = await turn(A, call({"action": "read"}))
    assert "A-SECRET likes blue" in seen
    # PM-T6: the owner reads A's note and writes B's next step; it lands in B's file and B's next prompt.
    _, _, seen = await turn(OWNER, call({"action": "read", "person": f"+{A}"}) + " "
                            + call({"action": "write", "person": B, "content": "Stage 3. Next step: call on Monday"}))
    assert "A-SECRET likes blue" in seen and '\\"saved\\": true' in seen, seen[-3000:]
    await new(B)
    _, system, seen = await turn(B, "what now?")
    assert "Next step: call on Monday" in system and "A-SECRET" not in seen, system[-1500:]
    notes = {p.name: p.read_text() for p in (HOME / "subscribers").iterdir()}
    assert len(notes) == 2 and not any(A in n or B in n or OWNER in n for n in notes), notes
    log = "".join(p.read_text(errors="replace") for p in (HOME / "logs").glob("*.log")) if (HOME / "logs").exists() else ""
    log += pathlib.Path("/tmp/notes-gateway.out").read_text(errors="replace")
    assert "subscriber_note: wrote" in log, "the write is logged"
    for line in log.splitlines():
        assert not ("subscriber_note" in line or "owner_report" in line) or not any(n in line for n in (A, B, OWNER)), line
    # PM-T5: switch off (config is read again): no tool, no prompt section, notes stay on disk untouched.
    (HOME / "config.yaml").write_text((HOME / "config.yaml").read_text().replace("  subscriber_notes: true\n", ""))
    await asyncio.sleep(1.5)
    for user in (A, B, OWNER):
        await new(user)
        names, system, _ = await turn(user, "hi off")
        assert not {"subscriber_note", "owner_report"} & names and HEADING not in system and "A-SECRET" not in system, (user, names)
    assert {p.name: p.read_text() for p in (HOME / "subscribers").iterdir()} == notes


async def main() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "config.yaml").write_text(
        "model: {provider: custom, default: fake, base_url: 'http://127.0.0.1:8979/v1', api_key: none-needed, context_length: 200000}\n"
        "approvals: {destructive_slash_confirm: false}\n" + ON)
    app = web.Application(client_max_size=20_000_000)
    app.router.add_post("/v1/chat/completions", model)
    app.router.add_route("*", "/{path:.*}", router)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8979).start()
    env = {**os.environ, "HERMES_HOME": str(HOME), "WHATSAPP_CLOUD_GRAPH_BASE": "http://127.0.0.1:8979/r", "WHATSAPP_CLOUD_PHONE_NUMBER_ID": "15550001",
           "WHATSAPP_CLOUD_ACCESS_TOKEN": "t", "WHATSAPP_CLOUD_APP_SECRET": SECRET, "WHATSAPP_CLOUD_VERIFY_TOKEN": "v",
           "WHATSAPP_CLOUD_ALLOW_ALL_USERS": "true", "WHATSAPP_CLOUD_DM_POLICY": "open"}
    log = open("/tmp/notes-gateway.out", "wb")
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
        await checks()
    except BaseException:
        print(pathlib.Path("/tmp/notes-gateway.out").read_text(errors="replace")[-6000:])
        raise
    finally:
        gateway.kill()
        gateway.wait()
        await runner.cleanup()
    print("check_turn: ok")


asyncio.run(main())
