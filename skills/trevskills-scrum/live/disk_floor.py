#!/usr/bin/env python3
"""Live check for job 3255's problem: this Mac keeps board.MIN_FREE_DISK_GB free and no project is held on disk.

Reads board.pulse_path() lines from LIVE_CHECK_SINCE (epoch seconds; default now - 24 h) on. Exit 1, printing why, when
board.free_disk_gb of the home folder is under board.MIN_FREE_DISK_GB or any line since then holds a project with a
`held:disk` gate. Else exit 75 while less than 24 h have passed since LIVE_CHECK_SINCE (not yet), else 0. Read-only."""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board  # noqa: E402

WINDOW_S = 24 * 3600
NOT_YET = 75


def held_disk(since: float) -> list[tuple[int, str]]:
    """(t, project) of each pulse.log line at or after `since` whose project gates hold `held:disk`."""
    path = board.pulse_path()
    if not path.exists():
        return []
    hits = []
    for line in board._json_lines(path):
        if not board.is_num(line.get("t")) or line["t"] < since:
            continue
        projects = line.get("projects")
        for name, info in (projects.items() if isinstance(projects, dict) else ()):
            gates = info.get("gates") if isinstance(info, dict) else None
            if isinstance(gates, list) and "held:disk" in gates:
                hits.append((int(line["t"]), name))
    return hits


def main(now=None) -> int:
    now = time.time() if now is None else now
    since = int(os.environ.get("LIVE_CHECK_SINCE") or now - WINDOW_S)
    bad = False
    free = board.free_disk_gb(Path.home())
    if free is not None and free < board.MIN_FREE_DISK_GB:
        print(f"free disk {free:.1f} GB (< {board.MIN_FREE_DISK_GB} GB)")
        bad = True
    hits = held_disk(since)
    if hits:
        print(f"{len(hits)} pulse lines hold a project on held:disk, last {hits[-1][1]} at {hits[-1][0]}")
        bad = True
    if bad:
        return 1
    if now - since < WINDOW_S:
        print(f"not yet: {int(now - since)} s of {WINDOW_S} s since the merge")
        return NOT_YET
    print(f"ok: free disk {'unknown' if free is None else f'{free:.1f} GB'}, no held:disk since {int(since)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
