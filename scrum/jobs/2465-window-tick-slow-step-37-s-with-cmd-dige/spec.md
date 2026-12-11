# window_tick slow step: cmd_digest_due reads questions twice
Complex: no — promoted from lilguy
Lane: lilguy

window_tick slow step 37 s with `cmd_digest_due` 15 s on onewitharts: in `cmd_digest_due` in `skills/trevskills-scrum/board.py`, read `questions_marker` and `questions_lines` once and pass them to `questions_due` as optional arguments, so one call parses questions.log once and lists digests/ for the marker once (today twice and three times); in `tests/test_board.py` add a case that wraps `_json_lines` and `questions_marker` with counters and asserts one call each per `cmd_digest_due`, with the same `due`, `reason` and `questionsGrowth` as before.

## Acceptance criteria
- `cmd_digest_due` calls `questions_marker` once and parses questions.log (`_json_lines`) once; `questions_growth` and `questions_due` take optional `marker` and `lines` arguments and read them themselves when omitted.
- `due`, `reason` and `questionsGrowth` are unchanged.
- tests/test_board.py `test_digest_due_reads_questions_once` pins one call each.

## Likely files
- skills/trevskills-scrum/board.py
- tests/test_board.py

Hard stops: none
