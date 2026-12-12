APPROVE
Restart: scrum dashboard serve.py on port 8765 — serve.py — verify: curl -sfL localhost:8765/
Prod check: none
Deploy: none
## Prod runs
- none
## Rulings
- builder Ruling (SlowRequestTest mocks take `*a`): accept — asserts unchanged, needed for the new do_GET call shape.
- builder Ruling (wait logged even with no timed calls): accept — a cache hit after a lock wait is exactly the case worth naming.
- builder Ruling (untimed excludes lock wait): accept — avoids double counting with `wait`.
- builder Ruling (request line omits project and single-call secs): accept — matches the spec's field list; `secs` already means request seconds.
- builder Ruling (machine_status timed under project `machine`, shop per-worker calls counted, in-memory reads untimed): accept — reasonable granularity.
- builder Ruling (request_timer/note_lock_wait are no-ops outside a GET): accept — prevents thread-local buildup on watchdog/POST threads.
## Merge summary
Title: Name the slowest call and lock wait on slow request lines
- Watchdog `slow request` lines for board.json and /api/machine now carry call, n, total, untimed and wait from a per-request thread-local
- board_with_activity and machine_status time each named call; board and machine lock waits are recorded
- log_slowest and note_slow_request share a new slowest_call helper; tests added in tests/test_serve.py
