VERDICT: CHANGES
## Findings
1. [blocking] (confidence 80) (codex) skills/trevskills-scrum/mcp_bridge.py:152-153 — a job still in an active stage but held by a usage limit (`limitResetAt` in the future) or waiting on a queued launch (`queued_launch`) runs no session — `is_running` lists it in `scrum_status.running`, in the per-shop-worker `sessions` count, and (via `has_mac`) gives it a `mac` in `brief()`. board.py treats both as not running (board.py:10474 "Needs-human, paused and limit-held (limitResetAt) siblings run nothing"; board.py:13246 `j.get("queued_launch")`). The tool exists to say why work is held, so showing held jobs as running gives a wrong count and a wrong picture — fix: in `is_running` also require `not job.get("queued_launch")` and not a numeric `limitResetAt` greater than `time.time()`; add a test in `test_status_macs_and_running` with a held build job and a queued_launch job that appear in neither `running` nor the shop `sessions` count.
## Notes
- codex: ran (round-1/codex-review.md). Its P2 about `runsOn` ("any") being reported as `mac` is not kept: the spec's `mac` rule names `runsOn`/`runs_on` as a fallback explicitly (acceptance criterion 5 tests "any"), so that is the chosen behaviour.
- shop-room.json is read beside projects.json, matching board.py:7398; the spec's "beside it" wording is ambiguous and the ruling is sound.
- Minor: `read_pulse_tail` has an unused `enumerate` index `i`; `board_of` duplicates the fetch in `jobs_of`. Taste only.
- check.md PASS (6325 tests); the new tests were shown red against origin/main.
