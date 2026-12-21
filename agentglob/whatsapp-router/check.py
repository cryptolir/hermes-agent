"""T17, run by check.sh inside the image: the real adapter, configured by env only, against a fake router."""
import asyncio
import hashlib
import hmac
import io
import json
import logging
import os
import pathlib
import time

os.environ.update({
    "HERMES_HOME": "/tmp/h",
    "WHATSAPP_CLOUD_PHONE_NUMBER_ID": "15550001",
    "WHATSAPP_CLOUD_ACCESS_TOKEN": "wask_check",
    "WHATSAPP_CLOUD_APP_SECRET": "forward-secret",
    "WHATSAPP_CLOUD_VERIFY_TOKEN": "verify-me",
    "WHATSAPP_CLOUD_ALLOWED_USERS": "972500000001",
})
pathlib.Path("/tmp/h").mkdir(exist_ok=True)

import httpx  # noqa: E402
from aiohttp import web  # noqa: E402
from gateway.config import Platform, load_gateway_config  # noqa: E402

try:
    from gateway.platforms import whatsapp_cloud  # Hermes 0.20.x
except ImportError:
    from plugins.platforms.whatsapp_cloud import adapter as whatsapp_cloud

ROUTER = "http://127.0.0.1:8977/api/runtime/whatsapp"
seen = []


async def router(request: web.Request) -> web.Response:
    assert request.headers["Authorization"] == "Bearer wask_check"
    seen.append(f"{request.method} {request.path}")
    await request.read()
    if request.path.endswith("/messages"):
        return web.json_response({"messages": [{"id": "wamid.1"}]})
    if request.path.endswith("/media"):
        return web.json_response({"id": "777"})
    if request.path.endswith("/file"):
        return web.Response(body=b"file-bytes")
    return web.json_response({"url": f"{ROUTER}/v27.0/888/file", "mime_type": "application/pdf"})


HOOK = "http://127.0.0.1:8090/whatsapp/webhook"
SENDER = "972500000001"


def signed(body: str, key: str = "forward-secret") -> dict[str, str]:
    mac = hmac.new(key.encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={mac}", "Content-Type": "application/json"}


async def inbound(env: dict[str, str], n: int) -> list:
    """One signed text message from SENDER to a fresh adapter with these settings. Returns what the Agent would get."""
    for key in ("ALLOWED_USERS", "ALLOW_ALL_USERS", "DM_POLICY", "HUMAN_CONTACT"):
        os.environ[f"WHATSAPP_CLOUD_{key}"] = env.get(key, "")
    adapter = whatsapp_cloud.WhatsAppCloudAdapter(load_gateway_config().platforms[Platform.WHATSAPP_CLOUD])
    got = []

    async def record(event):
        got.append(event)

    adapter.handle_message = record
    assert await adapter.connect()
    message = {"from": SENDER, "id": f"wamid.check{n}", "timestamp": str(int(time.time())), "type": "text", "text": {"body": "hi"}}
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550001", "phone_number_id": "15550001"},
             "contacts": [{"wa_id": SENDER, "profile": {"name": "Check"}}], "messages": [message]}
    body = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}]})
    async with httpx.AsyncClient() as c:
        assert (await c.post(HOOK, content=body, headers=signed(body))).status_code == 200
    await asyncio.sleep(2)
    await adapter.disconnect()
    return got


async def check_inbound() -> None:
    # The list as today, and no contact: nothing is added to the prompt.
    [event] = await inbound({"ALLOWED_USERS": SENDER}, 1)
    assert event.channel_prompt is None, event.channel_prompt
    # Router-only list: the Agent lets in whoever the router sent, and knows the contact, on one line.
    [event] = await inbound({"ALLOW_ALL_USERS": "true", "DM_POLICY": "open", "HUMAN_CONTACT": "Dana,\n dana@example.com"}, 2)
    assert event.channel_prompt.endswith("this contact: Dana, dana@example.com"), event.channel_prompt
    # Someone who isn't on the list, and no list and no open setting at all: nobody gets in.
    assert await inbound({"ALLOWED_USERS": "972500000002"}, 3) == []
    assert await inbound({}, 4) == []


def check_log() -> None:
    from agent.redact import RedactingFormatter

    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(name)s: %(message)s"))
    log = logging.getLogger("agentglob.check")
    log.propagate = False
    log.addHandler(handler)
    log.warning("response ready: platform=whatsapp_cloud chat=%s", SENDER)
    log.warning("[Whatsapp_Cloud] Sending response (956 chars) to %s", SENDER)
    log.warning("evict: session=agent:main:whatsapp_cloud:dm:%s", SENDER)
    log.warning("telegram chat=1234567890")
    lines = out.getvalue()
    assert SENDER not in lines and lines.count("***0001") == 3 and "956 chars" in lines, lines
    assert "chat=1234567890" in lines, lines


async def main() -> None:
    assert whatsapp_cloud.GRAPH_API_BASE == ROUTER, whatsapp_cloud.GRAPH_API_BASE
    app = web.Application(client_max_size=20_000_000)
    app.router.add_route("*", "/{path:.*}", router)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8977).start()

    config = load_gateway_config().platforms[Platform.WHATSAPP_CLOUD]
    assert config.enabled
    adapter = whatsapp_cloud.WhatsAppCloudAdapter(config)
    assert await adapter.connect()

    assert (await adapter.send("972500000001", "hello")).success
    pathlib.Path("/tmp/a.pdf").write_bytes(b"%PDF-1.4")
    sent = await adapter.send_document("972500000001", "/tmp/a.pdf")
    assert sent.success, sent
    path, _ = await adapter._download_media_to_cache("888")
    assert path and pathlib.Path(path).read_bytes() == b"file-bytes"
    print("router saw:", *seen, sep="\n  ")
    assert len(seen) == 5 and all(s.split(" ")[1].startswith("/api/runtime/whatsapp/v") for s in seen)

    # The three answers the dashboard asks for before it calls an Agent connected.
    body = json.dumps({"object": "whatsapp_business_account", "entry": []})
    async with httpx.AsyncClient() as c:
        q = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}
        r = await c.get(HOOK, params=q)
        assert (r.status_code, r.text) == (200, "42"), r
        r = await c.get(HOOK, params={**q, "hub.verify_token": "wrong"})
        assert r.status_code == 403, r
        for key, want in (("not-the-secret", 401), ("forward-secret", 200)):
            r = await c.post(HOOK, content=body, headers=signed(body, key))
            assert r.status_code == want, (key, r.status_code)
    await adapter.disconnect()
    await check_inbound()
    check_log()
    await runner.cleanup()
    print("check: ok")


asyncio.run(main())
