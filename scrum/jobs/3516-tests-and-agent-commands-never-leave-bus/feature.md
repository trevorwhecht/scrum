Tests and agent commands never leave busy loops running after they end.
Lane: standard
Complex: no

Tests and agent commands never leave busy loops running after they end. Found 2026-12-28 on the shop Mac: a scrum session in ~/scrum-work/trevskills-scrum/tests ran `for i in 1..8; do (while :; do :; done) & done` to load the CPU for `test_phases -k spool_line_without`, was cut off before its own `kill $(jobs -p)`, and the eight loops ran 7 hours at about 325% CPU while the shop limit sat at 2 jobs. Nothing caught them: serve.py report_hogs needs over one full core per process and each used about 40%, and stop_orphans needs a finished job's worktree or job folder in the command or cwd, and theirs was the main checkout. Build: (1) add up the CPU of orphans (ppid 1) sharing the same command, so a pack counts as one hog; (2) on every Mac, stop an orphan whose command is an agent shell snapshot running an empty loop, older than LEFTOVER_GRACE_MIN, with no children, and log it as waste; never a process doing other work; (3) agent load tests get a time limit in the command itself. Test: a pack of eight is stopped, a live session's own loop and a real build are not.
Points: 5

## Pre-written spec

# Busy loops never outlive the test or agent command that started them
UI surface: no
Hard stops: none
Human setup: none
Lane: standard
Complex: no

## Problem
On 2026-12-28 a scrum session on the shop Mac started eight `(while :; do :; done) &` loops, was cut off before its own `kill`, and they ran for 7 hours at about 325% CPU. Nothing caught them. `report_hogs` needs one process over a full core and each used about 40%. `stop_orphans` needs a finished job's path in the command or cwd, and theirs was the main checkout.

## Scope
In:
- `report_hogs` counts orphans (ppid 1) with the same command as one pack and adds up their CPU. It still only reports.
- A new sweep stops orphaned empty-loop agent shells, on this Mac (from `idle_cleanup`) and on each shop worker (inside `SHOP_CLEANUP_SCRIPT`), with one shared detection rule, and logs each as waste.
- The builder, debugger and repo rules say a load test carries its time limit in its own command.

Out: stopping any hog other than an empty-loop orphan; changes to `stop_orphans`, `stop_leftovers`, `HOG_PCT`, `HOG_SPAN_S` or `LEFTOVER_GRACE_MIN`; the dashboard.

## Acceptance criteria
1. Two or more processes with ppid 1 and the identical command line are one hog. Eight at 40% each, held for `HOG_SPAN_S`, give one entry `{"name": hog_name(cmd), "pid": <lowest member pid>, "pct": 320, "minutes": 10}`. Nothing is signalled. A pack is reported even when its cwd is inside a registered project. A pack whose command is a claude or codex line or names `/.claude/worktrees/` is not reported. A single process, and same-command processes with another ppid, behave as before. (verify: `HogsTest.test_orphan_pack_of_eight_counts_as_one_hog`, `HogsTest.test_pack_exclusions_and_non_orphans`)
2. A pack's CPU is summed from per-member growth between two readings. A member first seen in this scan adds nothing for that interval, and a member that has exited adds nothing, so joining or leaving never creates a spike and an exit never gives a negative rate. A failed scan (empty list) keeps the pack's readings. (verify: `HogsTest.test_pack_member_joining_or_leaving_adds_no_spike`)
3. `stop_empty_loops` sends SIGTERM to a process only when all of these hold (verify: `EmptyLoopsTest.test_pack_of_eight_is_stopped`):
   - its ppid is 1 and no process in the scan has it as parent;
   - its command is an agent shell snapshot (`zsh` or `bash` `-c source <...>/shell-snapshots/<name>.sh ...`);
   - that command holds an empty loop: `while :`, `while true`, `until false` or `for ((;;))` whose body is only `:` or `true`, with `;`, spaces, newlines or ps's literal `\012` between the words;
   - it has run over `LEFTOVER_GRACE_MIN` minutes;
   - its CPU minutes are at least a tenth of its age in minutes.

   A pack of eight incident-shaped commands is stopped whole.
4. It never stops any of these (verify: `EmptyLoopsTest.test_live_loop_real_work_and_near_misses_are_spared`):
   - a loop whose parent is a live session (ppid not 1);
   - an orphan snapshot shell with a child (a real build or test run), even when its command also holds the loop text;
   - an orphan non-snapshot command (`npm run build`, `node server.js`);
   - a loop with a body or a time limit (`while :; do sleep 5; done`, `while ((SECONDS<300)); do :; done`);
   - a shell that only mentions the loop and uses no CPU;
   - a loop exactly `LEFTOVER_GRACE_MIN` old or younger;
   - a pid `proc_times` does not list;
   - this process.
5. Each stop on this Mac writes one `board.log_waste("orphan", None, [], [pid], cpu_min, empty_loop=True, age_min=..., command=...)` line (command: from `eval ` on, at most 120 characters) and one pulse.log line `{"t", "orphan_killed": pid, "job": null, "empty_loop": true, "cpu_min", "age_min"}`. A pid that vanished or refuses the signal is not logged. `idle_cleanup` runs the sweep every pass, idle project or not, skips pids `stop_orphans` already signalled, adds `empty_loops=<n>` to its processes.log line only when n > 0, and does nothing with `SCRUM_IDLE_CLEANUP=0`. (verify: `EmptyLoopsTest.test_stop_is_logged_as_waste`, `EmptyLoopsTest.test_idle_cleanup_runs_the_sweep`)
6. The shop cleanup script applies the same rule (the same function source, not a second regex), stops matching loops with signal 15, prints one `loop <pid> <age_min> <cpu_min>` line each before its final `<stopped> <removed>` line, and counts them in `stopped`. `shop_cleanup` logs each as the waste line of criterion 5 with `worker=<alias>` (no `command` needed). `SHOP_CLEANUP_SCRIPT` still runs when exec'd on its own, and `shop_cleanup` still returns `{alias: (stopped, removed)}`. (verify: `EmptyLoopsTest.test_shop_script_stops_the_same_loops`, `EmptyLoopsTest.test_shop_cleanup_logs_worker_loops`)
7. In `agents/scrum-builder.md` and `agents/scrum-debugger.md`, the line starting `- Never start a background load generator` becomes exactly: ``- Never start a background load generator or endless loop; mock the load reading. A real load test's command has its own time limit (`while ((SECONDS<300))`). Background processes get `P=$!` and `trap "kill $P" EXIT` in the same shell.`` `agents/scrum-builder.md` stays at most 25,000 bytes. The repo `CLAUDE.md` gets one bullet after the `While working, run only the tests` bullet: ``- A load test carries its time limit in its own command (`while ((SECONDS<300)); do :; done`), never only in a later `kill`: a tool timeout kills the shell first, and in zsh `$(jobs -p)` is empty.`` (verify: `tests.test_contracts` method `test_agents_ban_background_load_generators`, extended to assert `own time limit` in that line; `wc -c agents/scrum-builder.md`)

## Likely files
- `skills/trevskills-scrum/serve.py` (functions: report_hogs, stop_empty_loops, empty_loop_candidates, idle_cleanup, shop_cleanup)
  - `empty_loop_candidates(procs: list[tuple[int, int, str]]) -> list[int]` holds the ppid, child, snapshot and loop-text checks. It is self-contained (stdlib `re` only) so its source can be placed in `SHOP_CLEANUP_SCRIPT`.
  - `stop_empty_loops(procs: list[tuple[int, int, str]]) -> list[int]` adds the age and CPU checks (one `proc_times` call, only when there is a candidate), signals and logs.
- `skills/trevskills-scrum/board.py` (functions: PROCESSES) - add `stop_empty_loops` to the `Idle cleanup` entry
- `agents/scrum-builder.md`
- `agents/scrum-debugger.md`
- `CLAUDE.md`
- `tests/test_serve_empty_loops.py` (new, class `EmptyLoopsTest`; import `test_serve` first for its env pins)
- `tests/test_serve_waste_hogs.py`
- `tests/test_contracts.py`

## Assumptions
- Size: about 8 files, 230 lines
- "Running an empty loop" is read from the command text, since a forked loop subshell shows its parent's whole command in ps. The childless and CPU checks keep it to a process that is really spinning and doing nothing else. The CPU floor (a tenth of age) is our addition; the incident loops ran at about 40%.
- The new sweep reuses waste kind `orphan` with `empty_loop=True`, so no new waste kind or digest change.
- A pack is exempt from the registered-project cwd exclusion because the incident pack sat in a main checkout and `report_hogs` never signals. Single processes keep the exclusion.
- A pack that shrinks to one process, or a lone process that gains a twin, starts its 10 minutes over.
- "On every Mac" means this Mac's watchdog plus the existing shop cleanup call. It keeps that call's limits: at most once per 10 minutes per worker, not while the worker is cooling down or unreachable, and only when some job is done or aborted.
- A shop worker's hog packs are not reported (`report_hogs` scans only this Mac, as today).
- Scrum map: ## Scheduling rules - in the Idle cleanup bullet add: `stop_empty_loops` (and the shop cleanup script) SIGTERMs a ppid-1, childless agent-shell-snapshot empty loop older than `LEFTOVER_GRACE_MIN`, logged as `orphan` waste; `report_hogs` counts same-command orphans as one pack.
