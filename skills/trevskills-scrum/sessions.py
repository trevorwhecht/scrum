#!/usr/bin/env python3
"""The Claude Code sessions open in Trevor's terminals, read-only, for the phone connector (mcp_bridge.py's
sessions_list, sessions_read and sessions_search), so a chat sees an agent already on a problem before it files a job.

A session is open when ~/.claude/sessions/<pid>.json (or ~/.claude-owa's) names a live pid (ps shows it, started at
its procStart); its status gives the state: waiting is "waiting on you", busy or running is "working", anything else,
or a dead pid, is "idle". Recent sessions are those whose transcript (~/.claude/projects/<cwd slug>/<sessionId>.jsonl)
changed in the last RECENT_SECS; a transcript with no registry file is listed only when it is an interactive (`cli`)
run, since headless agent runs (`sdk-cli`, about 1,200 a day) would bury the terminals. A cwd under
.claude/worktrees/scrum-<id>-... or scrum/jobs/<id>-... is labelled `scrum job <id>`.

Only user and assistant text blocks are ever returned: tool results never are. From the first call to a tool whose
name holds scrum_messages, gmail, instagram or imessage, the rest of the session is left out and replaced by
LEFT_OUT, and a Message Helper session (a cwd under messageManager or imessageHelper) shows nothing but LEFT_OUT.
A message he typed while a chat was busy (a `queued_command` attachment of origin `human`) counts as his; one the voice
chat sent (session_send.py, its first line starting VOICE_HEAD) is labelled "voice chat"; messages from other sessions,
subagents and task notices, and compaction summaries (`isCompactSummary`), are left out.
Every text shown goes through notes.redact, and the connector's own address (connector_url(), the secret, the
tailnet name) becomes [redacted].

The shop Mac runs this same file over shop.run: `python3 sessions.py --json list|read|search`, the session id or
query on stdin, printing the raw entries as JSON; the main Mac labels, redacts and formats them. A shop that does not
answer (any nonzero exit) adds SHOP_DOWN to the reply, never a tool error. Nothing here writes a file, types into,
answers or stops a session: session_send.py, beside it, does the sending. Stdlib only; errors are mcp_bridge.ToolError.
"""
import calendar, concurrent.futures, datetime, json, os, re, subprocess, sys, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mcp_bridge  # noqa: E402
from mcp_bridge import ToolError  # noqa: E402

CONFIG_DIRS = (".claude", ".claude-owa")  # the main and owa accounts each keep their own sessions and transcripts
RECENT_SECS = 24 * 3600
STATES = {"waiting": "waiting on you", "busy": "working", "running": "working"}
JOB_RE = re.compile(r"/\.claude/worktrees/scrum-(\d+)-|/scrum/jobs/(\d+)-")
CUSTOMER_TOOL = re.compile(r"scrum_messages|gmail|instagram|imessage", re.I)
HELPER_DIRS = {"messagemanager", "imessagehelper"}  # Message Helper's repos, by folder name on either Mac
LEFT_OUT = "[customer messages left out]"
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
NOISE = ("<command-", "<local-command", "<system-reminder", "<bash-", "<task-notification", "[Request interrupted")
SESSION_RE = re.compile(r"[0-9a-f-]{6,64}")
HEAD_LINES = 200  # transcript lines read to find its cwd and entrypoint
TITLE_MAX = 80
SAY_MAX = 400  # characters of one account line
PART = 12_000  # characters of messages in one sessions_read reply
SEARCH_MAX = 10
LIST_MAX = 40
SHOP_TIMEOUT = 45
SHOP_DOWN = "shop Mac asleep or unreachable"
SHOP_CMD = ('f="$HOME/.claude/skills/trevskills-scrum/sessions.py"; '
            '[ -f "$f" ] || { echo "its checkout has no sessions.py" >&2; exit 3; }; python3 "$f" --json ')
PACIFIC = "America/Los_Angeles"
VOICE_HEAD = "From Trevor's voice chat, "  # how the first line session_send.py puts on a message starts
PEER_RE = re.compile(r"<cross-session-message[^>]*>\n(.*)\n</cross-session-message>", re.S)
WHO = {"user": "Trevor", "voice": "Trevor (voice chat)", "assistant": "Claude"}
HIS = ("user", "voice")
REPLY_MAX = 1500  # characters of the newest reply that opens sessions_read
HIS_NEWEST = 3  # his newest messages shown under it, SAY_MAX characters each


def now():
    return time.time()


def home():
    return Path.home()


def shown(path):
    s, h = str(path), str(home())
    return "~/" + s[len(h) + 1:] if s.startswith(h + os.sep) else s


def slug(cwd):
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def job_of(cwd):
    m = JOB_RE.search(cwd or "")
    return (m[1] or m[2]) if m else None


def is_helper(cwd):
    return any(part.lower() in HELPER_DIRS for part in Path(cwd or "/").parts)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def registry():
    """[(config dir, registry dict)] for each ~/<config>/sessions/<pid>.json that parses with a sessionId."""
    out = []
    for cfg in CONFIG_DIRS:
        for f in sorted((home() / cfg / "sessions").glob("*.json")):
            s = read_json(f)
            if isinstance(s, dict) and isinstance(s.get("sessionId"), str) and isinstance(s.get("pid"), int):
                out.append((home() / cfg, s))
    return out


def ps_starts(pids):
    """{pid: start time as ps prints it} for the pids that are alive."""
    if not pids:
        return {}
    try:
        r = subprocess.run(["ps", "-o", "pid=,lstart=", "-p", ",".join(str(p) for p in sorted(pids))],
                           capture_output=True, text=True, timeout=10, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        pid, _, start = line.strip().partition(" ")
        if pid.isdigit():
            out[int(pid)] = " ".join(start.split())
    return out


def start_secs(text, utc):
    """Every epoch second a `Mon Dec 21 21:25:32 2026` start can mean, read as UTC or as this Mac's time (two in the
    hour a fall-back clock repeats, none in the hour a spring-forward clock skips); empty when unreadable."""
    try:
        t = time.strptime(" ".join(text.split()), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return set()
    if utc:
        return {calendar.timegm(t)}
    out = set()
    for dst in (0, 1):
        secs = time.mktime(time.struct_time(t[:8] + (dst,)))
        if time.localtime(secs)[:6] == t[:6]:
            out.add(secs)
    return out


def is_live(s, starts):
    """True when the registry entry's pid runs and is the same process: ps's start (this Mac's time) matches its
    procStart, which Claude Code writes in UTC (read as local time too), when it has one."""
    if s["pid"] not in starts:
        return False
    proc = s.get("procStart")
    if not isinstance(proc, str):
        return True
    ran = start_secs(starts[s["pid"]], utc=False)
    return bool(ran & (start_secs(proc, utc=True) | start_secs(proc, utc=False)))


def transcript(cfg, cwd, sid):
    p = cfg / "projects" / slug(cwd or "") / f"{sid}.jsonl"
    if p.is_file():
        return p
    return next((q for q in (cfg / "projects").glob(f"*/{sid}.jsonl") if q.is_file()), None)


def mtime(p):
    try:
        return p.stat().st_mtime
    except (OSError, AttributeError):
        return None


def voice_words(text):
    """His words in a message the voice chat sent to a session, without its first line; None for any other text."""
    m = PEER_RE.search(text)
    if not m or not m[1].startswith(VOICE_HEAD):
        return None
    return m[1].partition("\n")[2].replace("<\\/cross-session-message", "</cross-session-message")


def as_shown(o):
    """The record as `records` yields it, or None for one that is neither his nor Claude's: a meta, sidechain or
    compaction record, or a message from another session, a subagent or a task. A voice chat message comes back as type
    `voice`, one he typed while the chat was busy as type `user`."""
    if o.get("isSidechain") or o.get("isCompactSummary"):
        return None
    if o.get("type") == "attachment":
        a = o.get("attachment")
        if not isinstance(a, dict) or a.get("type") != "queued_command":
            return None
        o = {"type": "user", "timestamp": o.get("timestamp"), "message": {"content": a.get("prompt")},
             "origin": a.get("origin") or {"kind": "unknown"}}
    if o.get("type") not in ("user", "assistant"):
        return None
    origin = o["origin"] if isinstance(o.get("origin"), dict) else {}
    if o["type"] == "user" and origin.get("kind") == "peer":
        words = voice_words("\n".join(b["text"] for b in blocks(o) if isinstance(b.get("text"), str)))
        return None if words is None else {"type": "voice", "timestamp": o.get("timestamp"), "message": {"content": words}}
    if o.get("isMeta") or (o["type"] == "user" and origin.get("kind") not in (None, "human")):
        return None
    return o


def records(path):
    """Each record of a transcript that holds his words or Claude's, in order, as `as_shown` gives it."""
    try:
        f = path.open("rb")
    except OSError:
        return
    with f:
        for line in f:
            if b'"user"' not in line and b'"assistant"' not in line and b'"queued_command"' not in line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict) and (o := as_shown(o)):
                yield o


def head_info(path):
    """(cwd, entrypoint) from the first transcript lines that carry them."""
    try:
        f = path.open("rb")
    except OSError:
        return None, None
    with f:
        for i, line in enumerate(f):
            if i >= HEAD_LINES:
                break
            if b'"entrypoint"' not in line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("entrypoint"):
                return o.get("cwd"), o.get("entrypoint")
    return None, None


def blocks(o):
    """A record's content as a list of blocks (a plain string is one text block)."""
    content = o["message"].get("content") if isinstance(o.get("message"), dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def messages(path, cwd, first_ask=False):
    """(messages, changed files): [{role, text, at}] of his (user, or voice) and Claude's text only, cut at the first customer-message
    tool call (LEFT_OUT stands in for the rest), and the files its Edit or Write calls named before that. With
    `first_ask`, it stops after the first user message."""
    if is_helper(cwd):
        return [{"role": "note", "text": LEFT_OUT, "at": None}], []
    out, changed = [], []
    for o in records(path):
        texts, cut = [], False
        for b in blocks(o):
            if b.get("type") == "text" and isinstance(b.get("text"), str):
                texts.append(b["text"])
            elif b.get("type") == "tool_use":
                name = str(b.get("name") or "")
                if CUSTOMER_TOOL.search(name):
                    cut = True
                    break
                fp = b["input"].get("file_path") if isinstance(b.get("input"), dict) else None
                if name in EDIT_TOOLS and isinstance(fp, str) and fp not in changed:
                    changed.append(fp)
        text = "\n".join(texts).strip()
        if text and not (o["type"] == "user" and text.startswith(NOISE)):
            out.append({"role": o["type"], "text": text, "at": o.get("timestamp")})
            if first_ask and o["type"] == "user":
                break
        if cut:
            out.append({"role": "note", "text": LEFT_OUT, "at": None})
            break
    return out, changed


def first_ask(path, cwd):
    asks = [m["text"] for m in messages(path, cwd, first_ask=True)[0] if m["role"] == "user"]
    return asks[0] if asks else None


def entry(cfg, sid, cwd, path, last, state, name=None):
    title = name if isinstance(name, str) and name.strip() else None
    if is_helper(cwd):
        title = "Message Helper session"
    elif not title and path:
        title = first_ask(path, cwd)
    return {"mac": "main", "id": sid, "cwd": cwd or "", "project": shown(cwd or ""), "title": title or "(no ask yet)",
            "last": last, "state": state, "job": job_of(cwd), "path": str(path) if path else None, "config": str(cfg)}


def local_entries():
    """Every open session, then every other session whose transcript changed in the last RECENT_SECS, newest first."""
    t, reg, seen = now(), registry(), {}
    starts = ps_starts({s["pid"] for _, s in reg})
    for cfg, s in reg:
        sid, cwd = s["sessionId"], s.get("cwd") if isinstance(s.get("cwd"), str) else ""
        live = is_live(s, starts)
        path = transcript(cfg, cwd, sid)
        times = [x for x in (mtime(path), (s.get("updatedAt") or 0) / 1000 if live and isinstance(s.get("updatedAt"), (int, float)) else None) if x]
        last = max(times) if times else None
        if not live and (last is None or t - last > RECENT_SECS):
            continue
        state = STATES.get(s.get("status"), "idle") if live else "idle"
        if sid not in seen or seen[sid]["state"] == "idle":
            seen[sid] = entry(cfg, sid, cwd, path, last, state, s.get("name"))
    for cfg in CONFIG_DIRS:
        for p in (home() / cfg / "projects").glob("*/*.jsonl"):
            last = mtime(p)
            if p.stem in seen or last is None or t - last > RECENT_SECS:
                continue
            cwd, ep = head_info(p)
            if ep != "cli":
                continue
            seen[p.stem] = entry(home() / cfg, p.stem, cwd or "", p, last, "idle")
    return sorted(seen.values(), key=lambda e: -(e["last"] or 0))


def find_local(session):
    """The local entry for a session id, or a unique prefix of one; None when this Mac has none."""
    entries = local_entries()
    for e in entries:
        if e["id"] == session:
            return e
    for cfg in CONFIG_DIRS:
        for p in (home() / cfg / "projects").glob(f"*/{session}.jsonl"):
            cwd, _ = head_info(p)
            return entry(home() / cfg, session, cwd or "", p, mtime(p), "idle")
    hits = [e for e in entries if e["id"].startswith(session)]
    if len(hits) > 1:
        raise ToolError(f"{session} matches {len(hits)} sessions; give more of the id")
    return hits[0] if hits else None


def check_session(session):
    if not isinstance(session, str) or not SESSION_RE.fullmatch(session.strip().lower()):
        raise ToolError("session takes a session id (or its first 6+ characters) that sessions_list showed")
    return session.strip().lower()


def read_raw(session):
    """{"entry", "messages", "changed"} for one local session, or None."""
    e = find_local(session)
    if not e:
        return None
    msgs, changed = messages(Path(e["path"]), e["cwd"]) if e["path"] else ([], [])
    return {"entry": e, "messages": msgs, "changed": changed}


def search_raw(query):
    """[{"entry", "line"}]: for each recent local session (newest first) whose user or assistant text has a message
    matching `query`, its newest such message's line with the most query words; at most SEARCH_MAX."""
    q = mcp_bridge.words(query)
    hits = []
    for e in local_entries():
        if len(hits) >= SEARCH_MAX or is_helper(e["cwd"]) or not e["path"]:
            continue
        msgs, _ = messages(Path(e["path"]), e["cwd"])
        for m in reversed(msgs):
            if m["role"] != "note" and mcp_bridge.matches(query, m["text"]):
                lines = [ln.strip() for ln in m["text"].splitlines() if ln.strip()]
                hits.append({"entry": e, "line": max(lines, key=lambda ln: len(q & mcp_bridge.words(ln)))})
                break
    return hits


# ---- the main Mac's side: the shop call, redaction and the replies ----

def shop_call(verb, arg=""):
    """(parsed JSON, None) from the shop Mac's copy of this file, or (None, why) when it did not answer."""
    import shop  # beside this file
    r = shop.run(SHOP_CMD + verb, SHOP_TIMEOUT, input=arg)
    if r.returncode != 0:
        why = (r.stderr or "").strip().splitlines()
        return None, SHOP_DOWN + (f" ({why[-1][:120]})" if r.returncode == 3 and why else "")
    try:
        return json.loads(r.stdout or "null"), None
    except ValueError:
        return None, SHOP_DOWN + " (its reply was not JSON)"


def both(local_fn, verb, arg=""):
    """(local result, shop result, shop down line or None), the shop asked in parallel with the local read."""
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        fut = pool.submit(shop_call, verb, arg)
        mine = local_fn()
        theirs, down = fut.result()
    return mine, theirs, down


def address_parts():
    """The connector's own address pieces that never leave in a reply, longest first."""
    parts = []
    sp = mcp_bridge.secret_path()
    secret = sp.read_text().strip() if sp.is_file() else ""
    if secret:
        parts += [mcp_bridge.connector_url(), secret]
    host = mcp_bridge.tailnet_name() or ""
    if host:
        parts += [host, host.partition(".")[2] if host.count(".") >= 2 else ""]
    return sorted({p for p in parts if p and len(p) >= 6}, key=len, reverse=True)


def scrubber():
    redact, parts = mcp_bridge.notes_mod().redact, address_parts()

    def scrub(text):
        text = str(text or "")
        for p in parts:
            text = text.replace(p, "[redacted]")
        return redact(text)
    return scrub


def when(t):
    if not t:
        return "unknown"
    from zoneinfo import ZoneInfo
    d = datetime.datetime.fromtimestamp(t, ZoneInfo(PACIFIC))
    return f"{d:%a %b} {d.day}, {d:%I:%M %p}".replace(", 0", ", ")


def iso_time(at):
    try:
        return datetime.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def short(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def label(e, scrub):
    bits = [e["mac"], scrub(e["project"]), short(scrub(e["title"]), TITLE_MAX), e["state"], f"last active {when(e['last'])}"]
    if e.get("job"):
        bits.append(f"scrum job {e['job']}")
    return " | ".join(bits) + f" | session {e['id']}"


def from_shop(items):
    """The shop's entries (or hits), marked as the shop Mac's."""
    out = []
    for it in items if isinstance(items, list) else []:
        e = it.get("entry", it) if isinstance(it, dict) else None
        if isinstance(e, dict) and isinstance(e.get("id"), str):
            e.update(mac="shop", job=job_of(e.get("cwd")))
            out.append(it)
    return out


def list_sessions(shop_ok=True):
    """sessions_list's reply: one line per open or recent session on the main and shop Macs, newest first."""
    scrub = scrubber()
    mine, theirs, down = both(local_entries, "list") if shop_ok else (local_entries(), [], None)
    entries = sorted(mine + from_shop(theirs), key=lambda e: -(e.get("last") or 0))
    lines = [label(e, scrub) for e in entries[:LIST_MAX]]
    if len(entries) > LIST_MAX:
        lines.append(f"{len(entries) - LIST_MAX} older sessions not shown")
    if not entries:
        lines.append("No Claude session is open or was active in the last 24 hours.")
    if down:
        lines.append(down)
    return "\n".join(lines)


def cut(text, n):
    """`text` with its line breaks, at most n characters."""
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def newest(msgs, scrub):
    """What opens sessions_read: Claude's newest reply, then his newest messages, newest first."""
    said = next((m for m in reversed(msgs) if m["role"] == "assistant"), None)
    out = [f"Newest reply [{when(iso_time(said.get('at')))}]: {cut(scrub(said['text']), REPLY_MAX)}" if said
           else "Newest reply: none yet"]
    if msgs and msgs[-1]["role"] == "note":
        out.append(LEFT_OUT)
    his = [m for m in reversed(msgs) if m["role"] in HIS][:HIS_NEWEST]
    out.append("His newest messages, newest first:" if his else "His newest messages: none")
    out += [f"[{when(iso_time(m.get('at')))}] {WHO[m['role']]}: {cut(scrub(m['text']), SAY_MAX)}" for m in his]
    return "\n".join(out)


def account(raw, scrub):
    e, msgs, changed = raw["entry"], raw["messages"], raw["changed"]
    asks = [i for i, m in enumerate(msgs) if m["role"] in HIS]
    said = [i for i, m in enumerate(msgs) if m["role"] == "assistant"]
    out = []
    if asks:
        out.append("Asked: " + short(scrub(msgs[asks[0]]["text"]), SAY_MAX))
        if asks[-1] != asks[0]:
            out.append("Latest ask: " + short(scrub(msgs[asks[-1]]["text"]), SAY_MAX))
    else:
        out.append("Asked: nothing shown")
    found = [i for i in said if i > (asks[-1] if asks else -1)][:-1]
    out.append("Found: " + (short(scrub(" ".join(msgs[i]["text"] for i in found)), SAY_MAX) if found else "nothing more than its last word below"))
    out.append("Changed: " + (", ".join(scrub(Path(f).name) for f in changed[:10]) + (f" and {len(changed) - 10} more" if len(changed) > 10 else "")
                              if changed else "no files"))
    stands = f"Stands: {e['state']}, last active {when(e['last'])}"
    if said:
        stands += ". Last said: " + short(scrub(msgs[said[-1]]["text"]), SAY_MAX)
    if msgs and msgs[-1]["role"] == "note":
        stands += f". {LEFT_OUT}"
    out.append(stands)
    return "\n".join(out)


def read_session(session, part=1):
    """sessions_read's reply: in part 1 the newest reply and his newest messages, then the account and the latest
    messages; a long session's messages come in parts of PART characters, part 1 the newest."""
    session = check_session(session)
    if isinstance(part, bool) or not isinstance(part, int):
        raise ToolError("part is a whole number from 1")
    scrub = scrubber()
    raw, down = read_raw(session), None
    if raw is None:
        got, down = shop_call("read", session)
        if isinstance(got, dict) and isinstance(got.get("entry"), dict):
            from_shop([got])
            raw = got
    if raw is None:
        raise ToolError(f"no session {session} on the main Mac" + (f"; {down}, so it was not checked" if down else " or the shop Mac"))
    lines = []
    for m in raw["messages"]:
        who = WHO.get(m["role"])
        lines.append(scrub(m["text"]) if not who else f"[{when(iso_time(m.get('at')))}] {who}: {scrub(m['text'])}")
    body = "\n\n".join(lines) or "(no messages yet)"
    chunks = [body[max(0, i - PART):i] for i in range(len(body), 0, -PART)] or [body]
    total = len(chunks)
    if not 1 <= part <= total:
        raise ToolError(f"part is 1 to {total} for session {session}")
    more = f"; call sessions_read with part {part + 1} for earlier messages" if part < total else ""
    head = f"[{label(raw['entry'], scrub)}: part {part} of {total}{more}]"
    lead = newest(raw["messages"], scrub) + "\n\n" if part == 1 else ""
    return f"{head}\n{lead}{account(raw, scrub)}\n\nLatest messages:\n{chunks[part - 1]}"


def search(query):
    """sessions_search's reply: at most SEARCH_MAX sessions from the last day whose text matches `query`."""
    if not isinstance(query, str) or not query.strip():
        raise ToolError("query is required")
    if not mcp_bridge.words(query):
        raise ToolError("query needs at least one real word")
    scrub = scrubber()
    mine, theirs, down = both(lambda: search_raw(query), "search", query)
    hits = sorted(mine + from_shop(theirs), key=lambda h: -(h["entry"].get("last") or 0))[:SEARCH_MAX]
    lines = [f"{label(h['entry'], scrub)}\n  {short(scrub(h['line']), SAY_MAX)}" for h in hits]
    if not hits:
        lines.append("No open or recent session mentions that.")
    if down:
        lines.append(down)
    return "\n".join(lines)


def main(argv):
    """`--json list|read|search`, the session id or query on stdin: this Mac's raw entries as JSON (the shop side)."""
    if len(argv) != 2 or argv[0] != "--json" or argv[1] not in ("list", "read", "search"):
        raise SystemExit("usage: sessions.py --json list|read|search  (session id or query on stdin)")
    arg = sys.stdin.read().strip() if argv[1] != "list" else ""
    try:
        out = local_entries() if argv[1] == "list" else read_raw(check_session(arg)) if argv[1] == "read" else search_raw(arg)
    except ToolError as e:
        raise SystemExit(str(e))
    print(json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
