#!/usr/bin/env python3
"""MCP connector for the Trevskills Scrum dashboard, so a Claude chat (phone, voice, web) can read the board, answer
a stopped job's question, approve or rework it, and add or start backlog items.

  python3 ~/.claude/skills/trevskills-scrum/mcp_bridge.py               → serve on 127.0.0.1:8766
  python3 ~/.claude/skills/trevskills-scrum/mcp_bridge.py --print-url   → print the connector URL and exit
  python3 ~/.claude/skills/trevskills-scrum/mcp_bridge.py --launchagent → install a LaunchAgent that keeps it running
  tailscale funnel --bg --https=8443 --set-path=/mcp http://127.0.0.1:8766/mcp → expose only /mcp (not :8765)
  tailscale funnel --https=8443 --set-path=/mcp off                     → turn it off (never `funnel --https=8443 off`:
                                                                           8443 "/" is OWA Vectorize, vc-trace, 127.0.0.1:8787)

It speaks MCP Streamable HTTP (JSON responses, no SSE) and forwards every tool call to serve.py on localhost:8765
through the same JSON API the dashboard buttons use, with a localhost Host header and no Origin, so serve.py's own
checks and refusals still apply. It holds no board logic of its own.

Claude's connectors call in from Anthropic's servers, which cannot reach the tailnet, and claude.ai only connects on
port 443, which on this Mac is the dashboard (tailnet only). So a Vercel project, scrum-phone
(https://scrum-phone.vercel.app, source ~/Developer/home/claude/scripts/scrum-phone), forwards /mcp/<secret> to this
Mac's :8443/mcp, and ~/.claude/trevskills-scrum/mcp-public-url (one line, that address) makes --print-url use it;
without the file --print-url prints the tailnet address. This one path is the only part of the scrum on the public
internet. Every request must carry the secret, either as the last path segment
(/mcp/<secret>, the form a claude.ai custom connector URL can hold) or as `Authorization: Bearer <secret>`. The
secret is 32 random bytes in ~/.claude/trevskills-scrum/mcp-secret (0600), made on first run; delete the file and
restart to rotate it. A wrong secret gets a bare 404. A browser Origin other than claude.ai/claude.com gets a 403.
scrum_map note "phone rules" returns phone-chat-rules.md beside this file, the one rule set a phone or voice chat
follows; it ends with the press cheat sheet (cheat_sheet: the on-press sections and the LSA and HSA lines of the
trevskills-screenprint skill's onboarding.md and notes/, read at each call, SCRUM_CHEAT_SHEET overrides the path) and the
whole "Open orders" block of open_order.orders_digest_text, read from a cache file. The
initialize instructions (opening_text) start with that file's 27 numbered rules, a line pointing at the note, and the open
part of the left off note, all within OPENING_KEEP characters, since claude.ai cuts them near character 4,000; then the
know-this part (KNOW_THIS), the "Waiting on you" line, the tool hints, the actions, the press cheat sheet and the whole
"Open orders" block.
handoff reads or edits one line of the left off note, the memory note voice-chat-handoff (notes.handoff; a missing note is
made with empty sections), and mistake appends one line to phone-mistakes.log beside projects.json, never a job.
scrum_map returns ~/.claude/scrum-map.md (or SCRUM_MAP), the one-page map of projects, folders and lanes, so a chat
knows which repo or folder Trevor means before it hands work off. With a note name it instead returns that note of the
linked map of his whole Claude setup (claude_map.py), built fresh from the files and writing nothing; a chat starts at
note "index" and follows its [[links]] by name. A name holding a path is refused before anything is read.
scrum_find searches every project's jobs and backlog for a phrase, and scrum_add looks at open work first (job titles, job feature.md text, backlog) and files nothing
when it matches, unless force is true, so the same work is not done twice. The chat never passes a lane: scrum_add picks
the Lilguy lane (`Lane: task. <text>`, urgency now, lanes/task.md) for a one-off task, else the normal pipeline.
The exception is a direct ask, one a command in direct-tasks.json answers, with urgency left out or now (and no
for_later, replaces or approved_by_trevor): it is posted now with no lane or kind lead and no open work check, so
serve.py runs the command; only the same whole ask, filed or timed out in the last 10 minutes, is held.
closed_chats lists the closed chats left for Trevor and the dismissed ones (read only), and closed_chat_restore brings
one dismissed chat back.
notes_search and notes_read find and read the local notes (notes.py: the home memory folder, the home repo's Claude
files, the scrum map, each linked skill, the repos' .claude folders and each project's CLAUDE.md, AGENTS.md, README.md,
.claude, docs, skills and agents) and, read-only, any text file under ~/Developer, which notes_list lists by folder:
secrets, keys, logins, dumps, exports, .git, build and package folders, binaries and files over 512 KB are never
shown, and secret values come back as [redacted]. main() starts notes_index.py, which keeps an index of those files in
memory, so a notes_search takes no walk of ~/Developer; memory_save adds a short fact to a memory note in the home memory
folder; take_note queues one note he teaches, in his words (note_queue.py), and serve.py's note_tick files the queued
notes together in one headless session, so a note makes no job of its own. The rule for what lives where (structure
map note "what lives where"): the local files are the source of truth, a short fact or preference is a memory note, repo, skill and shop knowledge goes through a knowledge save job
(scrum_add), never a hand edit, and no password or key is saved anywhere; claude.ai memory holds only pointers.
sessions_list, sessions_read and sessions_search (sessions.py, imported on first use) list, read and search the Claude
Code sessions open in Trevor's terminals, or active in the last 24 hours, on this Mac and the shop Mac (the same file
over shop.run; an unreachable shop Mac is a line in the reply, never a tool error), so a chat sees an agent already on
a problem before it files a second job. Only user and assistant text comes back, redacted, with the connector's own
address as [redacted]; tool results and customer messages never do. They never type into, answer or stop a session.
sessions_send and sessions_watch (session_send.py, imported on first use) put his words in one open terminal chat's own
inbox, as a message from another session that can approve nothing, and text him when that chat finishes or stops to
ask; main() starts the thread that watches (watch_loop). "Delivered" is said only when the chat's transcript shows it.
message_draft and message_send are how a chat messages anyone but Trevor, with no scrum job: message_draft has
message_helper (messageManager, uv run) write the draft and returns its exact words, redrafting with every fact given so
far and retiring the old draft; message_send runs message_helper send with that text, only for words this connector
showed and a his_yes (his reply after he heard them; "just send it" still gets them read first). The facts and the words shown are kept in message-drafts.json beside
projects.json. scrum_add's approved_by_trevor is {draft_id, person, channel, message}, a draft he said yes to.
Job 3599: message_send with send_at (Pacific) sends nothing now: past the same gates, send_queue.py (uv run in
messageManager) adds a draft_id 0 row to messageManager's scheduled_sends queue, which its daemon sends, and marks the
draft sent with scheduled: <id>; only a text can be scheduled. message_scheduled lists the pending rows, message_move
and message_cancel change one still pending, and message_cancel with draft_id drops an unsent draft. A connector draft
unsent over a day (stale_drafts) is listed by scrum_drafts and named in one line of the whole left off read and the
opening text.
Job 3475: message_send, send_me_text, sessions_send, scrum_answer and scrum_job_action (RECEIPT_CALLS) each write a
receipt to call-receipts.json beside projects.json before they do anything (with_receipt: ids, hashes and state only,
newest RECEIPTS_KEPT) and close it as done, not
done or unknown (MaybeDone: lost after it was handed on). With no receipt written nothing runs. The same call while the
first still runs, and a draft already sent, are refused; call_status reads the receipts, so a lost reply (a Bad Gateway)
is never followed by a second send. main() also installs connector_watch.py's LaunchAgent (install_watch), which
restarts this bridge or serve.py when one stops answering and texts Trevor once when an outage passes 3 minutes.
Job 3158: every act reply carries `say` (act_say), the one true sentence a voice chat may say, ending with the Pacific
time. Printing mode (a running Timers line in the left off note, or handoff's printing flag in phone-printing.json
beside projects.json) parks a send_me_text to do and a gmail draft or send to Trevor himself in the note's "Parked
while printing" section; the handoff call that stops the last running timer, or clears the flag, texts them once
(flush_parked). scrum_add's customer_waiting files the work urgent and raises the item or job already open.
contacts_search fuzzy-searches Contacts read-only through messageManager's contacts_search module (uv run, in
~/Developer/repos/python/messageManager) and returns its JSON; it never edits Contacts.
scrum_messages answers 1 to 7 days from a ready list (job 3566): messages_refresh_loop, a thread main() starts, runs
messages_feed.py in messageManager MESSAGES_REFRESH_SECONDS after the last pass ended, and each pass adds what is new
to messages-list.json beside projects.json (0600; it holds message text, so nothing of it is ever logged). The reply's
as_of is when that list was read; fresh runs a pass first. 8 to 30 days run recent_activity live and save nothing.
messages_check.py times one call through the public address.
photos_search and photos_view let a chat look at Trevor's iPhone photos, read-only, through phone_photos.py (uv run,
with pymobiledevice3 and pillow): the iPhone over USB when it is plugged into this Mac, else this Mac's Photos library.
photos_search returns at most 20 photos by date, place, words or a point, never hidden or deleted ones; photos_view
returns one as a text block and a JPEG image block. Each call gets its own temp folder, removed afterwards, and
PHOTOS_SECONDS to answer.
empty_trash permanently deletes what is in this Mac's Trash and iCloud Drive Trash when Trevor asks: it runs the mac
cleanup skill's `empty-trash --apply` itself (TRASH_SCRIPT), with no job, Claude launch or dashboard call, so it works
under the scrum launch floor, and leaves external drives' Trash alone. It removes nothing any other way. A second call while
one run is alive is refused (a flock on empty-trash.lock beside projects.json, which the script holds too).
send_me_text sends an iMessage from this Mac's Messages app to the one number or Apple ID in
~/.claude/trevskills-scrum/notify-to (or SCRUM_NOTIFY_TO). It only ever texts that one recipient, and the message
goes to osascript as an argument, never pasted into the script.
sonos_rooms, sonos_play, sonos_shuffle, sonos_pause, sonos_resume, sonos_next and sonos_volume run Trevor's S1 Sonos
speakers through SoCo (sonos.py, imported only when one is called; without SoCo they return a tool error saying how to
install it). sonos_play also takes a Spotify playlist link; it and sonos_resume succeed only when sound is really
playing. spotify_devices, spotify_play (search text, a Spotify URI or link;
a named Spotify playlist plays with spotify_play, kind playlist, his own playlists first), spotify_shuffle,
spotify_transfer, spotify_pause, spotify_resume, spotify_next, spotify_previous, spotify_volume, spotify_now_playing and
spotify_save_current run Trevor's Spotify
Premium through the Web API (spotify.py, imported only when one is called; without its env file and one-time login they
return a tool error naming the setup step), on any Spotify Connect device such as the Sonos speakers.
print_ink_label prints One With Arts' ink label for a saved ink or tub through ink_label.py (imported only when it is
called): the app's own label code renders it in headless Chromium from prod rows read read-only, and it goes only to
POLONO_PL60 (upstairs, this Mac) or Knaon_Printer_1 (downstairs, over ssh shopmac), 1 to 5 copies.
open_order puts a One With Arts order (an order number, or a customer name matched against open orders read
read-only from prod) on the screen of a Mac in open_order.MACS through open_order.py (imported only when it is
called): one shell on that Mac (ssh, or this Mac for main) wakes the display, brings an open tab of the order to the
front or opens the staff dashboard link through open-link, and reads the front tab back before it says opened.
owa_orders lists One With Arts' live orders under the dashboard's column titles, all five or the one named, through
open_order.orders_by_column: read from prod read-only, no older than open_order.DIGEST_REFRESH unless another read is
running, with no price or contact detail.
owa_top_customers, owa_schema and owa_query read One With Arts' prod database through owa_read.py (imported only
when one is called): the top customers or businesses, the columns a query may read, and one checked SELECT run
read-only as the claude_read role, which owa_read.py --setup makes and which no secret column is granted to.
owa_customer (customers by name or company), owa_order_detail (one order by number) and owa_recent_quotes (the newest
orders, quotes included) are fixed SELECTs in owa_read.py that run through owa_query's own checked read.
owa_order_discount sets a discount or credit on one One With Arts order through the app's POST
/api/orders/agent/discount with AGENT_API_TOKEN from the checkout's .env.prod: without confirm it only previews; with
confirm (the previewed totals, after Trevor's spoken yes) it saves, and a 409 previews the changed numbers again.
save_defect_photo saves the photo of a defective garment that Trevor texted to himself, under its order, garment,
color, size and defect (one he says is fine is kept apart), through defect_photo.py (imported only when it is called); it takes no file path from a chat.
scrum_drafts lists the Message Helper drafts that wait for Trevor's OK (drafts.py reads the messageManager board on
this Mac, not serve.py), then this connector's stale drafts; while a board draft waits, every other successful reply carries one extra content item naming it.
botwork_needs lists each botwork Mac's Needs you jobs (project, title, the ask, how long it has waited) through
botwork_needs.py (imported only when it is called): one read-only ssh call per Mac over its jobs folder; a Mac
that is asleep is said so and never hides the others. It answers nothing and changes nothing there.
The Claude app sees only the three fixed tools of FIXED_TOOLS (read, act, decide; each takes action and params), so a
change to TOOLS never asks Trevor to allow them again; the actions and their inputs come from the read action
"actions" and the initialize instructions.
scrum_status shows the dashboard's top bar: each Mac's load and cool-down, the gates holding new work, usage and the
running jobs with the Mac each is on (it reads pulse.log and shop-room.json directly, the rest over the dashboard API).
scrum/inflight (a JSON-RPC method behind the same secret gate, not a tool) answers {"inflight": n}, the tools/call
requests running now; bridge_restart.py waits on it before it restarts this LaunchAgent after a merge changes this file.
Every call_tool call appends one JSON line (t, tool, action, outcome, ms, chars, and project and job when known; never
any text) to mcp-actions.log beside projects.json ($SCRUM_MCP_ACTIONS_LOG moves it); past ACTIONS_LOG_MAX bytes the
file moves to mcp-actions.log.1. board.write_phone reads it for the digest's phone.md.
Stdlib only. SCRUM_MCP_SECRET_FILE and SCRUM_DASHBOARD_URL override the secret path and the dashboard URL (tests).
"""
import argparse, concurrent.futures, contextlib, fcntl, hashlib, hmac, http.client, json, os, plistlib, re, secrets, shutil, signal, socket, subprocess, sys, tempfile, threading, time, traceback, urllib.error, urllib.request  # noqa: E401
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.modules.setdefault("mcp_bridge", sys.modules[__name__])  # run as a script, notes.py and claude_map.py share its ToolError
PORT = 8766
FUNNEL_PORT = 8443
PROTOCOL = "2025-06-18"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_BODY = 1 << 20
ALLOWED_ORIGINS = {"claude.ai", "claude.com", "www.claude.ai", "www.claude.com"}
LABEL = "com.trevskills.scrum-mcp"
ACTIONS = ("approve", "rework", "resume", "pause", "abort")


def secret_path() -> Path:
    return Path(os.environ.get("SCRUM_MCP_SECRET_FILE") or Path.home() / ".claude" / "trevskills-scrum" / "mcp-secret")


def load_secret() -> str:
    """The connector secret, made (0600, never overwritten) on first call."""
    p = secret_path()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32) + "\n")
        except FileExistsError:
            pass
    s = p.read_text().strip()
    if len(s) < 32:
        raise SystemExit(f"{p} holds a secret under 32 characters; delete it and run again")
    return s


def dashboard() -> str:
    return (os.environ.get("SCRUM_DASHBOARD_URL") or "http://127.0.0.1:8765").rstrip("/")


DIRECT_ADD_WAIT = 120  # s: a Now add waits this long for a slow direct run (task_size.SLOW_TIMEOUT_MAX is 90)


DASH_WAIT = 30  # s for one serve.py call that names no timeout of its own


def call_dashboard(method, path, body=None, timeout=None, check="check the backlog or the board"):
    """(status, parsed JSON or text) from serve.py. Host is localhost and there is no Origin, as serve.py requires.
    A POST lost after it connected is a MaybeDone naming check, what to do before trying again (job 3475)."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(dashboard() + path, data=data, method=method,
                                 headers={"Host": "localhost:8765", "Content-Type": "application/json"})
    try:
        try:
            with urllib.request.urlopen(req, timeout=timeout or DASH_WAIT) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
    except (OSError, http.client.HTTPException) as e:  # URLError is an OSError; a reply cut off mid-body is not
        never_arrived = isinstance(getattr(e, "reason", e), (ConnectionRefusedError, socket.gaierror))
        if method == "POST" and not never_arrived:
            raise MaybeDone(f"the scrum dashboard didn't finish answering ({e.__class__.__name__}); "
                            f"{MAY_BE_DONE}: {check} before trying again")
        raise ToolError(f"the scrum dashboard isn't answering on {dashboard()} ({e.__class__.__name__}); "
                        "is serve.py running on the Mac?")
    try:
        return status, json.loads(raw or b"null")
    except ValueError:
        return status, raw.decode(errors="replace")


class ToolError(Exception):
    status = None  # serve.py's HTTP code, set by post()


class MaybeDone(ToolError):
    """A call that failed after it was handed on, so it may have been done: its receipt reads unknown (job 3475)."""


MAY_BE_DONE = "it may have been done"


class Told(str):
    """A reply carrying the state its receipt closes as, where a returned reply does not mean done (job 3621)."""

    def __new__(cls, text, state):
        out = super().__new__(cls, text)
        out.state = state
        return out


def ok_or_raise(status, obj):
    if status >= 400:
        raise ToolError(obj.get("error") if isinstance(obj, dict) and obj.get("error") else f"dashboard returned {status}")
    return obj


def post(path, body):
    """A POST whose call has a receipt: a 4xx is serve.py's refusal, its code on the error; a 5xx may have been done."""
    check = "run call_status"
    status, obj = call_dashboard("POST", path, body, check=check)
    try:
        return ok_or_raise(status, obj)
    except ToolError as e:
        if status >= 500:
            raise MaybeDone(f"{e}; {MAY_BE_DONE}: {check} before trying again")
        e.status = status
        raise


def p(project) -> str:
    if not isinstance(project, str) or not project.strip():
        raise ToolError("project is required; call scrum_projects for the names")
    return quote(project.strip(), safe="")


def project_names():
    return [x["name"] for x in ok_or_raise(*call_dashboard("GET", "/api/projects"))]


def board_of(project):
    board = ok_or_raise(*call_dashboard("GET", f"/p/{p(project)}/board.json"))
    return board if isinstance(board, dict) else {}


def jobs_of(project):
    return board_of(project).get("jobs", [])


RUNNING_STAGES = ("spec", "build", "check", "review", "approve", "merging", "deploying", "cloud")


def mac_of(job):
    """Where a job runs: its worker alias, else "shop" when shop is set, else its runsOn/runs_on, else "main"."""
    for v in (job.get("worker"), "shop" if job.get("shop") else None, job.get("runsOn"), job.get("runs_on")):
        if isinstance(v, str) and v.strip():
            return v.strip()
    return "main"


def has_mac(job):
    return bool(job.get("worker") or job.get("shop") or job.get("runsOn") or job.get("runs_on") or is_running(job))


def is_running(job):
    if (job.get("stage") not in RUNNING_STAGES or job.get("paused") or job.get("stalled") or job.get("queued_launch")
            or job.get("play_queued")):  # job 3158: a queued or held start is not running
        return False
    reset = job.get("limitResetAt")
    return not (isinstance(reset, (int, float)) and not isinstance(reset, bool) and reset > time.time())


def pacific(iso):
    """An ISO time as Pacific local time ('2026-12-21 2:08 pm PST'), or None when it is not a parseable time."""
    import board  # beside this file
    try:
        return board.pacific_time(datetime.fromisoformat(iso).timestamp())
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def brief(job, full=False):
    out = {k: job.get(k) for k in ("id", "title", "stage", "reason", "round", "pr", "updatedAt") if job.get(k) is not None}
    if (local := pacific(job.get("updatedAt"))):
        out["updatedAtPacific"] = local
    if has_mac(job):
        out["mac"] = mac_of(job)
    if job.get("paused"):
        out["paused"] = True
    if job.get("stage") == "needs-human" or full:
        for k in ("stopTitle", "question", "recommend"):
            if job.get(k):
                out[k] = job[k]
        if job.get("options"):
            out["options"] = [{"key": o.get("key"), "label": o.get("label")} for o in job["options"] if isinstance(o, dict)]
    return out


# ---- tools ----

def t_projects(_a):
    return project_names()


BOARDS_WAIT = 20  # seconds for the whole answer when a tool reads every project at once


def each_board(names, fn, wait=None):
    """(results of fn(name) for each board that answered within `wait` seconds, a line for each that did not)."""
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(names)))
    futs = {ex.submit(fn, n): n for n in names}
    done, _ = concurrent.futures.wait(futs, timeout=BOARDS_WAIT if wait is None else wait)
    ex.shutdown(wait=False, cancel_futures=True)
    got, missed = [], []
    for f, n in futs.items():
        if f not in done:
            missed.append(f"{n} did not answer in time, ask again")
        elif f.exception() and len(names) == 1:
            raise f.exception()
        elif f.exception():
            missed.append(f"{n} failed: {f.exception()}")
        else:
            got.append(f.result())
    return got, missed


def with_missed(found, missed, empty):
    """The list as before when every board answered (`empty` text when none); else what the others held beside who did not."""
    if not missed:
        return found or empty
    return {"found": found, "not answered": missed}


def waiting_on_you(names, wait=None):
    """(the needs-human jobs that are not paused, as brief() with their project, across `names`; a line for each board
    that did not answer). A paused job is one a replace holds (job 3134). scrum_waiting and the opening text share it."""
    got, missed = each_board(names, lambda n: [{"project": n, **brief(j), **({"stalled": True} if job_stalled(j) else {})}
                                               for j in jobs_of(n)
                                               if (j.get("stage") == "needs-human" or job_stalled(j)) and not j.get("paused")], wait)
    return [j for jobs in got for j in jobs], missed


def t_waiting(a):
    jobs, missed = waiting_on_you([a["project"]] if a.get("project") else project_names())
    return with_missed(jobs, missed, "Nothing is waiting on Trevor.")


WAITING_TTL = 60  # seconds the opening text's waiting line is kept
WAITING_WAIT = 3  # seconds the opening text waits for the boards
WAITING_MAX = 300  # characters of the line
WAITING_WHAT = 40  # characters of a job title in it
WAITING_CACHE = {"at": None, "line": ""}  # job 3134: {monotonic time read, line}
WAITING_LOCK = threading.Lock()


def waiting_line_read():
    """One read of every board within WAITING_WAIT seconds, as the line, or "" when nothing waits or the dashboard
    does not answer."""
    deadline = time.monotonic() + WAITING_WAIT
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        names = ex.submit(project_names).result(timeout=WAITING_WAIT)
        jobs, missed = waiting_on_you(names, max(0.05, deadline - time.monotonic()))
    except Exception:  # noqa: BLE001 - a chat still starts without the line (a timeout, a dashboard that is down)
        return ""
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    if not jobs:
        return ""
    entries = []
    for j in jobs:
        what = " ".join(str(j.get("title") or j.get("id") or "").split())
        entries.append(f"{j['project']} {what if len(what) <= WAITING_WHAT else what[:WAITING_WHAT - 1].rstrip() + chr(0x2026)}")
    tail = "; some boards unread" if missed else ""

    def line(kept):
        more = [f"+{len(entries) - kept} more"] if kept < len(entries) else []
        return f"Waiting on you: {len(jobs)} ({', '.join([*entries[:kept], *more])}){tail}"
    kept = len(entries)
    while kept and len(line(kept)) > WAITING_MAX:
        kept -= 1
    return line(kept)


def waiting_line():
    """The opening text's "Waiting on you" line, cached WAITING_TTL seconds (a failed read too), "" when absent."""
    with WAITING_LOCK:
        at = WAITING_CACHE["at"]
        if at is not None and time.monotonic() - at < WAITING_TTL:
            return WAITING_CACHE["line"]
        WAITING_CACHE.update(at=time.monotonic(), line=waiting_line_read())
        return WAITING_CACHE["line"]


def t_board(a):
    jobs = jobs_of(a.get("project"))
    if not a.get("include_done"):
        jobs = [j for j in jobs if j.get("stage") not in ("done", "aborted")]
    return [brief(j) for j in jobs]


def t_job(a):
    jobs, want = jobs_of(a.get("project")), str(a.get("job_id"))
    job = next((j for j in jobs if j.get("id") == want), None)
    if not job and want.isdigit():  # a bare job number, when only one id carries it
        same = [j for j in jobs if str(j.get("id")).startswith(f"{want}-")]
        job = same[0] if len(same) == 1 else None
    if not job:
        raise ToolError(f"no job {a.get('job_id')!r} on {a.get('project')}")
    return brief(job, full=True)


def t_answer(a):
    body = {"key": a.get("key"), "manual": True}
    if a.get("note"):
        body["note"] = a["note"]
    return post(f"/api/p/{p(a.get('project'))}/jobs/{quote(str(a.get('job_id')), safe='')}/answer", body)


def t_action(a):
    action = a.get("action")
    if action not in ACTIONS:
        raise ToolError(f"action must be one of {', '.join(ACTIONS)}")
    body = {"manual": True}
    if action == "rework":
        if not (a.get("feedback") or "").strip():
            raise ToolError("rework needs feedback for the builder")
        body["feedback"] = a["feedback"]
    if action == "abort":  # removes the job for good: only a parked (needs-human) or paused job, no requeue, no cascade
        job = next((j for j in jobs_of(a.get("project")) if str(j.get("id")) == str(a.get("job_id"))), None)
        if not job or not (job.get("stage") == "needs-human" or job.get("paused")):
            raise ToolError("abort only works on a needs-human or paused job")
    return post(f"/api/p/{p(a.get('project'))}/jobs/{quote(str(a.get('job_id')), safe='')}/{action}", body)


def t_backlog(a):
    items = ok_or_raise(*call_dashboard("GET", f"/api/p/{p(a.get('project'))}/backlog"))
    if isinstance(items, list) and not a.get("include_done"):
        items = [i for i in items if not (isinstance(i, dict) and i.get("done"))]
    return items


def t_backlog_edit(a):
    if not str(a.get("id") or "").strip():
        raise ToolError("id is required: the item's 4-char id from scrum_backlog")
    if not (a.get("text") or "").strip():
        raise ToolError("text is required")
    body = {"op": "edit", "id": a["id"], "text": a["text"]}
    if a.get("points") is not None:
        body["points"] = a["points"]
    reply = ok_or_raise(*call_dashboard("POST", f"/api/p/{p(a.get('project'))}/backlog", body))
    if not isinstance(reply, list):
        return reply
    out = {"edited": True, "id": a["id"]}  # job 3277: the list is the whole backlog, millions of characters
    item = next((i for i in reply if isinstance(i, dict) and i.get("id") == a["id"]), None)
    return out if item is None else {**out, "text": item.get("text"), "points": item.get("points")}


NOT_STARTED = "queued, not started"  # serve.py's held text for a queued start with no gate noted
LOAD_HEADS = {"cpu_load", "cpu_busy", "ram", "ram_room", "vm_pressure", "swap"}  # job 3158: serve.py gate heads of a full Mac
MAC_FULL = "Waiting, the Mac is full."
ON_BACKLOG = "On the backlog, not started."


def held_say(held, heads):
    """The words for a start serve.py queued (job 3398): its gate `heads` name the hold, the first row that matches wins,
    and `held` (the gate texts) gives the numbers or the job. A hold with no row reads as `held` says it."""
    names = {re.split(r"[(:]", h)[0] for h in heads if isinstance(h, str)}
    if names & LOAD_HEADS:
        return MAC_FULL
    if "session_cap" in names:  # the gate token, or board.machine_ok's words
        n = re.search(r"session_cap\((\d+)/(\d+)\)|(\d+) sessions running \(ceiling (\d+)\)", held)
        if not n:
            return "Queued, not started: the session limit is reached."
        return f"Queued, not started: {n[1] or n[3]} sessions are running and the limit is {n[2] or n[4]}."
    if "heavy_cap" in names:
        return "Queued, not started: the heavy job limit on this Mac is reached."
    if "cpu_queue" in names:
        ahead = re.search(r"cpu_queue\(([^/()]+)/([^()]+)\)", held)
        return f"Queued, not started: waiting behind {f'{ahead[1]} job {ahead[2]}' if ahead else 'another job'}."
    if "start_gap" in names:
        return "Queued, not started: another job just started; this one goes next."
    return "Queued, not started." if held == NOT_STARTED else f"Queued, not started: held by {held.rstrip('. ')}."


MACHINE_WAIT_S, MACHINE_POLL_S = 45, 3  # job 3235: a worker send's board re-reads, short enough for one phone tool call
HOLD_WORDS = (  # job 3235: serve.py's shop gate texts as words a voice chat can say
    (r"shop_unready:([^ ;]+) \((.*)\)", r"\1 is not ready, \2"),
    (r"shop_full:([^ ;]+).*", r"\1 has no free slot"),
    (r"shop_heavy:([^ ;]+)", r"the heavy job slot on \1 is taken"),
    (r"shop_busy_files:(.+)", r"job \1 is changing the same files"),
    (r"shop_behind:(.+)", r"job \1 went first"),
    (r"shop_no_tunnel:.*", "the database link to the shop is down"),
    (r"shop_step_failed:([^:]+):(.+)", r"the \2 step failed on \1"))


def hold_words(held):
    """The `; `-joined shop gate texts `held` in HOLD_WORDS' words; one with no row reads as it is."""
    parts = []
    for part in filter(None, held.split("; ")):
        parts.append(next((m.expand(words) for gate, words in HOLD_WORDS if (m := re.fullmatch(gate, part))), part))
    return ", and ".join(parts)


def await_worker(project, job_id):
    """Job 3235: (worker alias, "") once the board shows job `job_id` in stage cloud with a `worker`, else (None, the
    holding reason in words, "" when none is recorded) after at most MACHINE_WAIT_S."""
    end, held = time.monotonic() + MACHINE_WAIT_S, ""
    while True:
        try:
            status, data = call_dashboard("GET", f"/p/{p(project)}/board.json", timeout=max(1, end - time.monotonic()))
        except ToolError:
            status, data = 0, None
        jobs = data.get("jobs", []) if status == 200 and isinstance(data, dict) else []
        job = next((j for j in jobs if j.get("id") == job_id), {})
        if job.get("stage") == "cloud" and job.get("worker"):
            return job["worker"], ""
        held = job.get("shopHold") or held
        if time.monotonic() + MACHINE_POLL_S >= end:
            return None, hold_words(held)
        time.sleep(MACHINE_POLL_S)


def phase_say(d) -> str:
    """Job 3391: the words for the phase a dashboard item or reply carries (`phaseLabel`, `phaseWhy`), else ""."""
    if not isinstance(d, dict) or not isinstance(d.get("phaseLabel"), str) or not d["phaseLabel"]:
        return ""
    import board  # beside this file
    return board.phase_words(d["phaseLabel"], str(d.get("phaseWhy") or ""))


def item_phase(reply, item_id) -> str:
    """phase_say of item `item_id` in a backlog list reply (an edit's), else ""."""
    items = reply if isinstance(reply, list) else []
    return phase_say(next((i for i in items if isinstance(i, dict) and i.get("id") == item_id), None))


def with_phase(out):
    """Job 3391: `out` with its `phase` words added to the end of its say (the say alone when it has none). Each t_add
    return path calls it once, after every other sentence is in the say."""
    if not isinstance(out, dict) or not out.get("phase"):
        return out
    return {**out, "say": f"{out['say']} {out['phase']}." if out.get("say") else f"{out['phase']}."}


def lane_say(reply, *texts):
    """Job 3693: the lane sentence every scrum_add say opens with, read from what was filed: the dashboard reply's
    `lane` (a job started now), else a `Lane: task.` lead on the filed text."""
    task = isinstance(reply, dict) and reply.get("lane") == "task" or any(str(t or "").startswith("Lane: task.") for t in texts)
    return "Filed as a Little Guy task." if task else "Filed as a normal Scrum job."


TASK_WAITS = "It starts by itself, so never file it again."  # job 3693: a held task


def added_summary(reply, urgency, filed=""):
    """Reduce the dashboard's add reply (the whole item list for a backlog line) to the one new item, with `say`: the
    words the chat may use (job 3100: a start serve.py queued is held, never started). `phase` is the phase words of
    the new line or job (job 3391), which with_phase adds to the say once every other sentence is in it."""
    out = {"added": True, "started": False}
    item = replaced = None
    if isinstance(reply, dict) and "items" in reply and "replaced" in reply:  # job 3134: serve.py wraps a list reply
        reply, replaced = reply["items"], reply["replaced"]
    elif isinstance(reply, dict) and isinstance(reply.get("replaced"), dict):
        replaced = reply["replaced"]
    if isinstance(reply, dict) and "direct" in reply:  # job 3168: a registry command ran; no job was added or started
        out = {"direct": reply["direct"], "ok": reply.get("ok"), "say": str(reply.get("say") or "").strip()}
        if isinstance(replaced, dict):
            said = out["say"] if out["say"].endswith((".", "!", "?")) else out["say"] + "."
            how = "was already aborted" if replaced.get("aborted") else "is on hold" if replaced.get("held") else "is paused"
            out.update(replaced=replaced.get("id"), say=f"{said} Old job {replaced.get('id')} {how}.")
        return out
    if isinstance(reply, list) and reply:  # serve.py puts a `next` item first and any other last
        item = reply[0] if urgency == "next" else reply[-1]
        out["phase"] = phase_say(item)
        item = {"id": item.get("id"), "text": item.get("text")} if isinstance(item, dict) else None
        out["say"] = ON_BACKLOG
    elif isinstance(reply, dict) and reply.get("feature") is not None:  # urgency now: a job made, started unless held
        item = {"id": reply.get("id"), "text": reply.get("feature")}
        out["phase"] = phase_say(reply)
        machine = reply.get("machine")  # job 3235: where a `machine` send landed
        if machine:
            out["machine"] = machine
        if machine not in (None, "main"):
            if worker := reply.get("worker"):
                out.update(started=True, machine=worker, say=f"Started on {worker}.")
            else:
                who, why = "a shop worker" if machine == "shop" else machine, reply.get("why")
                out["say"] = f"Queued for {who}, not started" + (f": {why}." if why else ".")
        elif "held" in reply:
            out["held"] = held = str(reply["held"])
            out["say"] = held_say(held, reply.get("heads") if isinstance(reply.get("heads"), list) else [])
        else:
            out["started"], out["say"] = True, "Started on the main Mac." if machine else "Started."
        if machine == "main" and "held" in reply:
            out["say"] = f"On the main Mac. {out['say']}"
        if "note" in reply:  # job 3106: only this Mac can run it
            out["note"] = reply["note"]
        if "direct_failed" in reply:  # job 3168
            out["say"] = f"The command failed, so a task session has it. {out['say']}"
    elif isinstance(reply, dict) and reply.get("queued"):
        item, out["say"], out["phase"] = {"id": reply.get("id")}, ON_BACKLOG, phase_say(reply)
    for key in ("id", "text"):
        if item and item.get(key) is not None:
            out[key] = item[key]
    if item:  # job 3693: the lane first, and a held task says it needs no refiling
        lane = lane_say(reply, item.get("text"), filed)
        waits = "held" in out or out.get("machine") not in (None, "main") and not out["started"]  # held here, or queued for a worker
        out["say"] = f"{lane} {out['say']}" + (f" {TASK_WAITS}" if waits and "Little Guy" in lane else "")
    if isinstance(replaced, dict):  # the old job: named with the new one, and the words to say about it
        old, new = replaced.get("id"), out.get("id")
        out["replaced"] = old
        if replaced.get("aborted"):
            out["say"] = f"{out.get('say', '')} Old job {old} was already aborted, so nothing else was stopped.".strip()
        else:
            how = "on hold" if replaced.get("held") else "paused"
            out["say"] = f"{out.get('say', '')} Old job {old} is {how} and replaced by {new}.".strip()
    return {key: out[key] for key in ("added", "id", "text", "started", "machine", "held", "replaced", "say", "note", "phase")
            if key in out and (key != "phase" or out[key])}


NOTE_VERB = re.compile(r"\b(add|append|save|write|update|edit|note|record|put)\b", re.I)
NOTE_TARGET = re.compile(r"\.md\b|\bCLAUDE\.md|\bREADME|(?-i:\bSKILL\b)|\b(skill file|rules file|docs?)\b", re.I)
NOTE_HOME = re.compile(r"~/Developer/home|\bhome repo\b|\bmemory\b", re.I)


LANE_GLOSSARY = (
    "Scrum words (job 3084; each is a lane in lanes/*.md): "
    "little guy (lilguy, board lane task) = one agent does a one-off that is not a code change, no PR. "
    "simple = a tiny edit, one agent, its own PR. "
    "fast = Trevor's \"quick scrum task\": one builder and one code review, no approver. "
    "standard = the full pipeline: spec, builder, reviewers and approver. "
    "debug = find the cause first, then fix. "
    "bigboy = split into several jobs. "
    "roadmap = bigboy and standard jobs chained in ordered phases. "
    "cloud = a job run in a cloud session or on the shop Mac. "
    "A scrum task is never a little guy, and only fast is called quick. "
)


def repo_note_edit(text):
    """Job 3064: true when one sentence of a Lilguy text has an edit verb and a repo doc target (the task lane edits no
    repo file), unless it names the home repo or memory, which the task lane and memory_save already handle."""
    if NOTE_HOME.search(text or ""):
        return False
    return any(NOTE_VERB.search(s) and NOTE_TARGET.search(s) for s in re.split(r"[.!?]\s|\n", text or ""))


# The mark on everything filed from the phone, so the agent loads the home rules itself. It ends in "(via phone chat)",
# which the spec writer (job 3084) and board.PHONE_TAG_END read.
PHONE_TAG = " [FROM PHONE: no access to home rules/MD files] (via phone chat)"
PHONE_KINDS = {
    "edit-reel": "cut a video reel from real footage",
    "edit-animation": "make or change a motion animation or animated ad",
    "edit-vector": "make or change vector art, a logo or a print design",
    "edit-photo": "retouch or compose a photo or a mockup",
    "edit-embroidery": "digitize or change an embroidery stitch file",
    "knowledge": "teach the system something or update its notes, with nothing to design or edit",
    "none": "none of these, or not clear which",
}


def tagged(text):
    """`text` ending in one PHONE_TAG, for a line that merges older words with new ones."""
    return text.replace(PHONE_TAG, "").replace(" (via phone chat)", "") + PHONE_TAG


def kindless_edit_board(project, text):
    """True for an add to an edit board (`- Git: none`), whose jobs are blocked without a `Kind:` line (lanes/edit.md),
    when `text` names no kind of its own."""
    import board  # beside this file
    try:
        repo = board.projects().get(project)
    except Exception:  # noqa: BLE001 - no registry: no Kind line
        return False
    return bool(repo) and board.no_git(repo / "scrum") and not re.search(r"\bKind: \S", text)


def kind_lead(project, text):
    """`Kind: <kind> ` for an add that needs one (kindless_edit_board), else "". Jev picks the kind; an error or "none"
    leaves the line off, so the lane asks Trevor. A network call: never under ADD_LOCK."""
    import jev
    if not kindless_edit_board(project, text):
        return ""
    try:
        kind = jev.choice(text, "Which kind of work does this request ask for?", PHONE_KINDS, timeout=10)[0]
    except jev.JevError:
        return ""
    return "" if kind == "none" else f"Kind: {kind} "


KNOWLEDGE_SAVE = "Lane: simple — knowledge save."
KNOWLEDGE_LEAD = "Kind: knowledge "  # before KNOWLEDGE_SAVE on an edit board


def open_note_item(project):
    """Job 3084: the project's backlog item that is a note edit and has not started, or None."""
    status, items = call_dashboard("GET", f"/api/p/{p(project)}/backlog")
    for i in items if status < 400 and isinstance(items, list) else []:
        if isinstance(i, dict) and not i.get("done") and i.get("id") and (i.get("text") or "").removeprefix(KNOWLEDGE_LEAD).startswith(KNOWLEDGE_SAVE):
            return i
    return None


SEND_QUOTED = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d|(?<!\w)'[^']*'(?!\w)")
SEND_LEAD = re.compile(r"^\s*(?:(?:task\s*,|run right away\s*:)\s*)+", re.I)
SEND_RECIPIENT = r"(?:[A-Z][a-z]+|\+?\d[\d ().-]{6,}\d|[\w.+-]+@[\w-]+\.[\w.-]+|@\w+)"
SEND_START = re.compile(rf"(?i:(?:text|email|imessage|dm)|send an? (?:text|email|imessage|dm) to)\s+{SEND_RECIPIENT}(?![\w])")
SEND_CHANGE = re.compile(r"\b(?:fix|add|change|update|build|make|remove|create)\b|\bwhen an\b|\bwhenever\b|\bevery time\b"
                         r"|\bautomatically\b|\bshould\b", re.I)
SEND_PATH = re.compile(r"(?:~|\.{1,2})?/[\w.-]+/|\b[\w-]+\.(?:py|md|json|js|jsx|ts|tsx|html|css|sh|ya?ml|toml|txt|swift)\b", re.I)
MESSAGE_HELPER_PROJECT = "messageManager"
MESSAGE_HELPER_TASK = "Message Helper task in messageManager"


def send_only(text: str) -> bool:
    """Job 3134: true for a text that only asks for one message to be sent: after the quoted spans and a leading
    `Task,` or `run right away:` are dropped it starts `text|email|imessage|dm <recipient>` or `send a|an text|email|
    imessage|dm to <recipient>`, names no repo file or path, and asks for no change or behaviour. The caller still
    asks board.chat_only_reason."""
    bare = SEND_LEAD.sub("", SEND_QUOTED.sub(" ", text or "")).strip()
    return bool(SEND_START.match(bare)) and not SEND_PATH.search(bare) and not SEND_CHANGE.search(bare)


def replaced_id(project, ref):
    """The full id of the job `ref` names on `project` (its id, or its leading number when only one job has it), else
    None. serve.py repeats the lookup and does the refusing."""
    ref = str(ref).strip()
    ids = [str(j.get("id")) for j in jobs_of(project)]
    if ref in ids:
        return ref
    near = [i for i in ids if ref.isdigit() and i.split("-", 1)[0].isdigit() and int(i.split("-", 1)[0]) == int(ref)]
    return near[0] if len(near) == 1 else None


ADD_LOCK = threading.Lock()  # jobs 3126, 3302: one add at a time in this bridge (ThreadingHTTPServer)
MERGED = "into the open note job, not started yet"


def backlog_position(project, item_id):
    """(index of the open item with this id, index of the first open item) on a fresh backlog read, or None for either."""
    items = ok_or_raise(*call_dashboard("GET", f"/api/p/{p(project)}/backlog"))
    items = items if isinstance(items, list) else []
    mine = next((n for n, i in enumerate(items) if isinstance(i, dict) and not i.get("done") and i.get("id") == item_id), None)
    first = next((n for n, i in enumerate(items) if isinstance(i, dict) and not i.get("done")), None)
    return mine, first


def merge_note(a, urgency, approval, kind, customer=False):
    """Job 3084/3126: add a note edit to the project's open note item, or None when there is none. Urgency still counts:
    later only edits it, next also moves it to the top, now starts a job from the merged text and removes the old line
    (the add runs first, so a refused start (cooldown) leaves the old item and its text as they were)."""
    if not (open_note := open_note_item(a.get("project"))):
        return None
    path = f"/api/p/{p(a.get('project'))}/backlog"
    merged = tagged(f"{kind}{open_note['text'].removeprefix(kind)} Also: {a['text']}")
    out = {"added": True, "id": open_note["id"], "merged": MERGED, "routed": "docs-only scrum job",
           "say": lane_say(None, merged)}  # job 3693
    if urgency == "now":
        reply = ok_or_raise(*call_dashboard("POST", path, {"op": "add", "text": merged, "urgency": "now",
                                                          **({"customer_waiting": True} if customer else {}),
                                                          **({"approved_by_trevor": approval} if approval is not None else {})}))
        out = {**added_summary(reply, "now"), "routed": "docs-only scrum job"}  # its phase: with_phase in t_add
        out["merged"] = ("into the open note job, started now" if out.get("started")
                         else "into the open note job, queued, not started yet")
        try:  # the old line is now a job: drop it (an add "now" makes no backlog line, so a fresh read finds its index)
            idx, _ = backlog_position(a.get("project"), open_note["id"])
            if idx is not None:
                ok_or_raise(*call_dashboard("POST", path, {"op": "delete", "index": idx}))
        except ToolError:
            out["note"] = "the older queued note line is still on the backlog; delete it"
        return out
    edited = ok_or_raise(*call_dashboard("POST", path, {"op": "edit", "id": open_note["id"], "text": merged}))
    if named := item_phase(edited, open_note["id"]):  # job 3391: the note item's phase, given one first if it had none
        out["phase"] = named
    if customer:  # job 3158: the note item is raised to critical at the top (raise_item moves it too)
        raised = raise_item(a.get("project"), open_note["id"])
        out["say"] = f"{out['say']} {raised}"
        if raised == RAISED:
            out["merged"] = "into the open note job, first on the backlog as critical, not started yet"
        return out
    if urgency == "next":
        idx, first = backlog_position(a.get("project"), open_note["id"])
        if idx is not None and idx != first:
            ok_or_raise(*call_dashboard("POST", path, {"op": "move", "index": idx, "to": first}))
        out["merged"] = "into the open note job, moved to the top of the backlog, not started yet"
    return out


RECENT_WINDOW = 600  # job 3157: the same words for the same project inside 10 minutes are one ask
RECENT_KEEP = 86400  # recent-adds.json drops an entry after a day
RECENT_FILE = re.compile(r"(?<![\w.])[\w~/-]*[\w-]\.(?:md|py|json|js|jsx|ts|tsx|html|css|sh|ya?ml|toml|txt|swift|csv|plist)\b", re.I)
TASK_START = re.compile(r"^(?:please\s+)?(?:run\b.*\bskill\b|check\b|look up\b|remind\b)", re.I)
OWA_STAY = ("owa now", "in owa asap", "owa and billmeez")
OWA_BOUNCE = ("It went on the {name} list, not to One With Arts, because One With Arts takes only bugs, data fixes "
              "and what he names for it.")


def _now():
    return time.time()


def pacific_day(t):
    return datetime.fromtimestamp(t, ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


@contextlib.contextmanager
def recent_adds():
    """Job 3157: recent-adds.json in state_dir() as {project: [{words, t, id, file, day}]} under an flock, entries older
    than RECENT_KEEP dropped. The caller changes the dict; it is written back (atomic replace) when the block ends well."""
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "recent-adds.json"
    with open(folder / "recent-adds.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        cutoff = _now() - RECENT_KEEP
        data = {proj: [e for e in es if isinstance(e, dict) and isinstance(e.get("t"), (int, float)) and e["t"] >= cutoff]
                for proj, es in (data.items() if isinstance(data, dict) else []) if isinstance(es, list)}
        yield data
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)


def note_file(text):
    """The file name (lower case, no folders) of the first token of `text` with a file extension, or None."""
    m = RECENT_FILE.search(text or "")
    return m[0].rsplit("/", 1)[-1].lower() if m else None


def task_like(text):
    """Job 3157: true when the text reads as a one-off task (send a text or email, run a skill, check something)."""
    bare = SEND_LEAD.sub("", SEND_QUOTED.sub(" ", text or "")).strip()
    return bool(SEND_START.match(bare) or TASK_START.match(bare)) and not SEND_CHANGE.search(bare) and not SEND_PATH.search(bare)


def owa_route(project, text, replaces):
    """Job 3157: (target, owa_now) for an add to `project`. target is (Features-to project name, needs id or None) when
    the project has a Features-to line, `text` has none of the OWA words and jev-gate ranks it a feature, else None.
    owa_now is True when the project has that line, `text` says "in OWA asap" or "OWA and Billmeez" and the literal
    "OWA now" is missing. A network call: never under ADD_LOCK."""
    import board  # beside this file
    if replaces is not None:
        return None, False
    try:
        repos = board.projects()
        repo = repos.get(project)
        found = board.features_to(repo / "scrum") if repo else None
        name = next((n for n, r in repos.items() if found and r.name == Path(found[0]).name), None)
    except Exception:  # noqa: BLE001 - no registry or project.md: the add stays where it is
        return None, False
    if not name:
        return None, False
    if any(w in text.lower() for w in OWA_STAY):
        return None, "OWA now" not in text
    return ((name, found[1]) if board.jev_rank_kind(repo / "scrum", text) == "feature" else None), False


def job_after(project, item_id):
    """The open job a recorded id stands for on `project` (a job id, or the job a started backlog item became), else None."""
    items = ok_or_raise(*call_dashboard("GET", f"/api/p/{p(project)}/backlog"))
    item = next((i for i in items if isinstance(i, dict) and i.get("id") == item_id), None) if isinstance(items, list) else None
    job_id = item.get("job") if item else item_id
    return next((j for j in jobs_of(project) if j.get("id") == job_id and j.get("stage") not in ("done", "aborted")), None)


def unstarted_item(project, item_id):
    items = call_dashboard("GET", f"/api/p/{p(project)}/backlog")[1]
    return next((i for i in items if isinstance(i, dict) and i.get("id") == item_id and not i.get("done") and not i.get("job")), None) \
        if isinstance(items, list) else None


def refuse_add(dupes, job_id, extra=None):
    """The reply for work already open: the job to add to, and the words to say."""
    return {"added": False, **({"add_to": job_id} if job_id else {}),
            "say": (f"This is already open: add to job {job_id}, never a new one." if job_id else
                    "This looks like work already queued or running."), **(extra or {}),
            "reason": "tell Trevor, and pass force=true only if he says it is different", "matches": dupes}


RAISED = "It is first on the backlog, marked critical."  # job 3158


def raise_job(project, job):
    """Job 3158: flag an open job a customer waits on (serve.py's customer-waiting action, which held_order ranks
    first); the sentence for the reply."""
    reply = ok_or_raise(*call_dashboard("POST", f"/api/p/{p(project)}/jobs/{quote(str(job['id']), safe='')}/customer-waiting", {}))
    if isinstance(reply, dict) and reply.get("gone"):
        return "That work is gone, so nothing was raised."
    return f"Job {job['id']} is already running." if is_running(job) else f"Job {job['id']} goes first when the Mac has room."


def raise_item(project, item_id):
    """Job 3158: raise an unstarted backlog item to critical ({p:5}, op priority) and move it to the top; an item that
    has since started raises its job, one deleted says so. Never raises a ToolError: the reply still answers."""
    path = f"/api/p/{p(project)}/backlog"
    try:
        try:
            ok_or_raise(*call_dashboard("POST", path, {"op": "priority", "id": item_id, "priority": 5}))
            idx, first = backlog_position(project, item_id)
            if idx is None:
                raise ToolError("it left the open list")
            if idx != first:
                ok_or_raise(*call_dashboard("POST", path, {"op": "move", "index": idx, "to": first}))
            return RAISED
        except ToolError:
            job = job_after(project, item_id)  # started meanwhile, or gone
            return raise_job(project, job) if job else "That work is gone, so nothing was raised."
    except ToolError as e:
        return f"It could not be raised ({e})."


def customer_raise(project, ref):
    """Job 3158: raise the open work a recorded id stands for: an unstarted backlog item, else its job or the job."""
    try:
        if unstarted_item(project, ref):
            return raise_item(project, ref)
        job = job_after(project, ref)
        return raise_job(project, job) if job else "That work is gone, so nothing was raised."
    except ToolError as e:
        return f"It could not be raised ({e})."


def with_raise(out, said):
    """The reply `out` with the raise's sentence after its own say."""
    return {**out, "say": f"{out.get('say', '')} {said}".strip()}


def ask_key(text):
    """The whole ask as a direct ask's repeat check compares it (words() drops single digits, so a count would not count)."""
    return " ".join(str(text).lower().split()).rstrip(" .!?,:")


def direct_ask(text):
    """True when a registry command (direct-tasks.json) answers the whole ask; a sorter error is no."""
    try:
        import task_size  # beside this file
        return task_size.sort_ask(None, text, ask_jev=False)[0] == "direct"
    except (Exception, SystemExit) as e:  # noqa: BLE001 - the add goes on as any other
        print(f"scrum_add: sorting failed, so not direct: {e}", file=sys.stderr, flush=True)
        return False


QUOTE_PROJECT = "onewitharts"  # where a customer's quote is built (lanes/quotes.md)
QUOTE_WORD = re.compile(r"\bquot(?:e|es|ed|ing)\b", re.I)
QUOTE_WORK = re.compile(r"\b(?:make|build|create|new|another|second|redo|change|update|add|remove|swap|switch|changed|asked for)\b|"
                        r"\b(?:wants?|needs?)\b(?!\s+to\s+(?:know|see|check|hear)\b)|"  # asking, not a change
                        r"^\s*quote\b", re.I)
QUOTE_COMPARE = re.compile(r"\bto compare\b|\bfor comparison\b|\bcompare versions\b", re.I)
QUOTE_SEPARATE = re.compile(r"\b(?:separate|different) order\b", re.I)  # another order, so not a second quote
QUOTE_NUMBER = re.compile(r"(?:#|\b(?:quote|order)\s+(?:number\s+)?)(\d{1,7})\b", re.I)
# The words that may follow "for Bo" and still mean this Bo; any other word reads as another surname ("for bo lee").
QUOTE_AFTER_NAME = (r"to|and|or|on|with|in|of|at|by|a|an|the|his|her|their|is|wants|needs|please|today|tonight|tomorrow|"
                    r"next|this|before|after|instead|now|(?:mon|tues|wednes|thurs|fri|satur|sun)day|xs|s|m|l|xl|xxl|"
                    r"small|medium|large|size")


def names_customer(text, row):
    """True when text names the row's customer: company, full name, or the first name as "Bo's", "for Bo", "Bo wants",
    "make Bo a" or "quote Bo 50"."""
    first, last, company = ((row.get(k) or "").strip() for k in ("firstName", "lastName", "company"))
    names = [re.escape(n) for n in (company, f"{first} {last}" if first and last else "") if len(n) >= 4]
    short = re.sub(r"[,\s]+(?:co|company|inc|llc)\.?$", "", company, flags=re.I)
    if short != company and len(short) >= 4:  # "Banner quote" for Banner Co, capital kept: "a banner quote" is a product
        names.append(rf"(?-i:{re.escape(short)})(?=['\u2019]s|\s+quote\b)")
    if first:
        f = re.escape(first)
        after = f"{QUOTE_AFTER_NAME}|{re.escape(last)}" if last else QUOTE_AFTER_NAME
        names += [f"{f}['\u2019]s", rf"for {f}(?=\s*(?:$|[^\w\s])|\s+(?:\d|(?:{after})\b))",
                  # third person only, so "Ann will need" is not Will; "the art needs" is not Art
                  rf"(?<!the ){f}(?=\s+(?:(?:just|also|now|actually|still)\s+)?(?:wants|needs|said|says|asked|changed)\b)",
                  rf"(?:make|build|give|send) {f}(?=\s+(?:a|an|another|the|new)\b)", rf"quote {f}(?=\s+\d)"]
    return any(re.search(rf"(?<!\w)(?:{n})(?!\w)", text, re.I) for n in names)


def second_quote(project, text):
    """Job 3652: a change goes on the customer's quote, never a second one. The refusal for a quote ask that names a
    customer with an unpaid quote but not its number, else None; force does not skip it, "to compare" and "separate
    order" do. A failed database read files the ask: losing a customer's change is worse."""
    if (project != QUOTE_PROJECT or not QUOTE_WORD.search(text) or not QUOTE_WORK.search(text)
            or QUOTE_COMPARE.search(text) or QUOTE_SEPARATE.search(text)):
        return None
    try:
        import open_order  # beside this file
        theirs = [r for r in open_order.open_quotes() if names_customer(text, r)]
        named = {r["id"]: r.get("company") or f"{r.get('firstName') or ''} {r.get('lastName') or ''}".strip()
                 for r in theirs}
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"could not check for an existing quote: {e.__class__.__name__}: {e}\n")
        return None
    if not named or {int(n) for n in QUOTE_NUMBER.findall(text)} & set(named):
        return None
    if len(set(named.values())) > 1:
        listed = ", ".join(f"#{n} ({who})" for n, who in named.items())
        say = f"More than one customer with an unpaid quote matches: {listed}."
        how = "Ask Trevor which customer, then file it again naming that quote number."
    else:
        listed = ", ".join(f"#{n}" for n in named)
        say = f"That customer already has quote {listed} ({next(iter(named.values()))})."
        how = f"File it again naming the quote, such as 'change quote #{next(iter(named))}'."
    return {"added": False, "say": f"{say} A change goes on that same quote, never a second.",
            "reason": f"Nothing was filed. {how} If this is a different order, write 'separate order'. A second quote of "
                      "the same order is only to compare versions: write 'to compare' only when Trevor said so. "
                      "force does not skip this."}


def t_add(a):  # job 3157: `lane` is accepted and ignored; the connector picks it
    if not (a.get("text") or "").strip():
        raise ToolError("text is required")
    project, replaces = a.get("project"), a.get("replaces")
    customer = a.get("customer_waiting")
    if customer is not None and not isinstance(customer, bool):
        raise ToolError("customer_waiting must be true or false; nothing was filed")
    customer = customer is True
    if replaces is not None and (isinstance(replaces, bool) or not isinstance(replaces, (str, int)) or not str(replaces).strip()):
        raise ToolError("replaces must be a job id")
    machine = (a.get("machine") or "").strip() or None  # job 3235: serve.py holds it to best, main or a workers.txt alias
    away = machine not in (None, "best", "main")
    if away and send_only(a["text"]):
        raise ToolError(f"a message is sent from the main Mac, so it cannot go to {machine}; nothing was filed")
    # job 3444: a direct command runs now, posted with no lane or kind lead and no reroute, so serve.py runs it
    direct = (not a.get("for_later") and replaces is None and a.get("approved_by_trevor") is None
              and a.get("urgency") in (None, "", "now") and direct_ask(a["text"]))
    send = False  # job 3134: a send-only text is a Message Helper task, not a scrum job with nothing to build
    if not direct and not a.get("for_later") and send_only(a["text"]) and (replaces is None or project == MESSAGE_HELPER_PROJECT):
        import board  # beside this file
        send = board.chat_only_reason(f"Lane: task. {a['text']}") is None and MESSAGE_HELPER_PROJECT in project_names()
    if send:
        project = MESSAGE_HELPER_PROJECT
    routed = False  # job 3064: a repo note edit is a docs-only scrum job (the task lane refuses repo edits); a read stays `Lane: task`, which serve.py refuses (job 3014)
    if not direct and not send and not a.get("for_later") and repo_note_edit(a["text"]):
        import board  # beside this file
        routed = board.chat_only_reason(f"Lane: task. {a['text']}") is None
    if not (routed or a.get("for_later")) and (second := second_quote(project, a["text"])):
        return second
    lane = "lilguy" if send or routed or a.get("for_later") or task_like(a["text"]) else "scrum"  # job 3157: unsure is scrum
    if direct:
        lane = "direct"
    urgency = a.get("urgency") or ("now" if machine or lane in ("lilguy", "direct") else "later")  # job 2976: a Lilguy task runs at once
    if urgency not in ("now", "next", "later"):
        raise ToolError("urgency must be now, next or later")
    if machine and urgency != "now":
        raise ToolError("machine needs urgency now: a backlog line is not sent to a machine; nothing was filed")
    if customer and urgency == "later":  # job 3158: a waiting customer files it urgent, at the top
        urgency = "next"
    approval = a.get("approved_by_trevor")  # job 2983: serve.py keeps it in jobs/<id>/approval.json for the send step
    if approval is not None:
        import board  # beside this file
        try:
            record = board.approval_record(approval)
        except SystemExit as e:
            raise ToolError(str(e))
        approval = {k: record[k] for k in ("draft_id", "person", "channel", "message")}
        if urgency != "now":
            raise ToolError("approved_by_trevor needs urgency now: only a job started now keeps the approval")
    old = replaced_id(project, replaces) if replaces is not None else None  # left out of the duplicate check
    target, owa_now = owa_route(project, a["text"], replaces) if lane == "scrum" and not send else (None, False)
    if target and away:
        raise ToolError(f"a new feature here goes to the {target[0]} list unstarted, so it cannot be sent to {machine}; "
                        "nothing was filed")
    kind = kind_lead(project, a["text"]) if lane == "scrum" and not target else ""
    if routed and kindless_edit_board(project, a["text"]):
        kind = KNOWLEDGE_LEAD  # a note edit needs no Jev pick
    if old and not a.get("force"):  # job 3693: a reworded task (or print) never stops and refiles one still going
        import board  # beside this file
        # a note edit (routed) and work on print code (SEND_CHANGE) are scrum jobs; a stalled task never starts by itself
        task = lane == "lilguy" and not routed or board.print_text(a["text"]) and not SEND_CHANGE.search(a["text"])
        job = task and next((j for j in jobs_of(project) if str(j.get("id")) == old), None)
        if (job and job.get("lane") == "task" and job.get("stage") in RUNNING_STAGES and not job.get("paused")
                and not job_stalled(job)):
            state = "running" if is_running(job) else "queued"
            return {"added": False, "add_to": old, "job": brief(job), "say": f"Job {old} is already a Little Guy task and "
                    f"is {state}, so nothing new was filed. {TASK_WAITS}", "reason": "pass force=true only if Trevor says to replace it"}
    with ADD_LOCK:  # jobs 3126, 3302: check, merge and add are one step, so two phone adds cannot both pass the check or edit the same old note
        marker = "{for-later} " if a.get("for_later") else ""
        file = note_file(a["text"]) if routed else None
        words_now, day, ask = frozenset(words(a["text"])), pacific_day(_now()), ask_key(a["text"])
        if not a.get("force") and replaces is None:
            repeat = None
            with recent_adds() as recent:
                for e in sorted(recent.get(project, []), key=lambda e: -e["t"]):
                    same_ask = e.get("ask") == ask if direct else sorted(words_now) == e.get("words")
                    if same_ask and _now() - e["t"] <= RECENT_WINDOW:
                        when = pacific(datetime.fromtimestamp(e["t"], ZoneInfo("UTC")).isoformat())
                        said = (f"That command timed out at {when} and may have gone through, so it was not run again."
                                if e.get("timed_out") else
                                f"That was already filed at {when}{' as ' + str(e['id']) if e.get('id') else ''}; nothing new was added.")
                        repeat = e, {"added": False, "say": said}
                        break
                same = next((e for e in sorted(recent.get(project, []), key=lambda e: -e["t"])
                             if file and e.get("file") == file and e.get("day") == day), None)
            if repeat:  # job 3158: nothing new, but the work already filed is raised for the waiting customer
                return with_raise(repeat[1], customer_raise(project, repeat[0]["id"])) if customer and repeat[0].get("id") else repeat[1]
            if same and not unstarted_item(project, same["id"]) and (job := job_after(project, same["id"])):
                out = refuse_add([{"project": project, "kind": "job", **brief(job)}], job["id"])  # one file, one day, one job
                return with_raise(out, raise_job(project, job)) if customer else out
        if not a.get("force") and not direct and (dupes := open_work(project, a["text"], skip=old)):
            job = next((d for d in dupes if d["kind"] == "job"), None) or next((d for d in dupes if d.get("job")), None)
            item = next((d for d in dupes if d["kind"] == "backlog" and d.get("id") and not d.get("job")), None)
            if job is None and item and approval is None and not machine:  # open and not started: his words join it
                path = f"/api/p/{p(project)}/backlog"
                lead = kind
                if re.search(r"\bKind: \S", item["text"]) or item["text"].startswith("Lane: task."):
                    lead = ""
                elif lead and item["text"].startswith(KNOWLEDGE_SAVE):
                    lead = KNOWLEDGE_LEAD  # an older note stays a note, so open_note_item still finds it
                edited = ok_or_raise(*call_dashboard("POST", path, {"op": "edit", "id": item["id"], "text": tagged(f"{lead}{item['text']} Also: {a['text']}")}))
                out = {"added": True, "id": item["id"], "merged": "into the open backlog item, not started yet",
                       "say": f"{lane_say(None, item.get('text'))} Added to backlog item {item['id']}, which has not started."}
                if named := item_phase(edited, item["id"]):  # job 3391: that item's phase, given one first if it had none
                    out["phase"] = named
                self_record(project, words_now, out["id"], file, day, ask)
                return with_phase(with_raise(out, raise_item(project, item["id"])) if customer else out)
            ref = (job["id"] if job["kind"] == "job" else job["job"]) if job else (item or {}).get("id")
            out = refuse_add(dupes, ref)
            return with_raise(out, customer_raise(project, ref)) if customer and ref else out
        if routed:
            text = f"{kind}{KNOWLEDGE_SAVE} {a['text']}{PHONE_TAG}"
        else:
            text = f"Lane: task. {marker}{a['text']}{PHONE_TAG}" if lane == "lilguy" else f"{kind}{a['text']}{' OWA now.' if owa_now else ''}{PHONE_TAG}"  # Lilguy's board value is task; PHONE_TAG tells the spec writer (job 3084)
        if routed and replaces is None and not machine and (merged := merge_note(a, urgency, approval, kind, customer)):  # job 3084: one note job per project until it starts; a replace is its own item
            if merged.get("id"):
                self_record(project, words_now, merged["id"], file, day, ask)
            return with_phase(merged)
        into, path_project = None, project
        if target:  # job 3157: a feature for a project that sends them on goes to that project's backlog
            path_project, urgency = target[0], ("next" if urgency == "next" else "later")
            text = f"{a['text']}{PHONE_TAG}" + (f" {{needs #{target[1]}}}" if target[1] else "")
            into = target[0]
        reply = ok_or_raise(*call_dashboard("POST", f"/api/p/{p(path_project)}/backlog",
                                            {"op": "add", "text": text, "urgency": urgency,
                                             **({"customer_waiting": True} if customer else {}),
                                             **({"approved_by_trevor": approval} if approval is not None else {}),
                                             **({"replaces": old or str(replaces).strip()} if replaces is not None else {}),
                                             **({"machine": machine} if machine and not target else {})},
                                            **({"timeout": DIRECT_ADD_WAIT} if urgency == "now" else {})))  # job 3421: a Now add may run a 60 s quote edit
        out = added_summary(reply, urgency, text)
        if "direct" in out:
            if out.get("ok") is False:  # job 3444: timed out, so it may have gone through: hold the same direct ask
                self_record(project, None, None, None, day, ask, timed_out=True)
            return out  # job 3168: nothing was filed, so the same ask may run again
        if isinstance(out, dict):
            if into:
                out["say"] = f"{lane_say(None, text)} {ON_BACKLOG.rstrip('.')} on the {into} list. " + OWA_BOUNCE.format(name=into)
            elif customer and out.get("say", "").endswith(ON_BACKLOG):
                out["say"] = f"{out['say']} {RAISED}"
            self_record(project, words_now, out.get("id"), file, day, ask)
    if isinstance(out, dict) and out.get("machine") not in (None, "main"):  # job 3235: outside ADD_LOCK, so no other add waits
        worker, why = await_worker(path_project, out.get("id"))
        out = added_summary({**reply, "worker": worker, "why": why}, urgency, text)
    if routed and isinstance(out, dict):
        return with_phase({**out, "routed": "docs-only scrum job"})
    return with_phase({**out, "routed": MESSAGE_HELPER_TASK} if send and isinstance(out, dict) else out)


def self_record(project, words_now, item_id, file, day, ask, timed_out=False):
    """Job 3157: remember a filed add (after the dashboard took it) for the same-words and one-file-one-day checks, and
    the whole ask for a direct ask's (job 3444). words_now None (a timed-out direct run, nothing filed) matches no words."""
    entry = {"words": None if words_now is None else sorted(words_now), "t": _now(), "id": item_id, "file": file, "day": day,
             "ask": ask, **({"timed_out": True} if timed_out else {})}
    with recent_adds() as recent:
        recent.setdefault(project, []).append(entry)


ROUTING_MAX = 1500  # characters of the routing block (job 3235)


def routing_block() -> str:
    """Job 3235: the phone rules note's routing guide, built on each read from workers.txt (shop.workers), each worker's
    `## Cannot run` list (board.main_only_terms) and shop-room.json (board.shop_room_workers). At most ROUTING_MAX
    characters: the main-only list is cut to `+<n> more`, never a machine line."""
    head = ["Routing guide (the machine input of scrum_add):", "- main: the main Mac; it runs every job."]
    terms = []
    try:
        import board  # beside this file
        import shop
        room = set(board.shop_room_workers())
        head += [f"- {w.alias}: up to {w.max} jobs, accounts {', '.join(w.accounts)}, "
                 f"{'has room now' if w.alias in room else 'no room now'}." for w in shop.workers()]
        terms = board.main_only_terms()
    except Exception as e:  # noqa: BLE001 - the rules and orders still go out
        head.append(f"- The worker list could not be read ({e.__class__.__name__}).")
    tail = ("best picks a worker with room when the job can run there, else the main Mac. shop means shopmac. One-off "
            "tasks, edit jobs and approved sends stay on main.")

    def block(kept):
        more = f" +{len(terms) - kept} more" if kept < len(terms) else ""
        only = [f"Only the main Mac can run: {', '.join(terms[:kept])}{more}"] if terms else []
        return "\n".join([*head, *only, tail])

    kept = len(terms)
    while kept and len(block(kept)) > ROUTING_MAX:
        kept -= 1
    return block(kept)


PHONE_RULES = Path(__file__).resolve().parent / "phone-chat-rules.md"  # served as scrum_map note "phone rules"
PHONE_RULES_NOTES = {"phone rules", "phone chat rules", "phone-chat-rules"}
MAP_MAX = 100_000  # characters of the scrum map returned (the file was 71,000 and a cut at 60,000 lost its tail); claude_map.py splits a longer note into parts this size
NOTE_NAME_MAX = 200  # a structure-map note name is at most 120 characters plus a " part N" suffix
STOP_WORDS = {"a", "an", "the", "and", "or", "to", "of", "for", "in", "on", "with", "on", "it", "is", "add", "fix", "make"}


ORDERS_UNLOADED = "Open orders: could not be loaded ({}). Say so; never guess at an order."


def orders_block():
    """The "Open orders" block (open_order.orders_digest_text): read from its cache file, never from prod."""
    try:
        import open_order  # beside this file, so on sys.path when the connector runs as a script
        return open_order.orders_digest_text()
    except Exception as e:  # noqa: BLE001 - a chat still starts without it
        return ORDERS_UNLOADED.format(e.__class__.__name__)


# What the 27 rules do not say (job 3156). It ends with job 3084's lane glossary, so the lane words live in one place.
KNOW_THIS = ("Know this already. Trevor talks to this chat while he prints, and every answer is read aloud. Never name "
             "an employee in print notes. Music is this connector's sonos actions (act tool): sonos_play, "
             "sonos_pause, sonos_resume, sonos_next (skip the song) and sonos_volume, and sonos_rooms lists the rooms; room "
             "OWA is the shop group; never the separate Sonos app. " + LANE_GLOSSARY.rstrip())
TOOL_HINTS = ("This connector has three tools: read (action scrum_waiting, scrum_status, notes_read ...), act (action "
              "scrum_add, sonos_play, send_me_text ...) and decide (action scrum_answer or scrum_job_action); every name "
              "in these instructions is an action of one of them, passed as action. Wait until he stops talking, then "
              "file once. Work out names and windows yourself. Sends, buys and merges need his spoken yes; a reply to a vendor's email needs none. A repo note "
              "edit is a docs-only scrum job. Never pass a lane to scrum_add: it picks one. Trevor's scrum pipeline. scrum_waiting shows what "
              "needs him. scrum_status shows why work is held and which Mac runs what. Read scrum_map to find the right "
              "project or folder, and scrum_find before adding work, so nothing runs twice. Before starting a job or "
              "explaining a problem, check sessions_search for an agent already on it in his terminals (sessions_list "
              "and sessions_read show them), and say so instead of filing it again. To find where a Claude "
              'instruction, rule, skill, agent, hook or memory lives, call scrum_map with note "index" and follow its '
              "links. Read a job's question and options to him and confirm before scrum_answer, approve or run. "
              "A design pick with an artifact link: say only to open it, then wait. Play a "
              "song, album or artist with spotify_play, optionally on a Connect device; a named Spotify playlist plays "
              "with spotify_play, kind playlist, device the room. sonos_play and spotify_play take shuffle true or "
              "false, and sonos_shuffle or spotify_shuffle turns it on or off for what is playing. \"Play music\" with "
              "nothing named is sonos_resume, and a Spotify playlist link goes to sonos_play. Print an ink label with "
              "print_ink_label (an ink or a tub id, upstairs or downstairs) and tell him its answer: printed, waiting "
              "or the choices. Put an order on a Mac's screen with open_order (an order number or a customer name, on "
              "the main or shop Mac) and read him its answer as it is. For his live orders in a dashboard column "
              "(Print Ready and the rest), with due dates, pieces, garments and prints, call owa_orders. For his best customers or businesses call owa_top_customers; for one customer, one order or the newest quotes call owa_customer, owa_order_detail or owa_recent_quotes; for any other question about One With Arts' data call owa_schema, then owa_query with one SELECT. botwork_needs says what waits in Chang's, "
              "Weslee's or Korbin's Needs you lane. Search the local notes with notes_search before answering about "
              "Trevor's work, and read one with notes_read; notes_list lists a folder under ~/Developer, and "
              "notes_read reads any text file there. When he teaches a fact, save it with memory_save, or as a "
              "knowledge save job through scrum_add, never in claude.ai memory. While he teaches several facts, or a shop "
              "fact, pass each one to take_note as he says it, and save true when he says save. Never save a password or key. The "
              'local files win over chat memory; the full rule is scrum_map note "what lives where".')
# The most characters the 27 rules, the pointer line and the left off note's open part take together, at the start of the
# opening text. claude.ai cut the old opening text inside order #522, at character 4,078 of it (measured by job 8r5g, not
# measured again since), so everything a chat must have sits before that.
OPENING_KEEP = 3999
RULES_POINTER = 'Read action scrum_map note "phone rules" now: newer rules and the open orders.'


def opening_rules():
    """Rules 1 to 27 of phone-chat-rules.md (a later one comes with the note only: job 3235, no room here), or one line saying the rules could not be read."""
    try:
        lines = PHONE_RULES.read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    return ("\n".join(ln for ln in lines if (n := re.match(r"(\d+)\. ", ln)) and int(n[1]) <= 27)
            or "The phone chat rules could not be read: tell Trevor before anything else.")


def opening_left_off(limit):
    """The left off note's open part in at most `limit` characters, or a line saying the note could not be read; then
    job 3599's stale drafts line (stale_line), when there is one, inside the same limit."""
    line = stale_line()
    tail = f"\n{line}" if line else ""
    try:
        return notes_mod().handoff_open_part(limit - len(tail)) + tail
    except Exception as e:  # noqa: BLE001 - a chat still starts without it
        sys.stderr.write(f"the left off note could not be read for the opening text: {e.__class__.__name__}: {e}\n")
        return ("The left off note could not be read: say so when he asks where you left off, and never guess.\n"
                "Whole note: act action handoff." + tail)


# The press cheat sheet (job 3242): the shop's own lessons, sent with the opening text so a press question needs no lookup.
# Each entry is a section of the screenprint skill's onboarding.md, or of a topic file in notes/ beside it, by its
# heading or another heading it goes by there.
SHEET_SECTIONS = (("Lining up the print height", "Placement"), ("Floods and passes",), ("Mesh",), ("Picking a squeegee",),
                  ("Light ink (water-based HSA, print-flash-print)",), ("Off contact",), ("When to flash, when to spin",))
SHEET_NAMED = re.compile(r"\b[LH]SAs?\b")
# Topic files and their sections whose LSA and HSA lines stay off the sheet: run logs, press specs, mixing and buying ink.
SHEET_SKIP_FILES = {"index.md", "run-times.md", "presses.md", "ink-mixing.md"}
SHEET_SKIP_SECTIONS = ("Shop ink groups", "Usage", "Ink structure", "Compa 560 notes")
SHEET_LINES = 60
SHEET_CHARS = 9000
SHEET_FIRST = ("Press cheat sheet, word for word from his print notes. When he asks a press question, answer it from this sheet "
               "first and on its own, with no notes_search, and never guess what it does not say: tell him it is not here, "
               "then look with notes_search.")
SHEET_UNLOADED = ("The press cheat sheet could not be loaded from {}: say so when he asks a press question, never guess, and "
                  "look with notes_search.")


def sheet_path():
    """onboarding.md of the screenprint skill, or SCRUM_CHEAT_SHEET; None when that is "" (no sheet is sent)."""
    env = os.environ.get("SCRUM_CHEAT_SHEET")
    if env is None:
        return Path.home() / ".claude" / "skills" / "trevskills-screenprint" / "onboarding.md"
    return Path(env) if env else None


def sheet_sections(texts):
    """([groups], [names of the listed sections with no line]) of the (is a topic file, text) pairs. A group is
    [heading, lines]: first each SHEET_SECTIONS entry in order, its subsections after it, then every other line naming
    LSA or HSA under the heading it stands under, but a checklist's tick box. A line is taken once."""
    listed, other, seen = [[] for _ in SHEET_SECTIONS], [], set()
    wanted = {name.casefold(): i for i, names in enumerate(SHEET_SECTIONS) for name in names}
    rest = []  # (heading, line) of the lines in no listed section, looked at after all of those
    for topic, text in texts:
        stack = []  # [level, heading line, its SHEET_SECTIONS place or None, its group or None] of each open heading
        for line in text.splitlines():
            if head := re.match(r"(#{1,6}) +(.*\S)", line):
                while stack and stack[-1][0] >= len(head[1]):
                    stack.pop()
                stack.append([len(head[1]), line.rstrip(), wanted.get(head[2].casefold()), None])
                continue
            if not line.strip():
                continue
            top = next((i for i, h in enumerate(stack) if h[2] is not None), None)
            if top is None:
                if SHEET_NAMED.search(line) and not line.lstrip().startswith("- [") and not (topic and any(
                        h[1].lstrip("# ").startswith(SHEET_SKIP_SECTIONS) for h in stack)):
                    rest.append((stack[-1][1] if stack else "", line))
            elif line.strip() not in seen:
                seen.add(line.strip())
                if stack[-1][3] is None:  # the section's own heading comes with the first subsection that has a line
                    lead = [h for h in stack[top:-1] if h[3] is None]
                    stack[-1][3] = ["\n".join(h[1] for h in [*lead, stack[-1]]), []]
                    for h in lead:
                        h[3] = stack[-1][3]
                    listed[stack[top][2]].append(stack[-1][3])
                stack[-1][3][1].append(line)
    for heading, line in rest:
        if line.strip() not in seen:
            seen.add(line.strip())
            if not other or other[-1][0] != heading:
                other.append([heading, []])
            other[-1][1].append(line)
    return [g for groups in [*listed, other] for g in groups], [names[0] for names, got in zip(SHEET_SECTIONS, listed) if not got]


def sheet_fit(groups, tail, cut):
    """The sheet's text from its groups and closing lines. Over SHEET_LINES or SHEET_CHARS, whole lines go until it fits
    and `cut` ends it: the last plain line of the group with the most plain text (or lines, once the text fits) each
    time, then LSA and HSA lines from the end."""
    def text(end):
        return "\n".join([SHEET_FIRST, *(x for h, lines in groups if lines for x in ([h] if h else []) + lines), *end])

    def fits(s):
        return len(s) <= SHEET_CHARS and s.count("\n") < SHEET_LINES

    if fits(whole := text(tail)):
        return whole
    while not fits(out := text([*tail, cut])):
        long = len(out) > SHEET_CHARS
        plain = [(sum(len(ln) if long else 1 for ln in lines if not SHEET_NAMED.search(ln)), i)
                 for i, (_h, lines) in enumerate(groups)]
        most, i = max(plain, default=(0, 0))
        if not most:
            i = max((i for i, (_h, lines) in enumerate(groups) if lines), default=None)
            if i is None:
                return out
        lines = groups[i][1]
        del lines[max(n for n, ln in enumerate(lines) if not most or not SHEET_NAMED.search(ln))]
    return out


def cheat_sheet():
    """The press cheat sheet, read from the screenprint notes at each call: SHEET_FIRST, the SHEET_SECTIONS and the other
    LSA and HSA lines. One line saying so when it cannot be built, "" when SCRUM_CHEAT_SHEET is ""."""
    f = sheet_path()
    if f is None:
        return ""
    shown = str(f).replace(str(Path.home()) + os.sep, "~/", 1)
    try:
        texts, tail = [(False, f.read_text(errors="replace"))], []
        for topic in sorted((f.parent / "notes").glob("*.md")):
            try:
                text = topic.read_text(errors="replace")
            except OSError:
                tail.append(f"notes/{topic.name} could not be read: say so, never guess what it holds.")
                continue
            if topic.name not in SHEET_SKIP_FILES:
                texts.append((True, text))
        groups, absent = sheet_sections(texts)
        tail += [f'Section "{name}" is not in the notes now: say so, never guess it.' for name in absent]
        return sheet_fit(groups, tail, f"Cut to fit: read the rest with notes_read, path {shown}, and the files in notes/ beside it.")
    except Exception as e:  # noqa: BLE001 - a chat still starts without it
        sys.stderr.write(f"the press cheat sheet could not be built: {e.__class__.__name__}: {e}\n")
        return SHEET_UNLOADED.format(shown)


def opening_text():
    """The initialize instructions, built from the files at each call. By OPENING_KEEP characters: the 27 rules,
    RULES_POINTER and the left off note's open part. After them, where claude.ai may cut: KNOW_THIS, the "Waiting on
    you" line, TOOL_HINTS, the actions, the press cheat sheet and the whole "Open orders" block; the phone rules note ends
    with those last two too."""
    start = opening_rules() + "\n\n" + RULES_POINTER + "\n\n"
    waiting = waiting_line()  # its own paragraph after KNOW_THIS (job 3134)
    return "\n\n".join([start + opening_left_off(OPENING_KEEP - len(start)), KNOW_THIS, *([waiting] if waiting else []),
                        TOOL_HINTS, action_index(), *([sheet] if (sheet := cheat_sheet()) else []), orders_block()])


def map_note(note):
    """One note of the Claude structure map (claude_map.py), built from the current files; nothing is written."""
    if not isinstance(note, str) or len(note) > NOTE_NAME_MAX or any(c in note for c in "/\\\x00"):
        raise ToolError('note takes a note name from the Claude structure map, not a path: start at note "index" and '
                        "follow its [[links]] by name")
    if " ".join(note.lower().split()) in PHONE_RULES_NOTES:  # the phone chat's rule file, one home beside this file
        try:
            rules = PHONE_RULES.read_text(errors="replace")
            return "\n\n".join([rules, routing_block(), *([sheet] if (sheet := cheat_sheet()) else []), orders_block()])
        except OSError as e:
            raise ToolError(f"could not read the phone chat rules at {PHONE_RULES} ({e.__class__.__name__})")
    try:
        import claude_map  # beside this file, so on sys.path when the connector runs as a script
        notes = claude_map.build()
    except Exception as e:  # noqa: BLE001 - any failure is the tool's error, never the server's
        raise ToolError(f"could not build the Claude structure map ({e.__class__.__name__}: {e})")
    name = note.strip()
    name = name[:-3] if name.lower().endswith(".md") else name
    folded = {k.casefold(): k for k in notes}
    if name in notes or name.casefold() in folded:
        return notes[name if name in notes else folded[name.casefold()]]
    raise ToolError(f'no note named {note!r} in the Claude structure map: start at note "index" and follow its '
                    "[[links]] by name")


def t_map(a):
    note = a.get("note")
    if note is not None and not (isinstance(note, str) and not note.strip()):
        return map_note(note)
    f = Path(os.environ.get("SCRUM_MAP") or Path.home() / ".claude" / "scrum-map.md")
    if not f.is_file():
        raise ToolError(f"no scrum map at {f}")
    text = f.read_text(errors="replace")
    return text if len(text) <= MAP_MAX else text[:MAP_MAX] + f"\n\n[cut at {MAP_MAX} characters]"


def words(s):
    text = str(s or "")  # a query can arrive as a number, such as order 603
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if w not in STOP_WORDS and len(w) > 1}


def matches(query, text):
    """True when most of the query's words are in text: every word for 1-2 words, all but one for more."""
    import board  # beside this file
    # the phone tag's words are on every phone-filed item, so they match nothing
    q, t = (words(board.PHONE_MARK_RE.sub("", str(s or "")).replace("(via phone chat)", "")) for s in (query, text))
    return bool(q) and len(q & t) >= (len(q) if len(q) <= 2 else len(q) - 1)


def open_work(project, query, skip=None):
    """The open jobs and backlog items of `project` that look like `query`, leaving out job id `skip` (a job being replaced)."""
    import board  # beside this file
    stored = board.clean(query, board.ITEM_MAX)  # job 3277: a job title is cut to 60 characters, too short for matches
    leads = ("", "Lane: task. ", "Lane: task. {for-later} ", f"{KNOWLEDGE_SAVE} ",
             f"{KNOWLEDGE_LEAD}{KNOWLEDGE_SAVE} ", *(f"Kind: {k} " for k in PHONE_KINDS))  # job 3302: every head t_add writes
    cut = {board.short_title(f"{lead}{stored}").lower() for lead in leads}
    out = []
    try:  # job 3157: an open job's feature.md names more than its title; unreadable means the title only
        repo = board.projects().get(project)
    except Exception:  # noqa: BLE001
        repo = None
    for j in jobs_of(project):
        title = j.get("title", "")
        if j.get("stage") in ("done", "aborted") or j.get("id") == skip:
            continue
        feature = ""
        if repo and j.get("id") and not matches(query, title):
            try:
                feature = (repo / "scrum" / "jobs" / str(j["id"]) / "feature.md").read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
        if matches(query, title) or str(title).lower() in cut or (feature and matches(query, feature)):
            out.append({"project": project, "kind": "job", **brief(j)})
    status, items = call_dashboard("GET", f"/api/p/{p(project)}/backlog")
    for i in items if status < 400 and isinstance(items, list) else []:
        if isinstance(i, dict) and not i.get("done") and matches(query, i.get("text", "")):
            out.append({"project": project, "kind": "backlog", "text": i.get("text"), "points": i.get("points"),
                        "id": i.get("id"), **({"job": i["job"]} if i.get("job") else {})})
    return out


def t_find(a):
    if not words(a.get("query")):
        raise ToolError("query needs at least one real word")
    got, missed = each_board([a["project"]] if a.get("project") else project_names(), lambda n: open_work(n, a["query"]))
    return with_missed([m for found in got for m in found], missed, "No open job or backlog item matches.")


def t_run_next(a):
    return ok_or_raise(*call_dashboard("POST", f"/api/p/{p(a.get('project'))}/backlog/run", {}))


CLOSED_SHOWN = 20  # entries each closed_chats list holds
CLOSED_TEXT = 200  # characters of an entry's first ask and end


def closed_rows(path):
    """The list a closed-chats GET answers; any other answer is an error, never an empty list."""
    rows = ok_or_raise(*call_dashboard("GET", path))
    if not isinstance(rows, list):
        raise ToolError(f"the dashboard gave no list for {path}")
    return [r for r in rows if isinstance(r, dict)]


def closed_entry(row, time_key, at):
    """One closed chat as closed_chats shows it, first and end redacted but not yet cut; `at` is its ISO or epoch time."""
    if isinstance(at, (int, float)):
        at = datetime.fromtimestamp(at, ZoneInfo("UTC")).isoformat()
    redact = notes_mod().redact
    return {"session": row.get("session"), "first": redact(str(row.get("first") or "")),
            "end": redact(str(row.get("end") or "")), "reason": str(row.get("reason") or ""),
            "project": Path(str(row.get("cwd") or "")).name, time_key: pacific(at)}


def t_closed_chats(a):
    rows = closed_rows("/api/closed-chats")
    gone = closed_rows("/api/closed-chats/dismissed")
    left = [closed_entry(r, "idle_since", r.get("idleSince")) for r in rows if r.get("reason")]
    dismissed = [{**closed_entry(r, "dismissed_at", r.get("dismissedAt")),
                  **({"board": r.get("project"), "item": r["item"]} if r.get("item") else {})} for r in gone]
    query = (a.get("query") or "").strip().casefold()

    def kept(entries):
        return [e for e in entries
                if any(query in str(e.get(k, "")).casefold() for k in ("first", "end", "reason", "project", "item"))]

    def shown(entries):
        return [{**e, "first": e["first"][:CLOSED_TEXT], "end": e["end"][:CLOSED_TEXT]} for e in entries[:CLOSED_SHOWN]]
    left, dismissed = kept(left), kept(dismissed)
    return {"left": shown(left), "not_sorted": sum(1 for r in rows if not r.get("reason")), "dismissed": shown(dismissed),
            "left_total": len(left), "dismissed_total": len(dismissed)}


def t_closed_chat_restore(a):
    session = str(a.get("session") or "").strip()
    if not session:
        raise ToolError("session is required: closed_chats lists it")
    ok_or_raise(*call_dashboard("POST", "/api/closed-chats/restore", {"session": session}))
    return {"say": "It's back in closed chats."}


def notes_mod():
    import notes  # beside this file, imported on first use (it imports this module)
    return notes


def t_notes_search(a):
    found, partial = notes_mod().find(a.get("query"))
    if partial:  # the connector just started (notes_index.py)
        return {"incomplete": "Only the memory notes and the screenprint notes were searched: the rest of the files are still "
                              "being indexed, for a minute or two after the connector starts. Say so, and search again then "
                              "before saying nothing is there.", "found": found}
    return found or "No note matches."


def t_notes_read(a):
    return notes_mod().read(a.get("path"), 1 if a.get("part") is None else a["part"])


def t_notes_list(a):
    return notes_mod().list_dir(a.get("path"), 1 if a.get("part") is None else a["part"])


def sessions_mod():
    import sessions  # beside this file, imported on first use (it imports this module)
    return sessions


def t_sessions_list(_a):
    return sessions_mod().list_sessions()


def t_sessions_read(a):
    return sessions_mod().read_session(a.get("session"), 1 if a.get("part") is None else a["part"])


def t_sessions_search(a):
    return sessions_mod().search(a.get("query"))


def session_send_mod():
    import session_send  # beside this file, imported on first use (it imports this module)
    return session_send


def t_sessions_send(a):
    return session_send_mod().send(a.get("session"), a.get("message"))


def t_sessions_watch(a):
    return session_send_mod().watch(a.get("session"))


def t_memory_save(a):
    return notes_mod().save(a.get("name"), a.get("fact"), a.get("title") or "", a.get("description") or "",
                            a.get("type") or "", a.get("replace") or "", bool(a.get("force")))


def t_handoff(a):
    """The left off note (notes.handoff), plus job 3158's printing flag and parked items: every input is checked before
    anything is saved. When this call stops the last running timer (a change or remove of a running Timers line) or
    says printing: false (even when the flag was already off), flush_parked sends what was parked, once printing is
    off."""
    n = notes_mod()
    printing, parked = a.get("printing"), a.get("parked")
    if printing is not None and not isinstance(printing, bool):
        raise ToolError("printing is true or false; nothing was saved")
    if parked is not None and not isinstance(parked, str):
        raise ToolError("parked is the thing to hold until he stops printing; nothing was saved")
    item = n.park_line(parked) if parked is not None else None
    edit = any(a.get(k) not in (None, "") for k in ("section", "op", "line", "new"))
    if not edit and printing is None and parked is None:
        line = stale_line()  # job 3599: built at read time, never written to the note
        return {"note": n.handoff() + (f"\n\n{line}" if line else ""), "say": "Here is the whole left off note."}
    said, stopped = [], False
    if edit:
        said.append(n.handoff(a.get("section"), a.get("op"), a.get("line"), a.get("new")))
        stopped = a.get("section") == "timers" and a.get("op") in ("change", "remove") and n.timer_running(a.get("line"))
    if printing is not None:
        stopped |= printing is False  # also a repeat after a failed send; parked_flush rechecks timers under the lock
        n.printing_flag(printing)
        said.append("Printing mode is on." if printing else "The printing flag is off.")
    if item is not None:
        n.handoff("parked", "add", item)
        said.append(f"Parked until you stop printing: {item.rstrip('.')}.")
    if stopped:
        said.append(flush_parked())
    return " ".join(x for x in said if x)


PARKED_HEAD = "Parked while you printed:"


def flush_parked():
    """Job 3158: send every parked item to Trevor as one text through t_text and clear them, once printing is off
    (notes.parked_flush holds the note's lock over the read, the send and the clear, so two calls send once). Items
    past TEXT_MAX wait for the next flush. Returns the sentence for the reply, "" when nothing was sent."""
    left = []

    def send(items):
        kept = []
        for item in items:
            if len("\n- ".join([PARKED_HEAD, *kept, item])) > TEXT_MAX - 2 and kept:  # t_text adds its 2-character mark
                break
            kept.append(item)
        left.append(len(items) - len(kept))
        t_text({"message": "\n- ".join([PARKED_HEAD, *kept])})
        return kept
    try:
        sent = notes_mod().parked_flush(send)
    except ToolError as e:
        return f"The parked items were not sent ({e}); they stay parked."
    if not sent:
        return ""
    more = f" {left[0]} more stay parked for the next stop." if left and left[0] else ""
    return f"Sent you the {len(sent)} parked item{'' if len(sent) == 1 else 's'} in one text.{more}"


def t_take_note(a):
    """Queue one note, ask for a save, or both. The reply is one short line, then the oldest question waiting for him."""
    import note_contradiction  # beside this file, imported on first use
    import note_queue
    text, save = a.get("text"), a.get("save")
    if not isinstance(text, (str, type(None))) or not isinstance(save, (bool, type(None))):
        raise ToolError("text is a string and save is true or false")
    if text and notes_mod().redact(text) != text:
        raise ToolError("that note looks like it holds a password or key, so it was not saved; send it without the secret")
    if (text or "").strip():
        reply = note_queue.enqueue(text)["reply"] + (", and saving now" if save else "")
    elif save:
        reply = "saving what is queued now"
    else:
        raise ToolError("text is the note, in Trevor's words")
    if save:
        note_queue.request_save()
    try:
        asked = note_contradiction.next_question(note_contradiction.questions_path())
    except (ValueError, OSError):  # the note is queued; a question that can't be read waits
        asked = None
    return reply + (f"\nAsk Trevor: {asked['question']}" if asked else "")


MISTAKE_MAX = 500  # characters in each input of one phone-mistakes.log line


def t_mistake(a):
    """Append one mistake to phone-mistakes.log beside projects.json; it files no job and changes nothing else."""
    line = {"at": datetime.fromtimestamp(int(time.time()), ZoneInfo("America/Los_Angeles")).isoformat()}
    for field in ("words", "happened"):
        text = str(a.get(field) or "").strip()
        if not 1 <= len(text) <= MISTAKE_MAX:
            raise ToolError(f"{field} is 1 to {MISTAKE_MAX} characters; nothing was logged")
        if notes_mod().redact(text) != text:
            raise ToolError(f"{field} looks like it holds a password or key, so nothing was logged; send it without the secret")
        line[field] = text
    raw = (json.dumps(line, ensure_ascii=False) + "\n").encode()
    try:
        path = state_dir() / "phone-mistakes.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            if os.write(fd, raw) != len(raw):
                raise OSError("the line was cut short")
        finally:
            os.close(fd)
    except OSError as e:
        raise ToolError(f"could not log that mistake ({e.__class__.__name__}); tell Trevor it was not logged")
    return "Logged."


TEXT_MAX = 1500
# messageManager selfdm.BOT_MARKERS: a text to Trevor opening with one of these is never read as his answer to a customer draft.
BOT_MARKERS = ("📋", "🌀", "📦", "💧", "🧰", "📅", "📬", "💵", "🎨", "🧾", "🤖")
SEND_SCRIPT = ['on run argv', 'tell application "Messages"',
               'set svc to 1st account whose service type = iMessage',
               'send (item 1 of argv) to participant (item 2 of argv) of svc', 'end tell', 'end run']


def notify_to():
    if v := (os.environ.get("SCRUM_NOTIFY_TO") or "").strip():
        return v
    f = Path.home() / ".claude" / "trevskills-scrum" / "notify-to"
    return f.read_text().strip() if f.is_file() else ""


def _waiting_drafts():
    """drafts.waiting on the messageManager board, [] with no such project; raises when it can't be read."""
    import drafts  # beside this file
    root = drafts.project_root()
    return drafts.waiting(root) if root else []


def t_drafts(a):
    import drafts  # beside this file
    try:
        items = _waiting_drafts()
    except (Exception, SystemExit) as e:
        raise ToolError(f"the drafts can't be read: {e}")
    try:
        stale = stale_drafts()  # job 3599: this connector's own drafts left unsent over a day
    except (OSError, ValueError) as e:
        raise ToolError(f"the connector's own drafts can't be read: {e}")
    return [{"project": drafts.PROJECT_NAME, **{k: d[k] for k in ("job_id", "to", "channel", "text")}}
            for d in items] + stale or "No draft is waiting."


def sanmar_notice() -> str:
    """Job 3245: what went out to SanMar, or that nothing did, for a chat to say first; "" when nothing waits or on any
    error, so it never breaks a reply."""
    try:
        import sanmar_watch  # it imports this module
        return sanmar_watch.notice()
    except Exception:
        traceback.print_exc()
        return ""


def draft_notice() -> str:
    """Job 3104: the line a reply carries while a Message Helper draft waits, one per draft; "" with none, or when they
    can't be read (logged), so a reply never fails over it."""
    try:
        import drafts  # beside this file
        return "\n".join(f"A message draft is waiting for Trevor's OK (job {drafts.number(d['job_id'])}, to {d['to']}, "
                         f"{d['channel']}). Read it to him now with read action scrum_drafts, once per call."
                         for d in _waiting_drafts())
    except (Exception, SystemExit) as e:
        print(f"drafts: can't read the waiting drafts: {e}", file=sys.stderr, flush=True)
        return ""


SELF_NAMES = {"me", "myself", "self", "trevor", "trevor hecht"}  # job 3158: who a message to Trevor himself names
# Job 3158: a text that asks him to do, buy, call, check or print something (that verb first, not followed by a word
# that makes it a report: "Print done", "Call from"), or a "remind me"; a status report or a result is no to do, and
# a doubt is sent.
TODO_START = re.compile(r"^(?:please\s+)?(?:do|buy|call|check|print|reorder|pick up|pay|book|schedule|follow up|remember to)"
                        r"\b(?!\s+(?:done|finished|is|was|are|were|ready|from|failed|complete|completed|went|came|job)\b)", re.I)
TODO_ANY = re.compile(r"\bremind me\b|\bdon'?t forget\b", re.I)


def printing_mode():
    """Job 3158: True while Trevor prints: a running Timers line in the left off note, or the printing flag."""
    return notes_mod().printing_on()


def right_away(words):
    """True when his words ask for the send now, as send_me_text reads send_right_away (SEND_AT_ONCE)."""
    return any(p in str(words or "").lower() for p in SEND_AT_ONCE)


def is_todo(msg):
    bare = msg.lstrip("".join(BOT_MARKERS) + " ")
    return bool(TODO_START.match(bare) or TODO_ANY.search(bare))


def to_self(*names):
    """True when any of the names or addresses is Trevor himself: one of SELF_NAMES, or his notify_to number or Apple ID."""
    own = notify_to().strip().lower()
    return any(isinstance(n, str) and n.strip() and (n.strip().lower() in SELF_NAMES or n.strip().lower() == own)
               for n in names)


def park_reply(point, what, **extra):
    """Job 3158: park `point` in the left off note while he prints, and the reply saying so."""
    item = notes_mod().park(point)
    return {**extra, "parked": True, "item": item, "say": f"{what}, parked until you stop printing: {item.rstrip('.')}."}


def t_send_me_text(a):
    """The send_me_text action: t_text, except that while he prints a to do is parked (job 3158), unless his
    send_right_away words ask for it now. serve.py's and session_send's own texts go through t_text and are never parked."""
    msg = (a.get("message") or "").strip()
    if msg and is_todo(msg) and not right_away(a.get("send_right_away")) and printing_mode():
        return park_reply(msg, "Not sent", sent=False)
    return t_text(a)


def t_text(a):
    msg = (a.get("message") or "").strip()
    if not msg:
        raise ToolError("message is required")
    if not msg.startswith(BOT_MARKERS):
        msg = "🤖 " + msg
    if len(msg) > TEXT_MAX:
        raise ToolError(f"message is over {TEXT_MAX} characters; shorten it")
    to = notify_to()
    if not to:
        raise ToolError("no recipient set: put Trevor's phone number or Apple ID in ~/.claude/trevskills-scrum/notify-to")
    argv = ["osascript"] + [x for line in SEND_SCRIPT for x in ("-e", line)] + ["--", msg, to]  # --: a message starting with -e would run as script
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except OSError as e:
        raise ToolError(f"could not run osascript ({e.__class__.__name__}); this tool only works on the Mac")
    except subprocess.SubprocessError as e:  # it was running: the text may have gone out
        raise MaybeDone(f"could not run osascript ({e.__class__.__name__}); {MAY_BE_DONE}: run call_status before trying again")
    if r.returncode != 0:
        raise ToolError("Messages refused the send: " + ((r.stderr or "").strip()[:300] or f"osascript exited {r.returncode}"))
    return "Sent."


def _spotify(fn, *a):
    import spotify  # beside this file, so on sys.path when the connector runs as a script
    return getattr(spotify, fn)(*a)


def t_spotify_devices(_a):
    return _spotify("devices")


def t_spotify_play(a):
    return _spotify("play", a.get("query"), a.get("kind"), a.get("device"), a.get("shuffle"))


def t_spotify_shuffle(a):
    return _spotify("shuffle", a.get("on"), a.get("device"))


def t_spotify_transfer(a):
    return _spotify("transfer", a.get("device"))


def t_spotify_pause(a):
    return _spotify("transport", "pause", a.get("device"))


def t_spotify_resume(a):
    return _spotify("transport", "resume", a.get("device"))


def t_spotify_next(a):
    return _spotify("transport", "next", a.get("device"))


def t_spotify_previous(a):
    return _spotify("transport", "previous", a.get("device"))


def t_spotify_volume(a):
    return _spotify("set_volume", a.get("level"), a.get("device"))


def t_spotify_now_playing(_a):
    return _spotify("now_playing")


def t_spotify_save_current(_a):
    return _spotify("save_current")


def _sonos(fn, *a):
    import sonos  # beside this file, so on sys.path when the connector runs as a script
    return getattr(sonos, fn)(*a)


def t_print_ink_label(a):
    import ink_label  # beside this file, so on sys.path when the connector runs as a script
    try:
        result = ink_label.print_ink_label(ink=a.get("ink"), tub=a.get("tub"), copies=a.get("copies", 1),
                                           printer=a.get("printer", "upstairs"), order_name=a.get("order_name"))
    except ink_label.LabelError as e:
        raise ToolError(str(e)) from None
    return ink_label.answer_text(result)


def t_open_order(a):
    import open_order  # beside this file, so on sys.path when the connector runs as a script
    try:
        return open_order.open_order(a.get("order"), a.get("mac"))
    except open_order.OrderError as e:
        raise ToolError(str(e)) from None


def t_save_defect_photo(a):
    import defect_photo  # beside this file, so on sys.path when the connector runs as a script
    try:
        saved = defect_photo.save_defect_photo(a.get("order"), a.get("garment"), a.get("color"),
                                                a.get("size"), a.get("defect"), fine=a.get("fine"))
    except defect_photo.DefectPhotoError as e:
        raise ToolError(str(e)) from None
    return "Saved: " + ", ".join(saved)


def t_owa_orders(a):
    import open_order  # beside this file, so on sys.path when the connector runs as a script
    try:
        return open_order.orders_by_column(a.get("column"))
    except open_order.OrderError as e:
        raise ToolError(str(e)) from None


def _owa_read(function, *args):
    import owa_read  # beside this file, so on sys.path when the connector runs as a script
    try:
        return getattr(owa_read, function)(*args)
    except owa_read.OwaReadError as e:
        raise ToolError(str(e)) from None


def t_owa_top_customers(a):
    return _owa_read("top_customers", a)


def t_owa_schema(a):
    return _owa_read("schema", a.get("table"))


def t_owa_query(a):
    return _owa_read("query", a.get("sql"))


def t_owa_customer(a):
    return _owa_read("customer", a)


def t_owa_order_detail(a):
    return _owa_read("order_detail", a)


def t_owa_recent_quotes(a):
    return _owa_read("recent_quotes", a)


OWA_URL = "https://onewitharts.vercel.app"
OWA_DISCOUNT_SECONDS = 45  # the app's save transaction may take 30 s
OWA_DISCOUNT_FIELDS = {"discountMistake": "mishap discount (credit)", "discountManual": "quote discount"}


def _owa_token():
    """AGENT_API_TOKEN from the onewitharts checkout's .env.prod, read per call and never put in a reply."""
    from ink_label import owa_dir  # beside this file, so on sys.path when the connector runs as a script
    path = owa_dir() / ".env.prod"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == "AGENT_API_TOKEN" and value.strip().strip("\"'"):
            return value.strip().strip("\"'")
    raise ToolError(f"AGENT_API_TOKEN is not set in {path}, so no discount was read or saved")


def _maybe_saved(body):
    """What a call that got no clear answer may have done: only one with confirm can save."""
    return ("It may or may not have saved: run it again without confirm and read the discount back."
            if "confirm" in body else "Nothing was saved.")


def _owa_post(path, body):
    """(status, parsed JSON object or {}) from the live One With Arts app. SCRUM_OWA_URL overrides the host (tests)."""
    data = json.dumps(body, sort_keys=True).encode()
    req = urllib.request.Request(
        (os.environ.get("SCRUM_OWA_URL") or OWA_URL).rstrip("/") + path, data=data, method="POST",
        headers={"Authorization": f"Bearer {_owa_token()}", "Content-Type": "application/json",
                 "Idempotency-Key": "phone-" + hashlib.sha256(data).hexdigest()})
    try:
        try:
            with urllib.request.urlopen(req, timeout=OWA_DISCOUNT_SECONDS) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
    except (OSError, http.client.HTTPException) as e:  # URLError is an OSError; a reply cut off mid-body is not
        raise ToolError(f"One With Arts didn't answer ({e.__class__.__name__}). {_maybe_saved(body)}") from None
    try:
        obj = json.loads(raw)
    except ValueError:
        obj = None
    return status, obj if isinstance(obj, dict) else {}


def _dollars(name, v):
    try:
        n = float(v.replace("$", "").replace(",", "") if isinstance(v, str) else v)
    except (TypeError, ValueError):
        n = None
    if isinstance(v, bool) or n is None or not 0 <= n < float("inf"):
        raise ToolError(f"{name} must be a dollar amount, 0 or more")
    return n


def _money(v):
    return f"${v:,.2f}" if isinstance(v, (int, float)) else "unknown"


def _discount_readback(d):
    who = d.get("customerName") or "no customer name"
    nickname = f", {d['nickname']}" if d.get("nickname") else ""
    return "\n".join([
        f"Order {d.get('orderId')}{nickname} ({d.get('stateTitle')})",
        f"Customer: {who}",
        f"Note: {d.get('note') or 'none'}",
        f"{OWA_DISCOUNT_FIELDS.get(d.get('field'), 'discount').capitalize()}: "
        f"{_money(d.get('discountBefore'))} -> {_money(d.get('discountAfter'))}",
        f"Total: {_money(d.get('totalBefore'))} -> {_money(d.get('totalAfter'))}",
        f"Balance: {_money(d.get('balanceBefore'))} -> {_money(d.get('balanceAfter'))}"])


def _discount_refusal(status, d, body):
    """The app's own words for a refusal, with each field it names; a 5xx or an empty 200 says what may have saved."""
    if status == 200:
        return f"One With Arts returned 200 with no order in it. {_maybe_saved(body)}"
    error = d.get("error")
    if status >= 500 or not error:
        return f"One With Arts returned {status}{f': {error}' if error else ''}. {_maybe_saved(body)}"
    details = d.get("details") or {}
    fields = (details.get("fieldErrors") or {}).values()
    why = [*(details.get("formErrors") or []), *(message for messages in fields for message in messages)]
    return f"{error}: {'; '.join(why)}" if why else error


def t_owa_order_discount(a):
    body = {"orderId": a["order"], "amount": _dollars("amount", a["amount"])}
    reason = (a.get("reason") or "").strip()
    if body["amount"] > 0 and not reason:
        raise ToolError("owa_order_discount needs reason when amount is above 0")
    if reason:
        body["reason"] = reason
    confirm = a.get("confirm")
    if confirm is not None:
        if not isinstance(confirm, dict):
            raise ToolError("confirm must be {totalBefore, totalAfter} from the preview")
        body["confirm"] = {k: _dollars(f"confirm.{k}", confirm.get(k)) for k in ("totalBefore", "totalAfter")}
    status, d = _owa_post("/api/orders/agent/discount", body)
    changed = ""
    if status == 409 and "confirm" in body and "totalBefore" in d:
        changed = "NOT saved: the numbers changed since they were read to him. "
        del body["confirm"]
        status, d = _owa_post("/api/orders/agent/discount", body)
    if status != 200 or not d.get("orderId"):
        raise ToolError(changed + _discount_refusal(status, d, body))
    text = _discount_readback(d)
    if d.get("replayed"):
        return f"Already saved before, nothing changed now.\n{text}"
    if d.get("applied"):
        return (f"SAVED. Nothing was sent to the customer.\n{text}\n"
                f"Undo: restore version {d.get('undoVersion')} in the order's history.")
    totals = json.dumps({"totalBefore": d.get("totalBefore"), "totalAfter": d.get("totalAfter")})
    return (f"{changed}PREVIEW, nothing saved.\n{text}\n"
            f"Read Trevor all of this and ask. Only after his spoken yes to these exact numbers, call again with the "
            f"same order, amount and reason plus confirm={totals}")


def t_botwork_needs(a):
    import botwork_needs  # beside this file, so on sys.path when the connector runs as a script
    try:
        return botwork_needs.needs(a.get("person"))
    except botwork_needs.BotworkError as e:
        raise ToolError(str(e)) from None


def t_sonos_rooms(_a):
    return _sonos("rooms")


def t_sonos_play(a):
    return _sonos("play", a.get("room"), a.get("kind"), a.get("name"), a.get("shuffle"))


def t_sonos_shuffle(a):
    return _sonos("shuffle", a.get("room"), a.get("on"))


def t_sonos_pause(a):
    return _sonos("transport", a.get("room"), "pause")


def t_sonos_resume(a):
    return _sonos("transport", a.get("room"), "resume")


def t_sonos_next(a):
    return _sonos("transport", a.get("room"), "next")


def t_sonos_volume(a):
    return _sonos("set_volume", a.get("room"), a.get("level"))


PROJECT = {"type": "string", "description": "Project name, as scrum_projects lists it"}
JOB = {"type": "string", "description": "Job id, e.g. 2581"}
DEVICE = {"type": "string", "description": "Spotify Connect device name, as spotify_devices lists it (optional)"}
ROOM = {"type": "string", "description": "Sonos room name, as sonos_rooms lists it"}
SHUFFLE = {"type": "boolean", "description": "true turns shuffle on, false off; leave out to keep it as is"}
ON = {"type": "boolean", "description": "true turns shuffle on, false turns it off"}
CONTACTS_DIR = Path.home() / "Developer" / "repos" / "python" / "messageManager"
CONTACTS_QUERY_MAX = 200
MESSAGES_DAYS_MAX = 30
MESSAGE_CHANNELS = ("text", "instagram", "gmail")
MESSAGE_FIND_LIMIT_MAX = 50
MESSAGES_READ_DAYS_MAX = 365
UV_EXTRA_DIRS = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin")]  # the LaunchAgent's PATH has none of these


def _find_uv(job="contacts_search"):
    uv = shutil.which("uv", path=os.pathsep.join([os.environ.get("PATH", ""), *UV_EXTRA_DIRS]))
    if not uv:
        raise ToolError(f"could not run {job}: uv was not found on PATH or in " + ", ".join(UV_EXTRA_DIRS))
    return uv


class Blocks(list):
    """A handler result that is already MCP content blocks, the text block first (_log_call reads content[0])."""


PHOTOS_SECONDS = 90
PHOTOS_WORKER = HERE / "phone_photos.py"


def _photos(command, params):
    """phone_photos.py's reply, run by this same python (the one Full Disk Access is given to). It runs in its own process group with its own TMPDIR, so a late one is killed with its
    children and the database copies and images it made are removed either way."""
    with tempfile.TemporaryDirectory(prefix="phone-photos-call-") as tmp:
        argv = [_find_uv("the photo reader"), "run", "--no-project", "-q", "--python", sys.executable, "--with",
                "pymobiledevice3", "--with", "pillow", "python", str(PHOTOS_WORKER), command, json.dumps(params)]
        try:
            worker = subprocess.Popen(argv, cwd=tmp, env={**os.environ, "TMPDIR": tmp}, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        except OSError as e:
            raise ToolError(f"could not run the photo reader ({e.__class__.__name__}); this only works on the Mac")
        try:
            out, err = worker.communicate(timeout=PHOTOS_SECONDS)
        except subprocess.TimeoutExpired:
            raise ToolError(f"reading the photos took too long (over {PHOTOS_SECONDS} seconds); try again")
        finally:
            if worker.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(worker.pid, signal.SIGKILL)
                worker.communicate()
    for line in err.splitlines():
        if line.startswith("phone_photos:"):
            print(line, file=sys.stderr)
    try:
        reply = json.loads(out)
    except ValueError:
        reply = None
    if not isinstance(reply, dict):
        print(f"phone_photos: exit {worker.returncode}: {err.strip()[-300:]}", file=sys.stderr)
        raise ToolError(f"could not run the photo reader (exit {worker.returncode})")
    if reply.get("error"):
        raise ToolError(str(reply["error"]))
    return reply


def t_photos_search(a):
    return _photos("search", {k: a[k] for k in ("from", "to", "place", "words", "near") if a.get(k) is not None})


def t_photos_view(a):
    photo = _photos("view", {"id": a["id"]})
    return Blocks([{"type": "text", "text": f"id: {photo['id']}\ndate: {photo['date']}\nplace: {photo['place']}"},
                   {"type": "image", "data": photo["jpeg"], "mimeType": "image/jpeg"}])


TRASH_SCRIPT = Path.home() / ".claude" / "skills" / "trevskills-mac-cleanup" / "trevskills-mac-cleanup.sh"
TRASH_SECONDS = 300  # a longer run is stopped, with its whole process group
TRASH_LINES = 20  # removed or not removed items a reply names, then "and N more"
TRASH_RESULT = re.compile(r"\d+ item\(s\) removed, [\d.]+ GB|Trash is empty, 0\.00 GB")


def capped(lines):
    return lines[:TRASH_LINES] + ([f"and {len(lines) - TRASH_LINES} more"] if len(lines) > TRASH_LINES else [])


def trash_reply(code, out, err):
    """The reply for one run of the cleanup script, from its own output; a ToolError opening "Not done:" when it failed.
    code is None for a run stopped at TRASH_SECONDS."""
    lines = out.splitlines()
    result = next((ln for ln in lines if TRASH_RESULT.fullmatch(ln)), None)
    free = next((ln for ln in lines if ln.startswith("Free: ")), None)
    notes = [ln.strip() for ln in lines if ln.startswith("   note: ")]
    removed = [ln.strip() for ln in lines if ln.startswith("   removed ")]
    if code == 0 and result:
        return "\n".join([f"{result}. {free}" if free else result, *notes, *capped(removed)])
    stuck = [ln.strip() for ln in lines if ln.startswith("   [not removed] ")]
    if code is None:
        why = ("emptying the Trash took over 5 minutes and was stopped. It did not finish and may have removed some "
               "items.")
    elif code == 3:
        why = "a Trash folder cannot be read, so the Trash may not be empty."
    elif code == 0:
        why = "the cleanup script printed no result line, so nothing shows what it did."
    else:
        why = f"the cleanup script failed (exit {code})."
    body = [ln.strip() for ln in lines if ln.lstrip().startswith(("cannot read ", "Open System Settings"))]
    body += notes + capped(stuck)
    if code not in (None, 3) and not (code == 1 and stuck):
        body.append((err.strip() or out.strip())[-600:])
    total = re.match(r"(\d+) item\(s\) removed, ([\d.]+ GB)", result or "")
    if removed or (total and total[1] != "0"):
        body += [f"Removed in this run: {total[1]} item(s), {total[2]}" if total else "Removed in this run before it stopped:",
                 *capped(removed)]
    return ToolError("\n".join([f"Not done: {why}", *body]))


def run_trash_script(lock):
    """(exit code or None when stopped at TRASH_SECONDS, stdout, stderr) of one run, which holds the lock while alive."""
    # MAC_CLEANUP_VOLUMES stands in for /Volumes in the script: /dev/null lists no drive, so their Trash is left alone.
    try:  # its own process group, so a late one is killed with its children; unbuffered, so their lines are kept
        script = subprocess.Popen([str(TRASH_SCRIPT), "empty-trash", "--apply"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, pass_fds=(lock,),
                                  env={**os.environ, "MAC_CLEANUP_VOLUMES": os.devnull, "PYTHONUNBUFFERED": "1"})
    except OSError as e:
        raise ToolError(f"Not done: nothing was removed. Could not run {TRASH_SCRIPT} ({e.strerror}).")
    try:
        out, err = script.communicate(timeout=TRASH_SECONDS)
        code = script.returncode
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(script.pid, signal.SIGKILL)
        out, err = script.communicate()
        code = None
    return code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def t_empty_trash(_a):
    """The mac cleanup script's own `empty-trash --apply`, one run at a time; this connector removes nothing itself."""
    lock_path = state_dir() / "empty-trash.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:  # never unlocked here: the script holds the same lock, so it lasts as long as a script this connector left
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ToolError("Not done: the Trash is already being emptied, so nothing more was started.")
        reply = trash_reply(*run_trash_script(lock))
    finally:
        os.close(lock)
    if isinstance(reply, ToolError):
        raise reply
    return reply


def t_contacts_search(a):
    q = (a.get("query") or "").strip()
    if not q:
        raise ToolError("query is required")
    if len(q) > CONTACTS_QUERY_MAX:
        raise ToolError(f"query is over {CONTACTS_QUERY_MAX} characters; shorten it")
    argv = [_find_uv(), "run", "python", "-m", "message_manager.core.contacts_search", "--", q]  # --: a query starting with - is not an option
    try:
        r = subprocess.run(argv, cwd=CONTACTS_DIR, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise ToolError(f"could not run contacts_search: uv or {CONTACTS_DIR} was not found")
    except (OSError, subprocess.SubprocessError) as e:
        raise ToolError(f"could not run contacts_search ({e.__class__.__name__}); this tool only works on the Mac")
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        raise ToolError("contacts search failed: " + ((out or (r.stderr or "").strip())[:300] or f"exit {r.returncode}"))
    return out or "[]"


MESSAGES_FEED = HERE / "messages_feed.py"  # job 3566: run in messageManager, like message_helper
MESSAGES_LIST_DAYS = 7  # the saved list's own length (messages_feed.DAYS)
MESSAGES_REFRESH_SECONDS = 30  # from the end of one background pass to the start of the next
MESSAGES_FRESH_SECONDS = 120  # a pass a chat waits for
MESSAGES_STALE_SECONDS = 600  # an older list is said to be old
MESSAGES_BUILDING = "the message list is still being built: try again in a minute"


def messages_list_path() -> Path:
    return state_dir() / "messages-list.json"


def refresh_messages(timeout: int = 600, fresh: bool = False) -> None:
    """One pass of messages_feed.py over the saved list, its whole process group killed at timeout. A ToolError when it
    fails, naming the kind of error only: the pass's output is never shown or logged."""
    argv = [_find_uv("scrum_messages"), "run", "python", str(MESSAGES_FEED), "--store", str(messages_list_path()),
            *(["--fresh"] if fresh else [])]
    try:
        r = _run_helper(argv, timeout, group=True)
    except FileNotFoundError:
        raise ToolError(f"could not run scrum_messages: uv or {CONTACTS_DIR} was not found")
    except subprocess.TimeoutExpired:
        raise ToolError(f"reading the messages took over {timeout} s and was stopped")
    except (OSError, subprocess.SubprocessError) as e:
        raise ToolError(f"could not run scrum_messages ({e.__class__.__name__}); this tool only works on the Mac")
    if r.returncode != 0:
        said = re.search(r"^messages_feed: (\w+)$", r.stderr, re.M)
        raise ToolError(f"reading the messages failed ({said[1] if said else f'exit {r.returncode}'})")


def messages_refresh_loop() -> None:
    """refresh_messages again and again, one at a time, on the connector's own thread; a failed pass is one stderr line."""
    while True:
        try:
            refresh_messages()
        except (Exception, SystemExit) as e:  # noqa: BLE001 - only a ToolError's words are known to hold no message text
            sys.stderr.write(f"messages refresh: {e if isinstance(e, ToolError) else e.__class__.__name__}\n")
        time.sleep(MESSAGES_REFRESH_SECONDS)


def _utc(at) -> str:
    """at as recent_activity writes a time, so the two compare as text."""
    return at.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _newer_than(since, people):
    """The saved people with only what is at or after since, as a read from there would give them."""
    out = []
    for p in people:
        messages, calls = ([i for i in p[k] if i["at"] >= since] for k in ("messages", "calls"))
        events = [(m["at"], m["from"]) for m in messages] + [(c["at"], "them" if c["direction"] == "in" else "me") for c in calls]
        if events:
            last_at, last_from = max(events, key=lambda e: e[0])
            out.append({**p, "last_from": last_from, "last_at": last_at, "messages": messages, "calls": calls})
    return sorted(out, key=lambda p: p["last_at"], reverse=True)


def _saved_messages(days):
    """(the saved list's answer for that many days, its age in seconds); a ToolError when there is no usable list."""
    try:
        saved = json.loads(messages_list_path().read_bytes())
        as_of = datetime.fromisoformat(saved["as_of"])
        since = saved["since"] if days == MESSAGES_LIST_DAYS else _utc(as_of - timedelta(days=days))
        digest = {"since": since, "people": _newer_than(since, saved["people"]), "unavailable": saved["unavailable"],
                  "as_of": saved["as_of"]}
        if not isinstance(saved["unavailable"], list):
            raise TypeError("unavailable")
        return digest, (datetime.now(timezone.utc) - as_of).total_seconds()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ToolError(MESSAGES_BUILDING)


def _messages_reply(out, digest, notes=()):
    """out as the first block, then why texts or calls are missing (job 3109), then notes."""
    names = digest.get("unavailable") if isinstance(digest, dict) else None
    sources = [n.get("source") for n in names if isinstance(n, dict)] if isinstance(names, list) else []
    if "text" in sources or "calls" in sources:  # job 3109: say why, and what to switch on
        why = ("Texts or calls could not be read because the connector has no Full Disk Access. Turn it on for "
               f"{sys.executable} in System Settings, Privacy & Security, Full Disk Access, then restart the connector.")
        notes = [why, *notes]
    return Blocks({"type": "text", "text": t} for t in (out, *notes))


def t_scrum_messages(a):
    days = a.get("days", 7)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MESSAGES_DAYS_MAX:
        raise ToolError(f"days must be a whole number from 1 to {MESSAGES_DAYS_MAX}")
    if days > MESSAGES_LIST_DAYS:
        return _live_messages(days)
    if a.get("fresh"):
        refresh_messages(MESSAGES_FRESH_SECONDS, fresh=True)
    digest, age = _saved_messages(days)
    old = [f"This list is {int(age // 60)} minutes old, so newer messages are not in it. fresh: true reads again first."]
    return _messages_reply(json.dumps(digest, ensure_ascii=False), digest, old if age > MESSAGES_STALE_SECONDS else ())


def _live_messages(days):
    """recent_activity run now, for more days than the saved list holds; nothing is saved."""
    as_of = _utc(datetime.now(timezone.utc))
    argv = [_find_uv("scrum_messages"), "run", "python", "-m", "message_manager.core.recent_activity", "--days", str(days)]
    try:
        r = subprocess.run(argv, cwd=CONTACTS_DIR, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise ToolError(f"could not run scrum_messages: uv or {CONTACTS_DIR} was not found")
    except (OSError, subprocess.SubprocessError) as e:
        raise ToolError(f"could not run scrum_messages ({e.__class__.__name__}); this tool only works on the Mac")
    out = (r.stdout or "").strip() or "{}"
    if r.returncode != 0:
        raise ToolError("message digest failed: " + (((r.stdout or "").strip() or (r.stderr or "").strip())[:300] or f"exit {r.returncode}"))
    try:
        digest = json.loads(out)
    except ValueError:
        digest = None
    if isinstance(digest, dict):
        digest["as_of"] = as_of
        out = json.dumps(digest, ensure_ascii=False)
    return _messages_reply(out, digest)


SEND_SECONDS = 600  # message_helper send: several parts at messageManager's own limits (30 s a text, 90 s a link)
HELPER_SECONDS = 120


def _run_helper(argv, timeout, group=False):
    """subprocess.run for message_helper. With group (send), it runs in its own process group and at the time limit
    the whole group is killed, even when uv itself already exited, so no child keeps sending. Raises TimeoutExpired."""
    if not group:
        return subprocess.run(argv, cwd=CONTACTS_DIR, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    proc = subprocess.Popen(argv, cwd=CONTACTS_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=5)
        raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _tail(text):
    """The last 5 lines of text, cut to the last 600 characters."""
    return "\n".join((text or "").strip().splitlines()[-5:])[-600:]


def _message_helper(name, args, after="", seconds=HELPER_SECONDS, timed_out=None, group=False, script=None):
    """message_helper's JSON as a string (or, with script, that file's, run the same way in messageManager). after ends
    the error of a run that may have done its work before failing, a MaybeDone; timed_out, when given, ends the error of a
    run that ran out of seconds instead."""
    failed = MaybeDone if after else ToolError
    argv = [_find_uv(), "run", "python", *([str(script)] if script else ["-m", "message_manager.core.message_helper"]), *args]
    try:
        r = _run_helper(argv, seconds, group)
    except FileNotFoundError:
        raise ToolError(f"could not run {name}: uv or {CONTACTS_DIR} was not found")
    except subprocess.TimeoutExpired as e:
        raise failed(f"could not run {name} ({e.__class__.__name__}); {timed_out or after or 'this tool only works on the Mac'}")
    except (OSError, subprocess.SubprocessError) as e:
        raise failed(f"could not run {name} ({e.__class__.__name__}); {after or 'this tool only works on the Mac'}")
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        said = _tail(r.stderr) or _tail(out) or f"exit {r.returncode}"
        raise failed(f"{name} failed: {said}" + (f"; {after}" if after else ""))
    return out or "{}"


def _message_query(a):
    q = (a.get("query") or "").strip()
    if not q:
        raise ToolError("query is required")
    if len(q) > CONTACTS_QUERY_MAX:
        raise ToolError(f"query is over {CONTACTS_QUERY_MAX} characters; shorten it")
    return q


def _whole(a, key, default, hi):
    v = a.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= hi:
        raise ToolError(f"{key} must be a whole number from 1 to {hi}")
    return v


def t_message_find(a):
    q, limit = _message_query(a), _whole(a, "limit", 10, MESSAGE_FIND_LIMIT_MAX)
    return _message_helper("scrum_message_find", ["find", "--limit", str(limit), "--", q])


def t_message_read(a):
    q, days = _message_query(a), _whole(a, "days", 30, MESSAGES_READ_DAYS_MAX)
    return _message_helper("scrum_message_read", ["read", "--days", str(days), "--", q])


MAYBE_SENT = "it may have gone out: check the thread before trying again"
SEND_AT_ONCE = ("right away", "just send")


SEND_TIMED_OUT = {"text": "it may have gone out: check the thread. The same draft can be sent again, which sends only "
                          "what is missing; Message Helper may ask to wait 5 minutes",
                  "gmail": "it may have gone out: check the thread before drafting it again",
                  "instagram": "it may have gone out: check the thread before drafting it again"}


def _helper_json(name, args, after="", **kw):
    try:
        out = json.loads(_message_helper(name, args, after, **kw))
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise (MaybeDone if after else ToolError)(f"{name} gave no result" + (f"; {after}" if after else ""))
    return out


def _draft_state(change=None):
    """Each draft id's query, channel, about list and the words last shown, kept beside projects.json under one lock."""
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "message-drafts.json"
    with open(folder / "message-drafts.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {}
        except (OSError, ValueError):
            state = None
        if not isinstance(state, dict):
            print(f"{path.name} is unreadable; the facts and words shown before are lost", file=sys.stderr, flush=True)
            state = {}
        if change is not None:
            change(state)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state), encoding="utf-8")
            os.replace(tmp, path)
    return state


def _words(record):
    """What he hears and says yes to: person, channel and text, plus the subject of a new email."""
    return {k: record[k] for k in ("person", "channel", "text", *(("subject",) if record.get("subject") else ()))}


def _shown(draft_id, record, note="", **entry):
    """The reply holding a draft's exact words, recorded as the words read. note is the connector's, then Message
    Helper's own note and vector_note from the record."""
    read = _words(record)
    _draft_state(lambda state: state.setdefault(draft_id, {}).update(entry, read=read))
    out = {"draft_id": draft_id, "person": read["person"], "channel": read["channel"], "message": read["text"]}
    if "subject" in read:
        out["subject"] = read["subject"]
    note = "; ".join(n for n in (note, record.get("note"), record.get("vector_note")) if isinstance(n, str) and n)
    return json.dumps({**out, "note": note} if note else out, ensure_ascii=False)


def _new_draft(query, channel, about, new_email=None, no_vector=False):
    """(Message Helper's new draft record, its connector state entry). new_email is {subject, to, body} for a new
    Gmail email (message_helper draft --new), whose body is his own words kept verbatim. no_vector is his word that
    they cannot give vector art (--no-vector)."""
    text = "\n".join(about)
    argv = ["draft", f"--channel={channel}"]
    if new_email:
        argv += ["--new", f"--subject={new_email['subject']}"]
        argv += [f"--{k}={new_email[k]}" for k in ("to", "body") if new_email.get(k)]
    if text:
        argv.append(f"--about={text}")
    if no_vector:
        argv.append("--no-vector")
    out = _helper_json("message_draft", [*argv, "--", query])
    if out.get("status") != "drafted":
        names = out.get("matches") or out.get("closest")
        raise ToolError(f"no draft: {out.get('reason') or out.get('status')}" + (f" {names}" if names else ""))
    return out, {"query": query, "channel": channel, "about": about, **({"new_email": new_email} if new_email else {}),
                 **({"no_vector": True} if no_vector else {})}


def _retire(old_id, new_id):
    """Marks the old draft replaced under message_helper's own file lock, so it can be neither sent nor approved."""
    import board  # beside this file
    with open(board.drafts_dir() / f"{old_id}.json", "r+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        record = json.load(f)
        if record.get("superseded"):
            raise ToolError(f"that draft was already replaced by {record['superseded']}")
        if record.get("sent") is not None:
            raise ToolError("the old draft was sent while the new one was being written; check the thread")
        record.update(sent=time.time(), superseded=new_id)
        f.seek(0)
        f.truncate()
        json.dump(record, f, ensure_ascii=False)


def t_message_draft(a):
    import board  # beside this file
    draft_id, about, channel = (str(a.get(k) or "").strip() for k in ("draft_id", "about", "channel"))
    subject, to, body = (str(a.get(k) or "").strip() for k in ("subject", "to", "body"))
    no_vector = a.get("no_vector") is True
    if not draft_id:
        if subject or to or body:
            if channel != "gmail" or not subject or not (about or body):
                raise ToolError("a new email needs query, channel gmail, subject, and body (his own words) or about")
            if to_self(_message_query(a), to) and printing_mode():  # job 3158: an email to himself waits
                return park_reply(f"Email to you: {subject}: {body or about}", "Not drafted", drafted=False)
            out, entry = _new_draft(_message_query(a), channel, [about] if about else [],
                                    {"subject": subject, "to": to, "body": body}, no_vector=no_vector)
            return _shown(out["id"], out, **entry)
        if channel not in MESSAGE_CHANNELS or not about:
            raise ToolError("a new draft needs query, channel (text, instagram or gmail) and about")
        if channel == "gmail" and to_self(_message_query(a)) and printing_mode():  # job 3158
            return park_reply(f"Email to you: {about}", "Not drafted", drafted=False)
        out, entry = _new_draft(_message_query(a), channel, [about], no_vector=no_vector)
        return _shown(out["id"], out, **entry)
    if a.get("query") or channel or subject or to or body:
        raise ToolError("pass draft_id alone, or with about to redraft it; query and channel start a new draft")
    record, why = board.read_draft(draft_id)
    if record is None:
        raise ToolError(why)
    replaced, scheduled = record.get("superseded"), record.get("scheduled")
    if not about:
        note = (f"replaced by draft {replaced}" if replaced else f"scheduled as #{scheduled}" if scheduled is not None
                else "dropped" if record.get("dropped") else "already sent" if record.get("sent") is not None else "")
        return _shown(draft_id, record, note)
    if replaced:
        raise ToolError(f"that draft was already replaced by {replaced}")
    if scheduled is not None:
        raise ToolError(f"that draft is scheduled as #{scheduled}: message_cancel it, then draft again")
    if record.get("sent") is not None:
        raise ToolError("that draft was sent, so it is not redrafted; a follow-up is a new draft")
    was = _draft_state().get(draft_id, {})
    if not was.get("about"):
        raise ToolError("the connector does not know the facts behind that draft; draft it again with all the facts "
                        "(message_draft with query, channel and about)")
    if was.get("channel") == "gmail" and to_self(record.get("person"), record.get("to")) and printing_mode():  # job 3158
        return park_reply(f"Email to you: {about}", "Not drafted", drafted=False)
    new_email = was.get("new_email")
    if new_email and new_email.get("body"):
        raise ToolError("that email holds his own words, so it is not redrafted from facts; draft it again with the new body")
    out, entry = _new_draft(was["query"], was["channel"], [*was["about"], about], new_email,
                            no_vector or bool(was.get("no_vector")))
    _retire(draft_id, out["id"])
    return _shown(out["id"], out, **entry)


def t_message_send(a):
    import board  # beside this file
    draft_id, person, channel, message = (str(a.get(k) or "") for k in ("draft_id", "person", "channel", "message"))
    his_yes, send_at = (str(a.get(k) or "").strip() for k in ("his_yes", "send_at"))
    if not his_yes:
        raise ToolError("message_send needs his_yes: his own words answering the draft, said after he heard these exact "
                        "words and who they go to")
    held, _why = board.read_draft(draft_id)
    if held is not None and held.get("scheduled") is not None:  # job 3599: queued once, never also sent now
        if not send_at:
            raise ToolError(f"not sent: scheduled as #{held['scheduled']}. message_scheduled lists it; to send it now, "
                            "message_cancel it, then draft again")
        same = (person, channel, board._same_words(message)) == (held["person"], held["channel"], board._same_words(held["text"]))
        record, why = (held, "") if same else (None, "person, channel or message differs from the draft's")
    else:
        record, why = board.draft_check(draft_id, person, channel, message)
    if record is None:
        raise ToolError(f"not {'scheduled' if send_at else 'sent'}: {why}. message_draft with that draft_id shows its words")
    if not send_at and record.get("channel") == "gmail" and to_self(record.get("person"), record.get("to")) and printing_mode():  # job 3158
        point = f"{record['subject']}: {record['text']}" if record.get("subject") else record["text"]
        return park_reply(f"Email to you: {point}", "Not sent", sent=False, draft_id=draft_id)
    if _draft_state().get(draft_id, {}).get("read") != _words(record):
        raise ToolError("not sent: these words were not shown here. Run message_draft with this draft_id, read them "
                        "to him and get his yes")
    if send_at:
        print(f"message_send {draft_id} his yes: {his_yes!r}, words: {record['text']!r}, at {send_at!r}", file=sys.stderr, flush=True)
        return _schedule(draft_id, record, send_at)
    print(f"message_send {draft_id} his yes: {his_yes!r}, words: {record['text']!r}", file=sys.stderr, flush=True)
    out = _helper_json("message_send", ["send", draft_id, f"--person={record['person']}",
                                        f"--channel={record['channel']}", f"--text={record['text']}",
                                        *([f"--subject={record['subject']}"] if record.get("subject") else []), "--yes"],
                       MAYBE_SENT, seconds=SEND_SECONDS, group=True, timed_out=SEND_TIMED_OUT.get(record["channel"], MAYBE_SENT))
    if out.get("status") != "sent":  # a failed send says "nothing went out" only when it knows that
        surely_not = out.get("status") == "refused" or "nothing went out" in str(out.get("reason"))
        raise (ToolError if surely_not else MaybeDone)(f"not sent: {out.get('reason') or out.get('status')}")
    return json.dumps({"status": "sent", "draft_id": draft_id, "person": record["person"], "channel": record["channel"],
                       "message": record["text"], **({"subject": record["subject"]} if record.get("subject") else {}),
                       "note": out.get("reason") or ""}, ensure_ascii=False)


SEND_QUEUE = HERE / "send_queue.py"  # job 3599: messageManager's scheduled_sends queue, run like message_helper
MAYBE_SCHEDULED = "it may be scheduled: check message_scheduled before trying again"


def _send_queue(name, args, after=MAYBE_SCHEDULED):
    """send_queue.py's JSON object (status scheduled, ok or refused); a failed, timed out or unreadable run is a ToolError
    ending with after."""
    return _helper_json(name, args, after, timed_out=after, script=SEND_QUEUE)


def _refused(out, not_done):
    if out.get("status") == "refused":
        raise ToolError(f"{not_done}: {out.get('reason')}")


def _schedule(draft_id, record, send_at):
    """Queues the shown, approved text draft for send_at and says scheduled only once the row read back."""
    out = _send_queue("message_send", ["add", draft_id, f"--at={send_at}"])
    _refused(out, "not scheduled")
    if out.get("status") != "scheduled" or out.get("text") != record["text"] or out.get("row_status") != "pending" \
            or not isinstance(out.get("id"), int) or not out.get("send_at"):
        raise MaybeDone(f"the scheduled text did not read back as written; {MAYBE_SCHEDULED}")
    return json.dumps({"status": "scheduled", "id": out["id"], "person": record["person"], "channel": record["channel"],
                       "message": record["text"], "send_at": out["send_at"],
                       "say": f"Scheduled #{out['id']} to {record['person']} for {out['send_at']}"}, ensure_ascii=False)


def t_message_scheduled(_a):
    out = _send_queue("message_scheduled", ["list"], after="the scheduled texts could not be read")
    rows = out.get("rows")
    if out.get("status") != "ok" or not isinstance(rows, list):
        raise ToolError(f"the scheduled texts could not be read: {out.get('reason', out.get('status'))}")
    return [{"id": r["id"], "who": r["who"], "send_at": r["send_at"], "message": r["text"],
             **({"note": "due, not sent yet"} if r.get("due") else {})} for r in rows] or "Nothing is scheduled."


def _send_id(a, action):
    v = a.get("id")
    if not isinstance(v, int) or v < 1:
        raise ToolError(f"{action} takes id, a scheduled text's number from message_scheduled")
    return v


def t_message_move(a):
    send_id, send_at = _send_id(a, "message_move"), str(a.get("send_at") or "").strip()
    if not str(a.get("his_yes") or "").strip():
        raise ToolError("message_move needs his_yes: his own words, said after he heard the new Pacific time")
    if not send_at:
        raise ToolError("message_move needs send_at: YYYY-MM-DD HH:MM, 24 h, Pacific")
    out = _send_queue("message_move", ["move", str(send_id), f"--at={send_at}"],
                      after="it may have moved: check message_scheduled before trying again")
    _refused(out, "not moved")
    if out.get("status") != "ok" or out.get("id") != send_id or not out.get("send_at"):
        raise ToolError("the move did not read back: check message_scheduled before trying again")
    return {"status": "moved", "id": send_id, "send_at": out["send_at"], "say": f"Moved #{send_id} to {out['send_at']}"}


# The links messageManager's order_link_parts splits a text at: any http(s) one, or a bare One With Arts order link.
TEXT_LINK = re.compile(r"https?://[^\s<>\"]|onewitharts\.com/(?:order/|quoteBuilder\?)", re.I)


def _may_be_out(record):
    """send_queue._may_be_out's rule, without messageManager to import: an earlier send may have gone out when its try
    has a time, or when it was a link text, which goes in parts and keeps no time when only some went."""
    sending = record.get("sending")
    return bool(sending) and (sending.get("at") is not None
                              or record["channel"] == "text" and bool(TEXT_LINK.search(record["text"])))


def _drop(draft_id):
    """Drops an unsent draft under message_helper's own file lock, as _retire does, so it is never sent or listed."""
    import board  # beside this file
    record, why = board.read_draft(draft_id)
    if record is None:
        raise ToolError(f"not dropped: {why}")
    with open(board.drafts_dir() / f"{draft_id}.json", "r+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        record = json.load(f)
        if record.get("scheduled") is not None:
            raise ToolError(f"not dropped: that draft is scheduled as #{record['scheduled']}; message_cancel with that id")
        if record.get("sent") is not None or record.get("retired"):
            raise ToolError("not dropped: that draft was already sent, replaced, retired or dropped")
        record.update(sent=time.time(), dropped=True)
        f.seek(0)
        f.truncate()
        json.dump(record, f, ensure_ascii=False)
    fate = "an earlier send may have gone out, so check the thread" if _may_be_out(record) else "nothing was sent"
    return {"status": "dropped", "draft_id": draft_id, "person": record["person"],
            "say": f"Dropped the draft to {record['person']}; {fate}"}


def t_message_cancel(a):
    draft_id, send_id = str(a.get("draft_id") or "").strip(), a.get("id")  # _typed made id a whole number
    if (send_id is None) == (not draft_id) or (send_id is not None and send_id < 1):
        raise ToolError("message_cancel takes id (a scheduled text's number) or draft_id (an unsent draft to drop), "
                        "not both")
    if draft_id:
        return _drop(draft_id)
    out = _send_queue("message_cancel", ["cancel", str(send_id)],
                      after="it may be cancelled: check message_scheduled before trying again")
    _refused(out, "not cancelled")
    if out.get("status") != "ok" or out.get("id") != send_id or out.get("state") != "cancelled":
        raise ToolError("the cancel did not read back: check message_scheduled before trying again")
    return {"status": "cancelled", "id": send_id, "say": f"Cancelled #{send_id}; it will not be sent"}


STALE_SECS = 86400  # job 3599: a connector draft unsent this long is named to the next chat


def stale_drafts():
    """The drafts this connector made (message-drafts.json) over STALE_SECS old and still open: unsent, not replaced,
    retired, dropped or scheduled. Newest first. Raises when message-drafts.json can't be read."""
    import board  # beside this file
    try:
        state = json.loads((state_dir() / "message-drafts.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(state, dict):
        raise ValueError("message-drafts.json is not an object")
    found = []
    for draft_id in state:
        record, _why = board.read_draft(draft_id)
        if record is None or record.get("sent") is not None or _now() - record["created"] <= STALE_SECS \
                or any(record.get(k) for k in ("superseded", "retired", "dropped")) or record.get("scheduled") is not None:
            continue
        found.append((record["created"], {"draft_id": draft_id, "who": record["person"], "channel": record["channel"],
                                          "drafted": board.pacific_time(record["created"]), "message": record["text"],
                                          "state": "drafted, a send may have gone out: check the thread"
                                          if _may_be_out(record) else "drafted, not sent"}))
    return [row for _t, row in sorted(found, key=lambda x: -x[0])]


def stale_line():
    """One line naming the stale drafts for the left off read and the opening text; "" with none."""
    try:
        rows = stale_drafts()
    except (OSError, ValueError) as e:
        print(f"stale drafts: can't read message-drafts.json: {e}", file=sys.stderr, flush=True)
        return "Drafted, not sent: could not be read; read scrum_drafts."
    if not rows:
        return ""
    newest = ", ".join(f"{r['who']} {r['drafted'][:10]}" for r in rows[:3])
    return f"Drafted, not sent: {len(rows)} (newest: {newest}); read scrum_drafts."


# Job 3475: a send or answer whose reply was lost leaves a receipt that call_status reads.
RECEIPTS_KEPT = 100
REPEAT_ANSWER_SECS = 600
STILL_RUNNING = "still running: run call_status"
NO_RECORD = "No record of that call on the Mac, so it was not done."
RECEIPT_WHAT = ("draft", "project", "job", "key", "action", "session", "text")
RECEIPT_STATES = ("running", "done", "not done", "unknown")
SAFE_ID = re.compile(r"[\w.-]{1,80}")
SESSION_ID = re.compile(r"[0-9a-f-]{8,36}")  # any other session is a chat's name, which is his words
NEVER_ID = re.compile(r"(?!)")  # a message is always kept as its hash
_ACTIVE = set()  # receipt ids of the calls this process is running; any other row left running lost its process


def receipts_path() -> Path:
    return state_dir() / "call-receipts.json"


def _receipts(change=None):
    """call-receipts.json's rows, oldest first, change(rows) applied and the newest RECEIPTS_KEPT written back under one
    file lock. Raises OSError or ValueError when it can't be read or written: an unreadable file is never overwritten.
    Under unittest the default path is never read or written, as in log_action."""
    path = receipts_path()
    if "unittest" in sys.modules and not os.environ.get("SCRUM_REGISTRY"):
        raise ValueError("a test must set SCRUM_REGISTRY")

    def read():
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        if not isinstance(rows, list) or not all(
                isinstance(r, dict) and r.get("state") in RECEIPT_STATES and isinstance(r.get("t"), (int, float))
                and isinstance(r.get("end", 0), (int, float)) for r in rows):
            raise ValueError("not a list of receipts")
        return rows
    if change is None:
        return read()  # os.replace swaps the whole file, so a read needs no lock
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = read()
        change(rows)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows[-RECEIPTS_KEPT:]), encoding="utf-8")
        os.replace(tmp, path)
    return rows


def _safe_id(value, shape=SAFE_ID):
    """value as a receipt keeps it: an id as it is, anything else (it could be message text) as a short hash."""
    text = str("" if value is None else value).strip()
    return text if not text or shape.fullmatch(text) else "#" + hashlib.sha256(text.encode()).hexdigest()[:12]


def _receipt_of(name, a):
    if name == "message_send":
        return {"call": name, "draft": _safe_id(a.get("draft_id")), **({"later": True} if a.get("send_at") else {})}
    if name in ("send_me_text", "sessions_send"):
        return {"call": name, **({"session": _safe_id(a.get("session"), SESSION_ID)} if name == "sessions_send" else {}),
                "text": _safe_id(a.get("message"), NEVER_ID)}
    what = "key" if name == "scrum_answer" else "action"
    return {"call": name, "project": _safe_id(a.get("project"), LOG_PROJECT), "job": _safe_id(a.get("job_id")),
            what: _safe_id(a.get(what))}


def _same_call(row, other):
    return all(row.get(k) == other.get(k) for k in ("call", *RECEIPT_WHAT))


def _pacific_at(t):
    return pacific(datetime.fromtimestamp(t, ZoneInfo("UTC")).isoformat())


def with_receipt(name, args):
    """Runs one of RECEIPT_CALLS with its receipt written before it starts and closed after. A repeat of a call still
    running, or of a draft already sent, is refused with no receipt of its own; with no receipt written nothing runs."""
    row = {"id": secrets.token_hex(8), "t": _now(), **_receipt_of(name, args), "state": "running"}

    def start(rows):
        same = [r for r in rows if _same_call(r, row)]
        if any(r["state"] == "running" and r.get("id") in _ACTIVE for r in same):
            raise ToolError(STILL_RUNNING)
        sent = next((r for r in reversed(same) if row.get("draft") and r["state"] == "done" and not r.get("later")), None)
        if sent:
            raise ToolError(f"that draft was already sent at {_pacific_at(sent.get('end', sent['t']))}; not sent again")
        rows.append(row)
        _ACTIVE.add(row["id"])  # under the file lock, so a second call sees the row and its owner together
    state = "unknown"  # what an exception no handler expects leaves
    earlier = []  # a repeat answer's first, recorded one

    def end(rows):
        if earlier:
            rows[:] = [r for r in rows if r.get("id") != row["id"]]
        for r in rows:
            if r.get("id") == row["id"]:
                r.update(state=state, end=_now())
    try:
        try:
            _receipts(start)
        except (OSError, ValueError) as e:
            raise ToolError(f"the receipt for this call could not be written ({receipts_path().name}: {e.__class__.__name__}), "
                            "so nothing was sent or answered; that file on the Mac needs fixing first")
        try:
            result = TOOLS[name][0](args)
            parked = isinstance(result, dict) and result.get("parked")
            state = "not done" if parked else getattr(result, "state", "done")
            return result
        except MaybeDone:
            raise
        except ToolError as e:
            state = "not done"
            if name == "scrum_answer" and e.status == 409:
                with contextlib.suppress(OSError, ValueError):
                    earlier = [r for r in _receipts() if _same_call(r, row) and r["state"] == "done"
                               and _now() - r.get("end", r["t"]) <= REPEAT_ANSWER_SECS]
            if earlier:
                at = _pacific_at(earlier[-1].get("end", earlier[-1]["t"]))
                raise ToolError(f"{e}; your answer was already recorded at {at}")
            raise
        finally:
            try:
                _receipts(end)
            except (OSError, ValueError) as e:  # the call's own reply stands; its row reads unknown from now on
                print(f"{receipts_path().name} could not be updated ({e.__class__.__name__}); that call reads unknown",
                      file=sys.stderr, flush=True)
    finally:
        _ACTIVE.discard(row["id"])


def _receipt_state(row):
    """A row's state now. One left running by a bridge that has since restarted is unknown, unless its draft's record
    shows the send (or, for a send_at call, the scheduling) went through."""
    if row["state"] != "running":
        return row["state"]
    if row.get("id") in _ACTIVE:
        return "still running"
    if row.get("call") == "message_send":
        import board  # beside this file
        draft, _why = board.read_draft(row.get("draft"))
        if draft and draft.get("sent") is not None and not any(draft.get(k) for k in ("superseded", "dropped", "retired")) \
                and (draft.get("scheduled") is not None) == bool(row.get("later")):
            return "done"
    return "unknown"


def t_call_status(a):
    want = str(a.get("id") or "").strip()
    session = _safe_id(want, SESSION_ID)  # as sessions_send's receipt keeps it: a name or a short id is there as its hash
    try:
        rows = _receipts()
    except (OSError, ValueError) as e:
        return (f"unknown: the Mac's record of calls could not be read ({receipts_path().name}: {e.__class__.__name__}), "
                "so a send or answer may have been done. Check the thread or the job before trying again.")
    out = []
    for r in reversed(rows):
        job = str(r.get("job") or "")
        if want and want not in (r.get("draft"), r.get("session"), job) and session != r.get("session") \
                and not (want.isdigit() and job.startswith(f"{want}-")):
            continue
        state = _receipt_state(r)
        out.append({"call": r.get("call"), **{k: r[k] for k in RECEIPT_WHAT if r.get(k)}, "state": state,
                    "at": _pacific_at(r.get("end", r["t"])),
                    **({"note": "scheduled for later, not sent by this call"} if r.get("later") and state == "done" else {})})
    return out or NO_RECORD


RO = {"readOnlyHint": True, "openWorldHint": False}
RW = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
def state_dir() -> Path:
    return Path(os.environ.get("SCRUM_REGISTRY") or Path.home() / ".claude" / "trevskills-scrum" / "projects.json").parent


def read_pulse_tail():
    """The parsed JSON lines in the last 64 KB of pulse.log, oldest first; [] when missing or unreadable."""
    path = Path(os.environ.get("SCRUM_PULSE") or state_dir() / "pulse.log")
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 65536))
            raw = fh.read().decode(errors="replace")
    except OSError:
        return []
    lines = raw.splitlines()
    out = []
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def read_shop_room():
    """The workers shop-room.json lists when it is at most 180 s old, else []."""
    try:
        d = json.loads((state_dir() / "shop-room.json").read_text())
        if isinstance(d, dict) and isinstance(d.get("at"), (int, float)) and 0 <= time.time() - d["at"] <= 180 \
                and isinstance(d.get("workers"), list):
            return d["workers"]
    except (OSError, ValueError):
        pass
    return []


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def pulse_gates(lines):
    """[{gate, held_for_min}] for the newest line's gates: whole minutes the token is in every consecutive line back."""
    lines = [l for l in lines if num(l.get("t")) is not None]
    if not lines:
        return []
    last = lines[-1]
    out = []
    for g in last.get("gates") if isinstance(last.get("gates"), list) else []:
        oldest = last["t"]
        for l in reversed(lines):
            if not (isinstance(l.get("gates"), list) and g in l["gates"]):
                break
            oldest = l["t"]
        out.append({"gate": g, "held_for_min": int((last["t"] - oldest) // 60)})
    return out


PULSE_FRESH_S = 300  # job 3237: a pulse.log line older than this is no live reading


def job_stalled(job):
    """board.stalled(job): a stalled, not paused job (either shape)."""
    import board  # beside this file
    return board.stalled(job)


def t_status(_a):
    machine = ok_or_raise(*call_dashboard("GET", "/api/machine"))
    machine = machine if isinstance(machine, dict) else {}
    got, missed = each_board(project_names(), lambda n: (n, board_of(n)))
    running = [{"project": n, "id": j.get("id"), "title": j.get("title"), "stage": j.get("stage"), "mac": mac_of(j)}
               for n, b in got for j in b.get("jobs", []) if isinstance(j, dict) and is_running(j) and not job_stalled(j)]
    stalled = [{"project": n, "id": j.get("id"), "title": j.get("title"), "stage": j.get("stage"), "reason": j.get("reason")}
               for n, b in got for j in b.get("jobs", []) if isinstance(j, dict) and job_stalled(j)]
    holds = [{"gate": "claim_hold", "project": n, "text": b["claimHold"]} for n, b in got
             if isinstance(b.get("claimHold"), str) and b["claimHold"].strip()]
    main = {"name": "main", **{k: num(machine.get(k)) for k in ("cpu_load_pct", "free_ram_pct", "swap_pct", "cpu_busy_pct",
                                                              "max_cpu_busy_pct", "max_cpu_load_pct")},
            "sessions": machine.get("sessions"), "cooldown": bool(machine.get("cooldown")),
            "cooldown_eta_at": machine.get("eta_at"), "verdict": machine.get("verdict") or None}
    macs = [main]
    for sh in machine.get("shop") if isinstance(machine.get("shop"), list) else []:
        if isinstance(sh, dict) and sh.get("name"):
            macs.append({"name": sh["name"], **{k: num(sh.get(k)) for k in ("cpu_load_pct", "free_ram_pct", "swap_pct")},
                         "sessions": sum(1 for r in running if r["mac"] == sh["name"]),
                         "cooldown": bool(sh.get("cooldown")), "cooldown_eta_at": sh.get("eta_at")})
    lines = read_pulse_tail()
    last = lines[-1] if lines else {}
    stamps = [l["t"] for l in lines if num(l.get("t")) is not None]
    if stamps and time.time() - max(stamps) > PULSE_FRESH_S:  # job 3237: the watchdog is down: no gate or guard from its file
        gates = [{"gate": "watchdog", "text": f"scrum watchdog down since {pacific(datetime.fromtimestamp(max(stamps)).astimezone().isoformat())}"}]
    else:
        gates = pulse_gates(lines)
        if isinstance(last.get("guard"), str) and last["guard"]:
            gates = [{**g, "guard": last["guard"]} for g in gates] if gates else [{"gate": "guard", "held_for_min": 0, "guard": last["guard"]}]
    usage = {"u5h": num(last.get("u5h")), "u7d": num(last.get("u7d"))}
    mu = machine.get("usage")
    if isinstance(mu, dict):
        usage["accounts"] = [{k: a.get(k) for k in ("name", "seven_day_pct", "resets_at", "stale", "pace_pct", "hours_left")}
                             for a in mu.get("accounts") or [] if isinstance(a, dict)]
        for k in ("allowance", "hold_until"):
            if mu.get(k) is not None:
                usage[k] = mu[k]
    elif isinstance(mu, str):
        usage["machine"] = mu
    out = {"macs": macs, "gates": gates + holds, "usage": usage, "running": running, "stalled": stalled,
           "shop_workers_with_room": read_shop_room()}
    if missed:
        out["not answered"] = missed
    return out


TOOLS = {
    "actions": (lambda a: t_actions(a), "Every action of this connector with its tool, inputs and allowed values. Read "
                "it before using an action whose inputs you don't know; name picks one.",
                {"name": {"type": "string", "description": "One action's name; omit for all"}}, [], RO),
    "scrum_status": (t_status, "What the dashboard's top bar shows: each Mac's load and cool-down, the gates holding new "
                     "work and for how long, 5h/7d usage, the running jobs with the Mac each is on, and the shop "
                     "workers with room.", {}, [], RO),
    "scrum_projects": (t_projects, "List the scrum's projects.", {}, [], RO),
    "scrum_waiting": (t_waiting, "Jobs stopped at needs-human, waiting on Trevor, with each one's question and "
                      "options. Omit project for every project."
                      " Times are UTC; updatedAtPacific is the Pacific local time, the one to read aloud.", {"project": PROJECT}, [], RO),
    "scrum_drafts": (t_drafts, "Message drafts waiting for Trevor's OK, each with who it goes to, the channel and the "
                     "full text, then this connector's drafts left unsent over a day, each with its state (drafted, "
                     "not sent, or a send may have gone out). Read them to him word for word.", {}, [], RO),
    "scrum_board": (t_board, "A project's jobs (id, title, stage, reason, PR). Done and aborted jobs are left out "
                    "unless include_done."
                    " Times are UTC; updatedAtPacific is the Pacific local time, the one to read aloud.", {"project": PROJECT, "include_done": {"type": "boolean"}}, ["project"], RO),
    "scrum_job": (t_job, "One job in full, including its question and options when it is stopped."
                  " Times are UTC; updatedAtPacific is the Pacific local time, the one to read aloud.",
                  {"project": PROJECT, "job_id": JOB}, ["project", "job_id"], RO),
    "scrum_answer": (t_answer, "Answer a stopped job's question by picking one of its option keys (a, b or c), exactly "
                     "like clicking it on the dashboard. note replaces a rework option's preset text. Confirm the pick "
                     "with Trevor first.", {"project": PROJECT, "job_id": JOB, "key": {"type": "string", "enum": ["a", "b", "c"]},
                                            "note": {"type": "string"}}, ["project", "job_id", "key"], RW),
    "scrum_job_action": (t_action, "Run a dashboard button on a job: approve (merge a needs-human job), rework (send "
                         "it back to the builder with feedback), resume (Play a stalled or paused job), pause, or abort "
                         "(only a needs-human or paused job). Approve merges a PR: confirm with Trevor first. "
                         "Abort removes the job for good: confirm with Trevor first.",
                         {"project": PROJECT, "job_id": JOB, "action": {"type": "string", "enum": list(ACTIONS)},
                          "feedback": {"type": "string", "description": "Required for rework"}},
                         ["project", "job_id", "action"], RW),
    "scrum_backlog": (t_backlog, "A project's open backlog items in queue order, with points.",
                      {"project": PROJECT, "include_done": {"type": "boolean"}}, ["project"], RO),
    "scrum_backlog_edit": (t_backlog_edit, "Replace the text (and optionally points) of one open backlog item, found by "
                           "the 4-char id scrum_backlog lists. Use it to correct an item instead of filing another.",
                           {"project": PROJECT, "id": {"type": "string"}, "text": {"type": "string"},
                            "points": {"type": "integer"}}, ["project", "id", "text"], RW),
    "scrum_map": (t_map, "Trevor's scrum map: his projects, repos, folders and how the pipeline runs. Read it before "
                  "handing work off, so the right project and folder are named. With note set, it returns one note of "
                  "the linked map of his whole Claude setup instead (instructions, rules, skills, agents, hooks, "
                  'memory, each project): start at note "index" and follow its [[links]] by name.',
                  {"note": {"type": "string", "description": 'A note name of the Claude structure map, such as "index" '
                                                             "(start there). Omit it for the scrum map."}}, [], RO),
    "scrum_find": (t_find, "Search every project's open jobs and backlog for a phrase, to see whether the work is "
                   "already queued or running. Omit project for all projects.",
                   {"query": {"type": "string"}, "project": PROJECT}, ["query"], RO),
    "scrum_add": (t_add, "Add a backlog item. urgency later puts it at the bottom, next at the top, now starts a job "
                  "for it at once; leave urgency out and the connector picks it. With urgency left out, an ask a direct "
                  "command answers runs at once (print a label, list open orders, save a shop note), with no open work "
                  "check; the same whole ask is held for 10 minutes only after a run that failed into a job or timed out, or "
                  "a filed line. Never pass "
                  "lane: the connector picks it "
                  "(a one-off task such as sending a text or email, running a skill or checking something is a little guy "
                  "task; anything else is a scrum job, and a doubt is scrum). It looks at open work first: when the words "
                  "match an open job it files nothing and returns add_to with that job id, so say \"add to job N\"; when they "
                  "match an open backlog item that has not started, his words are added to that item (the reply has "
                  "merged); the same words twice in 10 minutes, or a note about a file already filed today, files nothing. "
                  "force=true files anyway, only once Trevor says it is different. A feature for One With Arts goes to "
                  "the Billmeez list unless he said \"OWA now\"; the reply says so. A note edit to a repo doc or skill "
                  "file is routed for him to a docs-only scrum job (the reply has routed). Reading his Messages "
                  "or Gmail goes to a Claude chat, never a task (it is refused). A message to someone "
                  "else is message_draft then message_send, not a job. Fill approved_by_trevor with "
                  "only the id of a Message Helper draft (message_draft) Trevor heard and said yes to, with its person, "
                  "channel and exact words, and urgency now; the job's send step sends only that, else it asks him. "
                  "A text that only says to send one message (text Nick ..., email Dana ...) is filed as a "
                  "Message Helper task in messageManager.",
                  {"project": PROJECT, "text": {"type": "string"},
                   "urgency": {"type": "string", "enum": ["later", "next", "now"],
                               "description": "Leave out: an ask a direct command answers runs at once, else the picked "
                                              "lane sets it (now for a task, later otherwise)"},
                   "lane": {"type": "string", "enum": ["lilguy", "scrum"], "description": "Never pass it: ignored"},
                   "force": {"type": "boolean"},
                   "machine": {"type": "string", "description": "Which Mac does it, started now: best, main or a worker "
                               "name from the routing guide in scrum_map note \"phone rules\""},
                   "customer_waiting": {"type": "boolean", "description": "true when he says a customer is waiting on "
                                        "it: filed urgent (first on the backlog as critical; a job started now goes "
                                        "first once the Mac has room), and work already open is raised the same way"},
                   "for_later": {"type": "boolean", "description": "A task that preps now (drafts, "
                                 "research), sends nothing, and waits for Trevor's approval on the dashboard"},
                   "replaces": {"type": "string", "description": "A job id on this project (or its leading number) "
                                "this item replaces: the old job is paused (a needs-human one is put on hold) before "
                                "the new one is made. Refused for a job merging, deploying, done or that already sent "
                                "a message. Say the old one is paused and replaced only as the reply says"},
                   "approved_by_trevor": {"type": "object", "description": "Optional; needs urgency now. A Message "
                                          "Helper draft Trevor heard: its draft_id, person, channel and exact words",
                                          "properties": {k: {"type": "string"} for k in ("draft_id", "person", "channel", "message")},
                                          "required": ["draft_id", "person", "channel", "message"],
                                          "additionalProperties": False}},
                  ["project", "text"], RW),
    "notes_search": (t_notes_search, "Search Trevor's local notes on his Mac (memory notes, CLAUDE.md and rules files, "
                     "skills, the scrum map, each project's docs) and the text files under ~/Developer for words "
                     "(not the scrum folders' jobs: use scrum_find). Returns at most 20, memory and screenprint notes ahead of the rest, .md files first, each with its "
                     "~/... path and up to 3 matching lines. Search before answering about his work, shop or setup.",
                     {"query": {"type": "string"}}, ["query"], RO),
    "notes_read": (t_notes_read, "Read one note by the ~/... path notes_search returned, or any text file under "
                   "~/Developer (a path notes_list shows). Secrets, keys, logins, dumps, exports, .git, build folders, "
                   "binaries and files over 512 KB are refused, and secret values come back as [redacted]. A long "
                   "note comes in parts: the reply says how many, and part picks one.",
                   {"path": {"type": "string"}, "part": {"type": "integer", "minimum": 1, "description": "From 1"}},
                   ["path"], RO),
    "notes_list": (t_notes_list, "List one folder under ~/Developer on Trevor's Mac (path like ~/Developer/mechanical): "
                   "each entry's name and whether it is a file or folder, read-only. Secrets, keys, logins, dumps, "
                   "exports, .git and build or package folders are never listed. A big folder comes in parts of 500.",
                   {"path": {"type": "string"}, "part": {"type": "integer", "minimum": 1, "description": "From 1"}},
                   ["path"], RO),
    "sessions_list": (t_sessions_list, "List the Claude Code sessions open in Trevor's terminals now, or active in the "
                      "last 24 hours, on the main and shop Macs, newest first: Mac, project folder, title, state "
                      "(working, waiting on you or idle), last activity (Pacific), `scrum job <id>` for a job's agent, "
                      "and the session id. Read-only; it never types into, answers or stops one.", {}, [], RO),
    "sessions_read": (t_sessions_read, "Read one Claude Code session by the id sessions_list or sessions_search showed "
                      "(or its first 8 characters): its newest reply and his newest messages, a short account (what he "
                      "asked, what it found, what it changed, where it stands), then the latest messages. Only his and Claude's words, never tool output; "
                      "customer messages are left out and secrets come back as [redacted]. A long session comes in "
                      "parts: the reply says how many, part 1 is the newest and part picks one.",
                      {"session": {"type": "string", "description": "Session id"},
                       "part": {"type": "integer", "minimum": 1, "description": "From 1, the newest"}},
                      ["session"], RO),
    "sessions_search": (t_sessions_search, "Search the last 24 hours of Claude Code sessions on the main and shop Macs "
                        "for words, before starting a job or explaining a problem, to find an agent already on it. "
                        "Returns at most 10, newest first, each with its Mac, project, title and a matching line.",
                        {"query": {"type": "string"}}, ["query"], RO),
    "sessions_send": (t_sessions_send, "Send Trevor's words to one Claude Code chat open in a terminal on the main or "
                      "shop Mac, only when he asks for that send aloud. session is the chat's plain name (\"the "
                      "Sourpuss chat\") or its session id; when no one chat matches, nothing is sent and the reply lists "
                      "the choices. message is his words, unchanged. Say delivered only when the reply says it. It is "
                      "never an approval and cannot answer a permission prompt: he does that in the window. He gets one "
                      "text when that chat finishes or stops to ask.",
                      {"session": {"type": "string", "description": "Chat name, or session id"},
                       "message": {"type": "string", "description": "His words, at most 4,000 characters"}},
                      ["session", "message"], RW),
    "sessions_watch": (t_sessions_watch, "Text Trevor once when an open terminal chat next finishes or stops to ask, for "
                       "a chat he did not send to with sessions_send (that one is watched already). session is the "
                       "chat's plain name or its session id. A watch ends after 24 hours.",
                       {"session": {"type": "string", "description": "Chat name, or session id"}}, ["session"], RW),
    "contacts_search": (t_contacts_search, "Fuzzy-search Trevor's Contacts by name, nickname or company, read-only (no "
                        "edits). Returns a JSON list of name, company, nickname, phones, emails and last_text_date "
                        "(his newest 1:1 text with them, null when none). Use it to confirm who a name means.",
                        {"query": {"type": "string", "description": f"A name, nickname or company, at most {CONTACTS_QUERY_MAX} characters"}},
                        ["query"], RO),
    "photos_search": (t_photos_search, "Search Trevor's iPhone photos (screenshots included), read-only: the iPhone "
                      "when it is plugged into the Mac, else the Mac's Photos library. Returns at most 20 matching every "
                      "filter given, newest first, with id, date (Pacific) and place, the source and its newest photo "
                      "date; say when the iPhone was not reached. No filter gives the 20 newest.",
                      {"from": {"type": "string", "description": "First day, YYYY-MM-DD"},
                       "to": {"type": "string", "description": "Last day, YYYY-MM-DD"},
                       "place": {"type": "string", "description": "Part of a place name"},
                       "words": {"type": "string", "description": "What is in the photo: Apple's scene labels, text in "
                                                                  "it and place names; every word must match"},
                       "near": {"type": "string", "description": "lat,lon; keeps photos within 200 m"}},
                      [], RO),
    "photos_view": (t_photos_view, "Look at one of Trevor's photos: its date, place and the picture itself.",
                    {"id": {"type": "string", "description": "A photo id from photos_search"}}, ["id"], RO),
    "scrum_messages": (t_scrum_messages, "Read-only digest of Trevor's recent texts, WhatsApp, OWA Instagram DMs and calls, "
                       "per person, as JSON (sources the Mac cannot read are named in \"unavailable\"). 1 to 7 days "
                       "answer at once from a list the Mac updates about every 30 seconds (Instagram about every 5 "
                       "minutes); \"as_of\" is when it was read, in UTC. fresh true reads again first, which is slower; "
                       "8 to 30 days always read live, up to 2 minutes. Sends and "
                       "marks nothing. Use it to run the urgent message check with your own Gmail connector.",
                       {"days": {"type": "integer", "minimum": 1, "maximum": MESSAGES_DAYS_MAX,
                                 "description": "How many days back, default 7"},
                        "fresh": {"type": "boolean", "description": "true reads new messages now instead of answering "
                                  "from the saved list (1 to 7 days)"}},
                       [], RO),
    "scrum_message_find": (t_message_find, "Find who Trevor means across his texts, WhatsApp, OWA Instagram DMs and Gmail "
                           "(the message_helper find command, run on his Mac), read-only, as JSON. Sends nothing.",
                           {"query": {"type": "string", "description": f"A name, nickname or company, at most {CONTACTS_QUERY_MAX} characters"},
                            "limit": {"type": "integer", "minimum": 1, "maximum": MESSAGE_FIND_LIMIT_MAX,
                                      "description": "Most matches to return, default 10"}},
                           ["query"], RO),
    "scrum_message_read": (t_message_read, "Read one person's recent conversation across his channels (the "
                           "message_helper read command, run on his Mac), read-only, as JSON. Sends and marks nothing.",
                           {"query": {"type": "string", "description": f"A name, nickname or company, at most {CONTACTS_QUERY_MAX} characters"},
                            "days": {"type": "integer", "minimum": 1, "maximum": MESSAGES_READ_DAYS_MAX,
                                     "description": "How many days back, default 30"}},
                           ["query"], RO),
    "message_draft": (t_message_draft, "Message Helper writes the message (message_helper draft); you never write its "
                      "words. query, channel and about make a draft; draft_id with about redrafts it with the new facts "
                      "added and retires the old one; draft_id alone shows its stored words. A new email (channel gmail) "
                      "also takes subject, and body (his own words, kept as written) or about; to is one of the "
                      "person's own addresses. Set no_vector when he says they cannot give vector art. Read the returned "
                      "subject and words aloud to him, and any note.",
                      {"query": {"type": "string", "description": f"Who: a name, nickname or company, at most {CONTACTS_QUERY_MAX} characters"},
                       "channel": {"type": "string", "enum": list(MESSAGE_CHANNELS)},
                       "about": {"type": "string", "description": "The facts and how he wants them to feel, not the wording"},
                       "draft_id": {"type": "string"},
                       "subject": {"type": "string", "description": "A new email's one line subject"},
                       "to": {"type": "string", "description": "A new email's address, default the person's first"},
                       "body": {"type": "string", "description": "A new email's exact words, a pipe table stays plain text"},
                       "no_vector": {"type": "boolean", "description": "true when the customer said they have no vector art, so none is asked for"}},
                      [], RW),
    "message_send": (t_message_send, "Send a Message Helper draft to its person, only after he said yes to the words "
                     "message_draft showed; a reply to a vendor's email needs no yes. Pass its draft_id, person, channel and exact words, "
                     "and his_yes: his reply after he heard these exact words and who they go to. A request to hear them, or a "
                     "send said before them, is not a yes; just send it still gets the words read first. For a vendor reply "
                     "pass his_yes as the standing permission. Then tell him what went out. With send_at (YYYY-MM-DD HH:MM, "
                     "24 h, Pacific) a text is scheduled for then instead of sent now, never as a job; his yes must come "
                     "after he heard the words and the time. Say scheduled only as the reply says it; an email or "
                     "Instagram message cannot be scheduled.",
                     {"draft_id": {"type": "string"}, "person": {"type": "string"},
                      "channel": {"type": "string", "enum": list(MESSAGE_CHANNELS)},
                      "message": {"type": "string", "description": "The draft's exact words"},
                      "his_yes": {"type": "string", "description": "His reply, quoted, said after he heard these exact words "
                                                                   "and who they go to; not a request to hear them and not a send said before them"},
                      "send_at": {"type": "string", "description": "Schedule a text for this Pacific time instead of now: "
                                                                   "YYYY-MM-DD HH:MM, 24 h"}},
                     ["draft_id", "person", "channel", "message", "his_yes"], RW),
    "call_status": (t_call_status, "Whether a message_send, send_me_text, sessions_send, scrum_answer or scrum_job_action "
                    "was done, newest first with "
                    "its Pacific time: done, not done, still running or unknown. Read it when one of them came back "
                    "Bad Gateway or with no reply, before trying again.",
                    {"id": {"type": "string", "description": "The draft id, the job id, or the session exactly as sessions_send "
                                                               "got it; omit for the last 100 calls, as for a text to him"}}, [], RO),
    "message_scheduled": (t_message_scheduled, "Every text waiting in Message Helper's send queue, soonest first, scheduled "
                          "here, by a self-text or a script: its id, who, the Pacific send time and the exact words. One "
                          "past its time says due, not sent yet.", {}, [], RO),
    "message_move": (t_message_move, "Move a scheduled text (id from message_scheduled) to a new Pacific time, only after "
                     "he heard the words and said yes to the new time. Say moved only as the reply says it.",
                     {"id": {"type": "integer", "description": "The scheduled text's number"},
                      "send_at": {"type": "string", "description": "The new time: YYYY-MM-DD HH:MM, 24 h, Pacific"},
                      "his_yes": {"type": "string", "description": "His reply, quoted, said after he heard the new time"}},
                     ["id", "send_at", "his_yes"], RW),
    "message_cancel": (t_message_cancel, "Stop a scheduled text (id from message_scheduled) before it goes, or drop an "
                       "unsent draft scrum_drafts lists (draft_id), so it is never sent; sending it later needs a new "
                       "draft. Say cancelled or dropped only as the reply says it.",
                       {"id": {"type": "integer", "description": "The scheduled text's number"},
                        "draft_id": {"type": "string", "description": "An unsent draft to drop instead"}}, [], RW),
    "memory_save": (t_memory_save, "Save a short fact or preference Trevor teaches to a memory note on his Mac, instead "
                    "of claude.ai memory; never a password or key. A new name needs title, description and type; an "
                    "existing name adds the fact at the end, or with replace swaps that text (it must occur once). "
                    "It refuses a new note on a topic a note already covers and returns those notes; add to one, or "
                    "pass force=true only when Trevor says it is a different topic. Shop, pricing, business or code "
                    "knowledge goes to its repo instead, as a knowledge save job with scrum_add.",
                    {"name": {"type": "string", "description": "File name without .md: a-z, 0-9, _ and -, at most 80"},
                     "fact": {"type": "string", "description": "1 to 4000 characters"},
                     "title": {"type": "string"}, "description": {"type": "string"},
                     "type": {"type": "string", "enum": ["user", "feedback", "project", "reference"]},
                     "replace": {"type": "string", "description": "Text in the note the fact replaces"},
                     "force": {"type": "boolean"}}, ["name", "fact"], RW),
    "take_note": (t_take_note, "Queue one thing Trevor teaches, in his own words; never a password or key. Call it once per "
                  "note, as he says it. The queued notes are filed together, each in its one right file, once he has been "
                  "quiet for 15 minutes, at 10 notes or 1,800 characters, or at once with save=true (with or without text) "
                  "when he says save, finishes the run or is leaving. A note makes no job by itself. The reply can end with "
                  "one question from an earlier note: ask it, and pass his answer to take_note as a note that names what it "
                  "is about. Skip a question he already answered in this chat.",
                  {"text": {"type": "string", "description": "The note, in Trevor's words"},
                   "save": {"type": "boolean", "description": "true files everything queued now"}}, [], RW),
    "handoff": (t_handoff, "The left off note every new chat opens with. With no inputs it returns the whole note. Keep it "
                "current after every change: section, op and line edit one line (add puts it first; change also takes new). "
                "printing true when he says he is printing (false when he stops) holds to dos and emails to him in the "
                "parked section; stopping the last running timer, or printing false, texts him what was parked.",
                {"section": {"type": "string", "enum": ["open", "timers", "drafts", "sent", "parked"],
                             "description": "sent is what already went out and must never be sent again; parked is "
                                            "what waits until he stops printing"},
                 "op": {"type": "string", "enum": ["add", "change", "remove"]},
                 "line": {"type": "string", "description": "The line, at most 200 characters; for change and remove, "
                                                          "exactly as the note has it"},
                 "new": {"type": "string", "description": "change: the line it becomes"},
                 "printing": {"type": "boolean", "description": "true when he says he is printing, false when he "
                                                                "stops; while printing, to dos and emails to him wait"},
                 "parked": {"type": "string", "description": "One thing to hold until he stops printing"}}, [], RW),
    "mistake": (t_mistake, "Log one thing you got wrong, right after you say so. It adds one line to a log Scrum reads and "
                "files no job, so never call scrum_add for it.",
                {"words": {"type": "string", "description": "What Trevor said about it, in his words, at most 500 characters"},
                 "happened": {"type": "string", "description": "What went wrong, at most 500 characters"}},
                ["words", "happened"], RW),
    "send_me_text": (t_send_me_text, "Text Trevor an iMessage from his Mac (only ever to his own number). Use it when he asks "
                     "to be texted something, such as a handoff to open on his Mac. While he prints, a to do waits in "
                     "the left off note (the reply says so) unless send_right_away holds his words asking for it now.",
                     {"message": {"type": "string", "description": f"At most {TEXT_MAX} characters"},
                      "send_right_away": {"type": "string", "description": "His words, only when he said to send a to "
                                                                          "do now while he prints, e.g. just send it"}},
                     ["message"], RW),
    "sonos_rooms": (t_sonos_rooms, "List Trevor's Sonos rooms with play state, volume, group, mute, whether sound is "
                    "really playing, and the track.", {}, [], RO),
    "sonos_play": (t_sonos_play, "Play a Sonos favorite, Sonos playlist or radio station by name in a room. Names "
                   "match case-insensitively; a wrong or ambiguous name returns the choices. Shuffle applies only to "
                   "a playlist. Also takes a Spotify playlist link as name, whatever kind says, with no "
                   "Spotify login. A named Spotify playlist plays with spotify_play, kind "
                   "playlist. Fails when nothing is heard.",
                   {"room": ROOM, "kind": {"type": "string", "enum": ["favorite", "playlist", "station"]},
                    "name": {"type": "string"}, "shuffle": SHUFFLE}, ["room", "kind", "name"], RW),
    "sonos_shuffle": (t_sonos_shuffle, "Turn shuffle on or off for what a room's group is playing, keeping repeat. "
                      "While Spotify drives the speaker, use spotify_shuffle.", {"room": ROOM, "on": ON}, ["room", "on"], RW),
    "sonos_pause": (t_sonos_pause, "Pause the music in a room's group.", {"room": ROOM}, ["room"], RW),
    "sonos_resume": (t_sonos_resume, "Resume the music in a room's group. When that plays nothing, it starts the "
                     "speaker's queue or the last playlist link that played, and fails when nothing is heard.",
                     {"room": ROOM}, ["room"], RW),
    "sonos_next": (t_sonos_next, "Skip to the next track in a room's group.", {"room": ROOM}, ["room"], RW),
    "sonos_volume": (t_sonos_volume, "Set one room's own volume, 0 to 100. Start low, such as 10.",
                     {"room": ROOM, "level": {"type": "integer", "minimum": 0, "maximum": 100}}, ["room", "level"], RW),
    "spotify_devices": (t_spotify_devices, "List Spotify Connect devices (such as Sonos speakers) with type, active flag "
                        "and volume.", {}, [], RO),
    "spotify_play": (t_spotify_play, "Play a song, album, playlist or artist on Spotify. query is search text (top hit "
                     "plays), a spotify: URI or an open.spotify.com link. With kind playlist a name plays Trevor's own "
                     "or followed playlist first, else the top public hit. device names a Connect device; a wrong or "
                     "ambiguous name returns the choices.",
                     {"query": {"type": "string"}, "kind": {"type": "string", "enum": ["track", "album", "playlist", "artist"],
                                                           "description": "What to search for; default track"},
                      "device": DEVICE, "shuffle": SHUFFLE}, ["query"], RW),
    "spotify_shuffle": (t_spotify_shuffle, "Turn Spotify shuffle on or off for what is playing.",
                        {"on": ON, "device": DEVICE}, ["on"], RW),
    "spotify_transfer": (t_spotify_transfer, "Move Spotify playback to a Connect device and keep playing.",
                         {"device": DEVICE}, ["device"], RW),
    "spotify_pause": (t_spotify_pause, "Pause Spotify.", {"device": DEVICE}, [], RW),
    "spotify_resume": (t_spotify_resume, "Resume Spotify.", {"device": DEVICE}, [], RW),
    "spotify_next": (t_spotify_next, "Skip to the next Spotify track.", {"device": DEVICE}, [], RW),
    "spotify_previous": (t_spotify_previous, "Go back to the previous Spotify track.", {"device": DEVICE}, [], RW),
    "spotify_volume": (t_spotify_volume, "Set Spotify volume on a device, 0 to 100. Start low, such as 10.",
                       {"level": {"type": "integer", "minimum": 0, "maximum": 100}, "device": DEVICE}, ["level"], RW),
    "spotify_now_playing": (t_spotify_now_playing, "What Spotify is playing: track, artists, album, device and progress, and whether the song is saved.",
                            {}, [], RO),
    "spotify_save_current": (t_spotify_save_current, "Save the song Spotify is playing to Trevor's library.", {}, [], RW),
    "print_ink_label": (t_print_ink_label, "Print One With Arts' ink label (the app's Print label) for a saved ink or "
                        "one tub, on the named shop printer. Give exactly one of ink or tub. A wrong name is an error; "
                        "an ambiguous name, or an ink with 2+ tubs, returns the choices and prints nothing. The answer "
                        "says if the queue finished the job or it is still waiting.",
                        {"ink": {"type": "string", "description": "Ink name, Pantone code or ink id"},
                         "tub": {"type": "integer", "description": "Tub id, e.g. 121"},
                         "copies": {"type": "integer", "minimum": 1, "maximum": 5, "default": 1},
                         "printer": {"type": "string", "enum": ["upstairs", "downstairs"], "default": "upstairs",
                                     "description": "upstairs is POLONO_PL60 on this Mac; downstairs is Knaon_Printer_1 "
                                                    "on the shop Mac"},
                         "order_name": {"type": "string", "description": "Order name on the label; default the tub's note"}},
                        [], RW),
    "open_order": (t_open_order, "Put a One With Arts order on a Mac's screen: its staff dashboard page in Chrome, "
                   "or its open tab brought to the front. A customer name matches open orders only, misspellings "
                   "included; 2+ matches return the choices and open nothing. The answer says opened only after "
                   "the Mac's front tab shows the order; a locked, asleep or signed-out Mac is said as such.",
                   {"order": {"type": "string", "description": "Order number (e.g. 560) or a customer name"},
                    "mac": {"type": "string", "enum": ["main", "shop"],  # open_order.MACS, not imported until called
                            "description": "main is this Mac; shop is the shop Mac"}},
                   ["order", "mac"], RW),
    "save_defect_photo": (t_save_defect_photo, "Save the photo of a bad shirt with its order. It takes the image(s) he "
                          "texted to himself in the last 60 minutes, so ask him to text it first. Say saved only when "
                          "the answer holds a saved path. Set fine when he says the shirt is fine: it is kept apart from the "
                          "photos for the vendor.",
                          {"order": {"type": "integer", "description": "One With Arts order number"},
                           "garment": {"type": "string", "description": "Kind of garment, e.g. tee, hoodie"},
                           "color": {"type": "string", "description": "Garment color"},
                           "size": {"type": "string", "description": "Garment size"},
                           "defect": {"type": "string", "description": "What is wrong, in a word or two, e.g. hole; "
                                                                       "required unless fine"},
                           "fine": {"type": "boolean", "description": "He says the shirt is fine"}},
                          ["order", "garment", "color", "size"], RW),
    "owa_orders": (t_owa_orders, "List One With Arts' open orders under the dashboard's column titles: Needs Review, "
                   "Awaiting Payment, Print Ready, Pick Up Ready, Payment Needed. The answer for live orders by column "
                   "(due date, pieces, garments, prints), so use it over the Open orders block, which can be hours old. "
                   "Read from prod read-only; the answer says when it was read. No prices or contact details.",
                   {"column": {"type": "string", "description": "One column title, e.g. Print Ready; omit for all five"}},
                   [], RO),
    "owa_top_customers": (t_owa_top_customers, "One With Arts' top customers or businesses by money or by orders, from "
                          "orders in production, ready or completed. Each row: name, company, order count, total before "
                          "sales tax, last order day, difficulty 1 to 10 (10 is hardest; trend up is getting harder), and "
                          "any opt-out from texts or marketing email. Read-only from prod; no phone or email address.",
                          {"group_by": {"type": "string", "enum": ["customer", "business"],
                                        "description": "Default customer"},
                           "sort": {"type": "string", "enum": ["total", "orders"], "description": "Default total"},
                           "from": {"type": "string", "description": "First Pacific day orders were made, YYYY-MM-DD"},
                           "to": {"type": "string", "description": "Last Pacific day, included, YYYY-MM-DD"},
                           "min_order_total": {"type": "number", "description": "Leave out orders under this many dollars"},
                           "min_order_pieces": {"type": "integer", "description": "Leave out orders under this many pieces"},
                           "max_difficulty": {"type": "integer", "description": "1 to 10: leave out harder customers; "
                                                                                "unrated ones stay"},
                           "limit": {"type": "integer", "description": "1 to 200, default 25; ties with the last row "
                                                                       "are added"}}, [], RO),
    "owa_schema": (t_owa_schema, "The One With Arts tables and columns owa_query may read, with types and the order "
                   "state ids. Call it before owa_query. Password, token and other secret columns are not readable.",
                   {"table": {"type": "string", "description": "One table's name, e.g. Order; omit for all"}}, [], RO),
    "owa_query": (t_owa_query, "Answer any other question about One With Arts' data with SQL, read-only from prod. One "
                  "SELECT (or WITH ... SELECT) in PostgreSQL, no comments. Quote mixed-case names such as \"User\", "
                  "and give each output column a distinct name. When rows are customers, also select the difficulty "
                  "columns (User.difficultyScore, User.difficultyTrend, and Lead.difficultyScore, Lead.difficultyTrend, "
                  "Lead.difficultyEdited, linked by Lead.userId). Times are UTC. At most 200 rows come back.",
                  {"sql": {"type": "string", "description": "The SELECT, at most 5,000 characters"}}, ["sql"], RO),
    "owa_customer": (t_owa_customer, "Look up a One With Arts customer by name or company (part of a name is enough): up to "
                     "10 matches, each with customer id, company, difficulty, order count and last order time. Read-only "
                     "from prod; no phone or email address.",
                     {"name": {"type": "string", "description": "Part of a first and last name, or of a company name"}},
                     ["name"], RO),
    "owa_order_detail": (t_owa_order_detail, "One order or quote of One With Arts by its number: state id, when it was made, "
                         "pieces, total price, final price, sales tax and the customer, then each line's style, color, sizes "
                         "and counts. Read-only from prod. For more columns use owa_schema and owa_query.",
                         {"order": {"type": "integer", "description": "The order number"}}, ["order"], RO),
    "owa_recent_quotes": (t_owa_recent_quotes, "The newest One With Arts orders, quotes included (quotes waiting on "
                          "review are in Needs Review, state 1), newest first, with state id, pieces, total price and customer. The "
                          "answer lists the state ids. Read-only from prod.",
                          {"limit": {"type": "integer", "description": "1 to 50, default 10"},
                           "state": {"type": "integer", "description": "Only orders in this state id, 0 to 6; omit for all"}},
                          [], RO),
    "owa_order_discount": (t_owa_order_discount, "Set a discount or credit on a One With Arts order. Call it without "
                           "confirm first: it saves nothing and returns the order, customer, note, and discount, total "
                           "and balance before and after. Read Trevor all of them. Call again with confirm only after "
                           "his spoken yes to those exact numbers. If the numbers changed, read the new ones and ask "
                           "again. Sends the customer nothing.",
                           {"order": {"type": "integer", "description": "Order number, e.g. 560"},
                            "amount": {"type": "number", "description": "The discount's new value in dollars, not an "
                                                                        "amount added to it; 0 clears it"},
                            "reason": {"type": "string", "description": "Why, saved as the discount's note; needed "
                                                                        "when amount is above 0"},
                            "confirm": {"type": "object", "description": "Only after his yes: totalBefore and "
                                                                         "totalAfter exactly as previewed",
                                        "properties": {"totalBefore": {"type": "number"},
                                                       "totalAfter": {"type": "number"}}}},
                           ["order", "amount"], RW),
    "botwork_needs": (t_botwork_needs, "List the jobs waiting on each botwork person (Chang, Weslee, Korbin): their "
                      "Needs you lane, with project, job title, what is asked and how long it has waited. Read-only; "
                      "a Mac that is asleep is said so. Say the names as given.",
                      {"person": {"type": "string", "description": "One name (e.g. chang); omit for everyone"}}, [], RO),
    "empty_trash": (t_empty_trash, "Permanently deletes everything in the main Mac's Trash and iCloud Drive Trash "
                    "(external drives' Trash is left alone), right away, with no dry run or second yes: run it when "
                    "Trevor asks.", {}, [], RW),
    "scrum_run_next": (t_run_next, "Start a job for the top open backlog item now (the dashboard's Run now).",
                       {"project": PROJECT}, ["project"], RW),
    "closed_chats": (t_closed_chats, "The closed chats left for Trevor (left, with why each was left and a not_sorted "
                     "count of those not yet sorted) and the ones the daily triage or he dismissed (dismissed), newest "
                     "first, at most 20 of each with totals. Use it to find a chat's session before closed_chat_restore.",
                     {"query": {"type": "string", "description": "Words the chat's first ask, end, reason, folder or "
                                                                 "backlog item holds; omit for all"}}, [], RO),
    "closed_chat_restore": (t_closed_chat_restore, "Bring a dismissed chat back into closed chats. Find its session with "
                            "closed_chats first.", {"session": {"type": "string", "description": "The full session id "
                                                                "closed_chats lists"}}, ["session"], RW),
}


DECIDE_ACTIONS = ("scrum_answer", "scrum_job_action")
TOOL_GROUPS = ("read", "act", "decide")
# FIXED FOR GOOD (job 3144): the Claude app asks Trevor to "always allow" a tool again whenever its name,
# description or inputs change, so tools/list is this literal and tests/mcp_tools_list.json holds it byte for byte.
# A new ability is a new TOOLS entry (an action), never a change here. Nothing here is built from TOOLS.
_HOW = '\nPass action, and its inputs in params. The read action "actions" says what each action takes.'
_INPUT = {"type": "object",
          "properties": {"action": {"type": "string", "description": "Which action to run"},
                         "params": {"type": "object", "description": "The action's inputs", "additionalProperties": True}},
          "required": ["action"], "additionalProperties": True}


def _fixed(name, rule, annotations):
    return {"name": name, "description": rule + _HOW, "annotations": annotations, "inputSchema": _INPUT}


FIXED_TOOLS = (
    _fixed("read", "Look here before asking Trevor anything: notes, contacts, messages, scrum jobs and the phone rules "
                   "(they end with the open orders) often hold the answer.", {"readOnlyHint": True, "openWorldHint": False}),
    _fixed("act", "Every message to anyone but Trevor goes through Message Helper, which writes it too; say queued, "
                  "held, started or sent only as this tool's reply says it.",
           {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}),
    _fixed("decide", "Read the question and its options to Trevor and take his spoken yes first; never answer for him.",
           {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}),
)


def group_of(action):
    """The public tool an action lives in: read (annotation RO), decide (answer/job action), else act."""
    if action in DECIDE_ACTIONS:
        return "decide"
    return "read" if TOOLS[action][4] is RO else "act"


def _actions_of(group):
    return [a for a in TOOLS if group_of(a) == group]


def t_actions(a):
    """Every action with its tool and inputs, built from TOOLS on each call."""
    name = a.get("name")
    if name and name not in TOOLS:
        raise ToolError(f"no action {name!r}; omit name for every action")
    return json.dumps([{"action": n, "tool": group_of(n), "description": TOOLS[n][1],
                        "params": {_pub(k): v for k, v in TOOLS[n][2].items()},
                        "required": [_pub(k) for k in TOOLS[n][3]]}
                       for n in ([name] if name else TOOLS)])


def action_index():
    """One line per tool for the opening text: each action with its inputs, ? marking an optional one."""
    def sig(n):
        return f"{n}({', '.join(_pub(k) + ('' if k in TOOLS[n][3] else '?') for k in TOOLS[n][2])})"
    return ('Actions by tool, inputs in params (read action "actions" gives details):\n'
            + "\n".join(f"{g}: {', '.join(map(sig, _actions_of(g)))}" for g in TOOL_GROUPS))


def _pub(k):
    """A handler param named action is public as job_action, since the grouped tools use action to pick the handler."""
    return "job_action" if k == "action" else k


def tool_list():
    """The three fixed tools (read, act, decide); see FIXED_TOOLS."""
    return list(FIXED_TOOLS)


def _as_type(name, v, spec):
    """v as the type its TOOLS spec declares, or a ToolError: 560 for a text input is "560", "10" for a whole number
    is 10, and a "false" string never reads as true."""
    kind = spec.get("type")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    number = isinstance(v, (int, float)) and not isinstance(v, bool)
    if kind == "string" and not isinstance(v, str):
        if not number:
            raise ToolError(f"{name} must be text")
        return str(v)
    if kind == "integer" and (not number or isinstance(v, float)):
        if not (isinstance(v, str) and re.fullmatch(r"-?[0-9]{1,18}", v.strip())):
            raise ToolError(f"{name} must be a whole number")
        return int(v)
    if kind == "boolean" and not isinstance(v, bool):
        if str(v).lower() not in ("true", "false"):
            raise ToolError(f"{name} must be true or false")
        return str(v).lower() == "true"
    if kind == "object" and isinstance(v, dict):
        return {**v, **{k: _as_type(f"{name}.{k}", v[k], sub) for k, sub in spec.get("properties", {}).items()
                        if v.get(k) is not None}}
    return v


def _typed(action, args):
    """The open params object carries no types for the client, so the server holds each input to its type in TOOLS."""
    if action in ("scrum_message_find", "scrum_message_read") and not isinstance(args.get("query", ""), (str, type(None))):
        raise ToolError("query must be text")  # job 3109: a name is never a number, so none is turned into text here
    for k, spec in TOOLS[action][2].items():
        if args.get(k) is not None:
            args[k] = _as_type(_pub(k), args[k], spec)


_INFLIGHT = 0
_INFLIGHT_LOCK = threading.Lock()


def inflight_count() -> int:
    """tools/call requests running right now."""
    with _INFLIGHT_LOCK:
        return _INFLIGHT


# Job 3158: the word an act reply's say starts with when the action's reply has no sentence of its own; any other act
# action is Done.
ACT_VERBS = {"scrum_add": "Queued", "scrum_run_next": "Queued", "take_note": "Queued", "send_me_text": "Sent",
             "message_send": "Sent", "sessions_send": "Sent"}


def say_time():
    """The call's time as pacific() gives it."""
    return _pacific_at(_now())


def act_say(action, reply):
    """Job 3158: an act action's reply with `say`, the one true sentence a voice chat may say, ending with the Pacific
    time. A dict (or a JSON object as text) keeps its own say, else gets ACT_VERBS' word; a plain text reply becomes
    {"say": its first line as a sentence} (and "reply": the whole text as it was, unless the say is it word for word);
    anything else is {"say", "result"}."""
    at = f" At {say_time()}."

    def sentence(text):
        text = " ".join(str(text).split())
        return text if text.endswith((".", "!", "?")) else text + "."
    if isinstance(reply, str):
        try:
            parsed = json.loads(reply)
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            first = next((ln for ln in reply.splitlines() if ln.strip()), "") or f"{ACT_VERBS.get(action, 'Done')}."
            return {"say": sentence(first) + at, **({"reply": reply} if reply != sentence(first) else {})}
        reply = parsed
    if isinstance(reply, dict):
        own = reply.get("say") if isinstance(reply.get("say"), str) and reply["say"].strip() else None
        return {**reply, "say": sentence(own or ACT_VERBS.get(action, "Done")) + at}
    return {"say": f"{ACT_VERBS.get(action, 'Done')}.{at}", "result": reply}


RECEIPT_CALLS = ("message_send", "scrum_answer", "scrum_job_action", "send_me_text", "sessions_send")


def _call_tool(name, args):
    global _INFLIGHT
    if name in TOOL_GROUPS:
        args = dict(args) if isinstance(args, dict) else {}
        action = args.pop("action", None)
        params = args.pop("params", None)
        if isinstance(params, str):
            try:
                params = json.loads(params or "{}")
            except ValueError:
                pass
        if params is not None and not isinstance(params, dict):
            return {"content": [{"type": "text", "text": "params must be an object"}], "isError": True}
        args.update(params or {})  # flat inputs still work beside params, for chats opened before job 3144
        if not isinstance(action, str) or action not in TOOLS:
            return {"content": [{"type": "text", "text": f"action must be one of {', '.join(_actions_of(name))}"}],
                    "isError": True}
        if group_of(action) != name:
            return {"content": [{"type": "text", "text": f"{action} is an action of the {group_of(action)} tool, not {name}"}],
                    "isError": True}
        if "job_action" in args:
            args["action"] = args.pop("job_action")
        missing = [_pub(k) for k in TOOLS[action][3] if args.get(k) in (None, "")]
        if missing:
            return {"content": [{"type": "text", "text": f"{action} needs {', '.join(missing)}"}], "isError": True}
        name = action
    if name not in TOOLS:
        return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}
    with _INFLIGHT_LOCK:
        _INFLIGHT += 1
    try:
        args = dict(args) if isinstance(args, dict) else {}
        _typed(name, args)
        result = with_receipt(name, args) if name in RECEIPT_CALLS else TOOLS[name][0](args)
    except ToolError as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT -= 1
    if group_of(name) == "act" and not isinstance(result, Blocks):
        result = act_say(name, result)
    if isinstance(result, Blocks):
        content = list(result)
    else:
        content = [{"type": "text", "text": result if isinstance(result, str) else json.dumps(result, indent=1)}]
    if name != "scrum_drafts" and (notice := draft_notice()):
        content.append({"type": "text", "text": notice})
    if text := sanmar_notice():
        content.append({"type": "text", "text": text})
    return {"content": content, "isError": False}


ACTIONS_LOG_MAX = 1_000_000  # bytes of mcp-actions.log before it moves to mcp-actions.log.1
_ACTIONS_LOCK = threading.Lock()
LOG_PROJECT = re.compile(r"[\w .-]{1,64}")
LOG_JOB = re.compile(r"[\w.-]{1,80}")


def actions_log_path() -> Path:
    return Path(os.environ.get("SCRUM_MCP_ACTIONS_LOG") or state_dir() / "mcp-actions.log")


def log_action(record: dict) -> None:
    """Append record as one JSON line to actions_log_path(). A line that would pass ACTIONS_LOG_MAX first moves the file
    to <name>.1 (replacing any older one). Never raises: a log that cannot be written changes nothing. Under unittest
    the real default path is never written."""
    try:
        path = actions_log_path()
        if "unittest" in sys.modules and path == Path.home() / ".claude" / "trevskills-scrum" / "mcp-actions.log":
            return
        line = (json.dumps(record) + "\n").encode()
        with _ACTIONS_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            if size and size + len(line) > ACTIONS_LOG_MAX:
                os.replace(path, path.with_name(path.name + ".1"))
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
    except Exception:
        pass


def _log_call(name, args, result, started, began, outcome):
    """The one log line of a call_tool call: names, outcome, time and reply length only, never text."""
    try:
        a = dict(args) if isinstance(args, dict) else {}
        group = isinstance(name, str) and name in TOOL_GROUPS
        called = a.pop("action", None) if group else name  # job 3277: taken out first, as params may hold its own action
        params = a.get("params")
        if isinstance(params, str):
            try:
                params = json.loads(params or "{}")
            except ValueError:
                params = None
        if isinstance(params, dict):
            a.update(params)
        action = called if isinstance(called, str) and called in TOOLS else "unknown"
        tool = name if isinstance(name, str) and (name in TOOLS or group) else "unknown"
        text = ""
        if isinstance(result, dict):
            text = ((result.get("content") or [{}])[0]).get("text") or ""
        job = a.get("job_id")
        if action == "scrum_add" and outcome == "ok":
            job = None
            try:
                reply = json.loads(text)
            except ValueError:
                reply = None
            if isinstance(reply, dict):
                if reply.get("added") is False:
                    outcome = "refused"
                else:
                    job = reply.get("id")
        record = {"t": round(started, 3), "tool": tool, "action": action, "outcome": outcome,
                  "ms": int((time.monotonic() - began) * 1000), "chars": len(text)}
        project = a.get("project")
        if isinstance(project, str) and LOG_PROJECT.fullmatch(project):
            record["project"] = project
        if isinstance(job, (str, int)) and not isinstance(job, bool) and LOG_JOB.fullmatch(str(job)):
            record["job"] = str(job)
        log_action(record)
    except Exception:
        pass


def call_tool(name, args):
    """_call_tool, then one line in mcp-actions.log (log_action). An exception in it never drops the connection (job
    3109): the reply is an isError result naming the action and the exception's type, nothing of its text."""
    started, began = time.time(), time.monotonic()
    try:
        result = _call_tool(name, args)
    except (Exception, SystemExit) as e:  # board.py refuses with SystemExit
        _log_call(name, args, None, started, began, "error")
        called = args.get("action") if isinstance(name, str) and name in TOOL_GROUPS and isinstance(args, dict) else name
        label = called if isinstance(called, str) and called in TOOLS else "the tool"
        sys.stderr.write(f"{label}: {type(e).__name__}\n{''.join(traceback.format_tb(e.__traceback__))}")
        return {"content": [{"type": "text", "text": f"{label} failed ({type(e).__name__})"}], "isError": True}
    _log_call(name, args, result, started, began, "refused" if result.get("isError") else "ok")
    return result


def rpc(msg):
    """One JSON-RPC message → response dict, or None for a notification."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "invalid request"}}
    if "id" not in msg:
        return None
    mid, method, params = msg["id"], msg["method"], msg.get("params")
    params = params if isinstance(params, dict) else {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in SUPPORTED else PROTOCOL, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "trevskills-scrum", "version": "1.0"},
                  "instructions": opening_text()}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_list()}
    elif method == "scrum/inflight":
        result = {"inflight": inflight_count()}
    elif method == "tools/call":
        result = call_tool(params.get("name"), params.get("arguments"))
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


class Handler(BaseHTTPRequestHandler):
    server_version = "trevskills-scrum-mcp"
    sys_version = ""
    SECRET = ""

    def log_message(self, fmt, *args):  # never log paths: they carry the secret
        sys.stderr.write(f"{self.log_date_time_string()} {self.command} {args[1] if len(args) > 1 else ''}\n")

    def reply(self, code, obj=None, extra=()):
        body = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(code)
        if obj is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        path = urlparse(self.path).path.rstrip("/")
        given = path.rsplit("/", 1)[-1] if path.startswith("/mcp/") else ""
        auth = self.headers.get("Authorization") or ""
        if path == "/mcp" and auth.startswith("Bearer "):
            given = auth[7:].strip()
        return bool(given) and hmac.compare_digest(given.encode(), self.SECRET.encode())

    def gate(self):
        """True when the request may go on; else the refusal is sent."""
        if not self.authed():
            time.sleep(0.25)
            self.reply(404)
            return False
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ALLOWED_ORIGINS:
            self.reply(403, {"error": "forbidden origin"})
            return False
        return True

    def do_GET(self):  # no server-initiated stream
        if self.gate():
            self.reply(405, None, [("Allow", "POST")])

    def do_DELETE(self):
        if self.gate():
            self.reply(405, None, [("Allow", "POST")])

    def do_POST(self):
        if not self.gate():
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            self.close_connection = True
            return self.reply(413 if n > MAX_BODY else 400, {"error": "bad body length"})
        try:
            msg = json.loads(self.rfile.read(n) or b"null")
        except ValueError:
            return self.reply(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        if isinstance(msg, list):  # 2025-03-26 batches
            out = [r for r in (rpc(m) for m in msg) if r is not None]
            return self.reply(200, out) if out else self.reply(202)
        r = rpc(msg)
        return self.reply(202) if r is None else self.reply(200, r)


def tailnet_name():
    exe = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    try:
        out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=10).stdout
        return json.loads(out)["Self"]["DNSName"].rstrip(".")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def public_url_path() -> Path:
    return Path(os.environ.get("SCRUM_MCP_PUBLIC_URL_FILE") or Path.home() / ".claude" / "trevskills-scrum" / "mcp-public-url")


def connector_url():
    p = public_url_path()
    base = p.read_text().strip().rstrip("/") if p.exists() else ""
    if base:
        return f"{base}/mcp/{load_secret()}"
    host = tailnet_name() or "<your-mac>.<tailnet>.ts.net"
    return f"https://{host}:{FUNNEL_PORT}/mcp/{load_secret()}"


def install_launchagent(port):
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    logs = Path.home() / ".claude" / "trevskills-scrum"
    logs.mkdir(parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [sys.executable, str(Path(__file__).resolve()), "--port", str(port)],
        # Interactive: launchd does not throttle the bridge's CPU and I/O while the Mac is busy (print_ink_label waits
        # on a render there).
        "RunAtLoad": True, "KeepAlive": True, "ProcessType": "Interactive",
        "StandardOutPath": str(logs / "mcp-bridge.log"), "StandardErrorPath": str(logs / "mcp-bridge.log")}))
    subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
    subprocess.run(["launchctl", "load", str(plist)], check=True)
    print(f"LaunchAgent {LABEL} loaded from {plist}")


def install_watch(port):
    """Job 3475: install connector_watch.py's LaunchAgent; a failure is logged and never stops the connector."""
    try:
        import connector_watch
        connector_watch.ensure_installed(port)
    except (Exception, SystemExit) as e:  # noqa: BLE001 - the connector serves without its watch
        sys.stderr.write(f"the connector watch was not installed: {e.__class__.__name__}: {e}\n")


def make_server(port, secret):
    Handler.SECRET = secret
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--print-url", action="store_true", help="print the connector URL (it holds the secret) and exit")
    ap.add_argument("--launchagent", action="store_true", help="install and load a LaunchAgent that keeps this running")
    a = ap.parse_args(argv)
    secret = load_secret()
    if a.print_url:
        return print(connector_url())
    if a.launchagent:
        return install_launchagent(a.port)
    srv = make_server(a.port, secret)
    print(f"trevskills-scrum MCP on 127.0.0.1:{a.port} → {dashboard()}  (--print-url for the connector URL)", flush=True)
    threading.Thread(target=session_send_mod().watch_loop, name="sessions-watch", daemon=True).start()
    threading.Thread(target=install_watch, args=(a.port,), daemon=True).start()
    threading.Thread(target=messages_refresh_loop, name="messages-refresh", daemon=True).start()
    try:
        import notes_index  # beside this file; it imports notes.py, which imports this module
        notes_index.start()
    except Exception as e:  # noqa: BLE001 - without the index a search walks the files, and the connector still serves
        sys.stderr.write(f"the notes index did not start: {e.__class__.__name__}: {e}\n")
    srv.serve_forever()


if __name__ == "__main__":
    main()
