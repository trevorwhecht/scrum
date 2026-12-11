sweep_parents slow step, 2 times
Lane: lilguy — bug

sweep_parents slow step, 2 times (32 to 39 s before the resume_refusal fix, then 41 s at 2026-12-11 17:56 UTC in trevskills-scrum digest 199 with 17 s untimed and note_held n=32 on billmeez): in `skills/trevskills-scrum/serve.py`, give `ready_waiting` an optional `jobs` argument. Have `_sweep_parents` pass its pass's board at each `note_held` call (re-read after a cmd_ready that started a child), timed as `ready_waiting`, so a pass reads board.json once for these calls, not once per held parent. In `SweepParentsSlowStepTest` in `tests/test_serve.py`, add a case that fails when one pass over 3 machine-held parents calls `board.read_board` more than once.
