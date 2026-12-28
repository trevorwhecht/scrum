#!/usr/bin/env python3
"""Live check for job 3259 (the once-a-day closed chats triage in serve.py closed_triage_tick). Read-only, stdlib only.

Reads closed-triage.json and closed-chats.json in ~/.claude/trevskills-scrum. Exit 75 (not yet) while no triage run has
finished (no last_done). Exit 1, printing why, when the last finished run is over 48 h old, or when a chat that was idle
before that run started (idleSince under its last_start) is still not sorted (no `sorted: true`). Else exit 0."""
import json, sys, time
from pathlib import Path

NOT_YET = 75
MAX_AGE_S = 48 * 3600


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def main(now=None, folder=None) -> int:
    now = time.time() if now is None else now
    folder = Path(folder) if folder else Path.home() / ".claude" / "trevskills-scrum"
    state = load(folder / "closed-triage.json")
    state = state if isinstance(state, dict) else {}
    done, start = state.get("last_done"), state.get("last_start")
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if not num(done) or not num(start):
        print("not yet: no daily triage run has finished")
        return NOT_YET
    if now - done > MAX_AGE_S:
        print(f"the last finished run was {int((now - done) / 3600)} h ago (over 48 h)")
        return 1
    rows = load(folder / "closed-chats.json")
    left = [r for r in rows if isinstance(r, dict) and not r.get("sorted") and num(r.get("idleSince")) and r["idleSince"] < start] \
        if isinstance(rows, list) else []
    if left:
        print(f"{len(left)} chats idle before the last run are still unsorted, first {left[0].get('session')}")
        return 1
    print(f"ok: the last run finished {int((now - done) / 3600)} h ago and no earlier chat is unsorted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
