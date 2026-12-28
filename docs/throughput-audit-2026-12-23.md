# Throughput audit, 2026-12-23: where the hours went

Trevor, by voice, 2026-12-22, 8 pm: "we've only used 7% and our usage resets at 11 a.m. How can we set our tracking so
that we really utilize all our tokens by then?" and "is there any more we can improve on for our Scrum and maybe start
firing off some of those big Fable tasks."

This file records what the logs showed and the fixes that follow from it, so each follow-up job has a tracked file to
cite. Job 3129 built the tracking only: a pace line under each Claude account's bar on the dashboard ("needs 94% by
now · 9 h left") and the same two numbers (`pace_pct`, `hours_left`) in the phone connector's `status` reply, both from
`board.elapsed_pct`. No limit was raised and nothing was spent: no launch gate, Mac limit, cool-down or safety guard
changed, and no credit was bought or used.

## Findings

Read 2026-12-23 at 1:30 am, over the last 72 hours on the main Mac.

1. **The week is being lost.** owa read 18% used with 9.5 hours left (reset Wed 11:00 am); 94% of its week had passed.
   It rose about 2.25 points an hour since 5:30 pm, so about 40% at the reset. main read 100%.
2. **The Mac is the limit.** Since 5:30 pm Dec 22 (8.0 hours) the CPU load was over 300% for 5.1 hours and over 500%
   for 2.4, with 5 sessions on average. The CPU gates held claims 3.5 hours (`cpu_load`) and 2.4 hours (`cpu_busy`).
3. **An account had room for 54.8 of the 72 hours** (17.1 hours had none, by plan). In those hours the main Mac ran 4.4
   sessions on average of a ceiling of 14, and for 19.2 hours it ran 3 or fewer while work waited.
4. **What held claims while an account had room** (hours a gate showed on at least one project; they overlap, so they
   are not a sum of lost hours): `claim_off` 19.6, memory warn 17.3, swap 15.6, a queued launch 15.4, `cpu_load` 14.2,
   `finish_first` 8.2, `ram_room` 6.9, `cpu_busy` 6.7, `heavy_cap` 6.0, `sweep_turn` 6.0.
5. **"Finishing work in flight first" held every project 9.5 hours** in 87 episodes. On Dec 22 it was on from 7:46 pm
   to 8:26 pm at a CPU load as low as 111% with 4 to 6 sessions, while 29 to 42 items waited. One job waiting on a
   queue or waiting to resume stops new claims in all 12 projects, light ones included. The split of the 9.5 hours
   between queue waits and resume waits was not measured.
6. **Light work waits behind heavy work.** `heavy_cap` holds a heavy job's whole start, its spec stage included
   (messageManager 429 at 1:29 am: `heavy_cap(2/2)`), though writing a spec uses little CPU. The CPU gates make no
   difference between a spec or review session and a test run.
7. **Starts come in bursts.** At 6:43 pm Dec 22 the Mac ran 13 sessions; the load went to 816% and the CPU gates stayed
   shut for most of the next hour.
8. **Local test runs.** 2,033 check runs took 49.7 hours and waited 81.8 hours for a check slot; 108 E2E runs took 11.1
   hours. 13 runs took over 15 minutes, all but one at a 5-minute load of 25 to 68 on 8 cores (the longest: 34 minutes,
   billmeez 1156 E2E).
9. **The watchdog itself.** `shop_tick` logged 188 slow passes, 4.8 hours in all; `idle_claim` 193, 2.1 hours.
10. **The shop Mac** found its own limit at 1 job ("CPU load 245% (over 200%)"), with a file maximum of 6. Its own load
    history was not read; this is `shop-limit.json` at 1:29 am only.
11. **Tracking gap.** `pulse.log` `u7d` read 100 (main) all evening while the work ran on owa, so the log cannot show
    the burn rate of the account being spent.

## Fixes, best first

Each is its own backlog item; none is built by job 3129. The first three matter most before a reset (the next was Wed
Dec 23, 11:00 am for owa) and apply to every later reset too. The cause of the `claim_off` and memory holds is not
known yet, so fixes 6 and 7 are debug jobs, not fixes.

1. **A stalled job never holds other projects** (before 11 am Wed, 1 of 3; finding 5). In `board.py` `finish_first`, a
   job waiting to resume (the `resume_waits` clause) or waiting on the Check, E2E or Build queue holds automatic claims
   only in its own project once it has held for 10 minutes, as `WAIT_CLAIM_SECS` already frees a hand start, and never
   holds a light claim (`light_job`). In `serve.py` `auto_resume`, a job whose session exited is relaunched on the next
   watchdog tick the machine gate allows, ahead of new claims.
2. **Spec ahead of the heavy cap** (before 11 am Wed, 2 of 3; finding 6). In `board.py` `spawn` and `heavy_cap_reason`
   and `serve.py` `spawn`, a heavy job held only by `heavy_cap` may run its spec stage, then waits for a heavy slot
   before its build; a job in spec does not count toward `HEAVY_PER_MAC`. RAM, swap, memory pressure, disk and the
   session ceiling still hold it.
3. **Behind pace, token-heavy low-CPU work goes first** (before 11 am Wed, 3 of 3; findings 1, 2 and 6). When the
   account being spent (`board.primary_account`) is `PACE_LEAD_PCT` points or more behind `board.elapsed_pct` on its
   weekly window, `serve.py` `held_order`, `cpu_first` and `idle_claim` start light work first (audits, specs, reviews,
   writing; Fable where feature.md says Complex: yes) and `board.py` `machine_ok` lets those sessions past the
   `cpu_load` and `cpu_busy` gates only. Heavy builds and tests keep every limit, no limit number changes, and free
   RAM, swap, memory pressure, disk and the session ceiling hold everything as now. Only open backlog items and waiting
   jobs, never made-up work.
4. **Log the burn rate of the account being spent** (finding 11). `serve.py` `pulse_tick` writes each account's weekly
   percent and `board.elapsed_pct` to `pulse.log`, and the dashboard pace line adds "on track for N% at reset" from the
   last 3 hours of readings.
5. **Name the step that saturates the Mac** (finding 8). `buildlock.py` logs each heavy step's own CPU seconds beside
   wait and run, and `board.py` `write_waste` lists the 5 steps with the most CPU seconds per digest.
6. **Debug: why memory warn and swap still hold** (finding 4). They held claims 17.3 and 15.6 hours while an account
   had room, 7.3 hours of the swap hold with 3 or fewer sessions live and work waiting. Find why `board.py`
   `machine_ok` still holds then, given `IDLE_HOLD_SECS` and `WARN_SESSIONS`.
7. **Debug: which launches keep claims off** (finding 4). `claim_off` showed on a project 19.6 hours while an account
   had room, 7.6 hours of it with 3 or fewer sessions live and work waiting. Find which launches keep claims off in
   `serve.py` (`claim_cause`, `claim_off_overheld`) and whether a held launch that cannot start is one of them.

Already covered by other jobs, so not listed again: Now tasks skipping the CPU gates (job 3164), the adaptive session
limit that covers the 13-session burst of finding 7 (job 3138), slow `shop_tick` passes (job 3121), slow `note_held`
(job 3148), the shop Mac's limit and quick slot (jobs 3106, 3137, 3167) and using a held free weekly reset (job 3115).

## How it was measured

- Span: the 72 hours before 2026-12-23 1:30 am, main Mac only.
- Four log files in `~/.claude/trevskills-scrum/`: `pulse.log` (sessions, CPU load, the gates on each project and
  `u7d`), `heavy-steps.log` (each check and E2E run's wait and run time), `processes.log` (the watchdog's slow passes)
  and `shop-limit.json` (the shop Mac's own limit). Each account's weekly percent and reset came from its `usage.json`
  (`~/.claude/usage.json` for main, `~/.claude-owa/usage.json` for owa).
- A gate's hours count the samples where it showed on at least one project. Gates overlap, so the hours of finding 4
  do not add up to lost time.
- "Percent needed by now" is the share of the 7-day window already gone, the number the existing pace hold compares
  against. After a free reset in the middle of a week it still counts the whole week, so owa read 94% needed at 18%
  used.

## Cause of finding 4 (job 3176, read from the code on 2026-12-28)

The logs were not read again. Which of the paths below produced the 19.6 hours of `claim_off` is unconfirmed.

### Memory warn and swap

Both holds follow the written rules in `board.py`; job 3176 changed neither.

- The condition that held is in `machine_ok`: `if not idle_hold_release(held): if held: return held`.
- `IDLE_HOLD_SECS` did not release them because `idle_hold_release` returns False and deletes its timer whenever
  `live_sessions() > 0`. It only ever releases with no session live.
- `WARN_SESSIONS` did not release the swap hold because only `vm_pressure_reason` reads it, for kernel level 2 with free
  RAM at `SWAP_FREE_RAM_PCT` or more and swap flat (`swap_grew`). It never applies to the swap reason.
- For the warn hold, `machine_ok` passes `new=1`, so a new claim or resume gets past a warn only with at most 2 sessions
  already live, not 3.
- The swap hold is `swap_pressing`: swap over `MAX_SWAP_PCT` and either free RAM under `SWAP_FREE_RAM_PCT` or swap
  growing.

### Which launches call `claim_cause`, and whether a held launch that cannot start reaches it

All are in `serve.py`.

- `hand_queue_pass`: a launch that `waits` is age-limited (`WAIT_CLAIM_SECS`) and `capped` is excluded. A `stop` has no
  age limit (spent budget or solo run), left as is.
- `parked_resume_tick`: yes before job 3176, since a resume that came back queued still claimed. Now limited by
  `queued_holds_claims`.
- `play_queue_tick`, queued launch: `waits` is age-limited and `capped` excluded; `stop` has no age limit.
- `play_queue_tick`, unqueued click: with no room it claims again on every tick while the budget stays spent, with no age
  limit, since nothing writes `queued_launch`. A spawn that queues claims for that tick, then takes the queued path above.
- `play_queue_tick`, real start: not a held launch.
- `claim_picked` (two calls): only when `spawn` started. No.
- `auto_resume_pass` (two calls): yes before job 3176, for a limit-held or limit-hit job refused by a sibling's files
  (`resume_held` and the last branch) and for a queued resume of any age. Now limited by `holds_claims` and
  `queued_holds_claims`.
- `main_ff_tick`: only after `resume_refusal` and `take_room` pass, once per `updatedAt`. A queued result claims for one
  tick.
- `auto_play`: only after the refusal check passes, on a paused job. A queued result claims for one tick.

A resume still keeps claims off when it waits for the tick's budget (which another job's solo run also spends), a machine
or usage refusal or the network, or when `resume_refusal` says "this job runs alone": the job itself is parallel=no or has
no readable Likely files, and waits for its busy siblings.
