# "Waiting on you" holds only a conversation, an artifact or a video approval
UI surface: yes
Hard stops: none
Human setup: none
Lane: standard
Complex: yes

## Problem
Every needs-human job lands in the "Waiting on you" column (dashboard stage `needs-human`), including stops Trevor has nothing to decide on: billmeez 837 sat there after 2 auto picks on a DATABASE_CHANGE stop, and a small tweak or dirty main asked him to confirm. `auto_answer_tick` (serve.py) gives up on a stop when `auto_answer_blocked` is true, when it has no recommend, or when the recommended verb is not in `AUTO_ANSWER_VERBS`; nothing then picks the stop up, because the scrum-unblocker (`lanes/unblock.md`, board.py `UNBLOCK_KINDS`) only runs for an ask made inside an orchestrator session.

## Scope
In:
- A job counts as Trevor's ("Waiting on you") only when it is needs-human and either its `stopTitle` is in serve.py `AUTO_ANSWER_HUMAN_TITLES` (this set already holds EDIT_APPROVE and VIDEO_REVIEW), or it is exempt (see Assumptions: edit lane, `Digest <id>` DIGEST proposal, a stop auto-answer has not yet swept, a stall, a queued play).
- Any other needs-human stop auto-answer will not or cannot answer gets one headless scrum-unblocker pass: new unblock kind `stuck` appended to board.py `UNBLOCK_KINDS`; new board.py subcommands `stuck-start <id>` and `stuck-escalate <id>` (docstrings and the header usage block updated); new serve.py `stuck_tick(project, root, jobs, now=None)` called by `watchdog_tick`, which for each eligible job runs `stuck-start` and, on `{"unblock": true, "n": N}`, starts one headless session through `spawn(project, root, id, "unblock", "/trevskills-scrum unblock <id> <N>")`; a new `lanes/unblock.md` section "Stuck stops" describes that run (same `scrum-unblocker` prompt with `KIND=stuck`, REWORK and RESPEC as today, ESCALATE or INVALID call `B stuck-escalate $ID`), and SKILL.md gets the `unblock <id> <N>` command pointer.
- Job field `stuck` (true while the pass runs or after it failed, and what the dashboard reads): the dashboard column for such a job is a new column `stuck`, shown apart from "Waiting on you" with the heading text "Stuck: Claude clears". It is never the needs-human column and never counted in it, nor in any "waiting on you" notice (`needsYou`, `waitingOn`, `waitingNote`).
- `stuck-escalate`: sets `stuck` (stays set), keeps the job needs-human and adds one `--top` backlog item through `cmd_backlog_add(..., top=True, unless_open=<"stuck stop <STOP_TITLE> job <id>">)` of the shape `Fix at its source: stop <STOP_TITLE> on job <id> parked as stuck (<question first 120 chars>); name the repo files it changes` (lilguy or fast), so a rerun adds no second item.
- A job leaving needs-human (answer, rework, abort, `set stage=`) clears `stuck`.
- Existing tests whose expectation this flips: grep `tests/test_serve.py` for `auto_answer_tick`/`AutoAnswer`, and `tests/test_board.py` for `UNBLOCK_KINDS`/`cmd_ask` kind cases, and `tests/test_contracts.py` `test_unblock_lane_covers_verdicts`; the builder runs those modules and fixes only expectations the change flips.
Out:
- The chat skill trevskills-handle-needs-human (home repo) clearing the Stuck column. Follow-up: Add the `stuck` state to trevskills-handle-needs-human in the home repo (list jobs with `stuck`, answer or abort them, never ask Trevor).
- The three source fixes (small tweak 2756, dirty main 2758, dev drift owner 2760): their own jobs.
- Any change to edit-lane approval paths.

## Acceptance criteria
1. A needs-human DATABASE_CHANGE stop whose last 2 `by: auto-answer` picks followed that stop (`auto_answer_blocked` true) is eligible: `stuck_tick` runs `stuck-start`, the job gets `stuck` true, `unblocks`/`unblockKinds` gain `stuck`, one `spawn(... "unblock" ...)` is called, and no second pass starts on the next tick. A needs-human stop with no recommend, or with a recommended verb outside `AUTO_ANSWER_VERBS`, is eligible the same way. (verify: new `StuckTickTest` in tests/test_serve.py, spawn mocked)
2. A SPEC_QUESTION stop and an EDIT_APPROVE stop (and any other title in `AUTO_ANSWER_HUMAN_TITLES`), an edit-lane job at any stop, a `Digest <id>` DIGEST proposal, a stalled job, a `play_queued` or `queued_launch` job, and a job with a running session get no `stuck-start`, no `stuck` field and no spawn. A non-human-title stop that is still an `auto_answer_candidate` and not `auto_answer_blocked` is left alone until the auto-answer sweep has offered it and left it open. (verify: `StuckTickTest` cases `test_human_titles_skipped`, `test_edit_lane_skipped`, `test_candidate_waits_for_sweep`)
3. `stuck-start` refuses a job that is not needs-human, already has `unblocks` at `UNBLOCK_MAX`, or already lists `stuck` in `unblockKinds`; it then prints `{"unblock": false}` and escalates at once (as `stuck-escalate` does, no session). (verify: new `StuckStartTest` in tests/test_board.py)
4. An unblocker ESCALATE or INVALID on a `stuck` stop calls `stuck-escalate`: the job stays needs-human with `stuck` set, shows in the Stuck column, and exactly one `--top` backlog item naming the stop title and job id exists; running `stuck-escalate` a second time adds no second item. REWORK and RESPEC (lanes/unblock.md steps) clear `stuck` with the rest of the park fields. (verify: `StuckEscalateTest` in tests/test_board.py, backlog count asserted 1 after two runs; `test_unblock_lane_covers_stuck` in tests/test_contracts.py pins the lane text)
5. Answering, reworking, aborting or `set stage=` on a stuck job clears `stuck`; an edit-lane job is never given `stuck` by any path. (verify: `StuckClearTest` in tests/test_board.py)
6. The dashboard: `colOf` returns `stuck` for a job with `stuck` true, so the needs-human column count, the phone column picker and the mobile default pick ignore it; the new column heading reads "Stuck: Claude clears" and its cards show no answer buttons; a stuck job is not `needsYou`. SPEC_QUESTION and EDIT_APPROVE cards stay in the needs-human column. `board_with_activity` and `job_states` carry the `stuck` key, and `JobStatesTest` whole-dict pins `A`, `B`, `C`, `E` gain it. (verify: new node-evaluated tests/test_dashboard_stuck.py; `JobStatesTest` in tests/test_serve.py)
7. UI check: with a stuck job and a SPEC_QUESTION job on the board, the Stuck column appears apart from Waiting on you, the Waiting on you count excludes the stuck job, and it reads at 360 px and desktop widths without overlap. (verify: rendered by reviewers — the Stuck: Claude clears column beside a Waiting on you column of 1 card, count in each heading matches its cards)
8. `PROCESSES` in board.py gains a `("Stuck stops", ("stuck_tick",), ())` entry, and the file's section-count pins rise by one. (verify: `ProcessCoverageTest` in tests/test_processes.py)

## Likely files
- `skills/trevskills-scrum/serve.py` (functions: stuck_tick, stuck_eligible, watchdog_tick, board_with_activity, job_states, answer_job)
- `skills/trevskills-scrum/board.py` (functions: UNBLOCK_KINDS, cmd_stuck_start, cmd_stuck_escalate, cmd_answer, cmd_set, cmd_abort, PROCESSES, main)
- `skills/trevskills-scrum/dashboard.html`
- `skills/trevskills-scrum/lanes/unblock.md`
- `skills/trevskills-scrum/SKILL.md`
- `tests/test_serve.py`
- `tests/test_board.py`
- `tests/test_contracts.py`
- `tests/test_processes.py`
- `tests/test_dashboard_stuck.py`

## Assumptions
- Size: about 10 files, 340 lines (about 150 code, 190 tests).
- State name: the `stuck` field and column `stuck`, heading "Stuck: Claude clears". Trigger: `stuck_tick` runs in the watchdog tick, after `auto_answer_bg`, for jobs auto-answer has already had its sweep on.
- Auto-answer's Jev gate saying no (money, pricing or words) counts as "will not answer": the stop is swept, stays open, and then goes to the stuck pass like any other. Trevor's Done-when says only listed titles wait on him.
- Not unverified-claims: serve.py `spawn` runs any action string; GATED covers only start, resume, approve, rework, so `unblock` is not RAM-gated by the action list (check `spawn` and `LIVE_IDLE` behaviour in the build).
- Scrum map: none needed.
- Pass exemptions beyond Trevor's list are listed under Diverged.

## Diverged
- Done-when: "Waiting on you" count equals needs-human jobs whose title is in Want 1 → the count also holds edit-lane stops, `Digest <id>` DIGEST proposals and stops auto-answer has not yet swept (at most one 5-minute sweep) — Want 4 keeps edit jobs on their own approval path, a digest proposal is a real conversation, and a swept-first order avoids unblocking a stop auto-answer would answer.
