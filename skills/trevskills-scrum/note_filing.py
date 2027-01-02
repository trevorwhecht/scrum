#!/usr/bin/env python3
"""File one batch of notes from the plan its note taker session (agents/scrum-note-taker.md) wrote.

  note_filing.py apply <plan.json>

The plan is {"batch": id, "notes": [{"note": id, "facts": [fact, ...]}], "answers": [question key, ...]}. A fact is one of:
  {"outcome": "already", "file", "line"}
  {"outcome": "detail", "file", "before", "after"}
  {"outcome": "new", "file", "section", "after"}       a new home memory note also takes title, description and type
  {"outcome": "contradiction", "file", "before", "after", "clear", "heavy", "unsure", "question", "if_old", "if_new",
   "recommended"}                                      and, when true, corrected, newer_value, old_source, old_date
  {"outcome": "unclear", "question"}

The whole plan is checked first, and a bad one changes nothing. Then a fact in the home memory folder is saved at once (a
new note through notes.save, as memory_save does; a note that exists, line by line), and so is a fact in an existing .md
file under ~/Developer/mechanical, whose new line goes at the end of its section (a table row under the section's last row)
and whose parts.pdf is made again when its parts.md changed; every fact in a repo goes into one knowledge save job for that
project and batch; a heavy clash he must settle gets a job of its own; an unclear note stays
open with its question. What is left to do is stored in the batch before any of it is done, so finish() completes a filing
that was cut short, and never does a step twice.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import note_contradiction  # noqa: E402
import note_queue  # noqa: E402
import notes  # noqa: E402

NOTE_SECTION_MAX = 40  # lines in one section of a file; past it the job merges the lines that say the same thing
PDF_TIMEOUT = 90  # seconds; md-pdf.py gives Chrome 60
OUTCOMES = ("already", "detail", "new", "contradiction", "unclear")


def words(fact: dict, key: str) -> str:
    v = fact.get(key)
    return v.rstrip() if isinstance(v, str) else ""


def section_of(lines: list[str], heading: str = "", line: str = "") -> tuple[str, int]:
    """(name, line count) of the section named heading, or of the one that holds line; ("", 0) when there is none.
    Blank lines are not counted."""
    name, count, hit, fenced = "", 0, False, False
    for text in [*lines, "# "]:
        fenced ^= text.lstrip().startswith("```")
        if text.startswith("#") and not fenced:
            if hit or (heading and name == heading):
                return name, count
            name, count = text.lstrip("#").strip(), 0
        elif text.strip():
            count += 1
            hit = hit or bool(line) and text.rstrip() == line
    return "", 0


def section_end(lines: list[str], heading: str, row: bool = False) -> int:
    """The index after the last non-blank line of the section named heading, which the lines hold; for a table row, after
    the section's last table row when it has one, since words may follow the table."""
    inside, end, table, fenced = False, 0, 0, False
    for i, text in enumerate(lines):
        fenced ^= text.lstrip().startswith("```")
        if text.startswith("#") and not fenced:
            if inside:
                break
            inside = text.lstrip("#").strip() == heading
        if inside and text.strip():
            end = i + 1
            if text.lstrip().startswith("|") and not fenced:
                table = end
    return table if row and table else end


def in_memory(path: Path) -> bool:
    return path.parent == notes.memory_dir().resolve()


def home_of(file: str) -> tuple[Path, str | None]:
    """(real path, project name) of a fact's file; None is a file saved in place, with no job: a home memory note, or one
    under ~/Developer/mechanical, which scrum-map.md lists as edited straight from a chat. ValueError when it is none."""
    path = Path(file).expanduser().resolve()
    if path.suffix == ".md" and in_memory(path):
        return path, None
    found = [(len(root.resolve().parts), name) for name, root in board.projects().items() if path.is_relative_to(root.resolve())]
    if found:
        return path, max(found)[1]
    if path.suffix == ".md" and path.is_relative_to((notes.home() / "Developer" / "mechanical").resolve()):
        return path, None
    raise ValueError(f"{file} is in no registered project, not in the home memory folder and no .md file under "
                     "~/Developer/mechanical")


def check_fact(fact: dict, note: dict, today: str) -> dict:
    """The one step a fact asks for, or ValueError with why it can't be done."""
    outcome = fact.get("outcome")
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome is one of {', '.join(OUTCOMES)}")
    if outcome == "unclear":
        if not words(fact, "question").strip():
            raise ValueError("an unclear note needs a question")
        return {"do": "ask", "file": "", "before": "", "after": "", "new": note["text"], "question": fact["question"]}
    path, project = home_of(words(fact, "file"))
    memory = project is None and in_memory(path)
    fresh = outcome == "new" and memory and not path.exists()
    if not path.is_file() and not fresh:
        raise ValueError(f"no such file: {path}")
    lines = [] if fresh else path.read_text(encoding="utf-8").split("\n")
    step = {"file": str(path), "project": project, "before": words(fact, "line" if outcome == "already" else "before"),
            "after": words(fact, "after"), "section": words(fact, "section").lstrip("#").strip()}
    if outcome != "new" and (n := sum(x.rstrip() == step["before"] for x in lines) if step["before"] else 0) != 1:
        raise ValueError(f"the line {step['before']!r} is " + (f"in the file {n} times" if n else "not in the file"))
    if outcome == "already":
        return {**step, "do": "already", "after": step["before"]}
    after = step["after"]
    if "\n" in after or not note_contradiction.split_line(after)[1]:
        raise ValueError("after is one line")
    if notes.redact(after) != after:
        raise ValueError("after looks like it holds a secret")
    if any(note_contradiction.split_line(x)[1] == note_contradiction.split_line(after)[1] for x in lines):
        raise ValueError(f"the line {after!r} is already there")
    if outcome == "contradiction":
        flags = {k: fact.get(k) for k in ("clear", "heavy", "unsure")}
        if not all(isinstance(v, bool) for v in flags.values()):
            raise ValueError("a contradiction needs clear, heavy and unsure, each true or false")
        verdict = note_contradiction.classify(step["before"], after, **flags, old_source=fact.get("old_source", "trevor"),
                                              corrected=fact.get("corrected") is True, newer_value=fact.get("newer_value") is True)
        step["after"] = note_contradiction.dated(step["before"], after, today)
        if verdict["outcome"] != "replace":
            ask = {**step, "do": "ask", "new": after, "question": words(fact, "question")}
            if verdict["outcome"] == "ask" or project is None:  # a file saved in place has no board to hold a pick
                if not ask["question"].strip():
                    raise ValueError("an unsure contradiction needs a question")
                return ask
            pick = {k: words(fact, k) for k in ("if_old", "if_new", "recommended")}
            if not all(pick.values()):
                raise ValueError("a heavy contradiction needs if_old, if_new and recommended (a or b)")
            return {**step, "do": "pick", **note_contradiction.pick_text(step["before"], words(fact, "old_date"), after, **pick),
                    "recommended": pick["recommended"]}
    if outcome == "new" and not memory and not section_of(lines, heading=step["section"])[0]:
        raise ValueError(f"the file has no section {step['section']!r}")
    if project:
        name, count = section_of(lines, heading=step["section"] if outcome == "new" else "", line=step["before"])
        return {**step, "do": "job", "section": name, "lines": count}
    if not memory:
        return {**step, "do": "memory"}
    about = {k: words(fact, k) for k in ("title", "description", "type")}
    if fresh:
        step["after"] = after.strip()
    elif outcome == "new":
        mark, said = note_contradiction.split_line(after)
        step["after"] = f"{mark}{today}: {said}"
    save_note({**step, **about}, dry=True)
    return {**step, "do": "memory", "fresh": fresh, **about}


def check(plan: dict, batch: dict, today: str) -> list[dict]:
    """Every step of the plan, each with its note and a stable id. Raises ValueError naming every fault it finds."""
    open_notes = {n["id"]: n for n in batch["notes"] if n["status"] == "open"}
    given = plan.get("notes") if isinstance(plan.get("notes"), list) else []
    if sorted(str(n.get("note")) for n in given if isinstance(n, dict)) != sorted(open_notes):
        raise ValueError(f"notes must list every open note of the batch once: {', '.join(open_notes)}")
    keys = {q["key"] for q in note_contradiction.open_questions(note_contradiction.questions_path())}
    faults = [f"answers: no open question {k!r}" for k in plan.get("answers") or [] if k not in keys]
    steps, homes = [], {}
    for entry in given:
        note, facts = open_notes[entry["note"]], entry.get("facts")
        if not isinstance(facts, list) or not facts:
            faults.append(f"note {note['id']}: needs at least one fact")
            continue
        for i, fact in enumerate(facts, 1):
            try:
                step = check_fact(fact if isinstance(fact, dict) else {}, note, today)
                if step["do"] != "ask" and any(all(s[k] == step[k] for k in ("do", "file", "before", "after"))
                                               and s["note"] != note["id"] for s in steps):
                    step |= {"do": "already", "before": step["after"]}  # an earlier note of the batch files it
                if step.get("fresh") and any(s.get("fresh") and s["file"] != step["file"] and notes.same_subject(
                        step["title"], step["description"], Path(s["file"]).stem, s["title"], s["description"]) for s in steps):
                    raise ValueError("an earlier fact makes a memory note on the same topic; give both facts that file")
                if step["do"] in ("job", "memory"):
                    said = note_queue.same(note_contradiction.split_line(step["after"])[1])
                    if said in homes:
                        raise ValueError(f"the same line is filed twice; it has one home, {homes[said]}")
                    homes[said] = step["file"]
                if step["before"] and step["do"] != "already" and any(
                        s["file"] == step["file"] and s["before"] == step["before"] and s["do"] != "already" for s in steps):
                    raise ValueError(f"two facts change the line {step['before']!r}; give one line that says both")
            except (ValueError, OSError) as e:
                faults.append(f"note {note['id']} fact {i}: {e}")
                continue
            seed = json.dumps([batch["id"], note["id"], step["do"], step["file"], step["before"], step["after"]])
            steps.append({**step, "note": note["id"], "id": hashlib.sha1(seed.encode()).hexdigest()[:8]})
    if faults:
        raise ValueError("\n".join(faults))
    return steps


def log(batch: dict, step: dict, action: str) -> None:
    """Log one step. A pick keeps its new line, so undo works once that line is in the file; a question has none yet."""
    after = "" if step["do"] == "ask" else step["after"]
    note_queue.log_change(batch["id"], step["file"], step["before"], after, action, note=step["note"], change_id=step["id"])


def save_note(step: dict, dry: bool = False) -> None:
    """notes.save for a step's line, its refusals raised as ValueError; dry only looks for them."""
    try:
        out = notes.save(Path(step["file"]).stem, step["after"], title=step["title"], description=step["description"],
                         type=step["type"], dry=dry)
    except notes.ToolError as e:
        raise ValueError(str(e)) from None
    if isinstance(out, dict):
        raise ValueError("a memory note on this topic exists, so add to it: " + ", ".join(m["path"] for m in out["matches"]))


def save_memory(batch: dict, step: dict) -> None:
    """Save one fact in its file, a home memory note or a chat folder's, and log it. notes.save makes a new note; a file
    that exists is changed by whole lines, since notes.save's replace also matches inside a longer line."""
    path, line = Path(step["file"]), step["after"]
    if not path.exists():
        save_note(step)
    else:
        with notes.locked(path.parent):
            if not step["before"]:
                lines = path.read_text(encoding="utf-8").split("\n")
                mark = note_contradiction.split_line(line)[0]
                end = len(lines) if in_memory(path) else section_end(lines, step["section"], row=mark.strip() == "|")
                text, rest = "\n".join(lines[:end]).rstrip("\n"), "\n".join(lines[end:]).rstrip("\n")
                last = note_contradiction.split_line(text.split("\n")[-1])[0]
                joins = mark and (last == mark or mark.strip() == last.strip() == "|")  # the list or table goes on
                note_queue.write(path, text + ("\n" if joins else "\n\n") + line + "\n" + (rest + "\n" if rest else ""))
            elif (found := note_queue.swap_line(path, step["before"], line)) != 1:
                raise ValueError(f"note {step['note']}: the line {step['before']!r} is now in the file {found} times")
    log(batch, step, "updated" if step["before"] else "saved")


def remake_pdf(path: Path) -> None:
    """Make parts.pdf again beside a parts.md under ~/Developer/mechanical that was changed in place, as that folder's
    CLAUDE.md asks. The .md is saved by then, so a failure is only printed: Chrome can also write the whole PDF, then exit 2."""
    if path.name != "parts.md" or in_memory(path):
        return
    script = notes.home() / ".claude" / "scripts" / "md-pdf.py"
    try:
        out = subprocess.run([sys.executable, str(script), str(path)], capture_output=True, text=True, timeout=PDF_TIMEOUT)
        why = (out.stderr.strip() or f"exit {out.returncode}").splitlines()[-1] if out.returncode else ""
    except (OSError, subprocess.SubprocessError) as e:
        why = str(e)
    if why:
        print(f"{path.with_suffix('.pdf')} may be out of date: {why}", file=sys.stderr)


def job_for(root: Path, title: str, feature: str) -> str:
    """The id of the job with this title in any stage, made with feature.md as its text when there is none."""
    job = next((j["id"] for j in board.read_board(root)["jobs"] if j.get("title") == title), None) \
        or board.cmd_new(root, title, started_by="serve")
    path = root / "jobs" / job / "feature.md"
    if not path.exists():
        note_queue.write(path, feature)
    return job


def feature_md(batch: dict, repo: Path, steps: list[dict], top: str) -> str:
    """The feature.md of a knowledge save job that makes these edits."""
    def rel(step):
        return Path(step["file"]).relative_to(repo.resolve())
    texts = {n["id"]: " ".join(n["text"].split()) for n in batch["notes"]}
    out = [f"{top}\n\nLane: simple — knowledge save\n\nFiled by scrum-note-taker, batch {batch['id']}. Make exactly these edits, "
           "each in its one file. The clash check is done: write no other line, and ask no MD_CONTRADICTION.\n\n## Facts\n"]
    for i, s in enumerate(steps, 1):
        how = "replace this line" if s["before"] else f"add this line to the section \"{s['section']}\""
        body = f"\n\n    {s['before']}\n\n   with\n\n" if s["before"] else "\n\n"
        out.append(f"{i}. In `{rel(s)}`, {how}:{body}    {s['after']}\n\n   He said: {texts[s['note']]}\n")
    grown: dict[tuple, list[int]] = {}
    for s in steps:
        if s["do"] == "job" and s["section"]:
            entry = grown.setdefault((str(rel(s)), s["section"]), [s["lines"], 0])
            entry[1] += not s["before"]
    for (file, section), (count, added) in grown.items():
        if count + added > NOTE_SECTION_MAX:
            out.append(f"\nSection \"{section}\" of `{file}` would hold {count + added} lines, over {NOTE_SECTION_MAX}: also merge the "
                       "lines that say the same thing, lose no fact, and show each merge's before and after in build.md.\n")
    return "\n".join(out)


def raise_job(batch: dict, project: str, steps: list[dict]) -> str:
    """One knowledge save job for this project's facts in the batch, queued to start."""
    repo = board.projects()[project]
    title = f"Save {len(steps)} taught fact{'s' if len(steps) > 1 else ''} ({batch['id']})"
    job = job_for(repo / "scrum", title, feature_md(batch, repo, steps, "Save what Trevor taught by phone."))
    board.pin_main_only(repo / "scrum", job)
    board.queue_start(repo / "scrum", job)
    return job


def raise_pick(batch: dict, step: dict) -> str:
    """A job for one heavy clash, stopped at needs-human until he picks. Only `Use the new line` resumes it."""
    repo = board.projects()[step["project"]]
    root = repo / "scrum"
    title = f"Pick: {note_contradiction.spoken(step['after'], 8)} ({step['id']})"
    job = job_for(root, title, feature_md(batch, repo, [step], "Use the new line, only once Trevor picks it.")
                  + "\nThis job starts stopped on a PICK. A resume means he picked Use the new line: "
                  "run `B set --unpause <this job's id> stage=spec reason=`, then the Simple scrum lane from step 1.\n")
    if next(j["stage"] for j in board.read_board(root)["jobs"] if j["id"] == job) != "spec":
        return job  # asked before the filing was cut short
    note_queue.write(root / "jobs" / job / "stop.md", step["stop_md"])
    board.cmd_set(root, job, ["lane=simple", "kind=knowledge"])
    board.cmd_ask(root, job, step["question"],
                  [f"Keep the old line=abort {job}", f"Use the new line=resume {job}", f"Remove this job=abort {job} --cascade"],
                  recommend=(step["recommended"], "See stop.md for what each choice changes"), title="PICK")
    return job


def finish(batch_id: str) -> list[str]:
    """Do every step a filing batch still holds, close it, and return a line for each. Safe to repeat."""
    batch = note_queue.read_batch(batch_id)
    if batch["state"] not in ("filing", "filed"):
        raise ValueError(f"batch {batch_id} has no plan to finish")
    if batch["state"] == "filed":
        return [f"batch {batch_id} is filed already"]
    said, status, jobs = [], {n["id"]: "done" for n in batch["notes"]}, {}
    for s in batch["steps"]:
        if s["do"] == "job":
            jobs.setdefault(s["project"], []).append(s)
    questions = note_contradiction.questions_path()
    for project, steps in jobs.items():
        said.append(f"{project}: job {raise_job(batch, project, steps)}")
    for s in batch["steps"]:
        action = {"already": "already had it", "job": "updated" if s["before"] else "saved"}.get(s["do"], "needs question")
        if s["do"] == "ask":
            note_contradiction.queue_question(questions, s["before"], s["new"], s["question"], batch=batch_id, note=s["note"], file=s["file"])
            status[s["note"]] = "needs question"
        elif s["do"] == "pick":
            said.append(f"{s['project']}: job {raise_pick(batch, s)} waits on his pick")
        if s["do"] != "memory":  # logged when it was saved
            log(batch, s, action)
        said.append(f"note {s['note']}: {s['do'] if s['do'] == 'memory' else action}")
    for key in batch["answers"]:
        left = {q["key"]: q for q in note_contradiction.open_questions(questions)}
        if q := left.pop(key, None):
            if q.get("batch") and not any((o.get("batch"), o.get("note")) == (q["batch"], q["note"]) for o in left.values()):
                note_queue.set_status(q["batch"], {q["note"]: "done"})
            note_contradiction.resolve_question(questions, key)
    note_queue.set_status(batch_id, status, state="filed")
    return said


def recover(batch_id: str) -> list[str]:
    """finish() for a batch whose session is gone, never beside a filing that still runs."""
    with note_queue.locked(note_queue.notes_dir() / "filing"):
        return finish(batch_id)


def apply(plan: dict, today: str | None = None) -> list[str]:
    """Check the plan, save its home memory facts, store the rest in the batch and do it."""
    if not isinstance(plan, dict):
        raise ValueError("the plan is a JSON object")
    with note_queue.locked(note_queue.notes_dir() / "filing"):  # one filing at a time; never the queue's own lock
        batch = note_queue.read_batch(plan.get("batch"))
        if batch["state"] == "claimed":
            steps = check(plan, batch, today or time.strftime("%Y-%m-%d"))
            saved = {}  # an ordered set: one PDF per file, however many facts it took
            try:
                for s in steps:
                    if s["do"] == "memory":
                        save_memory(batch, s)
                        saved[s["file"]] = True
                note_queue.set_steps(batch["id"], steps, plan.get("answers") or [])
            finally:
                for file in saved:
                    remake_pdf(Path(file))
        return finish(batch["id"])


CHANGES_MAX = 100  # changes the dashboard's Notes dialog lists


def _job_stage(project: str, job: str, boards: dict) -> str | None:
    """The stage of a job on a project's board; None when the job or the project is gone, "?" when the board is unreadable."""
    if project not in boards:
        try:
            boards[project] = {j["id"]: j for j in board.read_board(board.projects()[project] / "scrum")["jobs"]}
        except KeyError:
            boards[project] = {}
        except (OSError, SystemExit, TypeError):
            boards[project] = None
    jobs = boards[project]
    return "?" if jobs is None else (jobs.get(job) or {}).get("stage")


def _judge(row: dict, rows: list[dict], boards: dict) -> tuple[str, str | None, str]:
    """(state, undo job, why it can't be undone) of one logged change; state is none, undone, sent, can_undo or gone."""
    if row.get("action") == "already had it" or not row.get("after"):
        return "none", None, "that note changed nothing, so there is nothing to undo"
    if undo := next((u for u in reversed(rows) if u.get("undo") == row["id"]), None):
        job = undo.get("job")
        stage = _job_stage(str(undo.get("project")), job, boards) if job else None
        if stage != "aborted":  # an aborted undo job is judged again like no undo
            if stage in (None, "done"):
                return "undone", job, "that change was already undone"
            return "sent", job, f"an undo job ({job}) is already on its way"
    try:
        path, _ = home_of(str(row.get("file")))
        n = sum(x.rstrip() == row["after"].rstrip() for x in path.read_text(encoding="utf-8").split("\n"))
    except (ValueError, OSError) as e:
        return "gone", None, str(e) if isinstance(e, ValueError) else "the file can't be read; nothing was changed"
    if n == 1:
        return "can_undo", None, ""
    return "gone", None, ("the file no longer holds that line" if not n else f"the file holds that line {n} times") + "; nothing was changed"


def _log_rows() -> list[dict]:
    rows = note_queue.read_lines(note_queue.notes_dir() / "log.jsonl")
    if not all(isinstance(r, dict) for r in rows):
        raise ValueError("the note log has a line that is not a change")
    return rows


def changes(limit: int = CHANGES_MAX) -> dict:
    """{"changes": the newest `limit` logged changes, newest first, each with its state, "total": all of them}. Undo lines
    are not changes. ValueError when a log line is unreadable."""
    rows = _log_rows()
    every = [r for r in rows if "id" in r and "undo" not in r]
    boards: dict = {}
    out = []
    for r in reversed(every[-limit:]):
        state, job, _ = _judge(r, rows, boards)
        out.append({**{k: r.get(k) for k in ("id", "at", "text", "file", "before", "after", "action")}, "state": state, "job": job})
    return {"changes": out, "total": len(every)}


def undo_change(change_id: str) -> dict:
    """Take one logged change back and return {"job": the job id, or None}. A file saved in place (a home memory note,
    or one in a chat folder) is put back at once; a line in a registered project is changed by a knowledge save job,
    never in place. ValueError with a one-line reason,
    and nothing changed, when the change can't be undone."""
    row = next((r for r in _log_rows() if r.get("id") == change_id and "undo" not in r), None) if isinstance(change_id, str) else None
    if row is None:
        raise ValueError(f"no change {change_id!r} in the log")
    path, project = home_of(str(row.get("file")))
    if project is None:
        if not path.is_file():
            raise ValueError(f"no such file: {path}; nothing was changed")
        with notes.locked(path.parent):  # the lock save_memory holds
            note_queue.undo(change_id)
        remake_pdf(path)
        return {"job": None}
    with note_queue.locked():  # the check, the job and the log line are one step
        rows = _log_rows()
        row = next(r for r in rows if r.get("id") == change_id and "undo" not in r)
        state, _, why = _judge(row, rows, {})
        if state != "can_undo":
            raise ValueError(why)
        repo = board.projects()[project]
        root = repo / "scrum"
        title = f"Undo taught fact ({change_id})"
        job = next((j["id"] for j in board.read_board(root)["jobs"] if j.get("title") == title and j.get("stage") != "aborted"), None) \
            or board.cmd_new(root, title, started_by="serve")
        feature = root / "jobs" / job / "feature.md"
        if not feature.exists():
            rel = path.relative_to(repo.resolve())
            do = (f"replace this line:\n\n    {row['after']}\n\nwith\n\n    {row['before']}" if row["before"]
                  else f"remove this line:\n\n    {row['after']}")
            note_queue.write(feature, f"Undo one fact Trevor taught by phone.\n\nLane: simple — knowledge save\n\nFiled by serve.py, change "
                             f"{change_id}. Make exactly this edit and no other: in `{rel}`, {do}\n")
        board.pin_main_only(root, job)
        board.queue_start(root, job)
        note_queue.write_lines(note_queue.notes_dir() / "log.jsonl",
                               [*rows, {"undo": change_id, "job": job, "project": project, "at": time.time()}])
    return {"job": job}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_subparsers(dest="cmd", required=True).add_parser("apply").add_argument("plan")
    path = Path(p.parse_args(argv).plan)
    try:
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"{path.name} is not JSON: {e}") from None
        print("\n".join(apply(plan)))
    except (ValueError, OSError, SystemExit) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
