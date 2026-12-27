# Plan drift audit, 2026-12-25

Digest 231 found 11 of jobs 3003-3163 diverged, against 3 of the 100 before. This audit sorts the `## Diverged` bullets of every done job numbered 3003 or higher that `board.json` marks `diverged` (26 jobs).

- planning gap: the request or plan was wrong, stale or missing a fact or link, so departing was right.
- stray: the request could and should have been followed, or the spec writer or builder got it wrong.

A stray ends with the backlog item that covers it, or `no rule: <why>`.

## Bullets

- 3027: label page checked as 4 x 6 with a 4 x 3.5 frame. planning gap: the request had the page size wrong.
- 3035: built only two of six parts. planning gap: the request was far past one job.
- 3050: phone-app taps written from memory, not checked on the help page. stray: the orchestrator could look the page up afterwards; a rule should have stopped it: `agents/scrum-spec-writer.md`, item #x2x5.
- 3079: two new tools became two actions on an existing tool. planning gap: the request missed that the tool list is fixed.
- 3081: manual check on both accounts not run. planning gap: it can only run after merge, by Trevor.
- 3100: orders keep garment and print lines, not one line each. planning gap: the item missed a phone rule that needs those lines.
- 3100: held-start sentence changed for the no-reason case. stray: the spec's template repeated itself; a rule should have stopped it: `agents/scrum-spec-writer.md` Self-review, item #nbfw.
- 3106: quick slot reserved without sending task jobs to the shop Mac. planning gap: the request missed that the shop takes none yet.
- 3106: word match for main-only applies only to tagged jobs. stray: the spec did not check how dispatch treats untagged jobs; a rule should have stopped it: `agents/scrum-spec-writer.md` Check concrete details, item #z9ko.
- 3110: doc says `/new?q=` is claimed by the app. stray: the spec misread the app's association file; no rule: a one-off reading of Apple's match order, already measured live and caught in review.
- 3111: no Sonos favorites added, message points to Spotify. planning gap: the system has none.
- 3111: live playback check not run. planning gap: it waits on an app only Trevor can create.
- 3115: verify step for a used reset made stricter. planning gap: the request's check would pass a failed use.
- 3123: one short report file committed despite "no repo file". planning gap: a fast job with no diff cannot open a PR.
- 3130: draft id names the draft, not a job. planning gap: the request's wording clashed with its own design.
- 3130: the connector drafts again instead of the helper revising. planning gap: the helper has no revise command.
- 3130: new emails and tables not done. planning gap: they belong to a messageManager job.
- 3130: new guard here instead of rewording home-repo hooks. planning gap: those hooks are outside the job's repo.
- 3131: restart step left to the orchestrator. planning gap: it can only follow the merge.
- 3131: item #hixd not run or closed by the builder. planning gap: it belonged to the orchestrator.
- 3131: shop limit does not back off on crawls or failures. planning gap: that was already item #itvd.
- 3133: only the orders read built. planning gap: the rest needs a role set up by Trevor and a security review.
- 3135: a twice-promoted job records `standard`, not `fast`. planning gap: the request missed the double promotion.
- 3137: only timed-out steps lower the shop limit. planning gap: the request's "failed step" also covered errors unrelated to load.
- 3137: some stalled sessions not counted. planning gap: the request missed account-limit and self-closed endings.
- 3140: digest section built in `board.py`, not `serve.py`. planning gap: the request named the wrong file.
- 3144: no "it's live" text sent by the builder. planning gap: it can only follow the merge and restart.
- 3144: landed after one sibling job, not together with it. planning gap: that job was already on main.
- 3147: `setup` exempted from the leave-out test. planning gap: the request's exact line did not name it.
- 3148: tests isolated, not given longer waits. planning gap: the request had the cause wrong.
- 3162: a flagged file is left out instead of stopping the push. planning gap: a whole stop would never push once.
- 3162: a failed push becomes a manual check and a text. planning gap: Needs you holds only jobs.
- 3162: notes named like logins left out. planning gap: two parts of the request clashed.
- 3162: a clone with no commit adopts an existing remote commit. stray: the builder's own mutation run had pushed it for real; a rule should have stopped it: `agents/scrum-builder.md` RED (mutation), item #geqe.
- 3164: a CPU-only machine reason no longer holds a now task. stray: the spec's criterion contradicted its own Scope; a rule should have stopped it: `agents/scrum-spec-writer.md` Self-review, item #nbfw.
- 3177: one test left unchanged. planning gap: the fix was already on the base branch.
- 3200: drop check run on an isolated dashboard. planning gap: the live one cannot serve unmerged code.
- 3200: helper line under the textarea became a hidden hint. planning gap: the request broke the no-helper-text UI rule.
- 3207: Trevor gets a text instead of the voice chat speaking. planning gap: a connector cannot start a chat talking.
- 3249: report says he did confirm the cancel. planning gap: the chat record contradicts the request.
- 3249: time between order and cancel corrected. planning gap: the request had it wrong.
- 3249: the source note corrected and the cause restated. planning gap: the request did not have the chat record.
- 3249: cancelled pieces noted with a reminder. planning gap: the request assumed the app re-queues them.
- 3249: report put in build.md, not `JOB_DIR/report.md`. stray: the spec told the builder to write a file it may not; a rule should have stopped it: `agents/scrum-spec-writer.md`, item #fowj.
- 3249: skill text drafted, not committed or pushed. stray: the spec gave the builder work outside its worktree; a rule should have stopped it: `agents/scrum-spec-writer.md`, item #fowj.

## New items

#x2x5, #nbfw, #z9ko, #geqe and #fowj, each on the trevskills-scrum backlog. No open item or merged fix already covered them.

## Master plan

This project has no master plan. This command prints nothing:

    git grep -n -i "phase.*exit\|exit check\|master plan" -- docs README.md CLAUDE.md ':!docs/plan-drift-audit-2026-12-25.md'

So no `{needs}` link or missing phase item was changed or filed.

## Counts

- Jobs audited: 26
- Bullets: 45
- Planning gaps: 37
- Strays: 8
- Preventable strays: 7
- New items filed: 5
