# window_tick slow step: cmd_digest_due reads questions twice
Complex: no — promoted from lilguy
Lane: lilguy

window_tick slow step 37 s with `cmd_digest_due` 15 s on onewitharts: in `cmd_digest_due` in `skills/trevskills-scrum/board.py`, read `questions_marker` and `questions_lines` once and pass them to `questions_due` as optional arguments, so one call parses questions.log once and lists digests/ for the marker once (today twice and three times); in `tests/test_board.py` add a case that wraps `_json_lines` and `questions_marker` with counters and asserts one call each per `cmd_digest_due`, with the same `due`, `reason` and `questionsGrowth` as before.
