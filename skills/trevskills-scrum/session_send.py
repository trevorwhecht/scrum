#!/usr/bin/env python3
"""Send Trevor's words from the voice chat to a Claude Code chat open in his terminals, and text him when it finishes
or stops to ask, for the phone connector (mcp_bridge.py's sessions_send and sessions_watch).

Every open Claude Code session has an inbox for messages from other sessions: the unix socket named by
messagingSocketPath in <config>/sessions/<pid>.json, opened with the peerToken of the .key file beside it. `deliver`
writes two JSON lines there, as Claude Code 2.1.357's own SendMessage does (measured, job 3207): the auth line and one
`user` message, never a keystroke, a permission answer or a control line. The message declares permission class
`prompting`; Claude Code holds it for his yes in that window when the chat's own class differs, and never lets it
approve anything. The inbox answers nothing on that connection: a held or refused message is reported to the address
in `from`, so a listener waits there, and an accepted one shows up in the chat's transcript.

"Delivered" is said only when the send id is in that transcript (`find_send`). session-sends.json keeps each send for
AGAIN seconds (a hash of the words, never the words), so the same words are not written to the same chat twice.
session-watches.json holds the chats he is to be texted about; `watch_loop`, on the connector's own thread, looks at
them every TICK seconds, only while there is one. Both files sit in ~/.claude/trevskills-scrum, each under its lock.

The shop Mac runs this same file over shop.run: `python3 session_send.py --json send|state`, one JSON object on stdin,
the answer as JSON. The main Mac finds the chat, redacts and words the replies. Stdlib only; errors are
mcp_bridge.ToolError.
"""
import concurrent.futures, contextlib, fcntl, hashlib, json, os, re, secrets, select, socket, sys, time, uuid  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mcp_bridge  # noqa: E402
import sessions  # noqa: E402
from mcp_bridge import ToolError  # noqa: E402

MESSAGE_MAX = 4000
WAIT = 20  # seconds a send waits for its id to show in the transcript
GRACE = 2  # seconds a queued message gets to be read before the reply says queued
AGAIN = 600  # the same words to the same chat within this many seconds are not written again
CONNECT_SECS = 5
TICK = 15
WATCH_SECS = 24 * 3600
CLAIM_SECS = 180  # longer than one shop look (SHOP_TIMEOUT) and one text take
RETRY_MAX = 900  # a failed text is tried again after TICK seconds, then twice as long each time, up to this
SHOP_TIMEOUT = 60  # over WAIT, with room for ssh and a cold python
CHOICES_MAX = 10
SAID_MAX = 200  # characters of its newest reply in a text to him
SENDER = "Trevor's voice chat"
IGNORED = {"the", "chat", "a", "an", "my", "session"}
SHOP_CMD = sessions.SHOP_CMD.replace("sessions.py", "session_send.py")
NOT_SENT, NOT_WATCHED = "Nothing was sent", "Nothing is watched"
UNSURE = "Do not say it was delivered."


def now():
    return time.time()


# ---- the saved files ----

@contextlib.contextmanager
def saved(name):
    """The rows of ~/.claude/trevskills-scrum/<name>.json under its lock, written back when the block changed them."""
    folder = sessions.home() / ".claude" / "trevskills-scrum"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.json"
    with (folder / f"{name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        got = sessions.read_json(path)
        rows = [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []
        before = json.dumps(rows)
        yield rows
        if json.dumps(rows) != before:
            tmp = folder / f"{name}.json.tmp"
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(rows, f)
            os.replace(tmp, path)


# ---- on the Mac the chat runs on ----

def open_chats():
    """[(config dir, registry dict)] of the sessions running now on this Mac, one per session id (its newest)."""
    reg = sessions.registry()
    starts = sessions.ps_starts({os.getpid(), *(s["pid"] for _, s in reg)})
    if os.getpid() not in starts:  # ps failed: every chat would look closed
        raise ToolError("this Mac's process list could not be read")
    out = {}
    for cfg, s in sorted(reg, key=lambda r: r[1].get("startedAt") or 0):
        if sessions.is_live(s, starts):
            out[s["sessionId"]] = (cfg, s)
    return list(out.values())


def cwd_of(s):
    return s["cwd"] if isinstance(s.get("cwd"), str) else ""


def why_not(s):
    """Why a running session is no terminal chat of his to send to, or None."""
    if s.get("entrypoint") != "cli":
        return "is a headless run, not a chat open in a terminal"
    if job := sessions.job_of(cwd_of(s)):
        return f"is the agent of scrum job {job}, not one of his chats"
    if not isinstance(s.get("messagingSocketPath"), str):
        return "has no inbox for messages"
    return None


def state_of(s):
    return sessions.STATES.get(s.get("status"), "idle")


def chat(cfg, s):
    """One running session as the finder and the replies use it."""
    sid, cwd = s["sessionId"], cwd_of(s)
    path = sessions.transcript(cfg, cwd, sid)
    e = sessions.entry(cfg, sid, cwd, path, sessions.mtime(path), state_of(s), s.get("name"))
    former = s.get("formerNames") if isinstance(s.get("formerNames"), list) else []
    names = [e["title"]]
    if not sessions.is_helper(cwd):
        names += [f.get("name") for f in former if isinstance(f, dict)]
        names.append(sessions.first_ask(path, cwd) if path else None)
    return {**e, "names": [n for n in names if isinstance(n, str)], "why": why_not(s), "stamp": s.get("statusUpdatedAt")}


def find(prefix):
    """{"chats": running sessions on this Mac, all or those whose id starts with `prefix`, "closed": the title of a
    closed one with that id}."""
    out = {"chats": [chat(cfg, s) for cfg, s in open_chats() if s["sessionId"].startswith(prefix or "")], "closed": None}
    if prefix and not out["chats"] and (e := sessions.find_local(prefix)):
        out["closed"] = e["title"]
    return out


def inbox(cfg, s):
    """A connection to the session's own inbox and the token of its own key file; ToolError when either is missing."""
    path = s["messagingSocketPath"]
    key = sessions.read_json(cfg / "sessions" / f"{s['pid']}.{hashlib.sha256(path.encode()).hexdigest()}.key")
    if not isinstance(key, dict) or not isinstance(key.get("peerToken"), str) or key.get("procStart") != s.get("procStart"):
        raise ToolError(f"{NOT_SENT}: its inbox has no key this Mac can use")
    conn = socket.socket(socket.AF_UNIX)
    conn.settimeout(CONNECT_SECS)
    try:
        conn.connect(path)
    except OSError as e:
        conn.close()
        raise ToolError(f"{NOT_SENT}: its inbox did not answer ({e.__class__.__name__})")
    return conn, key["peerToken"]


@contextlib.contextmanager
def reply_address(path):
    """A listener on `path` for the inbox's held or refused report, removed after; None when it cannot be made (the
    send still goes, and is then confirmed by the transcript alone)."""
    box = socket.socket(socket.AF_UNIX)
    try:
        try:
            box.bind(path)
            os.chmod(path, 0o600)
            box.listen(4)
        except OSError:
            yield None
        else:
            yield box
    finally:
        box.close()
        with contextlib.suppress(OSError):
            os.unlink(path)


def heard(box, msg_id, secs):
    """(status, reason) the inbox reports for message `msg_id` within `secs` seconds, or None."""
    if box is None:
        time.sleep(secs)
        return None
    if not select.select([box], [], [], secs)[0]:
        return None
    data = b""
    with contextlib.suppress(OSError):
        conn, _ = box.accept()
        with conn:
            conn.settimeout(1)
            while len(data) < 65536 and (chunk := conn.recv(8192)):
                data += chunk
    for line in data.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("action") == "peer_message_status" and o.get("orig_msg_id") == msg_id:
            return ("held" if o.get("status") == "held" else "refused"), str(o.get("reason") or o.get("status") or "")
    return None


def texts_of(content):
    return "\n".join(b["text"] for b in sessions.blocks({"message": {"content": content}}) if isinstance(b.get("text"), str))


def find_send(path, send_id, offset=0):
    """{"queued", "read", "at", "replied"}: whether send `send_id` is in the transcript, as an enqueued message or as
    one the chat took in (a user record or a queued_command), when it was, and whether Claude has written since."""
    out = {"queued": False, "read": False, "at": None, "replied": False}
    mark = f"(send id {send_id})"
    try:
        f = path.open("rb")
    except (OSError, AttributeError):
        return out
    with f:
        if offset <= os.fstat(f.fileno()).st_size:
            f.seek(offset)
        for line in f:
            if send_id.encode() not in line and not (out["read"] and b'"assistant"' in line):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            kind = o.get("type") if isinstance(o, dict) else None
            text = ""
            if kind == "assistant":
                out["replied"] = out["read"]
            elif kind == "queue-operation" and o.get("operation") == "enqueue":
                out["queued"] = out["queued"] or mark in str(o.get("content"))
            elif kind == "attachment" and isinstance(a := o.get("attachment"), dict) and a.get("type") == "queued_command":
                text = texts_of(a.get("prompt"))
            elif kind == "user" and not o.get("isCompactSummary") and isinstance(o.get("message"), dict):
                text = texts_of(o["message"].get("content"))
            if not out["read"] and "<cross-session-message" in text and mark in text:
                out.update(read=True, at=sessions.iso_time(o.get("timestamp")))
    return out


def frames(token, address, msg_id, text):
    """The two lines a send writes. Claude Code's own client escapes the closing tag the same way."""
    text = re.sub(r"<(?=/cross-session-message)", r"<\\", text, flags=re.I)
    content = (f'<cross-session-message from="{address}" from-name="{SENDER}" from-mode="prompting">\n{text}\n'
               '</cross-session-message>')
    return [{"type": "auth", "token": token},
            {"msgV": 1, "msg_id": msg_id, "type": "user", "message": {"role": "user", "content": content},
             "priority": "next", "from": address}]


def settle(row, path, box=None):
    """(result, reason) of the send in `row`: delivered, queued, held, refused or unconfirmed, after at most WAIT
    seconds. `box` is the listener of a send just written; without one, an earlier held or refused stands at once."""
    end, queued_at = time.monotonic() + WAIT, None
    while True:
        found = find_send(path(), row["send_id"], row["offset"])
        if found["read"]:
            return ("queued" if box and row["state"] == "working" else "delivered"), ""
        if found["queued"]:
            queued_at = queued_at or time.monotonic()
            if time.monotonic() - queued_at >= GRACE:
                return "queued", ""
        elif row.get("result") in ("held", "refused"):
            return row["result"], row.get("reason", "")
        if time.monotonic() >= end:
            return "unconfirmed", ""
        if got := heard(box, row["msg_id"], min(0.3, GRACE)):
            return got


def deliver(ask):
    """Write one message to the inbox of this Mac's chat `ask["id"]`, unless the same words went to it in the last
    AGAIN seconds, and say what came of it: {"result", "reason", "again", and the send's row}."""
    sid, message = ask["id"], ask["message"]
    digest = hashlib.sha256(f"{sid}\0{message}".encode("utf-8", "surrogatepass")).hexdigest()
    with contextlib.ExitStack() as stack:
        box = None
        with saved("session-sends") as rows:
            rows[:] = [r for r in rows if now() - r.get("at", 0) < AGAIN]
            row = next((r for r in rows if r.get("digest") == digest), None)
            again = row is not None
            cfg, s = next(((c, s) for c, s in open_chats() if s["sessionId"] == sid), (None, None))
            if not again:
                if not s:
                    raise ToolError(f"{NOT_SENT}: that chat closed")
                if why := why_not(s):
                    raise ToolError(f"{NOT_SENT}: that chat {why}")
                conn, token = inbox(cfg, s)
                stack.enter_context(conn)
                path = sessions.transcript(cfg, cwd_of(s), sid)
                reply_to = str(Path(s["messagingSocketPath"]).parent / f"{os.getpid()}-{ask['send_id']}.sock")
                box = stack.enter_context(reply_address(reply_to))
                row = {"digest": digest, "id": sid, "send_id": ask["send_id"], "msg_id": str(uuid.uuid4()), "at": now(),
                       "offset": path.stat().st_size if path else 0, "state": state_of(s), "stamp": s.get("statusUpdatedAt")}
                rows.append(row)
        if not again:  # saved first: whatever happens to this process now, the same words are not written twice
            text = f"{sessions.VOICE_HEAD}{sessions.when(row['at'])} Pacific (send id {row['send_id']}).\n{message}"
            data = "".join(json.dumps(f) + "\n" for f in frames(token, f"uds:{reply_to}", row["msg_id"], text))
            with contextlib.suppress(OSError):  # cut off part way: the transcript says whether it arrived
                conn.sendall(data.encode())
            conn.close()
        result, reason = settle(row, lambda: transcript_of(sid), box)
    with saved("session-sends") as rows:
        for r in rows:
            if r.get("send_id") == row["send_id"]:
                r.update(result=result, reason=reason)
    return {**row, "result": result, "reason": reason, "again": again, "state_now": state_of(s) if s else "closed"}


def transcript_of(sid):
    """The transcript of a session on this Mac, whether it is open or not."""
    return next((p for c in sessions.CONFIG_DIRS if (p := sessions.transcript(sessions.home() / c, "", sid))), None)


def look(ask):
    """How this Mac's chat `ask["id"]` stands: live, state and stamp, what find_send says of `ask["send_id"]`, and with
    `ask["reply"]` the newest reply."""
    s = next((s for _, s in open_chats() if s["sessionId"] == ask["id"]), None)
    path = transcript_of(ask["id"])
    out = {"live": bool(s), "state": state_of(s) if s else "idle", "stamp": s.get("statusUpdatedAt") if s else None}
    if ask.get("send_id"):
        out.update(find_send(path, ask["send_id"], ask.get("offset") or 0))
    if ask.get("reply") and path:
        cwds = (cwd_of(s) if s else "", sessions.head_info(path)[0] or "")
        msgs = sessions.messages(path, next(filter(sessions.is_helper, cwds), cwds[0]))[0]
        out["said"] = next((m["text"] for m in reversed(msgs) if m["role"] in ("assistant", "note")), "")
    return out


def answer(verb, ask):
    if verb == "send":
        return deliver(ask)
    return look(ask) if ask.get("id") else find(ask.get("find"))


# ---- the main Mac's side ----

def shop_ask(verb, ask):
    """(answer, None, True) from the shop Mac's copy of this file, or (None, why, whether it surely never ran)."""
    import shop  # beside this file
    r = shop.run(SHOP_CMD + verb, SHOP_TIMEOUT, input=json.dumps(ask))
    err = ((r.stderr or "").strip().splitlines() or [""])[-1][:120]
    if r.returncode != 0:
        never = r.returncode in (3, 127) or err == "worker marked down" or "connect to host" in err or "resolve hostname" in err
        return None, sessions.SHOP_DOWN + (f" ({err})" if r.returncode == 3 else ""), never
    try:
        got = json.loads(r.stdout)
    except ValueError:
        got = None
    if not isinstance(got, dict):
        return None, sessions.SHOP_DOWN + " (its reply was not JSON)", False
    if got.get("error"):
        raise ToolError(str(got["error"]))
    return got, None, True


def ask_mac(mac, verb, ask):
    """(answer, why there is none, whether the ask surely never ran) from the Mac the chat is on."""
    return shop_ask(verb, ask) if mac == "shop" else (answer(verb, ask), None, True)


def name_words(text):
    return re.findall(r"[^\W_]+", re.sub(r"['’]", "", text.lower()))


def near(a, b):
    """True for the same word, or two words of 4 or more letters one letter apart (added, left out or changed)."""
    if a == b:
        return True
    a, b = sorted((a, b), key=len)
    if len(a) < 4 or len(b) - len(a) > 1 or not (a + b).isalpha():
        return False
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    return a[i:] == b[i + 1:] or a[i + 1:] == b[i + 1:]


def named(chat, asked):
    """True when one of the chat's names holds every word of `asked`."""
    return bool(asked) and any(all(any(near(q, w) for w in words) for q in asked)
                               for words in (name_words(n) for n in chat["names"]))


def choices(nothing, why, chats, down):
    """The reply when no one chat was found: why, then the chats it could be."""
    scrub = sessions.scrubber()
    chats = sorted(chats, key=lambda c: -(c.get("last") or 0))
    lines = [f"{nothing}: {why}" + (" Ask him which one he means, then call again with its session id:" if chats else
                                    " No terminal chat is open.")]
    lines += [sessions.label(c, scrub) for c in chats[:CHOICES_MAX]]
    if len(chats) > CHOICES_MAX:
        lines.append(f"{len(chats) - CHOICES_MAX} more; sessions_list shows them")
    if down:
        lines.append(f"{down}, so its chats were not checked")
        if why.startswith("no open"):
            raise ToolError("\n".join(lines))
    return "\n".join(lines)


def shops(got):
    return sessions.from_shop(got["chats"]) if got else []


def by_id(asked, nothing):
    """(chat, reply, shop down line) for a session id or the start of one; all None when no Mac knows it."""
    mine, down = find(asked), None
    chats, closed = mine["chats"], mine["closed"]
    if not chats and closed is None:
        theirs, down, _ = shop_ask("state", {"find": asked})
        chats, closed = shops(theirs), theirs and theirs.get("closed")
    chats = [c for c in chats if c["id"] == asked] or chats
    if len(chats) > 1:
        return None, choices(nothing, f"{len(chats)} open chats match {asked}.", chats, None), None
    if chats:
        if chats[0]["why"]:
            raise ToolError(f"{nothing}: session {asked} {chats[0]['why']}")
        return chats[0], None, None
    if closed is not None:
        raise ToolError(f"{nothing}: session {asked} is closed; only a chat open in a terminal can be used")
    return None, None, down


def resolve(session, nothing):
    """(chat, None, note) for the one open terminal chat `session` names, by id or by name, on either Mac, or (None,
    the reply with the choices, None). `nothing` opens every reply that did not act."""
    asked = " ".join(session.split()) if isinstance(session, str) else ""
    if not asked:
        raise ToolError(f"{nothing}: session is the chat's name or its session id")
    if sessions.SESSION_RE.fullmatch(asked.lower()):
        one, reply, down = by_id(asked.lower(), nothing)
        if one or reply:
            return one, reply, None
        if down and re.search(r"\d", asked):
            raise ToolError(f"{nothing}: no session {asked} on the main Mac; {down}, so it was not checked")
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        fut = pool.submit(shop_ask, "state", {})
        mine = find(None)["chats"]
        theirs, down, _ = fut.result()
    chats = [c for c in mine + shops(theirs) if not c["why"]]
    hits = [c for c in chats if named(c, [w for w in name_words(asked) if w not in IGNORED])]
    if len(hits) == 1:
        return hits[0], None, f" ({down}, so its chats were not checked)" if down else ""
    if hits:
        return None, choices(nothing, f'{len(hits)} open chats match "{asked}".', hits, down), None
    return None, choices(nothing, f'no open terminal chat matches "{asked}".', chats, down), None


@contextlib.contextmanager
def opens_with(nothing):
    """Every ToolError of the block says first that nothing was done."""
    try:
        yield
    except ToolError as e:
        raise e if str(e).startswith(nothing) else ToolError(f"{nothing}: {e}")


def called(c, scrub):
    return f'"{sessions.short(scrub(c["title"]), sessions.TITLE_MAX)}"'


def send(session, message):
    """sessions_send's reply: his words written once to the one chat `session` names, and what came of it."""
    if not isinstance(message, str):
        raise ToolError(f"{NOT_SENT}: message is his words, as text")
    if not message.strip():
        raise ToolError(f"{NOT_SENT}: the message is empty")
    if len(message) > MESSAGE_MAX:
        raise ToolError(f"{NOT_SENT}: the message is {len(message):,} characters and {MESSAGE_MAX:,} is the most")
    send_id = secrets.token_hex(6)
    with opens_with(NOT_SENT):
        c, reply, note = resolve(session, NOT_SENT)
        if not c:
            return reply
        got, down, never = ask_mac(c["mac"], "send", {"id": c["id"], "message": message, "send_id": send_id})
    if not got:
        if never:
            raise ToolError(f"{NOT_SENT}: {down}")
        got = {"send_id": send_id, "result": "unconfirmed", "offset": 0, "state": c["state"], "stamp": c["stamp"]}
    result, why = got["result"], sessions.short(sessions.scrubber()(got.get("reason") or ""), 300)
    who = f'{called(c, sessions.scrubber())} on the {c["mac"]} Mac'
    text = {"delivered": f"Delivered to {who}.",
            "queued": f"Sent to {who}: delivered, queued as its next message.",
            "held": f"Held by {who}, not read yet: {why} He can let it in in that window. {UNSURE}",
            "refused": f"Refused by {who}: {why} {UNSURE}",
            }.get(result, f"Not confirmed: the message to {who} did not show in its transcript"
                          + (f" ({down})" if down else "") + f". {UNSURE} Sending the same words again checks on it.")
    if got.get("again"):
        text = f"Not sent again, the same words went to it at {sessions.when(got['at'])} Pacific. Now: {text}"
    if result in ("delivered", "queued") and got.get("state_now") == "waiting on you":
        text += " That chat is waiting on him in its window; this message does not answer that."
    if result not in ("held", "refused") and add_watch(c, got):
        text += " He gets one text when it finishes or stops to ask."
    return f"{text} (send id {got['send_id']}){note or ''}"


def watch(session):
    """sessions_watch's reply: one text to him when the chat `session` names next finishes or stops to ask."""
    with opens_with(NOT_WATCHED):
        c, reply, note = resolve(session, NOT_WATCHED)
    if not c:
        return reply
    add_watch(c)
    state = {"working": "working now"}.get(c["state"], c["state"])
    return (f"Watching {called(c, sessions.scrubber())} on the {c['mac']} Mac ({state}): he gets one text when it next "
            f"finishes or stops to ask.{note or ''}")


# ---- the watches ----

def add_watch(c, sent=None):
    """Save a watch on chat `c`, in place of one it has; False when `sent` is an old send he was already texted about."""
    base = sent or c
    with saved("session-watches") as rows:
        if sent and any(r.get("texted") == sent["send_id"] for r in rows):
            return False
        if sent and sent.get("again") and any(r.get("id") == c["id"] for r in rows):
            return True
        rows[:] = [r for r in rows if r.get("id") != c["id"]]
        rows.append({"id": c["id"], "mac": c["mac"], "title": c["title"], "at": now(), "key": secrets.token_hex(6),
                     "send_id": sent["send_id"] if sent else None, "offset": base.get("offset") or 0,
                     "state": base["state"], "stamp": base["stamp"]})
    return True


def event(w, got):
    """What just happened to the watched chat: closed, asks, finished, or None. `stamp` is when its status last
    changed, on its own Mac's clock, so a turn that began and ended between two looks still counts."""
    if not got["live"]:
        return "closed"
    timed = isinstance(got["stamp"], (int, float)) and isinstance(w["stamp"], (int, float))
    moved = got["stamp"] != w["stamp"] if timed else got["state"] != w["state"]
    if got["state"] == "waiting on you":
        return "asks" if moved else None
    if got["state"] != "idle":
        return None
    if w["send_id"]:  # idle since it took the message in, not idle from before
        done = got["read"] and (got["stamp"] / 1000 > got["at"] if timed and got["at"] else got["replied"])
        return "finished" if done else None
    return "finished" if moved else None


def change(w, **new):
    """Set fields on the saved watch `w`; False when it is gone or was replaced by a newer one."""
    with saved("session-watches") as rows:
        row = next((r for r in rows if r.get("key") == w["key"]), None)
        if row:
            row.update(new)
        return bool(row)


def claim(w):
    """True when this connector may send the text of `w` now: no other one holds it."""
    with saved("session-watches") as rows:
        row = next((r for r in rows if r.get("key") == w["key"]), None)
        if not row or now() - row.get("claim", 0) < CLAIM_SECS:
            return False
        row["claim"] = now()
        return True


def text_him(w, what, said):
    scrub = sessions.scrubber()
    line = {"finished": "finished.", "asks": "stopped and is waiting on you.", "closed": "closed."}[what]
    said = sessions.short(re.sub(r"https?://\S+", "[link]", scrub(said)), SAID_MAX) if said and what != "closed" else ""
    mcp_bridge.t_text({"message": f"Your chat {called(w, scrub)} {line}" + (f" Last said: {said}" if said else "")})


def look_at(w, **more):
    """`look` at the watched chat, or None when its Mac did not say."""
    try:
        return ask_mac(w["mac"], "state", {"id": w["id"], "send_id": w["send_id"], "offset": w["offset"], **more})[0]
    except ToolError:
        return None


def watch_tick():
    """One look at every watched chat, and the text for each that finished, stopped to ask or closed."""
    with saved("session-watches") as rows:
        rows[:] = [r for r in rows if now() - r.get("at", 0) < WATCH_SECS]
        due = [dict(r) for r in rows if "texted" not in r and r.get("next", 0) <= now()]
    down = False
    for w in due:
        if w["mac"] == "shop" and down:
            continue
        got = look_at(w)
        if got is None:
            down = down or w["mac"] == "shop"
            continue
        what = event(w, got)
        if (what == "closed") != bool(w.get("gone")):
            change(w, gone=what == "closed")  # closed counts at the second look: a registry file is rewritten in place
            continue
        if not what or not claim(w):
            continue
        got = look_at(w, reply=True)  # the state again, right before the text
        if got is None or event(w, got) != what:
            change(w, claim=0)
            continue
        try:
            text_him(w, what, got.get("said"))
        except ToolError as e:
            tries = w.get("tries", 0) + 1
            print(f"sessions_watch: the text about session {w['id']} failed, try {tries}: {e}", flush=True)
            change(w, claim=0, tries=tries, next=now() + min(TICK * 2 ** (tries - 1), RETRY_MAX))
            continue
        with saved("session-watches") as rows:
            rows[:] = [r for r in rows if r.get("key") != w["key"]]
            if w["send_id"]:
                rows.append({"texted": w["send_id"], "at": now()})


def watch_loop(stop=None):
    """watch_tick every TICK seconds, on the connector's own thread; an error is logged and the next tick still runs."""
    while not (stop and stop.is_set()):
        try:
            watch_tick()
        except Exception as e:  # noqa: BLE001
            print(f"sessions_watch: {e.__class__.__name__}: {e}", flush=True)
        time.sleep(TICK)


def main(argv):
    """`--json send|state`, one JSON object on stdin: this Mac's answer as JSON (the shop side)."""
    if len(argv) != 2 or argv[0] != "--json" or argv[1] not in ("send", "state"):
        raise SystemExit("usage: session_send.py --json send|state  (a JSON object on stdin)")
    try:
        out = answer(argv[1], json.load(sys.stdin))
    except ToolError as e:
        out = {"error": str(e)}
    print(json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
