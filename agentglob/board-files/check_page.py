"""Run by check.sh inside the image: Propi's side of the board page (board_page.py), no network, no model.
Made-up members and PDFs only. SS-T numbers: claude-skills andy/PLAN-propi-shared-space.md §6."""
import base64
import io
import json
import logging
import os
import pathlib
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import check as C  # noqa: E402  (the same made-up home, members and PDF maker as check.py)

from gateway import board_files as B  # noqa: E402
from gateway import board_page as P  # noqa: E402
from gateway import board_tasks as T  # noqa: E402

A, B2, OTHER, FAR = C.ROY, C.MICHELLE, C.OTHER, C.FAR  # made-up numbers of check.py
NUMBERS = (A, B2, OTHER, FAR, C.OWNER)
URL = "https://board.example.test"
PAGE = C.ON + f"    page: {{url: '{URL}', tasks: true}}\n"
LOG = io.StringIO()
logging.getLogger("gateway").addHandler(logging.StreamHandler(LOG))
logging.getLogger("gateway").setLevel(logging.INFO)


def fresh(config: str) -> None:
    C.write(config)
    P._settings.clear()
    P._links.clear()
    P._last.clear()
    P._taken[0] = 0.0


def ask(user: str, text: str = "board page", forwarded: bool = False, chat_type: str = "dm"):
    src = C.source(user, chat_type=chat_type)
    raw = {"context": {"forwarded": True}} if forwarded else {}
    event = SimpleNamespace(text=text, media_urls=[], media_types=[], raw_message=raw)
    B.receive(src, event)
    return P.answer(src, event)


def token_of(reply: str) -> dict:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    token = reply.split("#t=", 1)[1].split()[0]
    payload, sig = token.split(".")
    pad = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))  # noqa: E731
    key = Ed25519PublicKey.from_public_bytes(pad(P.public_key()))
    key.verify(pad(sig), payload.encode())  # raises if the signature is wrong
    return json.loads(pad(payload))


def check_off() -> None:
    """Not set, set wrong, or no keys: no link, no export, no put; messages go on to the turn."""
    for config in (C.BASE, C.ON, C.ON + "    page: true\n", C.ON + "    page: {url: 'http://board.example.test'}\n",
                   C.ON + "    page: {url: 'https://board.example.test/x'}\n", C.ON + "    page: {url: 'https://a@b.test'}\n",
                   C.ON + f"    page: {{url: '{URL}', more: 1}}\n", C.ON + f"    page: {{url: '{URL}', tasks: 'yes'}}\n", PAGE):
        fresh(config)
        assert P.setting() is None, config
        assert ask(A) is None and P.export() == {"v": 1, "on": False}, config
        assert P.put("board-1", "a" * 32, "b" * 32, "c" * 64, "x.pdf", C.pdf([["x"]])) == "off"
    assert not (B._root() / ".page").exists(), "no key before keygen"


def check_keys() -> None:
    fresh(PAGE)
    assert P.keygen() == "keys are in place"
    folder = B._root() / ".page"
    assert oct(folder.stat().st_mode)[-3:] == "700"
    first = {n: (folder / n).read_bytes() for n in ("signing.key", "ids.key")}
    assert all(oct((folder / n).stat().st_mode)[-3:] == "600" for n in first)
    P.keygen()
    assert {n: (folder / n).read_bytes() for n in first} == first, "keygen never overwrites"
    assert P.setting() == {"url": URL, "tasks": True}
    (folder / "ids.key").chmod(0o644)
    assert P._keys() is None and P.setting() is None, "a key others can read is not used"
    (folder / "ids.key").chmod(0o600)
    assert P.setting()


def check_ids() -> None:
    """SS-I11: a member id holds no number and is not today's log key."""
    ids = {n: P.member_id(n) for n in NUMBERS}
    assert len(set(ids.values())) == len(ids)
    for n, i in ids.items():
        assert P._ID.fullmatch(i) and n not in i and i[:16] != B._key(n)


def check_link() -> None:
    """SS-T1 (what the token says), SS-T14 (only own words, only by code), the lock, the limits."""
    fresh(PAGE)
    reply = ask(A)
    assert reply and f"{URL}/#t=" in reply, reply
    body = token_of(reply)
    assert body["aud"] == "propi-board" and body["v"] == 1 and body["b"] == "board-1" and body["m"] == P.member_id(A)
    assert 1790 <= body["exp"] - time.time() <= 1800 and len(body["n"]) == 32
    assert A not in reply and "board-1" not in reply.split("#")[0]
    assert ask(A) == reply, "the second run of the same message gets the same answer, no second link"
    assert ask(OTHER) and token_of(ask(OTHER))["b"] == "board-2"
    for user, text, kw in ((A, "board page", {"forwarded": True}), (A, "please send the board page", {}),
                           (A, "board page", {"chat_type": "group"}), (FAR, "board page", {}), (C.OWNER, "board page", {})):
        assert ask(user, text, **kw) is None, (user, text, kw)
    # A PDF with the caption "board page" is a file, not an ask.
    event = C.send(B2, C.pdf([["made-up notice"]]), "notice.pdf", text="board page")
    src = C.source(B2)
    assert P.answer(src, event) is None and "saved as board file" in event.text
    # The model can't ask for one: there is no tool, and a tool call never reaches answer().
    from tools.registry import registry
    assert not [n for n in registry.get_all_tool_names() if "page" in n], "no tool makes a link"
    # The hook sits before the turn and before the command check, after the PDFs are taken.
    inbound = pathlib.Path("/opt/hermes/gateway/run_inbound.py").read_text()
    at = inbound.index("board_page.answer, source, event")
    assert inbound.index("board_files.receive, source, event") < at < inbound.index("limited_users.command_refusal(event)")
    assert "return _board_link" in inbound[at:at + 200]
    # Limits: one a minute (same answer), five a day.
    P._links[B2] = [time.time() - 3600 * i - 120 for i in range(P.LINKS_A_DAY)]
    assert "Try again tomorrow" in ask(B2)
    # A locked chat gets no address.
    B._lock(B2)
    P._links.clear()
    got = ask(B2)
    assert "Send /new" in got and "http" not in got and "#t=" not in got
    B.new_chat(src)


def check_put_and_take() -> None:
    """SS-T9 (two ways in the same second, both kept), SS-T10 (false id, ../, too big), SS-I7 (only the gateway writes
    the board), removed members."""
    fresh(PAGE)
    import hashlib
    one, two = C.pdf([["made-up ledger page one"]]), C.pdf([["made-up ledger page two"]])
    me, other = P.member_id(A), P.member_id(OTHER)
    sha = lambda d: hashlib.sha256(d).hexdigest()  # noqa: E731
    bad = [("../board-1", "a" * 32, me, sha(one), one), ("board-9", "a" * 32, me, sha(one), one),
           ("board-1", "../" + "a" * 29, me, sha(one), one), ("board-1", "A" * 32, me, sha(one), one),
           ("board-1", "a" * 32, other, sha(one), one), ("board-1", "a" * 32, "f" * 32, sha(one), one),
           ("board-1", "a" * 32, me, sha(two), one), ("board-1", "a" * 32, me, sha(b"hello"), b"hello"),
           ("board-1", "a" * 32, me, sha(b"%PDF-" + b"0" * B.MAX_FILE), b"%PDF-" + b"0" * B.MAX_FILE)]
    for args in bad:
        assert P.put(*args[:4], "x.pdf", args[4]) != "ok", args[:3]
    assert not (B._root() / ".incoming" / "board-9").exists() and not list(B._root().glob(".incoming/*/*.pdf"))
    before = json.loads((B._root() / "board-1/index.json").read_text())
    assert P.put("board-1", "a" * 32, me, sha(one), "Ledger <b>Jan</b>.pdf", one) == "ok"
    assert P.put("board-1", "a" * 32, me, sha(one), "again.pdf", one) == "ok", "asked again: same answer, one copy"
    assert json.loads((B._root() / "board-1/index.json").read_text()) == before, "put never writes a board's own files"
    assert oct((B._root() / ".incoming/board-1/" f"{'a' * 32}.pdf").stat().st_mode)[-3:] == "600"
    assert P.export()["boards"]["board-1"]["uploads"]["a" * 32] == {"status": "waiting"}
    # Same second: a PDF by WhatsApp and the waiting one taken in, in two threads.
    started = threading.Barrier(2)

    def by_whatsapp():
        started.wait()
        C.send(B2, two, "two.pdf")

    def from_page():
        started.wait()
        P.take_in(force=True)
    threads = [threading.Thread(target=by_whatsapp), threading.Thread(target=from_page)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    index = json.loads((B._root() / "board-1/index.json").read_text())
    hashes = {f["sha256"] for f in index["files"].values()}
    assert {sha(one), sha(two)} <= hashes and index["next"] == before["next"] + 2, "both are kept"
    result = P.export()["boards"]["board-1"]["uploads"]["a" * 32]
    assert result["status"] == "taken" and str(result["file"]) in index["files"]
    assert index["files"][str(result["file"])]["name"] == "Ledger b Jan b .pdf"
    assert not list(B._root().glob(".incoming/*/*.pdf")), "the waiting copy is gone"
    # A file that is already there is taken as that file.
    assert P.put("board-1", "b" * 32, me, sha(two), "two.pdf", two) == "ok" and P.take_in(force=True) == 1
    assert P.export()["boards"]["board-1"]["uploads"]["b" * 32]["file"] == int([n for n, f in index["files"].items() if f["sha256"] == sha(two)][0])
    # Removed member, damaged file, and one that waited too long.
    three = C.pdf([["made-up page three"]])
    assert P.put("board-1", "c" * 32, P.member_id(B2), sha(three), "3.pdf", three) == "ok"
    assert P.put("board-1", "d" * 32, me, sha(three), "3.pdf", three) == "ok"
    assert P.put("board-1", "e" * 32, me, sha(one + b"x"), "4.pdf", one + b"x") == "ok"
    (B._root() / f".incoming/board-1/{'e' * 32}.pdf").write_bytes(one + b"y")
    meta = B._root() / f".incoming/board-1/{'d' * 32}.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "at": time.time() - 4 * 86400}))
    C.write(PAGE.replace(f", '+{B2}'", ""))
    P._settings.clear()
    P._taken[0] = 0.0
    C.says(FAR, "hello")  # any message: the gateway takes the waiting files in
    up = P.export()["boards"]["board-1"]["uploads"]
    assert up["c" * 32] == {"status": "refused", "why": "the sender is no longer a member"}, up
    assert up["d" * 32]["status"] == "refused" and "in time" in up["d" * 32]["why"]
    assert up["e" * 32] == {"status": "refused", "why": "damaged"}
    # A link in the waiting folder is never followed.
    target = B._root() / "board-1/index.json"
    os.symlink(target, B._root() / f".incoming/board-1/{'f' * 32}.json")
    P.take_in(force=True)
    assert target.exists() and json.loads(target.read_text())["files"]
    (B._root() / f".incoming/board-1/{'f' * 32}.json").unlink()
    # Full waiting folder.
    P.MAX_WAITING, real = 10, P.MAX_WAITING
    assert P.put("board-1", "9" * 32, me, sha(three), "x.pdf", three) == "full"
    P.MAX_WAITING = real


def check_cli() -> None:
    """The two commands the job runs, as it runs them (stdin, one line of JSON)."""
    fresh(C.ON.replace(f", '+{B2}'", f", '+{B2}'") + f"    page: {{url: '{URL}', tasks: true}}\n")
    import hashlib
    data = C.pdf([["made-up cli page"]])
    name = base64.urlsafe_b64encode("cli <x>.pdf".encode()).decode().rstrip("=")
    env = {**os.environ, "HERMES_HOME": str(C.HOME)}
    run = lambda *a, stdin=b"": subprocess.run([sys.executable, "-m", "gateway.board_page", *a], input=stdin, env=env,  # noqa: E731
                                               cwd="/opt/hermes", capture_output=True, timeout=60)
    done = run("put", "board-1", "7" * 32, P.member_id(A), hashlib.sha256(data).hexdigest(), name, stdin=data)
    assert done.returncode == 0 and json.loads(done.stdout) == {"ok": True, "why": "ok"}, done
    done = run("put", "board-1", "8" * 32, P.member_id(A), "0" * 64, name, stdin=data)
    assert done.returncode == 2 and json.loads(done.stdout)["why"] == "not the same PDF"
    assert run("put", "x").returncode == 64 and run("nothing").returncode == 64
    out = run("export")
    assert out.returncode == 0 and json.loads(out.stdout)["on"] and json.loads(out.stdout)["boards"]["board-1"]["uploads"]["7" * 32]
    assert run("public-key").stdout.decode().strip() == P.public_key()


def check_export() -> None:
    """SS-T13: no number, no note; a task from a file chat is a number only; tasks only when set."""
    fresh(PAGE)
    with C.Turn(A):
        C.task(action="add", title="Made-up roof repair", due="2027-02-01", steps=[{"title": "call a roofer", "due": "2027-01-20"}])
        C.task(action="update", task=int(C.task(action="list")["tasks"][-1]["task"]), note="made-up note text")
    B._lock(A)
    with C.Turn(A):
        hidden = C.task(action="add", title="Made-up words from a file chat")["task"]
    B.new_chat(C.source(A))
    out = P.export()
    text = json.dumps(out)
    for n in NUMBERS:
        assert n not in text, "no phone number in the export"
        assert B._key(n) not in text
    assert "made-up note text" not in text and "Made-up words from a file chat" not in text
    rows = out["boards"]["board-1"]["tasks"]
    assert {"task": hidden, "hidden": True} in rows and any(r.get("title") == "Made-up roof repair" for r in rows)
    assert set(out["boards"]) == {"board-1", "board-2"} and out["boards"]["board-1"]["members"] == sorted([P.member_id(A), P.member_id(B2)])
    assert all(f["by"] in (P.member_id(A), P.member_id(B2), "") for f in out["boards"]["board-1"]["files"])
    assert "Made-up roof repair" not in json.dumps(out["boards"]["board-2"])
    fresh(C.ON + f"    page: {{url: '{URL}'}}\n")
    assert "tasks" not in P.export()["boards"]["board-1"]


def check_logs() -> None:
    """SS-T11 for Propi's side: the log of this whole run holds no number, file name or title."""
    text = LOG.getvalue()
    assert "board_page:" in text
    for word in (*NUMBERS, "Ledger", "Made-up", "made-up", "cli <x>", "notice.pdf", "two.pdf"):
        assert word not in text, word


if __name__ == "__main__":
    for check in (check_off, check_keys, check_ids, check_link, check_put_and_take, check_cli, check_export, check_logs):
        check()
        print(check.__name__, "ok")
    print("check_page: ok")
