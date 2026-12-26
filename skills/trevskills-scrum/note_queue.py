#!/usr/bin/env python3
"""The queue of notes Trevor teaches by phone (take_note), the batches a note taker session files, and their undo log.

State lives in ~/.claude/trevskills-scrum/notes/ (or SCRUM_NOTES_DIR):
  queue.jsonl         one note a line, {"id", "text", "source", "at"}, waiting for a batch
  save-request        he said save: the next claim takes the queue at once
  batches/<id>.json   the notes one session took, its pid, the plan it handed in and what came of each note
  log.jsonl           one filed change a line: note text, file, before, after, action; an undo adds its own line
Every read-then-write holds one fcntl lock (.lock in that folder), and each file is replaced whole.
"""
import contextlib
import fcntl
import json
import os
import re
import secrets
import time
from pathlib import Path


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
    return batch
