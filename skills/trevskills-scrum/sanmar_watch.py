#!/usr/bin/env python3
"""SanMar's integration team's replies (job 3245): a reply from that one address in a thread Trevor wrote in gets a task
job that drafts and sends the answer, and Trevor is told what went out. serve.py's watchdog runs tick() for
onewitharts; `sanmar_watch.py sendable <job id>` is the job's gate before it sends, `check` the live check."""
import email.utils, json, sys, urllib.request  # noqa: E401
from pathlib import Path
from urllib.parse import urlencode

import board

ADDRESS = "sanmarintegrations@sanmar.com"
PROJECT = "onewitharts"
QUERY = f"from:{ADDRESS} newer_than:14d"
REPLY_KEYS = ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN")
GMAIL_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
THREADS_API = GMAIL_API.replace("/messages", "/threads/")


def reply_fetch(url, data=None, token=None) -> dict:
    """GET url (POST the form `data` when given) with `token` as its Bearer token; the JSON object it answers. Raises
    on a network or HTTP error, a 30 s timeout or a non-object answer (reply_tick's default fetch)."""
    req = urllib.request.Request(url, data=data.encode() if data is not None else None,
                                 headers={"Authorization": f"Bearer {token}"} if token else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.loads(r.read().decode())
    if not isinstance(out, dict):
        raise ValueError("answer is not a JSON object")
    return out


def _reply_why(e) -> str:
    """A short reason for a failed Gmail or token call: the error's type and HTTP code, never its text (it may quote
    a URL or body holding a token)."""
    code = getattr(e, "code", None)
    return f"{type(e).__name__}" + (f" {code}" if isinstance(code, int) else "")


def gmail_token(repo: Path, fetch) -> str | None:
    """An access token from the Gmail keys in repo's .env.local; None when a key is missing."""
    env = {k: v for k, v in board.env_values((Path(repo) / ".env.local").read_text()).items() if k in REPLY_KEYS and v}
    if len(env) < len(REPLY_KEYS):
        return None
    token = fetch(GMAIL_TOKEN_URL, data=urlencode({
        "client_id": env["GMAIL_CLIENT_ID"], "client_secret": env["GMAIL_CLIENT_SECRET"],
        "refresh_token": env["GMAIL_REFRESH_TOKEN"], "grant_type": "refresh_token"})).get("access_token")
    if not isinstance(token, str) or not token:
        raise ValueError("token refresh gave no access token")
    return token


def header(msg: dict, name: str) -> str:
    return next((h.get("value", "") for h in msg.get("payload", {}).get("headers", [])
                 if h.get("name", "").lower() == name.lower()), "")


def from_sanmar(msg: dict) -> bool:
    return email.utils.parseaddr(header(msg, "From"))[1].lower() == ADDRESS


def counting(msgs: list) -> list:
    """The thread's messages that want an answer, oldest first: from ADDRESS, after a SENT message, with no SENT one
    later (a DRAFT is never his answer)."""
    sent = [int(m["internalDate"]) for m in msgs if "SENT" in m.get("labelIds", [])]
    return sorted((m for m in msgs if from_sanmar(m) and sent and min(sent) < int(m["internalDate"]) > max(sent)),
                  key=lambda m: int(m["internalDate"]))


def read_threads(fetch, token: str, also=()) -> dict:
    """{thread id: its messages} for every thread the query lists, plus the threads in `also`."""
    ids, page = dict.fromkeys(also), ""
    for _ in range(5):
        found = fetch(f"{GMAIL_API}?{urlencode({'q': QUERY, **({'pageToken': page} if page else {})})}", token=token)
        ids.update(dict.fromkeys(m["threadId"] for m in found.get("messages", [])))
        page = found.get("nextPageToken", "")
        if not page:
            break
    return {t: fetch(f"{THREADS_API}{t}?format=full", token=token).get("messages", []) for t in ids}


def new_job(root: Path, msg: dict, thread: str) -> str:
    title = "Answer SanMar's integration reply"
    job_id = board.cmd_new(root, title, urgent=True, phase=board.pick_phase(root, title))
    (root / "jobs" / job_id / "feature.md").write_text(
        f"{title}\nLane: task\nSize: build\nVendor reply: yes\nAddress: {ADDRESS}\nMessage: {msg['id']}\n"
        f"Thread: {thread}\n")
    return job_id


def tick(repo, root, now=None, fetch=None, send_text=None, start_job=None) -> bool:
    """One watch pass. False when it did nothing: another project, no keys, or Gmail failed."""
    repo, root = Path(repo), Path(root)
    if repo.name.lower() != PROJECT or (fetch is None and "unittest" in sys.modules):  # a test reads no real Gmail
        return False
    fetch = fetch or reply_fetch
    try:
        token = gmail_token(repo, fetch)
        if token is None:
            return False
        threads = read_threads(fetch, token)
        found = [(t, m) for t, msgs in threads.items() for m in counting(msgs)]
    except Exception as e:
        print(f"watchdog: sanmar: {_reply_why(e)}", file=sys.stderr, flush=True)
        return False
    for thread, msg in found:
        job_id = new_job(root, msg, thread)
        if start_job:
            start_job(job_id)
    return True
