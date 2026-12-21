VERDICT: PASS
## Findings
1. [minor] (confidence 50) (codex) skills/trevskills-scrum/mcp_bridge.py:159-160 — a job whose `limitResetAt` has passed but that the watchdog has not yet resumed (resume waits at least another 120 s) is listed as running — a short window of over-count; fix: treat any numeric `limitResetAt` as held, if the marker is cleared on resume.
## Notes
- Round 1 blocking finding is fixed: `is_running` now excludes `queued_launch` and a future `limitResetAt`, and `has_mac` goes through it. The test fixtures add a limit-held job, a queued_launch job and an expired-limit job (job 7, still running). `board_of` is hoisted and the unused `enumerate` is gone.
- codex: ran (round-2/codex-review.md). Its P2 about `runsOn: "any"` being reported as `mac` is not kept, because spec criterion 5 chooses that fallback. Its P2 about expired limit holds is the minor above. The test for job 7 pins the current behaviour.
- check.md PASS (6325 tests).
