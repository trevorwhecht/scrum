STATUS: READY
## Summary
`agent-model-clamp.py` now gives a model-less `scrum-spec-writer` call `model: sonnet` when jev.log's last `spec-model` line says sonnet, else when `jev-gate.py spec-model <JOB_DIR>` (30 s timeout, check=True) answers sonnet. Any error, timeout or opus answer leaves the call alone (main's fail-open). I pulled the JOB_DIR parse and the last-line read out into `job_dir` and `last_decision`, which the builder path now shares.
## Acceptance criteria
1. Sonnet spec-model line, opus line, bad JOB_DIR, gate fallback — verified by `python3 -m unittest tests.test_agent_model_clamp` (20 tests, OK) — PASS
   - RED (source restored to origin/main): `FAIL: test_spec_writer_sonnet_when_last_spec_model_line_says_sonnet`, `FAIL: test_spec_writer_runs_the_gate_without_a_line_and_it_logs`, Ran 20, FAILED (failures=2). The opus, bad-JOB_DIR and gate-opus tests pass on main because main leaves the call alone, so they only guard against over-clamping.
   - GREEN: Ran 20 tests, OK.
2. Builder behaviour unchanged after the refactor — same file's builder tests, PASS. `tests.test_contracts`: 382 tests, OK.
Typecheck, Lint: none in PROJECT.
## Rulings
- Ruling: the gate-fallback tests use a `Complex: no` header or an empty feature.md, so the gate makes no Jev call — a real Jev call would make the test depend on the network — a test could miss a Jev-path bug.
## Scrum map
- none
## Commits
- Clamp a model-less spec writer to sonnet when spec-model says so
- Fix builder jev.log path after refactor
