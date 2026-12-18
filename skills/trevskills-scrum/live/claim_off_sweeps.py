#!/usr/bin/env python3
"""Live check for job 2661's problem: a job waiting on a slot kept every tick's claim off, so an opted-in project with
claimable work got no auto-continue sweep for days.

Reads board.pulse_path() lines from LIVE_CHECK_SINCE (epoch seconds; default now - 24 h) to that time + 24 h. A
project is starved on a line when its entry has `auto` true, `claimable` > 0, `busy` false and a non-empty `gates`
list whose every gate starts with `held:claim_off`. A span is a run of lines where it is starved and no `started`
entry names that project with job `run-all`; any other line ends it. Exit 1, printing the project and span, when a
span lasts more than SPAN_S. Else exit 75 while less than 24 h has passed since LIVE_CHECK_SINCE (not yet), and 0
otherwise. Read-only."""
import json, os, sys, time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board  # noqa: E402

WINDOW_S = 24 * 3600
SPAN_S = 2 * 3600
NOT_YET = 75


def pulse_lines(since: float, until: float) -> list[dict] | None:
    """The pulse.log lines with a `t` within since..until, oldest first; None when pulse.log is missing."""
    try:
        text = board.pulse_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    lines = []
    for raw in text.splitlines():
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if isinstance(line, dict) and board.is_num(line.get("t")) and since <= line["t"] <= until:
            lines.append(line)
    return sorted(lines, key=lambda line: line["t"])


def starved(line: dict, project: str) -> bool:
    """The project waits only on claim_off holds with claimable work, opted in and idle, and no run-all started."""
    p = (line.get("projects") or {}).get(project)
    if not isinstance(p, dict):
        return False
    gates = p.get("gates") or []
    if not (p.get("auto") is True and board.is_num(p.get("claimable")) and p["claimable"] > 0 and p.get("busy") is False
            and gates and all(isinstance(g, str) and g.startswith("held:claim_off") for g in gates)):
        return False
    return not any(isinstance(s, dict) and s.get("project") == project and s.get("job") == "run-all"
                   for s in line.get("started") or [])


def spans(lines: list[dict]) -> list[tuple[str, int, int]]:
    """(project, first t, last t) of each starved span longer than SPAN_S."""
    names = list(dict.fromkeys(p for line in lines for p in (line.get("projects") or {})))
    out = []
    for project in names:
        first = last = None
        for line in lines + [None]:  # a trailing None closes the last span
            if line is not None and starved(line, project):
                first = line["t"] if first is None else first
                last = line["t"]
                continue
            if first is not None and last - first > SPAN_S:
                out.append((project, int(first), int(last)))
            first = last = None
    return out


def main(now=None) -> int:
    now = time.time() if now is None else now
    since = int(os.environ.get("LIVE_CHECK_SINCE") or now - WINDOW_S)
    lines = pulse_lines(since, min(now, since + WINDOW_S))
    if lines is None:
        print(f"no pulse log at {board.pulse_path()}")
        return 1
    stamp = lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    bad = spans(lines)
    for project, a, b in bad:
        print(f"{project}: starved {b - a} s by claim_off holds with no run-all start: {stamp(a)} to {stamp(b)}")
    if bad:
        return 1
    if now - since < WINDOW_S:
        print(f"not yet: {int(now - since)} s of {WINDOW_S} s since the merge")
        return NOT_YET
    print(f"ok: {len(lines)} pulse lines, no project starved by claim_off holds over {SPAN_S} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
