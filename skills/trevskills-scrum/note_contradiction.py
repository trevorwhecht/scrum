#!/usr/bin/env python3
"""What happens when a new note disagrees with a saved line. The note taker judges the flags; this applies the rule:

  replace      clear: he corrected himself, gave a newer number or value, or the old line was a guess or an agent's
               words. The old line goes, the new one is dated, and the log can undo it. Heavy or not.
  ask          small and unsure: the old line stays and one short question waits for him (take_note's reply asks it).
  needs_human  heavy and unsure: nothing changes; a job of its own waits on his pick (note_queue.py raises it).

Never both lines, and never a silent pick on a heavy one. The log and the undo are note_queue.py's.

  note_contradiction.py classify <old> <new> [--clear] [--heavy] [--unsure] [--corrected] [--newer-value] [--old-source trevor|guess|agent]
  note_contradiction.py next                            → the oldest open question, as JSON
  note_contradiction.py resolve <key>
  note_contradiction.py replace <file> <old line> <new line> [--today YYYY-MM-DD] [--log <file>]
  note_contradiction.py undo-last [--log <file>]
"""
import argparse
import hashlib
import json
import re
import secrets
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import note_queue  # noqa: E402

OLD_SOURCES = ("trevor", "guess", "agent")
# list mark, heading mark or a table row's first bar; date; words
LEAD = re.compile(r"^(\s*(?:(?:[-*+]|\d+[.)]|#{1,6})(?:\s+|$)|\|\s*)?)(?:\d{4}-\d{2}-\d{2}: )?(.*)$")
QUESTION_WORDS = 40  # board.py ask refuses a longer one


def split_line(line: str) -> tuple[str, str]:
    """(list mark, heading mark or first table bar, words) of a note line, its date left out."""
    m = LEAD.match(line.rstrip())
    return m[1], m[2].strip()


def classify(old, new, *, clear, heavy, unsure, old_source="trevor", corrected=False, newer_value=False) -> dict:
    """{"outcome": replace | ask | needs_human, "why"}. Evidence (corrected, newer_value, a guessed or agent-written old
    line) settles it; without any, only clear and not unsure does, so a missing or mixed judgement is never a silent pick."""
    if old_source not in OLD_SOURCES:
        raise ValueError(f"old_source is one of {', '.join(OLD_SOURCES)}")
    if not split_line(new)[1]:
        raise ValueError("the new line is empty")
    why = ("he corrected himself" if corrected else "it is a newer number or value" if newer_value
           else f"the old line was {'a guess' if old_source == 'guess' else 'an agent' + chr(39) + 's words'}"
           if old_source != "trevor" else "it is clear" if clear and not unsure else "")
    if why:
        return {"outcome": "replace", "why": why}
    if heavy:
        return {"outcome": "needs_human", "why": "both could be right, and it changes a job, a price, an order, a promise or an app"}
    return {"outcome": "ask", "why": "both could be right, and it is small"}


def dated(old_line: str, new_line: str, today: str) -> str:
    """The new line's words, dated, behind the old line's mark, so a list stays a list, a heading a heading and a table
    row a row."""
    if "\n" in new_line.strip():
        raise ValueError("the new line must be one line")
    words = split_line(new_line)[1]
    if not words:
        raise ValueError("the new line is empty")
    if words == split_line(old_line)[1]:
        raise ValueError("the new line is the same as the old one")
    lead = split_line(old_line)[0]
    if "|" in lead and new_line.count("|") != old_line.count("|"):
        raise ValueError("the old line is a table row, so the new line is the whole row, with as many cells")
    return f"{lead}{today}: {words}"


def apply_replace(path, old_line, new_line, today, log_path) -> str:
    """Put the dated new line in the old line's place and log both; returns the change id undo_last takes back. A
    retried call changes nothing and returns the same id. A ValueError means nothing was changed."""
    path, log = Path(path).resolve(), Path(log_path)
    line = dated(old_line, new_line, today)
    words = split_line(line)[1]
    with note_queue.locked(log.parent):
        lines = path.read_text(encoding="utf-8").split("\n") if path.is_file() else []
        olds = [x for x in lines if x.rstrip() == old_line.rstrip()]
        news = [x for x in lines if split_line(x)[1] == words]
        if olds and news:
            raise ValueError("the file already holds both lines; nothing was changed")
        if len(olds) > 1:
            raise ValueError(f"the old line is there {len(olds)} times; nothing was changed")
        if not olds and len(news) != 1:
            raise ValueError("the old line is not in the file; nothing was changed")
        if olds:
            note_queue.swap_line(path, old_line, line)
        else:  # a retry: the line is in place, perhaps from an earlier day
            line = news[0]
        rows = note_queue.read_lines(log)
        undone = {r.get("undo") for r in rows}
        want = {"file": str(path), "before": old_line, "after": line}
        if not olds and (row := next((r for r in rows if r.get("id") not in undone and want.items() <= r.items()), None)):
            return row["id"]
        return note_queue._log(log, {"id": secrets.token_hex(4), "batch": None, "note": None, "text": new_line,
                                     **want, "action": "updated"})


def undo_last(log_path) -> dict:
    """Undo the newest change in the log that is not undone yet (note_queue.undo's rules)."""
    rows = note_queue.read_lines(Path(log_path))
    undone = {r.get("undo") for r in rows}
    last = next((r for r in reversed(rows) if r.get("action") in ("saved", "updated") and r["id"] not in undone), None)
    if last is None:
        raise ValueError("nothing to undo in the log")
    return note_queue.undo(last["id"], log_path)


def questions_path() -> Path:
    return note_queue.notes_dir() / "questions.json"


def read_questions(path) -> list[dict]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def write_questions(path, rows) -> None:
    note_queue.write(Path(path), json.dumps(rows, indent=2, ensure_ascii=False) + "\n")


def queue_question(path, old, new, question, **about) -> str:
    """Keep one open question for this pair of lines in the questions file and return its key. `about` (the note's
    batch, id and file) is stored with it."""
    question = " ".join((question or "").split())
    if not question:
        raise ValueError("the question is empty")
    key = hashlib.sha1(json.dumps([note_queue.same(old), note_queue.same(new)]).encode()).hexdigest()[:8]
    with note_queue.locked(Path(path).parent):
        rows = read_questions(path)
        if not any(r["key"] == key and not r["resolved"] for r in rows):
            write_questions(path, [*rows, {"key": key, "old": old, "new": new, "question": question, **about,
                                           "at": time.time(), "resolved": False}])
    return key


def open_questions(path) -> list[dict]:
    return [r for r in read_questions(path) if not r["resolved"]]


def next_question(path) -> dict | None:
    """The oldest open question, the same one until resolve_question closes it, or None."""
    return next(iter(open_questions(path)), None)


def resolve_question(path, key) -> dict:
    with note_queue.locked(Path(path).parent):
        rows = read_questions(path)
        row = next((r for r in rows if r["key"] == key and not r["resolved"]), None)
        if row is None:
            raise ValueError(f"no open question {key!r}")
        row["resolved"] = True
        write_questions(path, rows)
    return row


def spoken(line: str, words: int) -> str:
    """A line's words for the question: no path, no rule number, cut to `words` words."""
    text = re.sub(r"[\w.~/-]*/[\w.-]+\.[A-Za-z]{1,5}\b", lambda m: Path(m[0]).stem, split_line(line)[1])
    text = re.sub(r"(?i)\brule \d+\b", "that rule", text).replace('"', "'").split()
    return " ".join(text if len(text) <= words else [*text[:words - 1], text[words - 1] + "…"])


def pick_text(old, old_date, new, if_old, if_new, recommended) -> dict:
    """{"question", "stop_md"} for the PICK on a heavy clash: the question in at most QUESTION_WORDS words, and the
    uncut words with what each choice changes for the job's stop.md."""
    if recommended not in ("a", "b"):
        raise ValueError("recommended is a or b")
    when = old_date or "no date"
    question = 'PICK: Which line is right? a) "{}" ({}) b) "{}" Recommended: {}'
    room = (QUESTION_WORDS - len(question.format("", when, "", recommended).split())) // 2
    question = question.format(spoken(old, room), when, spoken(new, room), recommended)
    old, new = split_line(old)[1], split_line(new)[1]
    stop_md = (f"# Which line is right?\n\nA note Trevor taught disagrees with a saved line, and it changes how work is done. "
               f"Nothing changes until he picks.\n\n"
               f"a) **Keep the old line** ({when}): {old}\n   What it means: {if_old}\n\n"
               f"b) **Use the new line**: {new}\n   What it means: {if_new}\n\n"
               f"c) **Remove this job**: nothing is changed and the question is dropped.\n\nRecommended: {recommended}\n")
    return {"question": question, "stop_md": stop_md}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("old")
    c.add_argument("new")
    for flag in ("--clear", "--heavy", "--unsure", "--corrected", "--newer-value"):
        c.add_argument(flag, action="store_true")
    c.add_argument("--old-source", choices=OLD_SOURCES, default="trevor")
    sub.add_parser("next")
    sub.add_parser("resolve").add_argument("key")
    r = sub.add_parser("replace")
    for name in ("file", "old", "new"):
        r.add_argument(name)
    r.add_argument("--today", default=time.strftime("%Y-%m-%d"))
    for s in (r, sub.add_parser("undo-last")):
        s.add_argument("--log", default=str(note_queue.notes_dir() / "log.jsonl"))
    a = p.parse_args(argv)
    try:
        if a.cmd == "classify":
            out = classify(a.old, a.new, clear=a.clear, heavy=a.heavy, unsure=a.unsure, old_source=a.old_source,
                           corrected=a.corrected, newer_value=a.newer_value)
        elif a.cmd == "next":
            out = next_question(questions_path())
        elif a.cmd == "resolve":
            out = resolve_question(questions_path(), a.key)
        elif a.cmd == "replace":
            out = {"change": apply_replace(a.file, a.old, a.new, a.today, a.log)}
        else:
            out = undo_last(a.log)
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
