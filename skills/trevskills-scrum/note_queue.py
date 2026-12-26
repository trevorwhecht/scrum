#!/usr/bin/env python3
"""The queue of notes Trevor teaches by phone (take_note), the batches a note taker session files, and their undo log.

State lives in ~/.claude/trevskills-scrum/notes/ (or SCRUM_NOTES_DIR):
  queue.jsonl         one note a line, {"id", "text", "source", "at"}, waiting for a batch
  save-request        he said save: the next claim takes the queue at once
  batches/<id>.json   the notes one session took, its pid, the plan it handed in and what came of each note
  log.jsonl           one filed change a line: note text, file, before, after, action; an undo adds its own line
Every read-then-write holds one fcntl lock (.lock in that folder), and each file is replaced whole.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import secrets
import time
from pathlib import Path

NOTE_BATCH_COUNT = 10  # this many queued notes are claimed at once
NOTE_BATCH_CHARS = 1800  # or this many characters of them (scrum_add refuses text over 2,000)
NOTE_QUIET_SECS = 900  # or once the newest is this old: he stopped talking
NOTE_RETRY_MAX = 6 * 3600  # the longest wait before notes whose sessions keep dying are tried again


def notes_dir() -> Path:
    v = (os.environ.get("SCRUM_NOTES_DIR") or "").strip()
    return Path(v) if v else Path.home() / ".claude" / "trevskills-scrum" / "notes"


@contextlib.contextmanager
def locked(folder: Path | None = None):
    """The one lock over the queue, the batches and the log in `folder`. Not reentrant: a _name function expects it held."""
    folder = folder or notes_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def write(path: Path, text: str) -> None:
    """Replace `path` whole, through its real file, keeping its mode."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    if path.exists():
        tmp.chmod(path.stat().st_mode & 0o777)
    os.replace(tmp, path)


def read_lines(path: Path) -> list[dict]:
    """The JSON object lines of `path`; a missing file is empty."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in raw.split("\n") if line.strip()]


def write_lines(path: Path, rows: list[dict]) -> None:
    write(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def same(text: str) -> str:
    """A note's text with case and spacing ignored."""
    return " ".join(text.split()).casefold()


def _queue() -> list[dict]:
    return read_lines(notes_dir() / "queue.jsonl")


def enqueue(text: str, source: str = "phone") -> dict:
    """Queue one note. The same text still queued (ignoring case and spacing) is not queued twice."""
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise ValueError("a note needs text")
    with locked():
        rows = _queue()
        if twin := next((r for r in rows if same(r["text"]) == same(text)), None):
            return {"id": twin["id"], "reply": "already queued"}
        note = {"id": secrets.token_hex(4), "text": text, "source": source, "at": time.time()}
        write_lines(notes_dir() / "queue.jsonl", [*rows, note])
    return {"id": note["id"], "reply": "queued"}


def request_save() -> None:
    """Trevor said save: the next claim takes the queue without waiting. Kept while a session runs; dropped by due() when
    nothing is queued."""
    with locked():
        write(notes_dir() / "save-request", f"{time.time()}\n")


def due(now: float) -> str:
    """Why the queue is claimed now, or "" when it still waits. There is no longest wait: only a save, the count, the
    characters or the quiet time. Notes whose sessions keep dying hold it until their own wait ends, except for a save."""
    with locked():
        rows, save = _queue(), notes_dir() / "save-request"
        if not rows:
            save.unlink(missing_ok=True)
            return ""
        if save.exists():
            return "save asked"
    if any(r.get("hold", 0) > now for r in rows):
        return ""
    if len(rows) >= NOTE_BATCH_COUNT:
        return f"{len(rows)} notes"
    if (chars := sum(len(r["text"]) for r in rows)) >= NOTE_BATCH_CHARS:
        return f"{chars} characters"
    quiet = now - max(r["at"] for r in rows)
    return f"quiet for {int(quiet // 60)} min" if quiet >= NOTE_QUIET_SECS else ""


def _batch_path(batch_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-z-]+", str(batch_id)):
        raise ValueError(f"no batch {batch_id!r}")
    return notes_dir() / "batches" / f"{batch_id}.json"


def _save_batch(batch: dict) -> None:
    write(_batch_path(batch["id"]), json.dumps(batch, indent=2, ensure_ascii=False) + "\n")


def read_batch(batch_id: str) -> dict:
    try:
        return json.loads(_batch_path(batch_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"no batch {batch_id!r}") from None


def claim() -> dict | None:
    """Move the whole queue into one new batch and return it, or None when nothing waits. The batch is written before
    the queue is emptied, so a crash between the two loses no note."""
    with locked():
        rows = _queue()
        if not rows:
            return None
        batch = {"id": f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}", "at": time.time(), "pid": None,
                 "state": "claimed", "notes": [{**r, "status": "open"} for r in rows]}
        _save_batch(batch)
        write_lines(notes_dir() / "queue.jsonl", [])
        (notes_dir() / "save-request").unlink(missing_ok=True)
    return batch


def unfinished() -> list[dict]:
    """The batches a session holds (claimed) or left half filed (filing), oldest first."""
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((notes_dir() / "batches").glob("*.json"))]
    return [b for b in rows if b["state"] in ("claimed", "filing")]


def set_session(batch_id: str, **fields) -> None:
    """Store which process (pid, started, cwd) files this batch."""
    with locked():
        _save_batch({**read_batch(batch_id), **fields})


def requeue(batch_id: str, now: float) -> int:
    """Put the notes of a claimed batch whose session is gone back at the front of the queue, once; returns how many.
    From the second time on they wait NOTE_QUIET_SECS longer each time. The queue is written before the batch, so a
    crash between the two loses nothing, and a note already back is left as it is."""
    with locked():
        batch, rows = read_batch(batch_id), _queue()
        if batch["state"] != "claimed":
            return 0
        ids, texts = {r["id"] for r in rows}, {same(r["text"]) for r in rows}
        back = []
        for n in batch["notes"]:
            tries = n.get("tries", 0) + 1
            if n["id"] not in ids and same(n["text"]) not in texts:
                back.append({**{k: n[k] for k in ("id", "text", "source", "at")}, "tries": tries,
                             "hold": now + min(NOTE_QUIET_SECS * (tries - 1), NOTE_RETRY_MAX)})
        write_lines(notes_dir() / "queue.jsonl", [*back, *rows])
        _save_batch({**batch, "state": "requeued"})
    return len(back)


def set_steps(batch_id: str, steps: list[dict], answers: list[str]) -> None:
    """Store what a claimed batch's checked plan still has to do; from here on the batch is filed, never queued again."""
    with locked():
        batch = read_batch(batch_id)
        if batch["state"] != "claimed":
            raise ValueError(f"batch {batch_id} was taken back; nothing more was filed")
        _save_batch({**batch, "state": "filing", "steps": steps, "answers": answers})


def set_status(batch_id: str, status: dict, state: str | None = None) -> None:
    """Set the status of some of a batch's notes (note id: status), and the batch's own state when given."""
    with locked():
        batch = read_batch(batch_id)
        for n in batch["notes"]:
            n["status"] = status.get(n["id"], n["status"])
        _save_batch({**batch, "state": state or batch["state"]})


ACTIONS = ("saved", "updated", "already had it", "needs question")


def _log(log: Path, row: dict) -> str:
    """Add one change to the log and return its id; a change whose id is there already is not logged twice."""
    rows = read_lines(log)
    if not any(r.get("id") == row["id"] for r in rows):
        write_lines(log, [*rows, {**row, "at": time.time()}])
    return row["id"]


def log_change(batch_id, file, before, after, action, *, note=None, change_id=None, log_path=None) -> str:
    """Log one filed change and return its id. The note's text comes from the batch: note names which one, and with
    none every note of the batch is given. log_path is another log file with the same rows (note_contradiction.py)."""
    if action not in ACTIONS:
        raise ValueError(f"action is one of {', '.join(ACTIONS)}")
    log = Path(log_path) if log_path else notes_dir() / "log.jsonl"
    with locked(log.parent):
        notes = read_batch(batch_id)["notes"] if batch_id else []
        return _log(log, {"id": change_id or secrets.token_hex(4), "batch": batch_id, "note": note,
                          "text": "\n".join(n["text"] for n in notes if note in (None, n["id"])),
                          "file": str(file), "before": before, "after": after, "action": action})


def swap_line(path: Path, old: str, new: str) -> int:
    """Replace the one line of a file that is old with new (removed when new is empty). Returns how many lines are
    old; nothing is written unless that is 1."""
    lines = path.read_text(encoding="utf-8").split("\n") if path.is_file() else []
    at = [i for i, line in enumerate(lines) if line.rstrip() == old.rstrip()]
    if len(at) == 1:
        lines[at[0]:at[0] + 1] = [new] if new else []
        write(path, "\n".join(lines))
    return len(at)


def undo(change_id, log_path=None) -> dict:
    """Put a change's before line back, only when its file still holds the after line once. Raises ValueError with a
    one-line reason, and changes nothing, otherwise. Returns the change."""
    log = Path(log_path) if log_path else notes_dir() / "log.jsonl"
    with locked(log.parent):
        rows = read_lines(log)
        row = next((r for r in rows if r.get("id") == change_id), None)
        if row is None:
            raise ValueError(f"no change {change_id!r} in the log")
        if any(r.get("undo") == change_id for r in rows):
            raise ValueError("that change was already undone")
        if row["action"] not in ("saved", "updated") or not row["after"]:
            raise ValueError("that note changed nothing, so there is nothing to undo")
        found = swap_line(Path(row["file"]), row["after"], row["before"])
        if found != 1:
            raise ValueError(("the file no longer holds that line" if not found else f"the file holds that line {found} times")
                             + "; nothing was changed")
        write_lines(log, [*rows, {"undo": change_id, "at": time.time()}])
    return row
