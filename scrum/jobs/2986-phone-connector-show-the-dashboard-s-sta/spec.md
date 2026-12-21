# Phone connector: scrum_status tool and Mac/worker on board and job results
UI surface: no
Hard stops: none
Human setup: none
Lane: standard
Complex: no
Size: about 2 files, 150 lines

## Problem
The Scrum phone MCP (`skills/trevskills-scrum/mcp_bridge.py`) shows a chat the jobs but not what the dashboard's top bar shows. A chat cannot tell why work is held (CPU busy over 90%, RAM, cool-down), how loaded each Mac is, how much of the 5h/7d usage is spent, or which Mac or shop worker a running job is on. `scrum_board` and `scrum_job` also omit the Mac/worker a job runs on.

## Scope
In:
- A new read-only tool `scrum_status` (`t_status(_a)`, no arguments, `readOnlyHint` like the other read tools) returning one JSON object:
  - `macs`: one entry for the main Mac (`name: "main"`) and one per shop worker in `/api/machine` `shop`. Each has `cpu_load_pct`, `free_ram_pct`, `swap_pct` (shop entries: whichever of these the entry carries; `null` when unread), `sessions` (main: `/api/machine` `sessions`; shop: count of running jobs whose worker is that alias), `cooldown` (bool) and `cooldown_eta_at` (`eta_at`). The main entry also has `cpu_busy_pct`, `max_cpu_busy_pct`, `max_cpu_load_pct` and `verdict` (the `machine_ok` refusal text, `null` when there is room).
  - `gates`: the gates holding new work now, read from the newest `pulse.log` line (top-level `gates` and `guard`) plus each project's `claimHold` from board.json. Each gate carries `held_for_min`: minutes the same gate token has been in every consecutive `pulse.log` line back from the newest (0 when only the newest line has it). Empty list when nothing holds.
  - `usage`: `u5h` and `u7d` from the newest `pulse.log` line, plus `/api/machine` `usage` accounts (name, `seven_day_pct`, `resets_at`, `stale`) and `allowance` / `hold_until` when present.
  - `running`: each job across all projects whose stage is in the board's ACTIVE set (`spec build check review approve merging deploying`) or `cloud`, and not paused, with `project`, `id`, `title`, `stage` and `mac` (see below).
  - `shop_workers_with_room`: the `workers` list of `shop-room.json` when its `at` is within 180 s, else `[]`.
- `mac` of a job = its `worker` field when set; else `"shop"` when `shop` is set (the default worker alias); else its `runsOn`/`runs_on` value (`main`, `shop`, `any`) when set; else `"main"`. The same helper adds `mac` to `brief()`, so `scrum_board` and `scrum_job` results carry it (key omitted only when the job has none of the fields and is not running).
- The file reads (`pulse.log`, `shop-room.json`) use the same locations as board.py: `SCRUM_PULSE` else `<dir of SCRUM_REGISTRY or ~/.claude/trevskills-scrum>/pulse.log`, and `shop-room.json` beside it. A missing, unreadable or malformed file yields nulls and empty lists, never a tool error. Only the last 64 KB of `pulse.log` is read.
- Register `scrum_status` in the tool table and mention it in the module docstring and the `instructions` string ("scrum_status shows why work is held and which Mac runs what").
- Tests in `tests/test_mcp_bridge.py`.
Out:
- Any write or button action; any change to `serve.py`, `board.py` or `dashboard.html`.
- Codex usage and per-ring sparkline history (not in the request).
- Follow-up: none needed.

## Acceptance criteria
1. `tools/list` includes `scrum_status` with `readOnlyHint` true and no required arguments; calling it never POSTs to the dashboard. (verify: `test_status_tool_listed_read_only` in tests/test_mcp_bridge.py)
2. With a fake `/api/machine` (main plus one shop entry `shopmac` with `cpu_load_pct`, `free_ram_pct`, `cooldown: true`, `eta_at`) and a fake board with two running jobs (one `worker: "shopmac"`, one with no worker), `scrum_status` returns `macs` with `main` and `shopmac` carrying those readings, cool-down and `sessions` counted per Mac, and `running` listing both jobs with project, id, stage and `mac` "shopmac" and "main". (verify: `test_status_macs_and_running`)
3. With a temp `SCRUM_PULSE` whose last 3 lines all have `gates: ["cpu_busy"]`, `guard: "CPU busy 92% (> 90%)"`, and a 4th-from-last line without it, `gates` names `cpu_busy` with `held_for_min` equal to the span (newest minus the oldest consecutive line's `t`) in whole minutes, `guard` text, and `usage.u5h`/`u7d` from the newest line; a board's `claimHold` text of "cooling down" or a message appears in `gates` tagged with its project. (verify: `test_status_gates_and_usage_from_pulse`)
4. With `pulse.log` and `shop-room.json` missing or holding malformed JSON, `scrum_status` still succeeds with `gates: []`, null usage readings and `shop_workers_with_room: []`; a stale `shop-room.json` (`at` older than 180 s) gives `[]`, a fresh one lists its workers. (verify: `test_status_survives_missing_files_and_stale_room`)
5. `scrum_board` and `scrum_job` results include `mac` per the rule above: `worker` wins over `shop`, over `runsOn`/`runs_on`; a stage-`backlog`-like idle job with none of the fields has no `mac` key. (verify: `test_board_and_job_carry_mac`)
6. One board failing to answer in `scrum_status` does not fail the tool: its project goes under a `not answered` list, as `scrum_waiting` does via `each_board`; a dashboard that is down is a `ToolError` with the existing message. (verify: `test_status_one_slow_board_is_named`)
7. Existing `scrum_board` and `scrum_job` tests still pass with the extra key. (verify: `test_board_hides_done_and_quotes_slash_names`, `test_waiting_lists_needs_human_with_options` in tests/test_mcp_bridge.py)

## Likely files
- `skills/trevskills-scrum/mcp_bridge.py` (new `t_status(_a)`, `mac_of(job)`, `read_pulse_tail()`, `read_shop_room()`; `brief` adds `mac`; tool table; docstring and instructions)
- `tests/test_mcp_bridge.py` (FakeDashboard gains `/api/machine`; new tests above; existing tests whose expected `brief` dicts gain `mac`)

## Assumptions
- Size: about 2 files, 150 lines. (Over the fast limit with tests, so standard.)
- The bridge reads `pulse.log` and `shop-room.json` directly and everything else over the existing dashboard HTTP API (`/api/machine`, `board.json`), keeping its "no board logic" stance; it does not import board.py.
- "How long" a gate holds is derived from consecutive `pulse.log` ticks (about one a minute); a `claimHold` text has no duration and gets none.
- board.json jobs carry `worker`, `shop`, `runsOn` and `runs_on`; the helper accepts either Runs-on key.
- Running means stage in the ACTIVE set or `cloud`, not `paused`, and no `stalled` flag.
- Shop entries in `/api/machine` have `name`, `cpu_load_pct`, `free_ram_pct`; swap may be absent, so `null` then.
- `u5h`/`u7d` come from pulse.log, which the watchdog writes from the same usage.json the header reads.
