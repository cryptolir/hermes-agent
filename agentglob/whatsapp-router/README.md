# Hermes with the WhatsApp router address

`WHATSAPP_CLOUD_GRAPH_BASE` sets where Hermes' built-in WhatsApp Cloud adapter sends messages and
fetches files. Without it nothing changes: it talks to `https://graph.facebook.com`.

`agentglob/build-and-push.sh` adds this layer to every release and runs `check.sh` before it pushes.
The build fails when upstream changes the line it replaces. `check.sh` runs the real adapter against a
fake router, with no network, and fails if a send, an upload or a file fetch goes anywhere else.

Why every release: the dashboard refuses to move an Agent that uses WhatsApp onto an image without the
label this layer sets.
