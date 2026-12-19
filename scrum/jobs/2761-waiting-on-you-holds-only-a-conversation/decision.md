APPROVE
Restart: scrum dashboard serve.py on port 8765 — verify: curl -sfL localhost:8765/ | grep -F -- 'Stuck: Claude clears'
Prod check: none
## Rulings
- review-code finding 1 (round 2) [minor]: defer — rare write failure; filed as follow-up.
- review-code finding 2 [minor]: override — spec Assumptions say unblock is not RAM-gated; one start per project per tick.
- codex P1 (gate unblock launches): override — same as above, spec-level choice.
- codex P2 (auto-answer re-answering an escalated stuck job): defer — spec-level choice, unconfirmed; filed as follow-up.
- codex P2 (stuckFiled before backlog add): defer — same as review-code finding 1.
- Round 1 blocking findings (stranded pass, "waiting on you" text on stuck card): fixed in bb880a58, confirmed by round 2 reviewers.
- build.md rulings (unless_open key wording, one start per tick, skipped stop kinds, test edits): accept.
- UI rendered: review-ui round 2 has Rendered: yes naming the Stuck column visible.
## Follow-ups
- skills/trevskills-scrum/board.py `cmd_stuck_escalate`: set `stuckFiled` only after `cmd_backlog_add` succeeds (or clear it on failure) so a failed backlog write is retried by `stuck_tick`; add a test in tests/test_board.py.
- skills/trevskills-scrum/board.py `auto_answer_candidate`: skip jobs with `stuck` or `stuckFiled` so a later auto-answer sweep cannot answer an escalated stuck stop; add a test in tests/test_serve.py.
## Manual checks
- Glance at the dashboard's "Stuck: Claude clears" column at 360 px on a phone once a stop lands there.
## Merge summary
Title: Move stuck stops out of Waiting on you
- A needs-human stop auto-answer leaves open gets one headless unblock pass before it reaches Trevor.
- New Stuck: Claude clears dashboard column; stuck cards are not red and offer no answer buttons.
- ESCALATE or a dead pass files one top backlog item to fix the stop at its source.
- Docs, processes list and tests updated.
