VERDICT: CHANGES
## Findings
1. [blocking] (confidence 82) (codex) skills/trevskills-scrum/serve.py:6535 (`stuck_eligible`) and board.py `cmd_stuck_start` — the headless unblock session starts, then dies before a verdict (usage limit, Mac restart, killed process, builder crash). `stuck-start` already set `stuck` true, so `stuck_eligible` rejects the job on `job.get("stuck")` for good. No code calls `stuck-escalate`. `respawn_exited` handles only WATCHED stages, so it doesn't recover a needs-human unblock run. The job then sits in the Stuck column with no answer buttons, no running pass and no backlog item, so it is stranded. Build.md accepts this ("stays there until that skill runs"), but that skill is out of scope and spec criterion 4 says a stuck stop ends with exactly one `--top` backlog item. Fix: in `stuck_tick`, for a needs-human job with `stuck` true, `unblocks` at or above 1, `stuck` in `unblockKinds`, no live session (`running(project, id)` / `session_alive_fn`) and no `stuckFiled` marker, call `board.cmd_stuck_escalate`. Have `cmd_stuck_escalate` set `stuckFiled=True` (cleared with `stuck` in `locked_board` and `park`) so a claimed backlog item is not re-added on each tick. Test in `StuckTickTest`: a stuck job with no session gets one escalation and a second tick adds none. Also test that a stuck job with a live session is left alone.
2. [minor] (confidence 60) (codex) skills/trevskills-scrum/serve.py:6584 — under CPU or RAM pressure the `unblock` spawn bypasses the `GATED` launch gates. The spec's Assumptions say `unblock` is not RAM-gated by the action list and tell the builder to check `spawn` and `LIVE_IDLE`. Build.md rules on it, and `stuck_tick` starts at most one session per project per tick. Left as a note.

## Notes
- codex: ran (gpt-6.1-sol, cloud). Its P1 is finding 1, confirmed against the code. Its P2 is finding 2.
- check.md: PASS (5934 tests). Dashboard, board and contract changes read correctly. `colOf`, `needsYou`, the column picker and `locked_board` clearing `stuck` are consistent.
- The ruling that changes the `unless_open` key is sound: the spec's key would never be a substring of the item text.

## Out of scope
- Add the `stuck` state to the home-repo chat skill trevskills-handle-needs-human, already named in the spec's Out list.
