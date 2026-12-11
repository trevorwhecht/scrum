VERDICT: PASS
## Findings
1. [minor] (confidence 70) skills/trevskills-scrum/board.py:2132-2146 — a root with no qualifying digest: `questions_marker` returns None, which the new optional args also use for "not passed", so `questions_growth` and `questions_due` re-read the marker (3 calls instead of 1) — use a sentinel default (`_UNSET`) so an explicit None counts as read. The spec itself says "optional arguments, read when omitted", so this is not blocking, and the test covers only the has-digest case.
## Notes
- codex: ran, no findings.
- Existing digest_due tests plus the new RED/GREEN test cover the has-digest case; `due`, `reason` and `questionsGrowth` are unchanged.
