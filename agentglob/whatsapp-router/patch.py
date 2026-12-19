"""Let WHATSAPP_CLOUD_GRAPH_BASE choose where the WhatsApp adapter sends. Unset: Meta, as before."""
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
patched = source.replace(OLD, NEW)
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
print("patch: ok")
