# Log each review plan, so fix round re-runs can be judged
Lane: simple — audit fix (Trevor 2027-01-01)
Complex: no — one contained change

## Request

What is wrong: on fix rounds, reviewers that had already passed ran again 829 times in 26 days and blocked 42 times (lanes audit 2027-01-01, finding 6, ~/Developer/home/claude/research/scrum-lanes-audit-2027-01-01.md). Nothing records which of those re-runs had anything to look at, so no skip rule can be tested safely.

Change: in skills/trevskills-scrum/board.py, cmd_review_plan appends one line per call to review-plan.log in that project's scrum folder: time, job, round, incremental or full and why full, roles spawned, roles carried, and how many files of the fix match the security patterns, match the UI globs, and whether the fix is tests only. Reuse the pattern lists and the log helper board.py already has. Keep the log out of git the same way the other scrum logs are. A failed write never stops a review.

No behaviour change: the plan it returns stays the same.

Done when: a unit test calls cmd_review_plan for a first round and for a fix round and finds one correct line for each, a second test makes the log unwritable and still gets the same plan, and the existing review plan tests pass unchanged.

Paths under ~/Developer/home are on Trevor's Mac and cannot be read from the cloud: the finding is stated in full above.
