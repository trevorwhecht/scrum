STATUS: READY
## Summary
- `report_hogs` now counts two or more orphans (ppid 1) that share one command line as a single pack (`HOG_PACKS`, keyed by command). The pack's CPU is the sum of each member's growth since the last reading, so a member that joins or exits never makes a spike. It is judged by the same run rule as a single process (moved into a new `hog_step` helper), reported under the lowest member pid, and exempt from the registered-project cwd exclusion. It still only reports: nothing is signalled.
- New `empty_loop_candidates(procs)` (self-contained, stdlib `re` only) picks out orphaned, childless agent shell snapshots whose command holds an empty loop. New `stop_empty_loops(procs, skip=())` adds the age check (over `LEFTOVER_GRACE_MIN`) and the CPU floor (CPU minutes at least a tenth of the age) with one `proc_times` call, then sends SIGTERM and writes one pulse line and one `orphan` waste line with `empty_loop=True`. `idle_cleanup` runs it on every pass, skipping pids `stop_orphans` signalled, and logs `empty_loops=<n>` when n > 0.
- `SHOP_CLEANUP_SCRIPT` now carries the source of `cpu_minutes` and `empty_loop_candidates` (`inspect.getsource`) plus `GRACE = LEFTOVER_GRACE_MIN`. It stops matching loops with signal 15 and prints `loop <pid> <age_min> <cpu_min>` before its `<stopped> <removed>` line. `shop_cleanup` logs each of those lines as an `orphan` waste line with `worker=<alias>`.
- `board.PROCESSES` "Idle cleanup" lists `stop_empty_loops`. The builder and debugger load-generator line is replaced with the spec's exact text. `CLAUDE.md` gets the load-test bullet. `test_agents_ban_background_load_generators` now also asserts `own time limit`.

## Acceptance criteria
1. Same-command orphans are one hog: 8 at 40% give `{"name":"zsh","pid":9001,"pct":320,"minutes":10}`, cwd in a registered repo is still reported, claude/codex/worktree packs are not, singles and other ppids behave as before. Verified by `python3 -m unittest discover -s tests -p 'test_serve_waste_hogs.py' -k pack` (`test_orphan_pack_of_eight_counts_as_one_hog`, `test_pack_exclusions_and_non_orphans`). PASS
   - RED (with only `HOG_PACKS = {}` added): `AssertionError: Lists differ: [] != [{'name': 'zsh', 'pid': 9001, 'pct': 320, 'minutes': 10}]`
   - RED (mutation, all three exclusions dropped): `AssertionError: Lists differ: [{'name': 'claude', 'pid': 9101, 'pct': 400, ...`. Each half dropped alone also fails: worktree → `'vite', 'pid': 9121, 'pct': 400`; claude → `'claude', 'pid': 9101`; codex → `'node', 'pid': 9111`.
   - RED (mutation, pack built from any ppid): `... 'pct': 300 ... != ... 'pct': 150`
   - RED (mutation, `singles` filter drops a non-orphan sharing a pack's command): `AssertionError: Lists differ: [] != [{'name': 'twin', 'pid': 9161, 'pct': 150, ...`
   - RED (mutation, `singles` filter drops every orphan): `test_hog_reported_and_never_logged` gives `[] != [{'name': 'spin', 'pid': 4242, ...`
   - GREEN: `Ran 14 tests ... OK` for the whole `test_serve_waste_hogs.py`
2. Pack CPU is summed from per-member growth. A joiner or leaver adds no spike and a failed scan keeps the readings. Verified by `python3 -m unittest discover -s tests -p 'test_serve_waste_hogs.py' -k test_pack_member` (`test_pack_member_joining_or_leaving_adds_no_spike`). PASS
   - RED (before the implementation): `AssertionError: Lists differ: [] != [{'name': 'spinner', 'pid': 9201, 'pct': 120, 'minutes': 10}]`
   - RED (mutation, raw member CPU summed): `'pct': 5120 != 'pct': 120`
   - RED (mutation, an empty scan clears `HOG_PACKS`): `[] != [{'name': 'spinner', ...`
   - GREEN: OK
3. `stop_empty_loops` sends SIGTERM to the pack of eight and to the other loop forms (`while true`, `until false` with a literal `\\012`, `for ((;;))`, a bash snapshot). It makes one `proc_times` call and leaves alone a pid in `skip`. Verified by `python3 -m unittest discover -s tests -p 'test_serve_empty_loops.py' -k test_pack_of_eight`. PASS
   - RED (stubs returning []): `AssertionError: Lists differ: [] != [301, ..., 404]`
   - RED (mutation, `skip` dropped): `[301, 302] != [302]`
   - GREEN: OK
4. Spared cases: a live parent, an orphan with a child, a non-snapshot command (with or without loop text), a loop with a body or a time limit, mention-only with no CPU, exactly 10 min old, a pid ps does not list, CPU just under the floor, and this process. Verified by `python3 -m unittest discover -s tests -p 'test_serve_empty_loops.py' -k test_live_loop`. PASS
   - RED (stubs): `Lists differ: [] != [[108, 109, 110, 111]]`
   - RED (mutations, each guard alone): no childless check → `([102], ...)`; any ppid → `([101], ...)`; no snapshot check → `([112], ...)`; any loop body → `([106], ...)`; no age gate → `([109], ...)`; no CPU floor → `([108, 111], ...)`; no self skip → `([<test pid>], ...)`; an unlisted pid read as old → `([110], ...)`
   - GREEN: OK
5. Each stop on this Mac writes one waste line and one pulse line; a vanished or refused pid is not logged. `idle_cleanup` runs the sweep every pass, idle or not, passes `stop_orphans`' pids as `skip`, logs `empty_loops` only when n > 0, and does nothing with `SCRUM_IDLE_CLEANUP=0`. Verified by `python3 -m unittest discover -s tests -p 'test_serve_empty_loops.py' -k test_stop_is_logged` and `-k test_idle_cleanup`. PASS
   - RED (stubs): `[] != [201]` and `Lists differ: [] != [([(301, 1, ...)], [5])]`
   - RED (mutations): log even when the kill fails → `[201, 202, 203] != [201]`; pulse folder `mkdir` dropped → ERROR (FileNotFoundError); `skip` not passed → `[([...], [])] != [([...], [5])]`; `empty_loops` key dropped → the dict lacks `'empty_loops': 2`
   - GREEN: OK
6. The shop script carries the same function source, stops loops with signal 15, prints `loop` lines and counts them in `stopped`. `shop_cleanup` logs each as waste with `worker`. Verified by `python3 -m unittest discover -s tests -p 'test_serve_empty_loops.py' -k test_shop`, plus `python3 -m unittest discover -s tests -p 'test_serve_shop_cleanup.py'` (existing tests: still exec'd on its own, still returns `{alias: (stopped, removed)}`). PASS
   - RED (stubs): `AssertionError: 'def empty_loop_candidates(procs):...' not found in ...` and `[] != [{'t': 1700000000, 'kind': 'orphan', ...`
   - RED (mutations): a second, looser candidate function in the script → the source assert fails; no GRACE → `(109, 15)` killed; no CPU floor → `(108, 15), (111, 15)`; no `done` skip → 301 killed twice; no `safe` skip → the test's own pid killed; an unlisted pid read as old → `(110, 15)`; no loop-line logging → `[] != [...]`; `len(f) == 4` dropped → ERROR on the blank line; `f[0] == "loop"` dropped → `{} != {'a': (2, 0)}`
   - Standalone run: `python3 - < /tmp/b3516/script.py` (NUMS=[] IDS=[] prepended) printed `0 0`, exit=0
   - GREEN: OK, and `test_serve_shop_cleanup.py` `Ran 9 tests OK`
7. The builder and debugger line now reads exactly the spec text, the CLAUDE.md bullet sits right after the `While working, run only the tests` bullet, and the contract test asserts `own time limit`. Verified by `python3 -m unittest discover -s tests -p 'test_contracts.py' -k test_agents_ban_background` and by `wc -c agents/scrum-builder.md` → `24996` (cap 25,000). PASS
   - RED: `AssertionError: 'own time limit' not found in '- Never start a background load generator or an infinite loop ...' : builder`
   - GREEN: `test_contracts.py` whole `Ran 499 tests ... OK (skipped=1)`
   - The new markdown command, run once with a 2 s limit: `timeout 10 bash -c 'while ((SECONDS<2)); do :; done; echo ...'` printed `bash loop ended at SECONDS=2` (real 0m1.968s). This container has no zsh, so the zsh `$(jobs -p)` claim comes from the spec's incident and was not run here.

Related test files run (all OK): test_serve_empty_loops, test_serve_waste_hogs, test_serve_shop_cleanup, test_serve_headless_chrome, test_processes, test_contracts, test_dashboard_machine_meter, test_hand_queue, test_serve_e2e_runaway, test_serve_shop_blocking, test_serve_waste_leftover, test_serve_waste_reruns, test_serve_waste_sessions, test_serve_watchdog_steps, test_claude_map, test_board_pacing, test_message_job, test_shop. Also `test_serve.py` with `-k idle_cleanup`, `-k hog`, `-k orphan`, `-k shop_clean` and `-k watchdog_tick`: all OK.
Baseline guards: `grep -l baseline.json tests/*.py` → tests/test_board.py only, and there it is a review-plan fixture, not a guard. The tests that read changed paths by name (test_contracts for agents/*.md, test_processes for board.py/serve.py) were run: OK.
Lint: `ruff check --select F .` → All checks passed! Typecheck: none.
Guard mutants: `board.py --dir /workspace/scrum/scrum guard-mutants 3516-tests-and-agent-commands-never-leave-bus` printed 5 lines (serve.py stop_empty_loops' `skip`, the pulse `mkdir`, both halves of the shop `loop` line parse, both halves of the `singles` filter). Each now has a test that fails with only that mutant applied (listed under criteria 1, 3, 5 and 6).

## Rulings
- Ruling: `stop_empty_loops` takes an optional `skip=()` beyond the spec's `(procs)` signature. Filtering `stop_orphans`' pids out of `procs` instead could make a parent look childless (`stop_orphans` also stops non-ppid-1 "held" processes). Cost if wrong: one extra keyword.
- Ruling: `LEFTOVER_GRACE_MIN = 10` moved up, above `empty_loop_candidates` and `SHOP_CLEANUP_SCRIPT` (value unchanged), so the script can embed `GRACE` at import. The constant was defined after the script (old serve.py line 9565 vs `SHOP_CLEANUP_SCRIPT` at 9391). Cost if wrong: none at runtime; `stop_orphans` and `stop_leftovers` read it at call time.
- Ruling: the shop script runs the loop sweep before its `if not nums` return, so loops are found even with no finished numbers. `shop_cleanup` still only sends the script when some job is finished, as the spec's Assumptions keep. Cost if wrong: none in practice.
- Ruling: the shop script also carries `cpu_minutes` (via `inspect.getsource`) to read ps `etime`/`time` the same way `proc_times` does. That keeps one parser and the same age/CPU rule. Cost if wrong: none.
- Ruling: the per-key run logic moved into `hog_step(st, now, cpu)`, shared by singles and packs, so there is no second copy. Existing `HogsTest` tests stay green unchanged.
- Ruling: the waste `command` is cut from the first `eval ` on, else from the start, then capped at 120 characters.
- Ruling: there is no live run on real processes. The rules forbid starting an endless loop, even to test the sweep, and this Linux container is not the Mac `ps` shape. The criteria are covered by unit tests with injected scans, `proc_times` and `kill`.

## Scrum map
- Scrum map: add "- `stop_empty_loops` (and the shop cleanup script, same `empty_loop_candidates` source) SIGTERMs a ppid-1, childless agent-shell-snapshot empty loop older than `LEFTOVER_GRACE_MIN` with CPU at least a tenth of its age, logged as `orphan` waste (`empty_loop=True`); `report_hogs` counts same-command orphans as one pack." under ## Scheduling rules (Idle cleanup bullet), and replace the map's `Last verified` date with 2026-12-31

## Commits
- 63f60b04 report_hogs counts same-command orphans as one pack
- d2ae904e Stop orphaned empty-loop agent shells on this Mac and each shop worker
- 413e8c66 Agent and repo rules: a load test carries its own time limit
- 17f83263 Pin the sweep's skip, pulse folder and shop line parsing
- 1716ede5 Drop redundant guards; pin the shop script's own-pid and double-count skips
- 2adaa81a Pin the shop script's unlisted-pid skip
- bcf8dbb8 Tidy spacing and docstring wrap
