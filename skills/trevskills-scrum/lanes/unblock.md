# Unblock

Runs when a `B ask` run with `--kind` prints `{"unblock": true, "n": N}`. board.py decided the stop is eligible: the kind is one of `round-limit`, `check-fail`, `ci-fail`, `conflict`, `blocked` or `render`, the job has had fewer than 2 unblocks, and this kind was never unblocked on it before. The job was **not** parked: it keeps its stage and reason. Any other `--kind` call printed `{"unblock": false}` and parked as usual. `KIND` is the `--kind` value, `QUESTION` the question text, `N` the printed `n`; keep the original options too.

1. **Diagnose.** Spawn `scrum-unblocker` (see **Routing**) and wait for it. Prompt:
   ```
   JOB_DIR=$F/jobs/$ID
   WORKTREE=$WT
   BASE=$BASE
   PROJECT=$F/project.md
   KIND=<KIND>
   N=<N>
   QUESTION=<QUESTION>
   Diagnose this stop. Write only JOB_DIR/unblock-N.md.
   ```
   Then run `B unblock-log $ID`. It logs the verdict to questions.log and prints `{"verdict","blocker","kind","n"}`.
2. Act on `verdict`:
   - **REWORK:** run `B set $ID stage=build reason=`, resume the builder (see **Resuming the builder**) with `Read JOB_DIR/unblock-N.md and follow Instructions.` (N written out), then go to **Check gate**, the reviews and **Approve** as for any round. The new round counts toward the round limit, and REWORK never raises `limit`.
   - **RESPEC:** run `B set $ID stage=spec reason=`, spawn `scrum-spec-writer` (see **Routing**) with the **New job** step 3 prompt, `WORKTREE=$WT`, and the last line `Revise spec.md from the Instructions in JOB_DIR/unblock-N.md.` (N written out). Then run `B set $ID stage=build`, resume the builder with `spec.md was revised from JOB_DIR/unblock-N.md: rebuild against it, commit, update build.md.`, then go to **Check gate**. The round limit is not raised here either.
   - **ESCALATE because the stop was machine load** (the failure was an overloaded machine, not the code): run `B ask $ID 'waiting on a quiet machine: <what failed>' --a "Carry on=resume $ID" --b "Remove this job=abort $ID --cascade" --title CHECKS_FAILING --recommend a 'the machine was overloaded, not the code'` with no `--kind`, so board.py stalls the job in its stage until load drops, then stop. Never for an E2E run `B e2e-budget` calls `over_budget` true with `failed` 0 and `passed` at least 1: that is the over-budget case of `lanes/newjob.md` (record its line, no ask), whatever the load.
   - **ESCALATE on an E2E queue wait** (the first `## For Trevor` line starts `Retry once the browser-test queue has drained=`): run `B ask $ID 'waiting on the E2E queue' --a "Carry on=resume $ID" --b "Remove this job=abort $ID --cascade" --title CHECKS_FAILING --recommend a 'the browser tests only waited for the shared test slot'` with no `--kind`, so board.py stalls the job in check and the watchdog resumes it, then stop.
   - **ESCALATE on a CI billing refusal** (the first `## For Trevor` line starts `Try again=`): resume the job at Merge once, as for Try again in **Merge** step 1's CI loop, and note "CI refused: GitHub billing" in the final report; do not park.
   - **ESCALATE or INVALID:** re-run the original `B ask` with the same question, the same `--kind` and the same `--title`. The kind is now a repeat, so it prints `{"unblock": false}` and parks. For ESCALATE, use the `## For Trevor` lines of `unblock-N.md` as its options (`--a` the first line, `--b` the second, `--c` a third), each single-quoted with every `'` in it removed (first rewrite any label that misses the **Issue** bar in `lanes/stops.md` to say in plain words what the button does, keeping its command), and pass `--recommend <key> '<why>'` with the key you pick among the For Trevor options. For INVALID, or when `B ask` rejects a For Trevor option (non-zero exit), run it once more with the same question, options, `--title` and --recommend as the original ask. Then run the side steps below, report and stop.
3. **Loop guard.** board.py owns it: at most 2 unblocks per job over its whole life, one per kind, never reset by a rework or resume. A stop of the same kind after a REWORK or RESPEC therefore parks at once.

**Side steps.** While the job is unblocked rather than parked, skip the needs-human side steps: **BigBoy lane** step 6 for a child, the **Roadmap lane** stop rule, and the **Cloud lane** needs-human report. They run only when a `B ask` actually parks the job (`{"unblock": false}`, or an ask without `--kind`).

## Stuck stops

`/trevskills-scrum unblock <id> <N>` runs here. serve.py `stuck_tick` starts it headless after `B stuck-start <id>` printed `{"unblock": true, "n": N}` for a needs-human stop that auto-answer will not or cannot answer (a title outside Trevor's conversation and approval titles). Unlike the kinds above, the job **is** parked: it stays needs-human with `stuck` set, in the dashboard's needs-human column, marked Stuck: Claude clears, until this run moves it. Trevor is never asked, and the side steps above already ran when it parked. serve.py starts no stuck pass for a task (Lilguy lane) job: its stop stays open for Trevor's answer.

1. Load the job like `approve` (`WT`, `BASE`, `DEFAULT`, `N` from the board). `QUESTION` is its board `question`.
2. Run step 1 above with `KIND=stuck` and `N=<N>`, then `B unblock-log $ID`.
3. Act on `verdict`:
   - **REWORK:** and **RESPEC:** as in step 2 above; their `B set $ID stage=... reason=` clears `stuck` with the rest of the park fields.
   - **ESCALATE to join the branch** (the first `## For Trevor` line is `Join the branch and merge=approve <id>`): run `B set $ID stage=merging reason=` and run **Merge** from step 1, with no `B stuck-escalate`, no `B ask` and no `human-approval.md`; when that `B set` refuses (no review or approval file), run `B stuck-escalate $ID` and stop.
   - **ESCALATE or INVALID:** (every other ESCALATE, machine load and queue waits included) run `B stuck-escalate $ID` and stop, with no `B ask`: the job keeps its open question in the needs-human column, marked Stuck, and one `--top` backlog item names the stop to fix at its source.
