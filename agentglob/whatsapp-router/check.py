"""T17, run by check.sh inside the image: the real adapter, configured by env only, against a fake router."""
import asyncio
import hashlib
import hmac
import json
import os
import pathlib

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
    hook = "http://127.0.0.1:8090/whatsapp/webhook"
    body = json.dumps({"object": "whatsapp_business_account", "entry": []})
    sign = lambda key: "sha256=" + hmac.new(key.encode(), body.encode(), hashlib.sha256).hexdigest()  # noqa: E731
    async with httpx.AsyncClient() as c:
        q = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}
        r = await c.get(hook, params=q)
        assert (r.status_code, r.text) == (200, "42"), r
        r = await c.get(hook, params={**q, "hub.verify_token": "wrong"})
        assert r.status_code == 403, r
        for key, want in (("not-the-secret", 401), ("forward-secret", 200)):
            r = await c.post(hook, content=body, headers={"X-Hub-Signature-256": sign(key), "Content-Type": "application/json"})
            assert r.status_code == want, (key, r.status_code)
    await adapter.disconnect()
    await runner.cleanup()
    print("check: ok")


asyncio.run(main())
