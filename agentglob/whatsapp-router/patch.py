"""Our three changes to Hermes, all for WhatsApp. Each one stops the build when upstream moved its line.

1. WHATSAPP_CLOUD_GRAPH_BASE chooses where the adapter sends. Unset: Meta, as before.
2. WHATSAPP_CLOUD_HUMAN_CONTACT is told to the model in WhatsApp chats only. Unset: nothing is added.
3. Log lines about WhatsApp keep only the last 4 digits of a phone number.
"""
import pathlib
import py_compile
import re
import sys

OLD = 'GRAPH_API_BASE = "https://graph.facebook.com"\n'
NEW = (
    'GRAPH_API_BASE = (os.environ.get("WHATSAPP_CLOUD_GRAPH_BASE") or "https://graph.facebook.com").rstrip("/")\n'
)

# Hermes 0.20.x, then 0.23.x.
PLACES = ("gateway/platforms/whatsapp_cloud.py", "plugins/platforms/whatsapp_cloud/adapter.py")
found = [p for p in (pathlib.Path(sys.argv[1], place) for place in PLACES) if p.is_file() and "GRAPH_API_BASE" in p.read_text()]
if len(found) != 1:
    sys.exit("patch: the WhatsApp adapter is not where it was")
path = found[0]
source = path.read_text()
if source.count(OLD) != 1:
    sys.exit("patch: the GRAPH_API_BASE line is not there exactly once")
if not re.search(r"^import os$", source, re.M):
    sys.exit("patch: the adapter no longer imports os")
EVENT_OLD = "            raw_message=raw_message, message_id=wamid, reply_to_message_id=reply_to_id,\n"
if source.count(EVENT_OLD) != 1:
    sys.exit("patch: the adapter no longer builds its message event on that line")
CONTACT = '''

def _agentglob_contact_prompt() -> str | None:
    """How a person can be reached, for the prompt of WhatsApp chats only."""
    contact = " ".join((os.environ.get("WHATSAPP_CLOUD_HUMAN_CONTACT") or "").split())
    return f"If someone asks for a human, or you can't help them, give them this contact: {contact}" if contact else None
'''
patched = source.replace(OLD, NEW).replace(EVENT_OLD, "            channel_prompt=_agentglob_contact_prompt(),\n" + EVENT_OLD) + CONTACT
path.write_text(patched)
py_compile.compile(str(path), doraise=True)
# Another hard-coded address at Meta, anywhere in Hermes, would go around the router.
SKIP = {"agentglob", "tests", "uv-cache", "node_modules", ".venv", "venv", "website", "docs"}
left = [
    str(f)
    for f in pathlib.Path(sys.argv[1]).rglob("*.py")
    if not SKIP & set(f.relative_to(sys.argv[1]).parts) and "://graph.facebook.com" in f.read_text(errors="replace")
]
if left != [str(path)] or patched.count("://graph.facebook.com") != 1:
    sys.exit(f"patch: Meta's address is also used in {left}")

# Every Hermes log handler uses this one formatter.
redact = pathlib.Path(sys.argv[1], "agent/redact.py")
text = redact.read_text()
if text.count("class RedactingFormatter(logging.Formatter):") != 1 or not re.search(r"^import re$", text, re.M):
    sys.exit("patch: the log formatter is not where it was")
redact.write_text(text + '''

_agentglob_format = RedactingFormatter.format


def _agentglob_mask_phones(self, record):
    """A line about WhatsApp keeps only the last 4 digits of any 8 to 15 digit number."""
    line = _agentglob_format(self, record)
    return re.sub(r"(?<!\\d)\\d{4,11}(\\d{4})(?!\\d)", r"***\\1", line) if "whatsapp" in line.lower() else line


RedactingFormatter.format = _agentglob_mask_phones
''')
py_compile.compile(str(redact), doraise=True)
print("patch: ok")
