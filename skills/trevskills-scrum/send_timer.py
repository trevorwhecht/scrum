#!/usr/bin/env python3
"""The send timer (job 3476): makes each approved message with a send time go out at that time.

serve.py `timed_send_tick` calls tick() for every registered project about every 20 s. It starts no Claude session and reads
no launch gate, finish-first, cool-down or usage allowance, so a busy Mac never holds a message back. board.py send-at (or
Trevor's own "Send these words" pick) puts a send in jobs/<id>/timed-send.json; an entry's `status` is
  armed     waiting for its time, or refused with nothing sent and tried again each tick until `stale_after`
  sending   written before the attempt; found on a later tick it means a crash, so the send is never tried again
  sent      out; `reported` once its line is in report.md
  failed    it will not go by itself; Trevor is texted (`final_told`) and asked on the job (`asked`)
  unarmed   an approved send nobody put on the timer; kept only to remember its text (`late_told`)
All state is on disk, so a restart of serve.py carries on.

  send_timer.py live-check    read-only: exit 75 while no timed send has come due, 0 when each was attempted within 5
                              minutes of its time, else 1
"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

import board

LATE_S = 5 * 60  # an approved send still unsent this long after its time is texted
SEND_TIMEOUT_S = 180
CHECK_TIMEOUT_S = 60
NOT_RUNNING = "the send timer was not running"
NO_CHECK = "the check could not run"
UNSURE = "the send may or may not have gone out, check the thread"
NOT_ARMED = "it was approved but never put on the send timer"
CLOSED = ("done", "aborted")
APPROVING_PICKS = ("Send these words", "Approve")
ASKED: dict = {}  # str(questions.log) -> ((mtime, size), asked_sends' result): the log is large and rarely changes between ticks


def log(root, job_id, text) -> None:
    try:
        with open(Path(root) / "timed-send.log", "a", encoding="utf-8") as f:
            f.write(f"{board.now()} {job_id} {' '.join(str(text).split())}\n")
    except OSError as e:
        print(f"timed send: {job_id}: {text} (not logged: {e})", file=sys.stderr, flush=True)


def message_repo():
    """The registered messageManager repo, None when there is none."""
    return next((p for p in board.projects().values() if p.name.lower() == board.MESSAGE_REPO), None)


def uv_path() -> str:
    """uv on PATH, else where it is installed: serve.py's own PATH may lack both."""
    homebrew = "/opt/homebrew/bin/uv"
    return shutil.which("uv") or next((p for p in (homebrew, str(Path.home() / ".local" / "bin" / "uv")) if os.access(p, os.X_OK)), homebrew)


def send_argv(record) -> list:
    """`message_helper send` with every field the draft holds; `--field=value`, so a value may start with a dash."""
    argv = [uv_path(), "run", "python", "-m", "message_manager.core.message_helper", "send", record["id"],
            f"--person={record['person']}", f"--channel={record['channel']}", f"--text={record['text']}"]
    if record.get("subject") is not None:
        argv.append(f"--subject={record['subject']}")
    for field in ("cc", "attach"):
        argv += [f"--{field}={v}" for v in record.get(field) or []]
    return [*argv, "--yes"]


def deliver(record, repo, run):
    """(status, reason) of one attempt: `sent`, `refused` (nothing went out, it can be tried again) or `failed`."""
    try:
        out = run(send_argv(record), cwd=str(repo), capture_output=True, text=True, errors="replace", timeout=SEND_TIMEOUT_S, check=False)
        result = json.loads((out.stdout or "").strip().splitlines()[-1])
        status, reason = result["status"], str(result.get("reason") or "")
    except (FileNotFoundError, PermissionError) as e:  # the command never started
        return "refused", f"the send command could not start ({type(e).__name__})"
    except Exception:  # a timeout, no output, output that is not its one JSON object
        return "failed", UNSURE
    if status not in ("sent", "refused", "failed"):
        return "failed", UNSURE
    return status, reason or ("" if status == "sent" else "Message Helper gave no reason")


def run_check(path, repo, run):
    """("send", ""), ("stop", its last output line) on exit 1, or ("retry", NO_CHECK) when it gave no answer."""
    if not path.is_file():
        return "retry", NO_CHECK
    try:
        out = run(["python3", str(path)], cwd=str(repo), capture_output=True, text=True, errors="replace", timeout=CHECK_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return "retry", NO_CHECK
    if out.returncode == 0:
        return "send", ""
    if out.returncode != 1:
        return "retry", NO_CHECK
    lines = [ln.strip() for ln in ((out.stdout or "").strip() or (out.stderr or "")).splitlines() if ln.strip()]
    return "stop", lines[-1] if lines else "no detail"


def job_row(root, job_id):
    return next((j for j in board.read_board(root)["jobs"] if j.get("id") == job_id), None)


def closed(job) -> bool:
    return job is None or job.get("stage") in CLOSED


class Entry:
    """One timed-send.json entry with the file it is saved to. The caller holds board.timed_send_lock."""

    def __init__(self, root, job_id, entries, data):
        self.root, self.job_id, self.entries, self.data = root, job_id, entries, data

    def save(self, **fields):
        if any(self.data.get(k) != fields[k] for k in ("status", "reason") if k in fields):
            log(self.root, self.job_id, f"{self.data.get('draft_id')} to {self.data['recipient']}: {fields.get('status', self.data['status'])}"
                + (f", {fields['reason']}" if fields.get("reason") else ""))
        self.data.update(fields)
        board.write_timed_sends(self.root, self.job_id, self.entries)

    def ready(self, clock):
        """The draft record when this send may go now; None when it may not, with why saved (or nothing, on a closed job)."""
        job = job_row(self.root, self.job_id)
        if closed(job):
            return None
        if clock() >= board.offset_epoch(self.data["stale_after"]):
            return self.save(status="failed", reason=self.data.get("reason") or NOT_RUNNING)
        if job["stage"] != "waiting" or job.get("paused"):
            return self.save(reason="the job is paused" if job.get("paused") else f"the job is at {job['stage']}, not waiting")
        _, record, why = board.approved_draft(self.root, self.job_id, self.data["draft_id"])
        if record is None:
            return self.save(status="failed", reason=f"its approval or draft no longer matches: {why}")
        return record

    def attempt(self, clock, run):
        record = self.ready(clock)
        if record is None:
            return
        repo = message_repo()
        if repo is None:
            return self.save(reason="the messageManager repo is not registered on this Mac")
        tried = {"attempted_at": self.data.get("attempted_at") or board._iso(clock())}  # the first try, for live_check
        if self.data.get("check"):
            verdict, why = run_check(Path(self.root).resolve() / "jobs" / self.job_id / self.data["check"], repo, run)
            if verdict != "send":
                return self.save(status="failed" if verdict == "stop" else "armed", reason=why, **tried)
            record = self.ready(clock)  # the check took up to a minute: Trevor may have moved the job meanwhile
            if record is None:
                return
        self.save(status="sending", reason=None, **tried)
        status, reason = deliver(record, repo, run)
        self.save(status="armed" if status == "refused" else status, reason=reason or None,
                  **({"sent_at": board._iso(clock())} if status == "sent" else {}))


def report(root, job_id, line) -> None:
    path = Path(root) / "jobs" / job_id / "report.md"
    old = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    with open(path, "a", encoding="utf-8") as f:
        f.write(("\n" if old and not old.endswith("\n") else "") + line + "\n")


def finish(root, job_id, entries, asks) -> None:
    """Write each sent entry's SENT line once, then close the job when none of its timed sends is left: a failed one is left
    until Trevor was asked about it, and an approved one not on the timer yet is left too."""
    for e in entries:
        if e["status"] == "sent" and not e.get("reported"):
            record = board.read_draft(e["draft_id"])[0] or {}
            words = str(record.get("text") or "(the draft file is gone)").replace("\r\n", "\n").replace("\n", "\\n")  # report.md: one line a message
            report(root, job_id, f"SENT {board.pacific_time(board.offset_epoch(e['sent_at']))} to {e['recipient']} by "
                                 f"{record.get('channel', 'an unknown channel')}: {words}")
            e["reported"] = True
            board.write_timed_sends(root, job_id, entries)
    sent = [e for e in entries if e["status"] == "sent"]
    job = job_row(root, job_id)
    if not sent or closed(job) or job["stage"] != "waiting" or job.get("paused") or not job.get("sendAt"):
        return
    if any(e["status"] in ("armed", "sending") for e in entries):
        if (wait := board.timed_wait(entries)) and wait["sendAt"] != job["sendAt"]:
            with board.locked_board(root) as b:
                live = board.find(b, job_id)
                if live["stage"] == "waiting" and live.get("sendAt"):
                    live.update(wait, updatedAt=board.now())
        return
    if any(e["status"] == "failed" and not e.get("asked") for e in entries) or unarmed(root, job_id, entries, asks):
        return
    path = Path(root) / "jobs" / job_id / "report.md"
    if not path.read_text(encoding="utf-8", errors="replace").rstrip().splitlines()[-1].startswith("Done:"):
        done = [f"{e['recipient']} by {(board.read_draft(e['draft_id'])[0] or {}).get('channel', 'an unknown channel')}" for e in sent]
        report(root, job_id, f"Done: sent to {', '.join(done)}.")
    board.cmd_set(root, job_id, ["stage=done"], expect="waiting")


def attempts(root, job_id, clock, run, asks) -> None:
    """Make every send of the job that is due, under its lock from the read to the written result."""
    path = Path(root) / "jobs" / job_id / board.TIMED_SEND_FILE
    if not path.exists():
        return
    with board.timed_send_lock(root, job_id):
        try:
            entries = board.read_timed_sends(root, job_id)
        except ValueError as e:  # set it aside, so the approved sends in it read as unarmed and Trevor is texted
            os.replace(path, path.with_name(path.name + ".bad"))
            log(root, job_id, f"{board.TIMED_SEND_FILE} is unreadable, moved to {path.name}.bad: {e}")
            return
        for data in entries:
            entry = Entry(root, job_id, entries, data)
            if data["status"] == "sending":  # the lock is ours, so whoever wrote it is gone
                entry.save(status="failed", reason=UNSURE)
            elif data["status"] == "armed" and clock() >= board.offset_epoch(data["send_at"]):
                entry.attempt(clock, run)
        finish(root, job_id, entries, asks)


def asked_sends(root) -> dict:
    """{job id: (pick date, sends)} of each job whose latest ask with `sends` was picked by Trevor himself with "Send these
    words" or "Approve", noted or not."""
    path = Path(root) / "questions.log"
    try:
        st = path.stat()
    except OSError:
        return {}
    stamp = (st.st_mtime_ns, st.st_size)
    if (hit := ASKED.get(str(path))) and hit[0] == stamp:
        return hit[1]
    latest = {}  # job -> [sends, the pick that answered them, still that ask's turn]
    for q in board._json_lines(path):
        if q.get("options"):
            if board.valid_sends(q.get("sends")):
                latest[q.get("job")] = [q["sends"], None, True]
            elif q.get("job") in latest:
                latest[q["job"]][2] = False  # a later question without sends: its picks answer something else
        elif "pick" in q and (ask := latest.get(q.get("job"))) and ask[2]:
            ask[1] = q
    out = {job: (pick.get("date"), sends) for job, (sends, pick, _) in latest.items()
           if pick and pick.get("pick") in APPROVING_PICKS and not pick.get("auto") and pick.get("by") != "auto-answer"}
    ASKED[str(path)] = (stamp, out)
    return out


def unarmed(root, job_id, entries, asks) -> list:
    """The approved sends with a send time that no timer entry covers and whose draft is unsent, as (send, epoch). An entry
    covers a send of the same draft that is on its way or out, or one to the same recipient put on the timer after that
    approval (a noted yes makes a new draft), unless its draft is another send of the same approval."""
    sources = [asks[job_id]] if job_id in asks else []
    if sends := board.approved_sends(root, job_id):
        at = json.loads((Path(root) / "jobs" / job_id / board.APPROVAL_FILE).read_text(encoding="utf-8")).get("at")
        sources.insert(0, (at, sends))
    out = {}
    for approved_at, sends in sources:
        drafts, since = {s.get("draft_id") for s in sends}, board._epoch(approved_at) or 0

        def covers(e, s):
            if e["status"] == "unarmed":
                return False
            if s.get("draft_id") and e["draft_id"] == s["draft_id"] and e["status"] in ("armed", "sending", "sent"):
                return True
            return board._same_words(e["recipient"]) == board._same_words(s["recipient"]) \
                and (board._epoch(e.get("armed_at")) or 0) >= since and (e["draft_id"] == s.get("draft_id") or e["draft_id"] not in drafts)
        for s in sends:
            due = board.offset_epoch(s.get("send_at"))
            if due is None or any(covers(e, s) for e in entries):
                continue
            record = board.read_draft(s["draft_id"])[0] if s.get("draft_id") else None
            if not (record and record.get("sent")):
                out.setdefault((s.get("draft_id"), board._same_words(s["recipient"]), due), s)
    return [(s, key[2]) for key, s in out.items()]


def tell(root, job_id, clock, alert, asks) -> None:
    """Text Trevor about each approved send of the job that is late or will not go, once each, and ask on the job about the
    ones that will not go. A text that fails is tried again on the next tick."""
    folder = Path(root) / "jobs" / job_id
    if not folder.is_dir() or not (job_id in asks or (folder / board.TIMED_SEND_FILE).exists() or (folder / board.APPROVAL_FILE).exists()):
        return
    with board.timed_send_lock(root, job_id):
        entries = board.read_timed_sends(root, job_id)
        job, now = job_row(root, job_id), clock()
        if closed(job):
            return

        def save():
            board.write_timed_sends(root, job_id, entries)

        def lead(e):
            return f"Job {job_id}'s message to {e['recipient']}", f"It was due {board.timed_text(board.offset_epoch(e['send_at']), now)}."
        failed = {}
        for e in entries:
            who, due = lead(e)
            why = str(e.get("reason") or NOT_RUNNING).rstrip(". ")
            if e["status"] == "failed":
                failed[id(e)] = text = f"{who} was not sent and will not be sent by itself. {due} Why: {why}."
                if not e.get("final_told") and alert(text):
                    e["final_told"] = True
                    save()
            elif e["status"] == "armed" and not e.get("late_told") and board.offset_epoch(e["send_at"]) + LATE_S <= now:
                stale = board.timed_text(board.offset_epoch(e["stale_after"]), now)
                if alert(f"{who} has not gone out. {due} Why: {why}. I keep trying until {stale}."):
                    e["late_told"] = True
                    save()
        told = {(e.get("draft_id"), board._same_words(e["recipient"]), board.offset_epoch(e["send_at"])) for e in entries if e["status"] == "unarmed"}
        for s, due_at in unarmed(root, job_id, entries, asks):
            if due_at + LATE_S > now or (s.get("draft_id"), board._same_words(s["recipient"]), due_at) in told:
                continue
            e = {"draft_id": s.get("draft_id"), "recipient": s["recipient"], "send_at": board._iso(due_at), "status": "unarmed",
                 "reason": NOT_ARMED, "late_told": True}
            who, due = lead(e)
            if alert(f"{who} has not gone out. {due} Why: {NOT_ARMED}."):
                entries.append(e)
                save()
        # The question parks the job, which holds its other sends, so it waits until none is armed. A job with a question
        # already open, or one a session is working on, keeps what it has: the text above told Trevor.
        ask = [e for e in entries if e["status"] == "failed" and not e.get("asked")]
        if not ask or job.get("paused") or any(e["status"] == "armed" for e in entries):
            return
        if job["stage"] == "waiting":
            board.cmd_ask(root, job_id, " ".join(failed[id(e)] for e in ask),
                          [f"Try again=resume {job_id}", f"Remove this job=abort {job_id} --cascade"], title="BUILDER_BLOCKED")
        for e in ask:
            e["asked"] = True
        save()


def tick(root, now=None, run=subprocess.run, alert=None) -> None:
    """One pass over a project's scrum folder: make the due sends first, then the texts (alert(text) -> bool), so a slow text
    never holds a send. A job that raises is logged and the others go on."""
    if run is subprocess.run and "unittest" in sys.modules:
        raise RuntimeError("a test must pass its own run: this sends real messages")
    root = Path(root)
    clock = time.time if now is None else lambda: now
    jobs = [j["id"] for j in board.read_board(root)["jobs"] if j.get("id") and j.get("stage") not in CLOSED]
    asks = asked_sends(root)
    steps = [("send", lambda i: attempts(root, i, clock, run, asks))]
    if alert is not None:
        steps.append(("text", lambda i: tell(root, i, clock, alert, asks)))
    for name, step in steps:
        for job_id in jobs:
            try:
                step(job_id)
            except (Exception, SystemExit) as e:
                note(root, job_id, f"{name}: {type(e).__name__}: {e}")


NOTED: dict = {}  # (root, job) -> the last failure logged, so a lasting one is one line, not one every tick


def note(root, job_id, text) -> None:
    if NOTED.get((str(root), job_id)) != text:
        NOTED[(str(root), job_id)] = text
        log(root, job_id, text)


def live_check(roots) -> int:
    """Read-only (this job's live check): 75 while no timed send has come due, 0 when each that did was attempted within
    LATE_S, else 1. A yes given after the send time counts from the yes. A job Trevor removed owes nothing."""
    now, good, bad = time.time(), 0, []
    for root in map(Path, roots):
        try:
            stage = {j.get("id"): j.get("stage") for j in board.read_board(root)["jobs"]}
        except (SystemExit, OSError) as e:
            bad.append(f"{root}: {e}")
            continue
        for path in sorted((root / "jobs").glob(f"*/{board.TIMED_SEND_FILE}")):
            job_id = path.parent.name
            try:
                entries = board.read_timed_sends(root, job_id)
            except (OSError, ValueError) as e:
                bad.append(f"{job_id}: {e}")
                continue
            for e in entries:
                due = max(board.offset_epoch(e["send_at"]), board._epoch(e.get("armed_at")) or 0)
                tried = board._epoch(e.get("attempted_at"))
                if tried is None and (now < due + LATE_S or stage.get(job_id) in (None, "aborted")):
                    continue
                if tried is not None and tried <= due + LATE_S:
                    good += 1
                else:
                    bad.append(f"{job_id}: to {e['recipient']}, due {board.pacific_time(due)}, "
                               + (f"attempted {board.pacific_time(tried)}" if tried else "never attempted"))
    if bad:
        print("\n".join(bad))
        return 1
    print(f"{good} timed sends attempted within 5 minutes of their time" if good else "no timed send has come due yet")
    return 0 if good else 75


if __name__ == "__main__":
    if sys.argv[1:] != ["live-check"]:
        sys.exit("usage: send_timer.py live-check")
    sys.exit(live_check([repo / "scrum" for repo in board.projects().values()]))
