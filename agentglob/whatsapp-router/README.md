# Hermes with the WhatsApp router address

`WHATSAPP_CLOUD_GRAPH_BASE` sets where Hermes' built-in WhatsApp Cloud adapter sends messages and
fetches files. Without it nothing changes: it talks to `https://graph.facebook.com`.

Two more changes in the same layer:

- `WHATSAPP_CLOUD_HUMAN_CONTACT` is added to the prompt of WhatsApp chats only ("If someone asks for a human ... give them
  this contact"). Without it nothing is added.
- Log lines that mention WhatsApp keep only the last 4 digits of any phone number (`***1234`).

`agentglob/build-and-push.sh` adds this layer to every release and runs `check.sh` before it pushes.
The build fails when upstream changes a line it needs. `check.sh` runs the real adapter against a
fake router, with no network, and fails if a send, an upload or a file fetch goes anywhere else.

Why every release: the dashboard refuses to move an Agent that uses WhatsApp onto an image without the
label this layer sets.
