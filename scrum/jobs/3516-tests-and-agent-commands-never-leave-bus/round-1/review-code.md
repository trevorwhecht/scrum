VERDICT: PASS
## Findings
No findings.

## Notes
- codex: skipped — codex not installed (`command -v codex` printed nothing). Rubric read from the worktree's codex/AGENTS.md because ~/.codex/AGENTS.md does not exist in this cloud session.
- Checked against the spec: criteria 1-2 (report_hogs pack keyed by command with per-member growth, hog_step shared with singles, exclusions applied to packs only by command, registered-project cwd exemption), 3-5 (empty_loop_candidates regex incl. literal `\\012`, `for ((;;))`, near-miss bodies; stop_empty_loops age/CPU gates, self and skip pids, log only on a successful kill; idle_cleanup wiring and `empty_loops` key only when n > 0), 6 (SHOP_CLEANUP_SCRIPT embeds the function source via inspect.getsource, GRACE constant, loop lines parsed in shop_cleanup with worker alias) and 7 (exact line text in builder/debugger, CLAUDE.md bullet placement, builder.md 24996 bytes). All implemented as specified.
- Focused re-runs in the worktree: test_serve_empty_loops.py (6 tests) and test_serve_waste_hogs.py (14 tests) OK. check.md shows the full suite and ruff passing.
- build.md's guard-mutation list covers each guard alone (childless, ppid, snapshot, body, age, CPU floor, self, unlisted pid, skip, pulse mkdir, shop line parse halves, singles filter halves).
- The snapshot regex matches `zsh -c source ...` as the spec words it, and the same shape as the existing SNAPSHOT_WRAP_RE. Not run against a real Mac ps line (build.md says so), so a snapshot command with extra flags (e.g. `-c -l`) would be spared; that fails safe.
- The LEFTOVER_GRACE_MIN move above SHOP_CLEANUP_SCRIPT keeps its value; stop_orphans and stop_leftovers read it at call time (build.md ruling holds).
