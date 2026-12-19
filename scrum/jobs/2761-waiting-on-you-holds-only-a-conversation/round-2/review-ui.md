VERDICT: PASS
Rendered: yes — "Stuck: Claude clears · 2" column with cards reading "Claude clearing it · 22m ago" visible beside NEEDS-HUMAN · 1 (SPEC QUESTION keeps "waiting on you"); demo board on a fresh serve.py at 1920 and 430 (picker "Stuck: Claude clears (2)", stuck cards in view); base compared at 430 and 1920 (BASE shows all 3 jobs in NEEDS-HUMAN · 3, each "waiting on you")
## Findings
(none) Round-1 blocking finding fixed: activity_compute now returns STUCK_TEXT for a needs-human job with `stuck`; pinned by test_stuck_activity_names_claude_not_you.
## Notes
- No clipping or overflow at 430 or 1920; the stuckFiled/escalate changes are server-side only.
