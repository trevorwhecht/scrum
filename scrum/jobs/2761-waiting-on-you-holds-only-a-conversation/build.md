STATUS: READY

## Summary
A needs-human stop that auto-answer will not or cannot answer no longer lands on Trevor. serve.py `stuck_tick` (called by `watchdog_tick` after `auto_answer_bg`) gives each eligible stop one headless scrum-unblocker pass. It runs `board.cmd_stuck_start` and, on `{"unblock": true, "n": N}`, calls `spawn(project, root, id, "unblock", "/trevskills-scrum unblock <id> <N>")`.

board.py changes:
- new unblock kind `stuck` in `UNBLOCK_KINDS`;
- new `stuck-start` and `stuck-escalate` subcommands, with usage block lines;
- job field `stuck`. `locked_board` clears it whenever a job leaves needs-human (answer command, rework, respec, abort, `set stage=`). `cmd_answer` and a new `park` (re-ask) also clear it.

`stuck-escalate` keeps the job needs-human with `stuck` set. It adds one `--top` backlog item to trevskills-scrum, `Fix at its source: stop <TITLE> on job <id> parked as stuck (<question 120 chars>); name the repo files it changes`, and a rerun adds no second item.

dashboard.html:
- `colOf` gives `stuck`, and the new column's heading reads "Stuck: Claude clears";
- `needsYou`, `waitingOn` and `waitingNote` leave stuck jobs out, and so do the needs-human count, the phone picker and the default pick;
- a stuck card is not red, and its stop box shows the question with no answer buttons.

serve.py `job_states` gains a `stuck` key, and `board_with_activity` passes it through. `stuck_idle_facts` (the idle "items wait on you" text) leaves stuck jobs out.

Docs and processes:
- `lanes/unblock.md` gains `## Stuck stops`;
- SKILL.md's Unblock pointer names `unblock <id> <N>`, and `lanes/commands.md` gets a bullet for it;
- `PROCESSES` gains `("Stuck stops", ("stuck_tick",), ())`.

## Acceptance criteria
1. Blocked DATABASE_CHANGE / no recommend / refused verb is eligible: one stuck-start, `stuck` true, `unblocks`/`unblockKinds` gain `stuck`, one `spawn(... "unblock" ...)`, no second pass. Verified by `python3 -m unittest discover -s tests -p test_serve.py -k StuckTickTest` (`test_blocked_stop_gets_one_pass`, `test_no_recommend_or_refused_verb_is_eligible`, `test_one_start_per_tick`): PASS (12 tests OK). RED: `AttributeError: module 'serve' has no attribute 'stuck_tick'`. Watchdog wiring RED (mutation, call removed): `FAIL: test_watchdog_tick_runs_stuck_tick ... Lists differ: [] != [('reg', ...)]`. GREEN: `Ran 11 tests ... OK`, then 12 with the live-session case.
2. These get no stuck-start, no `stuck` and no spawn:
   - human titles (SPEC_QUESTION, EDIT_APPROVE, every `AUTO_ANSWER_HUMAN_TITLES` title);
   - an edit-lane job;
   - a `Digest <id>` DIGEST proposal;
   - stalled, play_queued, queued_launch, paused and running jobs;
   - an unswept candidate.

   Verified by `-k StuckTickTest` (`test_human_titles_skipped`, `test_edit_lane_skipped`, `test_candidate_waits_for_sweep`, `test_stalled_queued_paused_and_running_skipped`, `test_parent_and_ops_jobs_skipped`, `test_live_session_skipped`, `test_build_check_stop_waits_for_its_retry`): PASS. RED: AttributeError as above. The parent/ops RED was `Expected 'mock' to not have been called. Called 1 times.` and the live-session RED was `FAIL: test_live_session_skipped`.
3. `stuck-start` refuses a job not at needs-human, at `UNBLOCK_MAX`, or with `stuck` already in `unblockKinds`. It prints `{"unblock": false}` and escalates at once. Verified by `python3 -m unittest discover -s tests -p test_board.py -k Stuck` (`StuckStartTest`): PASS. RED: `AttributeError: module 'board' has no attribute 'cmd_stuck_start'` (`FAILED (errors=16)`). GREEN: `Ran 15 tests ... OK`.
4. Escalating:
   - ESCALATE or INVALID run `stuck-escalate`; the job stays needs-human with `stuck`, and exactly one `--top` item remains after two runs;
   - REWORK and RESPEC clear `stuck`.

   Verified by `-k Stuck` in test_board.py (`StuckEscalateTest.test_escalate_twice_files_one_top_item`, `StuckClearTest.test_set_stage_clears`) and by `python3 -m unittest discover -s tests -p test_contracts.py` (`test_unblock_lane_covers_stuck`, 426 tests OK): PASS. The contract RED was `ERROR: test_unblock_lane_covers_stuck ... ValueError: substring not found`. A later RED was `AssertionError: '`unblock <id> <N>` runs its **Stuck stops**' not found`.
5. Answer, rework, abort and `set stage=` clear `stuck`, and an edit-lane job never gets it. Verified by `-k StuckClear` (test_board.py): PASS. RED (mutation) on each clear site:
   - `locked_board` pop removed: 4 failures (`test_abort_clears`, `test_rework_clears`, `test_set_stage_clears` x2);
   - `park` pop removed: `FAIL: test_new_ask_clears`;
   - `cmd_answer` pop removed: `FAIL: test_answer_clears`.
6. Dashboard:
   - `colOf` gives `stuck`, the needs-human count, phone picker and default pick ignore it, and the heading reads "Stuck: Claude clears";
   - no answer buttons, and not `needsYou`;
   - SPEC_QUESTION and EDIT_APPROVE stay in needs-human;
   - `job_states` and `board_with_activity` carry `stuck`, and the `JobStatesTest` pins A, B, C and E gain it.

   Verified by `python3 -m unittest discover -s tests -p test_dashboard_stuck.py` (5 OK) and `-k JobStatesTest -k StuckTickTest` (16 OK): PASS.
   - dashboard RED: `FAIL: test_col_of ... ['needs-human', 'needs-human', 'needs-human'] != ['stuck', ...]` plus 3 more failures;
   - JobStatesTest RED: 4 failures;
   - board_with_activity RED (mutation, `stuck` stripped in the copy): `KeyError: 'stuck'`.

   Idle notice: `StuckAlertTest.test_idle_alert_leaves_out_a_stuck_job`. RED was `3 items wait on you: Pick the logo, Dev d...`; GREEN is `Ran 52 tests OK`.
7. UI check at 360 px and desktop: rendered by reviewers. Round-0 headless render, on an isolated serve.py (port 58695) with a board holding one stuck DATABASE_CHANGE job, one SPEC_QUESTION job and one other job:
   - `render.py` at 430 and 1920 px: status ok, 0 console errors;
   - the only layout fail is the existing `button#menuBtn "Menu" 42x44`, which this diff does not touch;
   - the 1920 shot shows `NEEDS-HUMAN · 1` (the SPEC_QUESTION card, red) beside `STUCK: CLAUDE CLEARS · 1` (the stuck card, not red, status "Stuck, Claude clears it: ...").

   A 360/1440 run (a copy of render.py with WIDTHS changed) timed out on page load on this swapping Mac (swap 45%), so 360 is left to the reviewers' render.
8. `PROCESSES` gains `("Stuck stops", ("stuck_tick",), ())` and the three section-count pins go 32 to 33. Verified by `python3 -m unittest discover -s tests -p test_processes.py`: PASS (26 OK). RED: `FAIL: test_head_is_covered ... 'serve.py stuck_tick: a watchdog tick no entry runs; add it to board.PROCESSES'` (5 failures).

Focused and related runs, all OK:
- `test_serve.py` with `-k` for every class calling `watchdog_tick`, plus `JobStatesTest`, `StuckAlertTest`, `AutoResumeTest` and `ServeTest`: `Ran 972 tests in 211s OK`;
- `test_board.py -k ask -k unblock -k Unblock -k Stuck -k answer -k abort`: `Ran 155 OK`;
- every non-browser `tests/test_dashboard_*.py` module;
- `test_board_ops_lane`, `test_serve_exited_run`, `test_serve_run_outcome`, `test_serve_resume_outcome_repro`, `test_serve_watchdog_steps`, `test_serve_waste_sessions`;
- the 15 other modules that call `watchdog_tick`: `test_hand_queue`, `test_serve_login_session`, `test_serve_no_git`, `test_serve_parked_parent_repro`, `test_serve_shop_blocking`, `test_serve_owa_claim_repro`, `test_serve_self_reload`, `test_serve_sweep_repro`, `test_serve_waste_hogs`, `test_serve_shop`, `test_serve_offload`, `test_serve_stall_spent_repro`, `test_serve_waste_reruns`, `test_serve_waste_leftover`, `test_watchdog_idle_claimable_repro`.

Typecheck: none. Lint: none (project.md). `ruff check --select F` on the touched .py files: All checks passed.

Baseline guards:
- `grep -l baseline.json tests/*.py` lists only tests/test_board.py, a review-plan fixture (project.md note), and it is not a guard.
- The `grep -rlF '<changed path>' tests` hits in test_board.py, test_serve.py and test_dashboard_error_states.py are fixture or command strings (project.md note).
- Every other hit, and every `grep -rlF '"<name>").read_text' tests` hit, was run, all OK: test_install, test_dashboard_error_states, test_dashboard_edit_view, test_edit_check, test_cloud_runner, test_cloud_launch_prompt, test_waste_log, test_volume, test_terminal_background, test_digest_tokens, test_ops_kind, test_shop, test_processes, test_contracts.
- tests/test_dashboard_backlog_priority_browser.py is a browser module, left to the Check gate.
- `grep -lE 'readdirSync|globSync' tests/*.py` finds nothing.

## Rulings
- Ruling: the `unless_open` key is `stop <TITLE> on job <id> parked as stuck`, not the spec's `stuck stop <TITLE> job <id>`. board.py `cmd_backlog_add` skips only "while an open item's text contains it" (board.py `cmd_backlog_add` docstring), and the spec's item text does not contain the spec's key, so that key would never dedupe. Cost if wrong: none for dedupe; only the key's wording differs.
- Ruling: `stuck-start` on a job not at needs-human prints `{"unblock": false}` and writes nothing, with no escalation. Criterion 5 says an escalation (stuck set) belongs only on a parked job, and `stuck-escalate` refuses (SystemExit) a job not at needs-human. Cost if wrong: such a call adds no backlog item.
- Ruling: `stuck-start` and `stuck-escalate` refuse an edit-lane job with SystemExit (criterion 5, Out: edit-lane approval paths). Cost if wrong: none; stuck_tick never calls them for edit jobs.
- Ruling: `stuck_tick` starts at most one session per project per tick, and does not check the RAM or CPU gate. `unblock` is not in `GATED` (serve.py:260), and the spec says it is not RAM-gated. One per tick bounds a burst. Cost if wrong: on a loaded Mac, a stuck pass can start next to other work.
- Ruling: a spawn that returns None or raises runs `cmd_stuck_escalate`, so a job never sits `stuck` with no pass and no backlog item. Cost if wrong: a passing HardStop files a backlog item for a stop that a later pass might clear.
- Ruling (round 1, replaces the round-0 ruling that left it stranded): a pass that starts and then dies with no verdict is escalated once by `stuck_tick`. The check is needs-human, `stuck`, `stuck` in unblockKinds, no `stuckFiled`, not `running` and not seen by `session_alive_fn`. `cmd_stuck_escalate` sets `stuckFiled`, which every `stuck` clear site also clears, so a claimed item is not re-filed each tick. Cost if wrong: a pass that ps cannot see while it still runs gets its backlog item early; the pass can still REWORK or RESPEC.
- Ruling: `stuck_eligible` also skips some stops beyond the spec's list. The spec allows this under Assumptions ("Pass exemptions beyond Trevor's list are listed under Diverged"); they are rulings here because the spec left them open:
  - a needs-human job with no `options` (an API_READY or legacy reason-only park, handled by its own tick: serve.py `api_merge_tick`);
  - a Run-all/BigBoy parent (`children`) and an ops job (`board.no_pr_job`), since REWORK and RESPEC need a worktree and builder;
  - a `BUILD_CHECK_STOP` stop that auto_resume has not yet retried (serve.py `BUILD_CHECK_RETRIED`);
  - a paused job, and one whose session `board.session_alive_fn` still sees (board.spawn would raise LiveSession).

  Cost if wrong: those stops stay in Waiting on you.
- Ruling: "swept" means auto-answer.json `lastSweep` is at or after the job's `updatedAt`, no `AUTO_ANSWER_LOCK` is held (a sweep in flight), and the job is not `auto_answer_limited`. The sweep writes `lastSweep` before it asks Jev (serve.py `auto_answer_tick`). Cost if wrong: at most one 5-minute sweep of delay.
- Ruling: `park` (a new `B ask`) also clears `stuck`, because a new stop is not the one the pass gave up on. A new human-title question then shows in Waiting on you, and a non-human one gets `stuck-start`'s at-once escalation. Cost if wrong: none found.
- Ruling: the stuck backlog item goes to `add_target(root, "trevskills-scrum")`, else this board when no trevskills-scrum project is registered. It spawns no estimate, since only the CLI `backlog-add` does (board.py main `spawn_estimates`). Cost if wrong: the item shows `?` points until it is ranked.
- Ruling: agents/scrum-unblocker.md is left unchanged. Its Inputs list six KIND values; the spec names no agent edit, and the lane's prompt passes `KIND=stuck` as data. Cost if wrong: the agent may treat `stuck` as an unlisted kind and lean to ESCALATE.
- Ruling: these test edits follow from expectations the change flips:
  - tests/test_dashboard_paused_card.py and tests/test_dashboard_stop_buttons.py pin `colOf` and `asked` source text, so both pins now include `isStuck(job)`;
  - tests/test_dashboard_build_lock_wait.py's prefix picker gets `"const isStuck = "`, because `statusLine` now reads it;
  - tests/test_serve_run_outcome.py `test_refused_approve_sets_outcome_and_stays_needs_human` now patches `serve.stuck_tick` around its `watchdog_tick`. Its MERGE_CONFLICT stop has no recommend, so a real pass would start, and `board.spawn`'s `outcome=` would clear the outcome the test pins.

  No `expect` value changed.
- Ruling (round 1): `test_blocked_stop_gets_one_pass`'s second tick now passes `running={jid}`. With the round-1 fix, a tick that sees no live pass escalates, and that test pins the case where the pass is still running. No `expect` value changed.
- Ruling: I fixed two existing ruff F841 hits that the edit-check hook named in files I edited: test_serve.py `release` in `test_machine_status_never_calls_restart_blockers`, and serve.py `now` in `activity`. Both variables were unused.
- Ruling: SKILL.md stays under its 20,000-character cap (19,982, was 19,969). I trimmed "two", "then" and "actually" from the Unblock paragraph to fit the pointer.

## Diverged
- Spec Scope: the `unless_open` key `"stuck stop <STOP_TITLE> job <id>"` → I used `"stop <STOP_TITLE> on job <id> parked as stuck"`. With the spec's item shape, the spec's key is never a substring of the item, so the dedupe in criterion 4 could not work.

## Scrum map
- Scrum map: add "- **Stuck stops** (job 2761, serve.py row): `stuck_tick`, after auto-answer's sweep: a needs-human stop whose title is outside `AUTO_ANSWER_HUMAN_TITLES` and that auto-answer left open gets one headless `unblock` session (`B stuck-start`, kind `stuck`); ESCALATE/INVALID or a failed start runs `B stuck-escalate`, which parks it in the dashboard's Stuck: Claude clears column and files one `--top` trevskills-scrum backlog item (also when the pass ends with no verdict); the dashboard's Waiting on you (needs-human) column no longer counts it." under ## Always-on processes

## Commits
- 853dd65f board.py: stuck-start and stuck-escalate for stops auto-answer leaves open
- 05a30c7f serve.py stuck_tick: one headless stuck unblocker pass per stop auto-answer leaves open
- b29f1e65 dashboard: Stuck: Claude clears column, apart from Waiting on you
- 1fb84ea7 lanes/unblock.md Stuck stops, SKILL.md and commands pointers
- 058aa9f8 Keep stuck_tick out of the refused-approve outcome test's tick
- 08c1781f stuck_tick skips parent and ops jobs
- 7fede754 stuck_tick skips a job whose session is still alive
- bb880a58 Stuck pass that ends with no verdict files its backlog item once; stuck cards read Claude clearing it

Render server: serve.py on port 58695 (last pid 59008) stopped; `lsof -ti tcp:58695 -sTCP:LISTEN` printed nothing; its temp HOME, user-data-dir and fixture repo under /tmp/scrum-2761-render were removed.

## Round 1 response
- review-code finding 1 [blocking]: fixed in bb880a58. `stuck_tick` escalates a stuck job whose pass ended with no verdict, once. `cmd_stuck_escalate` sets `stuckFiled`, and `locked_board`, `park` and `cmd_answer` clear it with `stuck`.
  - Tests: `StuckTickTest.test_ended_pass_with_no_verdict_escalates_once` (one item; a second tick after the item is claimed calls no escalate) and `test_live_pass_is_left_alone` (`running` and a ps-live session each skip it); `StuckEscalateTest.test_escalate_marks_filed_and_start_does_not`; every `StuckClearTest` case now also asserts `stuckFiled` is gone.
  - RED: `ERROR: test_ended_pass_with_no_verdict_escalates_once ... KeyError: 'stuckFiled'`, and test_board.py `-k Stuck` `FAILED (errors=7)`. RED (mutation) for `test_live_pass_is_left_alone`: removing the `alive(j)` skip, and separately removing the `running` check, each gave `AssertionError: Expected 'cmd_stuck_escalate' to not have been called. Called 1 times.`
  - GREEN: `python3 -m unittest discover -s tests -p test_serve.py -k StuckTickTest` Ran 16 OK; `-p test_board.py -k Stuck` Ran 16 OK.
- review-code finding 2 [minor]: declined. The GATED bypass stays as the round-0 ruling says; at most one start per project per tick.
- review-ui finding 1 and review-ux finding 1 [blocking]: fixed in bb880a58. `activity_compute` gives a needs-human job with `stuck` the text `STUCK_TEXT` = "Claude clearing it", which wins over "PR ready". The activity cache is refreshed because stuck-start and stuck-escalate both bump `updatedAt`, which `activity_fresh` compares. `StuckTickTest.test_stuck_activity_names_claude_not_you` also pins that a SPEC_QUESTION job still reads "waiting on you". RED: `AssertionError: 'waiting on you' != 'Claude clearing it'`. GREEN as above.
- Round 1 related runs, all OK:
  - `test_serve.py -k StuckTickTest -k StuckAlertTest -k JobStatesTest -k ActivityStaleRotationTest -k BoardActivityCacheTest -k ServeTest -k Watchdog -k watchdog`: Ran 503 OK;
  - `test_board.py -k ask -k unblock -k Unblock -k Stuck -k answer -k abort`: Ran 156 OK;
  - test_serve_run_outcome, test_dashboard_stuck, test_contracts, test_processes, test_serve_watchdog_steps, test_hand_queue, test_serve_parked_parent_repro, test_serve_stall_spent_repro and test_watchdog_idle_claimable_repro: OK;
  - `ruff check --select F` on the 4 touched files: All checks passed.
