VERDICT: PASS
## Findings
No findings.

## Notes
- codex: ran, no actionable findings.
- do_GET resets SLOW_CALLS at the start and clears it in `finally`. A call made outside a GET (watchdog or POST) times into a throwaway list, so nothing leaks between requests. `note_lock_wait` is a no-op outside a GET.
- `slowest_call` is shared by `log_slowest` and `note_slow_request`, so the two lines use the same call, n, total and untimed fields. `untimed` subtracts the lock wait first, as the spec asks.
- check.md: PASS, 5461 tests, ruff F clean. Two load flakes passed on retry.
