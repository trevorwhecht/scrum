STATUS: READY
## Summary
A Watchdog `slow request` line for `/p/*/board.json` or `/api/machine` now names the slowest call it timed. `Handler.do_GET` resets a thread-local `SLOW_CALLS` (`calls` list, `wait` seconds) at the start of every GET, clears it at the end, and passes both to `note_slow_request(path, secs, calls=None, wait=None)`. The old two-arg form still logs the same line as before.
- `board_with_activity` times each named call through `request_timer(project)`: `job_costs`, `activity`, `resume_refusal`, `checkout_alert`, `digest_alerts`, `reply_alerts`, `e2e_full_record`, `ui_sweep_record`, `read_backlog`, `auto_off` and `claim_hold_text`. `request_timer` is `step_timer` over `SLOW_CALLS.calls`, or over a throwaway list when called outside a GET.
- `machine_status` times each of its reads the same way, under project `machine`.
- `cached_board_with_activity` and `cached_machine_status` add the seconds spent waiting on `BOARD_ACTIVITY_LOCKS` or `MACHINE_LOCK` through `note_lock_wait`.
- `log_slowest` and `note_slow_request` share the new `slowest_call(calls, elapsed)`, which does the summing that used to sit inside `log_slowest`. `log_slowest` logs exactly the same fields as before.

## Acceptance criteria
1. Slow request lines name the call (`call`, `n`, `total`, `untimed`, `wait`). The named `board_with_activity` and `machine_status` calls and the two lock waits are timed through a thread-local that the GET handler reads. Cases are in `tests/test_serve.py`.
   - Verified by `python3 -m unittest discover -s tests -p 'test_serve.py' -k SlowRequest`, which covers the new tests `test_line_names_slowest_call_and_wait`, `test_line_names_untimed_when_over_total`, `test_lock_wait_without_calls_still_named`, `test_do_get_passes_thread_local_calls_and_wait`, `test_board_lock_wait_recorded`, `test_machine_lock_wait_recorded`, `test_board_with_activity_times_named_calls` and `test_machine_status_times_its_calls`.
   - RED: `Ran 15 tests ... FAILED (errors=8)`, from `AttributeError: module 'serve' has no attribute 'SLOW_CALLS'` and `TypeError: note_slow_request() takes 2 positional arguments but 4 were given`.
   - GREEN: `Ran 15 tests in 1.555s OK`.
   - PASS

Other runs:
- Related test_serve.py classes: every class that names machine_status, board_with_activity, board.json, log_slowest, step_timer, MACHINE_LOCK, BOARD_ACTIVITY, /api/machine or do_GET (54 classes, including BoardActivityCacheTest, JobStatesTest, RestartBlockersTest, SweepParentsSlowStepTest and ServeTest). Run with `-k test_serve.<Class>.` each: `Ran 1267 tests in 246.829s OK`. PASS
- Each of these files run with `python3 -m unittest <file>` gave OK: test_serve_watchdog_steps (it pins `log_slowest`), test_app, test_dashboard_cost, test_live_checks, test_serve_launch_cpu_gate, test_serve_no_git, test_serve_shop, test_serve_waste_hogs, test_serve_memory_holders, test_serve_done_page, test_digest_tokens. PASS
- Baseline guards:
  - `grep -rlF '"serve.py").read_text' tests` lists test_volume, test_contracts, test_terminal_background, test_processes and test_digest_tokens. All OK.
  - `grep -rlF 'skills/trevskills-scrum/serve.py' tests` lists test_board.py, test_serve.py and test_dashboard_error_states.py. These are fixture or command strings, per the project.md note. test_dashboard_error_states was run anyway: OK.
  - Only tests/test_board.py names `baseline.json`, as a fixture.
- Typecheck and Lint: none in PROJECT.
- No UI change, so no walkthrough.

## Rulings
- Ruling: the two existing SlowRequestTest mocks of note_slow_request (`test_do_get_times_board_and_machine_only`, `test_route_error_still_timed`) now take `lambda path, secs, *a`. No expectation changed. — do_GET now passes calls and wait, as the hint asks, and those mocks took exactly two arguments. — Cost if wrong: none, since the asserts are unchanged.
- Ruling: `wait` is logged whenever do_GET passed it and either calls is non-empty or wait is above 0, not only when calls exist. — A poll that waited on another poll's compute and then hit the cache times no call of its own, and the wait is then the whole story (`test_lock_wait_without_calls_still_named`). The two-arg form (wait=None) logs no wait. — Cost if wrong: one extra field on such lines.
- Ruling: `untimed` on a request line is the request's seconds minus the lock wait minus every timed call. As in log_slowest, it is logged only when it is more than total. — Lock wait is already reported as `wait`, so counting it again would double it. — Cost if wrong: untimed reads lower by the wait.
- Ruling: the request line leaves out slowest_call's `project` and its single-call `secs`. — The spec names only call, n, total, untimed and wait, and `secs` already holds the request's own seconds. — Cost if wrong: one field less.
- Ruling: `machine_status` reads are timed under project `machine`. Each shop entry's `cooling_down` and `restart_blockers` are also timed, so with shop Macs their `n` counts include the per-worker calls. `machine_history` and `COOLDOWN_ETA.get` are not timed, since they are in-memory reads. — Cost if wrong: an in-memory read shows up as untimed.
- Ruling: outside a GET (watchdog threads, POSTs), `request_timer` times into a throwaway list and `note_lock_wait` does nothing, so nothing builds up on threads that never reset. — Cost if wrong: none.

## Scrum map
- none

## Commits
- e3002df6 Name the slowest call and lock wait on Watchdog slow request lines
