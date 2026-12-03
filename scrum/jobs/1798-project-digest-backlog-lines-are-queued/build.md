STATUS: READY
## Summary
PIPELINE_LINE_RE narrowed to board.py, serve.py, dashboard.html, skills/trevskills-scrum/. The four record read/write bodies now use load_json and board._write_json.
## Acceptance criteria
1. Project dashboard path line stays on project board — new test_digest_auto_project_dashboard_path_line_stays_on_project_board; RED (failed before the regex change), GREEN after — PASS (`python3 -m unittest tests.test_serve -k project_dashboard_path`)
2. skills/trevskills-scrum/dashboard.html, board.py, serve.py still routed — updated b2 test plus existing pipeline tests — PASS (`-k pipeline_backlog`, 19 tests OK)
3. e2e_full_record/ui_sweep_record — existing record tests (`-k e2e_full -k ui_sweep`; tests.test_serve_e2e_full_handover 12 OK) — PASS
4. write_* via board._write_json — same tests — PASS
No Typecheck/Lint (none); full Test left to Check gate.
## Rulings
- Ruling: kept 2-space indent on the four one-line bodies as the spec says — spec — none
## Scrum map
- none
## Commits
- Narrow PIPELINE_LINE_RE and share JSON record helpers
