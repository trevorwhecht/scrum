Lane: fast
Complex: no

Watchdog `slow request` lines name only the path, so 37 slow dashboard GETs of 5 to 10 s (2026-12-11 23:56 to 2026-12-12 01:27 UTC: `/p/*/board.json` on five projects, `/api/machine` 10 s) cannot be traced to a call; they were still there after job 2465 (messageManager digest 031 p3). In `skills/trevskills-scrum/serve.py`, time each named call in `board_with_activity` (`job_costs`, `activity`, `resume_refusal`, `checkout_alert`, `digest_alerts`, `reply_alerts`, `e2e_full_record`, `ui_sweep_record`, `read_backlog`, `auto_off`, `claim_hold_text`) and in `machine_status` with `step_timer`, plus the seconds spent waiting on `BOARD_ACTIVITY_LOCKS` or `MACHINE_LOCK`. Hand those calls to `note_slow_request` through a thread-local the GET handler reads, and add `call`, `n`, `total`, `untimed` and `wait` to the line, as `log_slowest` does for a slow step. Add the cases to `tests/test_serve.py`. Lane: fast. Complex: no.
Hard stops: none
