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
EA, EB, EW, EX, EY = (f"{w}@example.test" for w in ("member-a", "member-b", "page-only", "asker-x", "asker-y"))  # made up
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
    found = P.setting()
    assert (found["url"], found["tasks"], found["google"]) == (URL, True, False)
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
    at = inbound.index("board_page.before_turn(self, source, event)")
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


# ---------------------------------------------------------------- Rev 3 (plan §12): Google, the approver, the signed list

REV3 = (C.BASE + "  board_files:\n    boards:\n      board-1:\n"
        f"        members: ['{A}', '+{B2}']\n"
        f"        page:\n          emails: {{'{A}': '{EA}', '+{B2}': '{EB.upper()}'}}\n          web: ['{EW}']\n          approver: '{A}'\n"
        f"      board-2: {{members: [{OTHER}]}}\n    page: {{url: '{URL}', tasks: false, google: true}}\n")


def reset_page_state() -> None:
    for name in ("asks.json", "joined.json", "pins.json"):
        (B._root() / ".page" / name).unlink(missing_ok=True)
    P._pressed.clear()


def verify_state(signed: dict) -> dict:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    pad = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))  # noqa: E731
    key = Ed25519PublicKey.from_public_bytes(pad(P.public_key()))
    assert signed["v"] == 2 and set(signed) == {"v", "p", "s"}
    key.verify(pad(signed["s"]), f"propi-board-state\n{signed['p']}".encode())
    try:  # SS-I14: a state never passes as a link (a link's signature is over the payload alone)
        key.verify(pad(signed["s"]), signed["p"].encode())
        raise AssertionError("a state verified as a link")
    except Exception as e:
        assert type(e).__name__ == "InvalidSignature", e
    return json.loads(pad(signed["p"]))


def check_rev3_config() -> None:
    """Unknown keys are left out (never the whole page off); wrong values are off; check() shows counts only."""
    fresh(REV3.replace("google: true}", "google: true, colour: blue}").replace("approver:", "flavour: 1\n          approver:"))
    found = P.setting()
    assert found and found["google"] and found["boards"]["board-1"]["approver"] == A, found
    assert found["boards"]["board-1"]["emails"] == {A: EA, B2: EB} and found["boards"]["board-1"]["web"] == [EW]
    shown = P.check()
    assert shown["on"] and shown["asks_to"] == "board-1" and "page.colour" in shown["left_out"], shown
    assert shown["boards"]["board-1"] == {"chat_members": 2, "emails": 2, "page_only": 1, "approver": True, "let_in": 0}, shown
    text = json.dumps(shown)
    assert not any(x in text for x in (*NUMBERS, EA, EB, EW)), "check() holds no number and no email"
    for bad in (REV3.replace(f"approver: '{A}'", f"approver: '{OTHER}'"),           # approver not of that board
                REV3.replace(f"'{A}': '{EA}'", f"'{OTHER}': '{EA}'"),               # email of someone not on the board
                REV3.replace(f"web: ['{EW}']", f"web: ['{EA}']"),                   # one email twice
                REV3.replace(f"web: ['{EW}']", "web: ['not an email']"),
                REV3.replace("google: true", "google: 'yes'"),
                REV3.replace(f"web: ['{EW}']", f"web: '{EW}'")):
        fresh(bad)
        assert P.setting() is None and not P.check()["on"], bad
    fresh(REV3)
    assert P.setting()


def check_rev3_people_and_state() -> None:
    """SS-I11/SS-I14: who is a member comes from the config; the signed list holds hashes, never a number or an email."""
    fresh(REV3)
    reset_page_state()
    import hashlib
    ppl = P.people("board-1")
    assert set(ppl) == {P.member_id(A), P.member_id(B2), P.email_id(EW)}, ppl
    out = verify_state(P.state())
    assert out["purpose"] == "propi-board-state" and out["google"] is True and out["asks_to"] == "board-1"
    rows = {r["id"]: r for r in out["boards"]["board-1"]["people"]}
    assert rows[P.member_id(A)] == {"id": P.member_id(A), "email": hashlib.sha256(EA.encode()).hexdigest()}
    assert rows[P.email_id(EW)]["email"] == hashlib.sha256(EW.encode()).hexdigest()
    assert rows.keys() == set(out["boards"]["board-1"]["members"]) and "people" in out["boards"]["board-2"]
    text = base64.urlsafe_b64decode(P.state()["p"] + "===").decode()
    assert not any(x in text for x in (*NUMBERS, EA, EB, EW, EA.split("@")[0])), "no number or email in the list"
    # The counter: always higher, also when its file is lost.
    first = verify_state(P.state())["n"]
    (B._root() / ".page/counter.json").unlink()
    assert verify_state(P.state())["n"] > first
    (B._root() / ".page/counter.json").write_text(json.dumps({"n": 10 ** 15}))
    assert verify_state(P.state())["n"] == 10 ** 15 + 1
    (B._root() / ".page/counter.json").unlink()
    # google: false: no email hash, no asks.
    fresh(REV3.replace("google: true", "google: false"))
    out = verify_state(P.state())
    assert all("email" not in r for r in out["boards"]["board-1"]["people"]) and out["asks_to"] is None
    assert P.take_asks([{"id": "1" * 32, "email": EX, "name": "Made Up", "sub": "111"}]) == {"ok": False, "why": "off"}
    # A page-only member's upload goes in, from "page:<id>", and shows as theirs.
    fresh(REV3)
    one = C.pdf([["made-up page-only upload"]])
    w = P.email_id(EW)
    assert P.put("board-1", "5" * 32, w, hashlib.sha256(one).hexdigest(), "w.pdf", one) == "ok"
    P.take_in(force=True)
    assert P.export()["boards"]["board-1"]["uploads"]["5" * 32]["status"] == "taken"
    files = P.export()["boards"]["board-1"]["files"]
    assert any(f["by"] == w for f in files), files


def asks(*items) -> dict:
    return P.take_asks([{"id": i, "email": e, "name": n, "sub": s} for i, e, n, s in items])


def press_event(choice: str, token: str, kind: str = "button_reply"):
    return SimpleNamespace(text="Let them in", media_urls=[], media_types=[],
                           raw_message={"type": "interactive", "interactive": {"type": kind, kind: {"id": f"pbask:{choice}:{token}", "title": "x"}}})


def check_rev3_asks() -> None:
    """SS-T16 (Propi side), SS-T17, SS-T18, SS-T21's limits: only the approver's own press with an open question's token."""
    fresh(REV3)
    reset_page_state()
    x, y, z = "a1" * 16, "b2" * 16, "c3" * 16
    assert asks((x, EX, "Made Up Person", "1001"))["open"] == 1
    assert asks((x, EX, "Made Up Person", "1001"))["open"] == 0, "the same ask again: nothing new"
    # No self-approval: a member's email, the approver's email, another open ask's email or sub. Names are plain words.
    got = asks(("d" * 32, EA, "Made Up", "2002"), ("e" * 32, EB, "Made Up", "2003"), ("f" * 32, EY, "Made Up", "1001"),
               ("0" * 32, EX, "Made Up", "2004"), ("9" * 32, EY, "<b>x</b> https://evil.example", "2005"), ("8" * 32, "x", "Made Up", "1"))
    assert got == {"ok": True, "open": 0, "closed": 5, "bad": 1}, got
    assert asks((y, EY, "Another Made Up", "1002"))["open"] == 1
    # Only the approver gets questions; a member, someone outside and the page-only member get none.
    assert P._due(B2) == [] and P._due(OTHER) == [] and P._due("") == []
    due = P._due(A)
    assert [q["email"] for q in due] == [EX, EY] and all(P._ID.fullmatch(q["token"]) for q in due)
    assert P._due(A) == [], "a question is sent once"
    q = P.question(A, due[0])
    ids = [b["reply"]["id"] for b in q["interactive"]["action"]["buttons"]]
    assert ids == [f"pbask:yes:{due[0]['token']}", f"pbask:no:{due[0]['token']}"] and EX in q["interactive"]["body"]["text"]
    # SS-T17: nobody else's press counts, nor a press without a sent question's token, nor typed words.
    assert P._press(SimpleNamespace(text="yes", raw_message={"type": "text"})) is None
    assert P._press(SimpleNamespace(text="Let them in", raw_message={"type": "interactive", "interactive": {
        "type": "button_reply", "button_reply": {"id": "agaccess:yes:" + "a" * 32}}})) is None
    assert P._press(press_event("yes", "zz")) == (False, "")
    for user in (B2, OTHER, C.OWNER, FAR, ""):
        assert P.answer_press(user, True, due[0]["token"]) == P.CLOSED_TEXT, user
    assert P.answer_press(A, True, "f" * 32) == P.CLOSED_TEXT
    assert P.email_id(EX) not in P.people("board-1")
    # The approver says yes to one and no to the other.
    assert P.answer_press(A, True, due[0]["token"]).startswith("Done: they can")
    assert P.answer_press(A, True, due[0]["token"]).startswith("Done: they can"), "a press Meta sends twice: same answer"
    P._pressed.clear()
    assert P.answer_press(A, False, due[0]["token"]) == P.CLOSED_TEXT, "an answered question can't be answered again"
    assert P.answer_press(A, False, due[1]["token"]).startswith("Done: not let in")
    ppl = P.people("board-1")
    assert ppl[P.email_id(EX)] == {"email": EX, "sub": "1001", "joined": True} and P.email_id(EY) not in ppl
    rows = {r["id"]: r for r in verify_state(P.state())["boards"]["board-1"]["people"]}
    assert rows[P.email_id(EX)]["sub"] == "1001"
    states = verify_state(P.state())["boards"]["board-1"]["asks"]
    assert states[x] == "yes" and states[y] == "no" and states["d" * 32] == "closed"
    # No again within 30 days: the same sub or email is closed as "no" at once.
    assert asks(("7" * 32, "other-" + EY, "Another Made Up", "1002"))["closed"] == 1
    assert verify_state(P.state())["boards"]["board-1"]["asks"]["7" * 32] == "no"
    # The answered asks hold no email or name any more.
    kept = json.loads((B._root() / ".page/asks.json").read_text())
    assert EX not in json.dumps(kept["asks"]) and EY not in json.dumps(kept)
    # SS-T16, Propi's side: a joined.json or an ask written by hand lets nobody in.
    joined = json.loads((B._root() / ".page/joined.json").read_text())
    joined["board-1"][P.email_id(EY)] = {"email": EY, "sub": "1002", "at": time.time(), "mac": "0" * 64}
    joined["board-1"][P.email_id("hand@example.test")] = {"email": "hand@example.test", "sub": "1003", "at": time.time()}
    joined["board-2"] = {P.email_id("hand@example.test"): dict(joined["board-1"][P.email_id(EX)])}  # a mark of board-1, on board-2
    (B._root() / ".page/joined.json").write_text(json.dumps(joined))
    assert set(P.people("board-1")) == {P.member_id(A), P.member_id(B2), P.email_id(EW), P.email_id(EX)}
    assert set(P.people("board-2")) == {P.member_id(OTHER)}
    kept["asks"][z] = {"board": "board-1", "at": time.time(), "status": "yes", "email": "hand@example.test", "name": "Hand Made", "sub": "1004"}
    (B._root() / ".page/asks.json").write_text(json.dumps(kept))
    assert P.email_id("hand@example.test") not in P.people("board-1")
    # Limits: 3 questions at a time, 10 an hour, 20 open; an ask ends after 7 days.
    reset_page_state()
    got = asks(*((f"{i:032x}", f"asker{i}@example.test", "Made Up", str(5000 + i)) for i in range(1, 21)))
    assert got["open"] == 20 and asks(("e" * 32, "late@example.test", "Made Up", "6000"))["closed"] == 1
    assert len(P._due(A)) == 3 and P._due(A) == []
    data = json.loads((B._root() / ".page/asks.json").read_text())
    for a in data["asks"].values():
        if a["status"] == "sent":
            a["status"], a["email"], a["name"] = "no", "", ""
    (B._root() / ".page/asks.json").write_text(json.dumps(data))
    assert len(P._due(A)) == 3 and len(P._due(A)) == 0
    data = json.loads((B._root() / ".page/asks.json").read_text())
    data["times"] = [time.time()] * 10
    for a in data["asks"].values():
        if a["status"] == "sent":
            a["status"] = "closed"
        a["at"] -= 8 * 86400 if a["status"] == "open" and a["sub"] == "5020" else 0
    (B._root() / ".page/asks.json").write_text(json.dumps(data))
    assert P._due(A) == [], "10 an hour"
    assert verify_state(P.state())["boards"]["board-1"]["asks"]["%032x" % 20] == "closed", "an ask ends after 7 days"
    assert P.waiting() == {"board-1": 13}
    # Two boards with an approver: nobody can ask (the page has one address for all).
    fresh(REV3.replace("      board-2: {members: [" + OTHER + "]}", f"      board-2: {{members: [{OTHER}], page: {{approver: '{OTHER}'}}}}"))
    assert P.setting() and P.check()["asks_to"] is None and asks(("e" * 32, EX, "Made Up", "1"))["why"] == "no approver"
    fresh(REV3)
    reset_page_state()


def check_rev3_pins() -> None:
    """SS-I17 (Propi side): the first sub counts, another one is refused; a new email in the config clears the pin."""
    fresh(REV3)
    reset_page_state()
    a, w = P.member_id(A), P.email_id(EW)
    assert P.take_pins([{"board": "board-1", "member": a, "sub": "900"}, {"board": "board-1", "member": w, "sub": "901"},
                        {"board": "board-2", "member": a, "sub": "902"}, {"board": "board-1", "member": P.member_id(B2), "sub": "../x"}]) \
        == {"ok": True, "pinned": 2, "refused": 2}
    assert P.take_pins([{"board": "board-1", "member": a, "sub": "999"}]) == {"ok": True, "pinned": 0, "refused": 1}
    assert P.people("board-1")[a]["sub"] == "900"
    fresh(REV3.replace(EA, "member-a-new@example.test"))
    assert "sub" not in P.people("board-1")[a], "a new email clears the pin"
    fresh(REV3)
    assert P.people("board-1")[a]["sub"] == "900" and P.unpin(a) == "unpinned" and "sub" not in P.people("board-1")[a]
    assert P.unpin("x") == "bad id" and P.remove(w) == "not found"
    reset_page_state()


class FakeAdapter:
    def __init__(self, fail: bool = False):
        self.sent, self.fail = [], fail

    async def _post_messages(self, payload, **_kw):
        self.sent.append(payload)
        return ([], "refused") if self.fail else ([{"id": "wamid.x"}], None)


def check_rev3_before_turn() -> None:
    """In the gateway's place: a press never reaches the turn, the approver's message sends the questions and goes on."""
    import asyncio
    fresh(REV3)
    reset_page_state()
    asks(("a" * 32, EX, "Made Up Person", "3001"))
    adapter = FakeAdapter(fail=True)
    runner = SimpleNamespace(_delivery_adapter_for=lambda src: adapter)

    def run(user, event):
        B.receive(C.source(user), event)
        return asyncio.run(P.before_turn(runner, C.source(user), event))
    hello = lambda: SimpleNamespace(text="hello", media_urls=[], media_types=[], raw_message={"type": "text"})  # noqa: E731
    assert run(A, hello()) is None and len(adapter.sent) == 1, "Meta refused it: it stays open"
    adapter.fail = False
    assert run(B2, hello()) is None and len(adapter.sent) == 1, "not to a member who is not the approver"
    assert run(A, hello()) is None and len(adapter.sent) == 2
    q = adapter.sent[-1]
    assert q["to"] == A and q["type"] == "interactive" and EX in q["interactive"]["body"]["text"]
    token = q["interactive"]["action"]["buttons"][0]["reply"]["id"].rsplit(":", 1)[1]
    assert run(B2, press_event("yes", token)) == P.CLOSED_TEXT, "Michelle can't"
    assert run(A, press_event("no", "q" * 32)) == P.CLOSED_TEXT, "a bad pbask id is claimed, and closed"
    assert run(A, press_event("yes", token)).startswith("Done: they can")
    assert P.email_id(EX) in P.people("board-1") and len(adapter.sent) == 2
    assert run(A, SimpleNamespace(text="board page", media_urls=[], media_types=[], raw_message={})).startswith("Your board page link")
    reset_page_state()


def check_rev3_cli() -> None:
    """The commands the job and Liran's card run, as they run them."""
    fresh(REV3)
    reset_page_state()
    env = {**os.environ, "HERMES_HOME": str(C.HOME)}
    run = lambda *a, stdin=b"": subprocess.run([sys.executable, "-m", "gateway.board_page", *a], input=stdin, env=env,  # noqa: E731
                                               cwd="/opt/hermes", capture_output=True, timeout=60)
    out = run("state")
    assert out.returncode == 0 and verify_state(json.loads(out.stdout))["boards"]["board-1"]["people"]
    done = run("ask", stdin=json.dumps([{"id": "4" * 32, "email": EX, "name": "Made Up", "sub": "77"}]).encode())
    assert done.returncode == 0 and json.loads(done.stdout)["open"] == 1, done
    assert run("ask", stdin=b"x" * (P.MAX_IN + 2)).returncode == 2 and run("ask", stdin=b"{").returncode == 2
    done = run("pin", stdin=json.dumps([{"board": "board-1", "member": P.member_id(B2), "sub": "78"}]).encode())
    assert done.returncode == 0 and json.loads(done.stdout)["pinned"] == 1
    assert json.loads(run("waiting").stdout) == {"board-1": 1}
    shown = run("check")
    assert shown.returncode == 0 and json.loads(shown.stdout)["google"] is True
    assert run("unpin", P.member_id(B2)).stdout.decode().strip() == "unpinned"
    assert run("remove", "x").stdout.decode().strip() == "bad id"
    fresh(C.ON)
    assert run("check").returncode == 1
    reset_page_state()


def check_logs() -> None:
    """SS-T11 for Propi's side: the log of this whole run holds no number, file name or title."""
    text = LOG.getvalue()
    assert "board_page:" in text
    for word in (*NUMBERS, "Ledger", "Made-up", "made-up", "cli <x>", "notice.pdf", "two.pdf", "@example.test", "Made Up"):
        assert word not in text, word


if __name__ == "__main__":
    for check in (check_off, check_keys, check_ids, check_link, check_put_and_take, check_cli, check_export, check_rev3_config,
                  check_rev3_people_and_state, check_rev3_asks, check_rev3_pins, check_rev3_before_turn, check_rev3_cli, check_logs):
        check()
        print(check.__name__, "ok")
    print("check_page: ok")
