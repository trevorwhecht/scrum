STATUS: READY
## Summary
Added read-only `scrum_status` tool and a `mac` key on `brief()` (scrum_board/scrum_job) in skills/trevskills-scrum/mcp_bridge.py, with tests in tests/test_mcp_bridge.py.
## Acceptance criteria
1. scrum_status listed read-only, no POST — `python3 -m unittest discover -s tests -p 'test_mcp_bridge.py'` test_status_tool_listed_read_only — PASS
2. macs and running — test_status_macs_and_running — PASS
3. gates and usage from pulse — test_status_gates_and_usage_from_pulse — PASS
4. missing/malformed/stale files — test_status_survives_missing_files_and_stale_room — PASS
5. mac on board/job — test_board_and_job_carry_mac — PASS
6. slow board named, dashboard down is ToolError — test_status_one_slow_board_is_named, test_status_dashboard_down_is_a_tool_error — PASS
7. existing tests — same run (41 tests OK); tests.test_contracts 440 OK — PASS
RED (mutation, mcp_bridge.py restored to origin/main): 7 failures + 1 error across the new tests (e.g. `ERROR: test_status_tool_listed_read_only`, `FAIL: test_board_and_job_carry_mac`). GREEN: `Ran 41 tests ... OK`.
## Rulings
- Ruling: `shop-room.json` is read beside `projects.json` (SCRUM_REGISTRY dir), as board.py:7398 does, not beside SCRUM_PULSE — matches board.py. Cost if wrong: none when both share a dir.
- Ruling: a gate token's `guard` text is attached to each pulse gate; a lone `guard` with no gates becomes a `guard` gate. claimHold gates are `{gate: "claim_hold", project, text}`.
- Ruling: machine `usage` given as a string ("unknown") appears as `usage.machine`.
## Scrum map
- none
## Commits
- Add scrum_status phone tool and mac on board/job results

## Round 1 response
- review-code finding 1 (blocking): fixed — `is_running` now excludes jobs with `queued_launch` or a future numeric `limitResetAt`. Test: STATUS_BOARDS gains job 5 (future limitResetAt), job 6 (queued_launch), job 7 (expired limitResetAt, still running); `test_status_macs_and_running` asserts only 1, 2, 7 run and shop `sessions` stays 1. RED (mutation, both guards removed): `FAIL: test_status_macs_and_running`, `FAIL: test_status_one_slow_board_is_named`. GREEN: `python3 -m unittest discover -s tests -p 'test_mcp_bridge.py'` Ran 41 OK.
- minor: dropped unused `enumerate` index; `jobs_of` now reuses `board_of`.
