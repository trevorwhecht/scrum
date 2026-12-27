---
name: scrum-code-map
description: Load before speccing or building a change to skills/trevskills-scrum/board.py, serve.py, mcp_bridge.py or dashboard.html. Names the functions and tests the scrum keeps re-tracing, so you start from them.
---

# Scrum code map

Find a function with `grep -n 'def <name>'`, a constant or class with `grep -n '<name>'`; never trust a line number. Read a function's docstring first, where it has one.

## board.py (`skills/trevskills-scrum/board.py`)
- Subcommands are `cmd_<name>` functions (`cmd_ask`, `cmd_abort`, `cmd_hook`, `cmd_register`, `cmd_backlog_add`, ...).
- `cmd_hook(event, tty, pid=None)`: the `board.py hook` entry the SKILL.md frontmatter hooks call. `waiting_text(event)` picks the text; the job is matched by its recorded claude pid, else by tty.
- `pace_cap(...)` always returns None (job 282) and is kept only for continue.py; `usage_allowance(usage, now, live)` is the usage gate for automated claims.
- `machine_ok(path, manual=False, claim=False, own_load=False, cool=True)`: None when there is room, else the reason. Order: cool-down (`COOLING`, only when `claim` and not `manual`), free RAM, swap, free disk, CPU busy (skipped when `manual`; `MAX_CPU_BUSY_PCT`, the mean of the last 3 `top` samples the serve.py watchdog records via `record_cpu_sample`), CPU load (skipped when `manual`; `MAX_CPU_LOAD_PCT`, the 5-minute load average over `os.cpu_count()`), session ceiling. Gates new claims, resumes and auto-continue starts only; cool-down holds every automatic start of new work (claim=True: Run-all and BigBoy child claims via `cmd_ready`, `wake_waiting`, auto-continue, `/api/machine`; `manual=True` from Setup done and Play lets Trevor's clicks through), `window_tick` skips the bad-window digest while `cooling_down()`, and `next` (no index), `runall-start` and `roadmap-next` check `cooling_down()` themselves; `cloud-claim` and serve.py `offload_tick` (`cool=False`) are never held by cool-down. While `cooling_down()`, `cmd_set` parks a headless job session at its next `WATCHED` stage (`park_caller`, reason `COOLDOWN_PARK`, then SIGTERM to the caller) and serve.py `auto_resume` restarts it once the flag is gone; serve.py `launch_queued` holds a queued start Trevor did not queue; `cooldown_boot_end` ends a flag older than the Mac's last boot.
- `finish_first(root=None, jobs=None, light=False)`: None, or why no automatic new claim may start now (job 971): a solo run or a hand-queued start anywhere, a job on the Check, E2E or Build queue, or a stalled job (`resume_waits`) waiting on the machine gate. A queue or resume wait on another project's board stops holding once it is over `FLIGHT_HOLD_SECS` old (`flight_wait_secs`), and neither holds a `light=True` claim (job 3171). `cmd_next` (no index), `cmd_ready` (not manual, not shop), serve.py `wake_waiting`, `queue_ready_waiting`, `idle_claim`, `_sweep_parents`, `auto_continue_tick` and `cpu_first` (for a waiting-child candidate, job 1499) ask it. `resume_gate(root, job)` is the resume form of `machine_ok`: a live-idle stall (`LIVE_IDLE`) skips the CPU load gate.
- `ram_room(floor=1, light=False)`: how many sessions a claim batch may start. `cmd_ready` and the watchdog's `RESUME_ROOM` use floor=1 (never below 1); serve.py `spawn`, `start_ready` and `pulse_tick` use `floor=0` (raw room, 0 or less when full), and `spawn` passes `light=light_job(...)` for fast and simple scrum jobs. `ram_room_reason(light)` builds the `ram_room(free=..,est=..,min=..,young=..,sessions=..)` token serve.py `note_queue_gate` writes to queue-gates.txt.
- `resume_blocker(root, job_id, live=())`: a `Blocker` (a str with `.ids`) when a sibling child holds overlapping files; it applies `slot_conflict` against siblings only.
- Launch gates live in `cmd_ready(root, parent_id, live=(), manual=False, only=None)`, and its docstring states every rule. Holders come in two pools: `slots` (in-progress, paused or stalled siblings) and `outside` (live or in-progress leaf jobs of other trees; files from `child_files` when specced, else `holder_files`).
- `slot_conflict(k, busy, files, extra=(), fast=False, funcs=None, big=BIG_SHARED_FILES)` is the one overlap rule both callers share: `parallel=no` or unreadable Likely files runs alone, `shared_files` decides a clash, `is_test_path` files never clash, and `BIG_SHARED_FILES` plus the project's `big_shared(root)` paths (project.md `- Shared files:`, passed as `big=`) clash only once `SHARED_BIG_LIMIT` holders name one, counted across both pools; `funcs` (id -> `likely_funcs`) lets a fast kid skip a holder whose named functions on a `BIG_SHARED_FILES` path are disjoint from its own.
- Holders in `POST_BUILD` stages hold no slot, a fast or simple scrum kid skips a holder still in `spec` that shares no file, a Critical kid skips `unbuilt` holders, and a hold older than `OVERLAP_HOLD_MAX_S` is released.
- Each hold sets `overlap_hold` on the kid and writes a gate to `jobs/<id>/queue-gates.txt` with `note_queue_gate` (`overlap:<holder>:<file>` from `overlap_gate`, `runs_alone:<id>`, `depends_on:<id>`, `overlap_skipped:<id>`), which timing.md's Queue gate column reads.
- Find their tests with `grep -n 'cmd_ready\|slot_conflict\|resume_blocker' tests/test_board.py`.
- `session_alive_fn()`: the live-session check for every claude process, Terminal and pre-restart sessions included; tests mock it.
- Watchdog state: `cmd_watchdog(root, alive=None)` flags a stall; `stalled(job)` reads both shapes (legacy needs-human reason `STALLED` = `stalled in `, new `STALL` = `stalled: ` with board `stalled` true); `RESUMABLE` lists the reason prefixes whose card offers Resume; `resume_first(jobs)` counts the paused and stalled jobs (no longer holding new claims since job 751; `cmd_ready` checks their Likely files); `parked_bigboy(k, by_id, live, root)` is a running BigBoy with no live child session.
- `cmd_ask(...)`: the only way a job becomes needs-human.
- `cmd_abort(...)` calls `abort_job(root, job, requeue, reason)`.
- `projects()`: registered repos that have a `scrum/` folder; `SCRUM_REGISTRY` overrides the registry path.
- Job-folder readers to reuse, never re-parse: `md_section(text, heading)`, `likely_files(spec_text)`, `likely_funcs(spec_text)`, `job_files(d)`, `_round_text(folder, name)`; `.claude/` routing is `is_claude_path(path)` and `claude_split(root, job)`.
- A child's files: `child_files(jobs_dir, job_id)` reads spec.md, else feature.md, through `text_files`; with no Likely files section it falls back to `prose_paths`, `bare_name_paths` and `strip_line_ref` (`a.py:12` becomes `a.py`).
- jev.log rows are tab-separated: time, step, question, raw JSON, decision, seconds. `_jev_model(folder)` reads the last `model` row, else `spec-model`; `cmd_spec_models(root, ids)` picks each run-all child's spec-writer model (tests: `SpecModelsTest`).
- Digest reports: `cmd_digest_start` claims the jobs, then writes `digests/<NNN>/<name>.md` with `write_timing` (one `_timing_row` per job), `write_escapes`, `write_history`, `write_pulse`, `write_processes`, `write_waste`, `write_tokens` and `write_drift` (drift.md, and one `Plan drift audit:` backlog item when the last 100 claimed jobs' diverged share is at least 10% and double the 100 before; tests: `PlanDriftTest`).
- `write_tokens` prices `transcript_tokens` rows with `row_cost` and flags jobs with `_token_reasons`, `_two_sessions` and `_two_agents` (tests: `TranscriptTokensTest`).

## serve.py (`skills/trevskills-scrum/serve.py`)
- `Handler.route(project, root, rest, body)`: the dashboard POST API (`/attachments`, `/manual-checks`, `/backlog`, job actions). When you add or remove a job action, check which branch an unmatched action reaches.
- `resume_refusal(project, root, job, manual=False)`: None or a `Refusal` (a str; `.blocker` set when a sibling blocks). It wraps the simple scrum (legacy lilguy) check, `board.machine_ok` and `board.resume_blocker`.
- Trevor's click carries `manual=True` through every launch hop: `resume_job`, `start_ready`, `spawn`, and a queued launch, which keeps it as `play_queued_manual` for `play_queue_tick`. A hop that drops it makes his click wait on the CPU gate. Grep every caller of the hop you change for `manual=`.
- `take_room()` spends one session of the watchdog tick's resume budget (`RESUME_ROOM`, None outside a tick); `spawn`'s own gate (`ram_room(floor=0)`, `MAX_LAUNCH_CPU_LOAD_PCT`) limits every launch.
- `spawn` returns None when it queued or parked the launch instead of starting a session; count a launch, spend a try or reset an idle timer only on a non-None `spawn` return, never on a caller's own True/False.
- `rework_job(project, root, job_id, feedback)`, `abort_job(project, root, job_id, requeue, cascade=False)`, `auto_resume(project, root, jobs)`.
- `running(project, job_id)` only sees sessions serve.py started (its `RUNS` table); a liveness test also checks `board.session_alive_fn()`, as `parked_tree` does.
- `board_busy(project, root, jobs, by_id, alive)`: work in flight for auto-continue; it skips `finished_bigboy`, `parked_parent` and `parked_tree` parents.

## mcp_bridge.py (`skills/trevskills-scrum/mcp_bridge.py`)
- The phone connector: an MCP server that calls serve.py's JSON API.
- `TOOLS`: action name -> (handler `t_<...>`, description, params, required, `RO` or `RW`). A new action is one entry here.
- `TOOL_GROUPS` (`read`, `act`, `decide`) are the only tools listed to a chat. `group_of(action)` picks one: `decide` for `DECIDE_ACTIONS`, `read` for `RO`, else `act`.
- `tool_list()` builds the three grouped tools from `TOOLS`; a param named `action` is public as `job_action`.
- `call_tool(name, args)` takes a group name plus `action`, or a bare action name; a `ToolError` becomes an `isError` result.
- `rpc(msg)` answers one JSON-RPC message (`initialize` with the chat's `instructions`, `ping`, `tools/list`, `scrum/inflight`, `tools/call`).
- `Handler` is the HTTP side (secret and origin check in `gate`, POST body to `rpc`); `make_server(port, secret)` builds it.
- `PHONE_RULES` is `phone-chat-rules.md` beside the file, served by `map_note` as the `scrum_map` note "phone rules" (names in `PHONE_RULES_NOTES`).
- Tests: `tests/test_mcp_bridge.py` imports `mcp_bridge`. `BridgeTest` runs `make_server` (so `Handler`) against `FakeDashboard` and sends messages with `post`; `by_action(tools)` splits the grouped `tools/list` back into actions. `tool_list`, `call_tool`, `rpc` and `TOOLS` are also used directly. `PHONE_RULES` is tested through the "phone rules" note (`grep -n 'phone rules'`), not by name; `TOOL_GROUPS` and `group_of` are not referenced by name, so their behaviour shows in the `tools/list` tests.

## Tests
- `tests/test_board.py` covers board.py; `tests/test_serve.py` covers serve.py (`AutoResumeTest` covers `auto_resume`).
- Find a function's tests with `grep -n '<name>' tests/*.py`.
- A new serve.py watchdog pass (a `*_tick` def, or a function `watchdog_tick` calls) needs a `(name, (funcs,), (scrum files,))` entry in board.py `PROCESSES`, or `ProcessCoverageTest` in `tests/test_processes.py` fails; each new entry also raises that file's three section-count pins by one (`text.count("\n## ")` and both `Runs: none logged since the last digest` counts).

## dashboard.html (`skills/trevskills-scrum/dashboard.html`)
- One static file served by serve.py. Locate code by grepping element ids, CSS classes or function names, never line numbers.
- A new per-job field on a card: serve.py `board_with_activity` adds it (per-project data goes through `/api/projects`), dashboard.html `card`, `statusLine` or `tag` renders it, and a node-evaluated `tests/test_dashboard_<topic>.py` pins the render.
- The UI rules in `/Users/trevorhecht/Developer/repos/.claude/rules/ui-behaviour.md` apply to it.
- When a new per-job field also goes into serve.py `job_states` (the GET `/api/p/<project>/job-states` poll), add its key to `JobStatesTest`'s whole-dict pins `A`, `B`, `C` and `E` in `tests/test_serve.py` in the same job (job 1406 did not and left main red until job 1409).

