#!/usr/bin/env python3
"""Live check for job 3348's problem: a serve.py `window_tick` takes up to an hour.

Reads board.processes_path() lines from LIVE_CHECK_SINCE (epoch seconds) + 24 h to
LIVE_CHECK_SINCE + 72 h (the first post-merge day fills the merged-PR cache from GitHub); unset, the last 48 h.
Exit 75 before that span has ended (not yet). Exit 1, printing those lines and every `_scorecard.` line in the span, when
a `Watchdog` `slow step` line with step `window_tick`, no `call` and `secs` over SLOW_S lies in it; exit 1 when there is
no processes log; exit 0 otherwise. Read-only."""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board  # noqa: E402

DAY_S = 24 * 3600
SLOW_S = 300
NOT_YET = 75


def main(now=None) -> int:
    now = time.time() if now is None else now
    since = int(os.environ.get("LIVE_CHECK_SINCE") or now - 3 * DAY_S)  # unset: the span is the last 48 h
    start, until = since + DAY_S, since + 3 * DAY_S
    if now < until:
        print(f"not yet: {int(until - now)} s until the span ends")
        return NOT_YET
    path = board.processes_path()
    if not path.exists():
        print(f"no processes log at {path}")
        return 1
    lines = [l for l in board._json_lines(path) if board.is_num(l.get("t")) and start <= l["t"] <= until
             and l.get("process") == "Watchdog" and l.get("result") == "slow step"]
    slow = [l for l in lines if l.get("step") == "window_tick" and "call" not in l
            and board.is_num(l.get("secs")) and l["secs"] > SLOW_S]
    parts = [l for l in lines if str(l.get("call") or "").startswith("_scorecard.")]
    for l in slow + parts:
        print(l)
    if not slow:
        print(f"ok: no window_tick over {SLOW_S} s, {len(parts)} _scorecard lines")
    return 1 if slow else 0


if __name__ == "__main__":
    sys.exit(main())
