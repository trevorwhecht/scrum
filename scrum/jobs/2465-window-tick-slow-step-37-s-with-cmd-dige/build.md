STATUS: READY
## Summary
`cmd_digest_due` reads `questions_marker` and the questions.log lines once and passes them to `questions_growth` and `questions_due` as optional `marker` and `lines` arguments (read themselves when omitted). Committed as 15c7a6bc.
## Acceptance criteria
1. One `questions_marker` call and one `_json_lines` parse per `cmd_digest_due`; optional args on `questions_growth`/`questions_due` — verified by `python3 -m unittest tests.test_board -k digest_due` (6 tests OK) — PASS
2. `due`, `reason`, `questionsGrowth` unchanged — verified by the same run (existing digest_due tests plus the new case compare them) — PASS
3. `test_digest_due_reads_questions_once` pins one call each — verified by `python3 -m unittest tests.test_board -k test_digest_due_reads_questions_once`
   - RED (board.py restored to origin/main): FAILED (failures=1), AssertionError: {'lines': 2, 'marker': 3} != {'lines': 1, 'marker': 1}
   - GREEN (HEAD): OK — PASS
Baseline guards: not run; the change touches only board.py behaviour, and the lilguy check already passed. Typecheck and Lint not re-run, as instructed. No UI, so no render.
## Rulings
- Ruling: no source change — the committed diff meets the spec — cost if wrong: none.
## Scrum map
- none
## Commits
- 15c7a6bc cmd_digest_due reads questions marker and lines once
