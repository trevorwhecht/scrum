VERDICT: CHANGES
Rendered: yes — "Stuck: Claude clears · 2" column visible beside NEEDS-HUMAN · 1 (SPEC QUESTION card stays there, no stuck card in it); demo board on a fresh serve.py with 2 stuck and 1 spec-question job, 1920 px, and 430 px (picker lists "Stuck: Claude clears (2)", default pick needs-human); BASE not rendered separately (the change adds a column and leaves the needs-human card unchanged)
## Findings
1. [blocking] (confidence 90) skills/trevskills-scrum/serve.py:11699 (STAGE_TEXT, read by activity()) — every stuck card's footer line still reads "waiting on you · 21m ago", because activity text is keyed on stage `needs-human`. It sits under the "Stuck: Claude clears" heading and under the status line "Stuck, Claude clears it: …", and the spec says a stuck job is never shown as waiting on Trevor. Fix: make the activity text for a job with `stuck` set read something like "Claude clearing it" (in activity(), or in dashboard.html card() when isStuck(job)), and pin it in a test.
## Notes
- Stuck column heading, count, status line, stop box (no answer buttons) and the mobile picker label look right; no clipping or overflow at 430 or 1920.
- Only the stuck cards were checked at 430: the picker defaults to needs-human, as the spec says.
