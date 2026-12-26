#!/usr/bin/env python3
"""The scrum team's board. Only the /trevskills-scrum orchestrator calls this; nothing else writes board.json.

  board.py new "<title>" [--id ID] [--by <serve|runall|wake|hand>] create jobs/<id>/ and a board entry, print the id (--id keeps a given id; --by records who started it, default hand; without --id it refuses a title an open job already has, naming that job)
  board.py set <id> key=value ...  set stage/round/limit/pr/reason/worktree/builder/base/tty/runlog/lane/setup/waiting/specwriter/cloud/outcome/account/shop/worker (empty = null);
                                   stage=needs-human is refused: park a job with ask
  board.py set --unpause <id> ...  the same, on a job Trevor paused too (resume and rework only); with stage= it
                                   clears the pause
  board.py ask <id> "<q>" --a "Label=command" --b "Label=command" [--c ...] --title TITLE [--recommend KEY WHY]  park
                                   the job at needs-human with a closed question (command: approve|resume|abort <id>
                                   [--requeue|--cascade], approve <id> --migrated, rework <id> "<text>", followup <id> "<fix>", shell: <cmd>), log it to questions.log;
                                   --title (a STOP_TITLES key) is stored as stopTitle; --recommend stores {"key","why"},
                                   the option the agent advises; both are cleared with the question. With [--kind K]
                                   (K in UNBLOCK_KINDS, under 2 unblocks, not yet unblocked for K) the job is not parked: it keeps its stage, the unblock is logged and
                                   {"unblock": true, "n": N} is printed; else it parks and prints {"unblock": false}
                                   (lanes/unblock.md)
  board.py confirm-scan             raise one CONFIRM needs-human card per {confirm: <question> | <safe> | <other>} question
                                   in backlog.md, jobs/*/feature.md and project.md, adding new places to an open card;
                                   print {"new","updated"} (job 3087)
  board.py confirm-answer <id> <answer>  fill the card's question in every tagged place with <answer> (or the text of
                                   option key a/b/c), close the card and log the pick; print {"id","answer","places"}
  board.py wait-on <id> <blocker> [<blocker> ...] [--then "approve <id>"]
                                   park a builder-blocked job at stage waiting with depends_on=[every blocker] (a full id or a
                                   number like 001); serve.py starts it once all are done, print {"id","waiting_on"} (a string
                                   for one blocker, a list for several); one bad blocker changes nothing.
                                   With --then the worktree is kept and the wake goes to needs-human with Try again, and
                                   serve.py spawns approve (SKILL.md Migrate step 2)
  board.py dev-orphans <id>        print [{"folder","job","gone","down","waits_on_me"}]: the migration folders the dev database holds that
                                   the job's worktree lacks (npx prisma migrate status), the open job whose branch has each
                                   (null when none), and when job is null the aborted job whose branch has it, with no
                                   neither migrated.md nor prod-migrate-started.md (and a jobs/<id>/ folder) and the
                                   folder not on its base ("gone"), plus "down", its
                                   scrum/<gone>:prisma/migrations/<folder>/down.sql when that branch has one (else null);
                                   "waits_on_me" is true when that job's depends_on chain reaches <id> (wait-on would refuse it);
                                   any error prints [] and exits non-zero (lanes/migrate.md Migrate step 2).
  board.py migration-order <id> [--fix]
                                   fetch origin; print {"ok": true}, or {"ok": false, "why", "stale", "newest"} and exit 1
                                   when a prisma/migrations folder the branch adds does not sort after the newest one on
                                   the base branch. --fix renames it (git mv), updates the branch's files and commits,
                                   printing {"ok": true, "renamed"}; never when migrated.md or dev-migrated.md
                                   exists or dev's _prisma_migrations holds it or is unreadable
  board.py main-heal <id>          Merge guard: save another chat's stale uncommitted edit on main as
                                   attachments/stray-<time>-<id>.patch (`-2`, `-3` when taken), undo it there and backlog a --top simple item to
                                   apply it; print CLEAN, WAIT <file> (edited within 30 min), HEALED <patch> <item id>
                                   or FAIL <why> (exit 1, the tree restored)
  board.py wait-until <id> <UTC ISO time>
                                   park a job at stage waiting with wake_at (epoch) and wake="approve <id>"; wake_waiting
                                   sends it to needs-human with Try again once that time passes, print {"id","wake_at"}
  board.py unblock-log <id>        read jobs/<id>/unblock-<unblocks>.md, log its verdict line to questions.log, print
                                   {"verdict","blocker","kind","n"} (verdict INVALID when missing or unreadable)
  board.py stuck-start <id>        serve.py stuck_tick: on a needs-human job under 2 unblocks and never unblocked for
                                   `stuck`, count a `stuck` unblock, set `stuck` (dashboard Stuck: Claude clears column),
                                   print {"unblock": true, "n": N}; else escalate as stuck-escalate and print
                                   {"unblock": false} (not needs-human: no write; edit lane: refused)
  board.py stuck-escalate <id>     the stuck pass failed (lanes/unblock.md Stuck stops): keep the job needs-human with
                                   `stuck` set and add one --top backlog item "Fix at its source: stop <TITLE> on job <id>
                                   parked as stuck (...)" to trevskills-scrum (none while that one is open), print
                                   {"stuck","added"}
  board.py approval-check <id> --to <person> --message <text>
                                   print {"approved", "reason"}: approved only when jobs/<id>/approval.json (written by
                                   serve.py from scrum_add's approved_by_trevor) holds this person and message, each
                                   compared after trimming and collapsing whitespace, case-sensitive, and its Message
                                   Helper draft is still unsent, under an hour old and the same; a yes also carries
                                   draft_id, person, channel and message. Anything else is false (stop for Trevor)
  board.py approval-audit --since <YYYY-MM-DD>
                                   read every registered project's jobs/*/approval.json dated on or after that day, write
                                   nothing; exit 1 naming a job with no draft_id or words unlike its draft file, 75 when
                                   there are none yet, else 0
  board.py answer <id> <a|b|c>     log the pick on the job's open question to questions.log, print that option as JSON
  board.py followup <id> "<fix>"   a Prod check stop's follow-up answer: add "<fix> (from <id>)" to the backlog (once),
                                   then set the job stage=done
  board.py project-note "<line>"   append a spec's Project note line to project.md's "- Notes:" line (backup in
                                   project.md.bak; a line already in the file writes nothing), print {"added"}
  board.py project-line "<Label>: <value>"
                                   add "- <Label>: <value>" as project.md's last line unless a "- <Label>:" line
                                   exists (backup in project.md.bak), print {"added"}
  board.py sync <id>              re-read jobs/<id>/ into the board, print round status as JSON
  board.py next                    claim the first "- [ ]" backlog item that waits on no {needs #id} prerequisite,
                                   no {after repo:job} job of another registered repo that is not done, no {setup: …} Human
                                   setup, no trailing "(from <id>)" job still open, and is not held by the requeue loop
                                   guard (its last 3 claims were requeue aborts within 24 h, until Trevor edits it), as a
                                   new job, print {"id","feature"}
  board.py cloud-claim <N>         claim up to N open backlog items for the Cloud lane, skipping any that waits (as next
                                   skips it: prerequisite, after, loop guard or Human setup), pins Lane: bigboy in its text or
                                   pre-written spec (left for the local planner), has no pre-written spec with Likely files, or shares a
                                   Likely file with an earlier pick or a cloud/build job; print {"claimed": [{"id","feature"}, ...]}
  board.py backlog-add [--setup "<step>; <step>"] [--priority N | --top] [--trevor | --back] [--critical] "<item>"...
                                   append "- [ ] <item>" lines to backlog.md
                                   (--setup adds a " {setup: step; step}" marker: next and runall-start skip the item until
                                   Trevor clicks Setup done; --priority adds a " {p:N}" importance marker, N 1-5; --top
                                   inserts above the first item with {p:5}, so next claims it first, and implies --trevor;
                                   --trevor marks Trevor's item " {by:t}" at p:4, p:5 with --priority 5; --back marks it
                                   " {by:back}" at p:1; with neither it is an agent item, capped at p:3 unless --critical,
                                   passed after jev-gate.py critical confirmed, makes it p:5), then
                                   estimate each in the background
  board.py backlog-add --later-of <job id> ...
                                   BigBoy PASS: also append the new item's {#id} to the {needs} of every open item that needs
                                   the item claimed by that job (its "→ <job id>" line); with --job it is written as a Later-of: line the home backlog-spec files
  board.py backlog-add --job <id> [--project <folder>] [flags] "<item>"...
                                   write each item, with its flags and target project folder, as a "Backlog: add" file
                                   jobs/<id>/followups/add-<n>.md instead (the job folder syncs home; the home backlog-spec
                                   files it); on a shop or cloud worker (SCRUM_SHOP set, CLAUDE_CODE_REMOTE=true, SCRUM_API_WORKER=1) backlog-add
                                   without --job is refused, as that worker's backlog.md never syncs home
  board.py rank-backlog [--all]    Jev rates each open backlog item with no {p:N} marker, or every open item with --all
                                   (jev-gate.py rank, plus critical for an agent "Critical:" item, logged to jev.log), writes
                                   the source-capped {p:N} where it changed, print {"rated","unrated","skipped"}
  board.py port-sweep [--dry-run]  for each project whose project.md has `- Port to: <dir>` and `- Port since: <sha>`,
                                   file the Merge port item in <dir>'s backlog for every merged PR after since that no
                                   Port line or <dir> commit covers, print one line per item filed (--dry-run: writes nothing)
  board.py manual-add "<item>"...  append "- [ ] <item>" lines to manual-checks.md (human-only checks; open duplicates
                                   and empty items are skipped), print the added texts as JSON
  board.py item-status <#id>       print a backlog item's state (open or claimed), its → job with that job's stage, PR and
                                   merged (stage done) state; an open item also gets pulse.log's latest `guard` line (read-only)
  board.py backlog-spec <id>       ingest jobs/<id>/followups/*.md: add or match backlog items, store each spec in
                                   backlog-specs/ (moved to the job's spec.md when claimed), print {"added","updated","skipped"};
                                   a "Backlog: add" file is filed in its Project's backlog (listed under "moved"), else here
                                   (ignored on a worker);
                                   a backlog edit of the text, a delete or a triage merge/retire/manual drops the item's spec
  board.py roadmap-show            print roadmap.md as {"name","phases","current","next","blocker"} (null = no roadmap)
  board.py roadmap-link <P> <S> <id>  write the job id into step P/S and mark it [~] (also resumes a [!] step)
  board.py roadmap-next <id>       mark the step holding <id> [x], print the next [ ] step {"p","s","kind","request"}
                                   or null; a job in no step (or no roadmap.md) changes nothing
  board.py roadmap-insert <P> <afterS> <bigboy|standard> <request> [--later-of <job id>]  add a [ ] step after S, renumber
                                   the rest of P; --later-of also adds a gate item the open dependents of that job's item wait on
  board.py roadmap-stop <id> <reason>  mark the step holding <id> [!] and log the reason
  board.py register <repo>         add a repo to the all-projects dashboard (idempotent)
  board.py abort <id> [--requeue] [--cascade] [--reason TEXT]  mark a job aborted (terminal); --requeue puts it back on
                                   the backlog; --cascade also aborts its waiting, needs-human, paused or queued dependents
                                   (depends_on, transitively; Run-all ones requeued), prints {"aborted": [ids]}
  board.py artifacts <id>          print jobs/<id>/... paths safe to push (regular, under 1 MB, UTF-8, no secret); name the
                                   rest in jobs/<id>/skipped-secrets.txt (Cloud lane's scrum-artifacts/<id> branch)
  board.py db-up --env <file>      read DATABASE_URL from the env file; when its local host:port refuses, start the local
                                   database (brew postgres* service, else docker compose up -d) and re-probe every 5 s for
                                   up to 120 s; print {"up","started"} (exit 1 when still down), or {"up": null,"skipped"}
                                   for a missing file or URL or a non-local host (Check gate step 2)
  board.py install <dir> [--home <dir>]
                                   run project.md Install in <dir>; `npm ci`/`npm install` with a package-lock.json
                                   APFS-clones a shared install filled once per lockfile sha (job 2549); exit = its code
  board.py install-report <project>
                                   0 when the project's newest install.log row is a good clone or fill, 75 with none, else 1
  board.py dev-clear <id>          stop every server listening from inside the job worktree, its -base sibling or
                                   /tmp/scrum-base-<id>, even once the worktree is removed (TERM, up to 5 s, then
                                   KILL), print {"killed": [pids]}
  board.py review-clean <id>       after the reviewers finish: git-restore the job worktree's tsconfig.json when its only
                                   change adds .next- include entries, remove untracked root .next-* folders no process
                                   uses, print {"restored","removed","kept"}; exit 1 naming any other uncommitted file
                                   (left alone)
  board.py digest-due              print {"due","undigested","questionsGrowth","reason"}: done jobs in no digests/*/jobs.txt
                                   and questions.log lines since the last digest's questions.lines; due at 10+ jobs ("10
                                   done"), 15+ lines ("questions"), or 3+ jobs and a bad windows/ scorecard (wasted >20%,
                                   or first pass <0.5 over 3+ jobs) no digests/*/windows.txt lists, written after the
                                   newest digest folder ("bad window <file>"); reason null when not due, and never due
                                   once 4 digests/<NNN> folders were made in the last 24 h (DIGEST_DAY_MAX)
  board.py digest-start            claim them all as digests/<NNN>/jobs.txt (+ questions.lines), and every windows/
                                   scorecard no live digest lists as windows.txt + windows.json, plus timing.md (per-job wall
                                   time, rounds, no-change rounds, E2E lock waits; jobs waiting on the E2E queue),
                                   and escapes.md (each bug job's origin job by git blame, with its PASS reviewers; a
                                   bug job is a debug job or one whose feature.md or spec.md Lane: line says bug),
                                   print {"id","jobs","windows"}
                                   (id null = nothing new; starts with no jobs when the questions trigger fired); then a
                                   pipeline health check adds one "Pipeline health: <tool>" backlog item to the trevskills-scrum
                                   board per tool (codex-review, review-e2e, check) that failed in half the claimed jobs
                                   (2+), unless an open item of that title exists; it creates no job and asks nothing
  board.py digest-trim <NNN>       cut that digest's done job folders to feature.md, spec.md, decision.md
  board.py pipeline-fit <NNN>      print {"digest","jobs"}: each listed job's lane, agents, diff size, verdicts, fix rounds
                                   and whether a cheaper lane would have done (read-only; Digest step 1)
  board.py digest-trevor <NNN>     write digests/<NNN>/trevor.md (Trevor's Jev-ranked chat messages, each with the
                                   jobs in any registered project whose feature.md quotes it, feature.md quotes,
                                   new (Trevor …) backlog tags, answer notes since the last digest), print
                                   {"id","chat","quotes","backlog","notes"}; a failed source is a one-line note
  board.py weekly-stops <NNN>      write weekly/<NNN>/stops.md: per stop type, asks, Trevor's answers, answers that took
                                   the recommended option, Candidate (>= 3 and all of Trevor's); print {"id","stops"}
  board.py digest-questions <NNN>  write digests/<NNN>/questions.md: the ## Repeated questions lines and ## Stops table
                                   computed from questions.log's last 7 days, runs/ names and trevor.md's Since: line
                                   (run after digest-trevor; a Stops row needs a stop after Since), print
                                   {"id","questions","stops"}
  board.py process-health <NNN>    write and print digests/<NNN>/health.json {"digest","previous","metrics"}: 10 fixed
                                   metrics for the listed jobs, each with the previous digest's value, its limit and a
                                   flag ("worse", "over twice" or null) (Digest step 1)
  board.py e2e-weekly [--live]     print {"since","ready","before","after","line"}: Check gate E2E runs and the
                                   scrum-review-e2e cost per job across every registered project, the 7 days before
                                   FAST_E2E_SINCE vs the 7 days ending now (a wait line, no transcripts read, until a week
                                   after it); --live exits 75 while not ready (Digest step 1)
  board.py window-report           remember each open usage window in windows/open.json; for each one that has closed,
                                   write windows/<window>-<resets_at>.json once (points, tokens, waste, lane fit, idle)
                                   and print the scorecards written as a JSON list
  board.py size-report [--split YYYY-MM-DD] [--file-backlog]
                                   print wait, run time and tokens by size (direct, quick, build) for the done jobs and
                                   direct runs of the last 30 days on every registered project, before and after the
                                   split date, and the task types that cost the most for no repo change; --file-backlog
                                   files one direct-script backlog item per listed type in --dir's backlog.md
  board.py review-plan <id> [--incremental|--behind-main]  SKILL.md Review step 2 minus the Jev gate: incremental re-review (only with
                                   --incremental) or full review, write round-N's carried-forward or UI/UX and security
                                   skip files, print {"spawn","since"} (since null = full review)
  board.py dev-migrate-safe <id> [--sql <file>]  print {"ok": true}, or {"ok": false, "hits": [{"path","line"}]} when a
                                   migration.sql the diff adds (or, for a schema-only diff, the --sql file) renames or drops a
                                   column or table; {"ok": false, "needs_sql": true} for a schema-only diff with no --sql
                                   (Check gate Dev migrate; only Merge's Migrate may)
  board.py e2e-specs <id> | --worktree <dir> --base <ref> --project <file>  print {"mode","command","specs",
                                   "uncovered","trigger"}: the E2E specs the diff's UI files map to (full, scoped or none;
                                   lanes/newjob.md Check gate step 2); the <id> form adds a 10 min
                                   --global-timeout and leaves out the diff's changed spec files
  board.py related-tests <id>      print the test files a fast-lane Check gate runs for a Test that is not jest, one per
                                   line: each test_*.py or *_test.py file the diff changes, plus tests/**/test_<stem>*.py
                                   for each other changed .py file; nothing printed: run the full Test (lanes/newjob.md)
  board.py guard-tests <id>        print each tracked test file whose text names `.baseline.json`, plus the simple-tests
                                   files for the job's base, one per line (the jest fast-lane Test adds them to its
                                   related files)
  board.py simple-tests <id>       print the test files a simple Check runs, one per line: every tracked test file naming a
                                   changed file's basename, plus tests/test_dashboard_parses.py for a dashboard.html change;
                                   nothing printed for an .md-only diff (lanes/simple.md step 3)
  board.py e2e-budget <id> <log>   print {"over_budget","passed","failed","not_run","slowest","line","backlog"} for a
                                   job E2E run's output; over budget with no failed test files one deduped
                                   "Speed up the slowest job E2E spec files" backlog item (lanes/newjob.md Check gate)
  board.py e2e-stopped <id> [--since <epoch>]  print {"stopped","count","reason","line"} from jobs/<id>/e2e-stopped.json, the marker
                                   serve.py's e2e_runaway_tick writes when it stops the job's E2E (lanes/newjob.md Check gate)
  board.py render-paths <id>       print {"paths","skipped"}: the app paths the diff's UI runtime files render plus spec.md
                                   `Render path:` URLs, at most 8, dynamic routes and placeholder URLs skipped, ["/"]
                                   when none maps (lanes/review.md step 2 Shared render)
  board.py ui-sweep-record <review.md>  file a UI sweep review's findings and unrendered screens as p4 Trevor backlog
                                   items and close scrum/ui-sweep.json (lanes/uisweep.md)
  board.py one-way-doors <id>      print {"hits": [{"path","line","lineno","pattern","named"}], "unnamed": [...]}: the job
                                   diff's added lines (no test or .md file) matching project.md's `- One way doors:`
                                   regexes, `named` when feature.md names the door (lanes/newjob.md Check gate step 2)
  board.py skip-markers <id>       print {"found": [{"file","line","marker"}]}: the job diff's added lines holding a test
                                   skip or lint/type silencer (SKIP_MARKERS) that feature.md and spec.md never name;
                                   {"found": [], "unreadable": true} when the diff can't be read (Check gate step 2)
  board.py build-criteria <id>     print {"missing": [{"n","why"}]}: spec.md acceptance criteria with no build.md line, a
                                   `partial` line or a `NOT RUN` line with no backticked command (Check gate step 2)
  board.py check-reuse <id>        print {"reused"}: copy round-(n-1)'s CHECK: PASS into round-n/check.md when HEAD equals
                                   round-(n-1)/head.txt, else null (Check gate step 1); a tests-only change since then
                                   prints "partial" and writes its Build and E2E sections to round-n/check-reused.md
  board.py move-ratio <id>         print {"added","moved","ratio"}: the share of the job worktree's BASE...HEAD added lines
                                   git marks as moved (SKILL.md Review MOVE_ONLY); else exit 1 and print {"ok": false, "error"}
  board.py lane-read <part>        print one line `read: <sed -n commands>` for one part of the lane files a fast or standard
                                   job runs (`start`: lanes/newjob.md from step 2 and review.md; `merge`: merge.md from
                                   step 3; `cloud-job`: lanes/cloud.md step 2 only), or `read: none`
  board.py simple-fit <id>         print {"fit","why"} (+ "read": a sed command for the lane parts a simple job runs, when fit): whether the job is tiny (backlog points 1 or 2, or jev.log's last model
                                   answer score < 1.5 at confidence >= 0.7, or feature.md names a file path, or names
                                   none and quotes a text or dollar amount it changes from that 1-10 repo files hold) with no
                                   hard-stop word in feature.md and an estimate (10 lines per named path) within 30
                                   lines, 10 files (SKILL.md New job step 3's Simple scrum route)
  board.py claude-paths <id>       print {"paths","headless"}: the Terminal-only .claude files spec.md's Likely files name, and
                                   whether this session is unattended (claude -p, or no claude ancestor found)
                                   (lanes/newjob.md step 3c)
  board.py claude-batch <id>       print {"batch","only","created"}: move the job's project .claude/ edits into the open
                                   "Terminal batch: project .claude edits" job (else create and park one), mark spec.md
                                   `## Moved to Terminal batch`; only = every Likely file is a .claude/ path (step 3c); on only,
                                   it also moves its dependents' `depends_on` to the batch
  board.py claude-migrate [--dry-run]  move every job parked on the old 3c question into the Terminal batch (abort an
                                   only job, stall the rest in spec), print [{"id","batch","only"}] (serve.py watchdog)
  board.py route-check <id> [--check-fails N] [--clean-start]  print {"promote","clean_round","approver_sonnet"} (+"recheck": true): the
                                   Fast or Simple scrum Worktree mode promotion trigger (or null), whether a PASS round is a clean round, and
                                   whether scrum-approver gets Sonnet (SKILL.md Fast lane 1, Review 5, Approve 1)
  board.py triage-start            claim triage/<NNN>/ for the scrum-triager, print {"id","open"} (id null = backlog empty)
  board.py triage-apply <NNN>      apply triage/<NNN>/plan.json (merge/retire/manual/estimate/depends) to backlog.md (manual
                                   items move to manual-checks.md; depends adds {#id} and {needs #id} markers), write report.md
  board.py plan-apply <id> [--fix] turn a bigboy parent's plan.md into waiting child jobs, print {"children"};
                                   --fix adds the one FIX child from bigboy-review.md's ## Fix ticket
  board.py ready <id> [--specs-done]  claim the bigboy parent's startable children (stage -> spec; gated by machine_ok,
                                   free RAM per batch and the file-overlap rules), print
                                   {"ready","merged","total","in_progress","all_merged","held"}; nothing while the
                                   childSpecs mark from plan-apply/runall-start is under an hour old, unless --specs-done
                                   (BigBoy step 3) drops it first
  board.py runall-start           make a Run-all parent with every open backlog item as a waiting child (needs become
                                   depends_on; items waiting on an outside job, an {after repo:job} job, the requeue loop
                                   guard or Human setup stay open), print {"id","children"}
                                   (id null = nothing to claim); `ready <id>` then schedules them
  board.py runall-start --match <words>  the same for only the open items whose text holds every word (case-insensitive);
                                   the rest stay open, and so does a matching item that needs one of them
  board.py chain-lock <id> <holder> [--wait S]  take the bigboy parent's jobs/<id>/.chain.lock (poll 2 s, up to S,
                                   default 540; stale after 1800 s), print {"acquired","holder"}
  board.py chain-unlock <id> <holder>  remove that lock if holder holds it, print {"released"}
  board.py watchdog                flag jobs stuck 30+ min in spec/build/check/review/approve with no live session:
                                   kept in their stage with `stalled` true (reason "stalled: ..."), print {"flagged"};
                                   a stuck spec job with no feature.md is an orphaned claim: aborted and requeued, never flagged
  board.py cloud-sync              move each stage-cloud job whose [scrum <id>] PR finished (one gh REST pulls call):
                                   MERGED -> done, CLOSED -> aborted + requeued, open + scrum:needs-human -> needs-human with
                                   the PR comment's reason and a fetched worktree (a requeue:/obsolete:/looks already
                                   fixed: reason aborts it and closes the PR instead); only a same-repo scrum/<id>,
                                   scrum/<number> or scrum/<number>-<slug> head PR and its author's comments count. A
                                   moved job with no scrum-artifacts/<id> branch yet is
                                   re-checked each run and keeps its mark until cloud-home starts, or until 24 h pass
                                   with no branch; print {"moved","arrived","error"}, exit 1 on a gh error (nothing
                                   changed). serve.py runs it every 10 min while a job is in stage cloud, passing the
                                   ids whose shop session ended: such a job's open PR or pushed scrum/<id> branch is
                                   brought home as a spec stall on a local worktree (HOME); this CLI never passes any
  board.py spawn <id> <action> ["<prompt>"] [--model M]  start a detached headless `claude -p <prompt>` (default
                                   "/trevskills-scrum <action> <id>") from the repo, logging to runs/; start/resume get the
                                   Orchestrator model unless --model; set the job's runlog (ignored when <id> is not on the
                                   board), print {"log","pid"}; a board job whose session is alive (not this caller's)
                                   starts nothing and exits 1: "job <id> already has a live session (pid N)"; while cool
                                   down is on, start/resume/rework from a caller that is no board job's pid (a chat) starts
                                   nothing and exits 1 (COOLDOWN_CHAT) unless --cooldown-bypass
  board.py hook                    Claude Code hook: read one event from stdin, set or clear `waiting` on this tty's job
  board.py ops-kind <id>           print ops-data, ops-content or none: feature.md's `Kind:` line, else a stored ops kind, else
                                   Jev's one cached sort (tag_kind); New job step 1d routes an ops kind to lanes/ops.md
  board.py fable-ok <id> <planner|spec-writer|builder>  print the Agent model override (fable) or none: the planner, or
                                   the spec-writer on lane standard (or unset), of a complex job (header `Complex: yes`
                                   in feature.md, else spec.md; feature.md only for the spec-writer) gets Fable only while
                                   fable_state is ok; each such call appends a line to jobs/<id>/fable.log
  board.py spec-models <id>...     run-all: print {"<id>": "<model>"|null} per child, the spec-writer Agent override: fable-ok's
                                   model when not none, else the jev-gate.py spec-model decision (the last one in the
                                   child's jev.log, else a fresh run, 90 s each in parallel) when sonnet or opus, else null
  board.py prod-ok <id> '<bullet>'  gate one decision.md `## Prod runs` bullet: print dev or ok, else exit non-zero
                                   (schema/deploy/fixture scripts always; a :prod run without a passing dev dry run
                                   and apply recorded in jobs/<id>/prod.md)
  board.py live-record <id>        Mark done: write jobs/<id>/live-checks.json from decision.md's `## Live checks`, else
                                   spec.md's, and set the job's liveCheck; print the count (0: nothing, or already recorded)
  board.py statusline              Claude Code status line: save stdin's rate_limits to <CLAUDE_CONFIG_DIR or ~/.claude>/usage.json, print "5h N% · 7d N%"

Verdicts are never typed in by hand: sync derives them from the first line of each file, so the board can't drift
from the files. --dir points at the project's scrum/ folder (default ./scrum).
"""
import argparse, fcntl, fnmatch, functools, glob, hashlib, importlib.util, json, os, pwd, re, secrets, shlex, shutil, signal, socket, statistics, string, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter, namedtuple
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

REVIEWERS = ("security", "ux", "ui", "code")
FABLE_MODEL = "claude-fable-5-1"  # a full model id for --model callers; the weekly digester Agent override is the alias `fable` (lanes/digest.md)
FABLE_AGENT = "fable"  # fable-ok and spec-models print this: the Agent tool takes only sonnet, opus, haiku or fable (job 1461)
FABLE_WARN_5H_PCT = 65  # used % at which Fable is near its limit: fable-ok answers none, the weekly digest keeps Fable
FABLE_WARN_7D_PCT = 75
FABLE_SWITCH_5H_PCT = 80  # used % at which fable-ok answers none (frontmatter Opus) until the window resets
FABLE_SWITCH_7D_PCT = 85
FABLE_BUILDER_RESET_H = 12  # a complex job's builder gets Fable only this close to the account's 7-day reset: weekly
# usage that would expire unused (Trevor 2026-12-22: "allow their agents to use fabel"); a stale or past reset reads none
STAGES = ("plan", "running", "waiting", "spec", "build", "check", "review", "approve", "merging", "deploying", "done",
          "needs-human", "aborted", "cloud")  # cloud: running in a claude.ai/code session (SKILL.md Cloud lane); never WATCHED
FIELDS = ("stage", "round", "limit", "pr", "reason", "worktree", "builder", "base", "tty", "runlog", "lane", "setup",
          "waiting", "specwriter", "cloud", "outcome", "account", "reset", "shop", "worker", "kind", "host", "band")  # the `waiting` field (paused on Trevor) is unrelated to the bigboy "waiting" stage
ACTIVE = ("spec", "build", "check", "review", "approve", "merging", "deploying")  # stages an interactive session can pause in
# Where the job's terminal and run log are: both are matched or read by path, so they're strict.
SHAPES = {"tty": re.compile(r"^ttys[0-9]+$"), "runlog": re.compile(r"^runs/[\w.-]+\.log$"),
          "lane": re.compile(r"^(?:fast|standard|debug|bigboy|runall|simple|task|edit|ops)$"),  # no lane key = standard
          "kind": re.compile(r"^(?:edit-(?:reel|animation|vector|photo|embroidery)|ops-data|ops-content|knowledge)$"),  # an edit or ops job's kind (edit_kind, ops_kind, lanes/edit.md, lanes/ops.md)
          "setup": re.compile(r"^(?:pending|done)$"),  # a bigboy child's Human setup wait
          "account": re.compile(r"^[a-z0-9-]{1,20}$"),  # the accounts() name board.spawn ran the session on
          "reset": re.compile(r"^[0-9]{0,12}$"),  # the account's seven_day resets_at when board.spawn recorded it: fallback_account favours the recorded account only until then
          "cloud": re.compile(r"^https://claude\.ai/code/session_[A-Za-z0-9_-]+$"),  # the dashboard links it
          "band": re.compile(r"^(?:true)?$"),  # board.spawn: the session ran at medium effort because its account read BAND_PCT+ weekly
          "shop": re.compile(r"^[0-9]{1,10}$"),  # the shop Mac pid of a stage-cloud job's session (serve.py shop_tick)
          "host": re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,59}$"),  # this_host(): the machine a session started on
          "worker": re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")}  # the workers.txt ssh alias that session runs on
ID_RE = re.compile(r"^\d{3,}-[a-z0-9-]+$")
PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")  # owner, repo, number of a GitHub PR URL
# Every needs-human stop's fixed title (lanes/stops.md): key -> one-line meaning. The dashboard shows the key with
# "_" replaced by a space.
STOP_TITLES = {
    "UNCOMMITTED_CHANGES": "the main checkout or the job's worktree has files nobody committed",
    "WRONG_BRANCH": "the main checkout is on another branch, or the profile's Base branch line is malformed or missing "
                    "on origin",
    "MERGE_CONFLICT": "the branch still conflicts with the default branch after two tries",
    "CHECKS_FAILING": "tests or CI still fail after the allowed fix attempts (debug fixes included)",
    "MERGE_BLOCKED": "GitHub will not take the merge (the PR was closed, the merge or done step was refused, or the "
                     "GitHub CLI is missing or signed out)",
    "PROD_CHECK_FAILED": "the change merged, but the production deploy, a production data run or the production check "
                         "failed",
    "DATABASE_CHANGE": "the job changes the database structure, and the migrate needs an OK or it stopped",
    "PROD_APPROVAL": "the database update needs Trevor's OK before it runs on production",
    "PROD_SETUP_NEEDED": "the merged change needs a production setting that only Trevor can turn on (a dashboard step, "
                         "an env var, a payment method or a webhook event), so Merge waits until he confirms it is set",
    "ROUND_LIMIT": "the approver asked for a second round of fixes, and a job only gets one",
    "BUILDER_BLOCKED": "the builder, debugger or approver could not go on (blocked:, debug: blocked, Hard stop: blocked)",
    "REVIEW_ESCALATED": "the approver escalated for another reason (Hard stop: render, any other decision line, or "
                        "output that could not be read)",
    "BIGBOY_OFF_TRACK": "the tracker says the remaining tickets no longer reach the goal",
    "BIGBOY_BLOCKED": "a multi-ticket job cannot start its next ticket, because the chain lock is held or its "
                      "children are blocked",
    "DEPENDENCY": "a job this one waited on moved to another repo's backlog and could not be filed there (a removed job no longer stops: it is dropped)",
    "MD_CONTRADICTION": "a knowledge-save job found a fact that contradicts the target .md or the code",
    "DIGEST": "a weekly digest proposal, or a digest edit that failed to apply",
    "TWO_SESSIONS": "two sessions were working the same job at once and the watchdog could not tell which one owns it",
    "AGENT_MISSING": "a scrum agent could not be loaded (Agent type not found), so the job stopped instead of running a stand-in agent",
    "VIDEO_REVIEW": "a video job needs Trevor to approve its storyboard or a cut, or to send notes",
    "EDIT_APPROVE": "an edit is ready: Trevor views it and approves, or sends notes",
    "CONTENT_QUESTIONS": "an ops content job needs Trevor's answers before it can write the draft",
    "CONTENT_DRAFT": "an ops content job has a draft ready for Trevor to approve or send notes on",
    "DATA_RUN": "an ops data job needs Trevor's OK before it runs on production data",
    "CLOUD_SETUP": "the overload offload needs cloud-runner.env (an API key, GitHub access, the agent and environment ids, "
                   "and the one-cent proof) before it can send work to the API credit",
    "REGISTRATION_REJECTED": "an outside review (a Twilio campaign, toll-free or brand registration) rejected us; "
                             "the card gives the reason and the proposed fix",
    "SPEC_QUESTION": "the request asks Trevor a question the spec writer must not guess, so the job waits for his answer "
                     "before the spec",
    "PRODUCT_QUESTION": "feature.md picks or changes a platform, host, paid service, who pays or owned data that the "
                        "project's Product block does not settle, so the job waits for his answer before the spec",
    "PICK": "a job built options for Trevor (or his client) to choose from and waits for the letter or number he types "
            "before it builds the one picked",
    "CONFIRM": "a {confirm: <question>} tag on a backlog item, a job's feature.md or project.md asks a fact only Trevor "
               "can confirm; work goes on with the safe option until he answers, and his answer fills every tagged place",
}

# The scrum commands a needs-human question's option may run (shape only: the id need not be the asked job's).
ASK_COMMAND_RE = re.compile(r'(?:approve {id} --migrated|(?:approve|resume|simple|lilguy|apply|datafix) {id}|abort {id}(?: --requeue| --cascade)?|(?:rework|followup) {id} "[^"]+"'  # legacy lilguy = simple
                            r'|shell: \S.*)'
                            .format(id=ID_RE.pattern[1:-1]))
LINE_RE = re.compile(r"^(?:VERDICT|STATUS|CHECK|DECISION)?\s*:?\s*([A-Z-]+)\b", re.I)
# Scrum's only sounds: done, needs-human, and a question in a silenced session. Each is a clip in SOUNDS_DIR (not in
# the repo), or its system sound when the clip is missing.
SOUNDS_DIR = "~/.claude/trevskills-scrum/sounds"
SOUNDS = {"done": ("done.mp3", "/System/Library/Sounds/Blow.aiff"),
          "needs-human": ("needs-human.mp3", "/System/Library/Sounds/Morse.aiff"),
          "question": ("question.mp3", "/System/Library/Sounds/Funk.aiff")}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sound(kind):
    name, fallback = SOUNDS[kind]
    p = Path(SOUNDS_DIR).expanduser() / name  # checked per call, so adding or removing a clip needs no restart
    return str(p) if p.is_file() else fallback


def volume_path():
    """The dashboard's sound setting (POST /api/volume), JSON {"level": 0-100, "muted": bool}; SCRUM_VOLUME overrides."""
    return Path(os.environ.get("SCRUM_VOLUME") or Path.home() / ".claude" / "trevskills-scrum" / "volume")


def volume() -> tuple[int, bool]:
    """(level, muted) from volume_path(); a missing, unreadable or malformed file, or a bad level, is (100, False)."""
    try:
        v = json.loads(volume_path().read_text())
        level, muted = v["level"], v.get("muted")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return 100, False
    if type(level) is not int or not 0 <= level <= 100:
        return 100, False
    return level, muted is True


def play(path):
    """Fire-and-forget afplay at the dashboard's volume(); never blocks or breaks the board. SCRUM_MUTE (tests) silences it."""
    if os.environ.get("SCRUM_MUTE"):
        return
    level, muted = volume()
    if muted or not level:
        return
    try:
        subprocess.Popen(["afplay", "-v", str(level / 100), path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def notifier_disabled():
    """Same test as isDisabled in ~/.claude/hooks/_lib/config.js (the Claude Notifier)."""
    v = os.environ.get("CLAUDE_NOTIFIER_DISABLE")
    return bool(v) and v != "0" and v.lower() != "false"


def first_word(path, allowed):
    """Verdict word on the first non-blank line. None = file missing, 'INVALID' = present but unreadable."""
    path = Path(path)
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = re.sub(r"[*#_`>]+", " ", line).strip()
        if line:
            m = LINE_RE.match(line)
            word = m.group(1).upper() if m else ""
            return word if word in allowed else "INVALID"
    return "INVALID"


def read_board(root):
    """board.json as a dict (empty board when missing). Needs no lock: writers replace the file atomically."""
    path = Path(root) / "board.json"
    try:
        board = json.loads(path.read_text()) if path.exists() else {"jobs": []}
    except json.JSONDecodeError as e:
        raise SystemExit(f"board.json is not valid JSON ({e}); fix or move it aside, it was not touched")
    for job in board.get("jobs", []) if isinstance(board, dict) else []:
        if isinstance(job, dict) and job.get("lane"):
            job["lane"] = legacy_lane(job["lane"])  # legacy lilguy = simple: a lane written before job 2976
    return board


@contextmanager
def locked_board(root):
    """Exclusive lock across processes; writes only if the body didn't raise; atomic replace."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with open(root / ".board.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / "board.json"
        board = read_board(root)
        migrate_paused(board)
        clear_heavy_wait(board)
        yield board
        for job in board["jobs"]:  # a question lives only while its job waits on Trevor, whoever moved it on
            if job.get("stage") != "needs-human":
                job.pop("question", None)
                job.pop("options", None)
                job.pop("recommend", None)
                job.pop("stopTitle", None)
                job.pop("stuck", None)  # job 2761: the Stuck column holds only a parked job
                job.pop("stuckFiled", None)
        tmp = path.with_name("board.json.tmp")
        tmp.write_text(json.dumps(board, indent=2) + "\n")
        os.replace(tmp, path)


def check_id(job_id):
    if not ID_RE.match(job_id):
        raise SystemExit(f"bad job id {job_id!r}")
    return job_id


def find(board, job_id):
    for job in board["jobs"]:
        if job["id"] == job_id:
            return job
    raise SystemExit(f"no job {job_id!r} on the board")


def live(board, job_id, unpause=False):
    """find() for the orchestrator: an aborted job refuses every further write, so a running session stops. So does a
    paused one, unless this write un-pauses it (unpause)."""
    job = find(board, job_id)
    if job["stage"] == "aborted":
        raise SystemExit(f"job {job_id} was aborted by Trevor; stop working on it")
    if not unpause and job.get("paused"):
        raise SystemExit(f"job {job_id} was paused by Trevor; stop working on it")
    return job


def slug(title):
    title = re.sub(r"\[screenshot:[^\]]*\]", " ", title, flags=re.I)  # the path would become the id
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-") or "job"


def short_title(text, n=60) -> str:
    """text when it fits in n chars, else cut at the last space in the first n-1 chars (trailing spaces and punctuation
    stripped) plus "…"; with no such space, the first n-1 chars plus "…". Never longer than n."""
    if len(text) <= n:
        return text
    head = text[:n - 1]
    cut = head[:head.rfind(" ")].rstrip(" " + string.punctuation) if " " in head else ""
    return (cut or head) + "…"


STARTED_BY = ("serve", "runall", "wake", "hand", "shop", "digest")  # a job's started_by: who started it (write_pulse's cool-down claims skip hand, shop and digest)


def this_host() -> str:
    """The machine this process runs on, shaped for the `host` job field (anything outside the shape becomes `-`)."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", socket.gethostname().removesuffix(".local"))[:60].lstrip("-._") or "unknown"


def add_job(root, board, title, job_id=None, started_by="hand", urgent=False):
    """Caller must hold the board lock. job_id keeps an id given elsewhere (a cloud job keeps its local board's id).
    started_by (STARTED_BY) records who started the job. urgent (job 3106): added with urgency Now (quick_job)."""
    jobs_dir = Path(root) / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    names = [p.name for p in jobs_dir.iterdir()] + [j.get("id", "") for j in board["jobs"]]
    if job_id is None:
        nums = [int(m.group(1)) for name in names if (m := re.match(r"(\d+)-", name))]
        job_id = f"{max(nums, default=0) + 1:03d}-{slug(title)}"
    elif check_id(job_id) in names:
        raise SystemExit(f"job {job_id!r} already exists")
    (jobs_dir / job_id).mkdir()
    board["jobs"].append({
        "id": job_id, "title": title, "branch": f"scrum/{job_id}", "stage": "spec", "round": 0, "limit": 2,
        "reviews": {r: "pending" for r in REVIEWERS}, "rounds": [], "files": [],
        "pr": None, "reason": None, "worktree": None, "builder": None, "base": None, "updatedAt": now(),
        "started_by": started_by, "host": this_host(),
        **({"urgent": True} if urgent else {}),
    })
    return job_id


def cmd_new(root, title, job_id=None, unique=False, started_by="hand", refuse=False, urgent=False):
    """unique: return None, adding nothing, while a job with this exact title is neither done nor aborted. refuse (the
    CLI `new` without --id, job 1414): raise SystemExit naming that open job's id and stage instead, writing nothing."""
    with locked_board(root) as board:
        twin = (unique or refuse) and next((j for j in board["jobs"] if j.get("title") == title
                                            and j.get("stage") not in ("done", "aborted")), None)
        if twin and refuse:
            raise SystemExit(f"job {twin['id']} (in {twin['stage']}) already has the title {title!r}: "
                             "work on that job, or give this one a different title")
        if twin and unique:
            return None
        return add_job(root, board, title, job_id, started_by, urgent)


# --- backlog.md: "- [ ] [5] Text {#k3f9} {p:4} {needs #a1b2} {setup: step; step} {after repo:1600} {confirm: Q? | safe | other} {by:t} → 003-id <!-- why -->";
# points, the id, priority (1-5, highest claimed first), needs, setup, after, confirm and source markers, the job and the estimate's
# reason are optional. A confirm marker (job 3087) is a fact only Trevor can confirm later: confirm-scan raises its CONFIRM card. The source marker is {by:t} (Trevor's item) or {by:back} (Trevor's, back of the backlog); no marker means an agent item.
# An item's text excludes the markers, so its spec_path never changes. A setup marker is a Human setup checklist: next and runall-start skip the item until Setup done.
# An after marker names jobs on other registered repos' boards (repo:job, space-separated): next, cloud-claim and runall-start skip the item until each is done. ---
FIB = (1, 2, 3, 5, 8, 13)
AFTER_REF = r"[\w./-]+:\d+(?:-[a-z0-9-]+)?"  # one {after} ref: a registered repo's folder or dashboard name, then a job number or id
ITEM_RE = re.compile(r"^- \[( |x)\] (?:\[(\d+|\?)\] )?(.*?)(?: \{#([a-z0-9]{4})\})?(?: \{p:([1-5])\})?(?: \{needs((?: #[a-z0-9]{4})+)\})?"
                     r"(?: \{setup: ([^{}]*)\})?(?: \{after((?: " + AFTER_REF + r")+)\})?(?: \{confirm: ([^{};]*)\})?(?: \{by:(t|back)\})?(?: \{on:(\d{4}-\d{2}-\d{2})\})?(?: → (\d{3,}-[a-z0-9-]+))?(?: <!-- (.*?) -->)?\s*$")
ID_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"
KEEP = object()
ITEM_MAX = 2000  # backlog item text; long enough that a triage merge keeps every original requirement


def clean(text, limit=300):
    return re.sub(r"\s+", " ", str(text).replace("<!--", "").replace("-->", "")).strip()[:limit]


LOOSE_MARK_RE = re.compile(r" \{(?:#[a-z0-9]{4}|p:[1-5]|needs(?: #[a-z0-9]{4})+|setup: [^{}]*|after(?: " + AFTER_REF + r")+|confirm: [^{};]*|by:(?:t|back)|on:\d{4}-\d{2}-\d{2})\}| → \d{3,}-[a-z0-9-]+")
LOOSE_WHY_RE = re.compile(r" <!-- (.*?) -->")


def loose_item(line):
    """ITEM_RE's groups for a backlog line, with the markers in any order: the text ends at the first well-formed marker
    (or the trailing estimate comment) when only markers follow it, else ITEM_RE decides, so prose that mentions marker
    syntax stays text. A repeated {p:N} keeps the lowest N; repeated needs or after markers join. None when it is not an item line.
    The confirm marker's group comes last (after the estimate's reason), so the older positions stay put; repeated confirm
    markers join with ";" (a tag body never holds one), so a second tag on one line is never dropped."""
    m = re.match(r"^- \[( |x)\] (?:\[(\d+|\?)\] )?(.*)$", line)
    if not m:
        return None
    rest = m[3]
    # the estimate comment is the first one with only markers after it, wherever it sits; markers inside it are not markers
    why = next((w for w in LOOSE_WHY_RE.finditer(rest) if not LOOSE_MARK_RE.sub("", rest[w.end():]).strip()), None)
    body = rest[:why.start()] + rest[why.end():] if why else rest
    cut = LOOSE_MARK_RE.search(body)
    text, tail = (body[:cut.start()], body[cut.start():]) if cut else (body, "")
    if LOOSE_MARK_RE.sub("", tail).strip():
        if not (g := ITEM_RE.match(line)):  # prose after a marker-like mention: the text keeps it
            return None
        gs = g.groups()
        return gs[:8] + gs[9:] + gs[8:9]  # ITEM_RE's confirm group sits after {after}; loose_item returns it last
    one = lambda pat: (re.search(pat, tail) or [None, None])[1]
    prios = re.findall(r" \{p:([1-5])\}", tail)
    needs = "".join(re.findall(r" \{needs((?: #[a-z0-9]{4})+)\}", tail))
    after = "".join(re.findall(r" \{after((?: " + AFTER_REF + r")+)\}", tail))
    return (m[1], m[2], text, one(r" \{#([a-z0-9]{4})\}"), min(prios) if prios else None, needs or None,
            one(r" \{setup: ([^{}]*)\}"), after or None, one(r" \{by:(t|back)\}"), one(r" \{on:(\d{4}-\d{2}-\d{2})\}"), (re.search(r" → (\d{3,}-[a-z0-9-]+)", re.sub(r" \{(?:setup|confirm): [^{}]*\}", "", tail)) or [None, None])[1], why[1] if why else None,
            ";".join(re.findall(r" \{confirm: ([^{};]*)\}", tail)) or None)


def read_backlog(root):
    """(lines, items). Items remember their line so writes leave headings and notes alone."""
    path = Path(root) / "backlog.md"
    lines = path.read_text().splitlines() if path.exists() else ["# Backlog"]
    items = []
    for n, line in enumerate(lines):
        if g := loose_item(line):
            done, pts, text, item_id, prio, needs, setup, after, by, added, job, why, confirm = g
            items.append({"index": len(items), "line": n, "done": done == "x",
                          "points": int(pts) if pts and pts.isdigit() else None, "text": text.strip(), "why": why, "job": job,
                          "id": item_id, "priority": int(prio) if prio else None, "needs": needs.replace("#", "").split() if needs else [],
                          "setup": [s.strip() for s in setup.split(";") if s.strip()] if setup else [],
                          "after": list(dict.fromkeys(after.split())) if after else [], "by": by, "added": added,
                          "confirm": [c.strip() for c in (confirm or "").split(";") if c.strip()]})
    return lines, items


def format_item(item):
    return (f"- [{'x' if item['done'] else ' '}] " + (f"[{item['points']}] " if item["points"] else "") + item["text"]
            + (f" {{#{item['id']}}}" if item.get("id") else "")
            + (f" {{p:{item['priority']}}}" if item.get("priority") else "")
            + (" {needs " + " ".join(f"#{n}" for n in item["needs"]) + "}" if item.get("needs") else "")
            + (" {setup: " + "; ".join(item["setup"]) + "}" if item.get("setup") else "")
            + (" {after " + " ".join(item["after"]) + "}" if item.get("after") else "")
            + "".join(f" {{confirm: {c}}}" for c in item.get("confirm") or [])
            + (f" {{by:{item['by']}}}" if item.get("by") else "")
            + (f" {{on:{item['added']}}}" if item.get("added") else "")
            + (f" → {item['job']}" if item["job"] else "") + (f" <!-- {item['why']} -->" if item["why"] else ""))


def item_feature(item):
    """A claimed item's feature text: its text, plus its {confirm:} marker when it has one (job 3087), so the job's
    feature.md carries the unanswered tag and confirm-answer fills it there too."""
    return item["text"] + "".join(f" {{confirm: {c}}}" for c in item.get("confirm") or [])


def new_item_id(items):
    """4 random [a-z0-9] chars that no item in `items` carries as its id."""
    taken = {i.get("id") for i in items}
    while (new := "".join(secrets.choice(ID_CHARS) for _ in range(4))) in taken:
        pass
    return new


def waiting_on(item, items, board):
    """What still blocks item, in this order. First the ids in its needs whose line is open, or is claimed by a job whose
    board stage is not done or aborted (an id no line carries, a closed line with no job, or a job missing from the board
    does not block). Then each {after repo:job} ref that after_blocks, as written. Then REQUEUE_LOOP while requeue_loop
    holds it. wait_label names each one."""
    out = []
    if item["needs"]:  # most items: skip building the board's stage map
        stage = {j.get("id"): j.get("stage") for j in board.get("jobs") or []}
        blocks = lambda i: not i["done"] or (i["job"] in stage and stage[i["job"]] not in ("done", "aborted"))
        out = [n for n in item["needs"] if any(i["id"] == n and blocks(i) for i in items)]
    return out + [a for a in item.get("after") or [] if after_blocks(a)] + requeue_loop(item, board)


def after_blocks(ref):
    """False only once the job a cross-repo {after repo:job} ref names is done on its own board. repo is a registered
    project's folder or dashboard name (projects(), any case); job is its full id, or a number equal to the id's leading
    number. An unregistered repo, an unreadable board, a job that board does not list, or one in any other stage (aborted
    too: what the item waits on never landed) blocks, so a typo shows on the dashboard instead of claiming early."""
    repo, _, job = ref.rpartition(":")
    path = next((p for name, p in projects().items() if repo.casefold() in (name.casefold(), p.name.casefold())), None)
    if path is None:
        return True
    try:
        jobs = read_board(path / "scrum").get("jobs") or []
    except (SystemExit, OSError, AttributeError):  # read_board exits on bad JSON; a non-dict board has no .get
        return True
    num = lambda i: int(m[1]) if (m := re.match(r"(\d+)(?:-|$)", str(i))) else None
    same = (lambda i: i == job) if "-" in job else (lambda i: num(i) == int(job))
    return not any(isinstance(j, dict) and same(j.get("id")) and j.get("stage") == "done" for j in jobs)


LOOP_CLAIMS, LOOP_HOURS = 3, 24  # requeue_loop: this many requeue aborts in a row, spanning at most this many hours, hold an item
REQUEUE_LOOP = "requeue loop"  # requeue_loop's waits entry; wait_label and the dashboard's needsTag name it


def requeue_loop(item, board):
    """[REQUEUE_LOOP] while an open item's last LOOP_CLAIMS claims were all requeue aborts within LOOP_HOURS, else [].
    Its claims are the board jobs titled short_title of its text, in board order. All of them must be aborted with a
    "requeue:" reason, their updatedAt span at most LOOP_HOURS, and the newest must have put back this very line (its
    `requeued` equals item_key(item)). There is no expiry: it holds until Trevor edits the text or adds a needs or after
    marker, which changes item_key. A newest job from before requeue_job recorded `requeued` never holds."""
    if item["done"]:
        return []
    title = short_title(item["text"])
    last = [j for j in board.get("jobs") or [] if isinstance(j, dict) and j.get("title") == title][-LOOP_CLAIMS:]
    if len(last) < LOOP_CLAIMS or last[-1].get("requeued") != item_key(item) \
            or not all(j.get("stage") == "aborted" and str(j.get("reason") or "").startswith("requeue:") for j in last):
        return []
    try:
        at = [datetime.fromisoformat(j["updatedAt"]) for j in last]
        return [REQUEUE_LOOP] if max(at) - min(at) <= timedelta(hours=LOOP_HOURS) else []
    except (KeyError, TypeError, ValueError):  # a missing or unreadable time, or naive and aware ones mixed
        return []


def wait_label(wait):
    """One waiting_on entry as words: #<id> for a needs id, "<repo> job <job>" for an after ref, and what to do for
    REQUEUE_LOOP."""
    if wait == REQUEUE_LOOP:
        return f"an edit: its last {LOOP_CLAIMS} claims were requeue aborts within {LOOP_HOURS} h"
    repo, colon, job = wait.rpartition(":")
    return f"{repo} job {job}" if colon else f"#{wait}"


def origin_open(item, board):
    """The id in the trailing " (from <id>)" of item's text when that board job exists and is not done or aborted, else None.
    A follow-up waits for its origin to merge; a missing, done or aborted origin does not block."""
    m = re.search(r"[ \t]\(from (\d+-[\w-]+)\)\s*\Z", item["text"])
    if m and any(j.get("id") == m[1] and j.get("stage") not in ("done", "aborted") for j in board.get("jobs") or []):
        return m[1]
    return None


def setup_steps(raw):
    """A Human setup checklist "step; step" as its list of steps: split on ";", braces removed, trimmed, empties dropped.
    Raises when no step is left or the checklist would not fit on one backlog line."""
    steps = [s for s in (clean(part.replace("{", "").replace("}", ""), None) for part in str(raw or "").split(";")) if s]
    if not steps:
        raise SystemExit("setup checklist is empty")
    if len("; ".join(steps)) > ITEM_MAX:
        raise SystemExit(f"setup checklist is longer than {ITEM_MAX} characters")
    return steps


def write_backlog(root, lines):
    (Path(root) / "backlog.md").write_text("\n".join(lines) + "\n")


def backlog_items(root):
    items = read_backlog(root)[1]
    try:
        board = read_board(root)
    except SystemExit:  # a broken board.json must not break the backlog list; waits then only counts open lines
        board = {"jobs": []}
    # a done line waits on nothing: skip its needs and {after} refs, which would read other boards
    return [{k: v for k, v in item.items() if k != "line"} | {"waits": [] if item["done"] else waiting_on(item, items, board)}
            for item in items]


def pick(items, index):
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(items):
        raise SystemExit(f"no backlog item {index!r}")
    return items[index]


FLAG_HINT = 'flags go before -- (backlog-add --priority 3 -- "item text")'
# An item saying an art job must make its input first (billmeez #g5lj, job 1319: claimed with no {setup:}, the builder stopped BUILDER_BLOCKED twice)
ART_FIRST_RE = re.compile(r"\b(?:edit|photo|vector|reel|animation)\b[^.;]{0,30}\bjob (?:makes|must make|first makes)\b", re.I)


def flag_item(text) -> bool:
    """A backlog item whose cleaned text starts with `--` is a flag passed as the item (job 1414: argparse keeps a quoted
    "--priority 3" as a positional, and cmd_next claimed that line as a job four times); it is never saved or claimed."""
    return clean(text, ITEM_MAX).startswith("--")


def check_priority(priority):
    if priority is not None and (isinstance(priority, bool) or not isinstance(priority, int) or not 1 <= priority <= 5):
        raise SystemExit(f"priority must be 1-5 or null, got {priority!r}")


def priority_key(item) -> float:
    """sorted() key: highest priority first, unmarked items between p2 and p3; sorted is stable, so ties keep file order."""
    return -(item.get("priority") or 2.5)


def source_priority(by, n, critical=False, current=None):
    """The priority an item may hold given its source: a back item 1; Trevor's item 4, or 5 when n or current is 5;
    an agent item min(n, 3) (None stays None), or 5 when critical (the lane passes that after jev-gate.py critical)."""
    if by == "back":
        return 1
    if by == "t":
        return 5 if 5 in (n, current) else 4
    return 5 if critical else None if n is None else min(n, 3)


def check_source(by, priority, top, critical):
    """Refuse the add flags that cannot go together."""
    if top and priority is not None:
        raise SystemExit("--top and --priority cannot be combined")
    if by == "back" and (top or priority is not None):
        raise SystemExit("--back cannot be combined with --top or --priority")
    if critical and (by or top):
        raise SystemExit("--critical is only for agent items")


def check_points(points):
    if points is not None and (isinstance(points, bool) or points not in FIB):
        raise SystemExit(f"points must be one of {FIB} or null, got {points!r}")


FROM_JOB_RE = re.compile(r"[ \t]\(from \d+-[\w-]+\)")


def held_from_prefix(items, text):
    """True when an open or claimed (`→ <job>`) item's text starts with `text` up to and including its last
    ` (from <job id>)` (job 1726: a resumed job re-filing its follow-ups). False when text has no such suffix."""
    t = unmarked(clean(text or "", ITEM_MAX))
    ms = list(FROM_JOB_RE.finditer(t))
    if not ms:
        return False
    key = t[:ms[-1].end()]
    return any(unmarked(i["text"]).startswith(key) for i in items if not i["done"] or i["job"])


LINT_CHECK_RE = re.compile(r"check[:-]file-size|\b1500[- ](?:lines?|limit)\b")
FROM_END_RE = re.compile(r"\((?:pre-existing, )?from \d+-[\w-]+\)\s*$")


def file_size_keys(text):
    """{"file-size"} when text names the file-size lint check in any form (`check:file-size`, `check-file-size`,
    `1500 lines`, `1500-line`, `1500 limit`), else an empty set (job 2606: every form is one check)."""
    return {"file-size"} if LINT_CHECK_RE.search(text or "") else set()


def source_names(text):
    """Base names of the non-test repo files a backlog text names (a test file is never the held work)."""
    out = set()
    for p in SIMPLE_PATH_RE.findall(text):
        base = p.rsplit("/", 1)[-1]
        if not (p.startswith("tests/") or "/tests/" in p or base.startswith("test_") or re.search(r"[._](?:test|spec)\.", base)
                or re.search(r"_test\.\w+$", base)):
            out.add(base)
    return out


def held_same_work(items, text, board):
    """True when text ends `(from <job id>)` or `(pre-existing, from <job id>)` and an open item, or one claimed by a job
    not done or aborted, names a source file this text names and the file-size check (job 2575: cloud follow-ups re-filing
    held split work; job 2606: any spelling of that check, `file_size_keys`)."""
    t = clean(text or "", ITEM_MAX)
    if not FROM_END_RE.search(t):
        return False
    files, lint = source_names(t), file_size_keys(t)
    if not files or not lint:
        return False
    stage = {j.get("id"): j.get("stage") for j in board.get("jobs") or []}
    for i in items:
        if i["done"] and not (i["job"] in stage and stage[i["job"]] not in ("done", "aborted")):
            continue
        if files & source_names(i["text"]) and lint & file_size_keys(i["text"]):
            return True
    return False


MAIN_RED_RE = re.compile(r"\bfails? on (?:main|master|origin/main|the default branch)\b", re.I)
FAILS_ON_RE = re.compile(r"\bfails? on\b", re.I)


def held_main_red(items, text, board):
    """True when text says `fails on main` (or `fail on` the default branch) and its first repo path (SIMPLE_PATH_RE
    stops before any `:<line>`) is named beside `fails on` by an open item or by a claimed item whose `-> <job>` is on
    the board and not done or aborted (job 2965: a main-red test filed again while its first item's job was in flight)."""
    t = clean(text or "", ITEM_MAX)
    paths = SIMPLE_PATH_RE.findall(t)
    if not MAIN_RED_RE.search(t) or not paths:
        return False
    stage = {j.get("id"): j.get("stage") for j in board.get("jobs") or []}
    for i in items:
        if i["done"] and not (i["job"] in stage and stage[i["job"]] not in ("done", "aborted")):
            continue
        if FAILS_ON_RE.search(i["text"]) and paths[0] in SIMPLE_PATH_RE.findall(i["text"]):
            return True
    return False


def check_item_length(text):
    """Refuse item text over ITEM_MAX: clean() would cut the end, which is where the inline Lane: and Complex: clauses sit."""
    n = len(clean(text, None))
    if n > ITEM_MAX:
        raise SystemExit(f"backlog item text is {n} characters, over the {ITEM_MAX} cap; shorten it")


def backlog_op(root, op, index=None, text=None, points=KEEP, delta=0, setup=None, to=None, priority=None, top=False,
               by=None, critical=False, unless_open=None, id=None, later_of=None,
               unless_any: str | None = None):
    """add / edit / delete / move / setup-done / priority one backlog item under the board lock. Returns the new item list.
    add with unless_open writes nothing and returns None when an open item's text contains it.
    add with unless_any does the same when any item's text contains it, open, claimed or ticked.
    add also writes nothing and returns None when an open or claimed item holds its text up to ` (from <job id>)`.
    add of a `fails on main` item writes nothing and returns None when an open or in-flight claimed item names its first repo path beside `fails on` (held_main_red).
    add's setup ("step; step") parks the new item behind a Human setup checklist; setup-done removes that marker.
    add with top inserts the item above the first item line with {p:5}, so next claims it first (newest top wins).
    add's by ("t", "back" or None = agent; top implies "t") and critical set the priority through source_priority.
    edit finds the item by index, or by id (4-char {#id}, open items only, index ignored) on the file read under the lock.
    priority finds the open item by its {#id} on the freshly read file and only raises: it writes {p:priority} when that is
    above the current priority (unmarked counts as 2.5, as priority_key does), else changes nothing.
    add's id (4 [a-z0-9] chars the caller already told someone) is used instead of a fresh one.
    add's later_of (a job id) also appends the new {#id} to the {needs} of every open item that needs the id of the item
    whose `→ <job id>` suffix is that job (open or closed), in the same write; nothing changes when no such item exists."""
    with locked_board(root) as board:
        lines, items = read_backlog(root)
        if op == "add":
            if not clean(text or ""):
                raise SystemExit("backlog item text is empty")
            check_item_length(text)
            if unless_open and any(unless_open in i["text"] for i in items if not i["done"]):
                return None
            if unless_any and any(unless_any in i["text"] for i in items):
                return None
            if held_from_prefix(items, text) or held_same_work(items, unmarked(text), board):  # never the twin's file names
                return None
            if held_main_red(items, text, board):
                return None
            if points is not KEEP:
                check_points(points)
            check_priority(priority)
            check_source(by, priority, top, critical)
            by = "t" if top else by
            new_id = id or new_item_id(items)
            line = format_item({"done": False, "points": None if points is KEEP else points,
                                "priority": source_priority(by, 5 if top else priority, critical),
                                "text": clean(text, ITEM_MAX), "job": None, "why": None,
                                "setup": None if setup is None else setup_steps(setup), "by": by, "id": new_id,
                                "added": datetime.now(timezone.utc).strftime("%Y-%m-%d")})
            own = next((i["id"] for i in items if later_of and i["job"] == later_of and i["id"]), None)
            for dep in items:
                if own and not dep["done"] and own in dep["needs"] and new_id not in dep["needs"]:
                    dep["needs"] = dep["needs"] + [new_id]
                    lines[dep["line"]] = format_item(dep)
            if top and items:
                lines.insert(items[0]["line"], line)
            else:
                lines.append(line)
        elif op == "edit":
            if id is None:
                item = pick(items, index)
            else:  # by {#id} on the file read under the lock, so a shifted list never hits the wrong item
                item = next((i for i in items if isinstance(id, str) and i["id"] == id and not i["done"]), None)
                if item is None:
                    raise SystemExit(f"no open backlog item with id {id!r}")
            old = item["text"]
            if text is not None:
                if not clean(text):
                    raise SystemExit("backlog item text is empty")
                check_item_length(text)
                item["text"] = clean(text, ITEM_MAX)
            if points is not KEEP:
                check_points(points)
                item["points"] = points
            lines[item["line"]] = format_item(item)
            if item["text"] != old:
                drop_spec(root, old, items)
        elif op == "delete":
            item = pick(items, index)
            del lines[item["line"]]
            drop_spec(root, item["text"], [i for i in items if i is not item])
        elif op == "move" and to is not None:
            # Take item `to`'s place: lands after it when moving down, before it when moving up (top, bottom, drag).
            a, b = pick(items, index), pick(items, to)
            lines.insert(b["line"], lines.pop(a["line"]))
        elif op == "move":
            a = pick(items, index)
            # Swap with the nearest open item that way; finished items are hidden in the dashboard.
            step = range(index - 1, -1, -1) if delta == -1 else range(index + 1, len(items)) if delta == 1 else []
            b = next((items[j] for j in step if not items[j]["done"]), None)
            if b:
                lines[a["line"]], lines[b["line"]] = lines[b["line"]], lines[a["line"]]
        elif op == "setup-done":
            item = pick(items, index)
            if item["done"] or not item["setup"]:
                raise SystemExit(f"backlog item {index} has no Human setup")
            line = lines[item["line"]]
            if (ITEM_RE.match(line) or [None] * 4)[3] != item["text"]:
                line = format_item(item)  # out-of-order markers: rewrite in order first
            m = ITEM_RE.match(line)  # cut just the marker, so the rest of the line stays byte for byte
            line = line[:m.start(7) - len(" {setup: ")] + line[m.end(7) + 1:]
            if "close it by hand" in item["text"].lower() and line.startswith("- [ ] "):
                line = "- [x] " + line[6:]  # a no-code gate: closed, never claimed, so its {needs} items release
            lines[item["line"]] = line
        elif op == "priority":
            if priority is None:
                raise SystemExit("priority must be 1-5")
            check_priority(priority)
            item = next((i for i in items if isinstance(id, str) and i["id"] == id and not i["done"]), None)
            if item is None:
                raise SystemExit(f"no open backlog item with id {id!r}")
            if -priority >= priority_key(item):
                return backlog_items(root)
            line = lines[item["line"]]
            if (ITEM_RE.match(line) or [None] * 4)[3] != item["text"]:
                line = format_item(item)  # out-of-order markers: rewrite in order first
            m = ITEM_RE.match(line)  # splice just the marker, so the rest of the line stays byte for byte
            start, end = m.span(5) if m.group(5) else (m.end(4) + 1, m.end(4) + 1)  # after the "}" of {#id}
            lines[item["line"]] = line[:start] + (str(priority) if m.group(5) else f" {{p:{priority}}}") + line[end:]
        else:
            raise SystemExit(f"unknown backlog op {op!r}")
        write_backlog(root, lines)
    if op in ("add", "edit") and CONFIRM_RE.search(text or ""):  # job 3087: a new {confirm:} tag raises its card now
        confirm_scan_quiet(root)
    return backlog_items(root)


def backlog_set_estimate(root, text, points, why):
    """Fill in the AI estimate for the first open, unestimated item with this text. False if it's gone or set."""
    check_points(points)
    with locked_board(root):
        lines, items = read_backlog(root)
        for item in items:
            if not item["done"] and item["points"] is None and item["text"] == text:
                item["points"], item["why"] = points, clean(why or "") or None
                lines[item["line"]] = format_item(item)
                write_backlog(root, lines)
                return True
    return False


def jev_gate():
    """jev-gate.py as a module: its name has a hyphen, so no plain import."""
    spec = importlib.util.spec_from_file_location("jev_gate", Path(__file__).resolve().with_name("jev-gate.py"))
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate


def cmd_rank_backlog(root, all_items=False) -> dict:
    """Rate open backlog items with jev-gate's rank step (unmarked ones, or every one with all_items) outside the lock,
    plus its critical step for an agent item whose text starts with "Critical:"; back items get no Jev call. Then, under
    one lock, re-read backlog.md and write source_priority on the first open item with the same text and source (and
    still unmarked without all_items), only when it changed. A none rank, or an item gone or edited meanwhile, is left
    byte for byte."""
    gate = jev_gate()
    log = Path(root) / "jev.log"
    items = [i for i in read_backlog(root)[1] if not i["done"]]
    picked = [i for i in items if all_items or i["priority"] is None]
    todo = [(i["text"], i["by"]) for i in picked if i["by"] != "back"]

    def rate(text, by):
        decision = gate.run("rank", lambda asked: gate.rank_ticket(text, Path(root), asked), log)
        if not (m := re.fullmatch(r"p([1-5]) \S+", decision)):
            return None
        critical = by is None and text.startswith("Critical:") and gate.run(
            "critical", lambda asked: gate.critical_ticket(text, asked), log) == "critical"
        return int(m[1]), critical

    with ThreadPoolExecutor(max_workers=8 if all_items else 1) as pool:  # 1 worker keeps the one-off run in file order
        ranks = list(pool.map(lambda t: rate(*t), todo))
    rated = [(text, by, r) for (text, by), r in zip(todo, ranks) if r]
    rated += [(i["text"], "back", None) for i in picked if i["by"] == "back"]
    written = 0
    if rated:
        with locked_board(root):
            lines, now_items = read_backlog(root)
            used, changed = set(), False
            for text, by, r in rated:
                item = next((i for i in now_items if not i["done"] and i["index"] not in used and i["text"] == text
                             and i["by"] == by and (all_items or i["priority"] is None)), None)
                if item is None:
                    continue
                used.add(item["index"])
                written += by != "back"
                n, critical = r or (None, False)
                new = source_priority(by, n, critical, item["priority"])
                if new != item["priority"]:
                    item["priority"] = new
                    lines[item["line"]] = format_item(item)
                    changed = True
            if changed:
                write_backlog(root, lines)
    return {"rated": written, "unrated": len(todo) - written, "skipped": len(items) - len(todo)}


def text_key(text):
    """The first 12 hex chars of text's sha1: spec_path's file name and item_key's value."""
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def item_key(item):
    """text_key of a backlog item's text plus its needs and after markers: what Trevor's edit changes, while an
    estimate, a priority or Setup done does not. requeue_job records it as `requeued`; requeue_loop compares it."""
    return text_key(" ".join([item["text"], *(f"#{n}" for n in item.get("needs") or []), *(item.get("after") or [])]))


def spec_path(root, text):
    """Where a backlog item's pre-written spec waits, keyed by its stored text."""
    return Path(root) / "backlog-specs" / (text_key(text) + ".md")


def drop_spec(root, text, items):
    """Delete the item's pre-written spec unless an open item in `items` (the list after the change) still has this
    text. A missing file or folder is a no-op. Caller holds the lock."""
    if not any(not i["done"] and i["text"] == text for i in items):
        spec_path(root, text).unlink(missing_ok=True)


def spec_stale(root, spec):
    """True when `git log origin/<default> --since=<spec mtime>` in the repo above root lists a commit touching a backticked
    path under the spec's `## Likely files`: the change may already have shipped. Any git failure or no such path: False."""
    paths = sorted(likely_files(spec.read_text(encoding="utf-8", errors="replace")))
    if not paths:
        return False
    repo = Path(root).parent
    try:
        ref = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").decode().strip()
    except (ValueError, OSError, subprocess.SubprocessError):
        ref = "origin/main"
    try:
        out = _git(repo, "log", "--format=%H", f"--since={int(spec.stat().st_mtime)}", ref, "--", *paths)
    except (ValueError, OSError, subprocess.SubprocessError):
        return False
    return bool(out.strip())


def take_spec(root, text, job_id):
    """Move the item's pre-written spec, if any, to the new job's spec.md. Caller holds the lock. A spec whose Likely files
    gained a commit on the default branch since it was written is dropped instead (spec_stale), so the spec writer writes a fresh one."""
    src = spec_path(root, text)
    if src.is_file():
        if spec_stale(root, src):
            src.unlink()
            return
        dst = Path(root) / "jobs" / job_id / "spec.md"
        os.replace(src, dst)
        os.utime(dst)  # os.replace keeps the triager's mtime; _timing_row starts Queue at spec.md's, so stamp the take time


E2E_FULL_MAIN = "E2E full suite on main"


def e2e_full_names_test(seen, spec, line=None, title=None):
    """True when seen names a failing test of spec: `<file>:<line>` (the line not followed by a digit, so :47 never
    matches :470; a directory prefix must be a path suffix of spec's directory) or, when title is given, the test title. The spec path alone never counts."""
    base = re.escape(Path(spec).name)
    spec_dirs = [d for d in Path(spec).parent.parts if d not in (".", "/")]
    if line is not None:
        for m in re.finditer(rf"(?<![\w.-])((?:/?[\w.-]+/)*){base}:{int(line)}(?!\d)", seen):
            seen_dirs = [d for d in m.group(1).split("/") if d and d != "."]
            # a directory prefix in seen must be a path suffix of spec's directory (a bare spec has none to compare)
            # (an absolute path in seen is longer than spec's directory: spec's directory then ends it)
            n = min(len(seen_dirs), len(spec_dirs))
            if n == 0 or spec_dirs[len(spec_dirs) - n:] == seen_dirs[len(seen_dirs) - n:]:
                return True
    return bool(title) and str(title) in seen


def e2e_full_duplicate(board, jobs_dir, text, job_id):
    """The id of another live board job (not job_id, nor job_id's parent; stage not done or aborted) whose title or
    feature.md names a failing test of text (`<spec file>:<line>`, never the spec path alone), when text starts with
    E2E_FULL_MAIN; else None. The same test as serve.py e2e_full_owned, run at claim time (job 1301). Caller holds the lock."""
    text = str(text or "").lstrip()
    if not text.startswith(E2E_FULL_MAIN):
        return None
    tests = [(m[1], int(m[2])) for m in re.finditer(r"([\w.-]+\.spec\.ts):(\d+)", text)]
    if not tests:
        return None
    jobs = [j for j in board.get("jobs") or [] if isinstance(j, dict)]
    parent = next((j.get("parent") for j in jobs if j.get("id") == job_id), None)
    for job in jobs:
        if job.get("id") in (job_id, parent) or job.get("stage") in ("done", "aborted"):
            continue
        seen = str(job.get("title") or "")
        try:
            seen += "\n" + (Path(jobs_dir) / str(job.get("id")) / "feature.md").read_text(errors="replace")
        except OSError:
            pass
        if any(e2e_full_names_test(seen, spec, line) for spec, line in tests):
            return job.get("id")
    return None


def claim_item(lines, item, job_id):
    """Mark one backlog item claimed by job_id in lines. Caller holds the lock and writes the backlog once."""
    item["done"], item["job"] = True, job_id
    lines[item["line"]] = format_item(item)


def cmd_next(root, index=None, shop=None):
    """Claim the highest-priority open backlog item (or item `index`) as a new job, under the lock, so no two sessions share one.
    Cool-down refuses the automatic claim (no index), and so does finish_first, except that a hold finish_first(light=True)
    does not repeat (job 3171) still claims the first line that is not heavy_job; an explicit index is Trevor's Run now
    and still claims. `shop` (serve.py's shop_tick, a claim for the shop Mac) is a predicate the automatic pick must
    also pass; neither cool-down nor finish_first refuses it (the shop runs on its own CPU and e2e.lock), and the job is started_by shop.
    Without `shop` and index, while heavy_cap_reason(root) holds, a heavy line (heavy_job) is skipped for the shop Mac (job 1314)."""
    if index is None and shop is None and cooling_down():
        raise SystemExit(COOLING_CLAIM)
    hold = index is None and shop is None and finish_first(root)
    refusal = f"{hold}: no new backlog claim. It claims again once that job moves on."
    if hold and finish_first(root, light=True):
        raise SystemExit(refusal)
    with locked_board(root) as board:
        lines, items = read_backlog(root)
        # job 1314: heavy lines wait for the shop Mac; job 3171: a hold that passes light claims skips them too
        capped = index is None and shop is None and (hold or heavy_cap_reason(root))
        if index is None:
            item = next((i for i in sorted(items, key=priority_key) if not i["done"] and not i["setup"] and not flag_item(i["text"])
                         and auto_claim_ok(root, i["text"])
                         and not waiting_on(i, items, board) and not origin_open(i, board)
                         and (shop is None or shop(i)) and not (capped and heavy_job(root, i))), None)
            if item is None:
                if hold:
                    raise SystemExit(refusal)
                return {"id": None, "feature": None}
        else:
            item = pick(items, index)
            if item["done"]:
                raise SystemExit(f"backlog item {index} is already claimed")
            if flag_item(item["text"]):
                raise SystemExit(f"backlog item {index} is only a flag ({item['text']!r}), not work: {FLAG_HINT}")
            if item["setup"]:
                raise SystemExit(f"backlog item {index} waits on Human setup")
            if waits := waiting_on(item, items, board):
                raise SystemExit(f"backlog item {index} waits on " + ", ".join(map(wait_label, waits)))
            if origin := origin_open(item, board):
                raise SystemExit(f"backlog item {index} waits on job {origin}")
        job_id = add_job(root, board, short_title(item["text"]),
                         started_by="hand" if index is not None else "runall" if shop is None else "shop")
        take_spec(root, item["text"], job_id)
        claim_item(lines, item, job_id)
        write_backlog(root, lines)
        if twin := e2e_full_duplicate(board, Path(root) / "jobs", item["text"], job_id):
            abort_job(root, find(board, job_id), False, f"duplicate of {twin}")  # job 1301: the line stays claimed
            return {"id": None, "feature": None}
        return {"id": job_id, "feature": item_feature(item), "points": item["points"]}


def cmd_cloud_claim(root, n, skip=None, plain=False) -> dict:
    """Claim up to n open backlog items for cloud sessions, in priority order (priority_key), under one lock and one backlog write.
    An item is skipped (left open) when it waits (waiting_on: a needs or after marker, or the requeue loop guard) or on Human
    setup, when skip(item) is true (serve.py offload_tick: a digest item, `Runs on: main`, a main-only term; no I/O
    beyond reading its spec, it runs under the lock), pins `Lane: bigboy` (job 2486: header_in over feature_text(item
    text), else over its pre-written spec, as job_lane reads feature.md then spec.md; left for the local planner, it
    reserves no files and takes no cloudSpec slot) or `Lane: task` (job 2976: the Lilguy lane runs only on the main
    Mac, reserving nothing), needs_live_chat (job 3290, reserving nothing), has no pre-written spec with readable Likely files,
    or shares a Likely file with an item claimed in this call or with a board job in stage cloud or build, or in stage spec
    carrying cloudClaim (claimed here, not yet moved to cloud). Such a job with no readable Likely files may touch
    anything, so it blocks every item, except (job 2131) a cloudSpec job (its spec is still being written in the cloud)
    and a shop job (its spec.md stays on the shop Mac): each blocks only its own item.
    With plain (serve.py offload_tick, job 2131), an item with no pre-written spec file is claimed too, marked
    cloudSpec, when no cloudSpec job without Likely files is in flight and none was claimed in this call, and no path
    its text names (prose_paths) is taken; the cloud session writes its spec and checks it with held_clash."""
    if n < 1:
        raise SystemExit("N must be at least 1")
    tracked = git_tracked(Path(root).parent) if plain else []  # read once, before the lock (job 2224)
    with locked_board(root) as board:
        lines, items = read_backlog(root)
        taken, blocked_all, writing = set(), False, False
        for job in board["jobs"]:
            if job.get("stage") in ("cloud", "build") or (job.get("stage") == "spec" and job.get("cloudClaim")):
                spec = Path(root) / "jobs" / job.get("id", "") / "spec.md"
                files = likely_files(spec.read_text(encoding="utf-8")) if spec.is_file() else set()
                writing |= not files and bool(job.get("cloudSpec"))
                blocked_all |= not files and not job.get("cloudSpec") and not job.get("shop")
                taken |= files
        if plain:  # job 2172: a job held at home (needs-human with a worktree, a local spec or build) holds its files too
            for job in board["jobs"]:
                if job.get("stage") not in ("done", "aborted", "waiting") and (
                        job.get("stage") in ("spec", "build", "cloud") or job.get("worktree")):
                    taken |= child_files(Path(root) / "jobs", job.get("id", ""))
        claimed = []
        for item in sorted(items, key=priority_key):
            if blocked_all or len(claimed) >= n:
                break
            if item["done"] or item["setup"] or waiting_on(item, items, board) or origin_open(item, board):
                continue
            if skip is not None and skip(item):
                continue
            spec = spec_path(root, item["text"])
            text = spec.read_text(encoding="utf-8") if spec.is_file() else ""
            if (header_in(feature_text(item["text"]), "Lane", LANES) or header_in(text, "Lane", LANES)) in ("bigboy", "task"):
                continue  # job 2486: no planner in the cloud; a local run claims it and splits it; job 2976: a task runs on the main Mac
            if needs_live_chat(feature_text(item["text"])):  # job 3290: a cloud session has no chat
                continue
            files = likely_files(text) if spec.is_file() else set()
            bare = plain and not spec.is_file() and not writing  # job 2131: the cloud writes its spec
            named = ({full_path(Path(root).parent, p, tracked) for p in prose_paths(item["text"]) if "/" in p}
                     | bare_name_paths(item["text"], tracked)) if bare else set()
            if not (files or bare) or files & taken or shared_files(named, taken):
                continue
            job_id = add_job(root, board, short_title(item["text"]), started_by="serve")
            board["jobs"][-1]["cloudClaim"] = True  # keeps its files reserved until the dispatcher moves it to stage cloud
            if bare:
                board["jobs"][-1]["cloudSpec"] = True  # one at a time; held_section lists what jobs here hold for it
                writing = True
            take_spec(root, item["text"], job_id)
            claim_item(lines, item, job_id)
            taken |= files | named
            claimed.append({"id": job_id, "feature": item_feature(item)})
        if claimed:
            write_backlog(root, lines)
        return {"claimed": claimed}


HELD_HEADING = "## Held files"
HELD_LINE_RE = re.compile(r"^- `([^`\s]+)` \(job ([^)\s]+)\)[ \t]*$", re.M)


def held_section(root, job_id) -> str:
    """The `## Held files` section serve.py offload_tick appends to a cloudSpec job's feature text (job 2131): one
    `- `<path>` (job <id>)` line per child_files path of every other board job not done, aborted or waiting that is in
    stage spec, build or cloud or has a worktree. '' for a job without cloudSpec, or when no job holds a file."""
    jobs = read_board(root).get("jobs") or []
    if not any(j.get("id") == job_id and j.get("cloudSpec") for j in jobs):
        return ""
    held = [f"- `{p}` (job {j['id']})\n" for j in jobs
            if j.get("id") != job_id and j.get("stage") not in ("done", "aborted", "waiting")
            and (j.get("stage") in ("spec", "build", "cloud") or j.get("worktree"))
            for p in sorted(child_files(Path(root) / "jobs", j["id"]))]
    return (f"{HELD_HEADING}\n\nFiles other jobs held when this job was claimed (job 2131): not part of the request. "
            "`board.py held-clash` reads them once spec.md is written.\n\n" + "".join(held)) if held else ""


def drop_held(text) -> str:
    """text without its `## Held files` section (up to the next `## ` heading)."""
    return re.sub(rf"\n*^{HELD_HEADING}[^\n]*\n.*?(?=^## |\Z)", "\n", text, flags=re.M | re.S)


def held_clash(root, job_id) -> str | None:
    """For a cloud session's job (job 2131): None when spec.md's files (text_files with spec=True, its own copy of the
    Held files list dropped, test paths never clashing) share none with a path feature.md's `## Held files` names;
    else the `requeue: depends on jobs <ids>: Likely files overlap <paths>` reason, whose requeue waits on those jobs
    (requeue_after). A missing feature.md, spec.md or section is None."""
    folder = Path(root) / "jobs" / check_id(job_id)
    try:
        held = md_section((folder / "feature.md").read_text(encoding="utf-8", errors="replace"), "Held files") or ""
        spec = drop_held((folder / "spec.md").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    files = {p for p in text_files(Path(root).parent, spec, spec=True) if not is_test_path(p)}
    clash = {(path, holder) for path, holder in HELD_LINE_RE.findall(held) if shared_files(files, {path})}
    if not clash:
        return None
    holders = ", ".join(dict.fromkeys(h for _, h in sorted(clash)))
    return f"requeue: depends on jobs {holders}: Likely files overlap {', '.join(sorted({p for p, _ in clash}))}"


def late_clash(root, job_id) -> str | None:
    """For a cloudSpec job home with its spec (job 2139): held_clash checked only the jobs held at the claim, so this
    names the jobs started after it (a higher id number) that are not done, aborted or waiting, are in stage build or
    cloud or have a worktree, and whose child_files share a non-test path with spec.md's files (read as held_clash
    does). Returns the `overlap: jobs <ids> started after the claim: Likely files overlap <paths>` reason as a Blocker
    (.ids the holders, .gate the `overlap:<holder>:<file>` queue gate), `spec.md not home yet` while spec.md is
    missing, and None for a clear spec or a job without cloudSpec."""
    jobs = read_board(root).get("jobs") or []
    if not any(j.get("id") == job_id and j.get("cloudSpec") for j in jobs):
        return None
    jobs_dir = Path(root) / "jobs"
    try:
        spec = drop_held((jobs_dir / check_id(job_id) / "spec.md").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return "spec.md not home yet"
    num = lambda i: int(i.split("-", 1)[0]) if i.split("-", 1)[0].isdigit() else -1
    files = {p for p in text_files(Path(root).parent, spec, spec=True) if not is_test_path(p)}
    clash = {(path, j["id"]) for j in jobs
             if num(j.get("id", "")) > num(job_id) and j.get("stage") not in ("done", "aborted", "waiting")
             and (j.get("stage") in ("build", "cloud") or j.get("worktree"))
             for path in shared_files(files, child_files(jobs_dir, j["id"])) if not is_test_path(path)}
    if not clash:
        return None
    holders = sorted({h for _, h in clash})
    paths = sorted({p for p, _ in clash})
    found = Blocker(f"overlap: jobs {', '.join(holders)} started after the claim: Likely files overlap {', '.join(paths)}",
                    holders)
    found.gate = f"overlap:{holders[0]}:{min(p for p, h in clash if h == holders[0])}"
    return found


def cmd_abort(root, job_id, requeue, reason=None, cascade=False):
    """Mark a job aborted (terminal). Optionally put its full feature text back on the backlog as an open item.
    With cascade, also abort every waiting, needs-human, paused or play-queued job that depends_on an aborted one,
    transitively (a Run-all child is requeued). A CLOSED_DONE reason without requeue also closes the backlog items
    marked possible dupes of this job's item (close_dupes, in abort_job). Returns the aborted ids, the root first."""
    with locked_board(root) as board:
        job = find(board, check_id(job_id))
        if job["stage"] in ("done", "aborted"):
            raise SystemExit(f"job {job_id} is already {job['stage']}")
        abort_job(root, job, requeue, reason or f"Aborted by Trevor {now()}")
        aborted = [job_id]
        if cascade:
            for gone in aborted:  # grows while it runs: each aborted dependent is followed in turn
                for kid in board["jobs"]:
                    if gone in (kid.get("depends_on") or []) and kid["stage"] not in ("done", "aborted") \
                            and (kid["stage"] in ("waiting", "needs-human") or kid.get("paused") or kid.get("play_queued")
                                 or stalled(kid)):
                        abort_job(root, kid, runall_child(board, kid), f"Removed with {job_id}")
                        aborted.append(kid["id"])
    return aborted


def file_features_to(root, job_id, feature, reason):
    """An `obsolete:` abort whose reason holds `features to <folder>` (case ignored), where project.md's `- Features to:`
    names that same folder, files the job's feature.md request in that project's backlog (once: unless_open the same
    job marker), with the reason's text after the folder and the `{needs #id}` marker. Never blocks the abort: a failure
    prints to stderr."""
    m = re.search(r"features to ([^\s:,;]+)[ \t]*[:,;]?[ \t]*(.*)", reason or "", re.I | re.S)
    if not (reason or "").startswith("obsolete:") or not m:
        return
    try:
        target = features_to(root)
        if not target or target[0].lower() != m[1].lower():
            return
        dest = add_target(root, target[0])
        if dest is None:
            raise ValueError(f"no registered project {target[0]}")
        if Path(dest).resolve() == Path(root).resolve():
            return  # Features to names this repo's own folder: filing here would wait on the lock the abort holds
        lines = [ln for ln in Path(feature).read_text(encoding="utf-8", errors="replace").splitlines()
                 if ln.strip() and not re.match(r"(#\s|Lane:|Complex:|Points:)", ln)]
        repo = Path(root).resolve().parent.name
        why = " ".join(m[2].split())
        note = f" (from {repo} job {job_id}, moved at abort: {why})"
        text = " ".join(" ".join(lines).split())
        if text.startswith(E2E_SLOW_ITEM):
            return  # the target repo's own cmd_e2e_budget files this item from its own E2E times
        item = text + note + (f" {{needs #{target[1]}}}" if target[1] else "")
        cmd_backlog_add(dest, [item], unless_open=f"(from {repo} job {job_id},")
    except (OSError, ValueError, SystemExit) as e:
        print(f"abort {job_id}: features-to backlog add failed: {e}", file=sys.stderr)


def runall_child(board, job) -> bool:
    """True when job's parent on board is a Run-all job (lane runall); no parent, or one missing from the board, is
    False. Caller holds the board lock."""
    parent = job.get("parent")
    return bool(parent) and any(j["id"] == parent and j.get("lane") == "runall" for j in board["jobs"])


def abort_job(root, job, requeue, reason):
    """cmd_abort's body; caller holds the lock. With no feature.md (a claim whose session died before writing it),
    the requeue reopens the claimed backlog line in place, points, id, needs and pre-written spec kept."""
    folder = Path(root) / "jobs" / job["id"]
    feature = folder / "feature.md"
    job.update(stage="aborted", reason=reason, updatedAt=now())
    job.pop("paused", None)  # an aborted job is never played
    job.pop("play_queued", None)  # nor started by serve.py's Play queue
    job.pop("play_queued_manual", None)
    job.pop("queued_launch", None)
    job.pop("ram_hold", None)
    job.pop("machine_hold", None)  # job 1540: never a stale machine_ok reason on an aborted card
    file_features_to(root, job["id"], feature, reason)
    if requeue:
        requeue_job(root, job, folder, feature)
    elif str(reason).startswith(CLOSED_DONE):
        close_dupes(root, job["id"], reason)
    job["files"] = job_files(folder)  # after the spec move, so it never names a file that left the folder


def close_dupes(root, job_id, reason):
    """Job 2812: job_id's work turned out done (a CLOSED_DONE reason), so close with that reason each open item whose
    {needs} names job_id's backlog item and whose mark names that item's text, as dupe_mark writes it, and the dupes
    of those, instead of releasing them to run. A dupe of another item that only also needs this one stays open.
    Caller holds the lock."""
    lines, items = read_backlog(root)
    twins, closed = {i["id"]: i["text"] for i in items if i["job"] == job_id and i["id"]}, False
    while twins:
        hits = [i for i in items if not i["done"] and any(
            n in twins and f"{DUPE_OPEN}{twins[n].replace(chr(39), '')})" in i["text"] for n in i["needs"])]
        for i in hits:
            i.update(done=True, why="; ".join(filter(None, [clean(reason), i["why"]])))
            lines[i["line"]] = format_item(i)
        twins, closed = {i["id"]: i["text"] for i in hits if i["id"]}, closed or bool(hits)
    if closed:
        write_backlog(root, lines)


def requeue_after(root, job):
    """{after <repo>:<job>} refs for a `requeue: depends on jobs 1362-1365, not merged` reason: one per job on this board
    (not job itself) that is not done and whose number or full id the reason names after `job` or `jobs` (a comma or `and` list); a `1362-1365` range names every number
    from 1362 to 1365 (at most 20 apart). [] for any other reason. Caller holds the lock."""
    reason = str(job.get("reason") or "")
    if not reason.startswith("requeue:"):
        return []
    named, repo = job_refs(reason), Path(root).resolve().parent.name
    return [f"{repo}:{j['id']}" for j in read_board(root).get("jobs") or []
            if j.get("id") != job["id"] and j.get("stage") != "done" and names_job(named, j.get("id"))]


def job_refs(text):
    """The job numbers (ints) and full ids text names after `job` or `jobs` (a comma or `and` list; a `1362-1365` range
    names every number from 1362 to 1365, at most 20 apart). Never a number elsewhere, such as `after 5 minutes`."""
    named = set()
    ref = r"\d+(?:-[a-z0-9-]*[a-z0-9])?"
    cued = re.findall(rf"\bjobs?\s+({ref}(?:(?:,\s*|\s+and\s+){ref})*)", text)
    for tok in re.findall(ref, " ".join(cued)):
        if m := re.fullmatch(r"(\d+)-(\d+)", tok):
            lo, hi = int(m[1]), int(m[2])
            named.update(range(lo, hi + 1) if lo <= hi <= lo + 20 else (lo, hi))
        else:
            named.add(int(tok) if tok.isdigit() else tok)
    return named


def names_job(named, job_id):
    """True when job_refs' set names job_id by full id or by its leading number."""
    m = re.match(r"(\d+)(?:-|$)", str(job_id))
    return job_id in named or (m is not None and int(m[1]) in named)


MAIN_MAC_RE = re.compile(r"\bmain\s+mac\b", re.I)  # a requeue reason that wants this Mac, not the shop (jobs 1507, 1513)
SHOP_ENDED = "requeue: shop session ended without a PR"  # serve.py cloud_tick's abort reason for a shop job that landed nothing (job 2887)
REQUEUE_MARKS = ("priority", "by", "needs", "setup", "added")  # the claimed line's markers a new requeue line keeps; its id moves too (requeue_job)


def _one_line_request(raw: str) -> str:
    """A feature.md text joined onto one backlog line, never cut to ITEM_MAX. When the join would hide the lane its own
    `Lane:` line pins (body text follows it, no sentence end stands before it), the line before gets a full stop, so
    feature_text still reads the clause (job 3135)."""
    pinned = lambda text: header_in(feature_text(text), "Lane", LANES)
    text = clean(raw, None)
    if pinned(text) != pinned(raw):
        text = clean(re.sub(r"(?<=[^.!?;\s])\s*\n(?=Lane:)", ".\n", raw), None)
    return text


def requeue_job(root, job, folder, feature):
    """Put an aborted job's item back on the backlog: its claimed line reopened in place when there is no feature.md,
    else a new line with feature.md's whole text, even over ITEM_MAX (the title with neither), the job's points
    (_job_points) and the claimed line's REQUEUE_MARKS when there is
    one (its id moves from the done line to the new one). Caller holds the lock. job["requeued"] records the
    item_key of the line put back, as the next read parses it, for requeue_loop. A `requeue: depends on jobs ...`
    reason adds an {after <repo>:<job>} marker for each named job on this board that is not done (requeue_after).
    A shop job (a `shop` field) whose reason names the main Mac (MAIN_MAC_RE, any case) or is SHOP_ENDED (the shop could
    not land it, jobs 362, 380 and 387) gets a new line ending ` Runs on: main.`, which serve.py shop_tick's fits skips, unless its text already reads Runs on main there."""
    lines, items = read_backlog(root)
    after = requeue_after(root, job)
    claimed = next((i for i in items if i["job"] == job["id"]), None)
    if claimed and not feature.exists():
        claimed.update(done=False, job=None, after=list(dict.fromkeys(claimed["after"] + after)))
        at = claimed["line"]
        lines[at] = format_item(claimed)
        if (folder / "spec.md").is_file():
            spec_path(root, claimed["text"]).parent.mkdir(exist_ok=True)
            os.replace(folder / "spec.md", spec_path(root, claimed["text"]))
    else:
        text = _one_line_request(drop_held(feature.read_text()) if feature.exists() else job["title"]) or job["title"]
        reason = str(job.get("reason") or "")
        if job.get("shop") and (MAIN_MAC_RE.search(reason) or reason == SHOP_ENDED) \
                and header_in(feature_text(text), "Runs on", RUNS_ON) != "main":
            text += " Runs on: main."
        marks = {k: claimed[k] for k in REQUEUE_MARKS} if claimed else {}
        if claimed and claimed.get("id"):  # the id moves to the new line, so {needs #id} items keep waiting on the work
            marks["id"] = claimed["id"]
            claimed["id"] = None
            lines[claimed["line"]] = format_item(claimed)
        lines.append(format_item({"done": False, "points": _job_points(root, job["id"]), "text": text, "job": None,
                                  "why": None, "after": after, **marks}))
        at = len(lines) - 1
    write_backlog(root, lines)
    if back := next((i for i in read_backlog(root)[1] if i["line"] == at), None):
        job["requeued"] = item_key(back)


def md_section(text, heading):
    """The body of a `## <heading>` section, up to the next `## ` heading, or None if it has none."""
    m = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m and m.group(1)


def merge_summary(text):
    """The body of decision.md's '## Merge summary' section, or None if it has none."""
    body = md_section(text, "Merge summary")
    return body and body.strip()


def cmd_reopen(root, job_id, note):
    """Start a new job that follows up a done or aborted one; its feature.md carries the old job's context."""
    old_dir = Path(root) / "jobs" / check_id(job_id)
    check_item_length(note or "")
    note = clean(note, ITEM_MAX)
    points = _job_points(root, job_id)  # job 1634: carried so the new job is not read as a heavy no-points job
    with locked_board(root) as board:
        old = find(board, job_id)
        if old["stage"] not in ("done", "aborted"):
            raise SystemExit(f"job {job_id} is {old['stage']}; only done or aborted jobs can be reopened")
        if old.get("reopened_to"):
            raise SystemExit(f"job {job_id} was already reopened as {old['reopened_to']}")
        if not note:
            raise SystemExit("note is empty")
        read = lambda name: (old_dir / name).read_text().strip() if (old_dir / name).is_file() else None
        decision = read("decision.md")
        parts = [("feature.md", read("feature.md")), ("spec.md", read("spec.md")),
                 ("Merge summary", decision and merge_summary(decision))]
        text = f"{note}\nReopened from {job_id}." + (f" PR: {old['pr']}" if old.get("pr") else "") + "\n" \
            + (f"Points: {points}\n" if points is not None else "") \
            + "".join(f"\n## Original {name}\n\n{body}\n" for name, body in parts if body)
        new_id = add_job(root, board, f"Reopen {job_id.split('-')[0]}: {note}"[:60])
        (Path(root) / "jobs" / new_id / "feature.md").write_text(text)
        board["jobs"][-1]["reopened_from"] = job_id
        old["reopened_to"] = new_id
        return new_id


# --- the project list behind the one all-projects dashboard ---
def registry_path():
    return Path(os.environ.get("SCRUM_REGISTRY") or Path.home() / ".claude" / "trevskills-scrum" / "projects.json")


def read_registry():
    try:
        paths = json.loads(registry_path().read_text())
        return [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []
    except (OSError, ValueError):
        return []


@contextmanager
def registry_lock():
    """projects.lock: every read-modify-write of projects.json runs inside it."""
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name("projects.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def write_registry(paths):
    """Replace projects.json atomically (tmp + os.replace). Call it under registry_lock()."""
    _write_json(registry_path(), paths)


def cmd_register(repo):
    """Add a repo to the dashboard's project list. Idempotent; /trevskills-scrum calls it on every run."""
    with registry_lock():
        paths = read_registry()
        repo = str(Path(repo).resolve())
        if repo not in paths:
            write_registry(paths + [repo])


def ranked(paths):
    """{display name: index in paths} for the registry entries that have a scrum/ folder, in registry order. Names
    are the folder name, or parent/folder when two repos share one."""
    repos = [(i, Path(p)) for i, p in enumerate(paths) if (Path(p) / "scrum").is_dir()]
    counts = {}
    for _, r in repos:
        counts[r.name] = counts.get(r.name, 0) + 1
    return {(r.name if counts[r.name] == 1 else f"{r.parent.name}/{r.name}"): i for i, r in repos}


def projects():
    """{display name: repo path} for registered repos that still have a scrum/ folder, in rank (registry) order."""
    paths = read_registry()
    return {name: Path(paths[i]) for name, i in ranked(paths).items()}


def rerank(paths, slots, names):
    """Write the registry with the projects in `names` order. Entries without a scrum/ folder keep their places;
    an unchanged order writes nothing."""
    if names != list(slots):
        new = list(paths)
        for slot, name in zip(slots.values(), names):  # slots.values() is ascending: registry order
            new[slot] = paths[slots[name]]
        write_registry(new)


def move_project(name, to):
    """Put project `name` at rank `to` (0-based) of projects(); returns the names in the new order. The lookup, the
    bounds check and the write all run under projects.lock, so a stale caller gets a SystemExit, not a wrong move."""
    with registry_lock():
        paths = read_registry()
        slots = ranked(paths)
        if not slots:
            raise SystemExit("no projects registered")
        if not isinstance(name, str) or name not in slots:
            raise SystemExit("no such project")
        if type(to) is not int or not 0 <= to < len(slots):
            raise SystemExit(f"to must be a whole number from 0 to {len(slots) - 1}")
        names = [n for n in slots if n != name]
        names.insert(to, name)
        rerank(paths, slots, names)
        return names


FOCUS_RE = re.compile(r"^- Focus: *yes\s*$", re.M | re.I)


def migrate_focus():
    """One-time move from `- Focus: yes` to rank: every project whose scrum/project.md has the line goes to the top,
    keeping its relative order, and the line is deleted. Returns the names moved; a second call finds none. A
    missing, unreadable or non-UTF-8 project.md is skipped."""
    with registry_lock():
        paths = read_registry()
        slots = ranked(paths)
        focused = {}
        for name, i in slots.items():
            md = Path(paths[i]) / "scrum" / "project.md"
            try:
                text = md.read_text()
            except (OSError, ValueError):
                continue
            if FOCUS_RE.search(text):
                focused[name] = (md, text)
        if not focused:
            return []
        rerank(paths, slots, list(focused) + [n for n in slots if n not in focused])
        for md, text in focused.values():  # after the registry write: a failed strip only leaves a no-op line
            try:
                md.write_text("".join(line for line in text.splitlines(True) if not FOCUS_RE.match(line)))
            except OSError:
                pass
        return list(focused)


AGENT_TAG_RE = re.compile(r"from \d{3,}-[a-z0-9-]+\)|\(gap of |\(Phase 2 of |\(Later of |\(merged: digest|^(?:Apply|Create) digest \d")


def migrate_backlog_sources():
    """One-time source marking, per registered project with no scrum/backlog-sources.done: under its board lock, each
    open item with no {by:…} marker is an agent item when AGENT_TAG_RE finds a tag (p:4/p:5 drop to p:3), else
    Trevor's (gets {by:t} and p:4, or keeps p:5); then the sentinel is written. No Jev call. Returns the names migrated;
    a second call finds none. A project whose lock or files fail is skipped and retried at the next start."""
    done = []
    for name, repo in projects().items():
        root = repo / "scrum"
        sentinel = root / "backlog-sources.done"
        if sentinel.exists():
            continue
        try:
            with locked_board(root):
                if (root / "backlog.md").exists():
                    lines, items = read_backlog(root)
                    changed = False
                    for item in items:
                        if item["done"] or item["by"]:
                            continue
                        if AGENT_TAG_RE.search(item["text"]):
                            new = 3 if (item["priority"] or 0) > 3 else item["priority"]
                        else:
                            item["by"], new = "t", source_priority("t", item["priority"])
                        if new != item["priority"] or item["by"]:
                            item["priority"] = new
                            lines[item["line"]] = format_item(item)
                            changed = True
                    if changed:
                        write_backlog(root, lines)
                sentinel.write_text(now() + "\n")
        except (OSError, SystemExit) as e:
            print(f"backlog source migration skipped {name}: {e}", file=sys.stderr)
            continue
        done.append(name)
    return done


DUPE_OPEN = " (possible dupe of "  # how dupe_mark's mark starts


def unmarked(text):
    """text without dupe_mark's ` (possible dupe of <item>)` and any trailing {needs} marker, its ` (from <id>)` kept, so
    a rerun of a follow-up still finds the copy that landed marked."""
    body, origin = re.sub(r" \{needs(?: #[a-z0-9]{4})+\}\s*\Z", "", text), ""
    if m := re.search(r"[ \t]\(from \d+-[\w-]+\)\s*\Z", body):
        body, origin = body[:m.start()], m[0]
    return re.sub(re.escape(DUPE_OPEN) + r".*\)\Z", "", body) + origin


def dupe_mark(root, text):
    """text with ` (possible dupe of <item>)` added when jev-gate's dupe step matches an open item (logged to the
    board's jev.log); text itself on `add`, any Jev error, or when the mark would push it over ITEM_MAX. The mark goes
    before a trailing ` (from <id>)` so origin_open still reads the item's own origin. When the twin carries an `{#id}`,
    ` {needs #<id>}` is appended too, so waiting_on holds the new item until the twin's line closes and its job is done
    or aborted (job 2680). A network call: never under the board lock."""
    try:
        gate = jev_gate()
        decision = gate.run("dupe", lambda asked: gate.dupe_ticket(clean(text, ITEM_MAX), Path(root), asked),
                            Path(root) / "jev.log")
    except (Exception, SystemExit):
        return text
    if not decision.startswith("dupe "):
        return text
    body, origin = clean(text, ITEM_MAX), ""
    if m := re.search(r"[ \t]\(from \d+-[\w-]+\)\s*\Z", body):
        body, origin = body[:m.start()], m[0].rstrip()
    twin = decision[5:]
    marked = f"{body}{DUPE_OPEN}{twin.replace(chr(39), '')}){origin}"
    twin_id = next((i["id"] for i in read_backlog(root)[1] if not i["done"] and i["id"] and i["text"] == twin), None)
    if twin_id:
        marked += f" {{needs #{twin_id}}}"
    return marked if len(marked) <= ITEM_MAX else text


def cmd_backlog_add(root, items, setup=None, priority=None, top=False, by=None, critical=False, unless_open=None,
                    later_of=None, dupe=False):
    """Append each non-empty item, each with the Human setup checklist `setup` ("step; step") when given; returns the
    texts as stored. An empty checklist adds nothing. top puts each item first with {p:5}; by and critical set the
    source and priority (see backlog_op). unless_open skips an item while an open item's text contains it (checked
    under the add's lock); skipped items are left out of the result. An item that is only a flag (flag_item) refuses
    the whole call before any write. later_of (a job id) also adds each new id to the {needs} of the open items that
    need that job's own item (see backlog_op). dupe (the backlog-add command sets it, job 2667, and backlog-spec for its
    "Backlog: add" files, job 2812) marks an item that Jev finds the same task as an open one with ` (possible dupe of <item>)` through dupe_mark; it is always added.
    An item starting `Manual check:` (any case) goes to manual-checks.md through cmd_manual_add, never backlog.md."""
    check_source(by, priority, top, critical)
    if setup is not None:
        setup_steps(setup)
    check_priority(priority)
    if flags := [clean(item, ITEM_MAX) for item in items if flag_item(item)]:
        raise SystemExit(f"backlog item {flags[0]!r} is a flag, not work; nothing added: {FLAG_HINT}")
    if setup is None and (art := [clean(i, ITEM_MAX) for i in items if ART_FIRST_RE.search(clean(i, ITEM_MAX))]):
        raise SystemExit(f"backlog item {art[0]!r} waits on art another job makes; nothing added: add --setup '<step>' (approve the art item; upload it) so no builder claims it first")
    for item in items:
        check_item_length(item or "")  # every item, Manual check: ones too, before the first write
    added = []
    for item in items:
        if clean(item):
            if MANUAL_CHECK_RE.match(clean(item)):  # a human's check, never a job a claim could start (castatsea jobs 090, 133)
                added += cmd_manual_add(root, [item])
                continue
            if dupe:
                item = dupe_mark(root, item)
            if backlog_op(root, "add", text=item, setup=setup, priority=priority, top=top, by=by, critical=critical,
                          unless_open=unless_open, later_of=later_of) is not None:
                added.append(clean(item, ITEM_MAX))
    return added


def on_worker() -> bool:
    """A shop Mac run (SCRUM_SHOP non-empty), a claude.ai cloud session (CLAUDE_CODE_REMOTE=true) or a Managed Agents
    session (SCRUM_API_WORKER=1, which cloud_runner.api_prompt exports): its scrum/ is a throwaway board, and only
    jobs/<id>/ comes home (the Artifacts push)."""
    return (bool(os.environ.get("SCRUM_SHOP")) or os.environ.get("CLAUDE_CODE_REMOTE") == "true"
            or os.environ.get("SCRUM_API_WORKER") == "1")


FOLDER_RE = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*")  # a repo folder name a worker add may name (--project)


def worker_add(root, job_id, items, project=None, setup=None, priority=None, top=False, by=None, critical=False,
               later_of=None) -> list[str]:
    """Write each non-empty item as its own "Backlog: add" file jobs/<id>/followups/add-<n>.md (n the first free number,
    never overwriting a file), with Project / Top / By / Priority / Critical / Setup lines for the flags given; the
    home backlog-spec files it (job 1504). later_of (a job id, checked by check_id) adds a Later-of: line. The same flag checks as cmd_backlog_add run before anything is written.
    project is a repo folder name, not checked against projects.json (a worker's registry is not the home one).
    Returns the item texts written."""
    folder = Path(root) / "jobs" / check_id(job_id) / "followups"
    if later_of is not None:
        check_id(later_of)
    check_source(by, priority, top, critical)
    steps = setup_steps(setup) if setup is not None else None
    check_priority(priority)
    if project is not None and not FOLDER_RE.fullmatch(project):
        raise SystemExit(f"--project must be a repo folder name, got {project!r}")
    if flags := [clean(item, ITEM_MAX) for item in items if flag_item(item)]:
        raise SystemExit(f"backlog item {flags[0]!r} is a flag, not work; nothing added: {FLAG_HINT}")
    for item in items:
        check_item_length(item or "")
    extra = [f"Project: {project}" if project else None, "Top: yes" if top else None, f"By: {by}" if by else None,
             f"Priority: {priority}" if priority is not None else None, "Critical: yes" if critical else None,
             f"Setup: {'; '.join(steps)}" if steps else None, f"Later-of: {later_of}" if later_of else None]
    written = []
    for item in items:
        text = clean(item, ITEM_MAX)
        if not text:
            continue
        folder.mkdir(parents=True, exist_ok=True)
        body = "\n".join(["Backlog: add", f"Item: {text}", *(line for line in extra if line)]) + "\n"
        n = 1
        while True:
            try:
                with open(folder / f"add-{n}.md", "x", encoding="utf-8") as f:
                    f.write(body)
                break
            except FileExistsError:
                n += 1
        written.append(text)
    return written


# --- manual-checks.md: "- [ ] text" follow-ups only a human can do; Trevor ticks them on the dashboard ---
MANUAL_HEADER = "# Manual checks"
MANUAL_CHECK_RE = re.compile(r"manual check:", re.I)  # cmd_backlog_add sends these items to manual-checks.md
MANUAL_RE = re.compile(r"^- \[( |x)\] (.*?)\s*$")
# job 1922: a manual check's trailing {reply: <sender domain> [<YYYY-MM-DD>]} marker; serve.py reply_tick watches Gmail for it
REPLY_DOMAIN = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+"
REPLY_RE = re.compile(r"\s*\{reply:\s*(thread:[0-9a-f]+|" + REPLY_DOMAIN + r")(?:\s+(\d{4}-\d{2}-\d{2}))?\s*\}\s*$")


def reply_marker(text):
    """(domain, date) of text's trailing {reply: <domain>} or {reply: <domain> <YYYY-MM-DD>} marker (date None when it
    has none; domain lower-cased); {reply: thread:<hex Gmail thread id> [<date>]} gives ("thread:<id>", date), else None, also for a bad domain or a date that is no calendar day."""
    m = REPLY_RE.search(text or "")
    if not m:
        return None
    if m.group(2):
        try:
            datetime.strptime(m.group(2), "%Y-%m-%d")
        except ValueError:
            return None
    return m.group(1).lower(), m.group(2)


def reply_strip(text):
    """text without its trailing {reply: …} marker (text itself when it has none)."""
    return REPLY_RE.sub("", text) if reply_marker(text) else text


def read_manual(root):
    """(lines, items) of manual-checks.md; items remember their line so a tick leaves headings and notes alone."""
    path = Path(root) / "manual-checks.md"
    lines = path.read_text().splitlines() if path.exists() else [MANUAL_HEADER]
    items = []
    for n, line in enumerate(lines):
        if m := MANUAL_RE.match(line):
            items.append({"index": len(items), "line": n, "done": m.group(1) == "x", "text": m.group(2)})
    return lines, items


def manual_items(root):
    """The manual checks without their line numbers; one with a {reply: …} marker also gets
    `reply` {"domain", "since"} (since: the marker's date, or None)."""
    out = []
    for item in read_manual(root)[1]:
        item = {k: v for k, v in item.items() if k != "line"}
        if mark := reply_marker(item["text"]):
            item["reply"] = {"domain": mark[0], "since": mark[1]}
        out.append(item)
    return out


def _append_manual(root, texts):
    """Append "- [ ] <text>" for each text that is non-empty and not already open (compared without any {reply: …}
    marker). A {reply: <domain>} marker with no date gets today's UTC date (job 1922). Caller holds the board lock.
    Returns the texts as stored."""
    lines, items = read_manual(root)
    open_texts, added = {reply_strip(i["text"]) for i in items if not i["done"]}, []
    for t in texts:
        t = clean(t, ITEM_MAX)
        if (mark := reply_marker(t)) and not mark[1]:
            t = f"{reply_strip(t)} {{reply: {mark[0]} {now()[:10]}}}"
        if t and reply_strip(t) not in open_texts:
            open_texts.add(reply_strip(t))
            added.append(t)
            lines.append(f"- [ ] {t}")
    if added:
        (Path(root) / "manual-checks.md").write_text("\n".join(lines) + "\n")
    return added


FROM_JOB_END_RE = re.compile(r"\(from (\d{3,}-[a-z0-9-]+)\)\s*$")


def build_claude_edits(root, job_id):
    """(`## Claude edits` text, its backticked `.claude/` paths) of the job's build.md; ("", []) when missing."""
    try:
        text = (Path(root) / "jobs" / job_id / "build.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", []
    body = (md_section(text, "Claude edits") or "").strip()
    return body, [p for p in dict.fromkeys(re.findall(r"`([^`\s]+)`", body)) if p.startswith(".claude/")]


def cmd_manual_add(root, items):
    """Append each non-empty item that isn't already an open check; returns the texts added. An item ending
    `(from <id>)` that names a `.claude/` path goes to that job's Terminal batch (claude_batch, paths from its build.md
    `## Claude edits`, even under HEADLESS_CLAUDE_DIRS) instead, when the job is on the board and has such paths."""
    with locked_board(root) as board:
        rest, sound_due = [], False
        for t in items:
            m = FROM_JOB_END_RE.search(t or "")
            job = next((j for j in board["jobs"] if m and j["id"] == m[1]), None)
            body, paths = build_claude_edits(root, m[1]) if job and CLAUDE_DIR_RE.search(t) else ("", [])
            if paths:
                try:
                    sound_due = claude_batch(root, board, job, paths, body)[1] or sound_due
                    continue
                except SystemExit:
                    pass
            rest.append(t)
        added = _append_manual(root, rest)
    if sound_due:
        play(sound("needs-human"))
    return added


def _manual_tick(root, lines, item):
    """Write manual-checks.md with read_manual's `item` marked [x] in its `lines`. Caller holds the board lock."""
    lines[item["line"]] = f"- [x] {item['text']}"
    (Path(root) / "manual-checks.md").write_text("\n".join(lines) + "\n")


def manual_tick(root, index):
    """Mark one manual check [x] under the board lock. Returns the new item list."""
    with locked_board(root):
        lines, items = read_manual(root)
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(items):
            raise SystemExit(f"no manual check {index!r}")
        _manual_tick(root, lines, items[index])
    return manual_items(root)


ADD_KEYS = ("Project", "Top", "By", "Priority", "Critical", "Setup", "Later-of")  # worker_add's lines after Item:


def parse_followup(text):
    """(kind, item text, body) for one followups/*.md file; raises ValueError with the reason when malformed.
    A "Backlog: add" file (worker_add) gives ("add", item, {"project", "top", "by", "priority", "critical", "setup", "later_of"})
    once its flags pass the same checks as backlog-add."""
    lines = text.splitlines()
    head = lines[0].strip() if lines else ""
    if head == "Backlog: add":
        m = re.match(r"^Item:\s*(.*)$", lines[1].strip() if len(lines) > 1 else "")
        if not m or not m.group(1).strip():
            raise ValueError("second line is not 'Item: <text>'")
        fields = {}
        for line in lines[2:]:
            key, sep, value = line.partition(":")
            if not line.strip():
                continue
            if not sep or key.strip() not in ADD_KEYS:
                raise ValueError(f"unknown line {line.strip()[:60]!r}")
            fields[key.strip()] = value.strip()
        priority = fields.get("Priority")
        if priority is not None and not re.fullmatch(r"[1-5]", priority):
            raise ValueError(f"Priority must be 1-5, got {priority!r}")
        by = fields.get("By")
        if by is not None and by not in ("t", "back"):
            raise ValueError(f"By must be t or back, got {by!r}")
        opts = {"project": fields.get("Project") or None, "top": fields.get("Top") == "yes", "by": by,
                "priority": int(priority) if priority else None, "critical": fields.get("Critical") == "yes",
                "setup": fields.get("Setup") or None, "later_of": fields.get("Later-of")}
        try:
            if opts["later_of"] is not None and not ID_RE.match(opts["later_of"]):
                raise ValueError(f"Later-of must be a job id, got {opts['later_of'][:60]!r}")
            check_source(opts["by"], opts["priority"], opts["top"], opts["critical"])
            if opts["setup"] is not None:
                setup_steps(opts["setup"])
        except SystemExit as e:
            raise ValueError(str(e)) from None
        return "add", m.group(1).strip(), opts
    if head == "Backlog: new":
        m = re.match(r"^Item:\s*(.*)$", lines[1].strip() if len(lines) > 1 else "")
        if not m or not m.group(1).strip():
            raise ValueError("second line is not 'Item: <text>'")
        kind, item, rest = "new", m.group(1).strip(), lines[2:]
    elif (m := re.match(r"^Backlog: update\s+(\S.*)$", head)):
        kind, item, rest = "update", m.group(1).strip(), lines[1:]
    else:
        raise ValueError("first line is not 'Backlog: new', 'Backlog: update <text>' or 'Backlog: add'")
    body = "\n".join(rest).strip("\n")
    if not body.strip():
        raise ValueError("spec body is empty")
    return kind, item, body + "\n"


def add_target(root, project):
    """The scrum/ dir a "Backlog: add" file's Project names: root for none or root's own repo folder, the registered
    project (projects() display name or repo folder name) otherwise, None when no registered project has that name."""
    home = Path(root).resolve()
    if not project or project == home.parent.name:
        return Path(root)
    for name, repo in projects().items():
        if project in (name, repo.name):
            return Path(root) if (repo / "scrum").resolve() == home else repo / "scrum"
    return None


FEATURES_TO_RE = re.compile(r"^- Features to:[ \t]*(\S+)(?:[ \t]+\{needs #([a-z0-9]{4})\})?", re.M)


def features_to(root):
    """(folder, needs id or None) from project.md's `- Features to: <folder> {needs #id}` line; None without one."""
    try:
        m = FEATURES_TO_RE.search((Path(root) / "project.md").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return (m[1], m[2]) if m else None


PORT_TO_RE = re.compile(r"^- Port to:[ \t]*(\S[^\n]*?)[ \t]*$", re.M)
PORT_SINCE_RE = re.compile(r"^- Port since:[ \t]*([0-9a-f]{7,40})\b", re.M | re.I)
PORT_NEEDS = {"billmeez": "s37g"}  # target folder -> the {needs #id} its port items wait on


def default_head(repo):
    """(ref, sha) of repo's default branch from local refs only: origin/HEAD's target, else origin/main, else HEAD.
    Raises ValueError when none resolves."""
    try:
        refs = [_git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").decode().strip()]
    except (ValueError, OSError, subprocess.SubprocessError):
        refs = []
    for ref in [*refs, "origin/main", "HEAD"]:
        try:
            return ref, _git(repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").decode().strip()
        except (ValueError, OSError, subprocess.SubprocessError):
            continue
    raise ValueError(f"no default branch in {repo}")


def commit_files(repo, sha):
    """The set of paths commit sha changes in repo (`git show --name-only`); empty when git cannot read it."""
    try:
        out = _git(repo, "show", "--name-only", "--format=", sha, "--").decode(errors="replace")
    except (ValueError, OSError, subprocess.SubprocessError):
        return set()
    return {f for f in out.splitlines() if f}


def commit_precedes(repo, older, newer):
    """True when commit `older` is an ancestor of `newer` in repo (so cherry-picking it first keeps history's order);
    False when it is not, or when git cannot tell."""
    try:
        _git(repo, "merge-base", "--is-ancestor", older, newer)
    except (ValueError, OSError, subprocess.SubprocessError):
        return False
    return True


def _owa_now(repo, job):
    """True when the source job's feature.md holds `OWA now` (a job folder named by number or full id)."""
    for d in (Path(repo) / "scrum" / "jobs").glob(f"{job}-*"):
        try:
            if "OWA now" in (d / "feature.md").read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            pass
    return False


def _port_size(repo, sha):
    """` (upstream diff: <n> files, +<a>/-<d>)` from the commit's `git show --shortstat`, so the backlog estimate sees how
    small a cherry-pick is (billmeez jobs 947 and 948: 2 lines got 3 points); "" for an empty diff or a failed git call."""
    try:
        stat = _git(repo, "show", "--shortstat", "--format=", sha).decode(errors="replace")
    except (ValueError, OSError, subprocess.SubprocessError):
        return ""
    if not (m := re.search(r"(\d+) files? changed", stat)):
        return ""
    add, dele = re.search(r"(\d+) insertions?\(\+\)", stat), re.search(r"(\d+) deletions?\(-\)", stat)
    return f" (upstream diff: {m[1]} files, +{add[1] if add else 0}/-{dele[1] if dele else 0})"


def port_sweep(repo, dry_run=False, last_head=None, estimate=False):
    """(head, texts) for one project whose scrum/project.md has `- Port to: <dir>` and `- Port since: <sha>`; (None, [])
    without both, with no git call. Walks the default branch's first-parent commits after since (one git log; none when
    its head equals last_head) and, for each subject ending `(#n)`, files the Merge port item in <dir>/scrum/backlog.md
    through cmd_backlog_add unless covered: an open or done backlog line holding `Port` and the job's number (the
    board.json job whose pr ends /pull/n) as a whole word or `#n` as a whole token, or a commit on <dir>'s default
    branch naming the 9 character short sha (a target with no git: backlog lines only). A merge with no job is keyed
    `PR #n`; a subject with no `(#n)` is a push straight to main, keyed `commit <9 character sha>` and covered when a
    backlog line holds that sha as a whole word or the target commit check above names it. Only backlog lines holding
    `Port <repo name>` count, so two source projects can share one target backlog. dry_run writes nothing; estimate spawns backlog-add's
    estimate for each item filed. Local git and files only, no gh. Returns the item texts filed (dry_run: those it
    would file), without any {needs} marker. A filed item's {needs} lists PORT_NEEDS' id and the id of every earlier port
    item (filed in this sweep, or open or in flight in the target backlog, its commit sha in its text) whose commit
    is an ancestor of its own and shares a changed file with it, so the later cherry-pick waits for the earlier merge."""
    repo = Path(repo)
    try:
        text = (repo / "scrum" / "project.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, []
    to, since = PORT_TO_RE.search(text), PORT_SINCE_RE.search(text)
    if not to or not since:
        return None, []
    target = Path(to[1])
    _ref, head = default_head(repo)
    if head == last_head:
        return head, []
    if not (target / "scrum").is_dir():
        raise SystemExit(f"Port to {target} has no scrum/ folder")
    log = _git(repo, "log", "--first-parent", "--format=%H%x00%s", f"{since[1]}..{head}", "--").decode(errors="replace")
    try:
        by_pr = {m[1]: j["id"].split("-", 1)[0] for j in read_board(repo / "scrum").get("jobs") or []
                 if (m := re.search(r"/pull/(\d+)/?$", str(j.get("pr") or "")))}
    except (OSError, ValueError, KeyError, AttributeError, SystemExit):
        by_pr = {}
    lines = [i["text"] for i in read_backlog(target / "scrum")[1] if f"Port {repo.name}" in i["text"]]
    todo = []
    for row in reversed(log.splitlines()):  # oldest first
        sha, _, subject = row.partition("\x00")
        if m := PR_SUBJECT_RE.search(subject):
            n, job = m[1], by_pr.get(m[1])
            if any((job and re.search(rf"\b{re.escape(job)}\b", t)) or re.search(rf"(?<![\w#])#{n}(?!\w)", t) for t in lines):
                continue
            title = subject[:m.start()].strip().replace("'", "")
            owa_now = bool(job) and _owa_now(repo, job)
            key = f"job {job}" if job else f"PR #{n}"
            what = f"({title}, PR #{n}): cherry-pick squash commit"
        else:  # a push straight to main: no PR number, so the short sha is its key
            if any(re.search(rf"\b{sha[:9]}\b", t) for t in lines):
                continue
            key = f"commit {sha[:9]}"
            what = f"({subject.strip().replace(chr(39), '')}): cherry-pick commit"
        item = (f"Port {repo.name} {key} {what} {sha} from {repo.name} main onto "
                f"main; a file this repo deleted stays deleted; where this repo moved or split a file, apply the change at its new place by hand, never drop it; the PR body names the commit and every file applied by hand.")
        todo.append((sha, item + _port_size(repo, sha), owa_now))
    if todo:
        greps = [f"--grep={sha[:9]}" for sha, *_ in todo]
        try:
            named = _git(target, "log", "--format=%B", "-F", *greps, default_head(target)[0], "--").decode(errors="replace")
        except (ValueError, OSError, subprocess.SubprocessError):
            named = ""  # a target with no git (or no commits): its backlog lines alone decide
        todo = [t for t in todo if t[0][:9] not in named]
    if dry_run:
        return head, [t[1] for t in todo]
    base_needs = [PORT_NEEDS[target.name]] if target.name in PORT_NEEDS else []
    try:
        stage = {j.get("id"): j.get("stage") for j in read_board(target / "scrum").get("jobs") or []}
    except (OSError, ValueError, AttributeError, SystemExit):
        stage = {}
    earlier = []  # (id, files) of port items still open or in flight in the target
    for i in read_backlog(target / "scrum")[1]:
        if f"Port {repo.name}" in i["text"] and i["id"] and (not i["done"] or (i["job"] in stage and stage[i["job"]] not in ("done", "aborted"))):
            if m := re.search(r"\b[0-9a-f]{40}\b", i["text"]):
                earlier.append((i["id"], commit_files(repo, m[0]), m[0]))
    filed = []
    for sha, item, owa_now in todo:
        files = commit_files(repo, sha)
        shared = [n for n, f, old in earlier if f & files and n not in base_needs and commit_precedes(repo, old, sha)]
        needs = f" {{needs {' '.join('#' + n for n in [*base_needs, *shared])}}}" if base_needs or shared else ""
        # unless_open re-checks under the add's lock, so a concurrent sweep (Merge's CLI and the tick) files one copy
        # an `OWA now` job's item is p:5 from Trevor, so the target's next claims it before p:3 work (job 2394)
        added = cmd_backlog_add(target / "scrum", [item + needs], unless_open=item,
                                **({"priority": 5, "by": "t"} if owa_now else {}))
        if added:
            filed.append(item)
        # the item's id, whether this sweep filed it or a concurrent one won the add: a later overlapping item still needs it
        new_id = next((i["id"] for i in read_backlog(target / "scrum")[1]
                       if i["id"] and not i["done"] and (i["text"] == clean(item, ITEM_MAX) if added else item in i["text"])), None)
        if new_id:
            earlier.append((new_id, files, sha))
    if estimate:
        spawn_estimates(target / "scrum", filed)
    return head, filed


def port_since_warning(name, repo):
    """The stderr line for a project whose scrum/project.md has a `- Port to:` line but no `- Port since: <sha>` line, else None."""
    md = repo / "scrum" / "project.md"
    if md.is_file():
        text = md.read_text(errors="replace")
        if PORT_TO_RE.search(text) and not PORT_SINCE_RE.search(text):
            return f"port-sweep: {name}: has `- Port to:` but no `- Port since: <sha>` line; nothing swept"
    return None


def cmd_port_sweep(dry_run=False, estimate=False):
    """port_sweep for every project in projects(); prints one line per item filed (dry_run: would file) and returns
    the texts. A project whose sweep fails prints the reason to stderr and the others still run."""
    out = []
    for name, repo in projects().items():
        try:
            _head, texts = port_sweep(repo, dry_run=dry_run, estimate=estimate)
            warning = port_since_warning(name, repo) if _head is None else None
            if warning:
                print(warning, file=sys.stderr)
        except (OSError, ValueError, subprocess.SubprocessError, SystemExit) as e:
            print(f"port-sweep: {name}: {e}", file=sys.stderr)
            continue
        for t in texts:
            print(f"{'would file' if dry_run else 'filed'}: {t}")
        out += texts
    return out


def jev_rank_kind(root, text):
    """The kind jev-gate.py rank gives backlog text (`feature`, `bug`, ...), logged to jev.log; None on `none` or any error.
    A network call: never under the board lock."""
    try:
        gate = jev_gate()
        decision = gate.run("rank", lambda asked: gate.rank_ticket(text, Path(root), asked), Path(root) / "jev.log")
    except (Exception, SystemExit):
        return None
    m = re.fullmatch(r"p[1-5] (\S+)", decision)
    return m[1] if m else None


def cmd_item_status(root, item_id) -> list[str]:
    """Read-only status lines for the backlog item whose {#id} is item_id (with or without the #): "item #id: open" or
    "claimed"; a claimed item adds its job, that job's stage, PR and merged (stage done) state; an open item adds
    pulse.log's latest non-empty `guard` line (job 1863). Exits with a message when no item carries that id."""
    want = str(item_id).lstrip("#")
    item = next((i for i in read_backlog(root)[1] if i["id"] == want), None)
    if not item:
        raise SystemExit(f"no backlog item #{want}")
    out = [f"item #{want}: {'claimed' if item['done'] or item['job'] else 'open'}"]
    if item["job"]:
        job = next((j for j in read_board(root).get("jobs") or [] if j.get("id") == item["job"]), None)
        out.append(f"job: {item['job']}")
        if job is None:
            out.append("stage: not on the board")
        else:
            out += [f"stage: {job.get('stage')}", f"pr: {job.get('pr') or 'none'}",
                    f"merged: {'yes' if job.get('stage') == 'done' else 'no'}"]
    if not item["done"] and not item["job"]:
        last = next((d for d in reversed(_json_lines(pulse_path())) if isinstance(d.get("guard"), str) and d["guard"]), None)
        out.append(f"guard: {last['guard']} (t={last.get('t')})" if last else "guard: none")
    return out


def cmd_backlog_spec(root, job_id):
    """Ingest jobs/<id>/followups/*.md under the lock: each file adds an item (or matches an open one by exact text)
    and stores its spec at spec_path. Appends lines itself: backlog_op would flock .board.lock again and deadlock.
    "Backlog: add" files (worker_add, job 1504) are filed after that lock is released, each through cmd_backlog_add with
    its flags, dupe=True (job 2812: Jev marks a match of an open item) and unless_open=<its text> (E2E_SLOW_ITEM for that item), so a rerun adds no copy: in add_target's backlog,
    listed under "moved" as {"project", "text"} when that is another project, else here under "added"; an unregistered
    Project is filed here as "<text> (for <folder>: not a registered project)". On a worker (on_worker) they are left
    alone and counted nowhere. "moved" is in the result only when something was filed in another project.
    project.md's `- Features to: <folder> {needs #id}` line also files each new item (a "Backlog: new" file, not an update)
    that jev-gate rank calls a `feature` in that registered project's backlog with the {needs} marker and its spec,
    outside the lock and not on a worker, listed under "moved"; the item stays here too. A rerun ranks again each
    item it skips as already held here that the target holds in no state, so a failed first rank is retried (job 1847)."""
    folder = Path(root) / "jobs" / check_id(job_id) / "followups"
    out = {"added": [], "updated": [], "skipped": []}
    worker, adds, dupes, feats, retry = on_worker(), [], 0, [], []
    too_long = None  # (file name, stored text) of the first follow-up over the cap
    with locked_board(root):
        lines, items = read_backlog(root)
        specs = {}
        for f in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            try:
                kind, text, body = parse_followup(f.read_text(encoding="utf-8", errors="replace"))
            except ValueError as e:
                print(f"backlog-spec: skipped {f.name}: {e}", file=sys.stderr)
                out["skipped"].append(f.name)
                continue
            if kind == "add":
                if not worker:
                    stored = text if add_target(root, body["project"]) is not None else f"{text} (for {body['project']}: not a registered project)"
                    too_long = too_long or ((f.name, stored) if len(clean(stored, None)) > ITEM_MAX else None)
                    adds.append((text, body))
                continue
            if kind == "update" and any(not i["done"] and i["text"] == text for i in items):
                out["updated"].append(text)
            else:
                too_long = too_long or ((f.name, f"{text} (from {job_id})") if len(clean(f"{text} (from {job_id})", None)) > ITEM_MAX else None)
                text = clean(text + f" (from {job_id})", ITEM_MAX)
                if held_from_prefix(items, text):
                    dupes += 1  # a resumed job's replay: the item is already open or claimed (job 1726)
                    if kind == "new":
                        retry.append((text, body))  # its first rank may have failed: rank it again (job 1847)
                    continue
                items.append({"done": False, "job": None, "text": text})
                lines.append(format_item({"done": False, "points": None, "text": text, "job": None, "why": None}))
                out["added"].append(text)
                if kind == "new":
                    feats.append((text, body))
            specs[text] = body
        if too_long:
            try:
                check_item_length(too_long[1])
            except SystemExit as e:
                raise SystemExit(f"backlog-spec {job_id}: {too_long[0]}: {e}; nothing was written") from None
        if not specs and not adds and not dupes:
            raise SystemExit(f"backlog-spec {job_id}: no usable followups/*.md; backlog.md was not touched")
        if out["added"]:
            write_backlog(root, lines)
        for text, body in specs.items():
            path = spec_path(root, text)
            path.parent.mkdir(exist_ok=True)
            path.write_text(body, encoding="utf-8")
    for text, opts in adds:
        if clean(text, ITEM_MAX).startswith(E2E_SLOW_ITEM) and e2e_slow_in_flight(root):
            continue
        target = add_target(root, opts["project"])
        if target is None:
            target, text = Path(root), f"{text} (for {opts['project']}: not a registered project)"
        text = clean(text, ITEM_MAX)
        filed = cmd_backlog_add(target, [text], opts["setup"], opts["priority"], opts["top"], opts["by"],
                                opts["critical"], unless_open=E2E_SLOW_ITEM if text.startswith(E2E_SLOW_ITEM) else text,
                                later_of=opts["later_of"], dupe=True)
        if target == Path(root):
            out["added"] += filed
        elif filed:
            out.setdefault("moved", []).extend({"project": opts["project"], "text": t} for t in filed)
    dest = features_to(root) if (feats or retry) and not worker else None
    target = add_target(root, dest[0]) if dest else None
    if target is not None and target != Path(root):
        held = [i["text"] for i in read_backlog(target)[1]]
        feats += [(t, b) for t, b in retry if not any(t in h for h in held)]  # a replayed item the target never got
        for text, body in feats:
            if jev_rank_kind(root, text) != "feature":
                continue
            marker = f" {{needs #{dest[1]}}}" if dest[1] else ""
            if cmd_backlog_add(target, [text + marker], unless_open=text):
                path = spec_path(target, text)
                path.parent.mkdir(exist_ok=True)
                path.write_text(body, encoding="utf-8")
                out.setdefault("moved", []).append({"project": dest[0], "text": text})
    return out


def job_files(d):
    """Every *.md in a job folder, relative and sorted; [] if the folder doesn't exist."""
    return sorted(str(p.relative_to(d)) for p in d.rglob("*.md")) if d.is_dir() else []


def _fence_run(line):
    """(char, run length, rest of line) if the stripped line starts with 3+ backticks or tildes, else None."""
    s = line.lstrip()
    if not s.startswith(("```", "~~~")):
        return None
    n = len(s) - len(s.lstrip(s[0]))
    return s[0], n, s[n:]


def diverged(d):
    """True if spec.md, build.md, assessment.md or plan.md has a `## Diverged` section with a bullet that isn't `- none`, outside fenced code."""
    for name in ("spec.md", "build.md", "assessment.md", "plan.md"):
        p = d / name
        if not p.is_file():
            continue
        inside, fence = False, None  # fence: (char, length) of the open fence
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            # Same fence rule as divergedBullets() in dashboard.html: close only on the same char, a run at least
            # as long, and nothing but whitespace after it.
            run = _fence_run(line)
            if fence:
                if run and run[0] == fence[0] and run[1] >= fence[1] and not run[2].strip():
                    fence = None
                continue
            if run:
                fence = run[:2]
            elif line.startswith("## "):
                inside = line == "## Diverged"
            elif inside and line.startswith("- ") and line[2:].strip().lower() != "none":
                return True
    return False


# --- digests: scrum/digests/<NNN>/jobs.txt lists the done jobs one digest learned from ---
DIGEST_RE = re.compile(r"^\d{3}$")
TRIM_KEEP = {"feature.md", "spec.md", "decision.md", "build.md", "rework.md", "nh-comment.txt"}  # plus unblock-*.md (UNBLOCK_RE)
UNBLOCK_RE = re.compile(r"unblock-.*\.md")
ROUND_KEEP = {"review-code.md", "review-ui.md", "review-ux.md", "review-security.md", "review-e2e.md", "check.md"}  # kept inside each round-<N>/ of a trimmed job
QUESTIONS_DIGEST_LINES = 15  # a digest is also due once questions.log grew this many own-project lines since the last one ...
QUESTIONS_DIGEST_MIN_SECS = 6 * 3600  # ... and the last digest is this old
BAD_WASTED_PCT = 20  # a window scorecard is bad above this wasted_pct
BAD_FIRST_PASS = 0.5  # ... or below this first_pass_rate, once it has BAD_MIN_JOBS done jobs
BAD_MIN_JOBS = 3
EARLY_DIGEST_MIN = 3  # a bad window brings the digest forward once this many done jobs are undigested
DIGEST_DAY_MAX = 4  # digest-due is never due once this many digests/<NNN> folders were made in the last 24 h
WINDOW_FILE_RE = re.compile(r"(five_hour|seven_day)-\d+(-[a-z0-9-]{1,20})?\.json")


def digested_ids(root):
    """Every job id listed in any digest's jobs.txt, except a failed digest's (error.md), so the next digest re-claims them."""
    return {line.strip() for f in (Path(root) / "digests").glob("*/jobs.txt") if not f.with_name("error.md").exists()
            for line in f.read_text().splitlines() if line.strip()}


def claimed_windows(root):
    """Every scorecard name listed in any digest's windows.txt, except a failed digest's (error.md), like digested_ids."""
    return {line.strip() for f in (Path(root) / "digests").glob("*/windows.txt") if not f.with_name("error.md").exists()
            for line in f.read_text().splitlines() if line.strip()}


def undigested(root, board):
    seen = digested_ids(root)
    return [j["id"] for j in board["jobs"] if j.get("stage") == "done" and j["id"] not in seen]


def questions_lines(root):
    """Number of this project's lines in <scrum>/questions.log: JSON objects whose `project` is the project folder's name
    or is missing. Blank and unparseable lines do not count; 0 when the file is missing."""
    name = Path(root).resolve().parent.name
    return sum(d.get("project", name) == name for d in _json_lines(Path(root) / "questions.log"))


def questions_marker(root):
    """(count, mtime) of the questions.lines of the newest digest with an integer marker and no error.md; None when none."""
    d = Path(root) / "digests"
    for p in sorted((x for x in d.iterdir() if DIGEST_RE.fullmatch(x.name)), reverse=True) if d.is_dir() else []:
        try:
            if not (p / "error.md").exists() and re.fullmatch(r"\d+", text := (p / "questions.lines").read_text().strip()):
                return int(text), (p / "questions.lines").stat().st_mtime
        except (OSError, UnicodeDecodeError):
            pass
    return None


_UNREAD = object()  # questions_growth/questions_due: argument not passed (None is a real marker result)


def questions_growth(root, marker=_UNREAD, lines=_UNREAD):
    """Own questions.log lines added since the newest digest with an integer questions.lines and no error.md, floored
    at 0. With no such digest, the whole line count. `marker` (a questions_marker result) and `lines` (a
    questions_lines result) are read once by a caller that already has them; omitted, they are read here."""
    m = questions_marker(root) if marker is _UNREAD else marker
    n = questions_lines(root) if lines is _UNREAD else lines
    return max(n - m[0], 0) if m else n


def questions_due(root, marker=_UNREAD, lines=_UNREAD):
    """True when questions_growth reaches QUESTIONS_DIGEST_LINES and the last digest (questions_marker) is at least
    QUESTIONS_DIGEST_MIN_SECS old; with no such digest there is no age gate. `marker` and `lines` are as in
    questions_growth."""
    m = questions_marker(root) if marker is _UNREAD else marker
    return questions_growth(root, m, lines) >= QUESTIONS_DIGEST_LINES and (m is None or time.time() - m[1] >= QUESTIONS_DIGEST_MIN_SECS)


def bad_window(card: dict) -> bool:
    """True when a scorecard's wasted_pct is above BAD_WASTED_PCT, or its first_pass_rate is below BAD_FIRST_PASS over
    BAD_MIN_JOBS+ done jobs. A null or missing field is never bad."""
    jobs = card.get("done_jobs")
    return (is_num(card.get("wasted_pct")) and card["wasted_pct"] > BAD_WASTED_PCT) or (
        is_num(card.get("first_pass_rate")) and card["first_pass_rate"] < BAD_FIRST_PASS
        and isinstance(jobs, list) and len(jobs) >= BAD_MIN_JOBS)


def early_window(root) -> str | None:
    """The first (by name) bad windows/<window>-<resets_at>.json no digests/*/windows.txt lists, written after the
    newest NNN digest folder was created (st_birthtime, else st_mtime); None when there is none. Junk is skipped."""
    root = Path(root)
    listed, newest = set(), None
    d = root / "digests"
    for p in d.iterdir() if d.is_dir() else []:
        try:
            if DIGEST_RE.fullmatch(p.name):
                st = p.stat()
                newest = max(newest or 0, getattr(st, "st_birthtime", st.st_mtime))
            if (p / "windows.txt").is_file():
                listed |= {x.strip() for x in (p / "windows.txt").read_text().splitlines() if x.strip()}
        except (OSError, UnicodeDecodeError):
            pass
    w = root / "windows"
    for p in sorted(w.iterdir()) if w.is_dir() else []:
        if not WINDOW_FILE_RE.fullmatch(p.name) or p.name in listed:
            continue
        try:
            card = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        at = _epoch(card.get("written_at")) if isinstance(card, dict) else None
        if at is not None and (newest is None or at > newest) and bad_window(card):
            return p.name
    return None


def digests_last_day(root, now=None) -> int:
    """The digests/<NNN> folders created (st_birthtime, else st_mtime) in the 86400 s before `now`; a folder with
    error.md counts, since it spent tokens. 0 when digests/ is missing."""
    now = time.time() if now is None else now
    d, count = Path(root) / "digests", 0
    for p in d.iterdir() if d.is_dir() else []:
        try:
            if DIGEST_RE.fullmatch(p.name) and p.is_dir():
                st = p.stat()
                count += now - getattr(st, "st_birthtime", st.st_mtime) < 86400
        except OSError:
            pass
    return count


def cmd_digest_due(root):
    """{"due","undigested","questionsGrowth","reason"}. reason, in this order: "10 done", "questions" or
    "bad window <file>" (early_window, at EARLY_DIGEST_MIN+ undigested jobs); null when not due, and for every reason
    while DIGEST_DAY_MAX digests started in the last 24 h (digests_last_day)."""
    path = Path(root) / "board.json"
    n = len(undigested(root, json.loads(path.read_text()) if path.exists() else {"jobs": []}))
    marker, lines = questions_marker(root), questions_lines(root)
    growth = questions_growth(root, marker, lines)
    capped = digests_last_day(root) >= DIGEST_DAY_MAX
    reason = None if capped else "10 done" if n >= 10 else "questions" if questions_due(root, marker, lines) else None
    if reason is None and not capped and n >= EARLY_DIGEST_MIN and (name := early_window(root)):
        reason = f"bad window {name}"
    return {"due": reason is not None, "undigested": n, "questionsGrowth": growth, "reason": reason}


TTD_DAYS = 7  # the window ttd_rate averages over


def ttd_path():
    """ttd.json, the TTD meter's rate: $SCRUM_TTD when set and non-empty, else beside projects.json."""
    return Path(os.environ.get("SCRUM_TTD") or registry_path().parent / "ttd.json")


def ttd_history_path():
    """ttd-history.jsonl, beside ttd_path()."""
    return ttd_path().with_name("ttd-history.jsonl")


def ttd_history_add(line):
    """Append `line` (a dict with a "day" key) as one JSON line to ttd_history_path(), unless the file's last line
    already has that day. Reads only the file's tail. Returns True when it wrote."""
    path = ttd_history_path()
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        tail = []
    if tail:
        try:
            if json.loads(tail[-1]).get("day") == line["day"]:
                return False
        except (ValueError, AttributeError):
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(line) + "\n")
    return True


def ttd_rate(now=None):
    """Scrum's recent speed across every registered project: the backlog points of the items whose job is done with
    updatedAt in the last TTD_DAYS days, per wall-clock hour (cool downs and idle nights count). Returns and writes
    {"pts_per_hour", "done_items", "done_points", "days", "at"} to ttd_path() (tmp + os.replace). A project whose board
    or backlog cannot be read is skipped."""
    now = time.time() if now is None else now
    since, items, points = now - TTD_DAYS * 86400, 0, 0
    for repo in projects().values():
        root = repo / "scrum"
        try:
            stamps = {j.get("id"): _epoch(j.get("updatedAt")) for j in read_board(root)["jobs"] if j.get("stage") == "done"}
            for item in read_backlog(root)[1]:
                at = stamps.get(item["job"]) if item["done"] and item["job"] else None
                if at is not None and since <= at <= now:
                    items += 1
                    points += item["points"] or 0
        except (SystemExit, OSError, KeyError, TypeError, AttributeError):
            continue
    out = {"pts_per_hour": round(points / (TTD_DAYS * 24), 2), "done_items": items, "done_points": points,
           "days": TTD_DAYS, "at": int(now)}
    path = ttd_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, out, indent=None)  # per-call tmp name: concurrent digests never share one
    return out


def ttd_left(root, jobs):
    """(items, points, unpointed) of the work scrum can still do without Trevor in one project: every open backlog item
    with no {setup: ...}, plus every claimed item whose job is not done or aborted (in flight). `points` sums the
    pointed ones; `unpointed` counts the rest, which the caller prices at the rate window's average."""
    stage = {j.get("id"): j.get("stage") for j in jobs}
    items = points = unpointed = 0
    for item in read_backlog(root)[1]:
        if item["done"]:
            if not item["job"] or item["job"] not in stage or stage[item["job"]] in ("done", "aborted"):
                continue
        elif item["setup"] or flag_item(item["text"]):
            continue
        items += 1
        if item["points"]:
            points += item["points"]
        else:
            unpointed += 1
    return items, points, unpointed


def cmd_digest_start(root):
    """Claim every undigested done job as digest NNN, under the lock, so two triggers never share a job. Also starts
    with no jobs when questions.log grew QUESTIONS_DIGEST_LINES own lines and the last digest is QUESTIONS_DIGEST_MIN_SECS old; questions.lines records its count.
    Also claims every valid windows/ scorecard no live digest lists: names to windows.txt, contents to windows.json."""
    with locked_board(root) as board:
        jobs = undigested(root, board)
        if not jobs and not questions_due(root):
            return {"id": None, "jobs": [], "windows": []}
        digest_id = claim_folder(Path(root) / "digests")
        d = Path(root) / "digests" / digest_id
        d.joinpath("jobs.txt").write_text("".join(f"{j}\n" for j in jobs))
        d.joinpath("questions.lines").write_text(f"{questions_lines(root)}\n")
        if (caller := caller_claude_pid()) is not None:  # serve.py digest_ended skips this folder while that session lives
            d.joinpath("pid").write_text(f"{caller}\n")
        names, cards, seen, w = [], [], claimed_windows(root), Path(root) / "windows"
        for p in sorted(w.iterdir()) if w.is_dir() else []:
            if not WINDOW_FILE_RE.fullmatch(p.name) or p.name in seen:
                continue
            try:
                card = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(card, dict):
                names.append(p.name)
                cards.append(card)
        d.joinpath("windows.txt").write_text("".join(f"{n}\n" for n in names))
        d.joinpath("windows.json").write_text(json.dumps(cards, indent=2) + "\n")
        out = {"id": digest_id, "jobs": jobs, "windows": names}
    try:  # after the lock: pipeline_health takes it itself
        pipeline_health(root, digest_id, jobs)
    except (SystemExit, OSError) as e:
        print(f"digest-start: pipeline health: {e}", file=sys.stderr)
    try:
        write_timing(root, digest_id, jobs)
    except (SystemExit, OSError) as e:
        print(f"digest-start: timing: {e}", file=sys.stderr)
    try:
        write_escapes(root, digest_id, jobs)
    except (SystemExit, OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"digest-start: escapes: {e}", file=sys.stderr)
    try:
        write_history(root, out["id"])
    except (SystemExit, OSError) as e:
        print(f"digest-start: history: {e}", file=sys.stderr)
    try:
        write_pulse(root, digest_id)
    except (SystemExit, OSError, ValueError, TypeError) as e:
        print(f"digest-start: pulse: {e}", file=sys.stderr)
    try:
        write_processes(root, digest_id)
    except (SystemExit, OSError, ValueError, TypeError) as e:
        print(f"digest-start: processes: {e}", file=sys.stderr)
    try:
        write_waste(root, digest_id)
    except (SystemExit, OSError, ValueError, TypeError) as e:
        print(f"digest-start: waste: {e}", file=sys.stderr)
    try:
        write_tokens(root, digest_id)
    except (SystemExit, OSError, ValueError, TypeError, subprocess.TimeoutExpired) as e:
        print(f"digest-start: tokens: {e}", file=sys.stderr)
    try:
        write_drift(root, digest_id)
    except (SystemExit, OSError, ValueError, TypeError) as e:
        print(f"digest-start: drift: {e}", file=sys.stderr)
    try:
        write_phone(root, digest_id)
    except (SystemExit, OSError, ValueError, TypeError) as e:
        print(f"digest-start: phone: {e}", file=sys.stderr)
    try:  # the TTD meter's rate, refreshed by every digest of any project
        ttd_rate()
    except (SystemExit, OSError, ValueError, TypeError) as e:
        print(f"digest-start: ttd: {e}", file=sys.stderr)
    return out



PHONE_RULES_REL = Path("skills") / "trevskills-scrum" / "phone-chat-rules.md"
PHONE_MIN_SECS, PHONE_MAX_BACK_SECS, PHONE_LINES, PHONE_PARKED_SECS, PHONE_FEATURE_CHARS = 86400, 7 * 86400, 50, 3600, 200
PHONE_TAG_END, PHONE_SAVE_START = "(via phone chat)", "Lane: simple \u2014 knowledge save."


def mcp_actions_path() -> Path:
    """The connector's call log (mcp_bridge.actions_log_path): $SCRUM_MCP_ACTIONS_LOG, else mcp-actions.log beside
    projects.json."""
    return Path(os.environ.get("SCRUM_MCP_ACTIONS_LOG") or registry_path().with_name("mcp-actions.log"))


def _phone_calls(since, until):
    """The mcp-actions.log.1 then mcp-actions.log lines with since <= t <= until, malformed lines skipped. Under unittest
    with neither SCRUM_MCP_ACTIONS_LOG nor SCRUM_REGISTRY set, nothing is read (no test reads the real log)."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_MCP_ACTIONS_LOG") and not os.environ.get("SCRUM_REGISTRY"):
        return []
    path = mcp_actions_path()
    return [l for f in (path.with_name(path.name + ".1"), path) for l in _json_lines(f)
            if is_num(l.get("t")) and since <= l["t"] <= until]


def _phone_jobs(since, until, calls):
    """Report lines for every chat-filed job, across the registered projects, updated in [since, until]."""
    filed = {(l.get("project"), l.get("job")) for l in calls if l.get("action") == "scrum_add" and l.get("outcome") == "ok"
             and l.get("job")}
    out = []
    for name, repo in projects().items():
        sroot = repo / "scrum"
        asks = [(at, q) for q in _json_lines(sroot / "questions.log") if (at := _epoch(q.get("date"))) is not None]
        try:
            board_jobs = read_board(sroot).get("jobs") or []
        except SystemExit:
            continue
        for job in board_jobs:
            if not isinstance(job, dict) or not isinstance(job.get("id"), str):
                continue
            at = _epoch(job.get("updatedAt"))
            if at is None or not since <= at <= until:
                continue
            folder = sroot / "jobs" / job["id"]
            try:
                text = (folder / "feature.md").read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            lines = [l.strip() for l in text.splitlines()]
            if not (any(l.endswith(PHONE_TAG_END) or l.startswith(PHONE_SAVE_START) for l in lines)
                    or (name, job["id"]) in filed):
                continue
            reason = job.get("reason") if isinstance(job.get("reason"), str) else ""
            flags = []
            if job.get("stage") == "aborted":
                flags.append("aborted")
            mine = [(t, q) for t, q in asks if str(q.get("job")) == job["id"]]
            for i, (t, q) in enumerate(mine):
                if q.get("kind") != "ask":
                    continue
                nxt = next((t2 for t2, q2 in mine[i + 1:] if q2.get("pick") is not None), None)
                if nxt is None and job.get("stage") == "needs-human":
                    nxt = until
                if nxt is not None and nxt - t > PHONE_PARKED_SECS:
                    flags.append("parked over 1 h")
                    break
            if (folder / "promoted.md").exists() or reason.startswith("moved to "):
                flags.append("wrong lane")
            first = next((l for l in lines if l), "")[:PHONE_FEATURE_CHARS] or "None"
            out.append(f"- {name} {job['id']} [{job.get('stage')}] {', '.join(flags) or 'no flags'}; "
                       f"reason: {reason[:PHONE_FEATURE_CHARS] or 'None'}; feature: {first}")
    return out


def write_phone(root, digest_id) -> None:
    """digests/<NNN>/phone.md, the digester's "Phone chat" input (job 3140). Written only for a project whose repo holds
    PHONE_RULES_REL, and only when the newest earlier phone.md (a digest folder with error.md does not count) ended
    PHONE_MIN_SECS or more ago. Since is that file's Until, never more than PHONE_MAX_BACK_SECS back. `## Calls` counts
    mcp-actions.log lines per action and outcome, the largest reply per action and the newest PHONE_LINES refused or
    error lines; `## Jobs` lists the chat-filed jobs of every registered project updated in the window."""
    root = Path(root)
    if not (root.resolve().parent / PHONE_RULES_REL).is_file():
        return
    until = time.time()
    last = [t for f in (root / "digests").glob("*/phone.md") if f.parent.name != str(digest_id)
            and not f.with_name("error.md").exists()
            for m in [re.search(r"^Until: (.+)$", f.read_text(errors="replace"), re.M)] if m
            if (t := _epoch(m.group(1).strip())) is not None]
    if last and until - max(last) < PHONE_MIN_SECS:
        return
    since = max(max(last, default=0), until - PHONE_MAX_BACK_SECS)
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")
    calls = _phone_calls(since, until)
    out = ["# Phone chat", f"Since: {iso(since)}", f"Until: {iso(until)}", "", "## Calls"]
    if not calls:
        out.append("No calls logged")
    else:
        counts, big = {}, {}
        for l in calls:
            a, o = str(l.get("action")), str(l.get("outcome"))
            counts.setdefault(a, {}).setdefault(o, 0)
            counts[a][o] += 1
            if is_num(l.get("chars")):
                big[a] = max(big.get(a, 0), l["chars"])
        for a in sorted(counts):
            out.append(f"- {a}: " + ", ".join(f"{o} {n}" for o, n in sorted(counts[a].items()))
                       + f"; largest reply {big.get(a, 0)} chars")
        bad = sorted((l for l in calls if l.get("outcome") in ("refused", "error")), key=lambda l: l["t"])[-PHONE_LINES:]
        out += ["", "Newest refused or error calls:"] if bad else []
        out += [f"- {iso(l['t'])} {l.get('action')} {l.get('outcome')} project {l.get('project')} job {l.get('job')} "
                f"chars {l.get('chars')}" for l in reversed(bad)]
    jobs = _phone_jobs(since, until, calls)
    out += ["", "## Jobs"] + (jobs or ["None"])
    (root / "digests" / str(digest_id) / "phone.md").write_text("\n".join(out) + "\n")


PLAN_DRIFT_MARK = "Plan drift audit:"  # write_drift's backlog item, deduped by unless_open
DRIFT_WINDOW, DRIFT_MIN, DRIFT_RATIO = 100, 10, 2  # write_drift: jobs per window, least diverged in the last, times the one before
DRIFT_FILED_RE = re.compile(r"^Audit: filed \(newest job (\d+)\)$", re.M)


def write_drift(root, digest_id) -> str | None:
    """digests/<NNN>/drift.md: the diverged share (board.json `diverged`, missing = false) of the project's last
    DRIFT_WINDOW claimed jobs (digested_ids, on the board, numeric id prefix, by number) and of the DRIFT_WINDOW before,
    then an Audit line. With 2 * DRIFT_WINDOW claimed jobs, a last count of at least DRIFT_MIN and DRIFT_RATIO times the
    one before files one PLAN_DRIFT_MARK item ({p:3}, agent) through cmd_backlog_add(unless_open=PLAN_DRIFT_MARK),
    unless another digest's drift.md filed one for a newest job at or after this window's first. Returns the filed
    item text, else None."""
    claimed, num = digested_ids(root), lambda i: int(m[1]) if (m := re.match(r"(\d+)(?:-|$)", str(i))) else None
    jobs = sorted((num(j.get("id")), j.get("diverged") is True) for j in read_board(root).get("jobs") or []
                  if isinstance(j, dict) and j.get("id") in claimed and num(j.get("id")) is not None)
    last, prev = jobs[-DRIFT_WINDOW:], jobs[-2 * DRIFT_WINDOW:-DRIFT_WINDOW]
    count = lambda w: sum(d for _, d in w)
    span = lambda w: f"{w[0][0]}-{w[-1][0]}" if w else "none"
    share = lambda w: f"{count(w)} diverged ({round(100 * count(w) / len(w)) if w else 0}%)"
    digests = Path(root) / "digests"
    earlier = [(int(m[1]), p.name) for p in digests.iterdir() if DIGEST_RE.fullmatch(p.name) and p.name != digest_id
               and (p / "drift.md").is_file() for m in DRIFT_FILED_RE.finditer((p / "drift.md").read_text())]
    filed, item = max(earlier, default=None), None
    if len(jobs) < 2 * DRIFT_WINDOW:
        audit = f"too few jobs ({len(jobs)} claimed)"
    elif count(last) < DRIFT_MIN or count(last) < DRIFT_RATIO * count(prev):
        audit = "not due"
    elif filed and last[0][0] <= filed[0]:
        audit = f"filed in digest {filed[1]}, inside this window"
    else:
        project = Path(root).resolve().parent.name
        text = (f"{PLAN_DRIFT_MARK} {project}'s diverged share jumped: {share(last)} of the last {DRIFT_WINDOW} claimed "
                f"jobs ({span(last)}) against {share(prev)} of the {DRIFT_WINDOW} before ({span(prev)}), found by digest "
                f"{digest_id}. (a) Sort the `## Diverged` bullets of the done jobs since the last Plan drift audit into "
                "planning gaps and strays. (b) When the project has a master plan, check that every phase bullet has a "
                "backlog item, every phase exit check item has `{needs}` on the open items of its phase, and each item "
                "has `{needs}` on the items of its phase it builds on. (c) Fix those links and file the missing items "
                "with `board.py` backlog commands, which take the board lock. (d) File a backlog item for each stray "
                "that a scrum rule should have stopped.")
        item = next(iter(cmd_backlog_add(root, [text], priority=3, unless_open=PLAN_DRIFT_MARK)), None)
        audit = f"filed (newest job {last[-1][0]})" if item else "open item"
    (digests / digest_id / "drift.md").write_text(f"# Plan drift\nLast {DRIFT_WINDOW} claimed jobs ({span(last)}): "
                                                  f"{share(last)}\nThe {DRIFT_WINDOW} before ({span(prev)}): "
                                                  f"{share(prev)}\nAudit: {audit}\n")
    return item

HISTORY_DIGESTS, HISTORY_DAYS = 5, 14  # write_history: how many earlier digests and how many days of closed backlog items


def write_history(root, digest_id):
    """digests/<NNN>/history.md: the proposals of the last HISTORY_DIGESTS earlier digests across every registered project
    (newest first, with status), and the backlog items closed or retired in the last HISTORY_DAYS days, so the digester
    does not re-propose them. Backlog lines carry no close date except `retired YYYY-MM-DD`, so undated [x] lines are the last 20."""
    me = Path(root).resolve().parent
    repos = [me] + [p for p in projects().values() if p.resolve() != me]
    found = []
    for repo in repos:
        for f in (repo / "scrum" / "digests").glob("*/proposals.json"):
            if not (repo == me and f.parent.name == digest_id):
                try:
                    found.append((f.stat().st_mtime, repo.name, f.parent.name, json.loads(f.read_text())["proposals"]))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
    out = ["# History", "", "## Earlier proposals"]
    for _, name, did, props in sorted(found, reverse=True)[:HISTORY_DIGESTS]:
        for p in props if isinstance(props, list) else []:
            if isinstance(p, dict):
                out.append(f"- {name} {did} {p.get('id')} [{p.get('status', 'pending')}] {p.get('target') or p.get('kind')}: "
                           f"{str(p.get('why'))[:160]}")
    out += ["", "## Backlog closed"]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%d")
    closed = []
    for repo in repos:
        try:
            lines = [l for l in (repo / "scrum" / "backlog.md").read_text().splitlines() if l.startswith("- [x]")]
        except OSError:
            continue
        dated = [(m.group(1), l) for l in lines if (m := re.search(r"retired (\d{4}-\d\d-\d\d)", l))]
        closed += [f"- {repo.name}: {l[6:160]}" for d, l in dated if d >= cutoff]
        closed += [f"- {repo.name}: {l[6:160]}" for l in lines[-20:] if not re.search(r"retired \d{4}", l)]
    (Path(root) / "digests" / digest_id / "history.md").write_text("\n".join(out + closed) + "\n")


def claim_folder(parent):
    """Create the next 3-digit folder (001, 002, ...) under parent and return its name. Caller holds the board lock."""
    parent.mkdir(exist_ok=True)
    name = f"{max((int(p.name) for p in parent.iterdir() if DIGEST_RE.fullmatch(p.name)), default=0) + 1:03d}"
    (parent / name).mkdir()
    return name


WEEKLY_LATE_SECS = 172800  # serve.py weekly_tick runs the cross-project Fable digest in the 7d window's last 2 days


def weekly_dir():
    """The cross-project weekly digests: the trevskills-scrum repo's git-excluded scrum/weekly/ (beside scrum/digests/),
    because headless sessions cannot Write under ~/.claude (job 1733). SCRUM_REGISTRY, when set, moves it to a `weekly`
    folder beside that projects.json (test isolation)."""
    if os.environ.get("SCRUM_REGISTRY"):
        return registry_path().parent / "weekly"
    return Path(__file__).resolve().parents[2] / "scrum" / "weekly"


PULSE_KEEP_SECS = 14 * 86400  # serve.py pulse_tick keeps this much of pulse.log


def pulse_path():
    """The serve.py watchdog's pulse log (one JSON line a tick): $SCRUM_PULSE when set and non-empty, else beside
    projects.json (SCRUM_REGISTRY moves both)."""
    return Path(os.environ.get("SCRUM_PULSE") or registry_path().parent / "pulse.log")


# Every process the scrum runs on its own, for the digest (write_processes): (name, serve.py/board.py functions,
# state files relative to the scrum folder, globs allowed). tests/test_processes.py fails on a watchdog call, *_tick
# or scrum-folder file no entry names, and on a log_process name that is no entry.
PROCESSES = (
    ("Session starts", ("spawn", "auto_continue_tick", "play_queue_tick", "auto_resume", "auto_play", "idle_claim",
                        "start_ready", "wake_waiting", "queue_ready_waiting", "sweep_parents", "main_ff_tick", "terminal_batch_tick",
                        "resume_budget", "hand_queue_tick", "parked_resume_tick", "launch_queued", "sweep_due"), ()),
    ("Stalls and exits", ("cmd_watchdog", "respawn_exited", "record_outcomes", "cmd_migrate_paused", "claude_migrate", "read_board"),
     ("questions.log",)),
    ("Full E2E on main", ("e2e_full_tick", "e2e_full_run", "hot_stop_tick", "e2e_full_durations", "e2e_full_perf_log", "e2e_full_slower",
                          "e2e_full_perf_backlog"),
     ("e2e-full.json", "e2e-full.log", "e2e-full-rerun.log", "e2e-perf.jsonl")),
    ("UI sweep", ("ui_sweep_tick", "cmd_ui_sweep_record", "hot_stop_tick"), ("ui-sweep.json", "ui-sweep/*/review.md")),
    ("Prod error sweep", ("prod_errors_tick",), ("prod-errors.json",)),
    ("Auto answer", ("auto_answer_tick", "auto_answer_bg", "auto_answer_candidate"), ("auto-answer.json",)),
    ("Stuck stops", ("stuck_tick",), ()),
    ("Port sweep", ("port_sweep_tick", "slow_ticks_bg", "cmd_port_sweep", "port_sweep"), ()),
    ("Actions alerts", ("actions_alert", "checkout_alert_refresh", "checkout_alert_bg"), ()),
    ("Disk reclaim", ("reclaim_disk", "shop_reclaim_tick", "shop_reclaim",
                      "shop_stats", "refresh_shop_stats"), ()),
    ("Idle cleanup", ("idle_cleanup", "idle_cleanup_bg", "stop_dev_servers", "stop_orphans", "stop_headless_chrome",
                      "docker_tick", "prune_worktrees", "prune_worktrees_bg"), ()),
    ("Leftover sessions", ("stop_leftovers", "stop_tree", "process_scan"), ()),
    ("Two sessions", ("stop_two_sessions",), ()),
    ("Same tests", ("stop_same_tests",), ()),
    ("CPU hogs", ("report_hogs",), ()),
    ("E2E lock reaps", ("e2e_lock_reap", "render_reap_tick"), ()),
    ("E2E runaway stop", ("e2e_runaway_tick",), ()),
    ("Agent links", ("agent_links_tick",), ()),
    ("Digest retry", ("digest_retry_tick",), ()),
    ("Digest", ("digest_ended",), ()),
    ("Weekly digest", ("weekly_tick",), ("weekly/*/error.md",)),
    ("Cloud jobs", ("cloud_tick", "offload_tick", "offload_tick_bg", "cloud_tick_bg", "cmd_cloud_sync", "cmd_cloud_claim", "api_merge_tick", "shop_tick", "shop_tick_bg", "write_shop_room",
                    "shop_tunnel_tick", "project_notes_tick", "shop_limit_tick"), ()),
    ("Usage windows", ("window_tick", "window_tick_bg", "usage_refresh_tick", "free_reset_scan_tick", "hard_stop_tick"), ("windows",)),
    ("Pulse", ("pulse_tick", "publish_busy", "record_cpu_sample", "mac_limit_tick", "cooldown_chime", "cooldown_boot_end", "cooldown_eta_tick",
               "restart_when_safe_tick",
               "shop_cool_sync", "shop_resume_parked"), ()),
    ("Stuck alert", ("stuck_alert", "stuck_process", "disk_alert_tick", "claude_missing_tick", "tailnet_down_tick", "signin_alert_tick", "free_reset_alert_tick", "shop_unready_tick", "notes_backup_tick"), ()),
    ("Live checks", ("live_check_tick",), ("jobs/*/live-checks.json",)),
    ("Run all and triage", ("cmd_runall_start", "cmd_triage_start", "cmd_triage_apply"), ("triage/*",)),
    ("Roadmap and BigBoy", ("cmd_roadmap_next",), ("roadmap.md", "jobs/*/track-*.md", "jobs/*/bigboy-review.md")),
    ("Backlog ranking", ("cmd_rank_backlog",), ("jev.log",)),
    ("Watchdog", ("timed_step", "watchdog_loop", "login_session_tick"), ()),
    ("Held items", (), ("held.md",)),
    ("Vendor replies", ("reply_tick", "reply_tick_bg"), ("reply-hits.json",)),
    ("Note taker", ("note_tick", "note_tick_bg"), ()),
    ("Manual checks", ("cmd_manual_add",), ("manual-checks.md",)),
)


def processes_path():
    """The machine-wide process run log (one JSON line a run, log_process), beside pulse.log (SCRUM_PULSE moves it)."""
    return pulse_path().with_name("processes.log")


def _append_log(path: Path, record: dict, label: str) -> None:
    """Append record as one JSON line to path (log_process, log_waste). When the first line is older than
    PULSE_KEEP_SECS plus a day (or unreadable, or has no numeric t), the file is first rewritten (<name>.tmp +
    os.replace) to the last PULSE_KEEP_SECS, which serve.pulse_tick uses for pulse.log; no lock, so a line appended during a
    rotation may be lost. Never raises: an OSError prints one `<label>: ` stderr line. Under unittest the real default
    ~/.claude/trevskills-scrum/<name> is never written (a silent return)."""
    if "unittest" in sys.modules and path == Path.home() / ".claude" / "trevskills-scrum" / path.name:
        return  # a test run would add fixture lines to the live log the digest reads
    now = record["t"]
    line = json.dumps(record, default=str)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                first = json.loads(f.readline() or "{}")
        except OSError:
            first = {}  # no file yet: nothing to rotate
        except ValueError:
            first = {"t": None}  # a malformed first line never ages out by itself: rotate it away
        if first and not (isinstance(first, dict) and is_num(first.get("t")) and first["t"] >= now - PULSE_KEEP_SECS - 86400):
            keep = [l for l in _json_lines(path) if is_num(l.get("t")) and l["t"] >= now - PULSE_KEEP_SECS]
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text("".join(json.dumps(l) + "\n" for l in keep))
            os.replace(tmp, path)
        with open(path, "a") as f:
            f.write(line + "\n")
    except OSError as e:
        print(f"{label}: {e}", file=sys.stderr)


def log_process(process: str, result: str, **fields) -> None:
    """Append one {"t", "process", "result", **fields} JSON line to processes_path() through _append_log (rotation,
    never raises, `processes: ` stderr prefix, unittest guard): one PROCESSES entry's run, for the digest's
    processes.md (write_processes). A `repo` field is stored as its realpath."""
    if "repo" in fields:
        try:
            fields["repo"] = os.path.realpath(str(fields["repo"]))  # a relative repo would resolve against the digest's cwd
        except (OSError, ValueError):
            pass  # unresolvable: keep as given, never raise
    _append_log(processes_path(), {"t": int(time.time()), "process": process, "result": result, **fields}, "processes")


WASTE_KINDS = ("two-sessions", "same-tests", "leftover", "cpu-hog", "orphan", "mem-hog")  # log_waste: the wasted-work catches (BigBoy 1165)


def waste_path():
    """The machine-wide wasted-work catch log (one JSON line a catch, log_waste), beside pulse.log (SCRUM_PULSE moves it)."""
    return pulse_path().with_name("waste.log")


def log_waste(kind: str, project, jobs, pids, cpu_min, **fields) -> None:
    """Append one {"t", "kind", "project", "jobs", "pids", "cpu_min", **fields} JSON line to waste_path() through
    _append_log, for the digest's waste.md (write_waste). project is a registered project name or None; jobs and pids
    are lists. A kind not in WASTE_KINDS writes nothing and prints one `waste: unknown kind '<kind>'` stderr line.
    Never raises."""
    if kind not in WASTE_KINDS:
        print(f"waste: unknown kind {kind!r}", file=sys.stderr)
        return
    _append_log(waste_path(), {"t": int(time.time()), "kind": kind, "project": project, "jobs": jobs, "pids": pids,
                               "cpu_min": cpu_min, **fields}, "waste")


def pulse_auto(lines, project=None):
    """[(t, auto)] for each pulse.log line (board._json_lines) with a numeric t, in file order: auto is True when the
    line's projects.<project>.auto is True (any project's, when project is None)."""
    out = []
    for l in lines:
        ps = l.get("projects") if isinstance(l.get("projects"), dict) else {}
        if is_num(l.get("t")):
            vals = [ps.get(project)] if project is not None else list(ps.values())
            out.append((l["t"], any(isinstance(v, dict) and v.get("auto") is True for v in vals)))
    return out


def _pulse_since(root, digest_id):
    """The jobs.txt mtime of the newest digest before digest_id with no error.md, or None (every pulse line counts)."""
    d = Path(root) / "digests"
    for p in sorted((x for x in d.iterdir() if DIGEST_RE.fullmatch(x.name) and x.name < digest_id), reverse=True):
        try:
            if not (p / "error.md").exists():
                return (p / "jobs.txt").stat().st_mtime
        except OSError:
            pass
    return None


def _pulse_since_any(root, digest_id):
    """The newest of _pulse_since(root, digest_id) and every other registered project's (projects(), this repo skipped
    by resolved path) digest jobs.txt mtime, or None when none counts: pulse.log is machine-wide, so write_pulse never
    re-reports what another project's digest already did. A digest counts when its name matches DIGEST_RE, it has no
    error.md and its jobs.txt mtime is before this digest's own digests/<digest_id>/jobs.txt mtime (now when missing).
    An OSError on a project's digests skips that project."""
    found = [t] if (t := _pulse_since(root, digest_id)) is not None else []
    cutoff = _mtime(Path(root) / "digests" / digest_id / "jobs.txt")
    cutoff = time.time() if cutoff is None else cutoff
    me = Path(root).resolve().parent
    for repo in projects().values():
        try:
            if repo.resolve() == me:
                continue
            for p in (repo / "scrum" / "digests").iterdir():
                if DIGEST_RE.fullmatch(p.name) and not (p / "error.md").exists():
                    if (at := _mtime(p / "jobs.txt")) is not None and at < cutoff:
                        found.append(at)
        except OSError:
            continue
    return max(found, default=None)


def _board_job(cache, name, n):
    """Project `name`'s board job numbered n, or None (a project not in projects(), an unreadable board or a missing
    job). cache: {name: board jobs}."""
    if name not in cache:
        try:
            cache[name] = read_board(projects()[name] / "scrum")["jobs"]
        except (KeyError, OSError, ValueError, SystemExit):
            cache[name] = []
    return next((j for j in cache[name] if (m := re.match(r"(\d+)-", str(j.get("id")))) and int(m.group(1)) == n), None)


PULSE_TICK_CAP_S = 120  # write_pulse: a pulse.log line counts as at most this many seconds (a gap means no ticks)
PULSE_STRETCH_MIN = 30  # write_pulse: an idle stretch over this many rounded minutes is listed with its times
PULSE_LAST_S = 60  # write_pulse: the last line counts one tick


def write_pulse(root, digest_id):
    """digests/<NNN>/pulse.md: pulse.log totals since the newest digest of any registered project (_pulse_since_any:
    pulse.log is machine-wide, so every figure below uses that one window). Lines sort by time; a line lasts
    the seconds to the next line, capped at PULSE_TICK_CAP_S (the last line PULSE_LAST_S), so no total passes the window plus one
    tick, however many lines a minute holds; totals are rounded whole minutes. Only projects with Auto continue on
    (`auto` True; a line without it is off) count toward idle. Idle with claimable work (no session, no cool-down,
    some auto-on project with claimable or waiting work, and the line's cpu_load and swap within MAX_CPU_LOAD_PCT /
    MAX_SWAP_PCT; then, only when one qualifies, `Idle stretches over PULSE_STRETCH_MIN min:` each stretch whose
    rounded minutes pass it, oldest first, joined by `; `: its first idle line's t to its last idle line's t plus that
    line's seconds), held by machine guard (would be idle but over either limit; ends an idle stretch), gated (would be
    idle, within both limits, but the line's top-level `gates` (serve.py pulse_tick) is non-empty, or no auto-on
    project has claimable work and every auto-on project with waiting work has non-empty `gates`; ends an idle
    stretch; minutes per token, overlap:<id> counted as overlap; a missing or null `gates` is ungated), idle held by
    cool down (no session, cool-down, some claimable or waiting work), idle paused (no session, no cool-down, work
    only in projects with Auto continue off), idle held by the machine guard (would be idle with claimable work, but
    the line's `guard` (serve.py pulse_tick) is a non-empty string; ends an idle stretch; a line without it counts
    as before), peaks, claims during cool-down (each job number in a rise of a project's numeric top job number
    between two lines at most PULSE_TICK_CAP_S apart; a null top in the earlier line is 0, a project absent from it
    rises nothing; only jobs on the board (_board_job), started_by hand listed apart as Hand-started, started_by shop
    skipped: cool-down never stops the shop, started_by digest skipped: serve.py digest_apply's bookkeeping job), claims while
    CPU load over 500% (only the lines' `started` entries, serve.py's own non-manual starts, whose launch-time `cpu`
    is a number over 500; a missing or malformed `started` adds nothing), other starts while CPU load over 500% (rise
    jobs at a line whose cpu_load is over 500 that no `started` entry names (started_by runall and shop skipped): hand, unregistered (project not in
    projects()) or other; a registered project's job off the board is skipped), minutes the focus project had
    claimable work while another project was busy, and every claim (any cool-down or load, less hand) by its board
    job's `account` (none: the first account; job not on the board: unknown), in accounts() order. A line's per-project
    readings count only for projects in projects() (test fixtures never inflate a total; Other starts still names an
    unregistered one); no filter when it is empty."""
    since = _pulse_since_any(root, digest_id)
    lines = sorted((l for l in _json_lines(pulse_path()) if is_num(l.get("t")) and "orphan_killed" not in l
                    and "idle_release" not in l and "login_session_gone" not in l
                    and (since is None or l["t"] >= since)),  # serve.py stop_orphans' kill lines are no tick
                   key=lambda l: l["t"])  # in time order, so no total passes the window when two writers interleave
    out = [f"# Pulse: digest {digest_id}", ""]
    if not lines:
        out.append("No pulse lines since the last digest.")
    else:
        known = set(projects())
        raw = lambda l: {k: v for k, v in (l.get("projects") if isinstance(l.get("projects"), dict) else {}).items()
                         if isinstance(v, dict)}
        projs = lambda l: {k: v for k, v in raw(l).items() if not known or k in known}  # test fixtures count nothing
        pos = lambda v: is_num(v) and v > 0
        over = lambda l, key, cap: is_num(l.get(key)) and l[key] > cap
        gates = lambda v: [g for g in v if isinstance(g, str)] if isinstance(v, list) else []
        idle = cooled = paused = guard = streak = longest = nonfocus = gated = guarded = 0
        by_gate, stretches = {}, []  # stretches: [first idle t, last idle t + its secs, streak secs] per idle stretch
        for l, nxt in zip(lines, lines[1:] + [None]):
            dt = min(nxt["t"] - l["t"], PULSE_TICK_CAP_S) if nxt else PULSE_LAST_S
            ps = projs(l)
            on = [p for p in ps.values() if p.get("auto") is True]  # Auto continue off never counts as idle
            work = lambda p: pos(p.get("claimable")) or pos(p.get("waiting"))
            if l.get("sessions") == 0 and not l.get("cooldown") and any(work(p) for p in on):
                # a project's gates gate it when it has no claimable work, or when they hold a `held:<why>` token
                # (serve.py pulse_tick: the hold that skipped its ready job or run-all start)
                waits = [[g for g in gates(p.get("gates")) if not pos(p.get("claimable")) or g.startswith("held:")]
                         for p in on if work(p)]
                why = gates(l.get("gates")) or (sum(waits, []) if all(waits) else [])
                if over(l, "cpu_load", MAX_CPU_LOAD_PCT) or over(l, "swap", MAX_SWAP_PCT):
                    guard, streak = guard + dt, 0
                elif why:
                    gated, streak = gated + dt, 0
                    for g in dict.fromkeys("overlap" if g.startswith("overlap:") else g for g in why):
                        by_gate[g] = by_gate.get(g, 0) + dt
                elif isinstance(l.get("guard"), str) and l["guard"]:
                    guarded, streak = guarded + dt, 0
                else:
                    if not streak:  # this line starts a stretch
                        stretches.append([l["t"], 0, 0])
                    idle, streak = idle + dt, streak + dt
                    longest = max(longest, streak)
                    stretches[-1][1:] = [l["t"] + dt, streak]
            else:
                streak = 0
                if l.get("sessions") == 0 and any(work(p) for p in ps.values()):
                    if l.get("cooldown"):
                        cooled += dt
                    else:
                        paused += dt  # work only in projects with Auto continue off
            f = l.get("focus") if isinstance(l.get("focus"), str) else None
            if pos(ps.get(f, {}).get("claimable")) and any(p.get("busy") is True for k, p in ps.items() if k != f):
                nonfocus += dt
        idle, cooled, paused, guard, longest, nonfocus, gated, guarded = (
            round(x / 60) for x in (idle, cooled, paused, guard, longest, nonfocus, gated, guarded))
        long_idle = [(a, b, m) for a, b, secs in stretches if (m := round(secs / 60)) > PULSE_STRETCH_MIN]
        num = lambda j: str(int(m[1])) if (m := re.match(r"(\d+)-", j)) else j
        hot, started = {}, set()
        for l in lines:
            for e in l.get("started") if isinstance(l.get("started"), list) else []:
                if isinstance(e, dict) and isinstance(e.get("project"), str) and isinstance(e.get("job"), str):
                    started.add((e["project"], num(e["job"])))
                    if is_num(e.get("cpu")) and e["cpu"] > 500:
                        hot.setdefault(e["project"], []).append(num(e["job"]))
        claimed, handed, boards, by_acc = {}, {}, {}, {}
        others = {"hand": {}, "unregistered": {}, "other": {}}
        names = [a.name for a in accounts()]
        for a, b in zip(lines, lines[1:]):
            if b["t"] - a["t"] > PULSE_TICK_CAP_S:
                continue  # a gap: the rise may span a reset or pruned board, so it counts no claim
            pa, pb = raw(a), raw(b)  # unfiltered, so Other starts can name an unregistered project
            for name, p in pb.items():
                was, top = pa.get(name, {}).get("top"), p.get("top")
                if name in pa and was is None:
                    was = 0  # no jobs yet: the first job is a claim
                if not (is_num(was) and is_num(top) and top > was):
                    continue
                for n in range(int(was) + 1, int(top) + 1):
                    job = _board_job(boards, name, n)
                    hand = (job or {}).get("started_by") == "hand"
                    shop = (job or {}).get("started_by") == "shop"  # a shop Mac claim: cool-down and this Mac's CPU never hold the shop
                    if (is_num(b.get("cpu_load")) and b["cpu_load"] > 500 and (name, str(n)) not in started
                            and (job or {}).get("started_by") != "runall" and not shop):  # a run-all job creation is no start: its launch is a later serve.py start
                        group = "unregistered" if name not in known else None if job is None else "hand" if hand else "other"
                        if group:  # a registered project's job off the board: pruned or reset, no start to name
                            others[group].setdefault(name, []).append(str(n))
                    if known and name not in known:
                        continue  # an unregistered project's rise is no claim
                    digest = (job or {}).get("started_by") == "digest"  # digest_apply's bookkeeping job: no claim, not Trevor's
                    if (job is not None and b.get("cooldown") is True and not shop and not digest
                            and (job or {}).get("started_by") != "runall"):  # a run-all job creation is no claim, as for the CPU check above
                        (handed if hand else claimed).setdefault(name, []).append(str(n))
                    if hand:
                        continue
                    acc = "unknown" if job is None else job.get("account") or names[0]  # no account: the first
                    by_acc[acc] = by_acc.get(acc, 0) + 1
        jobs = lambda d: ", ".join(f"{n} {' '.join(v)}" for n, v in d.items())
        count = lambda d: f"{sum(map(len, d.values()))}" + (" — " + jobs(d) if d else "")
        groups = [f"{g} {jobs(d)}" for g, d in others.items() if d]

        def peak(key):
            nums = [l for l in lines if is_num(l.get(key))]
            return max(nums, key=lambda l: l[key]) if nums else None
        s, c = peak("sessions"), peak("cpu_load")
        focus = next((l["focus"] for l in reversed(lines) if isinstance(l.get("focus"), str)), "none")
        out += [f"Window: {_iso(lines[0]['t'], 'minutes')} to {_iso(lines[-1]['t'], 'minutes')} · ticks: {len(lines)}",
                f"Idle with claimable work: {idle} min (longest stretch {longest} min)",
                *([f"Idle stretches over {PULSE_STRETCH_MIN} min: " + "; ".join(
                    f"{_iso(a, 'minutes')} to {_iso(b, 'minutes')} ({m} min)" for a, b, m in long_idle)] if long_idle else []),
                f"Gated with claimable work: {gated} min"
                + (" (" + ", ".join(f"{g} {round(v / 60)}" for g, v in by_gate.items()) + ")" if gated else ""),
                f"Held by machine guard: {guard} min",
                f"Idle held by cool down: {cooled} min",
                f"Idle paused: Auto continue off: {paused} min",
                f"Idle held by the machine guard: {guarded} min",
                f"Peak sessions: {s['sessions']} at {_iso(s['t'], 'minutes')}" if s else "Peak sessions: unknown",
                f"Peak CPU load: {c['cpu_load']:.0f}% at {_iso(c['t'], 'minutes')}" if c else "Peak CPU load: unknown",
                f"Claims during cool down: {count(claimed)}",
                f"Hand-started during cool down: {count(handed)}",
                f"Claims while CPU load over 500%: {count(hot)}",
                f"Other starts while CPU load over 500%: {sum(len(v) for d in others.values() for v in d.values())}"
                + (" — " + "; ".join(groups) if groups else ""),
                f"Non-focus work while focus had claimable work: {nonfocus} min (focus: {focus})",
                "Claims by account: " + (", ".join(f"{k} {by_acc[k]}" for k in sorted(by_acc, key=lambda k: (
                    k == "unknown", names.index(k) if k in names else len(names)))) or "none")]
    (Path(root) / "digests" / digest_id / "pulse.md").write_text("\n".join(out) + "\n")


PROCESSES_NEWEST = 10  # write_processes: run lines and changed glob matches shown per process


def write_processes(root, digest_id):
    """digests/<NNN>/processes.md: per PROCESSES entry, in order, its code, its processes.log runs since the last
    digest (_pulse_since; none: every line) and its state files. A run counts when its t is numeric and at or after the
    cutoff, its process is the entry's name and its result a string; a run whose `repo` resolves to another checkout
    than root's parent is left out (no repo: every project's). Runs: the count by result (most first, ties by name),
    false alarms (a fail whose string head a later counted pass of the same process has), and the time from numeric
    `secs` (whole minutes), then the PROCESSES_NEWEST newest lines, newest first, then for each result with none
    among them its 3 slowest runs by `secs`. Files: a plain path is missing,
    changed since the last digest (mtime at or after the cutoff, or no cutoff) or unchanged; a glob lists its changed
    matches relative to root, sorted, PROCESSES_NEWEST at most."""
    since = _pulse_since(root, digest_id)
    me = os.path.realpath(Path(root).parent)
    show = lambda v: v if isinstance(v, str) else json.dumps(v, default=str)
    changed = lambda p: since is None or p.stat().st_mtime >= since
    runs = [l for l in _json_lines(processes_path()) if is_num(l.get("t")) and (since is None or l["t"] >= since)
            and isinstance(l.get("process"), str) and isinstance(l.get("result"), str)
            and ("repo" not in l or os.path.realpath(str(l["repo"])) == me)]
    runs = [l for _, l in sorted(enumerate(runs), key=lambda x: (x[1]["t"], x[0]))]  # time order, file order on ties
    out = [f"# Processes: digest {digest_id}", "",
           f"Since: {_iso(since, 'minutes')}" if since is not None else "Since: the start"]
    for name, code, files in PROCESSES:
        mine = [l for l in runs if l["process"] == name]
        out += ["", f"## {name}", "Code: " + (", ".join(code) or "none")]
        if mine:
            counts = {}
            for l in mine:
                counts[l["result"]] = counts.get(l["result"], 0) + 1
            line = f"Runs: {len(mine)} (" + ", ".join(
                f"{r} {n}" for r, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))) + ")"
            alarms = sum(1 for i, l in enumerate(mine) if l["result"] == "fail" and isinstance(l.get("head"), str)
                         and any(m["result"] == "pass" and m.get("head") == l["head"] for m in mine[i + 1:]))
            if alarms:
                line += f" · false alarms: {alarms}"
            secs = [l["secs"] for l in mine if is_num(l.get("secs"))]
            if secs:
                line += f" · time: {round(sum(secs) / 60)} min total, longest {round(max(secs) / 60)} min"
            out.append(line)
            newest = mine[-PROCESSES_NEWEST:]
            slowest = []  # digest 044: a result with no newest line still shows its 3 slowest runs
            for r in sorted(counts.keys() - {l["result"] for l in newest}):
                slowest += sorted((l for l in mine if l["result"] == r and is_num(l.get("secs"))),
                                  key=lambda l: -l["secs"])[:3]
            for l in newest[::-1] + slowest:
                rest = " ".join(f"{k}={show(v)}" for k, v in l.items() if k not in ("t", "process", "result"))
                out.append(f"- {_iso(l['t'], 'minutes')} {l['result']}" + (f" {rest}" if rest else ""))
        else:
            out.append("Runs: none logged since the last digest")
        out.append("Files:" if files else "Files: none")
        for f in files:
            if "*" in f:
                hits = sorted(str(p.relative_to(root)) for p in Path(root).glob(f) if changed(p))
                more = f" (+{len(hits) - PROCESSES_NEWEST} more)" if len(hits) > PROCESSES_NEWEST else ""
                out.append(f"- {f}: " + (", ".join(hits[:PROCESSES_NEWEST]) + more if hits
                                         else "none changed since the last digest"))
            else:
                p = Path(root) / f
                out.append(f"- {f}: " + ("missing" if not p.exists() else "changed since the last digest"
                                         if changed(p) else "unchanged"))
    (Path(root) / "digests" / digest_id / "processes.md").write_text("\n".join(out) + "\n")


MEM_HOG_SCRUM_NAMES = ("scrum sessions", "node", "next-server", "Docker VM")  # write_waste keeps a mem-hog catch with one of these names
MEM_HOG_SCRUM_CMDS = ("/.claude/worktrees/scrum-", "--headless", "ms-playwright")  # ...or whose cmds hold one of these


def write_waste(root, digest_id):
    """digests/<NNN>/waste.md: every project's waste.log catches since the last digest (_pulse_since_any, as write_pulse
    takes it: waste.log is machine-wide, so a catch another project's newer digest already reported is left out; none:
    every line). A catch counts when its t is numeric (not a bool) and at or after the cutoff and its kind is in WASTE_KINDS.
    `## Counts` gives each kind's catches in WASTE_KINDS order (zeros too; a catch naming two jobs counts once), then
    `## Catches` one line per catch, oldest first (file order on ties): `- <UTC time> <kind>` and every other key as
    key=value, strings bare and other values as JSON. With no catch the file is `No catches since the last digest`.
    A mem-hog catch is left out (and counted in one `- mem-hog left out: <n> (not a scrum process)` line under `## Counts`,
    when n > 0) unless its `name` is in MEM_HOG_SCRUM_NAMES or one of its `cmds` holds a MEM_HOG_SCRUM_CMDS marker:
    Trevor's own apps (Spotify) are not scrum waste.
    Last, `## Top CPU steps`: _top_cpu_steps (job 3175), also when there are no catches."""
    since = _pulse_since_any(root, digest_id)
    show = lambda v: v if isinstance(v, str) else json.dumps(v, default=str)
    catches = [l for l in _json_lines(waste_path()) if is_num(l.get("t")) and (since is None or l["t"] >= since)
               and isinstance(l.get("kind"), str) and l["kind"] in WASTE_KINDS]
    scrum_mem = lambda l: l.get("name") in MEM_HOG_SCRUM_NAMES or any(
        isinstance(c, str) and m in c for c in (l.get("cmds") if isinstance(l.get("cmds"), list) else []) for m in MEM_HOG_SCRUM_CMDS)
    left_out = sum(1 for l in catches if l["kind"] == "mem-hog" and not scrum_mem(l))
    catches = [l for l in catches if l["kind"] != "mem-hog" or scrum_mem(l)]
    catches = [l for _, l in sorted(enumerate(catches), key=lambda x: (x[1]["t"], x[0]))]  # time order, file order on ties
    path = Path(root) / "digests" / digest_id / "waste.md"
    top = _top_cpu_steps(since)
    if not catches:
        path.write_text("No catches since the last digest\n" + ("\n## Top CPU steps\n" + "\n".join(top) + "\n" if top else ""))
        return
    out = [f"# Waste: digest {digest_id}", "", f"Since: {_iso(since, 'minutes')}" if since is not None else "Since: the start",
           "", "## Counts"]
    out += [f"- {k}: {sum(1 for l in catches if l['kind'] == k)}" for k in WASTE_KINDS]
    if left_out:
        out.append(f"- mem-hog left out: {left_out} (not a scrum process)")
    out += ["", "## Catches"]
    for l in catches:
        rest = " ".join(f"{k}={show(v)}" for k, v in l.items() if k not in ("t", "kind"))
        out.append(f"- {_iso(l['t'], 'minutes')} {l['kind']}" + (f" {rest}" if rest else ""))
    if top:
        out += ["", "## Top CPU steps", *top]
    path.write_text("\n".join(out) + "\n")


TOP_CPU_STEPS = 5  # write_waste: runs listed under ## Top CPU steps
STEP_CPU_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (\S+) (.+) wait=(\d+(?:\.\d+)?)s run=(\d+(?:\.\d+)?)s "
                         r"cpu=(\d+(?:\.\d+)?)s load5=(\d+(?:\.\d+)?) cores=(\d+)$")


def heavy_steps_path():
    """buildlock.py's heavy-steps.log: $SCRUM_HEAVY_STEPS_LOG when set and non-empty, else beside pulse_path()'s file."""
    return Path(os.environ.get("SCRUM_HEAVY_STEPS_LOG") or pulse_path().with_name("heavy-steps.log"))


def _top_cpu_steps(since):
    """`- <UTC time> <stem> <cwd> cpu=<s>s wait=<s>s run=<s>s load5=<n> cores=<n>` for the TOP_CPU_STEPS heavy-steps.log
    runs at or after `since` (None: all) with the most cpu seconds, earlier line first on a tie. A line without cpu=, a
    malformed line or timestamp, or an unreadable log is skipped."""
    try:
        text = heavy_steps_path().read_text(errors="replace")
    except OSError:
        return []
    runs = []
    for l in text.splitlines():
        m = STEP_CPU_RE.match(l)
        if not m:
            continue
        try:
            at = datetime.strptime(m[1], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if since is None or at >= since:
            runs.append((-float(m[6]), len(runs), f"- {_iso(at, 'minutes')} {m[2]} {m[3]} cpu={m[6]}s wait={m[4]}s "
                                                   f"run={m[5]}s load5={m[7]} cores={m[8]}"))
    return [r[2] for r in sorted(runs)[:TOP_CPU_STEPS]]


MODEL_RANK = {"haiku": 0, "sonnet": 1, "opus": 2, "fable": 3}  # write_tokens' pricier-model rule, cheapest first
TOKENS_FLAG = {"median_x": 2, "top": 3, "agent_share": 0.4, "agent_share_min_usd": 1.00, "round_share": 0.8,
              "top_cost_min_usd": 1.00}  # write_tokens' ## Flagged limits
TOKENS_TRANSCRIPTS = 6  # transcript lines under a flagged job's costliest agent


def _model_family(model):
    """The MODEL_RANK family a transcript model string names, else None (`<synthetic>`, a missing model)."""
    return next((f for f in MODEL_RANK if f in model.lower()), None) if isinstance(model, str) else None


def _token_reasons(job, usd, groups, lane_median, top, scale=1.0):
    """write_tokens' ## Flagged reasons for one job, in the fixed order: pricier model than the agent's pin, over
    TOKENS_FLAG median_x its lane median, a top-cost job costing at least top_cost_min_usd, one of 2 or more agents over agent_share of a job costing at least agent_share_min_usd, a
    reviewer's later round at round_share or more of its round 1. A scale over 1 (write_tokens: the job's changed files over the lane's median file count) multiplies lane_median first and shows as `, N.Nx files`. (write_tokens adds _two_sessions and _two_agents after them.)"""
    out, by_agent, by_round = [], {}, {}
    for (agent, rnd, model), (_, a) in groups.items():
        by_agent[agent] = by_agent.get(agent, 0) + a
        by_round[agent, rnd] = by_round.get((agent, rnd), 0) + a
    for (agent, _, model), _ in sorted(groups.items(), key=lambda g: -g[1][1]):
        pin, fam = agent_pin(agent) if agent != "main" else None, _model_family(model)
        reason = f"{agent} ran on {model}, pinned {pin}"
        if pin in ("sonnet", "haiku") and fam and MODEL_RANK[fam] > MODEL_RANK[pin] and reason not in out:
            out.append(reason)
    note = ""
    if lane_median and scale > 1:
        lane_median, note = lane_median * scale, f", {scale:.1f}x files"
    if lane_median and usd > TOKENS_FLAG["median_x"] * lane_median:
        out.append(f"{usd / lane_median:.1f}x lane median (${lane_median:.2f}{note})")
    if job in top and usd >= TOKENS_FLAG["top_cost_min_usd"]:
        out.append("top 3 cost")
    for agent, a in sorted(by_agent.items(), key=lambda x: -x[1]):  # a one-agent job is always 100% that agent
        if usd >= TOKENS_FLAG["agent_share_min_usd"] and len(by_agent) > 1 and a > TOKENS_FLAG["agent_share"] * usd:
            out.append(f"{agent} {100 * a / usd:.0f}% of job cost")
    for (agent, rnd), a in sorted(by_round.items(), key=lambda x: (x[0][0], x[0][1] or 0)):
        base = by_round.get((agent, 1), 0)
        if agent.startswith("scrum-review-") and isinstance(rnd, int) and rnd >= 2 and base > 0 \
                and a >= TOKENS_FLAG["round_share"] * base:
            out.append(f"{agent} round {rnd} ${a:.2f} = {100 * a / base:.0f}% of round 1 ${base:.2f}")
    return out


def _two_sessions(rows):
    """write_tokens' `two sessions` reasons for one job's rows: for each agent type, every pair of its subagent
    transcripts under different parent sessions (<session>/subagents/agent-*.jsonl -> <session>) whose spans (min to max
    ts of that transcript's rows) overlap. Each reads `two sessions: <agent> HH:MM-HH:MM and HH:MM-HH:MM, wasted $x`,
    the USD being the shorter run's (local time)."""
    runs = {}
    for r in rows:
        p = Path(r["transcript"])
        if p.parent.name != "subagents":
            continue
        run = runs.setdefault((r["agent"], str(p)), {"parent": p.parent.parent, "lo": r["ts"], "hi": r["ts"], "usd": 0})
        run["lo"], run["hi"], run["usd"] = min(run["lo"], r["ts"]), max(run["hi"], r["ts"]), run["usd"] + row_cost(r)
    out, hm = [], lambda t: datetime.fromtimestamp(t).strftime("%H:%M")
    items = sorted(runs.items(), key=lambda kv: (kv[0][0], kv[1]["lo"], kv[0][1]))
    for i, ((agent, _), a) in enumerate(items):
        for (agent2, _), b in items[i + 1:]:
            if agent2 == agent and a["parent"] != b["parent"] and a["lo"] < b["hi"] and b["lo"] < a["hi"]:
                short = min(a, b, key=lambda x: (x["hi"] - x["lo"], x["usd"]))
                out.append(f"two sessions: {agent} {hm(a['lo'])}-{hm(a['hi'])} and {hm(b['lo'])}-{hm(b['hi'])}, "
                           f"wasted ${short['usd']:.2f}")
    return out


def _two_agents(rows):
    """write_tokens' `two agents` reasons for one job's rows: every pair of subagent transcripts of the same agent type
    under the SAME parent session, naming the same job in their own first prompt (row `prompt_job`), whose spans overlap.
    Runs with no prompt job or the unknown agent `subagent` are skipped. Reads `two agents: <agent> HH:MM-HH:MM and
    HH:MM-HH:MM, wasted $x`, the USD being the shorter run's (local time)."""
    runs = {}
    for r in rows:
        p = Path(r["transcript"])
        pj = r.get("prompt_job")
        if p.parent.name != "subagents" or r["agent"] == "subagent" or not isinstance(pj, str) or not pj:
            continue
        run = runs.setdefault((r["agent"], str(p)), {"parent": p.parent.parent, "job": pj, "lo": r["ts"],
                                                     "hi": r["ts"], "usd": 0})
        run["lo"], run["hi"], run["usd"] = min(run["lo"], r["ts"]), max(run["hi"], r["ts"]), run["usd"] + row_cost(r)
    out, hm = [], lambda t: datetime.fromtimestamp(t).strftime("%H:%M")
    items = sorted(runs.items(), key=lambda kv: (kv[0][0], kv[1]["lo"], kv[0][1]))
    for i, ((agent, _), a) in enumerate(items):
        for (agent2, _), b in items[i + 1:]:
            if agent2 == agent and a["parent"] == b["parent"] and a["job"] == b["job"] \
                    and a["lo"] < b["hi"] and b["lo"] < a["hi"]:
                short = min(a, b, key=lambda x: (x["hi"] - x["lo"], x["usd"]))
                out.append(f"two agents: {agent} {hm(a['lo'])}-{hm(a['hi'])} and {hm(b['lo'])}-{hm(b['hi'])}, "
                           f"wasted ${short['usd']:.2f}")
    return out


def _costliest_detail(rows):
    """The indented lines under a flagged job: its costliest agent, that agent's tool calls and image Reads (over its
    distinct transcripts), its peak context and at most TOKENS_TRANSCRIPTS transcript lines."""
    by_agent = {}
    for r in rows:
        by_agent[r["agent"]] = by_agent.get(r["agent"], 0) + row_cost(r)
    agent = max(by_agent, key=lambda a: (by_agent[a], a))
    mine = [r for r in rows if r["agent"] == agent]
    paths = list(dict.fromkeys(r["transcript"] for r in mine))
    tools, images = {}, 0
    peak, remote_peaks = max(r["input_tokens"] + r["cache_read_input_tokens"] for r in mine), []
    for p in paths:
        if agent == "remote":  # a cost.json: the run's own Mac counted its tools and largest turn (write_cost_json)
            try:
                data = json.loads(Path(p).read_text(encoding="utf-8"))
                got = {k: token_count(v) for k, v in data["tools"].items()}
                n, one = token_count(data.get("image_reads")), token_count(data["peak_context"])
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue  # an older cost.json has none: tools none, the summed peak
            remote_peaks.append(one)
        else:
            got, n = transcript_tools(p)
        images += n
        for k, v in got.items():
            tools[k] = tools.get(k, 0) + v
    if remote_peaks:
        peak = max(remote_peaks)
    top = sorted(tools.items(), key=lambda x: (-x[1], x[0]))[:10]
    out = [f"  - costliest: {agent} ${by_agent[agent]:.2f}",
           "  - tools: " + (", ".join(f"{k} {v}" for k, v in top) or "none"),
           f"  - image reads: {images}",
           f"  - peak context: {peak:,} tokens"]
    if len(paths) > TOKENS_TRANSCRIPTS:
        keep = TOKENS_TRANSCRIPTS - 1
        return out + [f"  - transcript: {p}" for p in paths[:keep]] + [f"  - transcript: +{len(paths) - keep} more"]
    return out + [f"  - transcript: {p}" for p in paths]


def write_tokens(root, digest_id):
    """digests/<NNN>/tokens.md: what each job in the digest's jobs.txt cost and why, from transcript_tokens over a window
    from the earliest listed job's creation (feature.md, else spec.md, mtime) to now, never longer than JOB_COST_DAYS,
    kept to this root's registered project and the listed jobs. `Window:` names it in UTC minutes. `## Jobs`: one line
    per job with rows, costliest first (lane, added lines from _fit_diff, usd, tokens, tokens per added line or `-`) and
    one indented line per (agent, round, model), costliest first; then each job with no rows, in listed order, which
    says so and never reads its diff. `## Flagged`: the jobs _token_reasons flags, costliest first, each with
    _costliest_detail. A job's lane median is scaled up by its changed files over the lane's median file count (never down; unscaled when either is unknown). A lane has two medians: local jobs, and jobs whose board entry has shop, worker or cloud (each job gets its own kind's;
    None when fewer than 3 jobs feed it). Under unittest with no SCRUM_TRANSCRIPTS it reads no transcripts (job_costs' guard), and an
    unregistered root reads none. Overwrites the file on every run."""
    d = Path(root) / "digests" / digest_id
    listed = list(dict.fromkeys(l.strip() for l in (d / "jobs.txt").read_text().splitlines() if l.strip()))
    path = d / "tokens.md"
    if not listed:
        path.write_text("No jobs in this digest\n")
        return
    rows, now = [], time.time()
    floor = now - JOB_COST_DAYS * 86400
    # ponytail: a job created more than JOB_COST_DAYS ago is undercounted, and a feature.md rewritten after creation
    # drops the rows written before the rewrite; the window stays short because transcript_tokens reads ~10 s a day
    made = [t for t in (_mtime(Path(root) / "jobs" / j / "feature.md") or _mtime(Path(root) / "jobs" / j / "spec.md")
                        for j in listed) if t]
    start = max(min(made, default=floor), floor)
    if not ("unittest" in sys.modules and not os.environ.get("SCRUM_TRANSCRIPTS")) and transcripts_dir().is_dir():
        me = Path(root).resolve().parent
        name, want = next((n for n, p in projects().items() if p.resolve() == me), None), set(listed)
        rows = [r for r in transcript_tokens(start, now)
                if r["project"] == name and r["job"] in want] if name is not None else []
    if not rows:
        path.write_text("No transcript rows for this digest's jobs\n")
        return
    try:
        board = {j["id"]: j for j in read_board(root)["jobs"] if isinstance(j, dict) and isinstance(j.get("id"), str)}
    except SystemExit:
        board = {}
    costs = next(iter(cost_by_job(rows).values()))
    groups, by_job = {}, {}
    for r in rows:
        by_job.setdefault(r["job"], []).append(r)
        g = groups.setdefault(r["job"], {})
        tok, usd = g.get((r["agent"], r["round"], r["model"]), (0, 0))
        g[r["agent"], r["round"], r["model"]] = (tok + sum(r[k] for k in TOKEN_KEYS), usd + row_cost(r))
    lane = {j: board.get(j, {}).get("lane") or "standard" for j in costs}
    files = {}  # job -> changed-file count from _fit_diff, when readable
    out = [f"# Tokens: digest {digest_id}", "", f"Window: {_iso(start, 'minutes')} to {_iso(now, 'minutes')}", "", "## Jobs"]
    for j in sorted((j for j in listed if j in costs), key=lambda j: -costs[j][1]) + [j for j in listed if j not in costs]:
        if j not in costs:
            out.append(f"- {j} · no transcript rows")
            continue
        try:
            fit = _fit_diff(Path(root), board[j]) if j in board else (None,) * 4
            added = fit[0]
            if type(fit[2]) is int and fit[2] > 0:
                files[j] = fit[2]
        except (OSError, ValueError, SystemExit, subprocess.SubprocessError):
            added = None
        tok, usd = costs[j]
        per = f"{round(tok / added):,}" if added else "-"
        out.append(f"- {j} · lane {lane[j]} · +{'?' if added is None else added} lines · ${usd:.2f} · {tok:,} tokens"
                   f" · {per} tokens per added line")
        for (agent, rnd, model), (t, u) in sorted(groups[j].items(), key=lambda g: (-g[1][1], -g[1][0])):
            out.append(f"  - {agent} · round {'-' if rnd is None else rnd} · {model or 'unknown'} · ${u:.2f} · {t:,} tokens")
    ranked = sorted(costs, key=lambda j: (-costs[j][1], j))
    top = {j for j in ranked[:TOKENS_FLAG["top"]] if costs[j][1] > 0}
    def remote(j):
        return any(board.get(j, {}).get(k) for k in ("shop", "worker", "cloud"))
    medians = {}  # (lane, ran remotely) -> median usd, None under 3 jobs (a shop run's agents are not in these transcripts)
    for ln in set(lane.values()):
        for rem in (False, True):
            vals = sorted(costs[j][1] for j in costs if lane[j] == ln and remote(j) == rem)
            mid = len(vals) // 2
            medians[ln, rem] = None if len(vals) < 3 else vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    file_medians = {(ln, rem): statistics.median(fs) if (fs := [files[j] for j in files if j in costs and lane[j] == ln
                    and remote(j) == rem]) else None for ln in set(lane.values()) for rem in (False, True)}
    out += ["", "## Flagged"]
    for j in ranked:
        fm = file_medians[lane[j], remote(j)]
        scale = files[j] / fm if j in files and fm else 1.0  # size-driven cost is not waste: only scaled up
        reasons = _token_reasons(j, costs[j][1], groups[j], medians[lane[j], remote(j)], top, scale) + _two_sessions(by_job[j]) \
            + _two_agents(by_job[j])
        if reasons:
            out.append(f"- {j} · ${costs[j][1]:.2f} · " + "; ".join(reasons))
            out += _costliest_detail(by_job[j])
    if out[-1] == "## Flagged":
        out.append("None")
    path.write_text("\n".join(out) + "\n")


def weekly_ran(resets_at):
    """True when a weekly/*/window file already holds this 7d window's integer resets_at."""
    d = weekly_dir()
    return any(p.read_text().strip() == str(int(resets_at)) for p in (d.glob("*/window") if d.is_dir() else []))


def cmd_weekly_start(resets_at, now):
    """Claim this 7d window's done jobs from every registered project as weekly digest NNN, under registry_lock(): every
    done job whose updatedAt is in [resets_at - 7 days, now] and that no earlier weekly/*/jobs.txt lists, one absolute
    job-folder path per jobs.txt line. Writes `window` even when no job qualifies (id None then), so a window is tried
    once. A window already claimed claims nothing. Never touches any project's digests/."""
    with registry_lock():
        if weekly_ran(resets_at):
            return {"id": None, "jobs": []}
        d, seen = weekly_dir(), set()
        for p in d.glob("*/jobs.txt") if d.is_dir() else []:
            seen.update(l.strip() for l in p.read_text().splitlines() if l.strip())
        jobs, since = [], resets_at - 7 * 86400
        for repo in projects().values():
            try:
                board = read_board(repo / "scrum")
            except SystemExit as e:  # one broken board.json never holds the other projects' week
                print(f"weekly-start: {repo}: {e}", file=sys.stderr)
                continue
            for j in board["jobs"]:
                path, at = str(repo / "scrum" / "jobs" / j["id"]), _epoch(j.get("updatedAt"))
                if j.get("stage") == "done" and at is not None and since <= at <= now and path not in seen:
                    jobs.append(path)
        digest_id = claim_folder(d)
        (d / digest_id / "window").write_text(f"{int(resets_at)}\n")
        (d / digest_id / "jobs.txt").write_text("".join(f"{j}\n" for j in jobs))
    return {"id": digest_id if jobs else None, "jobs": jobs}


def weekly_stops(digest_id, now=None) -> dict:
    """Write weekly/<NNN>/stops.md: per stopTitle ((none) when absent) the `kind: ask` lines of every registered project's
    questions.log dated in [window - 7 days, now] (window = weekly/<NNN>/window), how many Trevor answered (a joined pick
    with no auto and no by), how many of those took the recommended option (the pick equals the label of the option whose
    key is recommend.key; an auto ask or one without recommend never does), and Candidate yes when took recommended is at
    least 3 and equals Trevor's answers. Asks join to picks per project and job (_join_picks). Same inputs, same bytes.
    Returns {"id", "stops": rows}."""
    d = weekly_dir() / str(digest_id)
    if not DIGEST_RE.fullmatch(str(digest_id)) or not (d / "window").is_file():
        raise SystemExit(f"no weekly digest {digest_id!r}")
    try:
        resets_at = int((d / "window").read_text().strip())
    except ValueError:
        raise SystemExit(f"weekly digest {digest_id!r}: window is not a number")
    now = time.time() if now is None else now
    since, rows = resets_at - 7 * 86400, {}
    for repo in projects().values():
        log = [(at, q) for q in _json_lines(repo / "scrum" / "questions.log")
               if (at := _epoch(q.get("date"))) is not None and since <= at <= now]
        jobs = [str(q.get("job")) for _, q in log]
        asks = {i: i for i, (_, q) in enumerate(log) if q.get("kind") == "ask"}
        picks = [i for i, (_, q) in enumerate(log) if q.get("pick") is not None]
        joined = _join_picks(asks, picks, jobs)
        for i in asks:
            q = log[i][1]
            row = rows.setdefault(str(q.get("stopTitle") or "(none)"), [0, 0, 0])
            row[0] += 1
            if i not in joined or q.get("auto") is True:
                continue
            pick = log[joined[i]][1]
            if pick.get("auto") or pick.get("by"):
                continue
            row[1] += 1
            rec = q.get("recommend")
            opts = q.get("options") if isinstance(q.get("options"), list) else []
            want = next((o.get("label") for o in opts if isinstance(o, dict) and isinstance(rec, dict)
                         and o.get("key") == rec.get("key")), None)
            if want is not None and pick["pick"] == want:
                row[2] += 1
    lines = [f"# Weekly stops: digest {digest_id}", "", "## Stops by type", ""]
    if rows:
        lines += ["| Stop type | Asked | Answered by Trevor | Took recommended | Candidate |", "|---|---|---|---|---|"]
        for title, (asked, trevor, took) in sorted(rows.items(), key=lambda r: (-r[1][0], r[0])):
            lines.append(f"| {title.replace('|', '/')} | {asked} | {trevor} | {took} | "
                         f"{'yes' if took >= 3 and took == trevor else 'no'} |")
    else:
        lines.append("None")
    tmp = d / "stops.md.tmp"
    tmp.write_text("\n".join(lines) + "\n")
    os.replace(tmp, d / "stops.md")
    return {"id": str(digest_id), "stops": len(rows)}


def cmd_digest_trim(root, digest_id):
    """Slim each listed done job's folder to TRIM_KEEP and unblock-*.md, plus ROUND_KEEP in each
    round-<N>/ dir (a round dir with neither is removed); returns the trimmed ids. Idempotent."""
    d = Path(root) / "digests" / str(digest_id)
    if not DIGEST_RE.fullmatch(str(digest_id)) or not (d / "jobs.txt").is_file():
        raise SystemExit(f"no digest {digest_id!r}")
    listed = [l.strip() for l in (d / "jobs.txt").read_text().splitlines() if ID_RE.match(l.strip())]
    trimmed = []
    with locked_board(root) as board:
        for job in board["jobs"]:
            folder = Path(root) / "jobs" / job["id"]
            if job["id"] not in listed or job.get("stage") != "done" or not folder.is_dir():
                continue
            for p in folder.iterdir():
                if (p.name in TRIM_KEEP or UNBLOCK_RE.fullmatch(p.name)) and p.is_file():
                    continue
                if re.fullmatch(r"round-\d+", p.name) and p.is_dir() and not p.is_symlink():
                    for q in p.iterdir():
                        if not (q.name in ROUND_KEEP and q.is_file() and not q.is_symlink()):
                            shutil.rmtree(q) if q.is_dir() and not q.is_symlink() else q.unlink()
                    if not any(p.iterdir()):
                        p.rmdir()
                    continue
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            job["files"], job["diverged"] = job_files(folder), diverged(folder)
            trimmed.append(job["id"])
        (d / "trimmed").write_text(now() + "\n")
    return trimmed


# --- pipeline-fit: per-job routing facts for the digest reader's ## Pipeline fit section. Read-only. ---
FAST_STUB = "Skipped by orchestrator: fast lane."


def _real_review(p):
    """True when p is a review a reviewer wrote, not an orchestrator skip or carried-forward stub."""
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    lines = text.splitlines()
    stub = (len(lines) >= 2 and lines[0].strip() == "VERDICT: PASS"
            and lines[1].startswith(("Carried forward from round", "Skipped by orchestrator:"))
            and "## Findings" not in text)
    return not stub and not ORCH_REVIEW_RE.fullmatch(text) and FAST_STUB not in text


FIT_PR_CACHE = {}  # PR url -> _fit_diff result of a merged PR, which never changes (job 2510)


def _fit_diff(root, job):
    """(added, deleted, files, paths) from the worktree, else the PR's REST totals; paths is the (rows, names) pair
    _promote_trigger takes, None when unreadable. (None, None, None, None) when the diff is unreadable. A merged PR's
    full read is kept in FIT_PR_CACHE by url, so a later scorecard or tick makes no gh call for it; a failed or partial
    read, or an open PR, is never kept."""
    if job.get("worktree") and Path(job["worktree"]).is_dir():
        diff = _route_diff(job)
        if diff is None or any(a is None for a, _, _ in diff[0]):
            return None, None, None, None
        rows, names = diff
        return sum(a for a, _, _ in rows), sum(d for _, d, _ in rows), len(names), diff
    m = PR_URL_RE.fullmatch(job.get("pr") or "")
    if not m:
        return None, None, None, None
    url = m[0]
    if url in FIT_PR_CACHE:
        added, deleted, files, paths = FIT_PR_CACHE[url]
        return added, deleted, files, paths and (list(paths[0]), list(paths[1]))
    try:
        pr = gh_api(Path(root), f"repos/{m[1]}/{m[2]}/pulls/{m[3]}")
        out = tuple(pr[k] for k in ("additions", "deletions", "changed_files"))
        merged = pr.get("merged") is True
    except (GhError, TypeError, KeyError, AttributeError):
        return None, None, None, None
    if not all(type(v) is int for v in out):
        return None, None, None, None
    if out[0] + out[1] > FAST_MAX_LINES or out[2] > FAST_MAX_FILES:
        if merged:
            FIT_PR_CACHE[url] = (*out, None)
        return *out, None  # too big to be over-routed: no files call
    try:  # one page is enough: at most FAST_MAX_FILES files
        listed = gh_api(Path(root), f"repos/{m[1]}/{m[2]}/pulls/{m[3]}/files")
        rows = [(f["additions"], f["deletions"], f["filename"]) for f in listed]
        names = [n for f in listed for n in (f["filename"], f.get("previous_filename")) if n is not None]
    except (GhError, TypeError, KeyError, AttributeError):
        return *out, None
    ok = all(type(a) is int and type(d) is int and type(p) is str for a, d, p in rows) \
        and all(type(n) is str for n in names)
    if ok and merged:
        FIT_PR_CACHE[url] = (*out, (list(rows), list(names)))
    return *out, ((rows, names) if ok else None)


FIT_PATH_RE = re.compile(r"prod|migrat|payment", re.I)


def _bumped_lane(folder) -> bool:
    """True when feature.md's first block (before the first `## ` line) has a `Lane:` line naming both `bumped` and
    `sensitive`: the spec writer raised the lane on purpose."""
    try:
        text = (folder / "feature.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    for line in text.splitlines():
        if line.startswith("## "):
            return False
        low = line.lower()
        if line.startswith("Lane:") and "bumped" in low and "sensitive" in low:
            return True
    return False


def _fit_excluded(folder, lane: str, paths) -> bool:
    """True when a job could never have run on a cheaper lane: a diff name matches SENSITIVE_RE (Fast lane would
    promote it), spec.md's `Hard stops:` is not `none`, feature.md starts with `Critical:` or has a
    SIMPLE_HARD_STOP_RE word, or a debug job has assessment.md."""
    if paths and any(SENSITIVE_RE.search(n) for n in paths[1]):
        return True
    read = lambda f: f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
    hard = re.search(r"^\s*Hard stops:(.*)$", read(folder / "spec.md"), re.M)
    feature = read(folder / "feature.md")
    return bool(hard and hard[1].strip().lower() != "none" or feature.startswith("Critical:")
                or SIMPLE_HARD_STOP_RE.search(_request_text(feature)) or lane == "debug" and (folder / "assessment.md").is_file())


def _promoted_on_purpose(folder) -> bool:
    """True when promoted.md has a `Promoted to fast: measured run` or `Promoted to fast: new E2E test` line: the
    simple lane sends those to fast whatever their diff size, so the job is not cheaper-lane. An API-run job (its folder
    holds api-result.json) stays fast too: the API runner has no simple route (job 2217)."""
    if (folder / "api-result.json").is_file():
        return True
    try:
        text = (folder / "promoted.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    return any(l.strip() in ("Promoted to fast: measured run", "Promoted to fast: new E2E test")
               for l in text.splitlines())


def _fit_job(root, job_id: str, job: dict, globs) -> dict:
    """One pipeline-fit row for job_id (its board entry `job`, {} when gone): lane, agents spawned, diff size,
    verdicts per round, fix rounds, over_routed and the cheapest lane that would have done; `excluded`
    (_fit_excluded) is never over_routed. A fast job fits simple on one clean round with a simple-sized, readable,
    non-UI diff that _promote_trigger passes."""
    folder = Path(root) / "jobs" / job_id
    lane = job.get("lane") or "standard"
    rounds = sorted(int(p.name[6:]) for p in folder.glob("round-*")
                    if re.fullmatch(r"round-\d+", p.name) and p.is_dir())
    agents = [a for a, f in (("spec", "spec.md"), ("builder", "build.md")) if (folder / f).is_file()]
    agents += [f"review-{r}" for r in REVIEWERS if any(_real_review(folder / f"round-{n}" / f"review-{r}.md")
                                                       for n in rounds)]
    agents += ["approver"] if (folder / "decision.md").is_file() else []
    verdicts = {str(n): {r: first_word(folder / f"round-{n}" / f"review-{r}.md", ("PASS", "CHANGES"))
                         for r in REVIEWERS} for n in rounds}
    added, deleted, files, paths = _fit_diff(root, job)
    size = None if added is None else added + deleted
    sensitive = _bumped_lane(folder) or bool(paths and any(FIT_PATH_RE.search(n) for n in paths[1]))
    excluded = _fit_excluded(folder, lane, paths)
    over = (not sensitive and not excluded and lane in ("standard", "debug") and "1" in verdicts and set(verdicts["1"].values()) == {"PASS"}
            and size is not None and size <= FAST_MAX_LINES and files <= FAST_MAX_FILES
            and paths is not None and _promote_trigger(*paths) is None
            and not (globs and any(glob_match(n, globs) for n in paths[1])))
    fit = ("simple" if size <= SIMPLE_MAX_LINES and files <= SIMPLE_MAX_FILES else "fast") if over else lane
    if (lane == "fast" and not sensitive and not excluded and len(rounds) <= 1  # one clean round, simple-sized
            and not _promoted_on_purpose(folder)
            and "CHANGES" not in verdicts.get("1", {}).values()
            and size is not None and size <= SIMPLE_MAX_LINES and files <= SIMPLE_MAX_FILES
            and paths is not None and _promote_trigger(*paths) is None
            and not (globs and any(glob_match(n, globs) for n in paths[1]))):
        fit = "simple"  # over_routed stays False: it scores standard/debug only
    return {"id": job_id, "lane": lane, "agents": agents, "added": added, "deleted": deleted, "files": files,
            "verdicts": verdicts, "fix_rounds": max(max(rounds, default=1) - 1, 0), "over_routed": over, "fit": fit,
            "sensitive": sensitive, "excluded": excluded}


def cmd_pipeline_fit(root, digest_id: str) -> dict:
    """{"digest", "jobs"}: for each job in digests/<NNN>/jobs.txt, its lane, agents spawned, diff size, verdicts per
    round, fix rounds, and whether a standard/debug job that passed round 1 on a fast-sized diff was over-routed: never
    when its paths are unreadable, _promote_trigger would have promoted it, or a path matches UI globs."""
    d = Path(root) / "digests" / str(digest_id)
    if not DIGEST_RE.fullmatch(str(digest_id)) or not (d / "jobs.txt").is_file():
        raise SystemExit(f"no digest {digest_id!r}")
    listed = [l.strip() for l in (d / "jobs.txt").read_text().splitlines() if ID_RE.match(l.strip())]
    jobs = {j["id"]: j for j in read_board(root)["jobs"]}
    globs = ui_globs(root)
    return {"digest": str(digest_id), "jobs": [_fit_job(root, job_id, jobs.get(job_id, {}), globs) for job_id in listed]}


# --- digest-trevor: Trevor's own words (chat, feature.md quotes, backlog tags, answer notes) for the digest reader ---
TREVOR_MAX_BYTES = 40000
TREVOR_JEV_QUESTION = ("Trevor is correcting or complaining about how the dev pipeline behaved, or stating a rule it "
                       "should follow from now on")
TREVOR_CHAT_MAX = 1500  # per message sent to Jev; jev-rank.py's own MAX_CHARS
TREVOR_CONTEXT_MAX = 300  # chars of the assistant message a chat quote replied to
TREVOR_QUOTE_MAX = 400
TREVOR_SKIP_PREFIXES = ("<command-", "<local-command", "Caveat:")
TREVOR_MATCH_WORDS = 6  # words in a row a job's feature.md must share with a chat quote to be listed under it


def jev_rank_path() -> Path:
    return Path(os.environ.get("SCRUM_JEV_RANK") or Path.home() / ".claude" / "scripts" / "jev-rank.py")


def _iso(epoch, timespec="seconds"):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec=timespec)


def _trevor_previous(root, digest_id):
    """The highest-numbered digest folder below digest_id with no error.md, or None."""
    d = Path(root) / "digests"
    below = [p for p in d.iterdir() if DIGEST_RE.fullmatch(p.name) and int(p.name) < int(digest_id) and p.is_dir()
             and not (p / "error.md").exists()]
    return max(below, key=lambda p: int(p.name), default=None)


def _trevor_text(content):
    """A user entry's typed text, or None when it carries a tool_result or no text."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    return "\n".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text"
                     and isinstance(b.get("text"), str))


def _trevor_messages(root, since):
    """[(date, one-line text, context)] Trevor typed in interactive sessions since `since` (epoch), about this repo or scrum."""
    repo = Path(root).resolve().parent
    out = []
    for proj in sorted(transcripts_dir().iterdir()):  # OSError here (no transcripts dir) fails the whole section
        for f in sorted(proj.glob("*.jsonl")) if proj.is_dir() else []:
            try:
                if f.stat().st_mtime < since:
                    continue
            except OSError:
                continue
            first = True
            context = ""  # latest assistant text in this file, cut to TREVOR_CONTEXT_MAX
            for d in _json_lines(f):
                if d.get("type") == "assistant":
                    am = d.get("message")
                    ac = am.get("content") if isinstance(am, dict) else None
                    if isinstance(ac, str):
                        atext = ac
                    elif isinstance(ac, list):
                        atext = " ".join(b["text"] for b in ac if isinstance(b, dict) and b.get("type") == "text"
                                         and isinstance(b.get("text"), str))
                    else:
                        atext = ""
                    atext = re.sub(r"\s+", " ", atext).strip()
                    if atext:
                        context = atext[:TREVOR_CONTEXT_MAX]
                    continue
                if d.get("type") != "user":
                    continue
                if first and d.get("entrypoint") == "sdk-cli":
                    break  # a headless scrum session, not Trevor
                first = False
                at = _epoch(d.get("timestamp"))
                msg = d.get("message")
                text = _trevor_text(msg.get("content")) if isinstance(msg, dict) else None
                if d.get("isMeta") or d.get("isCompactSummary") or at is None or at < since or text is None:
                    continue
                text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S).strip()
                if not text or text.startswith(TREVOR_SKIP_PREFIXES):
                    continue
                cwd = d.get("cwd")
                here = isinstance(cwd, str) and Path(cwd).resolve().is_relative_to(repo)
                if here or "scrum" in text.lower():
                    out.append((_iso(at), re.sub(r"\s+", " ", text)[:TREVOR_CHAT_MAX], context))
    return out


def _trevor_words(text):
    """text's words for _trevor_matches: lowercased, apostrophes dropped (`don't` is `dont`), split at every other
    non-word character."""
    return re.findall(r"\w+", re.sub(r"['’]", "", text.lower()))


def _trevor_matches(root, quotes):
    """{quote: [`<repo>/<job id> (<stage>)`]}: every job, in this project then each registered one (projects()), whose
    jobs/*/feature.md holds TREVOR_MATCH_WORDS words of the quote in a row (_trevor_words folds case and punctuation).
    <stage> is the job's board stage, `?` when it is off the board; an unreadable board or feature.md is skipped. A
    quote shorter than that matches nothing."""
    n, grams = TREVOR_MATCH_WORDS, {}
    for q in quotes:
        w = _trevor_words(q)
        for i in range(len(w) - n + 1):
            grams.setdefault(tuple(w[i:i + n]), set()).add(q)
    out, firsts = {q: [] for q in quotes}, {g[0] for g in grams}
    scrums = dict.fromkeys([Path(root).resolve(), *((p / "scrum").resolve() for p in projects().values())])
    for scrum in scrums if grams else []:
        try:
            stages = {j.get("id"): j.get("stage") for j in read_board(scrum)["jobs"]}
        except (SystemExit, OSError):
            stages = {}
        for feature in sorted((scrum / "jobs").glob("*/feature.md")):
            try:
                w = _trevor_words(feature.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            hit = set()
            for i in range(len(w) - n + 1):
                if w[i] in firsts:
                    hit |= grams.get(tuple(w[i:i + n]), set())
            for q in hit:
                out[q].append(f"{scrum.parent.name}/{feature.parent.name} ({stages.get(feature.parent.name) or '?'})")
    return out


def _trevor_chat(root, since):
    """The ## Chat lines: Jev's pick of Trevor's messages, each followed by its context line and its _trevor_matches
    lines, or one failure line."""
    try:
        msgs = _trevor_messages(root, since)
    except OSError as e:
        return [f"- Transcripts failed: {e}"]
    if not msgs:
        return []
    dates = {}
    for at, text, context in msgs:
        dates.setdefault(text, (at, context))
    script = jev_rank_path()
    if not script.is_file():
        return [f"- Jev failed: no script at {script}"]
    try:
        r = subprocess.run([sys.executable, str(script), TREVOR_JEV_QUESTION, "--top", "60", "--min", "0.8"],
                           input="".join(f"{t}\n" for t in dates), capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return ["- Jev failed: timed out after 300 s"]
    except OSError as e:
        return [f"- Jev failed: {e}"]
    if r.returncode:
        tail = (r.stderr.strip().splitlines() or [""])[-1]
        return [f"- Jev failed: exit {r.returncode}" + (f": {tail[:300]}" if tail else "")]
    picks = [(score, text) for score, sep, text in (l.partition("\t") for l in r.stdout.splitlines())
             if sep and text.strip()]
    matched = _trevor_matches(root, [text for _, text in picks])
    out = []
    for score, text in picks:
        at, context = dates.get(text, ("?", ""))
        out.append(f'- {at} {score}: "{text[:TREVOR_QUOTE_MAX]}"')
        if context:
            out.append(f"  context: {context}")
        out += [f"  matched: {m}" for m in matched[text]]
    return out


def _trevor_tags(line):
    """Each `(Trevor …)` in line, from `(Trevor` to its matching `)`."""
    tags, i = [], line.find("(Trevor")
    while i >= 0:
        depth = 0
        for j in range(i, len(line)):
            depth += {"(": 1, ")": -1}.get(line[j], 0)
            if depth == 0:
                tags.append(line[i:j + 1])
                break
        else:
            break  # unclosed: no tag
        i = line.find("(Trevor", j + 1)
    return tags


def _trevor_backlog(root, d, prev, since):
    """The ## Backlog lines: backlog lines with a Trevor tag new since the previous digest, each followed by its
    _trevor_matches lines. Writes trevor-backlog.txt."""
    path = Path(root) / "backlog.md"
    if not path.is_file():
        return []
    lines = [l.strip() for l in path.read_text(encoding="utf-8", errors="replace").splitlines() if l.startswith("- [")]
    seen_file = prev / "trevor-backlog.txt" if prev else None
    seen = set(seen_file.read_text().splitlines()) if seen_file and seen_file.is_file() else None
    day = datetime.fromtimestamp(since, timezone.utc).date().isoformat()
    out, every = [], []
    for line in lines:
        tags = _trevor_tags(line)
        every += tags
        if seen is not None:
            new = any(t not in seen for t in tags)
        else:
            new = any((m := re.match(r"\(Trevor (\d{4}-\d{2}-\d{2})", t)) and m.group(1) >= day for t in tags)
        if new:
            out.append(f"- {line[2:]}")
    (d / "trevor-backlog.txt").write_text("".join(f"{t}\n" for t in dict.fromkeys(every)))
    matched = _trevor_matches(root, [l[2:] for l in out])
    return [x for l in out for x in (l, *(f"  matched: {m}" for m in matched[l[2:]]))]


def _trevor_quotes(root, d):
    """The ## Feature quotes lines: each `Trevor YYYY-MM-DD` line of every digested job's feature.md."""
    out, jobs_txt = [], d / "jobs.txt"
    for job_id in (l.strip() for l in jobs_txt.read_text().splitlines()) if jobs_txt.is_file() else []:
        feature = Path(root) / "jobs" / job_id / "feature.md"
        if ID_RE.match(job_id) and feature.is_file():
            out += [f"- {job_id}: {l.strip()[:TREVOR_QUOTE_MAX]}"
                    for l in feature.read_text(encoding="utf-8", errors="replace").splitlines()
                    if re.search(r"Trevor \d{4}-\d{2}-\d{2}", l)]
    return out


def _trevor_notes(root, since):
    """The ## Answer notes lines: questions.log lines since `since` that carry a typed note."""
    out = []
    for q in _json_lines(Path(root) / "questions.log"):
        at, note = _epoch(q.get("date")), q.get("note")
        if at is not None and at >= since and isinstance(note, str) and note.strip():
            out.append(f'- {q["date"]} {q.get("job")} {q.get("pick") or q.get("action")}: "{note}"')
    return out


def cmd_digest_trevor(root, digest_id) -> dict:
    """Write digests/<NNN>/trevor.md: Trevor's typed chat messages (Jev-ranked, each with a `  matched:` line per job
    whose feature.md quotes it), feature.md quotes, new backlog tags and answer notes since the previous live digest
    (else 7 days). A failing source is a one-line note; never raises then."""
    d = Path(root) / "digests" / str(digest_id)
    if not DIGEST_RE.fullmatch(str(digest_id)) or not d.is_dir():
        raise SystemExit(f"no digest {digest_id!r}")
    prev = _trevor_previous(root, digest_id)
    if prev:
        st = prev.stat()
        since = getattr(st, "st_birthtime", st.st_mtime)
    else:
        since = time.time() - 7 * 86400
    sections, counts = {}, {}
    for key, heading, read in (("chat", "## Chat", lambda: _trevor_chat(root, since)),
                               ("quotes", "## Feature quotes", lambda: _trevor_quotes(root, d)),
                               ("backlog", "## Backlog", lambda: _trevor_backlog(root, d, prev, since)),
                               ("notes", "## Answer notes", lambda: _trevor_notes(root, since))):
        try:
            items = read()
        except (OSError, ValueError) as e:  # one broken source never costs the digest the others
            items = [f"- {heading[3:]} failed: {e}"]
        failed = len(items) == 1 and items[0].startswith(("- Jev failed:", "- Transcripts failed:",
                                                          f"- {heading[3:]} failed:"))
        quotes = [i for i in items if not i.startswith(("  context: ", "  matched: "))]
        sections[heading], counts[key] = items or ["None"], 0 if failed else len(quotes)
    body = [f"# Trevor: digest {digest_id}", f"Since: {_iso(since)}"]
    for heading, items in sections.items():
        body += [heading, *items]
    text = "".join(f"{l}\n" for l in body)
    if len(text.encode()) > TREVOR_MAX_BYTES:
        marker = f"- truncated at {TREVOR_MAX_BYTES} bytes\n"
        kept, size = [], len(marker.encode())
        for l in body:
            if size + len(l.encode()) + 1 > TREVOR_MAX_BYTES:
                break
            kept.append(l)
            size += len(l.encode()) + 1
        text = "".join(f"{l}\n" for l in kept) + marker
    (d / "trevor.md").write_text(text)
    return {"id": str(digest_id), **counts}


# --- digest-questions: questions.md's ## Repeated questions and ## Stops, computed from questions.log (Digest step 1)
QUESTIONS_WINDOW_DAYS = 7  # only lines dated within this many days of the log's newest date count


def _trevor_since(d):
    """(value, epoch) of digests/<NNN>/trevor.md's `Since:` line, or (None, None) when the file, the line or a value
    _epoch parses is missing."""
    try:
        text = (d / "trevor.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None
    value = next((l[len("Since:"):].strip() for l in text.splitlines() if l.startswith("Since:")), None)
    at = _epoch(value)
    return (value, at) if at is not None else (None, None)


QUESTION_NORM_RES = tuple(re.compile(p) for p in (r"\b\d{3,}-[a-z0-9-]+",  # job ids
                                                  r"\S*/\S*",  # whitespace-free tokens holding `/`: paths, branches
                                                  r"\b[\w-]+\.[a-z0-9]{1,5}\b",  # file names
                                                  r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b",  # commit hashes
                                                  r"\d+"))  # the remaining digits


def question_norm(text: str) -> str:
    """text lowercased, then job ids, tokens holding `/`, file names, commit hashes and digits removed in that order,
    whitespace collapsed: the key that groups one question asked about different jobs."""
    text = text.lower()
    for pattern in QUESTION_NORM_RES:
        text = pattern.sub("", text)
    return " ".join(text.split())


STOP_CAUSE_CUT_RE = re.compile(r"\. |[(,;]| — | (?=\d)")
STOP_CAUSE_WORDS = 6


def stop_cause(text: str) -> str:
    """A stop's cause from its reason (else question): `can't resume yet` read as `cannot resume yet`, cut at the first
    `. `, `(`, `,`, `;`, ` — ` or space before a digit, the first STOP_CAUSE_WORDS words, trailing spaces and colons
    stripped; `(no reason)` when nothing is left."""
    text = STOP_CAUSE_CUT_RE.split(text.replace("can't resume yet", "cannot resume yet"), maxsplit=1)[0]
    return " ".join(text.split()[:STOP_CAUSE_WORDS]).rstrip(" :") or "(no reason)"


def _join_picks(keys, picks, jobs):
    """{ask index: pick index}: each ask (keys maps its line index to its question or cause key) takes the next pick
    line (an index in picks) of its job (jobs[i]) after it, unless that job asks a different key first. An ask with no
    such pick is left out: unanswered."""
    pending, joined = {}, {}
    for i in sorted([*keys, *picks]):
        job = jobs[i]
        if i not in keys:
            joined.update(dict.fromkeys(pending.pop(job, (None, []))[1], i))
        elif job in pending and pending[job][0] == keys[i]:
            pending[job][1].append(i)
        else:
            pending[job] = (keys[i], [i])
    return joined


RESUME_RUN_RE = re.compile(r"(\d{8}-\d{6})-resume-(.+)\.log")


def _resume_runs(root):
    """{job id: newest UTC stamp (epoch)} of runs/<YYYYMMDD-HHMMSS>-resume-<job>.log names, read in one pass; {} when
    runs/ is missing."""
    newest = {}
    try:
        names = os.listdir(Path(root) / "runs")
    except OSError:
        return newest
    for name in names:
        if not (m := RESUME_RUN_RE.fullmatch(name)):
            continue
        try:
            at = datetime.strptime(m[1], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        newest[m[2]] = max(at, newest.get(m[2], at))
    return newest


def _pick_counts(labels):
    """`<label> <n>` entries joined by `, `: highest count first, then by label."""
    return ", ".join(f"{l} {n}" for l, n in sorted(Counter(labels).items(), key=lambda c: (-c[1], c[0])))


def cmd_digest_questions(root, digest_id) -> dict:
    """Write digests/<NNN>/questions.md, the `## Repeated questions` lines and `## Stops` table the digest reader copies
    as written, from this project's questions.log (only lines dated within QUESTIONS_WINDOW_DAYS of its newest date),
    runs/ file names and trevor.md's `Since:` line (missing or unparseable: any date counts as after it). A Stops row
    needs at least one stop dated after Since. Same inputs, same bytes. Returns {"id", "questions": entries listed, "stops": table rows}."""
    root = Path(root)
    d = root / "digests" / str(digest_id)
    if not DIGEST_RE.fullmatch(str(digest_id)) or not d.is_dir():
        raise SystemExit(f"no digest {digest_id!r}")
    since_text, since = _trevor_since(d)
    dated = [(at, q) for q in _json_lines(root / "questions.log") if (at := _epoch(q.get("date"))) is not None]
    newest = max((at for at, _ in dated), default=None)
    cutoff = None if newest is None else newest - QUESTIONS_WINDOW_DAYS * 86400
    log = [(at, q) for at, q in dated if at >= cutoff]  # file order
    jobs = [str(q.get("job")) for _, q in log]
    batch_open = TERMINAL_BATCH_QUESTION.split(":", 1)[0] + ":"  # `project .claude edits:`
    asks = [i for i, (_, q) in enumerate(log) if q.get("pick") is None and isinstance(q.get("question"), str)
            and q["question"].strip()]
    batch = {i for i in asks if log[i][1]["question"].startswith(batch_open)}
    counted = {i: question_norm(log[i][1]["question"]) for i in asks if i not in batch
               and log[i][1].get("auto") is not True and log[i][1].get("kind") not in ("stall", "machine", "refused")}
    picks = [i for i, (_, q) in enumerate(log) if q.get("pick") is not None and q.get("auto") is not True]
    # a Terminal batch ask's pick is dropped with it, so first join the batch asks along with the counted ones
    joined = _join_picks({**counted, **{i: question_norm(log[i][1]["question"]) for i in batch}}, picks, jobs)
    batch_picks = {joined[i] for i in batch if i in joined}
    picks = [i for i in picks if i not in batch_picks]

    def label(i):
        return str(log[i][1]["pick"]).strip().lower()

    def after_since(idx):
        return any(since is None or log[i][0] > since for i in idx)

    joined = _join_picks(counted, picks, jobs)
    groups = {}
    for i, text in counted.items():
        groups.setdefault(text, []).append(i)
    entries = []
    for text, idx in groups.items():
        if len(idx) < 3 or not after_since(idx):
            continue
        labels = [label(joined[i]) if i in joined else "unanswered" for i in idx]
        line = (f'- {len(idx)} × "{text}" — picks: {_pick_counts(labels)} — jobs: '
                f'{", ".join(dict.fromkeys(jobs[i] for i in idx))}')
        won = sorted(((n, l) for l, n in Counter(labels).items() if l != "unanswered"), reverse=True)
        if won and won[0][0] >= 3 and (len(won) == 1 or won[1][0] < won[0][0]):
            line += f" — DEFAULT: {won[0][1]}" + (" (unanimous)" if won[0][0] == len(idx) else "")
        entries.append((-len(idx), text, line))
    repeated = [line for *_, line in sorted(entries)]

    def cell(text):
        return text.replace("|", "/")  # a `|` would split the table cell

    causes = {}
    for i, (_, q) in enumerate(log):
        if q.get("pick") is None and i not in batch and (
                q.get("kind") in HEALTH_STOP_KINDS or (q.get("kind") is None and q.get("question") is not None)):
            causes[i] = stop_cause(next((t for t in (q.get("reason"), q.get("question")) if isinstance(t, str)
                                         and t.strip()), ""))
    joined = _join_picks({i: c.casefold() for i, c in causes.items()}, picks, jobs)
    resumed = _resume_runs(root) if causes else {}
    rows = {}
    for i, cause in causes.items():
        rows.setdefault(cause.casefold(), []).append(i)
    table = []
    for idx in rows.values():
        if not after_since(idx):
            continue  # every stop came before the previous digest, which already listed it
        cause, stopped = causes[idx[0]], [log[i][1] for i in idx]
        labels = [label(joined[i]) if i in joined else "resume" if resumed.get(jobs[i], log[i][0]) > log[i][0]
                  else "auto" if log[i][1].get("auto") is True else "unanswered" for i in idx]
        recent = list(dict.fromkeys(jobs[i] for i in reversed(idx)))[:3][::-1]
        automate = (len(idx) >= 2 and "unanswered" not in labels and len(set(labels)) == 1 and after_since(idx)
                    and not all(q.get("kind") == "refused" for q in stopped)
                    and not all(q.get("auto") is True for q in stopped))
        table.append((-len(idx), cause, f"| {cell(cause)} | {len(idx)} | {cell(', '.join(recent))} | "
                                        f"{cell(_pick_counts(labels))} | {'yes' if automate else 'no'} |"))
    stops = [line for *_, line in sorted(table)]
    body = [f"# Questions: digest {digest_id}", f"Since: {since_text or 'none'}",
            f"Window: {_iso(cutoff)} to {_iso(newest)}" if newest is not None else "Window: none",
            "## Repeated questions", *(repeated or ["None"]),
            "## Stops", *(["| Cause | Count | Jobs | Picks | Automate |", "|---|---|---|---|---|", *stops] if stops
                          else ["None"])]
    (d / "questions.md").write_text("".join(f"{l}\n" for l in body), encoding="utf-8")
    return {"id": str(digest_id), "questions": len(repeated), "stops": len(stops)}


# --- process-health: 10 fixed metrics per digest, each compared with the previous digest's (Digest step 1). ---
HEALTH_LIMITS = {"stops_per_job": 0.5, "resume_abort_stops": 0, "waiting_on_job_stops": 0, "unreadable_asks": 0,
                 "cheaper_lane_jobs": 0, "test_waste_jobs": 0, "fable_misuse": 0, "unused_windows": 0,
                 "overburned_windows": 0, "not_shipped": 0}
HEALTH_UNUSED_PCT = 15  # a window left more than this % unused at reset
HEALTH_EARLY_90_SHARE = 0.2  # a window that reached 90% more than this share of its span before reset burned too early
HEALTH_WAITING_RE = re.compile(r"(?i)blocked on sibling|waiting (?:on|for) (?:job |another job|\d{3})")
HEALTH_PLANNED_STOP_RE = re.compile(r"(?i)(\b(?:never|not)\s+)?stop\s+at\s+needs-human")  # group 1: the words forbid it
HEALTH_UNREADABLE_RE = re.compile(r"[\w.-]*/[\w.-]+\.[A-Za-z]{1,5}\b|\brule \d+\b", re.I)


def unreadable_question(question):
    """True when an ask question is over 40 words or names a path or "rule N"."""
    return len(question.split()) > 40 or bool(HEALTH_UNREADABLE_RE.search(question))


def resume_abort_only(commands):
    """True when an ask offers options and every option command is a `resume ` or `abort ` (lanes/stops.md)."""
    return bool(commands) and all(isinstance(c, str) and c.startswith(("resume ", "abort ")) for c in commands)


LOGIN_RE = re.compile(r"^\W*Not logged in\b[^\n]*Please run /login", re.I | re.M)  # copy of serve.py LOGIN_RE: a signed-out run log
HEALTH_STOP_KINDS = ("ask", "stall", "machine", "refused", "bigboy")
RESUME_ANSWER_TITLES = ("SPEC_QUESTION", "PRODUCT_QUESTION", "PICK")  # job 2494: Answer=resume carries Trevor's typed answer
HEALTH_TEST_ROLES = ("review-e2e", "review-ui", "review-ux")


def _health_file(path, kind):
    """path's JSON when it parses as `kind` (list or dict), else an empty one."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return kind()
    return data if isinstance(data, kind) else kind()


def _previous_health(root, digest_id):
    """(name, metrics) of the highest-numbered earlier digest with a readable health.json and no error.md."""
    digests = Path(root) / "digests"
    for n in sorted((p.name for p in digests.iterdir() if DIGEST_RE.fullmatch(p.name) and p.name < digest_id),
                    reverse=True):
        if (digests / n / "error.md").exists():
            continue
        metrics = _health_file(digests / n / "health.json", dict).get("metrics")
        if isinstance(metrics, dict):
            return n, metrics
    return None, {}


def windows_flagged_path():
    """Which digest first flagged each account-wide window: $SCRUM_WINDOWS_FLAGGED, else beside projects.json."""
    return Path(os.environ.get("SCRUM_WINDOWS_FLAGGED") or registry_path().parent / "windows-flagged.json")


def _first_flag_only(owner, hits):
    """Drop from hits (metric -> window names) every window an earlier digest of any project already flagged for that
    metric, so one account-wide window counts once; names carry the card's account (`seven_day-<reset>-owa`), so two
    accounts sharing a reset count apart. Records the new ones under owner; a rerun by the same owner keeps them."""
    path = windows_flagged_path()
    seen = _health_file(path, dict)
    for metric in ("unused_windows", "overburned_windows"):
        mine = []
        for name in hits[metric]:
            if seen.setdefault(f"{metric}:{name}", owner) == owner:
                mine.append(name)
        hits[metric] = mine
    try:  # ponytail: no lock, two digests finishing in the same instant could both count a window
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, seen)
    except OSError:
        pass


def _burned_early(b, span, reset):
    """True when a window sat at its cap (cap_idle_secs) or reached 90% more than HEALTH_EARLY_90_SHARE of its span
    before its reset."""
    return bool(is_num(b.get("cap_idle_secs")) and b["cap_idle_secs"] > 0
                or span and is_num(b.get("hit_90_at")) and is_num(reset)
                and reset - b["hit_90_at"] > HEALTH_EARLY_90_SHARE * span)


def _flag_weekly(weekly, flagged):
    """Append to flagged the names of the seven_day cards that overburned. With one account that is _burned_early; with
    several, pick_account drains one on purpose while another carries the work, so a card counts only for the time every
    account sat at its cap at once before its reset (cap_idle_secs back from its resets_at). Returns {name: hours} for
    those multi-account flags. Once a card names an account, every configured account (accounts()) counts too, so an
    account with no card in this digest (staggered resets) counts as never held."""
    accounts_seen = {a for _, a, *_ in weekly}
    if any(accounts_seen):
        try:
            accounts_seen |= {a.name for a in accounts()}
        except SystemExit:  # a bad SCRUM_ACCOUNTS: the cards' own accounts only
            pass
    if len(accounts_seen) < 2:
        flagged += [n for n, _, reset, b, span in weekly if _burned_early(b, span, reset)]
        return {}
    held = {}  # account -> (start, end) intervals held at the cap
    for _, acc, reset, b, _ in weekly:
        if is_num(reset) and is_num(b.get("cap_idle_secs")) and b["cap_idle_secs"] > 0:
            held.setdefault(acc, []).append((reset - b["cap_idle_secs"], reset))
    names = sorted(accounts_seen)
    both = held.get(names[0], [])
    for acc in names[1:]:
        both = [(max(s, c), min(e, f)) for s, e in both for c, f in held.get(acc, []) if max(s, c) < min(e, f)]
    hours = {}
    for name, acc, reset, b, _ in weekly:
        if acc in held and is_num(reset) and is_num(b.get("cap_idle_secs")) and b["cap_idle_secs"] > 0:
            lo = reset - b["cap_idle_secs"]
            secs = sum(max(0, min(reset, e) - max(lo, s)) for s, e in both)
            if secs > 0:
                hours[name] = round(secs / 3600, 1)
    flagged += list(hours)
    return hours


FIT_RANK = {"simple": 0, "fast": 1, "standard": 2, "debug": 2}  # cheaper_lane_jobs: a fit below its lane


def _spent_signed_out(root, job, runlog=None) -> bool:
    """True when the run log (path relative to the scrum root) holds the sign-out line: `runlog`, the one the ask's
    questions.log line recorded, else jobs/<job>/stop.md's `- Last run log:` (a legacy line has no runlog)."""
    try:
        if runlog:
            path = str(runlog)
        else:
            stop = (Path(root) / "jobs" / str(job) / "stop.md").read_text(encoding="utf-8", errors="replace")
            m = re.search(r"^- Last run log:[ \t]*(\S[^\n]*?)[ \t]*$", stop, re.M)
            if not m or m[1] == "none":
                return False
            path = m[1]
        return bool(LOGIN_RE.search(Path(root, path).read_text(encoding="utf-8", errors="replace")))
    except (OSError, ValueError):
        return False


def cmd_process_health(root, digest_id: str) -> dict:
    """{"digest", "previous", "metrics", "auto_stalls"}: HEALTH_LIMITS' metrics over the jobs in digests/<NNN>/jobs.txt, from
    questions.log, each job's routing.log, fable.log and round reviews, the digest's pipeline-fit.json and windows.json,
    pulse.log (unused_windows skips a window whose pulse lines all have Auto continue off in every project) and
    board.json; a window counts only in the first digest, across projects, that flags it (windows_flagged_path); each carries the previous digest's value and a flag ("worse", "over twice" or null). A missing or
    broken input counts 0. auto_stalls ({"value", "jobs"}, no limit or flag) counts the auto stall lines of those jobs.
    A For later job's first ask, when it offers only approve and abort, is its planned approval: no stops_per_job hit.
    A job's first ask titled DIGEST is planned too, as is one titled PICK or PRODUCT_QUESTION when its feature.md says
    "stop at needs-human" (not right after "never" or "not"): no stops_per_job hit.
    An ask repeating the job's previous stopTitle and question with no pick between adds no second stops_per_job hit.
    A macOS permission ask (MAC_PERMISSION), or an ask titled one of RESUME_ANSWER_TITLES, is no resume_abort_stops hit.
    A questions.log line of a job an earlier digest listed, dated at or before the previous digest's Since (cmd_digest_trevor's), is skipped.
    Writes digests/<NNN>/health.json."""
    root = Path(root)
    d = root / "digests" / str(digest_id)
    if not DIGEST_RE.fullmatch(str(digest_id)) or not (d / "jobs.txt").is_file():
        raise SystemExit(f"no digest {digest_id!r}")
    listed = [l.strip() for l in (d / "jobs.txt").read_text().splitlines() if ID_RE.match(l.strip())]
    claimed = set(listed)
    every = {j["id"]: j for j in read_board(root)["jobs"] if isinstance(j, dict) and "id" in j}
    board = {i: j for i, j in every.items() if str(i) in claimed}
    hits = {name: [] for name in HEALTH_LIMITS}  # one entry per counted line, job or window
    main_prs = []  # PR numbers on origin/main, read once and only when a flagged job has a PR

    def on_main():
        if not main_prs:
            try:  # any git failure: empty set, so the flag stands
                subjects = _git(root.parent, "log", "--format=%s", "origin/main").decode(errors="replace").splitlines()
            except (ValueError, OSError, subprocess.SubprocessError):
                subjects = []
            main_prs.append({m[1] for m in map(PR_SUBJECT_RE.search, subjects) if m})
        return main_prs[0]
    last = {}  # job -> kind of its last counted stop line: a stall right after a stall is the same episode
    auto_stalls = []  # one job id per auto stall line: cleared without Trevor, shown on its own line
    earlier = _trevor_previous(root, digest_id)  # cmd_digest_trevor's Since: a job listed again keeps no old lines
    since = getattr(earlier.stat(), "st_birthtime", earlier.stat().st_mtime) if earlier else None
    seen = set()  # jobs an earlier digest listed: only they have old lines already counted; a job first listed now keeps all
    for p in (root / "digests").iterdir():
        if DIGEST_RE.fullmatch(p.name) and int(p.name) < int(digest_id) and (p / "jobs.txt").is_file():
            seen.update((p / "jobs.txt").read_text(errors="replace").split())
    qlines, open_ask, answered = list(_json_lines(root / "questions.log")), {}, set()
    for i, q in enumerate(qlines):  # an ask whose next pick line the auto answer made: cleared without Trevor
        if "pick" in q:
            if q.get("by") == "auto-answer" and q.get("job") in open_ask:
                answered.add(open_ask[q["job"]])
            open_ask.pop(q.get("job"), None)
        elif q.get("kind") == "ask":
            open_ask[q.get("job")] = i

    def spent_signed_out(q):
        return q.get("kind") == "ask" and str(q.get("question") or "").startswith("auto-resume spent in ") \
            and _spent_signed_out(root, q.get("job"), q.get("runlog"))

    first_ask = {}  # job -> index of its first ask line in the whole log, skipped lines included
    asked, repeats = {}, set()  # an ask repeating the job's previous one with no pick between, skipped lines included
    for i, q in enumerate(qlines):
        job = q.get("job")
        is_ask = q.get("kind") == "ask" or q.get("kind") is None and "question" in q
        if is_ask:
            first_ask.setdefault(job, i)
        if "pick" in q:
            asked.pop(job, None)
        elif is_ask and q.get("auto") is not True and not spent_signed_out(q):  # neither was ever a stop
            ask = (q.get("stopTitle"), q.get("question"))
            if asked.get(job) == ask:
                repeats.add(i)
            asked[job] = ask
    for i, q in enumerate(qlines):
        job, kind = q.get("job"), q.get("kind")
        if i in answered:
            continue
        if since is not None and str(job) in seen and (at := _epoch(q.get("date"))) is not None and at <= since:
            continue  # counted by an earlier digest that listed this job; a dateless line still counts
        if q.get("auto") is True:  # cleared without Trevor (log_stop auto): never a stop
            if kind == "stall" and str(job) in claimed:
                auto_stalls.append(job)
            continue
        if str(job) not in claimed or not (kind in HEALTH_STOP_KINDS or "question" in q and kind is None):
            continue
        if kind == "machine":
            continue  # every machine wait clears on its own (serve.py, cmd_ready), like an auto line
        if spent_signed_out(q):
            continue  # job 2793: a sign-out clears with a login, not a decision, like a machine wait
        first = first_ask.get(job) == i and kind in (None, "ask")
        planned = False  # a For later job's first ask, approve/abort only: the planned approval, no stop
        if first and isinstance(q.get("options"), list):
            cmds = [str(o.get("command") or "") if isinstance(o, dict) else "" for o in q["options"]]
            planned = any(c.startswith("approve ") for c in cmds) and any(c.startswith("abort ") for c in cmds) \
                and all(c.startswith(("approve ", "abort ")) for c in cmds) \
                and header_value(root / "jobs" / str(job) / "feature.md", "For later", ("yes",)) == "yes"
        planned = planned or first and q.get("stopTitle") == "DIGEST"  # a digest proposal's question is its point
        if not planned and first and q.get("stopTitle") in ("PICK", "PRODUCT_QUESTION"):  # the request planned this ask
            try:
                request = (root / "jobs" / str(job) / "feature.md").read_text(encoding="utf-8", errors="replace")
            except OSError:
                request = ""
            planned = any(not m[1] for m in HEALTH_PLANNED_STOP_RE.finditer(request))
        if not planned and i not in repeats and not (kind == "stall" == last.get(job)):
            hits["stops_per_job"].append(job)
        last[job] = kind
        if HEALTH_WAITING_RE.search(str(q.get("reason") or q.get("question") or "")):
            hits["waiting_on_job_stops"].append(job)
        if kind not in (None, "ask"):
            continue
        opts = q.get("options") if isinstance(q.get("options"), list) else []
        question = str(q.get("question") or "")
        if not question.startswith(("auto-resume spent in ", MAC_PERMISSION)) and q.get("stopTitle") not in RESUME_ANSWER_TITLES and \
                resume_abort_only([str(o.get("command") or "") if isinstance(o, dict) else None for o in opts]):
            hits["resume_abort_stops"].append(job)  # serve.py SPENT: a retry-limit ask is a stop, not a resume/abort one; a macOS permission ask only a person at the Mac clears
        if unreadable_question(question):
            hits["unreadable_asks"].append(job)
    for e in _health_file(d / "pipeline-fit.json", dict).get("jobs") or []:
        if not isinstance(e, dict) or str(e.get("id")) not in claimed:
            continue
        lane, fit = FIT_RANK.get(e.get("lane")), FIT_RANK.get(e.get("fit"))
        if lane is not None and fit is not None and fit < lane and not e.get("sensitive") \
                and e.get("excluded") is not True:  # the pipeline-fit row's own fit; no second heuristic here
            if e.get("lane") == "fast":
                folder = root / "jobs" / str(e["id"])
                recorded = _health_file(fit_file(folder), dict).get("fit")
                if recorded is False or (recorded is not True and _simple_refuses(folder)):
                    continue  # simple-fit refused it (recorded, else re-checked), so fast was the cheapest lane it could get
            parent = board.get(e["id"], {}).get("parent")
            if parent and every.get(parent, {}).get("lane") != "runall":
                continue  # a fix child of a non-runall (or unknown) parent never reaches Simple scrum
            hits["cheaper_lane_jobs"].append(e["id"])
    globs, seconds = ui_globs(root), 0
    for job_id in listed:
        folder = root / "jobs" / job_id
        routed = _json_lines(folder / "routing.log")
        lane = board.get(job_id, {}).get("lane") or "standard"
        reviewed = any(_real_review(p) for r in HEALTH_TEST_ROLES for p in folder.glob(f"round-*/{r}.md"))
        try:
            spec = (folder / "spec.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            spec = ""
        likely = likely_files(spec)
        if globs and not likely:  # no Likely files: ask the real diff; unreadable diff = UI unknown, not waste
            paths = _fit_diff(root, board.get(job_id, {}))[3]
            likely, unknown = (paths[1], False) if paths else ([], True)
        else:
            unknown = False
        no_ui = not unknown and (not globs or not any(glob_match(p, globs) for p in likely))
        if reviewed and (lane == "simple" or no_ui):
            spent = sum(r["duration_s"] for r in routed if is_num(r.get("duration_s"))
                        and any(t in str(r.get("role") or "") for t in HEALTH_TEST_ROLES))
            if round(spent / 60) > 0:  # under 30 s shows as 0 minutes: wasted nothing
                hits["test_waste_jobs"].append(job_id)
                seconds += spent
        simple = not job_complex(root, job_id)
        for r in routed:
            role = str(r.get("role") or "")
            if "fable" in str(r.get("model") or "") and (simple or ("planner" not in role and "spec-writer" not in role)):
                hits["fable_misuse"].append(job_id)
        try:
            fable = (folder / "fable.log").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            fable = []
        hits["fable_misuse"] += [job_id for line in fable if simple and line.split("\t")[2:3] == ["fable"]]
        job = board.get(job_id, {})
        if job.get("stage") == "done" and (str(job.get("reason") or "").startswith("merged, not live")
                                          or job.get("lane") not in ("simple", "runall", "bigboy", "edit") and not no_pr_job(job, root) and not job.get("pr")
                                          and not (folder / "verified.md").is_file()):
            m = re.search(r"/pull/(\d+)/?$", str(job.get("pr") or ""))
            if m and m[1] in on_main():  # main holds the PR: a stale reason must not flag it
                continue
            hits["not_shipped"].append(job_id)
    pulse = pulse_auto(_json_lines(pulse_path()))
    weekly = []  # (name, account, reset, budget, span) of every seven_day card, flagged after the loop
    for card in _health_file(d / "windows.json", list):
        b = card.get("budget") if isinstance(card, dict) else None
        if not isinstance(b, dict):
            continue
        account = f"-{card['account']}" if card.get("account") else ""  # main and owa can share a reset
        name, reset = f"{card.get('window')}-{card.get('resets_at')}{account}", card.get("resets_at")
        tokens = card.get("tokens") if isinstance(card.get("tokens"), dict) else {}
        burned = b.get("used_pct") == 0 and is_num(tokens.get("total")) and tokens["total"] > 0  # stale 0% sample
        span = WINDOW_SECS.get(card.get("window"))
        inside = [a for t, a in pulse if span and is_num(reset) and reset - span <= t <= reset]
        paused = bool(inside) and not any(inside)  # Auto continue off in every project all window: a deliberate pause
        if is_num(b.get("left_at_reset_pct")) and b["left_at_reset_pct"] > HEALTH_UNUSED_PCT and not burned and not paused:
            hits["unused_windows"].append(name)
        if card.get("window") == "seven_day":
            weekly.append((name, card.get("account") or "", reset, b, span))
        elif _burned_early(b, span, reset):
            hits["overburned_windows"].append(name)
    held_hours = _flag_weekly(weekly, hits["overburned_windows"])
    _first_flag_only(f"{root}:{digest_id}", hits)
    hits["overburned_windows"] = [f"{n} (every account held {held_hours[n]}h)" if n in held_hours else n
                                  for n in hits["overburned_windows"]]
    prev_id, prev = _previous_health(root, str(digest_id))
    metrics = {}
    for name, limit in HEALTH_LIMITS.items():
        value = (round(len(hits[name]) / len(listed), 2) if listed else None) if name == "stops_per_job" \
            else len(hits[name])
        old = prev.get(name, {}).get("value") if isinstance(prev.get(name), dict) else None
        old = old if is_num(old) else None
        flag = None
        if value is not None and old is not None:
            trend = value > old and (name != "stops_per_job" or len(hits[name]) >= 2)  # one stop is not a trend
            flag = "worse" if trend else "over twice" if value > limit and old > limit else None
        metrics[name] = {"value": value, "previous": old, "limit": limit, "jobs": sorted(set(hits[name])), "flag": flag}
    metrics["test_waste_jobs"]["minutes"] = round(seconds / 60)
    out = {"digest": str(digest_id), "previous": prev_id, "metrics": metrics,
           "auto_stalls": {"value": len(auto_stalls), "jobs": sorted(set(auto_stalls))}}
    _write_json(d / "health.json", out)
    return out


# --- pipeline health: digest-start files one backlog item per tool that failed in half its claimed jobs. ---
HEALTH_TITLE = "Pipeline health: "
CHECK_TIMEOUT_RE = re.compile(r"(?i)\btimed out\b")
HEALTH_JOBS_MAX = 1200  # characters of failing job ids in the item, under ITEM_MAX


def _codex_failures(folder):
    """The codex-review routing.log lines that are an invalid artifact; a deliberate skip (weekly limit, codex not
    installed: runner "skip") is no failure. Bad lines and a missing file: none."""
    return [d for d in _json_lines(folder / "routing.log") if d.get("role") == "codex-review"
            and d.get("outcome") == "invalid-artifact"]


def _round_text(folder, name):
    """Each round-*/<name> under folder that reads, as text; a trimmed or unreadable one is skipped."""
    out = []
    for p in sorted(folder.glob(f"round-*/{name}")):
        try:
            out.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    return out


def pipeline_health_counts(root, jobs: list[str]) -> dict:
    """{tool: [failing job ids]} for codex-review, review-e2e and check; a job counts once per tool."""
    out = {"codex-review": [], "review-e2e": [], "check": []}
    for job_id in jobs:
        folder = Path(root) / "jobs" / job_id
        if _codex_failures(folder):
            out["codex-review"].append(job_id)
        if any("Reviewer produced no output." in t for t in _round_text(folder, "review-e2e.md")):
            out["review-e2e"].append(job_id)
        if any(CHECK_TIMEOUT_RE.search(t) for t in _round_text(folder, "check.md")):
            out["check"].append(job_id)
    return out


def pipeline_health(root, digest_id: str, jobs: list[str]) -> list[str]:
    """For each tool that failed in at least half of jobs (and 2+), add one backlog item "Pipeline health: <tool> ..." to
    the trevskills-scrum board (add_target: where every pipeline tool lives), unless an open item of that title is
    already there. It creates no job and asks nothing. Returns the tools filed. A registry with no trevskills-scrum
    project files nothing. cmd_backlog_add errors (SystemExit, OSError) propagate."""
    filed = []
    target = add_target(root, "trevskills-scrum")
    for tool, failed in pipeline_health_counts(root, jobs).items():
        if target is None or len(failed) < 2 or len(failed) * 2 < len(jobs):
            continue
        title = HEALTH_TITLE + tool
        if tool == "codex-review":
            secs = sum(d["duration_s"] for j in failed for d in _codex_failures(Path(root) / "jobs" / j)
                       if type(d.get("duration_s")) in (int, float))
            lost = f"{round(secs / 60)} min lost"
        else:
            lost = "time lost not logged"
        listed = ", ".join(failed)
        if len(listed) > HEALTH_JOBS_MAX:
            listed = listed[:HEALTH_JOBS_MAX].rsplit(", ", 1)[0] + ", ..."
        item = (f"{title} failed in {len(failed)} of {len(jobs)} jobs of {Path(root).resolve().parent.name} in digest "
                f"{digest_id}, {lost}. Find and fix why {tool} fails across jobs. Failing jobs: {listed}")
        if cmd_backlog_add(target, [item], unless_open=title):
            filed.append(tool)
    return filed


# --- timing: digest-start writes digests/<NNN>/timing.md, the time each claimed job cost, for ## Time sinks ---
E2E_WAIT_REASON = "waiting on the E2E queue"  # newjob.md Check gate step 2 stalls a job on it (serve.py E2E_WAIT)
CHECK_WAIT_REASON = "waiting on the Check queue"  # the same stall on check.lock (serve.py CHECK_WAIT)
E2E_LOCK_RE = re.compile(r"\bexit 124\b")


def _mins(secs):
    """A duration as `1h05m` or `12m`, rounded to the minute; `-` for None."""
    if secs is None:
        return "-"
    m = max(round(secs / 60), 0)
    return f"{m // 60}h{m % 60:02d}m" if m >= 60 else f"{m}m"


def _mtime(p):
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _build_start(root, job_id):
    """Epoch secs of the earliest runs/*-start-<job_id>.log (named by its UTC spawn time), else None."""
    for p in sorted((Path(root) / "runs").glob(f"*-start-{job_id}.log")):
        try:
            return datetime.strptime(p.name[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return None


def _run_starts(root, job_id, skip=()):
    """Sorted epoch secs of every runs/<YYYYMMDD-HHMMSS>-<action>-<job_id>.log (one per board.spawn), any action but `skip`."""
    out = []
    for p in (Path(root) / "runs").glob(f"*-{job_id}.log"):
        if (m := re.fullmatch(r"\d{8}-\d{6}-([a-z]+(?:-[a-z]+)*)-" + re.escape(job_id) + r"\.log", p.name)) and m[1] not in skip:
            try:
                out.append(datetime.strptime(p.name[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                continue
    return sorted(out)


def _waited(prev, end, starts, mtimes, human=()):
    """Secs of [prev, end] spent waiting: each start in the window runs to the next file mtime (else end), and each
    `human` (start, end) span is clipped to the window; overlaps count once."""
    return _union_secs([(w, min(next((t for t in mtimes if t > w), end), end)) for w in starts if prev <= w < end]
                       + [(max(a, prev), min(b, end)) for a, b in human])


def _deps_done_at(job, by_id):
    """The latest board updatedAt (epoch secs) of job's depends_on blockers when every one is in by_id ({id: board
    job}) at stage done with an updatedAt _epoch reads; None otherwise (no depends_on, no by_id, a blocker missing, not
    done or undated)."""
    deps = job.get("depends_on")
    if by_id is None or not isinstance(deps, list) or not deps:
        return None
    ends = []
    for d in deps:
        b = by_id.get(d) if isinstance(d, str) else None
        if not isinstance(b, dict) or b.get("stage") != "done" or (at := _epoch(b.get("updatedAt"))) is None:
            return None
        ends.append(at)
    return max(ends)


def _head_spans(v):
    """The (start, end) epoch spans a current-gates.json head entry holds (note_current_gate, job 1593); an entry with no
    usable `spans` (old shape, bare epoch) is its "held" secs as one span from 0, else none: old heads all start together,
    so their union is the longest, the result before spans existed."""
    if not isinstance(v, dict):
        return []
    spans = v.get("spans")
    if isinstance(spans, list):
        good = [(a, b) for sp in spans if isinstance(sp, (list, tuple)) and len(sp) == 2
                for a, b in [sp] if type(a) in (int, float) and type(b) in (int, float) and b >= a]
        if good:
            return good
    held = v.get("held")
    if type(held) in (int, float) and held > 0:
        return [(0, held)]
    return []


def _union_secs(spans):
    """Total seconds covered by `spans` (start, end pairs), overlaps counted once."""
    return sum(b - a for a, b in _merge_spans(spans))


ASLEEP_GAP_S = 600  # write_timing: a pulse.log gap over this is the Mac asleep (serve.py writes a line about every 60 s awake)


def _asleep_secs(gaps, spans):
    """Seconds of the (a, b) gaps lying inside the union of `spans`; each second counts once."""
    return _union_secs([(max(a, c), min(b, d)) for a, b in gaps for c, d in _merge_spans(spans) if min(b, d) > max(a, c)])


def _merge_spans(spans):
    out = []
    for a, b in sorted(s for s in spans if s[1] > s[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _unnamed_clue(pieces, covered):
    """` (longest 14:02-15:10)`: the longest stretch of the Queue `pieces` that none of the `covered` spans (a gate, depends_on, sleep, setup or human wait) holds,
    as local clock times so the digest can match it against serve.log; empty when nothing is left (job 1993)."""
    cut, best = _merge_spans(covered), None
    for a, b in _merge_spans(pieces):
        for c, d in cut:
            if d <= a:
                continue
            if c >= b:
                break
            if c > a and (best is None or c - a > best[1] - best[0]):
                best = (a, c)
            a = max(a, d)
        if b > a and (best is None or b - a > best[1] - best[0]):
            best = (a, b)
    hm = lambda t: datetime.fromtimestamp(t).strftime("%H:%M")
    return f" (longest {hm(best[0])}-{hm(best[1])})" if best else ""


def _timing_row(root, job_id, job, stalls, waits=(), human=(), queued=(), by_id=None, asleep=(), autooff=(), heldgates=None, secs: dict | None = None):
    """(row cells, wall secs, rounds, no-change rounds, E2E lock waits, stall secs to resume) for one claimed job. The no-change cell is the count and the later round of each
    equal pair, e.g. `2 (rounds 2,3)`. Created is feature.md's
    mtime (else spec.md's), Spec starts at claimed-at.txt (cmd_ready) when sane, the wait before it counting as Queue; a shop or API run (board `worker`/`shop`/`runner` api) ends Spec at shop-at.txt (serve.py shop_tick; else the claim, else feature.md) and shows done minus that as Cloud, the last cell; with no spec.md (a simple job) feature.md to the first run log is Queue; done is the board updatedAt; each round's time runs from the previous round's last file
    (round 1: the build start, see _build_start) to its own last file, less the queue/machine waits in `waits` (epoch secs) and the needs-human `human` (start, end) spans, shown in Human wait.
    Each dep-waits.txt line (cmd_wait_on: `<epoch> <blocker>`) runs to the job's next run log (_run_starts), else
    spec.md's mtime; clipped to the Spec window, it moves from Spec to Queue. Each terminal-opens.txt epoch (serve.py
    note_terminal_open: a Terminal batch window opened) runs to the next run log, else done; clipped to the Queue pieces,
    overlaps once, it moves from Queue to the first Human wait (job 1823). `stalls` maps a job id to its stall
    epochs (None: no date); the Stalls cell gives each one's minutes to the next run log, `open` when none, `?` for None,
    then `limit <min>` (`limit open`) for each limit-holds.txt line (serve.py hold_limited: `<epoch> <account>`, job 1561)
    to the next run log, lines before the same run log counted once from the earliest, its span subtracted from the
    round like `waits`, then ` (held: <tokens>)` from stall-holds.txt (serve.py note_stall_hold: what auto_resume passed it over for).
    Each `queued` epoch (a questions.log queue-wait line) runs to the job's next run log, else the round's end, is
    subtracted like `waits` and adds one to E2E lock waits. An autoPlayed job's Round times start `paused `, a job with a Cloud span's `cloud `, and a job
    whose board entry lists depends_on gets each `depends_on:<id>` added to queue-gates.txt's gates (job 1587). Every
    gate prints its held minutes, longest first, ties in file order (job 1558): its head's "held" seconds in
    current-gates.json (note_current_gate), 0m with none, e.g. `vm_pressure 6h10m, cpu_queue 0m`; a depends_on:<id>
    gate's are the Queue pieces before that blocker's updatedAt when by_id has it at stage done, else its held
    seconds, else the whole Queue. With a Queue over 0, each head's minutes are clipped to it and the Queue less the
    longest depends_on head less the union of the other heads' held spans (job 1593), floored at 0, prints last as `unnamed <m>` when it rounds to
    1m or more (jobs 1568, 1587), then ` (longest HH:MM-HH:MM)`: the longest Queue stretch no gate, depends_on, sleep, setup or human wait covers (_unnamed_clue, job 1993).
    by_id (write_timing's {id: board job}): when every depends_on blocker is on it at stage done (_deps_done_at), the
    Queue cell is `<total> (<after> after depends_on)`, <after> being the part of each Queue piece (feature.md to the
    claim, each dep-waits.txt span, spec.md to round 1's start) after the latest blocker's updatedAt.
    secs, when given, gets "wall", "queue" and "human" (the Wall, Queue and summed Human wait cells in seconds, None
    when unknown)."""
    out = secs  # the gate code below reuses the name secs
    folder = Path(root) / "jobs" / job_id
    created = _mtime(folder / "feature.md") or _mtime(folder / "spec.md")
    done, spec_at = _epoch(job.get("updatedAt")), _mtime(folder / "spec.md")
    wall = done - created if done and created else None
    try:  # cmd_ready's claim (a BigBoy child; a hand start has none)
        claimed = float((folder / "claimed-at.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        claimed = None
    cloud = shop_at = None
    if job.get("worker") or job.get("shop") or job.get("runner") == "api":  # a shop or API run (job 1964): spec.md and every round file are stamped when its artifacts came home, so Spec ends at the dispatch
        try:
            cloud = shop_at = float((folder / "shop-at.txt").read_text(encoding="utf-8").strip())  # serve.py shop_tick, at the stage-cloud mark
        except (OSError, ValueError):
            cloud = claimed or created  # jobs dispatched before shop-at.txt: the claim wrote feature.md within minutes of it
        spec_at = cloud
    rounds = sorted(int(p.name[6:]) for p in folder.glob("round-*") if re.fullmatch(r"round-\d+", p.name) and p.is_dir())
    start = _build_start(root, job_id)
    qfrom = spec_at or created  # no spec.md (a simple job): feature.md to the first run log is Queue
    pre_human = 0  # a shop job that stopped needs-human before its home build: the shop run and the wait are not Queue (job 1508)
    if cloud and start and start >= qfrom:
        stop = min((a for a, _ in human if qfrom <= a < start), default=None)
        rework = next((r for r in _run_starts(root, job_id) if stop is not None and stop < r <= start), None)
        if rework:
            pre_human, qfrom = rework - stop, rework
    if qfrom and start and start >= qfrom:
        queue = start - qfrom
    else:  # no start log (a Run all or BigBoy child): round 1 starts at the claim or first run log after spec.md, the gap is Queue
        runs = _run_starts(root, job_id, ("resume",))  # a resume continues a session, it never starts round 1
        claim = claimed
        first = None if start or not qfrom or cloud else claim if claim and claim > qfrom else next((r for r in runs if r > qfrom), None)  # a shop run with no start log: the span after shop-at.txt is the shop run (Cloud), not Queue
        start, queue = (first, first - qfrom) if first else (spec_at, 0 if spec_at else None)
    pieces = [(qfrom, qfrom + queue)] if queue else []  # each (from, to) the Queue adds up, for `after depends_on`
    times, hwaits, heads, prev = [], [], [], start or created
    mtimes = sorted(t for q in folder.rglob("*") if (t := _mtime(q))) if waits else []
    runs = _run_starts(root, job_id)
    after = lambda t: next((r for r in runs if r > t), None)
    qspans = [(w, after(w) or float("inf")) for w in queued]
    try:  # serve.py hold_limited: a usage-limit pause (a hard stop) runs to the next run log, else the round's end
        holds = [float(l.split()[0]) for l in (folder / "limit-holds.txt").read_text(encoding="utf-8").splitlines()
                 if re.fullmatch(r"\d+(\.\d+)? \S+", l.strip())]
    except OSError:
        holds = []
    limits = {}  # next run log (None: open) -> earliest hold before it, so one stop held twice counts once
    for w in sorted(holds):
        limits.setdefault(after(w), w)
    qspans += [(w, nxt or float("inf")) for nxt, w in limits.items()]
    try:  # cmd_wait_on: a parentless job's dependency wait counts as Queue, not Spec
        dep = [float(l.split()[0]) for l in (folder / "dep-waits.txt").read_text(encoding="utf-8").splitlines()
               if re.fullmatch(r"\d+(\.\d+)? \S+", l.strip())]
    except OSError:
        dep = []
    # a dependency wait after spec.md runs to the next run log, inside a round (job 2077): cut from that round's time like `queued`, counted as Queue
    dspans = []
    for w in dep:
        a = max(w, spec_at) if spec_at else None
        b = after(w) or (float("inf") if spec_at and w >= spec_at else a)
        if shop_at and w < shop_at:  # a shop or API job's wait ends at its dispatch: the cloud run after it is Cloud, not Queue (onewitharts 2840)
            b = min(b, shop_at) if b is not None else shop_at
        if a is not None and b > a:
            dspans.append((a, b))
    qspans += dspans
    dep_in = []  # each such span clipped to the round it falls in
    for n in rounds:
        rd = folder / f"round-{n}"
        end = max((t for q in rd.iterdir() if (t := _mtime(q))), default=None)
        machine = _waited(prev, end, waits, mtimes, qspans) if end and prev else 0
        both = _waited(prev, end, waits, mtimes, [*qspans, *human]) if end and prev else 0
        if end and prev:
            dep_in += [(max(a, prev), min(b, end)) for a, b in dspans if min(b, end) > max(a, prev)]
        times.append(_mins(end - prev - both if end and prev else None))
        hwaits.append(both - machine)
        prev = end or prev
        try:
            heads.append((rd / "head.txt").read_text(encoding="utf-8", errors="replace").strip())
        except OSError:
            heads.append("")
    if rounds and prev and hwaits and done:  # a needs-human span opening after the last round's last file shows in no round time: it is that round's Human wait
        tail = sorted((max(a, prev), min(b, done)) for a, b in human)
        upto = prev
        for a, b in tail:  # overlaps count once
            a = max(a, upto)
            if b > a:
                hwaits[-1] += b - a
                upto = b
    same = [n for n, a, b in zip(rounds[1:], heads, heads[1:]) if a and a == b]
    waits = sum(len(E2E_LOCK_RE.findall(t)) for t in _round_text(folder, "check.md")) + len(queued)
    spec = spec_at - created if spec_at and created else None
    # cmd_ready's claim: a BigBoy child's dependency wait counts as Queue, not Spec; with no claim (a hand start) the first run log before spec.md stands in
    # a shop run with no claim and no local run log before shop-at.txt was held in the queue, and its spec writer ran on the worker (Cloud): shop-at.txt is the claim (job 1953)
    in_round = _union_secs(dep_in)
    if in_round:
        queue, pieces = (queue or 0) + in_round, pieces + _merge_spans(dep_in)
    claim = claimed if claimed is not None else next((r for r in runs if created and spec_at and created <= r <= spec_at), shop_at)
    spec_from = created
    dep_pieces = []  # the dependency waits moved from Spec to Queue
    if claim and spec_at and created and created <= claim <= spec_at:
        spec, queue, spec_from = spec_at - claim, queue + claim - created, claim
        pieces.append((created, claim))
        launch = next((r for r in _run_starts(root, job_id, ("resume",)) if r > claim), None) if claimed is not None else None  # a launch gate held the claimed job's run (job 2250): the claim to that first run log is Queue
        if launch and launch < spec_at:
            spec, queue, spec_from = spec_at - launch, queue + launch - claim, launch
            pieces.append((claim, launch))
    if dep and spec is not None:
        spans = sorted((max(w, spec_from), min(after(w) or spec_at, spec_at)) for w in dep)
        total, upto = 0, spec_from
        for a, b in spans:  # overlaps count once
            a = max(a, upto)
            if b > a:
                total, upto = total + b - a, b
                pieces.append((a, b))
                dep_pieces.append((a, b))
        total = min(total, spec)
        spec, queue = spec - total, queue + total
    try:  # serve.py note_terminal_open: a Terminal window waits on Trevor until the next run log (job 1823)
        opens = [float(l) for l in (folder / "terminal-opens.txt").read_text(encoding="utf-8").split()
                 if re.fullmatch(r"\d+(\.\d+)?", l)]
    except OSError:
        opens = []
    term_spans = _merge_spans([(max(w, x), min(after(w) or done or w, y)) for w in opens for x, y in pieces])
    term = min(_union_secs(term_spans), queue or 0)  # moved from Queue to Human wait, never named as a gate
    queue = queue - term if term else queue
    for a, b in term_spans:  # cut each Terminal wait out of the Queue pieces, so `after depends_on` and the gates never count it
        pieces = [(x, y) for p, q in pieces for x, y in ((p, min(q, a)), (max(p, b), q)) if y > x]
    spec_sleep = 0  # pulse.log gaps (the Mac asleep) inside the Spec window, less the dependency waits counted as Queue
    if spec and spec_at:
        spec_sleep = min(_asleep_secs(asleep, [(spec_from, spec_at)]) - _asleep_secs(asleep, [s for s in dep_pieces if s[0] >= spec_from]), spec)
    queue_sleep = _asleep_secs(asleep, pieces) if queue else 0  # pieces already leave out the Terminal waits, whose sleep is Human wait
    try:  # note_queue_gate: the launch gates that queued it
        gates = list(dict.fromkeys((folder / "queue-gates.txt").read_text(encoding="utf-8", errors="replace").split()))
    except OSError:
        gates = []
    try:  # note_current_gate's held seconds per head: every gate prints its held time, 0m with none (jobs 1485, 1558)
        seen = json.loads((folder / CURRENT_GATES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = None
    seen = seen if isinstance(seen, dict) else {}
    secs = lambda v: v["held"] if isinstance(v, dict) and type(v.get("held")) in (int, float) and v["held"] > 0 else 0
    held = {g: secs(seen.get(g.split("(", 1)[0])) for g in gates}
    bridged = {}  # job 1728: gate -> the gap spans between two spans of one head that no other head's span touches
    real = {g: _head_spans(seen.get(g.split("(", 1)[0])) for g in gates if not g.startswith("depends_on:")
            and isinstance(seen.get(g.split("(", 1)[0]), dict) and isinstance(seen[g.split("(", 1)[0]].get("spans"), list)}
    for g, sp in real.items():
        sp = sorted(sp)
        others = [x for h, v in real.items() if h != g for x in v]
        gaps = [(a[1], b[0]) for a, b in zip(sp, sp[1:]) if 0 < b[0] - a[1] <= 3600  # job 1814: hits days apart
                and not any(c < b[0] and d > a[1] for c, d in others)]  # hits just over GATE_HELD_GAP_SECS apart (2387)
        if gaps:
            bridged[g] = gaps
            held[g] += sum(b - a for a, b in gaps)
    reach = None  # job 1731: heads take turns, so a gap under GATE_HELD_GAP_SECS from one span's end to the next span's start, of any head, is held by the earlier head
    for a, b, g in sorted((a, b, g) for g, sp in real.items() for a, b in sp):
        if reach and a > reach[0] and a - reach[0] < GATE_HELD_GAP_SECS and (reach[0], a) not in bridged.get(reach[1], ()):
            bridged.setdefault(reach[1], []).append((reach[0], a))
            held[reach[1]] += a - reach[0]
        if not reach or b > reach[0]:
            reach = (b, g)
    stall_cell, stall_spans = [], []
    for at in sorted(stalls.get(job_id, ()), key=lambda t: (t is None, t or 0)):  # dated in order, then undated
        nxt = None if at is None else after(at)
        cell = "?" if at is None else "open" if nxt is None else _mins(nxt - at)
        if nxt and (slept := _asleep_secs(asleep, [(at, nxt)])) > 0 and _mins(slept) != "0m":  # the Mac asleep inside the stall
            cell += f" (asleep {_mins(slept)})"
        stall_cell.append(cell)
        if nxt:
            stall_spans.append((at, nxt))
    resume = max(_union_secs(stall_spans) - _asleep_secs(asleep, stall_spans), 0)  # overlapping stalls count once, the Mac asleep not at all
    stall_cell += [f"limit {_mins(nxt - w) if nxt else 'open'}" for nxt, w in sorted(limits.items(), key=lambda x: x[1])]
    paused = "paused " if job.get("autoPlayed") and times else ""  # sat paused until serve.py auto_play played it
    if cloud and done and done >= cloud and times:
        paused += "cloud "  # a shop job's whole cloud run is its round 1: the digest reader must not read it as a time sink
    if not rounds and (human or term) and done and created:  # no round folder (an ops or simple job): the answered asks, clipped to created..done, and the Terminal waits, overlaps once, are its Human wait (job 1691)
        spent = _union_secs([(max(a, created), min(b, done)) for a, b in human] + (term_spans if term else []))
        if spent:
            hwaits, pre_human, term = [spent], 0, 0
    if pre_human or term:  # the stop-to-rework span and the Terminal waits lie before round 1: they are the first round's Human wait
        hwaits = [(hwaits[0] if hwaits else 0) + pre_human + term, *hwaits[1:]]
    if queue and wall is not None:  # Queue is part of Wall, never more
        queue = min(queue, wall)
    if isinstance(job.get("depends_on"), list):  # waited on an earlier job by plan, beside any other gate (job 1587)
        gates = list(dict.fromkeys([*gates, *(f"depends_on:{d}" for d in job["depends_on"])]))
    dep_spans = []
    for g in gates:  # job 1558: a depends_on head holds the Queue before its blocker's done updatedAt, else its held time, else all of it
        if g.startswith("depends_on:"):
            dep = (by_id or {}).get(g[11:])
            end = _epoch(dep.get("updatedAt")) if isinstance(dep, dict) and dep.get("stage") == "done" else None
            rec = held.get(g) or 0  # job 1682: a recorded hold shorter than the Queue covers only its first seconds of it, so the asleep gate stays
            if end is None and 0 < rec < (queue or 0):
                left = rec
                for x, y in pieces:
                    if left <= 0:
                        break
                    dep_spans.append((x, min(y, x + left)))
                    left -= y - x
            else:
                dep_spans += pieces if end is None else [(x, min(y, end)) for x, y in pieces]  # where the sleep is already inside dep_wait
            held[g] = ((held.get(g) or queue or 0) if end is None
                       else min(sum(max(min(b, end) - a, 0) for a, b in pieces), queue or 0))
    if queue:  # job 1568: a head never holds more than the job's own Queue; the rest the longest leaves is unnamed
        held = {g: min(h, queue) for g, h in held.items()}
    def _mem(g):  # job 1810: serve.py note_held stores `<reason> Memory: ...`; the cell shows it after the held time
        v = seen.get(g.split("(", 1)[0])
        t = v.get("text") if isinstance(v, dict) else None
        return f" ({t[t.index('Memory: '):].replace('|', '/').strip()})" if isinstance(t, str) and "Memory: " in t else ""
    cells_g = [f"{g} {_mins(held[g])}{_mem(g)}" for g in sorted(gates, key=lambda g: -held[g])]
    dep_wait = max((h for g, h in held.items() if g.startswith("depends_on:")), default=0)  # blockers overlap: never summed
    head_spans = [sp for g in gates if not g.startswith("depends_on:") for sp in [*_head_spans(seen.get(g.split("(", 1)[0])), *bridged.get(g, ())]]
    other = _union_secs(head_spans)  # job 1593: heads held at different times add up; overlaps count once
    queue_sleep = min(queue_sleep, queue or 0)
    try:  # serve.py setup_done: a BigBoy child's Human setup wait, feature.md to Trevor's click, is its own Queue gate (job 1710)
        setup_at = float((folder / "setup-done-at.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        setup_at = None
    setup_wait = min(max(setup_at - created, 0), queue) if setup_at and created and queue else 0
    gated_sleep = min(_asleep_secs(asleep, [*dep_spans, *head_spans]), queue_sleep)  # already inside dep_wait or a head's span
    queue_sleep -= gated_sleep  # only the sleep outside the named gates is its own gate, taken off the unnamed rest
    if setup_wait and _mins(setup_wait) != "0m":
        cells_g.append(f"setup {_mins(setup_wait)}")
    if queue_sleep and _mins(queue_sleep) != "0m":
        cells_g.append(f"asleep {_mins(queue_sleep)}")
    human_q = _union_secs(_merge_spans([(max(a, x), min(b, y)) for a, b in human for x, y in pieces if min(b, y) > max(a, x)])) if queue and human else 0  # an answered ask inside the Queue is Human wait, not an unnamed gate (job 2594)
    human_q = max(human_q - _union_secs(head_spans), 0)  # a head's span already holds its own part
    named = [*dep_spans, *head_spans, *asleep, *[(a, b) for a, b in human], *([(created, created + setup_wait)] if setup_wait else [])]
    auto_q = 0  # job 2594: Queue inside a pulse.log stretch where the project's Auto continue was off, outside every gate above
    if queue and autooff:
        inside = [(max(a, x), min(b, y)) for a, b in autooff for x, y in pieces if min(b, y) > max(a, x)]
        auto_q = max(_union_secs([*inside, *named]) - _union_secs(named), 0)
    if auto_q and _mins(auto_q) != "0m":
        cells_g.append(f"auto off {_mins(auto_q)}")
    held_q, counted = 0, [*named, *(autooff if queue else ())]  # job 2599: Queue inside a pulse.log `held:<gate>` stretch of the project, outside every span above and the gate before it
    for g, spans in sorted((heldgates or {}).items()) if queue else ():
        inside = [(max(a, x), min(b, y)) for a, b in spans for x, y in pieces if min(b, y) > max(a, x)]
        secs = max(_union_secs([*inside, *counted]) - _union_secs(counted), 0)
        counted += inside
        held_q += secs
        if secs and _mins(secs) != "0m":
            cells_g.append(f"{g} {_mins(secs)}")
    if queue and _mins(rest := max(queue - dep_wait - other - queue_sleep - setup_wait - human_q - auto_q - held_q, 0)) != "0m":  # job 1587: a machine gate holds after the depends_on wait
        covered = [*dep_spans, *head_spans, *asleep, *[(a, b) for a, b in human], *autooff, *[sp for v in (heldgates or {}).values() for sp in v]]  # job 1993: where the unnamed rest lies, as clock times
        if setup_wait:
            covered.append((created, created + setup_wait))
        cells_g.append(f"unnamed {_mins(rest)}{_unnamed_clue(pieces, covered)}")
    gate_cell = ", ".join(cells_g) or "-"
    queue_cell = _mins(queue)
    if queue is not None and (blocked := _deps_done_at(job, by_id)) is not None:  # the part after the planned wait
        after = min(sum(max(b - max(a, blocked), 0) for a, b in pieces), queue)
        queue_cell += f" ({_mins(after)} after depends_on)"
    if out is not None:
        out.update(wall=wall, queue=queue, human=sum(hwaits) if hwaits else None)
    spec_cell = _mins(spec) + (f" (asleep {_mins(spec_sleep)})" if spec_sleep > 0 and _mins(spec_sleep) != "0m" else "")
    cells = [job_id, _mins(wall), spec_cell, queue_cell, gate_cell, str(len(rounds)), paused + ", ".join(times) or "-",
             ", ".join(map(_mins, hwaits)) or "-", f"{len(same)} (rounds {','.join(map(str, same))})" if same else "0", str(waits), ", ".join(stall_cell) or "0",
             _mins(done - cloud if cloud and done and done >= cloud else None)]
    try:  # serve.py note_stall_hold: what held its stalls
        held = (folder / "stall-holds.txt").read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        held = []
    if held:
        try:  # note_queue_gate's stall-gates.json: held seconds per head, longest first (ties in file order)
            seen = json.loads((folder / STALL_GATES).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seen = None
        seen = seen if isinstance(seen, dict) else {}
        rec = {t: seen.get(t.split("(", 1)[0]) for t in held}
        secs = lambda t: rec[t]["held"] if isinstance(rec[t], dict) and type(rec[t].get("held")) in (int, float) and rec[t]["held"] > 0 else 0
        named = lambda t: f"{t.split('(', 1)[0]} {_mins(secs(t))}" if isinstance(rec[t], dict) else t
        cells[10] += f" (held: {', '.join(named(t) for t in sorted(held, key=lambda t: -secs(t)))})"
    return cells, wall, len(rounds), len(same), waits, resume


RAM_HOLD_RE = re.compile(r"^\S+ free=(?:(\d+)%|unknown) sessions=(\d+)$", re.M)  # a serve.py note_ram_hold line
RUN_LOG_RE = re.compile(r"(\d{8}-\d{6})-(.+)\.log")  # a runs/ log: <UTC start>-<action>-<job id>.log (launch)
RUN_ACTION_RE = re.compile(r"[a-z]+(?:-[a-z]+)*")  # start, resume, cloud-home, ...


def _run_log_job(rest, ids):
    """The job id in a runs/ log name's `<action>-<job id>` part when it is one of `ids` (the action may hold a `-`:
    cloud-home); None for an id on no board (run-all, ui-sweep)."""
    parts = rest.split("-")
    for i in range(1, len(parts)):
        if (job := "-".join(parts[i:])) in ids and RUN_ACTION_RE.fullmatch("-".join(parts[:i])):
            return job
    return None


def _run_spans(root):
    """(start epoch, path, project, job id) per runs/ log of a job on this board or any registered project's board
    (project = the repo folder name, as `## Waiting on the E2E queue`). A board or runs/ folder that cannot be read
    skips that project; a name with no valid time or board job is skipped."""
    spans = []
    for scrum in dict.fromkeys([Path(root).resolve(), *((p / "scrum").resolve() for p in projects().values())]):
        try:
            ids = {j.get("id") for j in read_board(scrum)["jobs"]}
            names = sorted(os.listdir(scrum / "runs"))
        except (SystemExit, OSError):
            continue
        for name in names:
            if not (m := RUN_LOG_RE.fullmatch(name)) or (job := _run_log_job(m[2], ids)) is None:
                continue
            try:
                start = datetime.strptime(m[1], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                continue
            spans.append((start, scrum / "runs" / name, scrum.parent.name, job))
    return spans


def oom_lines(root, digest_id):
    """timing.md's `## Out of memory` lines (job 2185), one jetsam.line per jetsam.events() report since
    _pulse_since_any(root, digest_id), oldest first: `- <UTC time> largest <name> <x.x> GB · node total <y.y> GB · steps:
    <stem> <folder>, ... · jobs: <project>/<job id>, ... · cause: <jetsam.cause>`, `none` for an empty list. steps =
    jetsam.steps_at; jobs = every board job with a runs/ log whose span (the time in its name to its mtime) holds the
    event, each once."""
    import jetsam  # beside board.py; read only when a digest starts
    found = jetsam.events(_pulse_since_any(root, digest_id))
    spans, ends, lines = _run_spans(root) if found else [], {}, []
    for e in found:
        steps, jobs = jetsam.steps_at(e["at"]), []
        for start, path, project, job in spans:
            if start > e["at"] or f"{project}/{job}" in jobs:
                continue
            if path not in ends:  # stat each log once, and only one that began by an event
                ends[path] = _mtime(path)
            if ends[path] is not None and e["at"] <= ends[path]:
                jobs.append(f"{project}/{job}")
        lines.append(jetsam.line(e, steps, jobs))
    return lines


def _question_spans(root, board: dict) -> tuple[dict, dict, dict, dict]:
    """(stalls, waits, human, queue) by job id from questions.log, for _timing_row; board ({id: board job}) says which
    unanswered asks are still open."""
    stalls, waits, human, queue = {}, {}, {}, {}
    log, now = list(_json_lines(Path(root) / "questions.log")), time.time()
    for n, q in enumerate(log):  # needs-human spans: as the usage-window "needs-human time" loop
        at = _epoch(q.get("date"))
        if "options" not in q or not at or not isinstance(q.get("job"), str):
            continue
        nxt = next((x_at for x in log[n + 1:] if x.get("job") == q["job"] and (x_at := _epoch(x.get("date")))
                    and not (x.get("kind") == "note" and x.get("action") == "discuss")), None)
        if nxt is None and board.get(q["job"], {}).get("stage") == "needs-human":
            nxt = now
        if nxt is not None:
            human.setdefault(q["job"], []).append((at, nxt))
    for q in log:
        at = _epoch(q.get("date"))
        if at and isinstance(q.get("job"), str) and (q.get("kind") == "machine" or (
                q.get("kind") == "stall" and E2E_WAIT_REASON in str(q.get("reason") or ""))):
            waits.setdefault(q["job"], []).append(at)
        if q.get("kind") == "stall" and isinstance(q.get("job"), str):
            stalls.setdefault(q["job"], []).append(at)
        if q.get("kind") == "queue-wait" and at and isinstance(q.get("job"), str):
            queue.setdefault(q["job"], []).append(at)
    return stalls, waits, human, queue


def write_timing(root, digest_id, jobs):
    """digests/<NNN>/timing.md: one row per claimed job (wall, spec, queue (with the part after a done depends_on
    blocker's updatedAt: _timing_row's by_id is this board), queue gate = queue-gates.txt (every gate with its held minutes, 0m with none, longest first), rounds, round times, no-change rounds = a
    head.txt equal to the previous round's, E2E lock waits = `exit 124` in check.md plus queue-wait lines, questions.log stall lines, each as
    its minutes to the next run log),
    totals, every job on every registered board (and this one) now stalled or held (queue_waiting) on the E2E queue, per claimed
    job its ram-holds.txt lines (serve.py note_ram_hold): hold count, free RAM range and session range, and last
    `## Out of memory`: oom_lines, or None."""
    board = {j["id"]: j for j in read_board(root)["jobs"]}
    stalls, waits, human, queue = _question_spans(root, board)
    ticks = sorted(l["t"] for l in _json_lines(pulse_path()) if is_num(l.get("t")))  # read once: a gap over ASLEEP_GAP_S is the Mac asleep
    gaps = [(a, b) for a, b in zip(ticks, ticks[1:]) if b - a > ASLEEP_GAP_S]
    project = Path(root).resolve().parent.name  # the key pulse.log's projects dict uses (as `scrum.parent.name` below)
    keyed = [l for l in _json_lines(pulse_path()) if isinstance(l.get("projects"), dict) and project in l["projects"]]
    auto = pulse_auto(keyed, project)
    autooff = [(a, b) for (a, on), (b, _) in zip(auto, auto[1:]) if not on and 0 < b - a <= ASLEEP_GAP_S]  # a gap over ASLEEP_GAP_S is sleep, named already
    heldgates = {}  # job 2599: gate -> spans between a pulse.log tick naming `held:<gate>` in this project's gates and the next tick
    for l, nxt in zip(keyed, keyed[1:]):
        ps = l["projects"].get(project)
        if is_num(l.get("t")) and is_num(nxt.get("t")) and 0 < nxt["t"] - l["t"] <= ASLEEP_GAP_S and isinstance(ps, dict) and isinstance(ps.get("gates"), list):
            for g in ps["gates"]:
                if isinstance(g, str) and g.startswith("held:"):
                    heldgates.setdefault(g, []).append((l["t"], nxt["t"]))
    rows = [_timing_row(root, j, board.get(j, {}), stalls, waits.get(j, ()), human.get(j, ()), queue.get(j, ()), board, gaps, autooff, heldgates)
            for j in jobs]
    lines = [f"# Timing: digest {digest_id}", "",
             "| Job | Wall | Spec | Queue | Queue gate | Rounds | Round times | Human wait | No-change rounds | E2E lock waits | Stalls | Cloud |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    lines += ["| " + " | ".join(r[0]) + " |" for r in rows]
    lines += ["", "## Totals",
              f"Jobs: {len(rows)} · wall {_mins(sum(r[1] for r in rows if r[1]))} · rounds {sum(r[2] for r in rows)}"
              f" · no-change rounds {sum(r[3] for r in rows)} in {sum(1 for r in rows if r[3])} jobs"
              f" · E2E lock waits {sum(r[4] for r in rows)} in {sum(1 for r in rows if r[4])} jobs"
              f" · stalls {sum(len(stalls.get(j, ())) for j in jobs)} ({_mins(sum(r[5] for r in rows))} to resume)",
              "", "## Waiting on the E2E queue"]
    waiting, t = [], time.time()
    for scrum in dict.fromkeys([Path(root).resolve(), *((p / "scrum").resolve() for p in projects().values())]):
        try:
            other = read_board(scrum)
        except SystemExit:
            continue
        for j in other["jobs"]:
            at = _epoch(j.get("updatedAt"))
            if at and (stalled(j) and E2E_WAIT_REASON in str(j.get("reason") or "")
                       or queue_waiting(j) and j["reason"].startswith(E2E_QUEUE_WAIT)):
                waiting.append(f"- {scrum.parent.name}/{j['id']}: {_mins(t - at)}")
    lines += waiting or ["None"]
    lines += ["", "## RAM holds"]
    holds = []
    for j in jobs:
        try:
            text = (Path(root) / "jobs" / j / "ram-holds.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        got = RAM_HOLD_RE.findall(text)
        if not got:
            continue
        free = [int(f) for f, _ in got if f]
        n = [int(c) for _, c in got]
        holds.append(f"- {j}: {len(got)} holds, free RAM " + (f"{min(free)}%-{max(free)}%" if free else "unknown")
                     + f", sessions {min(n)}-{max(n)}")
    lines += holds or ["None"]
    lines += ["", "## Out of memory", *(oom_lines(root, digest_id) or ["None"])]
    (Path(root) / "digests" / digest_id / "timing.md").write_text("\n".join(lines) + "\n")


SIZE_REPORT_DAYS = 30
SIZE_REPORT_SKIP_LANES = ("runall", "bigboy")
SIZE_REPORT_TOP = 5
# (name, pattern) for the ask's first 200 characters; the first match is the job's task type
TASK_TYPES = tuple((name, re.compile(pattern, re.I | re.S)) for name, pattern in (
    ("label printing", r"\A(?=.*\b(?:re)?print(?:s|ed|ing)?\b).*\blabels?\b"),
    ("saving a shop note", r"\bknowledge save\b|\bmixing (?:note|tip)s?\b|\bnotes only\b"),
    ("film and print files", r"\bfilms?\b|\bgang sheets?\b|\bvectorcraft\b"),
    ("sending a text", r"\Atext\b|\A(?=.*\bsend(?:s|ing)?\b).*\b(?:imessage|text|sms)\b"),
    ("order lookup", r"\b(?:open|look(?:ing)? up|lookup|find|check|show|pull(?:ing)? up)\b.*\borders?\b"),
    ("music", r"\b(?:music|sonos|spotify|songs?|playlists?)\b"),
    ("status question", r"\A(?:status|how long|when|what time|did|is|are|has|where)\b|\b(?:estimates?|eta)\b"),
    ("job board changes", r"\blive board\b|\A(?=.*\bmove\b).*\bjobs?\b"),
))


def _size_report_boards():
    """[(project name, its scrum/ folder, {id: board job})] for every registered project whose board.json reads; each
    one that does not is named on one stderr line and left out."""
    out = []
    for name, repo in projects().items():
        scrum = repo / "scrum"
        try:
            jobs = {j["id"]: j for j in read_board(scrum)["jobs"]}
        except (SystemExit, OSError, ValueError, KeyError, TypeError) as e:
            print(f"size-report: skipped {name}: {e}", file=sys.stderr)
            continue
        out.append((name, scrum, jobs))
    return out


def _size_duration(secs) -> str:
    return "-" if secs is None else f"{round(secs)}s" if round(secs) < 60 else _mins(secs)


def _size_tokens(n) -> str:
    return "-" if n is None else f"{round(n):,}"


def _median(values):
    """The median of the known values; None when there are none."""
    known = [v for v in values if v is not None]
    return statistics.median(known) if known else None


def task_type(ask: str) -> str | None:
    """The first TASK_TYPES name matching the ask's first 200 characters, else None."""
    return next((name for name, pattern in TASK_TYPES if pattern.search(ask[:200])), None)


def _size_ask(scrum, job_id) -> str:
    """The job's feature.md without header lines, a leading `# `, `Lane: task.` and `Task, run right away:`."""
    import task_size
    try:
        text = (scrum / "jobs" / job_id / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    head, *rest = re.split(r"(?=^## )", text, maxsplit=1, flags=re.M)
    # a `Lane: ... — knowledge save. <the ask>` line carries the ask after its first sentence, so it stays
    head = task_size.HEADER_LINE_RE.sub(lambda m: m[0] if re.match(r"Lane:.*\.\s+\S", m[0], re.I) else "", head)
    body = re.sub(r"\A#\s+", "", (head + "".join(rest)).strip())
    return re.sub(r"Lane: task\.|Task, run right away:", "", body, flags=re.I).strip()


def _costliest(candidates) -> list[tuple]:
    """(type, job count, median run, median tokens) for up to SIZE_REPORT_TOP types of the (type, run, tokens)
    candidates, by total tokens, then total run time, then name."""
    by_type = {}
    for kind, run, tokens in candidates:
        by_type.setdefault(kind, []).append((run, tokens))
    ranked_types = sorted(by_type, key=lambda k: (-sum(t or 0 for _, t in by_type[k]),
                                                  -sum(r or 0 for r, _ in by_type[k]), k))
    return [(k, len(by_type[k]), _median(r for r, _ in by_type[k]), _median(t for _, t in by_type[k]))
            for k in ranked_types[:SIZE_REPORT_TOP]]


def _split_date(split: str | None, boards):
    """The split date: split itself, else the date of the earliest job on any board whose feature.md has a `Size:`
    header; None when there is neither."""
    if split is not None:
        try:
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", split):
                return date.fromisoformat(split)
        except ValueError:
            pass
        raise SystemExit(f"size-report: --split must be YYYY-MM-DD, got '{split}'")
    import task_size
    dates = []
    for _, scrum, jobs in boards:
        for job_id, job in jobs.items():
            try:
                text = (scrum / "jobs" / job_id / "feature.md").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if header_in(text, "Size", task_size.SIZES):
                dates.append(_job_date(scrum, job_id, job))
    return min(dates, default=None)


def _job_date(scrum, job_id, job):
    """The local date of the job's feature.md mtime, else of its updatedAt; every caller's job has one."""
    return date.fromtimestamp(_mtime(scrum / "jobs" / job_id / "feature.md") or _epoch(job.get("updatedAt")))


def _file_direct_script(root, kind, n, run, tokens) -> str:
    """One `Direct script for <kind>:` backlog item unless any line already holds it; `<kind>: #<id> added` or
    `<kind>: #<id> already on the backlog`."""
    key = f"Direct script for {kind}:"
    items = backlog_op(root, "add", unless_any=key, text=(
        f"{key} {n} quick or build asks in 30 days with no repo diff, median run {_size_duration(run)}, median tokens "
        f"{_size_tokens(tokens)}; add a script and a direct-tasks.json entry in skills/trevskills-scrum/"))
    state = "added" if items is not None else "already on the backlog"
    item = next((i for i in (items or backlog_items(root)) if key in i["text"]), {})
    return f"{kind}: #{item.get('id') or '-'} {state}"


def cmd_size_report(root, split: str | None = None, file_backlog: bool = False, now: float | None = None) -> str:
    """The 30-day size report as plain text: per size (task_size.job_size) the done jobs of every registered project."""
    if file_backlog and on_worker():
        raise SystemExit("size-report: --file-backlog runs only on the main Mac")
    import task_size  # here, not at the top: task_size imports board
    now = time.time() if now is None else now
    since = now - SIZE_REPORT_DAYS * 86400
    boards = _size_report_boards()
    cut = _split_date(split, boards)
    later = lambda day: cut is not None and day >= cut
    costs = cost_by_job(transcript_tokens(since, now))
    rows = []  # (size, after the split?, wait secs, run secs, tokens)
    candidates = []  # (task type, run secs, tokens) of the quick and build jobs with no PR that no script matches
    for name, scrum, jobs in boards:
        stalls, waits, human, queue = _question_spans(scrum, jobs)
        for job_id, job in jobs.items():
            at = _epoch(job.get("updatedAt"))
            if job.get("stage") != "done" or job.get("lane") in SIZE_REPORT_SKIP_LANES or at is None or at < since:
                continue
            secs = {}
            _timing_row(scrum, job_id, job, stalls, waits.get(job_id, ()), human.get(job_id, ()), queue.get(job_id, ()),
                        jobs, secs=secs)
            wait = secs["queue"]
            run = None if secs["wall"] is None or wait is None else max(secs["wall"] - wait - (secs["human"] or 0), 0)
            tokens = costs.get(name, {}).get(job_id, (None, 0))[0]
            size = task_size.job_size(scrum, job_id)
            rows.append((size, later(_job_date(scrum, job_id, job)), wait, run, tokens))
            if size != "direct" and not job.get("pr"):
                ask = _size_ask(scrum, job_id)
                if task_size.match_direct(ask) is None and (kind := task_type(ask)):
                    candidates.append((kind, run, tokens))
        for line in _json_lines(scrum / "direct-runs.jsonl"):
            at, seconds = _epoch(line.get("at")), line.get("seconds")
            if line.get("ok") is False or at is None or at < since or not is_num(seconds):
                continue
            rows.append(("direct", later(date.fromtimestamp(at)), 0, seconds, 0))
    lines = [f"Job size report: since {date.fromtimestamp(since)}, split {cut or 'none'}"]
    for size in task_size.SIZES:
        lines += ["", f"{size:<16}{'before':>12}{'after':>12}"]
        cols = [[r for r in rows if r[0] == size and r[1] is after] for after in (False, True)]
        lines.append(f"  {'jobs':<14}" + "".join(f"{len(c) or '-':>12}" for c in cols))
        for label, at, show in (("median wait", 2, _size_duration), ("median run", 3, _size_duration),
                                ("median tokens", 4, _size_tokens)):
            lines.append(f"  {label:<14}" + "".join(f"{show(_median([r[at] for r in c])):>12}" for c in cols))
    top = _costliest(candidates)
    lines += ["", "Costliest for the least work:"]
    lines += [f"  {kind}: {n} job{'' if n == 1 else 's'}, median run {_size_duration(run)}, "
              f"median tokens {_size_tokens(tokens)}" for kind, n, run, tokens in top] or ["  none"]
    if file_backlog:
        lines += [_file_direct_script(root, *entry) for entry in top]
    return "\n".join(lines)


# --- escapes: digest-start writes digests/<NNN>/escapes.md, each bug job traced by git blame to its origin job ---
ESCAPE_SKIP_RE = re.compile(r"(^|/)(__tests__|e2e|tests?)/|(^|/)test_[^/]*\.py$|\.(test|spec)\.[cm]?[jt]sx?$")
ESCAPE_JOB_RE = re.compile(r"scrum/jobs/([^/\s]+)/")
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? ", re.M)
# a porcelain line header: (sha, final line number)
BLAME_SHA_RE = re.compile(r"^([0-9a-f]{40,64}) \d+ (\d+)", re.M)
ESCAPE_UI_RE = re.compile(r"\.(tsx|jsx|css|scss|html)$", re.I)
# searched over the bug's feature.md title only (bug 2625: `guest/auth path unchanged` lower down named security)
ESCAPE_SECURITY_RE = re.compile(r"\b(auth[nz]?|authenticat\w*|authori[sz]\w*|injections?|secrets?|tokens?|passwords?"
                                r"|sessions?|permissions?|xss|data exposure)\b", re.I)
# searched over the bug's feature.md title only: `ui` is charged only when the title names a visual defect (bug 2755)
ESCAPE_VISUAL_RE = re.compile(r"\b(layouts?|spacing|overflow\w*|overlap\w*|cut off|align\w*|fonts?|mobile|scroll\w*|hidden"
                              r"|not showing|too tall|too wide)\b", re.I)
# a job whose feature.md says this is a refactor: _escape_lines re-blames its lines past it with --ignore-rev
ESCAPE_NEUTRAL_RE = re.compile(r"\b(no|zero) behaviou?r changes?\b", re.I)
ESCAPE_BUG_LANE_RE = re.compile(r"^Lane:.*\bbug\b", re.M | re.I)  # `Lane: simple — bug, cause pinned: ...`
# a -a,0 hunk whose first non-blank added line starts a new def, function or class only adds code (bug 1891)
ESCAPE_NEW_DEF_RE = re.compile(r"(def|function|class)\b")


def _escape_neutral(root, job) -> bool:
    """True when jobs/<job>/feature.md under `root` says no or zero behaviour change (ESCAPE_NEUTRAL_RE); an unreadable
    file counts as a behaviour change."""
    try:
        return bool(ESCAPE_NEUTRAL_RE.search((Path(root) / "jobs" / job / "feature.md").read_text(errors="replace")))
    except OSError:
        return False


def _escape_additive(old, new) -> bool:
    """True when `new` only inserts one run into `old` (old is new's common prefix plus its common suffix, non-overlapping)
    and that run, stripped, starts with `,`, or ends with `;` after a statement boundary (the run starts with `;`, or the text
    before it is empty or ends with `;`, `{` or `}`): an appended element or statement, not an edit (bug 1891). A run that
    ends with `;` but follows an open expression (`return cached` to `return cached || reload();`) is an edit."""
    if len(new) <= len(old):
        return False
    p = 0
    while p < len(old) and old[p] == new[p]:
        p += 1
    s = 0
    while s < len(old) - p and old[-1 - s] == new[-1 - s]:
        s += 1
    if p + s != len(old):
        return False
    run = new[p:len(new) - s].strip()
    before = old[:p].rstrip()
    return run.startswith(",") or run.endswith(";") and (run.startswith(";") or not before or before[-1] in ";{}")


def _escape_hunks(diff):
    """The old line numbers a --unified=0 `diff` touches: every -a,b hunk's lines, or its anchor max(a, 1) for -a,0, less a
    -a,0 hunk whose first non-blank added line starts ESCAPE_NEW_DEF_RE and, in a hunk with equal - and + counts, each old
    line its paired new line only adds to (_escape_additive)."""
    hunk, parts = set(), []
    for line in diff.splitlines():
        m = HUNK_RE.match(line)
        if m:
            parts.append((int(m[1]), 1 if m[2] is None else int(m[2]), [], []))
        elif parts and line[:1] in "-+":
            parts[-1][2 if line[0] == "-" else 3].append(line[1:])
    for a, b, minus, plus in parts:
        if not b:
            first = next((l.lstrip() for l in plus if l.strip()), "")
            if not ESCAPE_NEW_DEF_RE.match(first):
                hunk.add(max(a, 1))
        elif len(minus) == len(plus) == b:
            hunk |= {a + i for i, (o, n) in enumerate(zip(minus, plus)) if not _escape_additive(o, n)}
        else:
            hunk |= set(range(a, a + b))
    return hunk


def _escape_lines(repo, bug, board, root=None):
    """The escapes.md lines for bug job `bug` (_bug_job): its newest HEAD commit naming scrum/jobs/<bug>/, each non-test
    file's -a,b hunk lines (_escape_hunks) blamed on <sha>^, and every other board job named in a blamed commit's body, with its last-round PASSes
    (a PASS whose jobs/<origin>/round-<last>/review-<name>.md under `root` is missing or a skip stub is left out; `ui` and `ux` are left out
    unless a blamed file matches ESCAPE_UI_RE (`ui` also needs the title to match ESCAPE_VISUAL_RE), `security` unless the bug's feature.md title (first line) matches ESCAPE_SECURITY_RE).
    Blame runs with -w -M -C -C, so moved or copied lines go to the commit that wrote them, and is re-run with --ignore-rev
    past every blamed commit naming a job whose feature.md matches ESCAPE_NEUTRAL_RE (no behaviour change, digest 216)."""
    shas = _git(repo, "log", "HEAD", "-F", f"--grep=scrum/jobs/{bug}/", "--format=%H").decode().split()
    if not shas:
        return [f"- {bug} ← origin unknown: no merge commit"]
    sha = shas[0]
    changed = _git(repo, "show", "--format=", "--name-only", "--no-renames", sha).decode().splitlines()
    if not [f for f in changed if f and not ESCAPE_SKIP_RE.search(f)]:
        return [f"- {bug} ← origin unknown: only test files changed"]
    # an added file has no lines in <sha>^ to blame
    old = _git(repo, "show", "--format=", "--name-only", "--no-renames", "--diff-filter=a", sha).decode().splitlines()
    origins, bodies, neutral = {}, {}, {}
    for f in (f for f in old if f and not ESCAPE_SKIP_RE.search(f)):
        diff = _git(repo, "show", "--format=", "--unified=0", "--no-renames", sha, "--", f).decode(errors="replace")
        hunk = _escape_hunks(diff)
        if not hunk:
            continue
        ignore = set()
        while True:
            skip = [a for c in sorted(ignore) for a in ("--ignore-rev", c)]
            # the whole file, not -L ranges: -C finds no copy for a short -L range in a file the commit created
            blame = _git(repo, "blame", "--porcelain", "-w", "-M", "-C", "-C", *skip, f"{sha}^", "--", f)
            found = [c for c, n in BLAME_SHA_RE.findall(blame.decode(errors="replace")) if int(n) in hunk]
            for c in found:
                if c not in bodies:
                    body = _git(repo, "show", "-s", "--format=%B", c).decode(errors="replace")
                    named = [j for j in ESCAPE_JOB_RE.findall(body) if j != bug]
                    bodies[c] = next((j for j in named if j in board), None)
                    neutral[c] = bool(root) and any(_escape_neutral(root, j) for j in named)
            new = {c for c in found if neutral[c]} - ignore
            if not new:
                break
            ignore |= new
        for c in found:
            if bodies[c]:
                files = origins.setdefault(bodies[c], {})
                files[f] = files.get(f, 0) + 1
    if not origins:
        return [f"- {bug} ← origin unknown: no scrum job in blame"]
    try:
        title = (Path(root) / "jobs" / bug / "feature.md").read_text(errors="replace").split("\n", 1)[0]
        secure, visual = bool(ESCAPE_SECURITY_RE.search(title)), bool(ESCAPE_VISUAL_RE.search(title))
    except (OSError, TypeError):
        secure = visual = False
    out = []
    for origin, files in origins.items():
        ui = any(ESCAPE_UI_RE.search(f) for f in files)
        rounds = board[origin].get("rounds") or [{}]
        folder = Path(root) / "jobs" / origin / f"round-{len(board[origin].get('rounds') or [])}" if root else None
        passed = sorted(k for k, v in rounds[-1].items() if v == "PASS" and k != "check"
                        and not (folder and not _real_review(folder / f"review-{k}.md"))
                        and not (k in ("ui", "ux") and not ui) and not (k == "ui" and not visual) and not (k == "security" and not secure)) or ["none"]
        out.append(f"- {bug} ← {origin} · {sum(files.values())} lines in {', '.join(files)} · passed by: {', '.join(passed)}")
    return out


def _bug_job(root, job_id, lane) -> bool:
    """True when job_id is a bug fix: board lane `debug`, or a `Lane:` line in its feature.md or spec.md naming the word
    bug (ESCAPE_BUG_LANE_RE, a simple or fast bug fix, job 1528); an unreadable file counts as no line."""
    if lane == "debug":
        return True
    d = Path(root) / "jobs" / job_id
    for name in ("feature.md", "spec.md"):
        try:
            if ESCAPE_BUG_LANE_RE.search((d / name).read_text(encoding="utf-8", errors="replace")):
                return True
        except OSError:
            pass
    return False


def write_escapes(root, digest_id, jobs):
    """digests/<NNN>/escapes.md: for every claimed bug job (_bug_job), the origin jobs whose lines its fix changed
    (_escape_lines, git in the repo that holds root), or `No bug jobs`."""
    board = {j["id"]: j for j in read_board(root)["jobs"]}
    repo = Path(root).resolve().parent
    bugs = [j for j in jobs if _bug_job(root, j, board.get(j, {}).get("lane"))]
    lines = [l for j in bugs for l in _escape_lines(repo, j, board, root)]
    (Path(root) / "digests" / digest_id / "escapes.md").write_text("\n".join(lines or ["No bug jobs"]) + "\n")


# --- window-report: remembers each open usage window in windows/open.json (merge_limits drops closed ones) and, once
# one has closed, writes a zero-LLM scorecard windows/<window>-<resets_at>.json. Every timestamp in it is epoch seconds.
WINDOW_SECS = {"five_hour": 5 * 3600, "seven_day": 7 * 86400}
HIT_PCT = 90  # budget.hit_90_at: the first sighting at or above this used %
IDLE_SAMPLE_MAX_SECS = 300  # a gap between two runs longer than this is no idle sample


def _epoch(s):
    """An ISO timestamp as epoch seconds, None when it is not one."""
    try:
        return datetime.fromisoformat(s).timestamp()
    except (TypeError, ValueError):
        return None


def _json_lines_from(path, offset=0):
    """(newline-ended dict lines of a JSON-lines file from byte offset on, offset just past them, dict lines of a last
    line with no newline yet). Bad lines and an unreadable file are skipped."""
    out, tail = [], []
    end = offset
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            for raw in f:
                done = raw.endswith(b"\n")
                end += len(raw) if done else 0
                try:
                    d = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(d, dict):
                    (out if done else tail).append(d)
    except OSError:
        pass
    return out, end, tail


def _json_lines(path):
    """The dict lines of a JSON-lines file; bad lines and an unreadable file are skipped."""
    lines, _, tail = _json_lines_from(path)
    return lines + tail


def claimable_lines(root, state=None):
    """Each open backlog item an automatic claim may take now: not done, no Human setup, no open prerequisite, no open
    origin job, and auto_claim_ok (a `- Git: none` project only takes knowledge items). `state` is the board (read when None)."""
    state = read_board(root) if state is None else state
    _, items = read_backlog(root)
    for i in items:
        if not i["done"] and not i["setup"] and not waiting_on(i, items, state) and not origin_open(i, state) \
                and auto_claim_ok(root, i["text"]):
            yield i


def _project_idle(root, board) -> bool:
    """True when no board job is in an ACTIVE stage and some open backlog item could be claimed now (cmd_next's test)."""
    if any(j.get("stage") in ACTIVE for j in board["jobs"]):
        return False
    return any(claimable_lines(root, board))


def _band_split(fits, jobs) -> dict:
    """Band jobs (board `band` true: they ran at BAND_PCT+ weekly) against the rest, each {jobs, first_pass_rate,
    rework_rounds}, and `worse` true when the band's first pass rate is under the rest's, so a worse rate shows."""
    def stats(group):
        return {"jobs": len(group), "rework_rounds": sum(f["fix_rounds"] for f in group),
                "first_pass_rate": round(sum(f["fix_rounds"] == 0 for f in group) / len(group), 3) if group else None}
    band = stats([f for f in fits if jobs[f["id"]].get("band")])
    rest = stats([f for f in fits if not jobs[f["id"]].get("band")])
    worse = band["first_pass_rate"] is not None and rest["first_pass_rate"] is not None \
        and band["first_pass_rate"] < rest["first_pass_rate"]
    return {"band": band, "rest": rest, "worse": worse}


def _scorecard(root, e, t, board, questions, acc=None):
    """The scorecard dict for one remembered window entry `e` (resets_at <= t) of account `acc` (default: the first).
    Only that account's jobs (a job with no `account` is the first account's) and transcripts are counted."""
    root = Path(root)
    first = accounts()[0]
    acc = acc or first
    end = e["resets_at"]
    start = end - WINDOW_SECS[e["window"]]
    within = lambda ts: ts is not None and start <= ts < end
    jobs = {j["id"]: j for j in board["jobs"] if isinstance(j, dict) and isinstance(j.get("id"), str)
            and (j.get("account") or first.name) == acc.name}
    # budget
    used = e.get("used_pct")
    if is_num(used):
        budget = {"used_pct": used, "hit_90_at": e.get("hit_90_at"), "left_at_reset_pct": 100 - used,
                  "cap_idle_secs": end - e["hit_cap_at"] if is_num(e.get("hit_cap_at")) else 0}
    else:
        budget = dict.fromkeys(("used_pct", "hit_90_at", "left_at_reset_pct", "cap_idle_secs"))
    # done jobs and points
    _, items = read_backlog(root)
    done = sorted(i for i, j in jobs.items() if j.get("stage") == "done" and within(_epoch(j.get("updatedAt"))))
    done_jobs = []
    for i in done:
        pts = [it["points"] for it in items if it["job"] == i and it["points"] is not None]
        done_jobs.append({"id": i, "points": sum(pts) if pts else None})
    points_done = sum(d["points"] or 0 for d in done_jobs)
    globs = ui_globs(root)
    fits = [_fit_job(root, i, jobs[i], globs) for i in done if jobs[i].get("lane") not in ("bigboy", "runall")]
    # tokens: only this project's rows
    me = root.resolve().parent
    name = next((n for n, p in projects().items() if p.resolve() == me), None)
    pdir = transcripts_dir() if acc.name == first.name else acc.dir / "projects"
    rows = [r for r in transcript_tokens(start, end, pdir, keep=True) if r["project"] == name] \
        if name is not None and pdir.is_dir() else None
    tok = lambda r: sum(r[k] for k in TOKEN_KEYS)
    tokens = model_mix = cost_usd = None
    if rows is not None:
        by_job, model_mix = {}, {}
        for r in rows:
            if r["job"]:
                by_job[r["job"]] = by_job.get(r["job"], 0) + tok(r)
            mix = model_mix.setdefault(r["agent"], {})
            mix[r["model"] or "unknown"] = mix.get(r["model"] or "unknown", 0) + tok(r)
        tokens = {"total": sum(tok(r) for r in rows), "by_job": by_job}
        lane = {j["id"]: j.get("lane") or "standard" for j in board["jobs"]
                if isinstance(j, dict) and isinstance(j.get("id"), str)}
        cost_usd = {"total": 0, "by_job": {}, "by_lane": {}}
        for r in rows:
            usd = row_cost(r)
            cost_usd["total"] += usd
            if r["job"]:
                cost_usd["by_job"][r["job"]] = cost_usd["by_job"].get(r["job"], 0) + usd
        for i, usd in cost_usd["by_job"].items():
            ln = lane.get(i, "unknown")
            cost_usd["by_lane"][ln] = cost_usd["by_lane"].get(ln, 0) + usd
    total = tokens and tokens["total"]
    share = lambda ids: None if tokens is None else sum(tokens["by_job"].get(i, 0) for i in ids)
    pct = lambda n: round(100 * n / total, 1) if n is not None and total else None
    cache_read = rows and sum(r["cache_read_input_tokens"] for r in rows)
    fresh = rows and sum(r["input_tokens"] for r in rows)
    # wasted spend: aborted, stalled or unblocked in the window
    wasted = {i for i, j in jobs.items() if j.get("stage") == "aborted" and within(_epoch(j.get("updatedAt")))}
    for q in questions:
        if q.get("job") in jobs and within(q["_ts"]) and (
                q.get("kind") == "stall" or "unblock" in q
                or ("options" in q and str(q.get("reason") or "").startswith((STALLED, STALL)))):
            wasted.add(q["job"])
    wasted = sorted(wasted)
    over = [f["id"] for f in fits if f["over_routed"]]
    # reviewer yield
    findings = 0
    for p in root.glob("jobs/*/round-*/review-*.md"):
        try:
            if p.parts[-3] not in jobs or not within(p.stat().st_mtime) or not _real_review(p):
                continue
            body = md_section(p.read_text(encoding="utf-8"), "Findings") or ""
        except (OSError, ValueError):
            continue
        findings += len(re.findall(r"^\d+\. \[", body, re.M))
    review_tokens = rows and sum(tok(r) for r in rows if str(r["agent"]).startswith("scrum-review"))
    # local routing
    routed = [d for p in root.glob("jobs/*/routing.log")
              if p.parent.name in jobs for d in _json_lines(p) if within(_epoch(d.get("ts")))]
    # escapes: merged-with-gaps bigboy parents, and done jobs a later debug-lane job names
    escaped, escapes = set(), 0
    for i in done:  # one per parent from board.json; step 7 files the gaps, so no questions.log line
        if jobs[i].get("lane") == "bigboy" and str(jobs[i].get("reason") or "").startswith("merged + gaps"):
            escapes += 1
            escaped.add(i)
    all_done = {i: _epoch(j.get("updatedAt")) for i, j in jobs.items() if j.get("stage") == "done"}
    for i, j in jobs.items():
        f = root / "jobs" / i / "feature.md"
        try:
            if j.get("lane") != "debug" or not within(mtime := f.stat().st_mtime):
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        nums = set(re.findall(r"\bjob (\d{3,})\b", text))
        named = [d for d, at in all_done.items() if d != i and at is not None and at < mtime
                 and (re.search(rf"(?<![\w-]){re.escape(d)}(?![\w-])", text) or d.split("-", 1)[0] in nums)]
        if named:
            escapes += 1
            escaped.update(named)
    # needs-human time: each ask line's span until the job's next questions.log line, clipped to the window; a Discuss
    # note leaves the job waiting, so it ends no span
    needs_human = 0
    for n, q in enumerate(questions):
        if "options" not in q or q["_ts"] is None or q.get("job") not in jobs:
            continue
        nxt = next((x["_ts"] for x in questions[n + 1:] if x.get("job") == q.get("job") and x["_ts"] is not None
                    and not (x.get("kind") == "note" and x.get("action") == "discuss")), None)
        if nxt is None:
            if jobs.get(q.get("job"), {}).get("stage") != "needs-human":
                continue
            nxt = end
        needs_human += max(0, min(nxt, end) - max(q["_ts"], start))
    label = dict(WINDOWS)[e["window"]]
    return {
        "account": acc.name, "window": e["window"], "label": label, "resets_at": end, "start": start, "end": end,
        "written_at": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds"),
        "budget": budget, "headline": round(points_done / used, 3) if is_num(used) and used else None,
        "points_done": points_done, "done_jobs": done_jobs, "tokens": tokens, "cost_usd": cost_usd,
        "tokens_per_point": round(total / points_done, 3) if tokens is not None and points_done else None,
        "first_pass_rate": round(sum(f["fix_rounds"] == 0 for f in fits) / len(fits), 3) if fits else None,
        "band": _band_split(fits, jobs),
        "cache_hit_rate": round(cache_read / (fresh + cache_read), 3) if rows and fresh + cache_read else None,
        "model_mix": model_mix,
        "wasted_jobs": wasted, "wasted_tokens": share(wasted), "wasted_pct": pct(share(wasted)),
        "lane_fit": {"over_routed": over, "over_routed_tokens": share(over), "over_routed_pct": pct(share(over))},
        "reviewer_yield": round(findings / (review_tokens / 1000), 3) if tokens is not None and review_tokens else None,
        "local_routing": round(sum(d.get("runner") != "skip" and d.get("outcome") == "ok" for d in routed)
                               / len(routed), 3) if routed else None,
        "escapes": escapes, "escaped_jobs": sorted(x for x in escaped if isinstance(x, str)),
        "idle": {"ready_idle_secs": e.get("idle_secs") or 0, "needs_human_secs": round(needs_human)},
    }


def _write_json(path, data, indent=2):
    """Write json.dumps(data, indent=indent) + newline to path atomically: a per-call mkstemp name in path.parent (so
    concurrent writers never share a tmp file), then os.replace. On any error the tmp file is removed and it re-raises."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data, indent=indent) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def cmd_window_report(root, now=None) -> list[dict]:
    """Record every usage.json window into windows/open.json, then score each remembered window whose resets_at has
    passed into windows/<window>-<resets_at>.json (once: an existing scorecard is never rewritten) and drop it from
    open.json. A seven_day sample whose resets_at is under WINDOW_SECS['seven_day'] after (or before) that account's
    latest open or scored seven_day reset is dropped: another account's reset. Returns the scorecards written this run.
    The whole run holds windows/.lock."""
    t = time.time() if now is None else now
    wdir = Path(root) / "windows"
    wdir.mkdir(parents=True, exist_ok=True)
    with open(wdir / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            raw = json.loads((wdir / "open.json").read_text())
        except (OSError, ValueError):
            raw = {}
        opened = {k: v for k, v in raw.items() if isinstance(v, dict) and v.get("window") in WINDOW_SECS
                  and type(v.get("resets_at")) is int} if isinstance(raw, dict) else {}
        board, idle, accs = read_board(root), None, accounts()
        week = {}  # account -> its latest open or scored seven_day reset
        for p in wdir.glob("seven_day-*.json"):
            if m := re.fullmatch(r"seven_day-(\d+)(?:-(.+))?\.json", p.name):
                week[m[2] or accs[0].name] = max(int(m[1]), week.get(m[2] or accs[0].name, 0))
        for v in opened.values():
            if v["window"] == "seven_day":
                name = v.get("account") or accs[0].name
                week[name] = max(v["resets_at"], week.get(name, 0))
        for acc in accs:
            usage = read_usage(acc.name) or {}
            limits = usage.get("rate_limits") if isinstance(usage.get("rate_limits"), dict) else {}
            at = usage["written_at"] if is_num(usage.get("written_at")) else t
            for key, _ in WINDOWS:
                w = limits.get(key)
                if not isinstance(w, dict) or not is_num(w.get("resets_at")):
                    continue
                r = int(w["resets_at"])
                last = week.get(acc.name)
                if key == "seven_day" and last is not None and r != last and r - last < WINDOW_SECS["seven_day"]:
                    continue  # another account's reset in this one's sample (digest 121): no phantom window
                e = opened.setdefault(f"{key}-{r}" + ("" if acc is accs[0] else f"-{acc.name}"), {
                    "window": key, "resets_at": r, "used_pct": None, "hit_90_at": None, "hit_cap_at": None,
                    "idle_secs": 0, "last_tick": None, **({} if acc is accs[0] else {"account": acc.name})})
                used = w.get("used_percentage")
                if is_num(used):
                    e["used_pct"] = max(used, e["used_pct"]) if is_num(e.get("used_pct")) else used  # the peak
                    if used >= HIT_PCT and e.get("hit_90_at") is None:
                        e["hit_90_at"] = at
                    if 100 - used < USAGE_STOP_PCT and e.get("hit_cap_at") is None:
                        e["hit_cap_at"] = at
                if r > t:
                    gap = t - e["last_tick"] if is_num(e.get("last_tick")) else None
                    if gap is not None and 0 < gap <= IDLE_SAMPLE_MAX_SECS:
                        if idle is None:
                            idle = _project_idle(root, board)
                        if idle:
                            e["idle_secs"] = (e.get("idle_secs") or 0) + gap
                    e["last_tick"] = t
        written, questions = [], None
        for name, e in sorted(opened.items()):
            if e["resets_at"] > t:
                continue
            path = wdir / f"{name}.json"
            if not path.exists():
                if questions is None:
                    questions = [{**q, "_ts": _epoch(q.get("date"))} for q in _json_lines(Path(root) / "questions.log")]
                acc = next((a for a in accounts() if a.name == (e.get("account") or accounts()[0].name)), None)
                if acc is None:  # an account since removed: drop the entry, write no card
                    del opened[name]
                    continue
                card = _scorecard(root, e, t, board, questions, acc)
                _write_json(path, card)
                written.append(card)
            del opened[name]
        _write_json(wdir / "open.json", opened)
    return written


# Rules files: the scrum's own agents, SKILL.md and lane files, on which Simple scrum promotes (_simple_trigger).
RULES_RE = re.compile(r"(^|/)agents/scrum-[^/]*\.md$|(^|/)trevskills-scrum/SKILL\.md$|(^|/)trevskills-scrum/lanes/[^/]*\.md$")


def _git(worktree, *args):
    r = subprocess.run(["git", "-C", str(worktree), *args], capture_output=True, timeout=60)
    if r.returncode:
        raise ValueError(f"git {' '.join(args[:2])} failed: {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout


# --- route-check: the Fast lane promotion, Review clean-round and Approve model decisions (SKILL.md), from files ---
SCHEMA_RE = re.compile(r"(^|/)prisma/(schema\.prisma|migrations/)")  # SKILL.md Merge's schema guard
ENV_RE = re.compile(r"(^|/)\.env")
SENSITIVE_RE = re.compile(r"(^|/)(middleware|proxy)\.[cm]?[jt]sx?$|auth|session|login|signin|signup|password|permission"
                          r"|payment|billing|checkout|stripe|webhook|secret|credential", re.I)  # SKILL.md Fast lane
FAST_MAX_LINES, FAST_MAX_FILES = 100, 10
SIMPLE_MAX_LINES, SIMPLE_MAX_FILES = 30, 10


# --- review-plan: SKILL.md Review step 2 minus the Jev gate. Decides incremental vs full and writes the carried-forward
# and skip files before any spawn; behaviour-preserving move of the old prose, so every rule here is SKILL.md's.
SECURITY_RES = tuple(re.compile(p, re.I) for p in (
    SENSITIVE_RE.pattern,  # Fast lane sensitive-path regex
    SCHEMA_RE.pattern,  # Merge schema guard regex
    ENV_RE.pattern,
    r"(^|/)(package\.json|package-lock\.json|pnpm-lock\.yaml|yarn\.lock|requirements[^/]*\.txt|pyproject\.toml|go\.mod"
    r"|Cargo\.toml)$",  # manifest regex
    r"(^|/)api/|(^|/)route\.[cm]?[jt]sx?$",  # API regex
))
CARRIED = "VERDICT: PASS\nCarried forward from round {}: no blocking findings.\n"
UI_SKIP = "VERDICT: PASS\nSkipped by orchestrator: no UI files in diff.\n"
SECURITY_SKIP = "VERDICT: PASS\nSkipped by orchestrator: no sensitive files in diff.\n"
DELETION_SKIP = "VERDICT: PASS\nSkipped by orchestrator: diff is at least 90% deletions.\n"
NOMARKUP_SKIP = "VERDICT: PASS\nSkipped by orchestrator: no UI file's diff touches markup, styling or copy.\n"
VISUAL_SKIP = "VERDICT: PASS\nSkipped by orchestrator: visual diff found every captured pair identical and the spec says no visual change.\n"


def _project_md_list(root, label):
    """The entries of root/project.md's `- <label>:` line (see `_project_list`); None when the file is unreadable."""
    try:
        text = (Path(root) / "project.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _project_list(text, label)


def ui_globs(root):
    """project.md's `- UI globs:` entries; None when the file or line is missing, empty or `none`."""
    return _project_md_list(root, "UI globs") or None


def output_globs(root):
    """project.md's optional `- Output globs:` entries (print output code outside UI globs); [] when missing or `none`."""
    return _project_md_list(root, "Output globs") or []


def project_value(text, label):
    """The stripped value of project.md's first `- <label>:` line; "" when there is no such line."""
    for line in text.splitlines():
        if m := re.match(rf"^\s*-\s*{re.escape(label)}:(.*)$", line):
            return m[1].strip()
    return ""


def _project_list(text, label):
    """The entries of project.md's `- <label>:` line; None when there is no such line, [] when it is empty or `none`."""
    for line in text.splitlines():
        if m := re.match(rf"^\s*-\s*{re.escape(label)}:(.*)$", line):
            globs = [g.strip("`") for g in m[1].split() if g.strip("`")]
            return [] if globs == ["none"] else globs
    return None


SERVER_ONLY_RE = re.compile(r"(^|/)app/api/|(^|/)route\.(ts|js|tsx)$")


def glob_match(path, globs, server_ok=False):
    """First-run setup's matching: `*.ext` is a suffix, `dir/` a directory path component, anything else an exact path.
    A server-only path (an `api/` directly under `app/`, or a `route.ts|js|tsx` basename) is never UI, whatever the globs;
    `server_ok=True` (Output globs only, job 2406) lets such a path match."""
    if not server_ok and SERVER_ONLY_RE.search(path):
        return False
    for g in globs:
        if g.startswith("*."):
            if path.endswith(g[1:]):
                return True
        elif g.endswith("/"):
            if ("/" + g) in ("/" + path):
                return True
        elif path == g:
            return True
    return False


def _names(wt, *args):
    """git diff --name-only <args> as a set of paths; None when the diff can't be read."""
    try:
        return set(_git(wt, "-c", "core.quotePath=false", "diff", "--name-only", *args, "--").decode().splitlines())
    except (ValueError, OSError, UnicodeDecodeError, subprocess.SubprocessError):
        return None


ORCH_REVIEW_RE = re.compile(
    "|".join(re.escape(t) for t in (UI_SKIP, SECURITY_SKIP, DELETION_SKIP, VISUAL_SKIP, NOMARKUP_SKIP)) + "|"
    + re.escape(CARRIED).replace(r"\{\}", r"\d+"))


SCRIPT_EXT_RE = re.compile(r"\.(tsx?|jsx?|mjs|cjs)$")
_KW = r"(return|const|let|var|if|else|import|export|throw|await|break|continue|case|default|function|type|interface|async|new)\b"
MARKUP_LINE_RE = re.compile(
    r"(?<![\w>)\]])</?[A-Za-z>]"  # a JSX tag (not a generic like useState<Foo>)
    r"|/>|\bclassName\b|\bclass\s*=|\bstyle\b|\bsx\s*=|\b(cn|clsx|cva|twMerge)\("  # markup and styling
    r"|[\"'`][^\"'`]*[A-Za-z]{2,}\s+[A-Za-z]{2,}[^\"'`]*[\"'`]"  # a quoted string of two or more words (copy)
    rf"|^\s*(?!{_KW})[A-Za-z][A-Za-z,.'!?:-]*(\s+[A-Za-z][A-Za-z,.'!?:-]*)+\s*$")  # bare JSX text of two or more words


def _renames(wt, base):
    """{new path: old path} for each file `git diff -M --name-status base...HEAD` reports as renamed; None when unreadable."""
    try:
        parts = _git(wt, "diff", "-M", "--name-status", "-z", f"{base}...HEAD", "--").decode().split("\0")
    except (ValueError, OSError, UnicodeDecodeError, subprocess.SubprocessError):
        return None
    out, i = {}, 0
    while i < len(parts) and parts[i]:
        if parts[i].startswith(("R", "C")):
            if parts[i].startswith("R"):
                out[parts[i + 2]] = parts[i + 1]
            i += 3
        else:
            i += 2
    return out


def _no_markup_change(wt, base, files):
    """True when every file of `files` (UI-glob runtime paths) is a `*.baseline.json` (a guard's path-keyed counts,
    never rendered) or a script file (ts/tsx/js/jsx) whose added and removed lines in base...HEAD match none of
    MARKUP_LINE_RE: a logic-only change. A renamed file that is not a route file (an app route file name, or a Pages Router `pages/` directory segment in either path) is diffed against its old path,
    so a move with import-only edits counts as no markup change. Any other extension, an unreadable diff or an empty
    `files` is False, so the reviewers run."""
    if not files:
        return False
    renames = None
    for f in files:
        if f.endswith(".baseline.json"):
            continue
        if not SCRIPT_EXT_RE.search(f):
            return False
        if renames is None:
            renames = _renames(wt, base)
            if renames is None:
                return False
        old = renames.get(f)
        routed = old and any(APP_ROUTE_FILE_RE.search(x) or PAGES_ROUTE_DIR_RE.search(x) for x in (old, f))
        paths = [old, f] if old and not routed else [f]
        try:
            out = _git(wt, "-c", "core.quotePath=false", "diff", "-M", "-U0", "--no-color", f"{base}...HEAD", "--",
                       *paths).decode()
        except (ValueError, OSError, UnicodeDecodeError, subprocess.SubprocessError):
            return False
        for line in out.splitlines():
            if line[:1] in "+-" and not line.startswith(("+++", "---")) and MARKUP_LINE_RE.search(line[1:]):
                return False
    return True


def _drop_stale(rd, spawn):
    """Delete an earlier run's skip or carried-forward file for each spawned role; real review output stays."""
    for r in spawn:
        p = rd / f"review-{r}.md"
        try:
            if ORCH_REVIEW_RE.fullmatch(p.read_text(encoding="utf-8")):
                p.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass


MIGRATION_SQL_RE = re.compile(r"prisma/migrations/[^/]+/migration\.sql")
RENAME_DROP_RE = re.compile(rb"\b(RENAME|DROP)\b", re.I)


def _added_migrations(wt, rng):
    """The migration.sql paths the diff `rng` adds; None when unreadable."""
    names = _names(wt, "--no-renames", "--diff-filter=A", rng)
    return None if names is None else [p for p in names if MIGRATION_SQL_RE.fullmatch(p)]


def _own_lines(wt, base, head):
    """The job's own change at `head`, comparable across a merge of main: the sorted [(path line, changed lines)] of
    base...head (merge.md step 5 sub-step 4's `+`/`-` test, plus a binary file's blob ids). Each added
    migration folder's name loses its timestamp everywhere, so a renamed folder compares equal. None when unreadable."""
    added = _added_migrations(wt, f"{base}...{head}")
    if added is None:
        return None
    try:
        out = _git(wt, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                   "--no-renames", "-U0", f"{base}...{head}", "--")
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    for folder in (p.split("/")[2] for p in added):
        out = out.replace(folder.encode(), re.sub(r"^\d{14}_", "_", folder).encode())
    files = []
    for block in re.split(rb"^diff --git ", out, flags=re.M)[1:]:
        header, *hunks = re.split(rb"^@@", block, maxsplit=1, flags=re.M)
        header = header.split(b"\n")
        binary = any(l.startswith(b"Binary files ") for l in header)
        kept = [l for l in header if binary and l.startswith(b"index ")]
        kept += [l for h in hunks for l in h.split(b"\n") if l.startswith((b"+", b"-"))]
        files.append((header[0], kept))
    return sorted(files)


def _code_pass_holds(wt, base, since):
    """True when a behind_main round may carry the code PASS forward: the job's own lines are the same at `since` and
    HEAD, and no migration the branch adds holds RENAME or DROP (job 811: a clean merge broke its renamed columns).
    Anything unreadable is False, so the code reviewer runs."""
    added = _added_migrations(wt, f"{base}...HEAD")
    if added is None:
        return False
    try:
        if any(RENAME_DROP_RE.search(_git(wt, "show", f"HEAD:{p}")) for p in added):
            return False
    except (ValueError, OSError, subprocess.SubprocessError):
        return False
    before = _own_lines(wt, base, since)
    return before is not None and before == _own_lines(wt, base, "HEAD")


def _incremental_since(prev, wt, base, behind_main=False):
    """(SINCE, round-(N-1) verdicts, carry code) when an incremental re-review holds, else None (the full-review
    fallback). carry code: behind_main and _code_pass_holds, which also covers a renamed migration path no review saw."""
    try:
        since = (prev / "head.txt").read_text(encoding="utf-8", errors="replace").strip()
        if not since or since.startswith("-"):
            return None
        _git(wt, "rev-parse", "--verify", "--quiet", f"{since}^{{commit}}")
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    verdicts = {r: first_word(prev / f"review-{r}.md", ("PASS", "CHANGES")) for r in REVIEWERS}
    if any(v not in ("PASS", "CHANGES") for v in verdicts.values()):
        return None  # a re-review would have no findings to check
    fix, seen, own = _names(wt, since, "HEAD"), _names(wt, f"{base}...{since}"), _names(wt, f"{base}...HEAD")
    carry = behind_main and _code_pass_holds(wt, base, since)
    if fix is None or seen is None or own is None or not (carry or fix & own <= seen):
        return None  # the fix touched a file of the job's own diff that the earlier reviews never saw
    return since, verdicts, carry


def _rework_roles(prev):
    """Roles named on a `fix-now` line of prev/decision.md when that decision is REWORK; else empty."""
    if first_word(prev / "decision.md", ("REWORK",)) != "REWORK":
        return set()
    text = (prev / "decision.md").read_text(encoding="utf-8", errors="replace")
    return {r.lower() for line in text.splitlines() if "fix-now" in line.lower()
            for r in re.findall(r"\b(security|ux|ui|code)\b", line, re.I)}


def _unrendered_roles(root, jobdir, n, wt, base):
    """{"ui", "ux"} minus each role that rendered (a `^Rendered:` line) in an earlier round at the current HEAD; empty
    when the diff hits no UI globs. The approver only accepts a same-HEAD render, so an older one is never carried."""
    globs, files = ui_globs(root), _names(wt, f"{base}...HEAD")
    if not globs or files is None or not any(glob_match(f, globs) for f in files):
        return set()
    try:
        head = _git(wt, "rev-parse", "HEAD").decode().strip()
    except (ValueError, OSError, subprocess.SubprocessError):
        return {"ui", "ux"}
    out = {"ui", "ux"}
    for k in range(1, n):
        d = jobdir / f"round-{k}"
        try:
            if (d / "head.txt").read_text(encoding="utf-8", errors="replace").strip() != head:
                continue
            out -= {r for r in ("ui", "ux") if (d / f"review-{r}.md").is_file() and re.search(
                r"^Rendered:", (d / f"review-{r}.md").read_text(encoding="utf-8", errors="replace"), re.M)}
        except OSError:
            continue
    return out


# --- e2e-specs: the Check gate's and trevskills-e2e's route-to-spec mapping, so a job runs only the specs its diff needs.
RUNTIME_EXCLUDE_RE = re.compile(r"(^|/)(__tests__|e2e|tests?|docs?)/|\.(test|spec)\.[cm]?[jt]sx?$|\.(md|mdx|txt)$")  # newjob.md
E2E_FULL_DEFAULT = ["src/app/layout.tsx", "app/layout.tsx", "src/app/globals.css", "app/globals.css",
                    "src/middleware.ts", "middleware.ts", "src/proxy.ts", "proxy.ts", "playwright.config.ts",
                    "playwright.config.js"]
APP_ROUTE_FILE_RE = re.compile(r"(^|/)(page|layout|template|loading|error|not-found|default)\.[^/]*$")
PAGES_ROUTE_DIR_RE = re.compile(r"(^|/)pages/")
SOURCE_RE = re.compile(r"\.([cm]?[jt]sx?|vue|svelte|astro)$")
IMPORT_RE = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)['"]([^'"]+)['"]""")
# One shell word: quoted runs, a $( ... ) with one level of nested parens, or plain characters.
SHELL_WORD = r"""(?:'[^']*'|"[^"]*"|\$\((?:'[^']*'|"[^"]*"|\([^()]*\)|[^()'"])*\)|[^\s'"])+"""
ENV_PREFIX_RE = re.compile(rf"^(?:\s*[A-Za-z_][A-Za-z0-9_]*={SHELL_WORD})*")
# The Playwright wrapper that sets use.channel from SCRUM_PW_CHANNEL (a machine without Playwright's own Chromium).
PW_CHANNEL_CONFIG = '"$HOME/.claude/skills/trevskills-e2e/channel.config.mjs"'
E2E_BUDGET_MS = 600000  # job E2E runs (B e2e-specs <id>, the Check gate) stop at 10 min (job 1311)
E2E_SLOW_ITEM = "Speed up the slowest job E2E spec files"  # cmd_e2e_budget's backlog item, deduped by unless_open
VIEW_DIR_RE = re.compile(r"(?:^|/)views/([^/]+)/")  # a dashboard views/<name>/ folder: its specs name `view=<name>`


def _route_of(path):
    """(route, prefix) for a file under an `app/` or `pages/` directory, else None. app/: the directory's route without
    (group) and @slot segments, and a layout.* covers its route as a prefix; pages/: the path, index -> its parent."""
    parts = path.split("/")
    if "app" in parts[:-1]:
        segs = [s for s in parts[parts.index("app") + 1:-1] if not (s.startswith("(") and s.endswith(")"))
                and not s.startswith("@")]
        return "/" + "/".join(segs), parts[-1].split(".")[0] == "layout"
    if "pages" in parts[:-1]:
        segs = parts[parts.index("pages") + 1:]
        segs[-1] = segs[-1].split(".")[0]
        if segs[-1] == "index":
            segs.pop()
        return "/" + "/".join(segs), False
    return None


def _route_re(route, prefix):
    """A route as it appears in a spec string literal; a [param] segment matches any one segment, [...x] one or more
    and [[...x]] zero or more. A body that can match empty (a root [[...x]]) still needs its leading /."""
    seg = r"/[^/'\"`?#]+"
    body = "".join(f"(?:{seg})*" if s.startswith("[[...") else f"(?:{seg})+" if s.startswith("[...")
                   else seg if s.startswith("[") else "/" + re.escape(s) for s in route.split("/") if s)
    if body and re.fullmatch(body, ""):
        body = "(?=/)" + body
    end = r"(?=['\"`?#])"
    if prefix:
        return re.compile(rf"['\"`]{body}(?:/[^'\"`?#\s]*)?{end}" if body else rf"['\"`]/[^'\"`?#\s]*{end}")
    return re.compile(rf"['\"`]{body or '/'}/?{end}")


def _e2e_dir(wt):
    """testDir from playwright.config.* (a plain string literal outside comments, as _pw_test_dirs reads it), else e2e/,
    else tests/ (repo-relative, no trailing slash)."""
    for cfg in sorted(wt.glob("playwright.config.*")):
        if (test_dirs := _pw_test_dirs(cfg.read_text(encoding="utf-8", errors="replace"))) and "$" not in test_dirs[0]:
            return test_dirs[0].strip().removeprefix("./").rstrip("/")
    return "e2e" if (wt / "e2e").is_dir() else "tests"


def _import_index(sources):
    """{last segment of an import specifier: files importing it} over the tracked source files."""
    index = {}
    for f, text in sources.items():
        for spec in IMPORT_RE.findall(text):
            index.setdefault(spec.rstrip("/").rsplit("/", 1)[-1], set()).add(f)
    return index


def _importers(index, path):
    """Files with an import specifier ending in path's basename (its directory for index.*)."""
    p = Path(path)
    names = {p.parent.name} if p.stem == "index" else {p.name, p.stem}
    return sorted(set().union(*(index.get(n, set()) for n in names)) - {path})


def _e2e_command(cmd, specs=(), budget=False):
    """The E2E command narrowed to specs: after `--` for npm run, appended for playwright test, else
    `npx playwright test` keeping the leading NAME=value tokens. budget puts `--global-timeout=E2E_BUDGET_MS` first;
    with SCRUM_PW_CHANNEL set, `--config PW_CHANNEL_CONFIG` goes before the specs; with no specs (the full suite) any
    other command stays as it is."""
    cap = [f"--global-timeout={E2E_BUDGET_MS}"] if budget else []
    conf = ["--config", PW_CHANNEL_CONFIG] if os.environ.get("SCRUM_PW_CHANNEL", "").strip() else []
    args = " ".join([*cap, *conf, *(shlex.quote(s) for s in specs)])
    if not args:
        return cmd
    if re.search(r"\bnpm run\b", cmd):
        return f"{cmd} -- {args}"
    if re.search(r"\bplaywright test\b", cmd):
        return f"{cmd} {args}"
    if not specs:
        return cmd
    env = ENV_PREFIX_RE.match(cmd)[0].strip()
    return f"{env} npx playwright test {args}".lstrip()


def changed_routes(wt: Path, ui: list[str]) -> dict[str, set[tuple[str, bool]]]:
    """{changed UI file: its (route, prefix) pairs}: follow each file's importers over wt's tracked source files until
    they reach route files (_route_of). Shared by e2e_specs and render_paths."""
    wt = Path(wt)
    try:
        tracked = _git(wt, "ls-files").decode(errors="replace").splitlines()
    except (ValueError, OSError, subprocess.SubprocessError):
        tracked = []
    sources = {}
    for f in tracked:
        if SOURCE_RE.search(f) and not RUNTIME_EXCLUDE_RE.search(f) and "node_modules/" not in f:
            try:
                sources[f] = (wt / f).read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
    index, out = _import_index(sources), {}
    # app/ folders that hold a route file: a colocated module only maps to its own folder's route when it is one of them
    route_dirs = {f.rsplit("/", 1)[0] for f in tracked if "app" in f.split("/")[:-1] and APP_ROUTE_FILE_RE.search(f)}
    for f in ui:
        routes, seen, todo = set(), {f}, [f]
        while todo:  # follow importers until they reach route files
            g = todo.pop()
            if (r := _route_of(g)) is not None:
                if "pages" in g.split("/")[:-1] or APP_ROUTE_FILE_RE.search(g) or g.rsplit("/", 1)[0] in route_dirs:
                    routes.add(r)
                if "pages" in g.split("/")[:-1] or APP_ROUTE_FILE_RE.search(g):
                    continue  # a route file; a colocated app/ module also maps through its importers
            for imp in _importers(index, g):
                if imp not in seen:
                    seen.add(imp)
                    todo.append(imp)
        out[f] = routes
    return out


def e2e_specs(wt, base: str, project_file, budget=False) -> dict:
    """{"mode", "command", "specs", "uncovered", "trigger"} for the diff base...HEAD in wt (lanes/newjob.md Check gate
    step 2). full: a diff file matches `- E2E full globs:` (default E2E_FULL_DEFAULT; `none` = never); scoped: the specs
    whose string literals name a route a changed UI runtime file renders (a file under a views/<name>/ folder: the
    specs naming `view=<name>`, else its route's); none: no spec covers it. An unreadable diff runs the full suite (the
    safe direction). budget (the job form): the command takes `--global-timeout` and leaves out spec files the diff
    adds or changes, which the Check gate runs on their own."""
    if base.startswith("-"):
        raise SystemExit(f"base {base!r} starts with '-'")
    wt = Path(wt)
    try:
        text = Path(project_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise SystemExit(f"cannot read {project_file}")
    cmd = project_value(text, "E2E")
    cmd = None if cmd.lower() in ("", "none") else cmd
    full = _project_list(text, "E2E full globs")
    full = E2E_FULL_DEFAULT if full is None else full
    out = {"mode": "none", "command": None, "specs": [], "uncovered": [], "trigger": None}
    files = _names(wt, f"{base}...HEAD")
    if files is None or (full and (hit := next((f for f in sorted(files) if glob_match(f, full)), None))):
        return {**out, "mode": "full", "command": _e2e_command(cmd, budget=budget) if cmd else None,
                "trigger": hit if files is not None else "diff unreadable"}
    globs = _project_list(text, "UI globs") or []
    ui = sorted(f for f in files if f and not RUNTIME_EXCLUDE_RE.search(f) and glob_match(f, globs))
    if not ui:
        return out
    tdir = _e2e_dir(wt)
    spec_text = {}
    if (wt / tdir).is_dir():
        for p in sorted((wt / tdir).rglob("*")):
            if p.is_file() and "node_modules" not in p.parts and re.search(r"\.(spec|test)\.", p.name):
                spec_text[p.relative_to(wt).as_posix()] = p.read_text(encoding="utf-8", errors="replace")
    specs = set()
    for f, routes in changed_routes(wt, ui).items():
        view = VIEW_DIR_RE.search(f)
        view_re = view and re.compile(rf"\bview={re.escape(view[1])}(?![\w-])")
        hits = {s for s, body in spec_text.items() if view_re and view_re.search(body)}
        hits = hits or {s for s, body in spec_text.items() for r in routes if _route_re(*r).search(body)}
        if not hits:
            out["uncovered"].append(f)
        specs |= hits
    if budget:
        specs -= set(files)  # changed spec files run on their own, unbudgeted (newjob.md "Whatever the `mode`")
    if specs:
        out.update(mode="scoped", specs=sorted(specs),
                   command=_e2e_command(cmd, sorted(specs), budget) if cmd else None)
    return out


def worktree_job(root, job_id) -> dict:
    """The board job, for a command that reads its worktree's diff: SystemExit when it has no worktree or no base."""
    job = find(read_board(root), check_id(job_id))
    if not job.get("worktree") or not job.get("base"):
        raise SystemExit(f"job {job_id} has no {'worktree' if not job.get('worktree') else 'base'} on the board")
    return job


def _e2e_passed_head(root, job_id, job):
    """The earlier round's head.txt commit when round N >= 2 and the latest earlier round-<k>/check.md is `CHECK: PASS`
    with an `E2E:` line that has no `not run` or `skipped`, and that commit is an ancestor of the worktree's HEAD; else None."""
    try:
        n = int(job.get("round") or 0)
    except (TypeError, ValueError):
        return None
    d = Path(root) / "jobs" / job_id
    if n < 2:
        return None
    for k in range(n - 1, 0, -1):
        rd = d / f"round-{k}"
        if (rd / "check.md").is_file():
            break
    else:
        return None
    try:
        lines = (rd / "check.md").read_text(encoding="utf-8", errors="replace").splitlines()
        head = (rd / "head.txt").read_text(encoding="utf-8", errors="replace").strip()
        if not head or head.startswith("-") or not lines or lines[0].strip() != "CHECK: PASS":
            return None
        e2e = [l for l in lines if l.strip().startswith("E2E:")]
        if not e2e or any("not run" in l.lower() or "skipped" in l.lower() for l in e2e):
            return None
        subprocess.run(["git", "-C", str(job["worktree"]), "merge-base", "--is-ancestor", head, "HEAD"],
                       check=True, capture_output=True, timeout=30)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return head


def cmd_e2e_specs(root, job_id) -> dict:
    """e2e_specs for the job's worktree and base with root/project.md, with the job E2E time budget. A later round whose
    latest earlier check passed its E2E in full maps only the files changed since that round's head (full globs still
    give full); an over-budget or not-run E2E, or a head that is not an ancestor of HEAD, maps the whole diff. With the
    delta base, `uncovered` still lists the whole job diff's uncovered UI files."""
    job = worktree_job(root, job_id)
    base = _e2e_passed_head(root, job_id, job) or job["base"]
    out = e2e_specs(job["worktree"], base, Path(root) / "project.md", budget=True)
    if base != job["base"]:  # a UI file an earlier round left uncovered stays uncovered (review step 3 must not skip)
        whole = e2e_specs(job["worktree"], job["base"], Path(root) / "project.md", budget=True)
        out["uncovered"] = sorted(set(out["uncovered"]) | set(whole["uncovered"]))
    return out


DEV_MIGRATE_UNSAFE = re.compile(r"RENAME\s+COLUMN|DROP\s+COLUMN|DROP\s+TABLE|ALTER\s+TABLE\b.*\bRENAME\s+TO\b", re.I)


def dev_migrate_safe(wt, base: str, sql=None) -> dict:
    """{"ok": true}, or {"ok": false, "hits": [{"path","line"}]} for each line of a prisma/migrations/*/migration.sql
    file that base...HEAD adds and that renames or drops a column or table: only Merge's Migrate may do that on the shared
    dev DB (job 2704). DROP DEFAULT and DROP NOT NULL do not match. An unreadable diff is SystemExit, never ok.
    A diff that adds no migration.sql but changes prisma/schema.prisma needs the generated SQL: with `sql` (a file path)
    that file is scanned and its hits carry that path; without it, {"ok": false, "needs_sql": true}."""
    if base.startswith("-"):
        raise SystemExit(f"base {base!r} starts with '-'")
    r = subprocess.run(["git", "-C", str(wt), "diff", "--diff-filter=A", "--name-only", "-z", f"{base}...HEAD", "--",
                        "prisma/migrations"], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"git diff failed in {wt}: {r.stderr.strip()}")
    added = sorted(p for p in r.stdout.split("\0") if re.fullmatch(r"prisma/migrations/[^/]+/migration\.sql", p))
    if not added:
        g = subprocess.run(["git", "-C", str(wt), "diff", "--name-only", f"{base}...HEAD", "--", "prisma/schema.prisma"],
                           capture_output=True, text=True)
        if g.returncode != 0:
            raise SystemExit(f"git diff failed in {wt}: {g.stderr.strip()}")
        if g.stdout.strip():
            if sql is None:
                return {"ok": False, "needs_sql": True}
            try:
                text = Path(sql).read_text()
            except OSError as e:
                raise SystemExit(f"cannot read sql file {sql}: {e}")
            hits = [{"path": str(sql), "line": n} for n, line in enumerate(text.splitlines(), 1)
                    if DEV_MIGRATE_UNSAFE.search(line)]
            return {"ok": False, "hits": hits} if hits else {"ok": True}
    hits = []
    for path in added:
        f = subprocess.run(["git", "-C", str(wt), "show", f"HEAD:{path}"], capture_output=True, text=True)
        if f.returncode != 0:
            raise SystemExit(f"git show {path} failed: {f.stderr.strip()}")
        hits += [{"path": path, "line": n} for n, text in enumerate(f.stdout.splitlines(), 1)
                 if DEV_MIGRATE_UNSAFE.search(text)]
    return {"ok": False, "hits": hits} if hits else {"ok": True}


def cmd_dev_migrate_safe(root, job_id, sql=None) -> dict:
    """dev_migrate_safe for the job's worktree and base on the board."""
    job = worktree_job(root, job_id)
    return dev_migrate_safe(job["worktree"], job["base"], sql)


def related_tests(wt, base: str) -> list:
    """The test files a fast-lane Check gate runs for a `Test:` that is not jest (lanes/newjob.md **Fast lane Test**),
    sorted: each test_*.py or *_test.py file the diff base...HEAD adds or changes that still exists, plus every
    test_<stem>*.py under wt/tests/ (any depth) for each other .py file the diff touches, a deleted one included; a
    stem's `-` also matches `_` (edit-check.py: test_edit_check.py, as a test module name holds no `-`),
    plus every test_*.py under wt/tests/ whose text holds `"<file name>").read_text` for a changed non-test .py file (a
    source guard reading it by bare name, like `(SKILL / "serve.py").read_text()`; job 2258). A changed non-test .html
    file gets the same test_<stem>*.py rule, so dashboard.html adds every tests/test_dashboard*.py (job 2279).
    [] when nothing matches or the diff can't be read: the gate then runs the full Test."""
    if base.startswith("-"):
        raise SystemExit(f"base {base!r} starts with '-'")
    wt = Path(wt)
    out, stems, reads = set(), set(), set()
    for f in _names(wt, f"{base}...HEAD") or ():
        if not f.endswith((".py", ".html")):
            continue
        if is_test_path(Path(f).name):
            if f.endswith(".py") and (wt / f).is_file():
                out.add(f)
        else:
            stems.update({Path(f).stem, Path(f).stem.replace("-", "_")})
            if f.endswith(".py"):
                reads.add(f'"{Path(f).name}").read_text')
    if stems and (wt / "tests").is_dir():
        for p in (wt / "tests").rglob("test_*.py"):
            try:
                text = p.read_text(errors="replace") if reads else ""
            except OSError:
                text = ""
            if any(p.name.startswith(f"test_{s}") for s in stems) or any(r in text for r in reads):
                out.add(p.relative_to(wt).as_posix())
    return sorted(out)


def cmd_related_tests(root, job_id) -> list:
    """related_tests for the job's worktree and base."""
    job = worktree_job(root, job_id)
    return related_tests(job["worktree"], job["base"])


def guard_tests(wt) -> list:
    """Each tracked test file (`git ls-files`, `is_test_path`, still on disk) in wt whose text holds `.baseline.json`
    or names the E2E folder as a quoted path piece (`'e2e'`), sorted: a guard over a baseline file or over the specs
    a fast-lane E2E reviewer adds after Check (jobs 1770, 1775), run by the jest fast-lane Test whatever the diff
    holds. [] when none."""
    wt = Path(wt)
    try:
        tracked = _git(wt, "-c", "core.quotePath=false", "ls-files", "--").decode().splitlines()
    except (ValueError, OSError, UnicodeDecodeError, subprocess.SubprocessError):
        return []
    out = []
    for f in tracked:
        if not is_test_path(f) or not (wt / f).is_file():
            continue
        try:
            text = (wt / f).read_text(errors="replace")
            if ".baseline.json" in text or "'e2e'" in text:
                out.append(f)
        except OSError:
            continue
    return sorted(out)


def cmd_guard_tests(root, job_id) -> list:
    """guard_tests for the job's worktree plus simple_tests for its base, sorted and deduped, so the jest fast-lane
    Test also runs a test that reads a changed file by path (jobs 3283 and 3304 left one red on main)."""
    job = worktree_job(root, job_id)
    return sorted(set(guard_tests(job["worktree"])) | set(simple_tests(job["worktree"], job["base"])))


def simple_tests(wt, base: str) -> list:
    """The test files a simple Check (lanes/simple.md step 3) runs, sorted: every tracked test file (`is_test_path`, any
    language, colocated ones included) that contains the basename of a file the diff base...HEAD changes (the step's
    `grep -l <basename>`, fixed string), each changed test file that still exists, and tests/test_dashboard_parses.py
    whenever the diff touches dashboard.html (job 2073: 3 of the 40 files naming it ran, and a page script syntax error
    merged), each tracked test file that imports a changed .ts, .tsx, .js, .jsx or .mjs file without its extension
    (its text holds `/<stem>` then a quote mark, the folder name for an index file; jobs 2788 and 2789: job 2785
    changed Account-OrderDetails.tsx and left a test importing `./Account-OrderDetails` red on main), then one hop
    more: each tracked .py test file that imports (`from <stem> import` or `import <stem>`) a
    test module already listed (job 2089 left test_dashboard_ai_dirty, which imports DASHBOARD from
    test_dashboard_ai_focus, red on main). [] for a diff of only .md files or one that can't be read."""
    if base.startswith("-"):
        raise SystemExit(f"base {base!r} starts with '-'")
    wt = Path(wt)
    names = _names(wt, f"{base}...HEAD")
    if not names or all(f.endswith(".md") for f in names):
        return []
    needles = {Path(f).name for f in names}
    out = {f for f in names if is_test_path(f) and (wt / f).is_file()}
    if "dashboard.html" in needles and (wt / PARSES_TEST).is_file():
        out.add(PARSES_TEST)
    try:
        tracked = _git(wt, "-c", "core.quotePath=false", "ls-files", "--").decode().splitlines()
    except (ValueError, OSError, UnicodeDecodeError, subprocess.SubprocessError):
        tracked = []
    js_stems = {Path(f).parent.name if Path(f).stem == "index" else Path(f).stem for f in names
                if Path(f).suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs")} - {""}
    js_pat = re.compile("/(?:%s)['\"`]" % "|".join(map(re.escape, sorted(js_stems)))) if js_stems else None
    for f in tracked:
        if f in out or not is_test_path(f) or not (wt / f).is_file():
            continue
        text = (wt / f).read_text(encoding="utf-8", errors="replace")
        if any(n in text for n in needles) or (js_pat and js_pat.search(text)):
            out.add(f)
    stems = {Path(f).stem for f in out if f.endswith(".py")}
    if stems:
        pat = re.compile(r"^\s*(?:from|import)\s+(?:%s)\b" % "|".join(map(re.escape, sorted(stems))), re.M)
        for f in tracked:
            if f not in out and f.endswith(".py") and is_test_path(f) and (wt / f).is_file() \
                    and pat.search((wt / f).read_text(encoding="utf-8", errors="replace")):
                out.add(f)
    return sorted(out)


PARSES_TEST = "tests/test_dashboard_parses.py"


def cmd_simple_tests(root, job_id) -> list:
    """simple_tests for the job's worktree and base."""
    job = worktree_job(root, job_id)
    return simple_tests(job["worktree"], job["base"])


PW_TIMEOUT_RE = re.compile(r"Timed out waiting \d+(?:\.\d+)?s for the")
PW_SUMMARY_RE = re.compile(r"^\s*(\d+) (passed|failed|flaky|interrupted|did not run)\b", re.M)
PW_TEST_RE = re.compile(r"›\s*(\S+?):\d+:\d+\s*›.*\((\d+(?:\.\d+)?)(ms|s|m)\)\s*$", re.M)


def e2e_budget(text: str) -> dict:
    """{"over_budget", "passed", "failed", "not_run", "slowest", "line"} from a Playwright run's output: over_budget when
    the --global-timeout fired; passed (incl. flaky), failed and not_run (did not run + interrupted) from the summary
    lines; slowest = up to 5 [spec file, seconds] by the list reporter's per-test durations (lanes/newjob.md Check gate)."""
    counts = {}
    for n, kind in PW_SUMMARY_RE.findall(text):
        counts[kind] = int(n)  # the last summary wins
    totals = {}
    for spec, n, unit in PW_TEST_RE.findall(text):
        totals[spec] = totals.get(spec, 0) + float(n) * {"ms": 0.001, "s": 1, "m": 60}[unit]
    passed = counts.get("passed", 0) + counts.get("flaky", 0)
    not_run = counts.get("did not run", 0) + counts.get("interrupted", 0)
    slowest = [[f, round(t, 1)] for f, t in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
    return {"over_budget": bool(PW_TIMEOUT_RE.search(text)), "passed": passed, "failed": counts.get("failed", 0),
            "not_run": not_run, "slowest": slowest, "line": f"E2E: over budget, {passed} passed, {not_run} not run"}


def cmd_e2e_stopped(root, job_id, since=None) -> dict:
    """{"stopped", "count", "reason", "line"} from jobs/<id>/e2e-stopped.json (serve.py e2e_runaway_tick's marker).
    Missing, unreadable or malformed: {"stopped": False, "count": 0, "reason": None, "line": None}. `line` is the
    check.md line: `E2E stopped: <reason>` for count 1, `E2E: not run, stopped: <reason> twice` for 2 or more.
    With `since` (epoch seconds), a marker whose `at` is older, or has no numeric `at`, is a stale stop: not stopped."""
    job_id = check_id(job_id)
    out = {"stopped": False, "count": 0, "reason": None, "line": None}
    try:
        rec = json.loads((Path(root) / "jobs" / job_id / "e2e-stopped.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(rec, dict) or not is_num(rec.get("count")) or rec["count"] < 1 or rec.get("reason") not in ("memory", "disk"):
        return out
    if since is not None and not (is_num(rec.get("at")) and rec["at"] >= since):
        return out
    count = int(rec["count"])
    out.update(stopped=True, count=count, reason=rec["reason"],
               line=f"E2E stopped: {rec['reason']}" if count == 1 else f"E2E: not run, stopped: {rec['reason']} twice")
    return out


def e2e_slow_in_flight(root) -> bool:
    """True while a board job whose stage is not done or aborted has a feature.md starting with E2E_SLOW_ITEM: the
    item is already claimed, so a second one would redo its edit (job 1626). unless_open sees only open backlog lines."""
    for job in read_board(root).get("jobs") or []:
        if not isinstance(job, dict) or job.get("stage") in ("done", "aborted"):
            continue
        try:
            head = (Path(root) / "jobs" / check_id(str(job.get("id"))) / "feature.md").read_text(errors="replace")
        except (OSError, SystemExit):
            continue
        if head.lstrip().startswith(E2E_SLOW_ITEM):
            return True
    return False


def cmd_e2e_budget(root, job_id, log) -> dict:
    """e2e_budget of the log file plus "backlog": when over budget with no failed test, the one E2E_SLOW_ITEM backlog
    item this run filed (None when one is already open or in flight as a job, or nothing is filed). On a worker (on_worker) the item is
    written as a "Backlog: add" file in jobs/<id>/followups/ (worker_add) instead, and backlog.md is left alone."""
    job_id = check_id(job_id)
    try:
        text = Path(log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise SystemExit(f"cannot read {log}")
    out = {**e2e_budget(text), "backlog": None}
    if out["over_budget"] and not out["failed"] and not e2e_slow_in_flight(root):
        times = ", ".join(f"{f} {s:g}s" for f, s in out["slowest"]) or "no per-test times in the log"
        item = f"{E2E_SLOW_ITEM}: {times} (job {job_id} E2E ran past the {E2E_BUDGET_MS // 60000} min budget)"
        if on_worker():  # a worker's backlog.md never comes home: the job's followups do (job 1504)
            out["backlog"] = next(iter(worker_add(root, job_id, [item])), None)
        else:
            out["backlog"] = next(iter(cmd_backlog_add(root, [item], unless_open=E2E_SLOW_ITEM)), None)
    return out


def _page_routes(wt) -> set[str]:
    """The routes (_route_of) of wt's tracked app/ page.* files."""
    try:
        tracked = _git(Path(wt), "ls-files").decode(errors="replace").splitlines()
    except (ValueError, OSError, subprocess.SubprocessError):
        return set()
    return {_route_of(f)[0] for f in tracked if "app" in f.split("/")[:-1] and f.rsplit("/", 1)[-1].split(".")[0] ==
            "page" and SOURCE_RE.search(f) and "node_modules/" not in f}


def concrete_routes(route, prefix, pages) -> set[str]:
    """The page routes a (route, prefix) pair covers: for a prefix (a layout), every route in pages at or below it;
    else, or when no page lies there, the route itself."""
    if not prefix:
        return {route}
    return {r for r in pages if r == route or r.startswith(route.rstrip("/") + "/")} or {route}


RENDER_CAP = 8  # pages per shared review render (lanes/review.md step 2); the rest fall back to the reviewers
RENDER_PATH_LINE_RE = re.compile(r"^\s*(?:-\s+)?render path:(.*)$", re.I | re.M)
RENDER_URL_RE = re.compile(r"`([^`]+)`|(/[^\s,`<]*(?:<[^>]*>[^\s,`<]*)*)")


def spec_render_paths(spec_file) -> list:
    """The app URLs the spec's `Render path:` lines name (case-insensitive, optional leading `- `; backticks or
    commas between URLs), in order and deduped; [] when spec_file is None or unreadable (job 1247)."""
    if not spec_file:
        return []
    try:
        text = Path(spec_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    urls = []
    for line in RENDER_PATH_LINE_RE.findall(text):
        for quoted, bare in RENDER_URL_RE.findall(line):
            url = (quoted or bare).strip()
            if url.startswith("/") and url not in urls:
                urls.append(url)
    return urls


def project_render_urls(text) -> dict:
    """{route: URL} from project.md's `- Render urls: /order/[id]=/order/14, /quoteBuilder=/quoteBuilder?orderId=14 (note)`
    line: entries split on commas or spaces, a trailing `(...)` note ignored; {} when there is no such line."""
    for line in text.splitlines():
        if m := re.match(r"^\s*-\s*Render urls:(.*)$", line, re.I):
            body = re.sub(r"\([^)]*\)\s*$", "", m[1])
            pairs = (e.strip("`").partition("=") for e in re.split(r"[,\s]+", body) if e.strip("`"))
            return {r: u for r, eq, u in pairs if eq and r.startswith("/") and u.startswith("/")}
    return {}


def render_paths(wt, base: str, project_file, spec_file=None) -> dict:
    """{"paths", "skipped"} for the diff base...HEAD in wt (lanes/review.md step 2 Shared render): the routes the
    changed UI runtime files render, each shown as its project.md `Render urls:` URL when mapped (a dynamic ([param])
    route with no mapping is skipped), then each spec_file `Render path:` URL not already listed (a URL holding `<`,
    `>` or `[` goes to skipped as needing a real id). When more than RENDER_CAP remain they are taken round robin over
    the changed files (each file's first route, then each file's second, ...) and shown sorted; the rest go to skipped.
    A UI runtime file that maps to no renderable route and no spec URL gives ["/"]; no UI runtime file (or an
    unreadable diff) gives empty lists."""
    if base.startswith("-"):
        raise SystemExit(f"base {base!r} starts with '-'")
    try:
        text = Path(project_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise SystemExit(f"cannot read {project_file}")
    globs = _project_list(text, "UI globs") or []
    files = _names(Path(wt), f"{base}...HEAD") or set()
    ui = sorted(f for f in files if f and not RUNTIME_EXCLUDE_RE.search(f) and glob_match(f, globs))
    if not ui:
        return {"paths": [], "skipped": []}
    pages, urls = _page_routes(wt), project_render_urls(text)
    per_file = [sorted({c for r in pairs for c in concrete_routes(*r, pages)}) for pairs in changed_routes(wt, ui).values()]
    skipped = [f"{r}: dynamic route" for r in sorted({c for rs in per_file for c in rs}) if "[" in r and r not in urls]
    pool = []  # round robin over the files: every file's first page before any file's second
    for i in range(max((len(rs) for rs in per_file), default=0)):
        for rs in per_file:
            if i < len(rs) and (url := urls.get(rs[i], rs[i])) not in pool and "[" not in url:
                pool.append(url)
    kept, rest = sorted(pool[:RENDER_CAP]), sorted(pool[RENDER_CAP:])
    for url in spec_render_paths(spec_file):
        if any(c in url for c in "<>["):
            skipped.append(f"{url}: needs a real id")
        elif url not in pool:
            pool.append(url)
            (kept if len(kept) < RENDER_CAP else rest).append(url)
    skipped += [f"{r}: over the {RENDER_CAP}-page cap" for r in rest]
    return {"paths": kept or ["/"], "skipped": skipped}


def cmd_render_paths(root, job_id) -> dict:
    """render_paths for the job's worktree and base with root/project.md and the job's spec.md."""
    job = worktree_job(root, job_id)
    return render_paths(job["worktree"], job["base"], Path(root) / "project.md",
                        Path(root) / "jobs" / job["id"] / "spec.md")


# --- ui-sweep: serve.py ui_sweep_tick's later visual re-check of the screens merged on main (lanes/uisweep.md).
PR_SUBJECT_RE = re.compile(r"\(#(\d+)\)\s*$")


def ui_sweep_screens(text) -> list[tuple[str, str]]:
    """decision.md's `## UI sweep` bullets as [(screen, why)]; `- <screen>` alone gives why "". [] when the section is
    missing, empty or only `- none`. A `- ` line indented deeper than the bullet above it is a note on that screen:
    its text joins that bullet's why with a space, never a screen of its own."""
    out, indent = [], 0
    for line in (md_section(text, "UI sweep") or "").splitlines():
        if not (m := re.match(r"^(\s*)-\s+(.+?)\s*$", line)) or m[2].lower() == "none":
            continue
        if out and len(m[1]) > indent:
            screen, why = out[-1]
            out[-1] = (screen, f"{why} {m[2]}".strip())
            continue
        indent = len(m[1])
        screen, _, why = m[2].partition(" — ")
        out.append((screen.strip(), why.strip()))
    return out


def ui_sweep_targets(repo, root, since: str, head: str) -> dict:
    """{"since", "head", "targets": [{"path", "jobs", "marked", "why"}]} for the commits since..head in repo. A commit
    whose subject ends `(#n)` is labelled with the board job whose pr ends `/pull/n` (else `commit <sha7>`); its UI-glob
    runtime files map to routes through changed_routes (none: `/`), and that job's decision.md `## UI sweep` screens come
    first as marked. Each path appears once, with every label that touched it."""
    for ref in (since, head):
        if not ref or ref.startswith("-"):
            raise SystemExit(f"ref {ref!r} is empty or starts with '-'")
    repo, root = Path(repo), Path(root)
    globs = ui_globs(root) or []
    try:
        by_pr = {m[1]: j["id"] for j in read_board(root)["jobs"]
                 if (m := re.search(r"/pull/(\d+)$", str(j.get("pr") or "")))}
    except (OSError, ValueError, KeyError):
        by_pr = {}
    commits = _git(repo, "rev-list", "--reverse", f"{since}..{head}", "--").decode().split()
    marked, changed = {}, []  # changed: (label, ui files) per commit
    for sha in commits:
        subject = _git(repo, "log", "-1", "--format=%s", sha, "--").decode(errors="replace").strip()
        job = by_pr.get(m[1]) if (m := PR_SUBJECT_RE.search(subject)) else None
        label = job or f"commit {sha[:7]}"
        if job:
            try:
                screens = ui_sweep_screens((root / "jobs" / job / "decision.md").read_text(errors="replace"))
            except OSError:
                screens = []
            for screen, why in screens:
                t = marked.setdefault(screen, {"path": screen, "jobs": [], "marked": True, "why": why})
                t["jobs"] += [label] if label not in t["jobs"] else []
        files = _git(repo, "-c", "core.quotePath=false", "diff-tree", "--no-commit-id", "--name-only", "-r", sha,
                     "--").decode(errors="replace").splitlines()
        ui = [f for f in files if f and not RUNTIME_EXCLUDE_RE.search(f) and glob_match(f, globs)]
        if ui:
            changed.append((label, ui))
    routes = changed_routes(repo, sorted({f for _, ui in changed for f in ui})) if changed else {}
    pages = _page_routes(repo) if changed else set()
    plain = {}
    for label, ui in changed:
        for f in ui:
            for path in sorted({c for r in routes.get(f) or () for c in concrete_routes(*r, pages)}) or ["/"]:
                t = marked.get(path) or plain.setdefault(path, {"path": path, "jobs": [], "marked": False, "files": []})
                t["jobs"] += [label] if label not in t["jobs"] else []
                if not t["marked"] and f not in t["files"]:
                    t["files"].append(f)
    targets = list(marked.values()) + [
        {"path": t["path"], "jobs": t["jobs"], "marked": False, "why": "changed " + ", ".join(t["files"])}
        for t in sorted(plain.values(), key=lambda t: t["path"])]
    try:  # screens the last sweep could only time out on under machine load (cmd_ui_sweep_record) get another look
        retry = json.loads((root / "ui-sweep.json").read_text()).get("retry") or []
    except (OSError, ValueError, AttributeError):
        retry = []
    have = {t["path"] for t in targets}
    targets += [{"path": p, "jobs": [], "marked": False, "why": "timed out under load in the last sweep"}
                for p in dict.fromkeys(retry) if isinstance(p, str) and p and p not in have]
    return {"since": since, "head": head, "targets": targets}


SWEEP_BLOCKING_RE = re.compile(r"^- \[blocking\] (.+?) — (.+) — (.+?)\s*$")
SWEEP_UNRENDERED_RE = re.compile(r"^- Unrendered: (.+?)(?: — (.*?))?\s*$")
SWEEP_LOAD_RE = re.compile(r"(?=.*\btime[sd]?[ -]?outs?\b)(?=.*\bload(?:ed)?\b)", re.I)  # "timed out under load"


def _load_timeout(reason) -> bool:
    """True when an `- Unrendered:` reason says the page only timed out because the machine was loaded."""
    return bool(SWEEP_LOAD_RE.search(reason or ""))


SWEEP_OK_RE = re.compile(r"^- ok (.+)")  # the rest is the path plus any note; cmd_ui_sweep_record matches known paths


def _ui_sweep_live(root, d):
    """The ui-sweep.json record when its dir is d, else SystemExit (a stale session)."""
    try:
        rec = json.loads((Path(root) / "ui-sweep.json").read_text())
    except (OSError, ValueError):
        rec = None
    if not isinstance(rec, dict) or not rec.get("dir") or Path(rec["dir"]).resolve() != d.resolve():
        raise SystemExit(f"{d} is not the current UI sweep (ui-sweep.json dir {(rec or {}).get('dir')!r})")
    return rec


def cmd_ui_sweep_record(root, review_file) -> dict:
    """File the sweep review's findings (lanes/uisweep.md): each `- [blocking] <path> — <finding> — <png>` and each
    target that is `- Unrendered:` or not named becomes a p4 Trevor backlog item (an open one is never added twice; an
    unrendered line whose reason says it timed out under load files nothing and its path goes to ui-sweep.json `retry`,
    which ui_sweep_targets adds to the next sweep), then ui-sweep.json gets result fail (anything filed) or pass and the count. A missing review.md or targets.json, or a
    folder that is not the record's dir, changes nothing."""
    review = Path(review_file)
    d = review.parent
    _ui_sweep_live(root, d)
    try:
        text = review.read_text(errors="replace")
        targets = json.loads((d / "targets.json").read_text())
    except (OSError, ValueError) as e:
        raise SystemExit(f"cannot read the sweep review or targets: {e}")
    def named_jobs(ids):  # at most 5 ids, so a page touched by 40 merged jobs never fills ITEM_MAX before its reason
        ids = list(ids or [])
        return ", ".join(ids[:5]) + (f" +{len(ids) - 5} more" if len(ids) > 5 else "") or "?"
    jobs = {t["path"]: named_jobs(t.get("jobs")) for t in targets.get("targets") or []}
    named, items, retry = set(), [], []  # items: (text, unless_open); retry: paths that only timed out under load
    by_len = sorted(jobs, key=len, reverse=True)  # a path may hold spaces, "/admin (Orders)": longest known path wins
    known = lambda s: next((p for p in by_len if s == p or s.startswith(p + " ") or s.startswith(p + " —")), s)
    for line in text.splitlines():
        if m := SWEEP_BLOCKING_RE.match(line):
            named.add(known(m[1]))
            key = f"UI sweep: {m[1]}: {m[2]}"
            items.append((f"{key} (merged job {jobs.get(m[1], '?')}; screenshot {m[3]})", key))
        elif m := SWEEP_UNRENDERED_RE.match(line):
            named.add(known(m[1]))
            if _load_timeout(m[2]):  # not a finding: ui_sweep_targets adds the page to the next sweep
                retry.append(known(m[1]))
                continue
            items.append((f"UI sweep could not render {m[1]} (merged job {jobs.get(m[1], '?')}): "
                          f"{m[2] or 'no reason given'}", f"UI sweep could not render {m[1]} ("))
        elif m := SWEEP_OK_RE.match(line):
            named.add(known(m[1]))
    items += [(f"UI sweep could not render {p} (merged job {ids}): not in the sweep review",
               f"UI sweep could not render {p} (") for p, ids in jobs.items() if p not in named]
    for item, key in items:
        if len(item) > ITEM_MAX:  # never cut silently: say where the rest is
            item = item[:ITEM_MAX - 40] + " … (cut; full line in review.md)"
        cmd_backlog_add(root, [item], priority=4, by="t", unless_open=key)
    rec = _ui_sweep_live(root, d)  # re-read: a newer sweep may have started meanwhile
    out = {"at": time.time(), "head": targets.get("head") or rec.get("head"), "since": targets.get("since") or rec.get("since"),
           "result": "fail" if items else "pass", "findings": len(items), "dir": rec["dir"]}
    if retry:
        out["retry"] = list(dict.fromkeys(retry))
    _write_json(Path(root) / "ui-sweep.json", out, indent=1)
    log_process("UI sweep", out["result"], repo=str(Path(root).parent), findings=out["findings"], dir=out["dir"])
    return out


def _strip_js_comments(text) -> str:
    """`text` with `//` and `/* */` comments removed; quoted strings (', " and `) are kept whole, so `'http://x'` stays."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif c == "/" and not text.startswith(("//", "/*"), i) and ("".join(out).rstrip()[-1:] or ":") in ":,([=!":
            j, cls = i + 1, False  # a regex literal: copy it through its unescaped closing slash, so `\/\/` is no comment
            while j < n and text[j] != "\n" and (cls or text[j] != "/"):  # a `/` inside a `[...]` class does not close it
                cls = text[j] == "[" or (cls and text[j] != "]")
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _pw_test_dirs(text):
    """The `testDir` literals of a Playwright config after comment removal; None when one is not a single plain string
    literal followed by `,`, `}` or the end of the line (`'a' + 'b'`, `a + 'b'`)."""
    text = _strip_js_comments(text)
    dirs = []
    for m in re.finditer(r"\btestDir\s*:", text):
        v = re.match(r"""\s*(['"`])([^'"`\n]+)\1[ \t]*(?=[,}\n]|$)""", text[m.end():])
        if not v:
            return None
        dirs.append(v[2])
    return dirs


def _tests_only_since(wt, head) -> bool:
    """True when every file changed between `head` and the worktree's HEAD is a unit test file (is_test_path) that cannot
    be an E2E spec: no `e2e` folder in its path, and outside each playwright.config.*'s testDir. A config naming no
    testDir (or one built in code) covers its own folder, as Playwright does, so one at the repo root runs everything.
    A config with `projects` and a testDir runs everything: which project inherits which testDir is not readable."""
    wt = Path(wt)
    files = _git(wt, "diff", "--no-renames", "--name-only", "--end-of-options", head, "HEAD").decode().splitlines()
    cfgs = {*_git(wt, "ls-files", "--", ":(glob)**/playwright.config.*").decode().splitlines(),
            *(p.name for p in wt.glob("playwright.config.*"))}
    dirs = []
    for cfg in cfgs:
        text = (wt / cfg).read_text(encoding="utf-8", errors="replace")
        test_dirs = _pw_test_dirs(text)
        if test_dirs is None:
            return False
        test_dirs = [t.strip() for t in test_dirs]
        text = _strip_js_comments(text)
        if test_dirs and re.search(r"\bprojects\b", text):
            return False
        for t in test_dirs or ["."]:
            dirs.append(os.path.normpath(os.path.join(os.path.dirname(cfg), "." if "$" in t else t)))
    if any(d == "." or d.startswith(("..", "/")) for d in dirs):
        return False
    return bool(files) and all(is_test_path(f) and "e2e" not in f.split("/")[:-1]
                               and not any(f.startswith(d + "/") for d in dirs) for f in files)


def _check_sections(lines):
    """The lines of check.md's Build and E2E sections: a first line `Build: exit 0` or `## E2E (exit 0)`, plus the fenced
    block that follows it. [] unless both have a result line (`E2E specs:` and `Build criteria:` are none)."""
    out, found, keep, fence = [], set(), False, False
    for l in lines:
        if not fence and l.strip() and not l.startswith("```"):
            m = re.match(r"(?:#+ +)?(Build|E2E)\b(?! specs:| criteria)", l, re.I)
            if m:
                found.add(m[1].lower())
            keep = bool(m) or l.startswith("E2E specs:")
        if l.startswith("```"):
            fence = not fence
        if keep:
            out.append(l)
    return out if found == {"build", "e2e"} else []


def cmd_check_reuse(root, job_id) -> dict:
    """{"reused": n-1} after writing round-n/check.md from round-(n-1)'s when that round passed at the worktree's current
    HEAD (round-(n-1)/head.txt); else {"reused": None} and nothing written (Check gate step 1). When HEAD moved but every
    changed file is a unit test file (_tests_only_since), it also writes round-n/check-reused.md (the note line
    `Check: reused Build and E2E from round <n-1>, tests-only change` plus round-(n-1)'s Build and E2E sections) and
    returns {"reused": None, "partial": n-1}: the gate re-runs only Test, Typecheck and Lint and appends that file."""
    job = find(read_board(root), check_id(job_id))
    try:
        n = int(job.get("round") or 0)
    except (TypeError, ValueError):
        n = 0
    d = Path(root) / "jobs" / job_id
    prev = d / f"round-{n - 1}"
    if n < 2 or not job.get("worktree"):
        return {"reused": None}
    try:
        head = (prev / "head.txt").read_text(encoding="utf-8").strip()
        lines = (prev / "check.md").read_text(encoding="utf-8").splitlines()
        now = _git(job["worktree"], "rev-parse", "HEAD").decode().strip()
    except (ValueError, OSError, subprocess.SubprocessError):
        return {"reused": None}
    if not head or not lines or lines[0].strip() != "CHECK: PASS":
        return {"reused": None}
    if head != now:
        try:
            if not _tests_only_since(job["worktree"], head):
                return {"reused": None}
        except (ValueError, OSError, subprocess.SubprocessError):
            return {"reused": None}
        sections = _check_sections([l for l in lines[1:] if not l.startswith("Check: reused")])
        if not sections:
            return {"reused": None}
        (d / f"round-{n}").mkdir(parents=True, exist_ok=True)
        (d / f"round-{n}" / "check-reused.md").write_text(
            "\n".join([f"Check: reused Build and E2E from round {n - 1}, tests-only change", *sections]) + "\n",
            encoding="utf-8")
        return {"reused": None, "partial": n - 1}
    body = [l for l in lines[1:] if not l.startswith("Check: reused")]
    (d / f"round-{n}").mkdir(parents=True, exist_ok=True)
    (d / f"round-{n}" / "check.md").write_text(
        "\n".join(["CHECK: PASS", f"Check: reused from round {n - 1}, HEAD unchanged", *body]) + "\n", encoding="utf-8")
    return {"reused": n - 1}


def _visual_skip(root, job_id, rd) -> bool:
    """True when rd/visual-diff.md's first line is exactly `VISUAL: same` and spec.md says `UI surface: no` and
    `Complex: no` (the Check gate's Visual diff found nothing on screen changed and none was asked for)."""
    try:
        first = (rd / "visual-diff.md").read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        spec = (Path(root) / "jobs" / job_id / "spec.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    fields = [re.search(rf"^\s*{f}:(.*)$", spec, re.M) for f in ("UI surface", "Complex")]
    return first == ["VISUAL: same"] and all(m and m.group(1).strip().lower() == "no" for m in fields)


def _apply_visual_skip(root, job_id, rd, spawn, keep=()):
    """spawn minus each spawned ui/ux role not in `keep`, after writing its VISUAL_SKIP file, when _visual_skip holds;
    else spawn unchanged."""
    if not _visual_skip(root, job_id, rd):
        return spawn
    for r in ("ui", "ux"):
        if r in spawn and r not in keep:
            (rd / f"review-{r}.md").write_text(VISUAL_SKIP, encoding="utf-8")
    return [r for r in spawn if r not in ("ui", "ux") or r in keep]


def _output_hit(root, files) -> bool:
    """True when some non-empty file in `files` is a runtime file (not RUNTIME_EXCLUDE_RE) matching project.md Output globs."""
    out_globs = output_globs(root)
    return bool(out_globs) and any(
        not RUNTIME_EXCLUDE_RE.search(f) and glob_match(f, out_globs, server_ok=True) for f in files if f)


def cmd_review_plan(root: Path, job_id: str, incremental: bool = False, behind_main: bool = False) -> dict:
    """{"spawn": reviewers to spawn in REVIEWERS order, "since": SINCE sha or None}. Writes the round's carried-forward
    (incremental) or UI/UX (no UI file, or project.md `- Has UI: no`) and security skip files (full); never writes
    board.json. behind_main (the Merge step's `Auto-rework: behind main` round, also inferred from rework.md plus an APPROVE
    round-(N-1)/decision.md) implies incremental and also spawns
    `code` unless _code_pass_holds, plus each of security/ui/ux whose file the merge changed inside the job's own diff."""
    job = live(read_board(root), check_id(job_id))
    wt, base = job.get("worktree"), job.get("base")
    if not wt or not base:
        raise SystemExit(f"job {job_id} has no {'worktree' if not wt else 'base'} on the board")
    try:
        n = int(job.get("round") or 0)
    except (TypeError, ValueError):
        n = 0
    if n < 1:
        raise SystemExit(f"job {job_id} has no round on the board")
    rd = Path(root) / "jobs" / job_id / f"round-{n}"
    if not behind_main and n >= 2:  # a stall resume at Review may not pass --behind-main: read the merge's marker
        try:
            marked = any(l.startswith("Auto-rework: behind main") for l in
                         (Path(root) / "jobs" / job_id / "rework.md").read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            marked = False
        behind_main = marked and first_word(rd.parent / f"round-{n - 1}" / "decision.md", ("APPROVE",)) == "APPROVE"
    incremental = incremental or behind_main
    try:  # a round whose check was reused on unchanged HEAD is incremental even without the flag
        incremental = incremental or "Check: reused from round" in (rd / "check.md").read_text(encoding="utf-8")
    except OSError:
        pass
    inc = _incremental_since(rd.parent / f"round-{n - 1}", wt, base, behind_main) if incremental and n >= 2 \
        and not base.startswith("-") else None
    if inc:
        since, verdicts, carry_code = inc
        rework = _rework_roles(rd.parent / f"round-{n - 1}")
        extra = rework | _unrendered_roles(root, rd.parent, n, wt, base)
        new, mine = _names(wt, since, "HEAD"), _names(wt, f"{base}...HEAD")
        out_inc = new is not None and mine is not None and _output_hit(root, new & mine)
        if out_inc:
            extra = extra | {"ux"}  # a fix to print output code gets a fresh UX look
        if behind_main:
            if not carry_code:
                extra = extra | {"code"}
            both = (new & mine) if new is not None and mine is not None else set()
            if any(rx.search(f) for f in both for rx in SECURITY_RES):
                extra = extra | {"security"}
            globs = ui_globs(root) or []
            if any(f and not RUNTIME_EXCLUDE_RE.search(f) and glob_match(f, globs) for f in both):
                extra = extra | {"ui", "ux"}
        spawn = [r for r in REVIEWERS if verdicts[r] == "CHANGES" or r in extra]
        rd.mkdir(parents=True, exist_ok=True)
        for r in REVIEWERS:
            if r not in spawn:
                (rd / f"review-{r}.md").write_text(CARRIED.format(n - 1), encoding="utf-8")
        spawn = _apply_visual_skip(root, job_id, rd, spawn, keep=rework | {r for r in REVIEWERS if verdicts[r] == "CHANGES"} | ({"ux"} if out_inc else set()))
        _drop_stale(rd, spawn)
        return {"spawn": spawn, "since": since}
    spawn = list(REVIEWERS)
    out_hit = False
    files = None if base.startswith("-") else _names(wt, f"{base}...HEAD")
    if files is not None:
        skips = {}
        globs = ui_globs(root)
        ui_files = [f for f in sorted(files) if f and not RUNTIME_EXCLUDE_RE.search(f) and not f.endswith(".baseline.json") and glob_match(f, globs or [])]
        if (globs and not ui_files) or project_has_no_ui(root):
            skips.update(ui=UI_SKIP, ux=UI_SKIP)
        elif globs and _no_markup_change(wt, base, ui_files):
            skips.update(ui=NOMARKUP_SKIP, ux=NOMARKUP_SKIP)
        out_hit = _output_hit(root, files)
        if out_hit:
            skips.pop("ux", None)  # print output code gets a UX look even outside UI globs
        if not any(rx.search(f) for f in files for rx in SECURITY_RES):
            skips["security"] = SECURITY_SKIP
        if skips:
            rd.mkdir(parents=True, exist_ok=True)
        for r, text in skips.items():
            (rd / f"review-{r}.md").write_text(text, encoding="utf-8")
        spawn = [r for r in REVIEWERS if r not in skips]
    if rd.is_dir():  # no round folder means no visual-diff.md
        spawn = _apply_visual_skip(root, job_id, rd, spawn, keep={"ux"} if out_hit else ())
    _drop_stale(rd, spawn)
    return {"spawn": spawn, "since": None}


def _route_diff(job):
    """(numstat rows [(added, deleted, path)], changed paths) of base...HEAD in the job's worktree; None when unreadable.
    added/deleted are None for a binary file."""
    wt, base = job.get("worktree"), job.get("base")
    if not wt or not base or base.startswith("-"):
        return None
    try:
        rows = []
        for line in _git(wt, "diff", "--numstat", f"{base}...HEAD", "--").decode().splitlines():
            a, d, path = line.split("\t", 2)
            rows.append((None, None, path) if a == "-" or d == "-" else (int(a), int(d), path))
    except (ValueError, OSError, subprocess.SubprocessError):  # UnicodeDecodeError is a ValueError
        return None
    names = _names(wt, f"{base}...HEAD")
    return None if names is None else (rows, sorted(n for n in names if n))


def _promote_trigger(rows, names, moved=0):
    """The first Fast lane promotion trigger the diff hits after CHECK: PASS, else None. `moved` added lines (code git
    marks as moved, cmd_move_ratio) do not count toward the size limit."""
    if binary := next((p for a, _, p in rows if a is None), None):
        return f"binary file {binary}"
    if (lines := sum(a for a, _, _ in rows) - moved) > FAST_MAX_LINES:  # size counts added, not moved, lines
        return f"diff over {FAST_MAX_LINES} lines ({lines})"
    if (files := len({p for a, _, p in rows if a})) > FAST_MAX_FILES:
        return f"more than {FAST_MAX_FILES} files ({files})"
    for label, hit in (("schema path", SCHEMA_RE.search), ("env file", ENV_RE.search),
                       ("sensitive path", SENSITIVE_RE.search)):
        if path := next((p for p in names if hit(p)), None):
            return f"{label} {path}"
    return None


def _simple_trigger(rows, names, feature_text: str) -> str | None:
    """The first Simple scrum Worktree mode promotion trigger the diff hits, else None. Deleted lines never count."""
    if binary := next((p for a, _, p in rows if a is None), None):
        return f"binary file {binary}"
    mechanical = re.search(r"^Lane: (?:simple|lilguy) — mechanical", feature_text, re.M)  # renames, config, docs: any size; legacy lilguy = simple
    if re.search(r"^Lane: (?:simple|lilguy) — bug, cause pinned", feature_text, re.M):  # legacy lilguy = simple; its required repro test is not counted
        rows = [r for r in rows if not is_test_path(r[2])]
    if not mechanical and (lines := sum(a for a, _, _ in rows)) > SIMPLE_MAX_LINES:
        return f"diff over {SIMPLE_MAX_LINES} added lines ({lines})"
    if not mechanical and (files := len({p for a, _, p in rows if a})) > SIMPLE_MAX_FILES:
        return f"more than {SIMPLE_MAX_FILES} files with added lines ({files})"
    for p in names:
        short = p.removeprefix("skills/trevskills-scrum/") if p.startswith("skills/trevskills-scrum/") else ""
        named = p in feature_text or f"{p.rpartition('/')[0]}/*.md" in feature_text or ("/" in short and short in feature_text)
        if RULES_RE.search(p) and not named:
            return f"rules file {p} not in feature.md"
    return None


def _simple_lint_narrowed(root, check_dir) -> str | None:
    """`lint narrowed` when a passed simple check.md's `Lint:` line lacks project.md's Lint command and that command is
    not `eslint .` or `npx eslint .`, the only two the Check gate may narrow (jobs 277, 282, 284, 3128)."""
    try:
        lint = project_value((Path(root) / "project.md").read_text(encoding="utf-8", errors="replace"), "Lint")
        check = Path(check_dir) / "check.md"
        text = check.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    lint = lint.strip("`").strip()
    if not lint or lint.lower() == "none" or lint in ("eslint .", "npx eslint .") or first_word(check, ("PASS", "FAIL")) != "PASS":
        return None
    line = next((ln for ln in text.splitlines() if re.match(r"^\s*Lint:", ln)), None)
    return "lint narrowed" if line is not None and lint not in line and "pre-existing" not in line else None


SIMPLE_TEST_FILE_RE = re.compile(r"(?<![\w/.-])([\w./-]+\.(?:py|[cm]?[jt]sx?))(::|\s+-k\b)?")


def _simple_test_narrowed(root, check_dir) -> str | None:
    """`test narrowed` when a passed simple check.md with a `Test: related only` line names a test file only through a
    ` -k ` or `::` filter, never whole (job 2607 ran `tests/test_board.py -k route_check_`; its Check gate reruns whole
    files). A `pre-existing` line names a file that did not run, so it counts as neither."""
    try:
        text = (Path(check_dir) / "check.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if first_word(Path(check_dir) / "check.md", ("PASS", "FAIL")) != "PASS" or not re.search(r"^\s*Test: related only", text, re.M):
        return None
    whole, filtered = set(), set()
    for ln in text.splitlines():
        if "pre-existing" not in ln:
            for m in SIMPLE_TEST_FILE_RE.finditer(ln):
                (filtered if m.group(2) else whole).add(m.group(1))
    return "test narrowed" if filtered - whole else None


def _simple_test_skipped(root, check_dir, names) -> str | None:
    """`test skipped` when a passed simple check.md has a `Test: skipped` line and the diff changes a file that is not
    `.md` (mygirlfriendsbox job 034 skipped `scripts/nav.test.mjs` for a footer change); the Check gate then runs whole files."""
    try:
        text = (Path(check_dir) / "check.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if first_word(Path(check_dir) / "check.md", ("PASS", "FAIL")) != "PASS" or not re.search(r"^\s*Test: skipped", text, re.M):
        return None
    return "test skipped" if any(not p.endswith(".md") for p in names) else None


def reviewer_specs(job_dir) -> set[str]:
    """Repo paths named on the `Specs added: <n> — <files>|none` line of any round-*/review-e2e.md in the job folder."""
    out = set()
    for f in Path(job_dir).glob("round-*/review-e2e.md"):
        for m in re.finditer(r"^\s*Specs added:\s*\d+\s*—\s*(.+)$", f.read_text(encoding="utf-8", errors="replace"), re.M):
            out.update(t for t in re.split(r"[\s,]+", m.group(1)) if t)
    return out


# Job 2592: every `Test:`, `Lint:` and `E2E: pre-existing` line that says `on origin/main` or `on backlog`, with an optional (#id)
PRE_EXISTING_TEST_RE = re.compile(r"^(?:Test|Lint|E2E): pre-existing, (.+?)(?: (?:fails|fail|errors|hangs|times out))? on "
                                  r"(?:origin/main|backlog)(?: \(#([a-z0-9]{4})\))?", re.M)
# Job 2606: an item id anywhere on a pre-existing line, as `(#id)`, `{#id}` or a bare `#id`
LINE_ITEM_ID_RE = re.compile(r"(?<![\w#])[({]?#([a-z0-9]{4})(?![\w-])")


def _red_names(group: str) -> list[str]:
    """The file or spec names in a pre-existing line's `<names>` part: split on commas and spaces, keeping only tokens with a `/` or a file extension (job 2598), so a plain word like `and` never picks an item."""
    return [t for t in re.split(r"[\s,]+", group) if re.fullmatch(r"[\w@./\[\]()-]+(?::\d+)?", t)
            and ("/" in t or re.search(r"\.\w", t))]


def _give_item_id(root, index) -> str | None:
    """Give the open backlog item at `index` that has no {#id} a fresh one (job 2592); its id when it has or gets one."""
    with locked_board(root):
        lines, items = read_backlog(root)
        item = next((i for i in items if i["index"] == index and not i["done"]), None)
        if item is None:
            return None
        if not item["id"]:
            item["id"] = new_item_id(items)
            lines[item["line"]] = format_item(item)
            write_backlog(root, lines)
        return item["id"]


def _raise_red_test_items(root, check_md) -> None:
    """Job 2428: a test red on main waits at p:3 like any agent follow-up, so every job trips on it. For each
    `Test:`, `Lint:` or `E2E: pre-existing, <names> on origin/main|backlog (#<id>)` line in check.md (job 2592), raise that
    open item to p:5 (backlog_op only raises), then (job 2432) claim it with cmd_next(index) and queue_start it unless it
    has a {needs} marker or cooling_down(). Job 2606: the id may sit anywhere on the line as `(#id)`, `{#id}` or `#id`, and
    nothing is raised while the item with that id is claimed by a job not done or aborted. With no id, or an id no open or
    held item carries, raise the first open item whose text names one of the <names> and the file-size check
    (`file_size_keys`), else the first that names one of the <names>, first giving an item with no {#id} an id."""
    try:
        text = Path(check_md).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    for m in PRE_EXISTING_TEST_RE.finditer(text):
        group = m.group(1)
        line = text[m.start():].split("\n", 1)[0]
        ids = LINE_ITEM_ID_RE.findall(line)
        item_id = m.group(2) or (ids[0] if ids else "")
        items = read_backlog(root)[1]
        open_items = [i for i in items if not i["done"]]
        claimed = [i["job"] for i in items if item_id and i["id"] == item_id and i["done"] and i["job"]]
        if claimed:
            stage = {j.get("id"): j.get("stage") for j in read_board(root).get("jobs") or []}
            if any(stage.get(job) not in (None, "done", "aborted") for job in claimed):
                continue  # its own job is fixing it: raising another item would start a duplicate
        if not any(i["id"] == item_id for i in open_items):
            names = [n for t in _red_names(group) for n in (t, re.sub(r":\d+$", "", t).rpartition("/")[2])]
            named = [i for i in open_items if any(n in i["text"] for n in names)]
            found = next((i for i in named if file_size_keys(i["text"])), named[0] if named else None)
            item_id = _give_item_id(root, found["index"]) if found else None
        if item_id:
            backlog_op(root, "priority", priority=5, id=item_id)
            item = next((i for i in read_backlog(root)[1] if i["id"] == item_id), None)
            if item and not item["done"] and not item["needs"] and not cooling_down():
                try:  # job 2432: claim it now, queued so hand_queue_tick launches it ahead of the Run-all children
                    out = cmd_next(root, index=item["index"])
                except SystemExit:
                    out = {}  # waits, setup or a flag: it stays open at p:5
                if out.get("id"):  # job 2607: no feature.md sent the jev-gate model step to Opus; as Run now writes it
                    (Path(root) / "jobs" / out["id"] / "feature.md").write_text(feature_text(out["feature"], out.get("points")))
                    queue_start(root, out["id"])


def cmd_raise_red(root, job_id: str) -> None:
    """Jobs 2604 and 2608: a red-main fix filed by the same job was never raised. Run _raise_red_test_items on the job's
    newest round-*/check.md, else its check.md."""
    d = Path(root) / "jobs" / check_id(job_id)
    if not d.is_dir():
        raise SystemExit(f"no job folder {d}")
    rounds = sorted((int(p.name[6:]) for p in d.iterdir() if p.is_dir() and re.fullmatch(r"round-\d+", p.name)))
    _raise_red_test_items(root, d / f"round-{rounds[-1]}" / "check.md" if rounds else d / "check.md")


def cmd_route_check(root, job_id: str, check_fails: int = 0, clean_start: bool = False) -> dict:
    """{"promote", "clean_round", "approver_sonnet"} for the job's latest round. Whatever can't be read counts against
    the shortcut: an unreadable diff promotes a passed fast job and gives neither a clean round nor a Sonnet approver."""
    d = Path(root) / "jobs" / check_id(job_id)
    if not d.is_dir():
        raise SystemExit(f"no job folder {d}")
    job = find(read_board(root), job_id)
    lane = job.get("lane") or "standard"
    rounds = sorted((int(p.name[6:]) for p in d.iterdir() if p.is_dir() and re.fullmatch(r"round-\d+", p.name)))
    last_n = rounds[-1] if rounds else 0
    last = d / f"round-{last_n}"
    check = first_word(last / "check.md", ("PASS", "FAIL")) if rounds else None
    reviews_pass = bool(rounds) and all(first_word(last / f"review-{r}.md", ("PASS", "CHANGES")) == "PASS"
                                        for r in REVIEWERS)
    if lane == "simple" and not job.get("worktree"):
        # job 1960: a simple job built with no board worktree merged unchecked; find its folder or promote
        wt = Path(root).resolve().parent / ".claude" / "worktrees" / f"scrum-{check_id(job_id)}"
        if wt.is_dir():
            cmd_set(root, job_id, [f"worktree={wt}"])
            job = dict(job, worktree=str(wt))
    diff = _route_diff(job)
    names = diff[1] if diff else []
    promote = None
    if lane == "fast" and check == "FAIL" and check_fails >= 2:
        promote = "check failed twice"
    elif lane == "fast" and check == "PASS":
        # a spec the e2e reviewer added counts toward no size limit; a binary one (a is None) and names still do
        specs = reviewer_specs(d) if diff else set()
        promote = _promote_trigger([r for r in diff[0] if r[2] not in specs or r[0] is None], diff[1],
                                   cmd_move_ratio(root, job_id).get("moved", 0)) \
            if diff else "diff unreadable"
    elif lane == "simple" and not job.get("worktree"):
        promote = "worktree unset"
    elif lane == "simple":
        feature = d / "feature.md"
        feature = feature.read_text(encoding="utf-8", errors="replace") if feature.is_file() else ""
        promote = "check failed 3 times" if check_fails >= 3 else \
            _simple_trigger(*diff, feature) if diff else "diff unreadable"
        promote = promote or _simple_lint_narrowed(root, last if rounds else d) \
            or _simple_test_narrowed(root, last if rounds else d) \
            or _simple_test_skipped(root, last if rounds else d, names)
    # a criterion build.md marks NOT RUN has a live check only the approver files (messageManager jobs 291, 318, 320)
    try:
        not_run = any("NOT RUN" in ln for ln in _numbered((d / "build.md").read_text(encoding="utf-8", errors="replace"),
                                                          "Acceptance criteria").values())
    except OSError:
        not_run = False
    if lane == "fast" and promote is None and not_run:
        promote = "build.md NOT RUN"
    spec = d / "spec.md"
    hard = re.search(r"^\s*Hard stops:(.*)$", spec.read_text(encoding="utf-8", errors="replace"), re.M) \
        if spec.is_file() else None
    green = check == "PASS" and reviews_pass and clean_start and diff is not None \
        and not any(SCHEMA_RE.search(p) for p in names)
    blocked = any(re.search(r"^Rendered: blocked", f.read_text(encoding="utf-8", errors="replace"), re.M)
                  for f in last.glob("review-*.md")) if rounds else False
    clean_round = green and not not_run and lane == "standard" and last_n == 1 and bool(hard) and hard.group(1).strip() == "none" \
        and not blocked and not any(ENV_RE.search(p) or SENSITIVE_RE.search(p) for p in names)
    out = {"promote": promote, "clean_round": bool(clean_round), "approver_sonnet": bool(green)}
    _raise_red_test_items(root, last / "check.md" if rounds else d / "check.md")
    if lane == "fast" and check == "PASS" and promote:
        # job 2408: a promoted fast job's `Test: related only` check must not stand for the standard lane's full Test
        try:
            if re.search(r"^Test: related only", (last / "check.md").read_text(encoding="utf-8", errors="replace"), re.M):
                out["recheck"] = True
        except OSError:
            pass
    return out


LANE_DIR = Path(__file__).resolve().parent / "lanes"
# (file, start-line regex, end-line regex) for the lane lines a simple job runs; the end line is not read
SIMPLE_READ_PARTS = (
    ("newjob.md", r"2\. \*\*Base:\*\*", r"3\. \*\*Spec:\*\*"),
    ("newjob.md", r"4\. \*\*Worktree:\*\*", r"5\. \*\*Build:\*\*"),
    ("newjob.md", r"2\. \*\*Runtime files\*\*", r"4\. "),
    ("merge.md", r"3\. \*\*PR\.\*\*", r"## Resuming the builder"),
    ("prodcheck.md", r"# Prod check", None),
)


# Same shape for a fast or standard job, keyed by the part `lane-read` takes: `start` at the job's start (newjob.md holds no
# Fast lane: SKILL.md's pointer sends a fast job to lanes/fast.md, job 2992), `merge` when
# the session first reaches Merge (job 1553: merge.md read at the start rode every later turn); an end of None reads to
# the file's last line
PIPELINE_READ_PARTS = {
    "start": (
        ("newjob.md", r"2\. \*\*Base:\*\*", None),
        ("review.md", r"# Review", None),
    ),
    "merge": (
        ("merge.md", r"3\. \*\*PR\.\*\*", None),
        ("prodcheck.md", r"# Prod check", None),
    ),
    # a cloud-job session reads only Cloud lane step 2 (Dispatch and Sync run at home)
    "cloud-job": (
        ("cloud.md", r"2\. \*\*Cloud job\*\*", r"3\. \*\*Sync\*\*"),
    ),
}


def simple_read(lane_dir: Path | None = None) -> str | None:
    """One `sed -n` shell command per lane file for the lines a simple job runs, or None when a file or anchor is missing."""
    return _read_parts(SIMPLE_READ_PARTS, lane_dir)


def pipeline_read(part: str, lane_dir: Path | None = None) -> str | None:
    """The same for one PIPELINE_READ_PARTS part (`start`, `merge` or `cloud-job`) of the lane files a fast or standard job runs, or
    None when one of that part's files or anchors is missing."""
    return _read_parts(PIPELINE_READ_PARTS[part], lane_dir)


def _read_parts(parts, lane_dir: Path | None) -> str | None:
    lane_dir = Path(lane_dir) if lane_dir is not None else LANE_DIR
    ranges: dict[str, list[str]] = {}
    for name, start, end in parts:
        try:
            lines = (lane_dir / name).read_text(encoding="utf-8").splitlines()
        except OSError:
            return None
        starts = [i for i, ln in enumerate(lines) if re.match(start, ln)]
        if len(starts) != 1:
            return None
        stop = len(lines) if end is None else \
            next((i for i in range(starts[0] + 1, len(lines)) if re.match(end, lines[i])), None)
        if stop is None:
            return None
        ranges.setdefault(name, []).append(f"{starts[0] + 1},{stop}p")
    return "; ".join(f"sed -n {shlex.quote(';'.join(r))} {shlex.quote(str(lane_dir / n))}" for n, r in ranges.items())


# --- simple-fit: SKILL.md New job step 3's Simple scrum route. Tiny (1 or 2 points, Jev confident it is trivial, a named file,
# or a copy or price literal it changes that few repo files hold) with no hard-stop word in feature.md and a small size
# estimate. Anything unreadable counts as not tiny.
SIMPLE_HARD_STOP_RE = re.compile(
    r"\b(?:schema|migrations?|migrate|prisma|sql|money|payments?|pricing|billing|checkout|stripe|auth[nz]?"
    r"|authenticat(?:ion|e)|authoriz(?:ation|e)|login|passwords?|permissions?|secrets?|credentials?"
    r"|api\s+keys?|env\s+vars?|environment\s+variables?)\b|\.env\b"
    r"|\b(?:login|auth|user|cookie|token)\w*\s+sessions?\b|\bsessions?\s+(?:login|auth|user|cookie|token)", re.I)
SIMPLE_JEV_MAX_SCORE, SIMPLE_JEV_MIN_CONFIDENCE = 1.5, 0.7
# simple_estimate: a feature.md's named file paths that exist in the repo (or name a new file in an existing folder), at
# SIMPLE_LINES_PER_FILE added lines each (a heuristic; Route still promotes from the real diff).
SIMPLE_LINES_PER_FILE = 10
SIMPLE_PATH_RE = re.compile(r"[\w./~$-]+\.(?:py|md|html|js|ts|tsx|json|css|sh|ya?ml)\b")
# A repo-relative .claude/ path (not ~/.claude, $HOME/.claude, an absolute path or a job worktree): Claude Code refuses
# edits there in an unattended session, so such a job never takes the unattended Simple scrum route.
CLAUDE_DIR_RE = re.compile(r"(?<![\w~/.$}])\.claude/(?!worktrees/)")
# A home ~/.claude script, hook or settings file (job 3289).
HOME_CLAUDE_RE = re.compile(r"(?:~|\$HOME|/Users/[\w.-]+)/\.claude/(?:scripts/|hooks/|settings)[\w./-]*\w")


def is_outside_claude_path(path: str, repo) -> bool:
    """True for a home HOME_CLAUDE_RE file that resolves outside repo. A headless session's edit of one is refused
    (messageManager job 525: a symlink "outside the allowed working directories"), so it takes the Terminal batch."""
    if not HOME_CLAUDE_RE.fullmatch(path):
        return False
    full = os.path.expanduser(path.replace("$HOME", "~", 1))
    return (full.startswith(os.path.expanduser("~/.claude/"))
            and not os.path.realpath(full).startswith(os.path.realpath(repo) + os.sep))


def names_outside_claude_path(text: str, repo) -> bool:
    return any(is_outside_claude_path(p, repo) for p in HOME_CLAUDE_RE.findall(text))
# A feature.md sentence that asks Trevor a question before the spec (job 2494); a quote of the phrase does not match.
ASK_TREVOR_RE = re.compile(r"(?:^[ \t]*(?:[-*][ \t]+)?|[.!?]\s+)Ask Trevor\b", re.M)


def _request_text(feature_text: str) -> str:
    """feature_text without a trailing ` (from <parent job id>)` suffix: that slug is copied from another ticket's
    title, so it is not part of the request and never trips SIMPLE_HARD_STOP_RE."""
    return re.sub(r"[ \t]\(from \d+-[\w-]+\)\s*\Z", "", feature_text)


def needs_live_chat(text: str) -> bool:
    """Job 3290: True when `text` (a feature.md) has no `## Q&A` and an ASK_TREVOR_RE sentence is followed on its line by
    `one at a time`: an interview, which only a session that can chat with Trevor can run."""
    request = _request_text(text)
    return not re.search(r"^## Q&A", text, re.M) and any(
        re.search(r"one at a time", request[m.end():].split("\n", 1)[0], re.I) for m in ASK_TREVOR_RE.finditer(request))


def _simple_tracked(repo: Path) -> list[str]:
    """The repo's `git ls-files` paths; empty when repo has no .git, git fails or times out (30 s)."""
    if not (repo / ".git").exists():
        return []
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    return [p.decode("utf-8", "replace") for p in r.stdout.split(b"\0") if p]


def simple_estimate(text: str, repo) -> tuple[int, int]:
    """(files, lines): the distinct file paths text names that exist under repo, or hold a `/` with their folder
    existing there (a new file), and SIMPLE_LINES_PER_FILE added lines per file (4 x that for a new non-.md file). A bare or short name matching no
    repo path (an example in the prose) is not counted (job 1339)."""
    repo = Path(repo)
    files = lines = 0
    tracked: list[str] | None = None  # git ls-files, read once and only for a bare name
    counted: set[str] = set()  # repo-relative paths already counted: a bare name resolving to one is skipped
    for p in sorted(set(SIMPLE_PATH_RE.findall(text)), key=lambda q: ("/" not in q, q)):  # full paths first
        if "/" not in p and not (repo / p).exists():
            if tracked is None:
                tracked = _simple_tracked(repo)
            hits = [t for t in tracked if t.rsplit("/", 1)[-1] == p]
            if len(hits) == 1 and hits[0] not in counted:  # job 2991: a bare name resolves to its one tracked file
                counted.add(hits[0])
                files, lines = files + 1, lines + SIMPLE_LINES_PER_FILE
                stem, ext = p.rsplit(".", 1)
                folder = hits[0].rpartition("/")[0]
                if ext in ("ts", "tsx") and ".test." not in p and not any(
                        t.rpartition("/")[0] == folder and t.rsplit("/", 1)[-1].startswith(stem + ".")
                        and t.endswith((".test.ts", ".test.tsx")) for t in tracked):
                    files, lines = files + 1, lines + SIMPLE_LINES_PER_FILE * 4  # the test the change ships
            continue
        if (repo / p).exists() or ("/" in p and (repo / p).parent.is_dir()):
            if os.path.normpath(p) in counted:
                continue
            counted.add(os.path.normpath(p))
            new_code = not (repo / p).exists() and not p.endswith(".md")  # job 2962: a new code file built +123 vs 10
            files, lines = files + 1, lines + SIMPLE_LINES_PER_FILE * (4 if new_code else 1)
    return files, lines


# copy_from_literals: a literal a request quotes or prices ("text", “text”, 'text', ‘text’ or a dollar amount), the
# words that join the literal it changes from to the one it changes to, and how many of those words may sit between.
COPY_LITERAL_RE = re.compile(r"\"([^\"\n]+)\"|“([^”\n]+)”|(?<!\w)'([^'\n]+)'(?!\w)|‘([^’\n]+)’|(\$\d+(?:,\d{3})*(?:\.\d+)?)")
COPY_TO_RE = re.compile(r"\b(?:to|with|into|becomes?|should\s+(?:be|read|say))\b|→|->|=>", re.I)
COPY_GAP_MAX_WORDS = 5


def copy_from_literals(text: str) -> list[str]:
    """The quoted or dollar-amount literals text changes from, in order without repeats: of two literals with at most
    COPY_GAP_MAX_WORDS words and no sentence end between them, the first when those words hold a COPY_TO_RE connector
    ("from starting at $75 to starting at $90" gives $75), the second when they are `instead of`."""
    lits = [(m.start(), m.end(), next(g for g in m.groups() if g is not None).strip())
            for m in COPY_LITERAL_RE.finditer(text)]
    out: list[str] = []
    for (_, end, a), (start, _, b) in zip(lits, lits[1:]):
        gap = text[end:start]
        if not a or not b or a == b or re.search(r"[.;!?\n]", gap) or len(gap.split()) > COPY_GAP_MAX_WORDS:
            continue
        lit = b if re.fullmatch(r"\W*instead\s+of\W*", gap, re.I) else a if COPY_TO_RE.search(gap) else None
        if lit and lit not in out:
            out.append(lit)
    return out


def copy_literal_files(literals: list[str], root) -> int | None:
    """How many files tracked in root's repo (root's parent, root's own folder left out: it holds the job's feature.md)
    hold any of literals, by `git grep -lF`; None when there is no literal, the repo has no .git or git fails. The
    literals reach git on stdin (`-f -`), so one that starts with `-` is never read as an option."""
    repo = Path(root).parent
    if not literals or not (repo / ".git").exists():
        return None
    try:
        r = subprocess.run(["git", "-C", str(repo), "grep", "--no-color", "-lzIF", "-f", "-", "--", ".",
                            f":(exclude){Path(root).name}"], input="\n".join(literals).encode(), capture_output=True,
                           timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return len({p for p in r.stdout.split(b"\0") if p}) if r.returncode in (0, 1) else None


def _simple_refuses(folder: Path) -> bool:
    """True when cmd_simple_fit would refuse the job by text: feature.md or spec.md names a repo-relative `.claude/`
    path, or feature.md names an is_outside_claude_path file or holds a SIMPLE_HARD_STOP_RE word. Missing files count
    as no match."""
    def read(name):
        try:
            return (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    feature = read("feature.md")
    return bool(CLAUDE_DIR_RE.search(feature) or CLAUDE_DIR_RE.search(read("spec.md"))
                or names_outside_claude_path(_request_text(feature), folder.resolve().parents[2])
                or SIMPLE_HARD_STOP_RE.search(_request_text(feature)))


def _jev_model(folder: Path) -> dict | None:
    """The raw JSON answer of the last `model` line in folder/jev.log (fields: time, step, question, raw, decision,
    seconds), else of the last `spec-model` line (the only one written before New job's simple-fit), or None when
    there is no such line or it isn't a JSON object."""
    try:
        lines = (folder / "jev.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    rows = [f for f in (l.split("\t") for l in reversed(lines)) if len(f) > 3]
    fields = next((f for f in rows if f[1] == "model"), None) or next((f for f in rows if f[1] == "spec-model"), None)
    try:
        raw = json.loads(fields[3]) if fields else None
    except ValueError:
        return None
    return raw if isinstance(raw, dict) else None


LANES = ("fast", "standard", "debug", "bigboy", "simple", "task", "lilguy")  # the words a feature.md `Lane:` header line may pin; legacy lilguy = simple


def legacy_lane(lane: str | None) -> str | None:
    """Job 2976: "simple" for a lane written before Simple scrum got its name, else lane unchanged (legacy lilguy = simple).
    The new Lilguy lane is stored as `task`, so an old stored value always means Simple scrum."""
    return "simple" if lane == "lilguy" else lane  # legacy lilguy = simple


def spec_lane(jobs_dir: Path, job_id: str) -> str | None:
    """The `Lane:` word a job's spec.md names, else its feature.md's."""
    return (header_value(jobs_dir / job_id / "spec.md", "Lane", LANES)
            or header_value(jobs_dir / job_id / "feature.md", "Lane", LANES))


def header_value(path: Path, key: str, words: tuple[str, ...]) -> str | None:
    """The lowercased first word after `<key>:` on a line above path's first `## ` heading, when it is one of words;
    None for a missing or unreadable file or no such line."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return header_in(text, key, words)


def header_in(text: str, key: str, words: tuple[str, ...]) -> str | None:
    """header_value over text already read."""
    w = "|".join(words)
    m = re.search(rf"^{key}:\s*({w})\b(?!\W*\s+or\s+(?:{w})\b)", re.split(r"^## ", text, maxsplit=1, flags=re.M)[0], re.M | re.I)
    return legacy_lane(m[1].lower()) if m else None  # `Lane: simple or fast.` names two words: pins neither (job 1560)


def hoist_headers(text: str) -> str:
    """text with a `Lane:` / `Complex:` line that sits only below the first `## ` heading moved to the header block, as
    its own line after the first line (where feature_text writes it), since header_in reads only above that heading. A key
    with a valid line above the heading is left alone (the pinned one wins). The last valid `<key>: <word>` line below
    wins; a line inside a ``` fence, a `>` quote or a backtick span is no header. No `## ` heading: text unchanged."""
    lines = text.split("\n")
    heading = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), None)
    if heading is None:
        return text
    above = "\n".join(lines[:heading])
    found, fenced, ticks = {}, False, 0
    for i in range(heading, len(lines)):
        ln = lines[i]
        if ln.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        for key, words in (("Lane", LANES), ("Complex", ("yes", "no"))):
            if ticks % 2 == 0 and header_in(ln, key, words) and re.match(rf"{key}:", ln, re.I):
                found[key] = i
        ticks += ln.count("`")
    found = {k: i for k, i in found.items() if not header_in(above, k, LANES if k == "Lane" else ("yes", "no"))}
    if not found:
        return text
    moved = [lines[i] for k, i in sorted(found.items(), key=lambda kv: kv[0] != "Lane")]
    for i in sorted(found.values(), reverse=True):
        del lines[i]
    at = 1 if heading > 0 else 0
    return "\n".join(lines[:at] + moved + lines[at:])


def hoist_feature(folder) -> bool:
    """Rewrites <folder>/feature.md through hoist_headers; True only when that changed it. A missing or unreadable file is False."""
    path = Path(folder) / "feature.md"
    try:
        old = path.read_text(encoding="utf-8")
        new = hoist_headers(old)
        if new == old:
            return False
        path.write_text(new, encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    return True


def in_quote(text: str, pos: int) -> bool:
    """True when pos lies inside a single or double quoted span of text. A `"` toggles; a `'` opens only before a word
    character after a non-word one and closes only after a non-space character before a non-word one, so an apostrophe
    (`don't`, `users' `) is no quote."""
    dq = sq = bt = False
    for i in range(min(pos, len(text))):
        c, prev, nxt = text[i], text[i - 1] if i else " ", text[i + 1] if i + 1 < len(text) else " "
        if c == "`":
            bt = not bt
        elif bt:
            continue  # a quote character inside a backtick span is code, not a quote
        elif c == '"':
            if dq or (not sq and not prev.isdigit()):  # a `"` after a digit is an inch mark; inside a single-quoted span it is text
                dq = not dq
        elif c == "'" and not dq:
            if not sq and not prev.isalnum() and nxt.isalnum():
                sq = True
            elif sq and not prev.isspace() and not nxt.isalnum():
                sq = False
    return dq or sq


FOR_LATER_RE = re.compile(r"[ \t]*\{for-later\}", re.I)  # job 2987: backlog text marker for a task-lane task that preps now and finishes on approval


CHAT_READ_RE = re.compile(r"\b(?:read|reads|check|scan|list|summari[sz]e|search|find|report|show|top)\b", re.I)  # job 3014: a read verb ...
CHAT_SOURCE_RE = re.compile(r"\b(?:texts?|iMessages?|Messages|chat\.db|emails?|Gmail|inbox)\b", re.I)  # ... next to a Messages or Gmail source


CHAT_SEND_RE = re.compile(r"\s*(?:text|email|send|message|tell|ask|imessage|reply|dm)\b", re.I)  # a sentence led by a send verb is a send, not a read, unless it also reads a source (below)
CHAT_READ_SOURCE_RE = re.compile(CHAT_READ_RE.pattern + r"(?:\W+\w+){0,3}\W+" + CHAT_SOURCE_RE.pattern, re.I)  # job 3019: a read verb, then a source within 4 words


def chat_only_reason(text: str) -> str | None:
    """Job 3014: for a `Lane: task` text that must READ Trevor's Messages or Gmail, the one-sentence refusal (a background
    job has no Gmail connector and no Messages access); None for any other text, a send-only task included."""
    text = text or ""
    if header_in(feature_text(text), "Lane", LANES) != "task":
        return None
    named = "trevskills-owa-message-check" in text
    if not named and not any(CHAT_READ_SOURCE_RE.search(s) if CHAT_SEND_RE.match(s) else CHAT_READ_RE.search(s) and CHAT_SOURCE_RE.search(s)
                             for s in re.split(r"(?<=[.!?])\s+|\n", text)):
        return None
    return ("Reading Messages or Gmail cannot run as a background job: do this in a Claude chat (the phone connector's "
            "scrum_messages plus the chat's own Gmail connector), not as a background job.")


LANE_START_RE = re.compile(r"(?:(?:\A|[\n.!?;])[ \t]*|\A\s*Critical:\s*)\Z")  # what stands before a `Lane:` clause that opens the text, a line or a sentence
# A ` — <qualifier>` stops at its sentence end, a note or the next header key, never running on into later sentences.
_QUALIFIER = r"(?:[ \t]+— (?:(?!\.(?:\s|\Z)|\s+\((?:from|merged|via)\b|\s+(?:Complex|Runs on|Points):)[^\n])*)?"
LANE_TAIL_RE = re.compile(  # all that may follow a mid-sentence `Lane: <word>` clause for it to pin: header matter only
    rf"{_QUALIFIER}(?:\s|[.!?;,]|\((?:from|merged|via)\b(?:[^()]|\([^()]*\))*\)"
    rf"|(?:Complex|Runs on):\s*\w+{_QUALIFIER}|Points:\s*\d+)*\Z")


def feature_text(text: str, points: int | None = None) -> str:
    """text as a feature.md body: an inline `Lane:` / `Complex:` / `Runs on:` clause (a backlog item is one line) is also
    written as `<key>: <word>` on its own header line after the first line, where header_value reads it; a Lane clause
    keeps a ` — <qualifier>` to its sentence end (`simple — mechanical`), never the rest of the item (job 2051).
    A `Lane:` clause pins only when it starts the text, a line or a sentence (or follows just a `Critical:` prefix), or
    when only header matter follows its word (LANE_TAIL_RE, a requeued item's joined header lines); a mention inside a
    sentence is prose (job 3135).
    The last valid clause of each key wins. A key inside a backtick span or a single or double quoted span (in_quote) is a quote, not a clause (job 1570's `Lane: fast (feature.md)`), and pins nothing.
    points (the claimed backlog item's) is written as a `Points: <n>` header line first (job 1586: a shop run's throwaway
    board has no backlog item for simple-fit to read it from). A leading `Kind: <kind>` (one of EDIT_KINDS, OPS_KINDS or
    `knowledge`, then a space, `.` or `:`) is written as its own line `Kind: <kind>` above the rest, since edit_kind and
    ops_kind match whole lines (job 2010: `Kind: edit-photo Make a back photo...` stopped at No kind)."""
    hdr = {"Points": str(points)} if type(points) is int and points in FIB else {}
    marks = [m for m in FOR_LATER_RE.finditer(text) if not (text.count("`", 0, m.start()) % 2 or in_quote(text, m.start()))]  # job 3017: a quoted or backticked `{for-later}` is task text, not the marker
    later = bool(marks)  # job 2987: `{for-later}` is a marker, written as `For later: yes`, never left in the title
    for m in reversed(marks):
        text = text[:m.start()] + text[m.end():]
    for m in re.finditer(r"\b(Lane|Complex|Runs on):\s*(\w+\b.*?)(?=\s+(?:Lane|Complex|Runs on):|\Z)", text, re.S):
        if text.count("`", 0, m.start()) % 2 or in_quote(text, m.start()):  # inside a backtick span or quotes
            continue
        key, rest = m[1], " ".join(m[2].split())
        words = {"Lane": LANES, "Complex": ("yes", "no")}.get(key, RUNS_ON)
        word = re.match(r"\w+", rest)[0]
        if key == "Lane" and not (LANE_START_RE.search(text[:m.start()]) or LANE_TAIL_RE.match(text, m.start(2) + len(word))):
            continue  # job 3135: `the feature.md Lane: task line` is prose, not a clause
        if key == "Runs on" and not re.compile(r"\w+(?:[.;]|\s*\Z)").match(text, m.start(2)):
            continue  # `Runs on: main and a non-shop job` is prose: a Runs on clause pins only when its word ends its sentence (job 2887)
        if word.lower() in words and not re.match(rf"\w+\W*\s+or\s+(?:{'|'.join(words)})\b", rest, re.I):  # "debug," / "no." count; `<lane> or <lane>` pins none
            dash = re.match(r"\w+( — .*?)(?=\.(?:\s|\Z)|\s+\((?:from|merged)\b|\Z)", rest) if key == "Lane" else None  # `simple — mechanical` routes
            hdr[key] = word + (dash[1] if dash else "")  # not the rest of the item up to the next key (job 2051)
    kind = LEADING_KIND_RE.match(text)
    first, _, more = text[kind.end() if kind else 0:].rstrip("\n").partition("\n")
    lead = f"Kind: {kind[1]}\n" if kind else ""
    if lead and not first:  # nothing after the kind on its line (`Kind: edit-photo.`): the kind line is the first line
        lead, first = "", lead.rstrip("\n")
    if later:
        hdr["For later"] = "yes"
    return hoist_headers(lead + first + "\n" + "".join(f"{k}: {v}\n" for k, v in hdr.items()) + (more + "\n" if more else ""))


def job_complex(root: Path, job_id: str) -> bool:
    """True only when feature.md's header `Complex:` is yes, or, with no such line there, spec.md's is."""
    d = Path(root) / "jobs" / job_id
    return (header_value(d / "feature.md", "Complex", ("yes", "no"))
            or header_value(d / "spec.md", "Complex", ("yes", "no"))) == "yes"


# --- Runs on (job 1155): which machine may run a job. `shop` jobs never start here, `main` jobs never go to a worker,
# and an `any` waiting child goes to a worker with room first (cmd_ready, serve.py shop_tick).
RUNS_ON = ("any", "main", "shop")
SHOP_NOTES = Path(__file__).resolve().with_name("shop")  # machine-notes-<alias>.md, one per worker Mac
SHOP_ROOM_TTL = 180  # seconds serve.py's shop-room.json counts as fresh
SHOP_FIRST_MAX_S = 300  # seconds an `any` waiting child is left to the shop before this Mac claims it anyway


_RUNS_ON_CACHE = {}  # {path: (st_mtime_ns, feature.md's header Runs on)}; re-read only when the mtime changes
_RUNS_ON_LOCK = threading.Lock()  # board requests run on threads


def _header_runs_on(path: Path) -> str | None:
    """header_value(path, "Runs on", RUNS_ON), kept per path and st_mtime_ns so an unchanged feature.md is not re-read."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    key = str(path)
    with _RUNS_ON_LOCK:
        hit = _RUNS_ON_CACHE.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
        value = header_value(path, "Runs on", RUNS_ON)
        _RUNS_ON_CACHE[key] = (mtime, value)
        return value


def stored_runs_on(root, job: dict) -> str | None:
    """The job's tag as it stands: feature.md's header `Runs on:`, else its board `runs_on`; None when untagged.
    Never asks Jev and never writes, so it is safe under the board lock."""
    return _header_runs_on(Path(root) / "jobs" / str(job.get("id")) / "feature.md") \
        or (job.get("runs_on") if job.get("runs_on") in RUNS_ON else None)


def main_only_terms() -> list[str]:
    """The terms of every shop.workers() worker's `## Cannot run` section (each `- ` bullet a comma-separated list) in
    SHOP_NOTES/machine-notes-<alias>.md, in order with no repeats. A worker with no file or no section adds none."""
    import shop  # shop.py never imports board.py; only the tag needs it here
    terms = []
    for w in shop.workers():
        try:
            text = (SHOP_NOTES / f"machine-notes-{w.alias}.md").read_text(encoding="utf-8")
        except OSError:
            continue
        for line in (md_section(text, "Cannot run") or "").splitlines():
            if line.startswith("- "):
                terms += [t.strip() for t in line[2:].split(",") if t.strip()]
    return list(dict.fromkeys(terms))


def names_main_only(text: str, terms: list[str]) -> bool:
    """True when text names a term, any case, never inside a longer word (`brew` is not in `Homebrew`)."""
    return any(re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, t.split())) + r"(?!\w)", text, re.I)
               for t in terms if t.split())


def jev_main_only(text: str, terms: list[str], log_path: Path) -> bool | None:
    """Jev's answer to jev-gate.py's runs-on question, logged to log_path: True (needs this Mac), False, or None when
    unsure or on any error. A network call: never under the board lock."""
    gate = jev_gate()
    decision = gate.run("runs-on", lambda asked: gate.runs_on(text, terms, asked), log_path)
    return {"main": True, "any": False}.get(decision)


def tag_runs_on(root, job_id: str, job: dict | None = None) -> str:
    """The job's Runs on tag. feature.md's header wins and is stored when it differs from the board's `runs_on`; else
    the stored tag; else it is decided once: `main` for an edit kind (feature.md `Kind: edit-*`), `any` for an empty main_only_terms() (no Jev call), else jev_main_only
    over feature.md plus spec.md (`main` / `any`), falling back to names_main_only when Jev is unsure or down. A
    decided tag is stored under the lock only when the job is still untagged. A tag the fallback decided before
    spec.md existed is stored with `runs_on_guess: true`; the first later call that finds spec.md asks Jev once more
    over both files, stores its answer (names_main_only when still unsure) and drops the flag. Call it outside the board lock.
    `job` is the caller's board dict for job_id, read in place of re-parsing board.json (cmd_ready asks per waiting child)."""
    job = job or find(read_board(root), check_id(job_id))
    folder = Path(root) / "jobs" / job_id
    head = header_value(folder / "feature.md", "Runs on", RUNS_ON)
    stored = job.get("runs_on") if job.get("runs_on") in RUNS_ON else None
    reask = bool(stored and job.get("runs_on_guess") and head is None and (folder / "spec.md").is_file())
    if stored and head in (None, stored) and not reask:
        return stored
    tag = head
    guess = False
    if not tag and runs_on_main(root):
        tag = "main"  # project.md `- Runs on: main`: the shop Mac lacks this project's tools (pnpm, Node 26)
    if not tag and edit_kind((folder / "feature.md").read_text(errors="replace") if (folder / "feature.md").is_file() else ""):
        tag = "main"  # an edit job drives apps on this Mac (Edits, Blender, QuickTime): never sent to a shop worker
    if not tag:
        text = job_text(root, job_id)
        terms = main_only_terms()
        main = jev_main_only(text, terms, folder / "jev.log") if terms else False
        guess = main is None and bool(terms) and not (folder / "spec.md").is_file()
        tag = "main" if (names_main_only(text, terms) if main is None else main) else "any"
    with locked_board(root) as board:
        live = find(board, job_id)
        if reask and live.get("runs_on_guess"):
            live["runs_on"] = tag
            live.pop("runs_on_guess", None)
        elif head or live.get("runs_on") not in RUNS_ON:
            live["runs_on"] = tag
            live.pop("runs_on_guess", None)
            if guess:
                live["runs_on_guess"] = True
        return live["runs_on"]


def shop_room_path() -> Path:
    """shop-room.json beside projects.json: serve.py's write_shop_room lists the workers with room each tick."""
    return registry_path().parent / "shop-room.json"


def shop_limit_path() -> Path:
    """shop-limit.json beside projects.json: each shop worker's own job limit (job 3098), kept by serve.py's
    shop_limit_tick through shoplimit.py and read back after a restart."""
    return registry_path().parent / "shop-limit.json"


def mac_limit_path() -> Path:
    """mac-limit.json beside projects.json (SCRUM_MAC_LIMIT overrides it): this Mac's session and heavy job limits
    (job 3138), kept by serve.py's mac_limit_tick through shoplimit.update_mac; session_limit and heavy_limit read it."""
    return Path(os.environ.get("SCRUM_MAC_LIMIT") or registry_path().parent / "mac-limit.json")


NO_GIT_RE = re.compile(r"^- Git: *none\s*$", re.M | re.I)
RUNS_ON_MAIN_RE = re.compile(r"^- Runs on: *main\s*$", re.M | re.I)
EDIT_KINDS = "edit-reel|edit-animation|edit-vector|edit-photo|edit-embroidery"
OPS_KINDS = "ops-data|ops-content"
EDIT_KIND_RE = re.compile(rf"^Kind: ({EDIT_KINDS})\s*$", re.M)
OPS_KIND_RE = re.compile(rf"^Kind: ({OPS_KINDS})\s*$", re.M)
LEADING_KIND_RE = re.compile(rf"Kind: ({EDIT_KINDS}|{OPS_KINDS}|knowledge)[.: \t][ \t]*")  # feature_text's split (job 2010)


def no_git(root) -> bool:
    """True only when root/project.md has the line `- Git: none` (job 1362): a project kept in a plain folder with no
    git, which Setup marks and every per-project git or gh pass skips. A missing or unreadable project.md is False."""
    try:
        return bool(NO_GIT_RE.search((Path(root) / "project.md").read_text(errors="replace")))
    except OSError:
        return False


KNOWLEDGE_ITEM_RE = re.compile(r"Kind: knowledge(?:[.\s]|$)")
GO_ITEM_RE = re.compile(r"(?:^|\s)Go: Trevor\b")  # he already said go in chat; the item only waited out cool down


def auto_claim_ok(root, text: str) -> bool:
    """True when an automatic claim (cmd_next with no index, cmd_runall_start, serve.claimable_count) may take the backlog
    item `text` (job 1750): always in a project with git; in a `- Git: none` project only an item whose text starts with
    `Kind: knowledge` (then `.`, a space or the end), since edit work there starts only when Trevor says go, or one
    carrying `Go: Trevor` (he said go in chat while cool down held it, Trevor 2026-12-05: "VERY uncomplete")."""
    text = text or ""
    return not no_git(root) or bool(KNOWLEDGE_ITEM_RE.match(text.lstrip()) or GO_ITEM_RE.search(text))


def edit_kind(text: str) -> str | None:
    """The kind on the first `Kind: edit-reel|edit-animation|edit-vector|edit-photo|edit-embroidery` line of a feature.md text, else
    None (job 1362). A job with a kind runs lane=edit (lanes/edit.md)."""
    return _kind_match(EDIT_KIND_RE, text)


def _kind_match(pattern, text: str) -> str | None:
    """The kind in the first line of `text` that `pattern` (EDIT_KIND_RE or OPS_KIND_RE) matches, else None."""
    m = pattern.search(text or "")
    return m.group(1) if m else None


def ops_kind(text: str) -> str | None:
    """The kind on the first `Kind: ops-data|ops-content` line of a feature.md text, else None (`Kind: knowledge` is a
    label only and never matches). A job with a kind runs lane=ops (lanes/ops.md)."""
    return _kind_match(OPS_KIND_RE, text)


LIVE_BOARD_RE = re.compile(r"(?<![\w.-])(?:needs-human|board(?:\.json)?|jobs/?)(?![\w-])")


def live_board_job(text: str) -> bool:
    """Job 3121: True for a `Kind: ops-data|ops-content` text (ops_kind) that names `needs-human`, `board`, `board.json`,
    `jobs` or `jobs/` as a whole word: it reads or edits this Mac's live board, which a shop clone's throwaway board is not."""
    return ops_kind(text) is not None and LIVE_BOARD_RE.search(text) is not None


OPS_KIND_CUTOFF = 0.7  # jev-gate.py kind: a confident yes
OTHER_KIND_RE = re.compile(r"^Kind: (?:edit-(?:reel|animation|vector|photo|embroidery)|knowledge)\s*$", re.M)
RUN_LINE_RE = re.compile(r"^Run: ", re.M)
LANE_LINE_RE = re.compile(r"^Lane:[ \t]*\S", re.M)  # a code job names its lane; an ops job never does
REPO_FILE_RE = re.compile(r"(?<![\w/.-])[\w.-]+(?:/[\w.-]+)*\.(?:md|py|[cm]?[jt]sx?|json|html|css|sh|ya?ml)\b")


def jev_ops_kind(text: str, log_path: Path) -> str | None:
    """`ops-data` or `ops-content` when Jev confidently sorts text (a feature.md) as one, logged to log_path as a `kind`
    line; None when unsure, on any error or for `code`. The last `kind` line already in log_path answers with no new
    Jev call. A network call: never under the board lock."""
    try:
        for fields in reversed([l.split("\t") for l in log_path.read_text(encoding="utf-8", errors="replace").splitlines()]):
            if len(fields) > 4 and fields[1] == "kind":
                return fields[4] if fields[4] in ("ops-data", "ops-content") else None
    except OSError:
        pass
    try:
        gate = jev_gate()
        decision = gate.run("kind", lambda asked: gate.kind_of(text, asked), log_path)
    except (Exception, SystemExit):
        return None
    return decision if decision in ("ops-data", "ops-content") else None


def tag_kind(root, job_id: str) -> str | None:
    """The job's ops kind (`ops-data` or `ops-content`), else None (a code job). A feature.md `Kind:` line wins with no
    Jev call and is stored on the board job when it differs: an ops line returns it; an edit-* or knowledge line returns
    None. Else a stored ops kind. Else, with a `Lane:` line in feature.md, None with no Jev call (job 2189). Else
    jev_ops_kind over feature.md (cached in jev.log); a Jev-sorted `ops-data` with no `Run: ` line in feature.md is
    None, and so is a Jev-sorted `ops-content` that names a repo file path (a repo doc edit is code). A Jev answer is not stored: New job's `B set` does that. Never raises on a Jev
    problem. Call it outside the board lock."""
    job = find(read_board(root), check_id(job_id))
    folder = Path(root) / "jobs" / job_id
    try:
        text = (folder / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    line = ops_kind(text)
    if line:
        if job.get("kind") != line:
            with locked_board(root) as board:
                find(board, job_id)["kind"] = line
        return line
    if OTHER_KIND_RE.search(text):
        return None
    if job.get("kind") in ("ops-data", "ops-content"):
        return job["kind"]
    if not text.strip():
        return None
    if LANE_LINE_RE.search(text):
        return None
    kind = jev_ops_kind(text, folder / "jev.log")
    if kind == "ops-data" and not RUN_LINE_RE.search(text) or kind == "ops-content" and REPO_FILE_RE.search(text):
        return None
    return kind


def cmd_ops_kind(root, job_id: str) -> str:
    """ops-kind: tag_kind as a word, `ops-data`, `ops-content` or `none`."""
    return tag_kind(root, check_id(job_id)) or "none"


def runs_on_main(root) -> bool:
    """True when root/project.md has the line `- Runs on: main`: every job of the project stays on this Mac."""
    try:
        return bool(RUNS_ON_MAIN_RE.search((Path(root) / "project.md").read_text(errors="replace")))
    except OSError:
        return False


# ready: the shop Mac has the project's own Postgres; tunnel <port>: serve.py shop_tunnel_tick forwards this Mac's port there (job 2275)
SHOP_DATABASE_RE = re.compile(r"^- Shop database:[ \t]*(?:ready|tunnel[ \t]+(\d{1,5}))[ \t]*$", re.M)


def shop_tunnel_port(root) -> int | None:
    """The <port> (1-65535) of root/project.md's `- Shop database: tunnel <port>` line, else None."""
    try:
        m = SHOP_DATABASE_RE.search((Path(root) / "project.md").read_text(errors="replace"))
    except OSError:
        return None
    port = int(m.group(1)) if m and m.group(1) else 0
    return port if 0 < port < 65536 else None


def shop_tunnel_path(port: int, alias: str) -> Path:
    """shop-tunnel-<port>-<alias>.json beside shop-room.json: serve.py shop_tunnel_tick's marker, rewritten each tick
    its `ssh <alias> -R <port>` tunnel to that shop worker is still up (jobs 2275, 2278: one per worker)."""
    return registry_path().parent / f"shop-tunnel-{port}-{alias}.json"


def shop_tunnel_fresh(port: int, alias: str | None = None) -> bool:
    """True when shop_tunnel_path(port, alias) holds an "at" at most SHOP_ROOM_TTL seconds old; with alias None, when
    any worker's shop-tunnel-<port>-*.json does. A missing, stale or malformed file is False; so is any read under
    unittest with the registry not moved (SCRUM_REGISTRY unset)."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_REGISTRY"):
        return False
    paths = [shop_tunnel_path(port, alias)] if alias is not None else registry_path().parent.glob(f"shop-tunnel-{port}-*.json")
    for path in paths:
        try:
            if abs(time.time() - float(json.loads(path.read_text())["at"])) <= SHOP_ROOM_TTL:
                return True
        except (OSError, ValueError, TypeError, KeyError):
            pass
    return False


BASE_BRANCH_RE = re.compile(r"^- Base branch: *(\S*)[ \t]*$", re.M)


def base_branch(root) -> str | None:
    """The project's `- Base branch:` value from project.md (as lanes/newjob.md step 2 reads it), or None when the line
    is missing, blank or not `^[A-Za-z0-9._/-]+$`."""
    try:
        m = BASE_BRANCH_RE.search((Path(root) / "project.md").read_text(errors="replace"))
    except OSError:
        return None
    return m.group(1) if m and re.fullmatch(r"[A-Za-z0-9._/-]+", m.group(1)) else None


def shop_project_excluded(root, shop=False, tunnel=False, offload=False) -> bool:
    """A project the shop never runs: names docker (any case), marks a
    no-git project (no_git: `- Git: none`) or has `- Runs on: main` (runs_on_main). With shop=True (shop_room and
    shop_tick only, never the cloud offload) a `- Shop database: ready` line skips the docker test, and so does a
    `- Shop database: tunnel <port>` line while shop_tunnel_fresh(port), any worker's (jobs 2275, 2278), or always with tunnel=True
    (serve.py shop_tunnel_tick asking whether to open that tunnel). offload=True (serve.py offload_tick) also refuses a
    `- Base branch:` line: only the shop clone checks out the base branch (job 2949)."""
    try:
        profile = (Path(root) / "project.md").read_text(errors="replace")
    except OSError:
        profile = ""
    db = SHOP_DATABASE_RE.search(profile) if shop else None
    db_ready = bool(db) and (db.group(1) is None or tunnel or shop_tunnel_fresh(int(db.group(1))))
    return bool((offload and re.search(r"^- Base branch:", profile, re.M))  # the cloud offload still opens its PR against the default branch; the shop clone checks out the base branch
                or ("docker" in profile.lower() and not db_ready)  # docker: as docker_projects reads it
                or NO_GIT_RE.search(profile) or RUNS_ON_MAIN_RE.search(profile))


def shop_room_workers() -> list:
    """The workers shop-room.json lists when it is at most SHOP_ROOM_TTL seconds old, else []. A missing, stale or
    malformed file is []; so is any read under unittest with the registry not moved (SCRUM_REGISTRY unset)."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_REGISTRY"):
        return []
    try:
        room = json.loads(shop_room_path().read_text())
        fresh = abs(time.time() - float(room["at"])) <= SHOP_ROOM_TTL  # abs: a clock stepped back is not "fresh forever"
        workers = room["workers"]
    except (OSError, ValueError, TypeError, KeyError):
        return []
    return list(workers) if fresh and isinstance(workers, list) else []


def shop_room(root) -> bool:
    """True when shop_room_workers() lists a worker and the project is not shop_project_excluded(shop=True)."""
    return bool(shop_room_workers()) and not shop_project_excluded(root, shop=True)


DIGEST_PROPOSALS_RE = re.compile(r"digests/\d+/proposals\.json")  # cloud.md expands these; shop dispatch does not
SHOP_SIMPLE_HELD_SECS = 900  # seconds this Mac's gates hold a simple job before the shop may take it (job 1246; 2 h until job 2246)
SHOP_SIMPLE_MEM_HELD_SECS = 900  # the same for a swap or vm_pressure hold (job 1518)
PULSE_FRESH_SECS = 600  # simple_item_held: a pulse.log newer than this still shows the guard now
SHOP_MEM_GATES = frozenset({"swap", "vm_pressure"})  # gate heads SHOP_SIMPLE_MEM_HELD_SECS applies to


def simple_item_held(now=None) -> bool:
    """Job 2691: this Mac's own auto claim has been held by its guard long enough for the shop to take a simple backlog
    ITEM, as shop_excluded does for a simple job. The newest pulse.log line (within PULSE_FRESH_SECS of now) must carry
    a non-empty `guard` (what item-status prints); the hold began at the first line of the unbroken run of guarded lines
    ending there, and counts once over SHOP_SIMPLE_HELD_SECS, or SHOP_SIMPLE_MEM_HELD_SECS when the newest guard names
    a SHOP_MEM_GATES head (swap or vm_pressure). A missing, empty or stale log, or a clear newest line: False."""
    now = time.time() if now is None else now
    since = last = None
    for d in reversed(_json_lines(pulse_path())):
        t = d.get("t")
        if type(t) not in (int, float):
            continue
        guard = d.get("guard")
        if not (isinstance(guard, str) and guard):
            break
        if last is None:
            last = d
        since = t
    if last is None or now - last["t"] > PULSE_FRESH_SECS:
        return False
    mem = any(g in last["guard"] for g in SHOP_MEM_GATES)
    return now - since > (SHOP_SIMPLE_MEM_HELD_SECS if mem else SHOP_SIMPLE_HELD_SECS)


def shop_never(root, job: dict, feature: str) -> str | None:
    """Why shop_excluded always refuses the job, with no hold that can end: its feature.md text `feature` names a
    digest's proposals.json, it needs_live_chat (job 3290), or it is a task job (job_lane task: the Lilguy lane, job
    2976). None for none of these."""
    if DIGEST_PROPOSALS_RE.search(feature):
        return "it expands a digest's proposals"
    if needs_live_chat(feature):
        return "it asks Trevor questions one at a time"
    return "task jobs run only here" if job_lane(root, job) == "task" else None


def job_text(root, job_id: str) -> str:
    """The job's feature.md plus spec.md, "" for a missing one: what tag_runs_on reads main-only terms from."""
    files = (Path(root) / "jobs" / job_id / name for name in ("feature.md", "spec.md"))
    return "\n\n".join(f.read_text(encoding="utf-8", errors="replace") for f in files if f.is_file())


def main_only_term(text: str) -> str | None:
    """The first main_only_terms() term `text` names (names_main_only), else None."""
    return next((t for t in main_only_terms() if names_main_only(text, [t])), None)


def pin_main_only(root, job_id: str) -> None:
    """Store runs_on main on an untagged job whose text names a main-only term (job 3106), with no Jev call: serve.py's
    urgency Now add calls it before any shop pass, so the reply's "Main Mac only" is what dispatch then does."""
    if not main_only_term(job_text(root, job_id)):
        return
    with locked_board(root) as board:
        job = find(board, job_id)
        if stored_runs_on(root, job) is None:
            job["runs_on"] = "main"


def main_only_reason(root, job_id: str) -> str | None:
    """Why only this Mac can run the job (job 3106), by the checks shop dispatch applies, else None: a project the shop
    does not take (shop_project_excluded), a job shop_excluded refuses for good (shop_never), a `Runs on: main` tag, an
    edit kind. A job tagged main whose text names a main_only_terms() term gives that term as the why. Never asks Jev
    and never writes, so it is safe on a board build; an untagged job reads None even when it names a term, as dispatch
    asks Jev, which may send it to the shop (pin_main_only tags an urgent add first)."""
    jobs = read_board(root)["jobs"]
    job = find({"jobs": jobs}, check_id(job_id))
    path = Path(root) / "jobs" / job_id / "feature.md"
    feature = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    if shop_project_excluded(root, shop=True, tunnel=True):
        return "the shop Mac does not take this project"
    if shop_excluded(root, job, jobs) and (why := shop_never(root, job, feature)):
        return why
    tag = stored_runs_on(root, job)
    if tag in (None, "main") and edit_kind(feature):
        return "edit jobs drive apps on this Mac"
    if tag != "main":
        return None
    term = main_only_term(job_text(root, job_id))
    return f"it needs {term}, which the shop Mac cannot run" if term else "it is marked Runs on: main"


def shop_excluded(root, job: dict, jobs: list) -> bool:
    """A job shop dispatch never takes: a feature.md naming a digest proposals.json or one that needs_live_chat, or
    a task job (job_lane task: the Lilguy lane), always; or, unless it is a
    quick job (quick_job, job 3106), simple as the local
    simple route takes it (board lane, `Lane: simple` anywhere in feature.md, or simple-fit.json fit true with no parent
    or a Run-all parent) unless this Mac's gates have held it long enough: its queue-gates.txt names a gate and a gate
    head's "held" seconds in current-gates.json (note_current_gate, job 1485), summed over the swap and vm_pressure heads
    that queue-gates.txt names, are over SHOP_SIMPLE_MEM_HELD_SECS, or summed over every head are over
    SHOP_SIMPLE_HELD_SECS (jobs 1246, 1518, 1858: a hold split across many heads still counts; job 1926: the memory
    sum is at least the wall-clock seconds since the earliest well-formed "spans" start of those heads, as
    note_current_gate leaves gaps over GATE_HELD_GAP_SECS out of "held"; play_queued
    and updatedAt never count, as later board writes push them forward; a missing or empty file, or a missing,
    malformed or non-positive held, keeps it excluded). cmd_ready never leaves an excluded job to the shop."""
    folder = Path(root) / "jobs" / job["id"]
    try:
        feature = (folder / "feature.md").read_text(errors="replace")
    except OSError:
        feature = ""  # dispatched, then failed as a step: the claim is put back
    if shop_never(root, job, feature):
        return True
    if quick_job(root, job):  # job 3106: the shop's reserved slot takes it at once, with no hold on this Mac first
        return False
    runall = not job.get("parent") or next((j.get("lane") for j in jobs if j["id"] == job["parent"]), None) == "runall"
    if not (job_lane(root, job) == "simple" or header_in(feature, "Lane", LANES) == "simple"  # a pinned header Lane (legacy lilguy = simple), never prose
            or runall and _health_file(fit_file(folder), dict).get("fit") is True):
        return False
    try:
        gates = (folder / "queue-gates.txt").read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        gates = []
    mem = SHOP_MEM_GATES & {g.split("(", 1)[0] for g in gates}
    total = mem_total = 0
    starts = []  # job 1926: span starts of the named memory heads, for the wall-clock hold
    for head, rec in _health_file(folder / CURRENT_GATES, dict).items():
        held = rec.get("held") if isinstance(rec, dict) else None
        if type(held) in (int, float) and held > 0:
            total += held
            mem_total += held if head in mem else 0
        spans = rec.get("spans") if isinstance(rec, dict) and head in mem else None
        if isinstance(spans, list):
            starts += [sp[0] for sp in spans if isinstance(sp, list) and len(sp) == 2
                       and all(type(v) in (int, float) for v in sp) and sp[0] > 0]
    if starts:
        mem_total = max(mem_total, time.time() - min(starts))
    if gates and (total > SHOP_SIMPLE_HELD_SECS or mem_total > SHOP_SIMPLE_MEM_HELD_SECS):
        return False
    return True


def fit_file(folder: Path) -> Path:
    """The job folder's simple-fit verdict file: simple-fit.json, else the file written before job 2976 (legacy lilguy = simple),
    else simple-fit.json (the path cmd_simple_fit writes)."""
    new, old = Path(folder) / "simple-fit.json", Path(folder) / "lilguy-fit.json"  # legacy lilguy = simple
    return old if not new.exists() and old.exists() else new


def cmd_simple_fit(root, job_id: str) -> dict:
    """The _simple_verdict, also written to jobs/<id>/simple-fit.json when that folder exists (process-health reads it)."""
    verdict = _simple_verdict(root, job_id)
    folder = Path(root) / "jobs" / job_id
    hand_off = None
    if verdict["fit"] and not os.environ.get("SCRUM_SPAWN") and not on_worker():  # job 1261: a hand-started job builds headless on the Orchestrator model, not in Trevor's Opus session; job 3121: never on a worker, whose `B spawn` would start an untracked session
        if find(read_board(root), check_id(job_id)).get("started_by") == "hand":
            hand_off = f"B spawn {job_id} start"
            cmd_set(root, job_id, ["lane=simple"])  # spawn() keeps CLAUDE.md only for a simple-lane job
    if folder.is_dir():
        out = folder / "simple-fit.json"
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        if isinstance(old, dict) and old.get("fit") is False and verdict["why"].startswith("already on "):
            return verdict  # the first refusal is the cause; a re-run after promotion must not hide it
        feature = folder / "feature.md"
        text = _request_text(feature.read_text(encoding="utf-8", errors="replace")) if feature.is_file() else ""
        parent = re.search(r"[ \t]\(from (\d+-[\w-]+)\)\s*\Z", feature.read_text(encoding="utf-8", errors="replace")) if feature.is_file() else None
        pts = _job_points(root, job_id)
        raw = _jev_model(folder) or {}
        files, lines = simple_estimate(text, Path(root).parent)
        hard = SIMPLE_HARD_STOP_RE.search(text)
        _write_json(out, {**verdict, "parent": parent[1] if parent else None, "points": pts,
                          "hard_stop": hard[0] if hard else None, "estimate": {"files": files, "lines": lines},
                          "jev": {"score": raw.get("score"), "confidence": raw.get("confidence")} if raw else None})
    return {**verdict, "hand off": hand_off} if hand_off else verdict


def _job_points(root, job_id: str, items=None) -> int | None:
    """The job's points: its backlog item's, else feature.md's header `Points:` line (job 1586: a shop run's throwaway
    board has no backlog item naming the job; the claim wrote the points there). `items` (read_backlog(root)[1], job
    2323) is read in place of backlog.md, so a caller asking per job parses it once."""
    item = next((i for i in (read_backlog(root)[1] if items is None else items) if i["job"] == job_id), None)
    if item and item["points"] is not None:
        return item["points"]
    got = header_value(Path(root) / "jobs" / job_id / "feature.md", "Points", tuple(map(str, FIB)))
    return int(got) if got else None


def _simple_verdict(root, job_id: str) -> dict:
    """{"fit", "why"}: a job already on another lane never fits, nor one whose feature.md needs_live_chat (adds
    "live_chat": True), nor one whose feature.md or spec.md names a repo-relative `.claude/` path (CLAUDE_DIR_RE),
    nor one whose feature.md names an is_outside_claude_path file or asks Trevor a question (ASK_TREVOR_RE)
    with no `## Q&A`; then a feature.md header `Lane:` line decides (simple
    fits, any other lane doesn't); then a request starting `Critical:` refuses; then a SIMPLE_HARD_STOP_RE word in feature.md, or a simple_estimate over
    SIMPLE_MAX_LINES / SIMPLE_MAX_FILES, refuses; else fit when tiny by 1 backlog point, by Jev, by naming a file, by 2
    backlog points, or, naming no file, by a copy_from_literals literal that 1 to SIMPLE_MAX_FILES repo files hold."""
    job = find(read_board(root), check_id(job_id))
    lane = job.get("lane")
    if lane and lane != "simple":
        return {"fit": False, "why": f"already on {lane} lane"}
    folder = Path(root) / "jobs" / job_id
    feature = folder / "feature.md"
    raw_feature = feature.read_text(encoding="utf-8", errors="replace") if feature.is_file() else ""
    if needs_live_chat(raw_feature):  # job 3290: New job parks it for a Terminal window before any agent
        return {"fit": False, "why": "feature.md asks Trevor questions one at a time", "live_chat": True}
    for f in (feature, folder / "spec.md"):
        if f.is_file() and CLAUDE_DIR_RE.search(f.read_text(encoding="utf-8", errors="replace")):
            return {"fit": False, "why": "names a .claude/ path"}
    text = _request_text(raw_feature)
    if names_outside_claude_path(text, Path(root).resolve().parent):
        return {"fit": False, "why": "names a ~/.claude file outside the repo"}
    if ASK_TREVOR_RE.search(text) and not re.search(r"^## Q&A", raw_feature, re.M):  # Simple scrum has no spec step to stop at
        return {"fit": False, "why": "feature.md asks Trevor a question first"}
    if pinned := header_value(feature, "Lane", LANES):
        return {"fit": pinned == "simple", "why": f"feature.md Lane: {pinned}"}
    if text.lstrip().startswith("Critical:"):  # job 2962: a security fix ships its cross-shop test (5 of 5 were promoted)
        return {"fit": False, "why": "request starts Critical:"}
    if m := SIMPLE_HARD_STOP_RE.search(text):
        return {"fit": False, "why": f"hard-stop word {m[0]!r} in feature.md"}
    files, lines = simple_estimate(text, Path(root).parent)
    if lines > SIMPLE_MAX_LINES or files > SIMPLE_MAX_FILES:
        return {"fit": False, "why": f"estimate over simple limits: about {lines} added lines in {files} files "
                                     f"(limits {SIMPLE_MAX_LINES} lines, {SIMPLE_MAX_FILES} files)"}
    pts = _job_points(root, job_id)
    if pts == 1:
        return {"fit": True, "why": "backlog item is 1 point"}
    raw = _jev_model(folder) or {}
    score, conf = raw.get("score"), raw.get("confidence")
    if is_num(score) and is_num(conf) and score < SIMPLE_JEV_MAX_SCORE and conf >= SIMPLE_JEV_MIN_CONFIDENCE:
        return {"fit": True, "why": f"Jev score {score} at confidence {conf}"}
    if files and not (pts is not None and pts >= 5):  # job 2225: a 5-point item naming files built +66 (job 2211)
        return {"fit": True, "why": f"names {files} file(s), estimate about {lines} added lines"}
    if pts == 2:  # the estimate is within the limits here: an over-limit one was refused above
        return {"fit": True, "why": "backlog item is 2 points, estimate within simple limits"}
    lits = copy_from_literals(text)  # names no file here: a named one fit above
    held = copy_literal_files(lits, root)
    quoted = ", ".join(map(repr, lits))
    if held and held <= SIMPLE_MAX_FILES:
        return {"fit": True, "why": f"names no file; changes {quoted}, held by {held} repo file(s)"}
    pts = f"{pts} points" if pts else "no points"
    jev = f"Jev score {score} at confidence {conf}" if raw else "no Jev model answer"
    copy = f", {quoted} in {held} files" if held is not None else ""
    return {"fit": False, "why": f"not tiny: {pts}, {jev}{copy}"}


# --- move-ratio: SKILL.md Review gives reviewers MOVE_ONLY=yes when nearly every added line is a verbatim move.
# Colours are pinned so the user's git config can't change what is parsed; the meta colour keeps `+++` headers apart.
MOVE_COLORS = ("color.diff.new=green", "color.diff.newMoved=bold cyan", "color.diff.meta=bold")
NEW_SGR, MOVED_SGR = b"\x1b[32m+", b"\x1b[1;36m+"


def cmd_move_ratio(root: Path, job_id: str) -> dict:
    """{"added", "moved", "ratio"} for the job worktree's BASE...HEAD diff (ratio = moved / added, 2 decimals, 0.0 when
    nothing is added); else {"ok": False, "error"}."""
    try:
        job = find(read_board(root), check_id(job_id))
        wt, base = job.get("worktree"), job.get("base")
        if not wt or not base:
            raise ValueError(f"job has no {'worktree' if not wt else 'base'} on the board")
        if base.startswith("-"):
            raise ValueError(f"bad base {base!r}")
        pins = [a for c in MOVE_COLORS for a in ("-c", c)]
        out = _git(wt, *pins, "diff", "--no-ext-diff", "--color=always", "--color-moved=plain", "--color-moved-ws=no", f"{base}...HEAD", "--")
        added = moved = 0
        for line in out.splitlines():
            if line.startswith(MOVED_SGR):
                added, moved = added + 1, moved + 1
            elif line.startswith(NEW_SGR):
                added += 1
        return {"added": added, "moved": moved, "ratio": round(moved / added, 2) if added else 0.0}
    except (ValueError, OSError, SystemExit, subprocess.SubprocessError) as e:
        return {"ok": False, "error": str(e)}


# --- one-way-doors: the Check gate's block on an unnamed send, charge, hard delete or publish (lanes/newjob.md) ---
ONE_WAY_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
DELETE_WORD_RE = re.compile(r"\bdelet(?:e|es|ed|ing|ion)\b", re.I)


def _alternatives(pattern):
    """The top-level `|` alternatives of a regex (a `|` inside (...) or [...] or escaped stays in its alternative)."""
    out, cur, depth, cls, esc = [], "", 0, False, False
    for ch in pattern:
        if esc:
            cur, esc = cur + ch, False
            continue
        if ch == "\\":
            esc = True
        elif cls:
            cls = ch != "]"
        elif ch == "[":
            cls = True
        elif ch in "()":
            depth += 1 if ch == "(" else -1
        elif ch == "|" and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    return [a for a in out + [cur] if a]


def _door_named(alt, matched, feature):
    """True when feature.md (lowercased) names the door: the alternative as written or unescaped, its first alphabetic
    token of 3+ letters (`[...]` groups and `(?...)` openers stripped first, so `[Pp]ublish` is `publish`, never `pp`),
    or, for a hard delete (the matched text holds `delete` or `drop`), any form of the word delete."""
    bare = re.sub(r"\(\?[:=!<>A-Za-z]*", " ", re.sub(r"(?<!\\)\[[^\]]*\]", " ", alt))
    plain = re.sub(r"\\(.)", r"\1", re.sub(r"\\[A-Za-z]", " ", bare))
    plain = " ".join(re.sub(r"[()\[\]{}?*+^$|]", " ", plain).split()).lower()
    token = m[0].lower() if (m := re.search(r"[A-Za-z]{3,}", plain)) else ""
    if any(t and t in feature for t in (alt.lower(), plain, token)):
        return True
    return bool(re.search(r"delete|drop", matched, re.I)) and bool(DELETE_WORD_RE.search(feature))


def one_way_door_hits(wt, base: str, patterns, feature: str) -> dict:
    """{"hits": [{"path","line","lineno","pattern","named"}], "unnamed": [...]} for the added lines of `git diff
    base...HEAD` in wt that match one of the `patterns` regexes (case-insensitive), test files (is_test_path) and .md
    files skipped; `pattern` is the matching top-level alternative and `named` is _door_named against feature.md's text.
    One hit per added line (the first pattern that matches). SystemExit on a bad base, a bad regex or an unreadable diff."""
    if base.startswith("-"):
        raise SystemExit(f"one-way-doors: base {base!r} starts with '-'")
    alts = []
    for p in patterns or ():
        for a in _alternatives(p):
            try:
                alts.append((a, re.compile(a, re.I)))
            except re.error as e:
                raise SystemExit(f"one-way-doors: bad regex {a!r} on project.md's One way doors line: {e}")
    hits = []
    if not alts:
        return {"hits": hits, "unnamed": []}
    try:
        out = _git(wt, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-color", "--no-renames", "-U0",
                   "--src-prefix=a/", "--dst-prefix=b/", f"{base}...HEAD", "--").decode(errors="replace")
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        raise SystemExit(f"one-way-doors: cannot read the diff {base}...HEAD in {wt}: {e}")
    feature = feature.lower()
    path, lineno, header = None, 0, True
    for line in out.splitlines():
        if line.startswith("diff --git "):
            path, header = None, True
        elif header and line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif m := ONE_WAY_HUNK_RE.match(line):
            header, lineno = False, int(m[1])
        elif not header and line.startswith("+"):
            text = line[1:]
            if path and not is_test_path(path) and not path.lower().endswith(".md"):
                for a, rx in alts:
                    if mt := rx.search(text):
                        hits.append({"path": path, "line": text.strip(), "lineno": lineno, "pattern": a,
                                     "named": _door_named(a, mt[0], feature)})
                        break
            lineno += 1
    return {"hits": hits, "unnamed": [h for h in hits if not h["named"]]}


def cmd_one_way_doors(root, job_id) -> dict:
    """one_way_door_hits for the job's worktree and base, with project.md's `- One way doors:` regexes (_project_list:
    no line or `none` scans nothing) and jobs/<id>/feature.md (missing: every hit is unnamed)."""
    job = worktree_job(root, job_id)
    try:
        project = (Path(root) / "project.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        project = ""
    try:
        feature = (Path(root) / "jobs" / job["id"] / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        feature = ""
    return one_way_door_hits(job["worktree"], job["base"], _project_list(project, "One way doors"), feature)


# --- skip-markers: the Check gate's block on a test skip or lint/type silencer the job did not ask for (job 2333) ---
SKIP_MARKERS = ("test.skip", "it.skip", "test.fixme", "@ts-ignore", "@ts-expect-error", "eslint-disable")


def cmd_skip_markers(root, job_id) -> dict:
    """{"found": [{"file", "line", "marker"}]}: every SKIP_MARKERS string (a substring, so eslint-disable-next-line counts)
    on an added line of `git diff base...HEAD` in the job's worktree, test files included, minus each marker whose exact
    string jobs/<id>/feature.md or spec.md holds. {"found": [], "unreadable": true} when the worktree, base or diff can't
    be read; SystemExit for a job not on the board."""
    job = find(read_board(root), check_id(job_id))
    wt, base = job.get("worktree"), job.get("base")
    if not wt or not base or base.startswith("-"):
        return {"found": [], "unreadable": True}
    try:
        out = _git(wt, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-color", "--no-renames", "-U0",
                   "--src-prefix=a/", "--dst-prefix=b/", f"{base}...HEAD", "--").decode(errors="replace")
    except (ValueError, OSError, subprocess.SubprocessError):
        return {"found": [], "unreadable": True}
    asked = ""
    for name in ("feature.md", "spec.md"):
        try:
            asked += (Path(root) / "jobs" / job["id"] / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    markers = [m for m in SKIP_MARKERS if m not in asked]
    found, path, lineno, header = [], None, 0, True
    for line in out.splitlines():
        if line.startswith("diff --git "):
            path, header = None, True
        elif header and line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif m := ONE_WAY_HUNK_RE.match(line):
            header, lineno = False, int(m[1])
        elif not header and line.startswith("+"):
            found += [{"file": path, "line": lineno, "marker": k} for k in markers if path and k in line[1:]]
            lineno += 1
    return {"found": found}

# --- build-criteria: the Check gate's check that build.md answers every spec.md acceptance criterion (job 2369) ---
CRITERION_RE = re.compile(r"^\s*(\d+)\.\s+(.*)$")


def _numbered(text, heading):
    """{n: line} for the numbered items of a `## <heading>` section (first line of each number wins)."""
    out = {}
    for line in (md_section(text or "", heading) or "").splitlines():
        if (m := CRITERION_RE.match(line)) and int(m[1]) not in out:
            out[int(m[1])] = line
    return out


GREP_UNSAFE_RE = re.compile(r"[|;`]|\$\(")


def _grep_printed(line, wt):
    """Line count a spec criterion's lone backticked `grep ...` prints in wt, for a criterion saying `prints nothing`;
    None when the line is no such criterion or the grep can't run (no worktree, bad quoting, timeout): no verdict."""
    if "prints nothing" not in line or not wt or not Path(wt).is_dir():
        return None
    cmds = [c for c in re.findall(r"`([^`]+)`", line) if c.startswith("grep ")]
    if len(cmds) != 1 or GREP_UNSAFE_RE.search(cmds[0]):
        return None
    try:
        lex = shlex.shlex(cmds[0], posix=True)
        lex.whitespace_split = True
        lex.commenters = ""
        args = []
        for tok in lex:  # no shell runs the grep, so expand an unquoted glob argument here, relative to the worktree
            quoted = tok not in cmds[0].split()
            hits = [] if quoted or not re.search(r"[*?\[]", tok) or tok.startswith("-") else sorted(glob.glob(tok, root_dir=wt))
            args += hits or [tok]
        out = subprocess.run(args, cwd=wt, capture_output=True, text=True, errors="replace", timeout=60).stdout
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    return len([x for x in out.splitlines() if x.strip()])


def cmd_build_criteria(root, job_id) -> dict:
    """{"missing": [{"n", "why"}]}: each numbered item of spec.md's `## Acceptance criteria` with no same-numbered line in
    build.md's `## Acceptance criteria` (why "no build.md line"), whose line says `partial` ("partial"), or says `NOT RUN`
    with no double-quoted error, no `Test sign-in` and no `live` ("NOT RUN without a quoted error"), or whose spec line is a lone `grep` that `prints nothing`
    but prints in the job's worktree ("grep printed <k> lines"), plus {"n": "prompt growth", "why": <refusal text>} when
    prompt_growth_refusal says the branch grows a prompt .md file. SystemExit for a job not on the board."""
    job = find(read_board(root), check_id(job_id))
    folder = Path(root) / "jobs" / job["id"]

    def read(name):
        try:
            return (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    spec, build = _numbered(read("spec.md"), "Acceptance criteria"), _numbered(read("build.md"), "Acceptance criteria")
    missing = []
    for n in sorted(spec):
        line = build.get(n)
        if (k := _grep_printed(spec[n], job.get("worktree"))):
            why = f"grep printed {k} lines"
        elif line is None:
            why = "no build.md line"
        elif re.search(r"\bpartial\b", line, re.I):
            why = "partial"
        elif re.search(r"NOT RUN", line) and not re.search(r'"[^"]+"|Test sign-in|\blive\b', line):
            why = "NOT RUN without a quoted error"
        else:
            continue
        missing.append({"n": n, "why": why})
    if (growth := prompt_growth_refusal(folder, job)):
        missing.append({"n": "prompt growth", "why": growth})
    return {"missing": missing}


# --- artifacts: what a cloud job may push to scrum-artifacts/<id> (SKILL.md Cloud lane); files are left out whole ---
ARTIFACT_MAX = 1024 * 1024
SKIPPED = "skipped-secrets.txt"
SECRET_RES = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"(?<![A-Za-z0-9_-])(?:sk-|ghp_|gho_|ghs_|github_pat_|xox[abprs]-)[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}"),
    re.compile(r"postgres(?:ql)?://[^\s:/@]+:[^\s/@]+@"),
    re.compile(r"^[ \t]*(?:export[ \t]+)?[A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|KEY)[A-Z0-9_]*[ \t]*=[ \t]*\S", re.M),
)


def secret_filter(text):
    """True when text holds something that looks like a credential (private key, API token, DB URL, NAME=secret line)."""
    return any(r.search(text) for r in SECRET_RES)


COST_FILE = "cost.json"


def write_cost_json(root, job_id):
    """jobs/<id>/cost.json on a machine that is not the home Mac: {"host", "rows": [{ts, model, <TOKEN_KEYS>}]}, this
    Mac's transcript tokens for the job summed per model and UTC day, so transcript_tokens at home can add them
    (job 2622). Nothing is written when no transcript here belongs to the job."""
    now_ts = time.time()
    sums, repo = {}, Path(root).resolve().parent
    mine = {n for n, p in projects().items() if p.resolve() == repo}
    tools, images, peak, paths = {}, 0, 0, []
    for r in transcript_tokens(0, now_ts + 1):
        if r["job"] == job_id and r["project"] in mine:
            peak = max(peak, r["input_tokens"] + r["cache_read_input_tokens"])  # one turn's context, never a sum
            if r["transcript"] not in paths:
                paths.append(r["transcript"])
            day = int(r["ts"] // 86400 * 86400)
            row = sums.setdefault((day, r["model"]), {"ts": r["ts"], "model": r["model"], **dict.fromkeys(TOKEN_KEYS, 0)})
            row["ts"] = min(row["ts"], r["ts"])
            for k in TOKEN_KEYS:
                row[k] += r[k]
    for p in paths:
        names, n = transcript_tools(p)
        images += n
        for k, v in names.items():
            tools[k] = tools.get(k, 0) + v
    if sums:
        (Path(root) / "jobs" / job_id / COST_FILE).write_text(
            json.dumps({"host": this_host(), "rows": list(sums.values()), "tools": tools, "image_reads": images,
                        "peak_context": peak}), encoding="utf-8")


def cmd_artifacts(root, job_id):
    """Paths (relative to root) of the job's files that are safe to push; every other file is named in skipped-secrets.txt."""
    folder = Path(root) / "jobs" / check_id(job_id)
    if not folder.is_dir():
        raise SystemExit(f"no job folder {folder}")
    if on_worker():
        write_cost_json(root, job_id)
    ok, skipped = [], []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames.sort()
        for name in sorted(filenames) + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            p = Path(dirpath) / name
            rel = p.relative_to(folder).as_posix()
            if rel == SKIPPED:
                continue
            try:
                if p.is_symlink() or not p.is_file() or p.stat().st_size >= ARTIFACT_MAX:
                    raise ValueError
                text = p.read_bytes().decode("utf-8")
            except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
                skipped.append(rel)
                continue
            (skipped if secret_filter(text) else ok).append(rel)
    listing = folder / SKIPPED
    if listing.is_symlink():  # never write through a link out of the job folder
        listing.unlink()
    if skipped:
        body = "".join(f"{r}\n" for r in skipped)
        listing.write_text(body, encoding="utf-8")
        if not secret_filter(body):
            ok.append(SKIPPED)
    elif listing.exists():
        listing.unlink()
    return [f"jobs/{job_id}/{r}" for r in ok]


# --- triage: scrum-triager writes triage/<NNN>/plan.json; triage-apply turns it into backlog edits under the lock ---
TRIAGE_RE = DIGEST_RE


def cmd_triage_start(root):
    with locked_board(root):
        n = sum(not i["done"] for i in read_backlog(root)[1])
        return {"id": claim_folder(Path(root) / "triage"), "open": n} if n else {"id": None, "open": 0}


def retire_blocker(board: dict, item: dict, reason: str, items: list) -> str | None:
    """Why a triage retire of an open item must be refused, or None. The cited jobs are the board jobs the reason names
    (full id, or number after `job`/`jobs`), the → job of each closed line with the item's text, and any job whose
    `requeued` is the item's item_key. Refused when there is at least one and every one is aborted without evidence: its
    reason is not `obsolete:`/`looks already fixed:`, or the item is Trevor self-text (job 1511)."""
    jobs = [j for j in board.get("jobs") or [] if isinstance(j, dict) and j.get("id")]
    full = {t.rstrip("-") for t in re.findall(r"\d{3,}-[a-z0-9-]+", reason)}
    named, key = job_refs(reason), item_key(item)
    closed = {i["job"] for i in items if i["done"] and i["job"] and i["text"] == item["text"]}
    cited = [j for j in jobs if j["id"] in full or names_job(named, j["id"]) or j["id"] in closed or j.get("requeued") == key]
    evidence = tuple(p for p in CLOUD_SELF_ABORT if p != "requeue:")
    self_text = "trevor self-text" in item["text"].lower()
    bare = lambda j: j.get("stage") == "aborted" and (self_text or not str(j.get("reason") or "").startswith(evidence))
    if cited and all(map(bare, cited)):
        return f"cites only aborted job(s) {', '.join(j['id'] for j in cited)}; left open"
    return None


def cmd_triage_apply(root, triage_id):
    """Merge, retire, move to manual-checks.md and estimate open items by exact text, then add dependencies. Merges
    rewrite needs references to the merged item; retires and manual moves drop them. Stale, reused or bad entries are
    skipped and reported."""
    d = Path(root) / "triage" / str(triage_id)
    if not TRIAGE_RE.fullmatch(str(triage_id)) or not d.is_dir():
        raise SystemExit(f"no triage {triage_id!r}")
    try:
        plan = json.loads((d / "plan.json").read_text())
    except (OSError, ValueError) as e:
        raise SystemExit(f"triage {triage_id}: plan.json is missing or not JSON ({e}); backlog.md was not touched")
    if not isinstance(plan, dict) or any(not isinstance(plan.get(k) or [], list)
                                         for k in ("merge", "retire", "manual", "estimate", "depends")):
        raise SystemExit(f"triage {triage_id}: plan.json must be an object of merge/retire/manual/estimate/depends lists; "
                         "backlog.md was not touched")
    report = {"Merged": [], "Retired": [], "Manual": [], "Estimated": [], "Depends": [], "Skipped": []}
    manual = []  # texts moved to manual-checks.md
    consumed, merged = [], []  # items merged, retired or moved to manual; the new merged items
    gone = lambda text: format_item({"done": True, "points": None, "text": text, "job": None, "why": None})
    with locked_board(root):
        lines, items = read_backlog(root)
        was = {i["index"]: (i["id"], list(i["needs"])) for i in items}
        used, before = set(), {}  # item indexes already consumed; line number -> merged items inserted above it
        remap, dropped = {}, set()  # id of a merged-away item -> its merged item; ids of retired and manual items

        def claim(texts):
            """The open item for each text (first free one wins), or (None, cause)."""
            got = []
            for t in texts:
                match = [i for i in items if not i["done"] and i["text"] == t]
                free = [i for i in match if i["index"] not in used and i not in got]
                if not free:
                    return None, "already used by an earlier entry" if match else f'no open item has the text "{clean(t, ITEM_MAX)}"'
                got.append(free[0])
            return got, None

        for kind in ("merge", "retire", "manual", "estimate"):
            for e in plan.get(kind) or []:
                e = e if isinstance(e, dict) else {}
                texts = e.get("items") if kind == "merge" else [e.get("item")]
                texts = texts if isinstance(texts, list) else []
                label = f"{kind} " + " + ".join(f'"{clean(t, ITEM_MAX)}"' for t in texts)
                got, cause = (None, "a merge needs at least 2 items") if len(texts) < 2 and kind == "merge" else claim(texts)
                pts = e.get("points")
                pts = pts if type(pts) is int and pts in FIB else None  # bool and 5.0 are not points
                if got and kind == "merge" and not clean(e.get("text") or ""):
                    cause = "merged text is empty"
                elif got and kind == "merge" and len(clean(e["text"], None)) > ITEM_MAX:
                    cause = "merged text is over 2000 characters"
                elif got and kind in ("retire", "manual") and not clean(e.get("reason") or ""):
                    cause = "no reason given"
                elif got and kind == "retire" and (cause := retire_blocker(read_board(root), got[0], clean(e["reason"]), items)):
                    print(f'triage {triage_id}: kept open "{clean(got[0]["text"], ITEM_MAX)}" — '
                          f'{cause.removesuffix("; left open")}', file=sys.stderr)
                elif got and kind == "estimate" and got[0]["points"] is not None:
                    cause = "already pointed"
                elif got and kind == "estimate" and pts is None:
                    cause = f"points {e.get('points')!r} not in {', '.join(map(str, FIB))}"
                if cause:
                    report["Skipped"].append(f"- {label} — {cause}\n")
                    continue
                used.update(i["index"] for i in got)
                if kind != "estimate":
                    consumed.extend(got)
                why = clean(e.get("why") or "") or None
                if kind == "merge":
                    text = clean(e["text"], ITEM_MAX)
                    own = {i["id"] for i in got if i["id"]}
                    by = "t" if any(i["by"] == "t" for i in got) else "back" if any(i["by"] == "back" for i in got) else None
                    n = max((i["priority"] for i in got if i["priority"]), default=None)
                    item = {"done": False, "points": pts, "text": text, "job": None, "why": why, "id": None,
                            "priority": source_priority(by, n, critical=(by is None and n == 5), current=n),
                            "needs": list(dict.fromkeys(n for i in got for n in i["needs"] if n not in own)),
                            "setup": list(dict.fromkeys(st for i in got for st in i["setup"])),  # still waits on setup
                            "after": list(dict.fromkeys(a for i in got for a in i["after"])),  # and on other repos' jobs
                            "by": by}
                    merged.append(item)
                    remap.update((n, item) for n in own)
                    for i in got:
                        lines[i["line"]] = gone(i["text"]) + f" <!-- merged into triage {triage_id} -->"
                    before.setdefault(min(i["line"] for i in got), []).append(item)
                    report["Merged"].append(f"- {text}\n" + "".join(f"  - replaced: {i['text']}\n" for i in got))
                elif kind == "retire":
                    reason = clean(e["reason"])
                    lines[got[0]["line"]] = gone(got[0]["text"]) + f" <!-- retired: {reason} -->"
                    dropped.add(got[0]["id"])
                    report["Retired"].append(f"- {got[0]['text']} — {reason}\n")
                    if got[0]["by"] in ("t", "back"):  # Trevor's own item: he sees the retire in manual-checks.md too
                        manual.append(got[0]["text"])
                        report["Manual"].append(f"- {got[0]['text']} — retired, check: {reason}\n")
                elif kind == "manual":
                    reason = clean(e["reason"])
                    lines[got[0]["line"]] = gone(got[0]["text"]) + f" <!-- manual check: {reason} -->"
                    dropped.add(got[0]["id"])
                    reply = e.get("reply") if isinstance(e.get("reply"), str) else ""
                    mark = reply_marker(f"x {{reply: {reply.strip()}}}") if reply.strip() else None
                    manual.append(got[0]["text"] + (f" {{reply: {mark[0]}}}" if mark and not mark[1] else ""))
                    report["Manual"].append(f"- {got[0]['text']} — {reason}\n")
                else:
                    got[0].update(points=pts, why=why)
                    lines[got[0]["line"]] = format_item(got[0])
                    report["Estimated"].append(f"- [{pts}] {got[0]['text']}" + (f" — {why}" if why else "") + "\n")
        gone_idx = {i["index"] for i in consumed}
        live = [i for i in items if not i["done"] and i["index"] not in gone_idx] + merged  # the open items now
        ids = items + merged  # every id in backlog.md, for new_item_id

        def give_id(item):
            if not item["id"]:
                item["id"] = new_item_id(ids)
            return item["id"]

        for i in live:  # point references at the merged item, and forget retired and manual items
            needs = []
            for n in i["needs"]:
                if n in remap:
                    n = give_id(remap[n])
                if n not in dropped and n not in needs and n != i["id"]:
                    needs.append(n)
            i["needs"] = needs

        def reaches(start, goal):
            """True when goal is start or is among start's needs, followed through the open items."""
            seen, todo = set(), [start]
            while todo:
                cur = todo.pop()
                if cur is goal:
                    return True
                if id(cur) not in seen:
                    seen.add(id(cur))
                    todo.extend(o for n in cur["needs"] for o in live if o["id"] == n)
            return False

        for e in plan.get("depends") or []:
            e = e if isinstance(e, dict) else {}
            text = e.get("item") if isinstance(e.get("item"), str) else ""
            needs = [t for t in e.get("needs") if isinstance(t, str)] if isinstance(e.get("needs"), list) else []
            label = f'depends "{clean(text, ITEM_MAX)}" ← ' + (" + ".join(f'"{clean(t, ITEM_MAX)}"' for t in needs) or "nothing")
            find_open = lambda t: next((i for i in live if i["text"] == t), None)
            item, pre = find_open(text), [find_open(t) for t in needs]
            missing = next((t for t, p in zip(needs, pre) if p is None), None)
            if not needs:
                cause = "needs no prerequisites"
            elif item is None or missing is not None:
                cause = f'no open item has the text "{clean(text if item is None else missing, ITEM_MAX)}"'
            elif any(p is item for p in pre):
                cause = "an item cannot depend on itself"
            elif any(reaches(p, item) for p in pre):
                cause = "would close a dependency cycle"
            else:
                cause = None
            if cause:
                report["Skipped"].append(f"- {label} — {cause}\n")
                continue
            pre = [p for n, p in enumerate(pre) if all(p is not q for q in pre[:n])]
            for p in pre:
                if (n := give_id(p)) not in item["needs"]:
                    item["needs"].append(n)
            report["Depends"].append(f"- {item['text']} ← " + "; ".join(p["text"] for p in pre) + "\n")
        for i in live:
            if "index" in i and (i["id"], i["needs"]) != was[i["index"]]:
                lines[i["line"]] = format_item(i)
        write_backlog(root, [x for n, line in enumerate(lines) for x in (*map(format_item, before.get(n, [])), line)])
        _append_manual(root, manual)
        for i in consumed:
            drop_spec(root, i["text"], live)
        text = f"# Triage {triage_id} — {now()}\n" + "".join(
            f"\n## {title}\n" + ("".join(rows) or "None.\n") for title, rows in report.items())
        (d / "report.md").write_text(text)
        (Path(root) / "triage" / "latest.md").write_text(text)
    return {"merged": len(report["Merged"]), "retired": len(report["Retired"]), "manual": len(report["Manual"]),
            "estimated": len(report["Estimated"]), "depends": len(report["Depends"]), "skipped": len(report["Skipped"])}


# --- bigboy: plan.md becomes 2-5 child jobs; `ready` claims the ones that may start ---
PLAN_FIELDS = {"Depends on": "depends", "Parallel": "parallel", "Exposure": "exposure", "Hard stops": "hard",
               "Human setup": "setup"}
TICKET_RE = re.compile(r"^### (T\d+):[ \t]*(.*?)\s*$")
PATH_RE = re.compile(r"^[\w.@~+/()\[\]-]*[./][\w.@~+/()\[\]-]*$")  # a backticked token with a / or . and nothing code-like; () and [] for Next.js route folders
IDLE = ("waiting", "done", "aborted", "needs-human")  # every other child stage counts as in progress


def idle(job) -> bool:
    """Not in progress: an IDLE stage, paused by Trevor or stalled in its own stage (it keeps its stage but holds no
    slot)."""
    return job.get("stage") in IDLE or bool(job.get("paused")) or stalled(job)


BLOCKED = "bigboy blocked"
RUNALL_BLOCKED = "run-all blocked"
CHAIN_LOCKED = "bigboy chain lock held by"  # SKILL.md Chaining step 5; re-evaluated like a blocked parent
WAITING_ON = "waiting on you in: "  # a running parent whose children wait on Trevor (needs-human or Setup done)
MACHINE_WAIT = "waiting: "  # a running parent whose next claim waits on free RAM or disk (machine_ok) or usage
OVERLAP_WAIT = MACHINE_WAIT + "files overlap "  # its waiting children share Likely files with another tree's live job


def resume_first(jobs: list[dict], root=None) -> int:
    """How many jobs on this board Trevor paused (not done or aborted), plus the unpaused stalled ones, either shape
    (not simple-in-checkout). A stalled child whose parent is on the board but paused or not running is skipped:
    auto_resume leaves it alone. Since job 751 they no longer hold new claims (cmd_ready checks their Likely files)."""
    by_id = {j.get("id"): j for j in jobs}

    def parent_idle(j):
        p = by_id.get(j.get("parent")) if j.get("parent") else None
        return bool(p) and (bool(p.get("paused")) or p.get("stage") != "running")

    return sum(bool(j.get("paused")) and j.get("stage") not in ("done", "aborted")
               or stalled(j) and not simple_in_checkout(j) and not no_pr_job(j, root) and not parent_idle(j) for j in jobs)


# The Claude accounts automated sessions may run on, in order: (name, config dir, reserve) where reserve is
# (5h used %, 7d used %) at which a backup account is kept for Trevor (None for a window it never holds on), or None.
# The primary account (primary_account) is held only at its PRIMARY_RESERVE. SCRUM_ACCOUNTS (JSON) replaces ACCOUNTS.
# Trevor 2026-12-19: OWA as backup runs scrum to 97% 7d too ("we should allow to get to 97%"; main spent, owa held at 90).
# Trevor 2026-12-21: main as backup too, so 90-97% runs in BAND_PCT's limp mode instead of parking ("we should be in
# limp mode where they are just not running on highest effort"; owa used up, main parked at 92%).
ACCOUNTS = (("main", "~/.claude", (None, 97)), ("owa", "~/.claude-owa", (None, 97)))
# (5h, 7d) used % at which an account is held while it is primary_account; an unlisted account has no primary cap.
# Trevor 2026-11-18 (job 1208): OWA as primary hands new work to main at 97% 7d, keeping room for messageManager and his chats.
# Trevor 2026-11-19 (job 1228): main as primary keeps 1% so a Trevor-run job (grocery run) can still start.
# Trevor 2026-11-20: main's cap is the HARD_STOP_PCT line, so pick_account never picks what spawn would refuse.
PRIMARY_RESERVE = {"owa": (None, 97), "main": (None, 98)}
# Trevor 2026-11-20 "set a hard stop to scrum for if we hit 98%": no scrum session runs on an account whose 7d window is
# at this used %, his clicks included (spawn's HardStop), and serve.py hard_stop_tick stops the running ones.
HARD_STOP_PCT = 98
# Trevor 2026-11-21: in the last hour before the seven_day window resets its unused quota is lost, so neither
# HARD_STOP_PCT nor a 7d reserve holds the account then; only a used-up window (100 %) does.
FINAL_HOUR_SECS = 3600
Account = namedtuple("Account", "name dir reserve")
ACCOUNT_RE = re.compile(r"[a-z0-9-]{1,20}")


def accounts():
    """ACCOUNTS (or SCRUM_ACCOUNTS) as Account tuples with dir expanded, in order. SCRUM_USAGE set without
    SCRUM_ACCOUNTS means the first account only (tests stay hermetic); an account after the first whose dir is
    missing is left out."""
    raw = os.environ.get("SCRUM_ACCOUNTS")
    try:
        rows = json.loads(raw) if raw else ACCOUNTS[:1] if os.environ.get("SCRUM_USAGE") else ACCOUNTS
        out = [Account(str(n), Path(os.path.expanduser(d)), tuple(r) if r else None) for n, d, r in rows]
    except (ValueError, TypeError):
        raise SystemExit(f"bad SCRUM_ACCOUNTS {raw!r}; must be a JSON list of [name, dir, reserve]")
    if not out or not all(ACCOUNT_RE.fullmatch(a.name) for a in out):
        raise SystemExit(f"bad accounts {[a.name for a in out]}; names must match {ACCOUNT_RE.pattern}")
    return out[:1] + [a for a in out[1:] if a.dir.is_dir()]


def usage_path(account=None):
    """The usage.json the status line writes. No account: SCRUM_USAGE, else <CLAUDE_CONFIG_DIR or the first
    account's dir>/usage.json (this session's own account). A named account: SCRUM_USAGE for the first one when
    set, else <its dir>/usage.json. An unknown name raises SystemExit."""
    env, accs = os.environ.get("SCRUM_USAGE"), accounts()
    if account is None:
        return Path(env or Path(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or accs[0].dir)) / "usage.json")
    if env and account == accs[0].name:
        return Path(env)
    acc = next((a for a in accs if a.name == account), None)
    if acc is None:
        raise SystemExit(f"unknown account {account!r}")
    return acc.dir / "usage.json"


def read_usage(account=None):
    try:
        u = json.loads(usage_path(account).read_text())
    except (OSError, ValueError):
        return None
    return u if isinstance(u, dict) else None


WINDOWS = (("five_hour", "5h"), ("seven_day", "7d"))  # usage.json's rate-limit windows and their short labels
TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


# API-equivalent list prices, USD per million tokens, in TOKEN_KEYS order (input, output, cache read, cache creation; cache
# read is 0.05x input for opus and sonnet, 0.1x for haiku, cache creation 1.25x; Fable's cache read is 0.025x). Keyed by a family substring of the transcript's model
# string; the first match wins, so "fable-5-1" sits before "fable" (any other Fable row gets the 5.2 prices); edit here.
PRICES_USD_PER_MTOK = {"opus": (4, 20, 0.2, 5), "sonnet": (2, 10, 0.1, 2.5), "haiku": (0.1, 0.5, 0.01, 0.125),
                       "fable-5-1": (10, 50, 0.25, 12.5), "fable": (8, 40, 0.2, 10)}


def row_cost(row):
    """USD for one transcript_tokens row: each TOKEN_KEYS count x its PRICES_USD_PER_MTOK price / 1e6, summed. 0 when the
    model is missing or names no listed family."""
    model = row.get("model")
    price = next((p for fam, p in PRICES_USD_PER_MTOK.items() if fam in model), None) \
        if isinstance(model, str) else None
    return sum(token_count(row.get(k)) * p for k, p in zip(TOKEN_KEYS, price)) / 1e6 if price else 0


JOB_COST_DAYS = 7  # how far back job costs (serve.py job_costs, write_tokens) read transcripts; an older job shows no cost


def cost_by_job(rows):
    """{project: {job: (tokens, usd)}} over the transcript_tokens rows whose project and job are both set: tokens the
    TOKEN_KEYS sum, usd the row_cost sum. serve.py job_costs and write_tokens share it."""
    costs = {}
    for r in rows:
        if r["project"] and r["job"]:
            tok, usd = costs.setdefault(r["project"], {}).get(r["job"], (0, 0))
            costs[r["project"]][r["job"]] = (tok + sum(r[k] for k in TOKEN_KEYS), usd + row_cost(r))
    return costs


def token_count(v):
    """A usage count as an int; anything else (a string, None, a bool, NaN, Infinity) is 0."""
    try:
        return int(v) if is_num(v) else 0
    except (OverflowError, ValueError):
        return 0


def transcripts_dir():
    return Path(os.environ.get("SCRUM_TRANSCRIPTS") or Path.home() / ".claude" / "projects")


def first_prompt_tags(text):
    """(job, skill) from a transcript's first prompt: JOB_DIR=<path>/jobs/<id>, else a <command-args> whose second
    word starts with a digit; skill is the /trevskills-… in <command-name>, without the slash."""
    m = re.search(r"JOB_DIR=\S*/jobs/([^/\s]+)", text)
    job = m and m.group(1)
    if not job and (m := re.search(r"<command-args>(.*?)</command-args>", text, re.S)):
        words = m.group(1).split()
        job = words[1] if len(words) > 1 and words[1][0].isdigit() else None
    m = re.search(r"<command-name>/?(trevskills-[\w-]*)</command-name>", text)
    return job or None, m and m.group(1)


def prompt_round(text):
    """The int of the first ROUND=<digits> in a transcript's first prompt (the round a scrum agent was spawned for),
    else None; a bad value such as ROUND=x is None."""
    m = re.search(r"(?<![\w])ROUND=([0-9]+)(?![\w])", text)
    return int(m.group(1)) if m else None


def read_transcript(path, failed=None):
    """({message.id: row} for the file's assistant messages, last line per id winning, first prompt text). Bad
    lines are skipped; an unreadable file gives ({}, "") and, when `failed` is a list, adds path to it."""
    rows, first = {}, None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if first is not None and '"usage"' not in line:
                    continue  # most lines are tool output; skip parsing what cannot hold a usage dict
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or not isinstance(msg := d.get("message"), dict):
                    continue
                if d.get("type") == "user" and first is None and not d.get("isMeta"):
                    c = msg.get("content")
                    first = c if isinstance(c, str) else "\n".join(
                        b["text"] for b in c if isinstance(b, dict) and isinstance(b.get("text"), str)
                    ) if isinstance(c, list) else ""
                if d.get("type") != "assistant" or not isinstance(u := msg.get("usage"), dict):
                    continue
                try:
                    ts = datetime.fromisoformat(d["timestamp"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    continue
                row = {"ts": ts, **{k: token_count(u.get(k)) for k in TOKEN_KEYS},
                       "model": msg.get("model"),
                       "cwd": d.get("cwd") if isinstance(d.get("cwd"), str) else None}
                mid = msg.get("id")
                rows[mid if isinstance(mid, str) and mid else object()] = row  # no id: a key of its own
    except OSError:
        if failed is not None:
            failed.append(path)
        return {}, ""
    return rows, first or ""


TRANSCRIPT_WINDOW = [None, None]  # [key, rows] of the last closed window transcript_tokens read (job 2510)


def transcript_tokens(start, end, projects_dir=None, keep=False):
    """One row per Claude Code assistant message stamped in [start, end) (epoch seconds), sorted by ts: token counts,
    model, the project, job, agent and skill it is attributed to, its `round` (prompt_round of that file's own first
    prompt; a subagent never inherits its parent's), `prompt_job` (the job that file's own first prompt names, else None,
    before a subagent falls back to its parent's job) and its `transcript` path as a str. Reads <dir>/*/*.jsonl (main sessions) and
    <dir>/*/<session>/subagents/agent-*.jsonl; files last written before start are never opened. With keep=True
    (_scorecard only) a closed window (end <= now) can gain no rows, so its rows are kept in TRANSCRIPT_WINDOW keyed by
    (start, end, dir, projects) and a second keep=True call for it (the next project's scorecard in one window_tick)
    opens no file; a read where any file failed is never kept. Without keep the cache is neither read nor written, so
    a job-cost or digest read ending at now never evicts it. Read-only."""
    root = Path(projects_dir) if projects_dir else transcripts_dir()
    repos = sorted(((n, p.resolve()) for n, p in projects().items()), key=lambda r: -len(r[1].parts))
    key = (start, end, str(root), tuple(repos))
    closed = keep and end <= time.time()
    if closed:
        kept_key, kept_rows = TRANSCRIPT_WINDOW  # one unpack: another thread cannot swap the rows between two reads
        if kept_key == key:
            return [dict(r) for r in kept_rows]
    tags, out, where = {}, [], {}

    def place(cwd):  # (project, worktree job) for a cwd; the longest (deepest) repo path wins
        if cwd not in where:
            where[cwd] = None, None
            try:
                c = Path(cwd).resolve() if isinstance(cwd, str) and cwd else None
            except (OSError, ValueError):  # a NUL byte, a symlink loop
                c = None
            if c:
                for name, repo in repos:
                    if c.is_relative_to(repo):
                        rel = c.relative_to(repo).parts
                        wt = rel[2].removeprefix("scrum-") if len(rel) > 2 and rel[:2] == (".claude", "worktrees") \
                            else None
                        where[cwd] = name, wt or None
                        break
        return where[cwd]

    files = sorted(root.glob("*/*.jsonl")) + sorted(root.glob("*/*/subagents/agent-*.jsonl"))
    seen, failed = set(), []  # failed: files that could not be read, so this read is not kept
    for path in files:  # main sessions first, so a subagent finds its parent's tags
        try:
            if path.stat().st_mtime < start:
                continue
            real = path.resolve()
        except OSError:
            failed.append(path)
            continue
        if real in seen:  # a symlinked project dir lists the same transcript again
            continue
        seen.add(real)
        rows, first = read_transcript(path, failed)
        job, skill = first_prompt_tags(first)
        prompt_job = job or None
        rnd = prompt_round(first)
        digest = False
        if path.parent.name == "subagents":
            pjob, skill = tags.get(path.parent.parent.with_suffix(".jsonl"), (None, None))
            # a digest agent is no job's spend: no fallback to its parent session's job or its worktree's job
            digest = re.search(r"(?<![\w])(?:DIGEST_DIR|WEEKLY_DIR)=", first) is not None
            job = None if digest else job or pjob
            try:
                meta = json.loads(path.with_name(path.stem + ".meta.json").read_text())
                agent = meta["agentType"] if isinstance(meta.get("agentType"), str) else "subagent"
            except (OSError, ValueError, AttributeError, KeyError):
                agent = "subagent"
        else:
            tags[path] = job, skill
            agent = "main"
        for row in rows.values():
            if start <= row["ts"] < end:
                project, wt = place(row.pop("cwd"))
                out.append({**row, "project": project, "job": None if digest else wt or job, "agent": agent, "skill": skill,
                            "round": rnd, "prompt_job": prompt_job, "transcript": str(path)})
    if not on_worker():  # jobs/<id>/cost.json came home from another Mac's run (write_cost_json)
        for name, repo in repos:
            for path in sorted((repo / "scrum" / "jobs").glob(f"*/{COST_FILE}")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    got = [{**{k: token_count(r.get(k)) for k in TOKEN_KEYS}, "ts": float(r["ts"]), "model": r.get("model"),
                            "project": name, "job": path.parent.name, "agent": "remote", "skill": None, "round": None,
                            "prompt_job": path.parent.name, "transcript": str(path)} for r in data["rows"]]
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    failed.append(path)
                    continue
                out += [r for r in got if start <= r["ts"] < end]
    out.sort(key=lambda r: r["ts"])
    if closed and not failed:
        TRANSCRIPT_WINDOW[:] = key, [dict(r) for r in out]
    return out


FAST_E2E_SINCE = 1796800938  # job 2334 (#1578) merge: fast jobs replay scoped E2E
E2E_WEEK_S = 7 * 86400
# The week before FAST_E2E_SINCE is over, so its numbers are frozen (measured 2026-12-15 with
# _e2e_week(FAST_E2E_SINCE - E2E_WEEK_S, FAST_E2E_SINCE)): the mac cleanup may archive those transcripts.
E2E_BEFORE = {"start": "2026-12-02T07:22Z", "end": "2026-12-09T07:22Z", "e2e_runs": 49, "review_e2e_jobs": 10,
              "review_e2e_usd_per_job": 0.38, "line": "49 runs, $0.38 a review-e2e job over 10 jobs"}
E2E_LINE_RE = re.compile(r"(?m)(?:^|\s)E2E:[ \t]*(.*)$")
E2E_NOT_RUN_RE = re.compile(r"(?i)skipped|not run")


def e2e_ran(text: str) -> bool:
    """True when a round check.md records an E2E run: an `E2E:` line (at a line start or after whitespace) whose text
    does not start with `skipped` or `not run` (any case). A `Check: reused` check.md (cmd_check_reuse) is never one,
    so a reused round is not counted twice."""
    if re.search(r"(?m)^Check: reused", text):
        return False
    return any(not E2E_NOT_RUN_RE.match(m.group(1)) for m in E2E_LINE_RE.finditer(text))


def _e2e_runs(start, end):
    """Round check.md files under every registered project's scrum/jobs/ with an mtime in [start, end) that e2e_ran.
    An unreadable folder or file is skipped."""
    n = 0
    for repo in projects().values():
        try:
            checks = list((Path(repo) / "scrum" / "jobs").glob("*/round-*/check.md"))
        except OSError:
            continue
        for path in checks:
            try:
                if start <= path.stat().st_mtime < end and e2e_ran(path.read_text(encoding="utf-8", errors="replace")):
                    n += 1
            except OSError:
                continue
    return n


def _e2e_week(start, end):
    """(week dict, part of e2e-weekly's line) for [start, end)."""
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    rows = transcript_tokens(start, end)
    review = [r for r in rows if r.get("agent") == "scrum-review-e2e" and r.get("project") and r.get("job")]
    jobs = len({(r["project"], r["job"]) for r in review})
    usd = round(sum(row_cost(r) for r in review) / jobs, 2) if jobs else None
    runs = _e2e_runs(start, end)
    cost = "cost unknown (no transcripts)" if not rows else "no review-e2e jobs" if usd is None \
        else f"${usd:.2f} a review-e2e job over {jobs} jobs"
    return ({"start": iso(start), "end": iso(end), "e2e_runs": runs, "review_e2e_jobs": jobs,
             "review_e2e_usd_per_job": usd}, f"{runs} runs, {cost}")


def cmd_e2e_weekly(now=None, since=FAST_E2E_SINCE) -> dict:
    """{"since", "ready", "before", "after", "line"}: Check gate E2E runs (_e2e_runs) and the scrum-review-e2e cost per
    job (transcript_tokens rows priced by row_cost) across every registered project, for [since - 7d, since) and
    [now - 7d, now). Until since + 7d it reads no transcripts: ready False, before and after None, a wait line.
    With since == FAST_E2E_SINCE the before week is the frozen E2E_BEFORE, no transcripts read. A week whose transcript_tokens returned no rows shows `cost unknown (no transcripts)`, never $0.00. Read-only."""
    now = time.time() if now is None else now
    head = "E2E before/after fast-lane E2E: "
    if now < since + E2E_WEEK_S:
        until = datetime.fromtimestamp(since + E2E_WEEK_S, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        return {"since": since, "ready": False, "before": None, "after": None, "line": f"{head}waits until {until}"}
    if since == FAST_E2E_SINCE and E2E_BEFORE:
        before, b = {k: v for k, v in E2E_BEFORE.items() if k != "line"}, E2E_BEFORE["line"]
    else:
        before, b = _e2e_week(since - E2E_WEEK_S, since)
    after, a = _e2e_week(now - E2E_WEEK_S, now)
    return {"since": since, "ready": True, "before": before, "after": after, "line": f"{head}before {b}; after {a}"}


AGENTS_DIR = Path(__file__).resolve().parents[2] / "agents"  # this repo's agents/, the folder beside skills/


def agent_pin(agent):
    """The frontmatter `model:` of AGENTS_DIR/<agent>.md, or None when the name is not a plain agent name, the file is
    missing or it has no frontmatter or no model line."""
    if not isinstance(agent, str) or not re.fullmatch(r"[\w-]+", agent):
        return None
    try:
        text = (AGENTS_DIR / f"{agent}.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    parts = text.split("---", 2)
    m = re.search(r"^model:\s*(\S+)\s*$", parts[1], re.M) if text.startswith("---") and len(parts) == 3 else None
    return m and m.group(1)


IMAGE_EXTS = (".png", ".jpg", ".jpeg")


def transcript_tools(path):
    """({tool name: tool_use calls}, image Reads) for one transcript, read line by line: each tool_use block counts once
    by its id (a message written again repeats its blocks), an image Read is a Read whose file_path ends in IMAGE_EXTS
    (any case). Bad lines are skipped; an unreadable file gives ({}, 0)."""
    names, images, seen = {}, 0, set()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"tool_use"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                msg = d.get("message") if isinstance(d, dict) else None
                content = msg.get("content") if isinstance(msg, dict) else None
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict) or b.get("type") != "tool_use" or not isinstance(b.get("name"), str):
                        continue
                    bid = b.get("id")
                    if isinstance(bid, str) and bid:
                        if bid in seen:
                            continue
                        seen.add(bid)
                    names[b["name"]] = names.get(b["name"], 0) + 1
                    fp = b.get("input").get("file_path") if isinstance(b.get("input"), dict) else None
                    if b["name"] == "Read" and isinstance(fp, str) and fp.lower().endswith(IMAGE_EXTS):
                        images += 1
    except OSError:
        return {}, 0
    return names, images


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


USAGE_LOW_PCT = 10  # remaining % below which automated claims taper (USAGE_STEPS[0])
USAGE_LOWER_PCT = 5  # remaining % below which the taper drops to USAGE_STEPS[1]
USAGE_STOP_PCT = 2  # remaining % below which automated claims stop (USAGE_STEPS[2])
USAGE_STEPS = (3, 1, 0)  # live-session allowance at each rung; None (above the ladder) means unlimited
USAGE_RELAX_SECS = 1200  # a window resetting within this many seconds relaxes one rung
USAGE_TIGHTEN_SECS = 10800  # a low window resetting further away than this tightens one rung
USAGE_HOLD_PCT = 90  # a window at or past this used % holds every automated claim until it resets
USAGE_STALE_SECS = 300  # usage.json older than this is unknown, and unknown never tapers
PACE_LEAD_PCT = 15  # a 5h or 7d window's used % this many points ahead of its elapsed % holds automated claims (allowance 0)


class Allowance(int):
    """usage_allowance's number of live sessions; .reason says which window bound it and why."""
    def __new__(cls, n, reason):
        self = super().__new__(cls, n)
        self.reason = reason
        return self


def held_windows(usage, now):
    """[(key, label, window)] in WINDOWS order for each window of usage.json at USAGE_HOLD_PCT used or more with a numeric
    used_percentage and a resets_at after `now`: the windows that hold every automated claim. [] for malformed data."""
    limits = usage.get("rate_limits") if isinstance(usage, dict) else None
    if not isinstance(limits, dict):
        return []
    return [(key, label, w) for key, label in WINDOWS if isinstance(w := limits.get(key), dict)
            and is_num(w.get("used_percentage")) and is_num(w.get("resets_at")) and w["resets_at"] > now
            and w["used_percentage"] >= USAGE_HOLD_PCT]


def elapsed_pct(key, resets_at, now):
    """The share of the `key` window (five_hour or seven_day) already gone at `now`, 0 to 100, from its reset epoch:
    usage_allowance's pace hold and the dashboard's pace line (serve.py machine_usage pace_pct) both read it."""
    span = WINDOW_SECS[key]
    return min(100, max(0, (span - (resets_at - now)) / span * 100))


def usage_allowance(usage, now, live, windows=WINDOWS):
    """How many live headless sessions automated claims may run under the 5h and 7d budgets (an Allowance), or None
    for no taper. Each window's remaining % picks a rung of USAGE_STEPS; a reset within USAGE_RELAX_SECS relaxes
    one rung, a reset beyond USAGE_TIGHTEN_SECS tightens one. The stricter window wins (five_hour on a tie). Stale,
    missing or malformed data, or a window whose reset already passed, limits nothing. `live` (an int or a list)
    only feeds the reason text. Trevor's own Play/Resume never call this, nor pick_account for a primary with a backup. Pace: a five_hour or seven_day window whose used % runs
    PACE_LEAD_PCT or more points ahead of its elapsed % (0..100) gives Allowance(0, "pace 5h ..." or "pace 7d ...", five_hour first) before the ladder.
    Hold: a window at USAGE_HOLD_PCT used or more gives Allowance(0, "hold 5h ..." or "hold 7d ...") after pace, before the ladder, with no relax near its reset.
    `windows` (a slice of WINDOWS) limits pace, hold and ladder to those windows: pick_account passes five_hour only for a backup."""
    if not isinstance(usage, dict) or not isinstance(usage.get("rate_limits"), dict):
        return None
    at = usage.get("written_at")
    if not is_num(at) or now - at > USAGE_STALE_SECS:
        return None
    for key, label in windows:  # five_hour first, so its reason wins when both are over the lead
        w = usage["rate_limits"].get(key)
        if isinstance(w, dict) and is_num(w.get("used_percentage")) and is_num(w.get("resets_at")) and w["resets_at"] > now:
            elapsed = elapsed_pct(key, w["resets_at"], now)
            if w["used_percentage"] - elapsed >= PACE_LEAD_PCT:
                return Allowance(0, f"pace {label} {round(w['used_percentage'])}% used at {round(elapsed)}% elapsed, "
                                    f"resets {datetime.fromtimestamp(w['resets_at']):%H:%M} (lead {PACE_LEAD_PCT}+ points)")
    for key, label, w in held_windows(usage, now):
        if (key, label) not in windows:
            continue
        return Allowance(0, f"hold {label} {round(w['used_percentage'])}% used ({USAGE_HOLD_PCT}% cap), "
                            f"resets {datetime.fromtimestamp(w['resets_at']):%H:%M}")
    rungs = (None,) + USAGE_STEPS
    best = None
    for key, label in windows:
        w = usage["rate_limits"].get(key)
        if not isinstance(w, dict) or not is_num(w.get("used_percentage")) or not is_num(w.get("resets_at")):
            continue
        used, resets = w["used_percentage"], w["resets_at"]
        left = 100 - used
        if left >= USAGE_LOW_PCT or resets <= now:
            continue
        i = 3 if left < USAGE_STOP_PCT else 2 if left < USAGE_LOWER_PCT else 1
        if resets - now <= USAGE_RELAX_SECS:
            i -= 1
        elif resets - now > USAGE_TIGHTEN_SECS:
            i = min(i + 1, len(USAGE_STEPS))
        n = rungs[i]
        if n is not None and (best is None or n < best[0]):
            best = n, label, used, resets
    if best is None:
        return None
    n, label, used, resets = best
    count = live if isinstance(live, int) else len(live)
    return Allowance(n, f"usage {label} {round(used)}% used, resets {datetime.fromtimestamp(resets):%H:%M} "
                        f"(allowance {n}, {count} live)")


def limit_path(account):
    """The account's usage-limit marker: an epoch beside its usage.json."""
    if "unittest" in sys.modules and not (os.environ.get("SCRUM_ACCOUNTS") or os.environ.get("SCRUM_USAGE")):
        raise SystemExit("limit markers refused under unittest without SCRUM_ACCOUNTS or SCRUM_USAGE")
    return usage_path(account).with_name("limit_until")


def note_limit(account, reset):
    """Mark the account limited until `reset` (epoch seconds; limit_hold_until caps it while a free weekly reset waits),
    tmp file + os.replace. No folder to write in (tests' SCRUM_USAGE=/dev/null/...) skips it; a failed write is logged
    to stderr and skipped: the marker only saves retries."""
    if reset > time.time() + 8 * 86400:  # a reset that far out is a misread, not a limit
        return
    reset = limit_hold_until(account, reset, time.time())
    try:
        path = limit_path(account)
        if not path.parent.is_dir():
            return
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(f"{int(reset)}\n")
        os.replace(tmp, path)
    except (OSError, SystemExit) as e:
        print(f"note_limit {account}: {e}", file=sys.stderr)


def limited_until(account, now):
    """The account's limit_until epoch while it is after `now`, else None (missing, malformed or past)."""
    try:
        at = int(limit_path(account).read_text().strip())
    except (OSError, ValueError, SystemExit):
        return None
    return at if at > now else None


def cut_limit_marker(account, now):
    """A free weekly reset was just entered for `account`: cut its limit_until marker, written before the entry and days
    away, to limit_hold_until's retry. Nothing changes without a future marker or a free reset."""
    at = limited_until(account, now)
    if at is not None:
        note_limit(account, at)


FREE_RESETS_LOCK = threading.Lock()  # free_reset_at's read-then-write of free-resets.json (serve.py set_free_reset shares it)
FREE_RESET_DROP_PTS = 50  # a seven_day used % this far under the highest reading seen while the entry stood: Trevor clicked it


def free_resets_path():
    """free-resets.json beside api-credit.json in the registry folder (~/.claude/trevskills-scrum/); SCRUM_FREE_RESETS
    moves it. Under unittest with SCRUM_FREE_RESETS unset: None (no test reads the real file)."""
    env = os.environ.get("SCRUM_FREE_RESETS")
    if env:
        return Path(env)
    if "unittest" in sys.modules:
        return None
    return Path.home() / ".claude" / "trevskills-scrum" / "free-resets.json"


def free_reset_epoch(value):
    """An entry's expires_at (ISO text, Z or an offset; a naive one is UTC) as epoch seconds, None when it does not parse."""
    if not isinstance(value, str):
        return None
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


FREE_RESET_URL = "https://api.anthropic.com/api/oauth/usage?cedar_ember=1&skip_spend=1"
FREE_RESET_WHY = {}  # account -> why the last held_free_reset read was unknown (never holds a token)
_CLAUDE_VERSION = []  # claude --version's first word, read once


def keychain_service(acc):
    """The Keychain service holding the account's Claude Code login: the default one for accounts()[0], else
    `Claude Code-credentials-` + the first 8 hex of sha256(str(acc.dir))."""
    if acc.name == accounts()[0].name:
        return "Claude Code-credentials"
    return "Claude Code-credentials-" + hashlib.sha256(str(acc.dir).encode()).hexdigest()[:8]


def keychain_argv(acc):
    """The `security` argv that prints the account's credential JSON: -a is the login user, never a token."""
    import getpass
    return ["security", "find-generic-password", "-s", keychain_service(acc), "-a", getpass.getuser(), "-w"]


def _read_keychain(acc):
    """The credential JSON text, None when the entry is missing or security fails."""
    r = subprocess.run(keychain_argv(acc), capture_output=True, text=True, timeout=10)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _claude_version():
    if not _CLAUDE_VERSION:
        try:
            out = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=10).stdout.split()
        except Exception:
            out = []
        _CLAUDE_VERSION.append(out[0] if out else "2.0.0")
    return _CLAUDE_VERSION[0]


def _fetch_usage(url, headers):
    """(status, parsed JSON) of one GET; an HTTP error is its (status, {}). Other failures raise (the caller maps them to unknown)."""
    import urllib.error, urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers, method="GET"), timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, {}


_REAL_READ, _REAL_FETCH = _read_keychain, _fetch_usage


def held_free_reset(acc, now, fetch=None, read=None):
    """The account's held free weekly reset from Claude's /api/oauth/usage?cedar_ember=1: None (unknown), 0 (none held)
    or the earliest ends_at epoch after now among grants with resets_left > 0, "seven_day" in clears and
    gives_back_weekly false. Only `eligible` true is an answer. Reads the account's Keychain token (read only: no
    refreshToken use) and keeps it in memory: never logged, written, put in an error text or an argv. Expired token,
    missing entry, no claudeAiOauth, 401/403 or any error is None, with the reason in FREE_RESET_WHY[acc.name].
    Under unittest the real Keychain and network are refused (None) unless `read` / `fetch` are passed."""
    def unknown(why):
        FREE_RESET_WHY[acc.name] = why
        return None
    read, fetch = read or _read_keychain, fetch or _fetch_usage
    if "unittest" in sys.modules and (read is _REAL_READ or fetch is _REAL_FETCH):
        return unknown("refused under unittest")
    try:
        raw = read(acc)
        if not raw:
            return unknown("no Keychain entry")
        oauth = json.loads(raw).get("claudeAiOauth")
        token = oauth.get("accessToken") if isinstance(oauth, dict) else None
        if not token:
            return unknown("no claudeAiOauth token")
        exp = oauth.get("expiresAt")
        if is_num(exp) and exp / 1000 <= now:
            return unknown("token expired")
        headers = {"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20",
                   "User-Agent": f"claude-cli/{_claude_version() if fetch is _REAL_FETCH else '0'} (external, cli)", "x-app": "cli"}
        status, body = fetch(FREE_RESET_URL, headers)
        if status != 200:
            return unknown(f"HTTP {status}")
        ce = body.get("cedar_ember") if isinstance(body, dict) else None
        if not isinstance(ce, dict) or ce.get("eligible") is not True:
            return unknown("not eligible")
        ends = []
        for g in ce.get("grants") or []:
            end = free_reset_epoch(g.get("ends_at"))
            left = g.get("resets_left")
            if (is_num(left) and left > 0 and end is not None and end > now and not g.get("gives_back_weekly")
                    and "seven_day" in (g.get("clears") or [])):
                ends.append(end)
        FREE_RESET_WHY.pop(acc.name, None)
        return min(ends) if ends else 0
    except Exception as e:  # the message names the error class only: a token never reaches it
        return unknown(f"error {type(e).__name__}")


def free_reset_at(account, now):
    """Epoch seconds the account's free weekly reset expires at (free-resets.json {account: {"expires_at": ISO}}), None
    with no entry, a malformed one or one already expired. Self-clearing under FREE_RESETS_LOCK: the entry is deleted
    once expires_at has passed, or once the account's seven_day used % is FREE_RESET_DROP_PTS or more under the highest
    reading seen while the entry stood (it keeps that reading as "high_pct" and the seven_day resets_at as "window_at":
    a window that moves while the old one is still ahead is the click and keeps the high; one that moves after the old
    window passed is a natural reset and starts the high over). Re-reads the file under the lock before every write."""
    path = free_resets_path()
    if path is None:
        return None
    with FREE_RESETS_LOCK:
        data = _health_file(path, dict)
        entry = data.get(account)
        if not isinstance(entry, dict):
            return None
        end = free_reset_epoch(entry.get("expires_at"))
        w = seven_day_window(account) or {}
        used, win = w.get("used_percentage"), w.get("resets_at")
        fresh = is_num(used) and is_num(win) and win > now
        new = dict(entry)
        old_at, high = entry.get("window_at"), entry.get("high_pct")
        # A window that moved while the old one was still ahead was moved by the click, so the high carries over; only
        # a rollover after the old window passed (or a first reading) starts the high over.
        same = fresh and is_num(high) and (old_at == win or (is_num(old_at) and old_at > now))
        if fresh:
            new["window_at"] = win
            new["high_pct"] = max(high, used) if same else used
        gone = end is None or end <= now or (same and high - used >= FREE_RESET_DROP_PTS)
        if gone:
            data.pop(account, None)
        elif new != entry:
            data[account] = new
        if (gone or new != entry) and path.parent.is_dir():
            try:
                _write_json(path, data, indent=None)
            except OSError as e:
                print(f"free_reset_at {account}: {e}", file=sys.stderr)
        return None if gone else end


def effective_reset(account, at, now):
    """The seven_day resets_at `at` that orders and holds `account` now: min(at, free reset expiry) while the account has
    an unexpired free-resets.json entry (free_reset_at), else `at`. `at` not a number stays as it is."""
    if not is_num(at):
        return at
    end = free_reset_at(account, now)
    return min(at, end) if end is not None else at


FREE_RESET_RETRY_SECS = 30 * 60  # limit_hold_until: a limit hit while a free weekly reset stands retries this soon


def limit_hold_until(account, reset, now):
    """The epoch a usage-limit hold on `account` and its note_limit marker keep: `reset`, or at most now +
    FREE_RESET_RETRY_SECS while the account has a free weekly reset waiting (free_reset_at). The refusal names the old
    week's reset, days away, and the reset's use starts a new week at once (job 2175)."""
    return min(reset, int(now) + FREE_RESET_RETRY_SECS) if free_reset_at(account, now) is not None else reset


def primary_account(now):
    """Name of the account whose seven_day resets_at (effective_reset: a free weekly reset's expiry counts when sooner) is
    the soonest one after `now` (ACCOUNTS order within ties and
    when none has one): its unused quota is lost at reset, so only its PRIMARY_RESERVE holds it (account_reserve)."""
    def at(acc):
        v = effective_reset(acc.name, (seven_day_window(acc.name) or {}).get("resets_at"), now)
        return v if is_num(v) and v > now else float("inf")
    return min(accounts(), key=at).name  # min keeps the first of equal keys


def pace_behind(now) -> bool:
    """True while the primary account's week is PACE_LEAD_PCT points or more ahead of its used % (job 3173): its
    usage.json is at most USAGE_STALE_SECS old, its seven_day window has a numeric used_percentage and a resets_at after
    `now`, and it is not limited. Anything missing or malformed is False."""
    primary = primary_account(now)
    if limited_until(primary, now):
        return False
    usage = read_usage(primary) or {}
    at, limits = usage.get("written_at"), usage.get("rate_limits")
    if not is_num(at) or now - at > USAGE_STALE_SECS or not isinstance(limits, dict):
        return False
    w = limits.get("seven_day")
    if not (isinstance(w, dict) and is_num(w.get("used_percentage")) and is_num(w.get("resets_at"))
            and w["resets_at"] > now):
        return False
    return elapsed_pct("seven_day", w["resets_at"], now) - w["used_percentage"] >= PACE_LEAD_PCT


def account_reserve(acc, now):
    """The (5h, 7d) reserve that holds the account now: PRIMARY_RESERVE's (None when unlisted) for primary_account,
    else acc.reserve."""
    return PRIMARY_RESERVE.get(acc.name) if primary_account(now) == acc.name else acc.reserve


def reserve_hit(acc, usage, now):
    """Why the account's reserve (account_reserve) keeps it for Trevor, or None: a window with resets_at > now whose
    used % is at or above its reserve value. A None value, or no reserve at all (the primary), holds only a used-up
    window (100 %, job 1216: Claude refuses it, so no account is ever picked full). None when usage.json's written_at
    is missing or older than USAGE_STALE_SECS (unknown holds nothing). A free weekly reset that ends the week early
    lifts the 7d reserve to 100 until the scrum uses it (serve.py free_reset_alert_tick, job 3115; Trevor 2026-12-07: burn it first, then reset)."""
    limits = usage.get("rate_limits") if isinstance(usage, dict) else None
    at = usage.get("written_at") if isinstance(usage, dict) else None
    if not isinstance(limits, dict) or not is_num(at) or now - at > USAGE_STALE_SECS:
        return None
    for (key, label), cap in zip(WINDOWS, account_reserve(acc, now) or (None, None)):
        w = limits.get(key)
        if not (isinstance(w, dict) and is_num(w.get("used_percentage")) and is_num(w.get("resets_at")) and w["resets_at"] > now):
            continue
        end = effective_reset(acc.name, w["resets_at"], now) if key == "seven_day" else w["resets_at"]  # a free reset's expiry ends the week early
        cap = 100 if cap is None or key == "seven_day" and (end - now <= FINAL_HOUR_SECS or end < w["resets_at"]) else cap
        if w["used_percentage"] >= cap:
            return f"reserve {label} {round(w['used_percentage'])}% used (keeps {cap}%)" if cap < 100 else f"{label} used up"
    return None


def hard_stop(account, now):
    """Why HARD_STOP_PCT stops every scrum session on the account now (its seven_day window at or above it, more than
    FINAL_HOUR_SECS before resets_at), else None; never while a free weekly reset ends the week early (effective_reset):
    that week burns to 100 (Trevor 2026-12-07). Only as fresh as usage.json: the statusline of an interactive chat on
    that account writes it, or refresh_usage; None when written_at is missing or older than USAGE_STALE_SECS."""
    at = (read_usage(account) or {}).get("written_at")
    if not is_num(at) or now - at > USAGE_STALE_SECS:
        return None
    w = seven_day_window(account) or {}
    pct, at = w.get("used_percentage"), effective_reset(account, w.get("resets_at"), now)
    if is_num(pct) and is_num(at) and at - FINAL_HOUR_SECS > now and pct >= HARD_STOP_PCT and at == w.get("resets_at"):
        return f"hard stop: {account} {round(pct)}% weekly, back {datetime.fromtimestamp(at - FINAL_HOUR_SECS):%a %-I:%M %p}"
    return None


def pick_account(now, live=0, prefer=None):
    """(name, allowance): name is the first account with room, `prefer` first when listed, then the soonest seven_day reset
    first (no future 7d window last, ACCOUNTS order within ties), else (None, Allowance(0, reason)) naming every account and why. Room: no limit_until marker ahead, usage_allowance None or above the live
    count (`live` an int or a list), and no
    reserve window reached (reserve_hit). With a backup listed, the primary (primary_account) skips usage_allowance
    (job 1182: no pace, hold or taper), so it stops only on its limit marker, PRIMARY_RESERVE (job 1208) or a used-up window (job 1216); a lone account keeps them.
    A backup gets five_hour pace, hold and taper only (job 1242): the primary's fresh week arrives before the backup's reset, so its 7d budget needs no pacing; its reserve still holds it. allowance is the claims cap across every account with room (job 1130):
    None when any of them has no taper, else the largest of their allowances."""
    accs = accounts()
    why, room = [], []
    usages = {a.name: read_usage(a.name) for a in accs}

    def order(acc):
        limits = (usages[acc.name] or {}).get("rate_limits")
        w = limits.get("seven_day") if isinstance(limits, dict) else None
        at = effective_reset(acc.name, w.get("resets_at") if isinstance(w, dict) else None, now)
        return acc.name != prefer, not (is_num(at) and at > now), at if is_num(at) and at > now else 0

    primary = min(accs, key=lambda a: order(a)[1:]).name if len(accs) > 1 else None  # primary_account, no re-read

    for acc in sorted(accs, key=order):
        if until := limited_until(acc.name, now):
            why.append(f"{acc.name} limited until {datetime.fromtimestamp(until):%H:%M}")
            continue
        usage = usages[acc.name]
        allow = None if acc.name == primary else usage_allowance(usage, now, live, WINDOWS[:1] if primary else WINDOWS)
        if allow is not None and allow <= (live if isinstance(live, int) else len(live)):  # no slot left
            why.append(f"{acc.name} {allow.reason}")
            continue
        if held := reserve_hit(acc, usage, now):
            why.append(f"{acc.name} {held}")
            continue
        room.append((acc.name, allow))
    if not room:
        return None, Allowance(0, "no account has room: " + "; ".join(why))
    caps = [a for _, a in room]
    return room[0][0], None if any(a is None for a in caps) else max(caps)


def seven_day_window(account):
    """The account's usage.json seven_day window dict, None when the file, rate_limits or window is not a dict."""
    limits = (read_usage(account) or {}).get("rate_limits")
    w = limits.get("seven_day") if isinstance(limits, dict) else None
    return w if isinstance(w, dict) else None


def seven_day_reset(account):
    """The account's seven_day resets_at as an int string, "" when usage.json has none."""
    at = (seven_day_window(account) or {}).get("resets_at")
    return str(int(at)) if is_num(at) else ""


def fallback_account(now, recorded):
    """Account for a spawn when none has room: the one whose limit marker ends soonest (no marker counts as now), the
    recorded one winning ties or when it is not limited; the first account when `recorded` is unlisted."""
    accs = accounts()
    names = [a.name for a in accs]
    first = recorded if recorded in names else names[0]
    return min([first] + [n for n in names if n != first],
               key=lambda n: (hard_stop(n, now) is not None, limited_until(n, now) or now))  # a hard-stopped one last


def fable_used(usage, now):
    """{"5h": %, "7d": %} for the Fable guard: a window whose reset is at or before now reads 0, an unreadable one None; an absent five_hour key
    reads 0 (no 5h window is active), an absent seven_day stays None."""
    limits = usage.get("rate_limits") if isinstance(usage, dict) else None
    out = {}
    for key, label in WINDOWS:
        if key == "five_hour" and isinstance(limits, dict) and key not in limits:
            out[label] = 0
            continue
        w = limits.get(key) if isinstance(limits, dict) else None
        ok = isinstance(w, dict) and is_num(w.get("used_percentage")) and is_num(w.get("resets_at"))
        out[label] = None if not ok else 0 if w["resets_at"] <= now else w["used_percentage"]
    return out


def fable_state(usage, now):
    """"paused" at 5h >= FABLE_SWITCH_5H_PCT or 7d >= FABLE_SWITCH_7D_PCT used, else "warn" at the WARN levels, else
    "ok"; "unknown" when usage.json is missing, malformed, missing a window or older than USAGE_STALE_SECS."""
    used = fable_used(usage, now)
    at = usage.get("written_at") if isinstance(usage, dict) else None
    if None in used.values() or not is_num(at) or now - at > USAGE_STALE_SECS:
        return "unknown"
    five, seven = used["5h"], used["7d"]
    if five >= FABLE_SWITCH_5H_PCT or seven >= FABLE_SWITCH_7D_PCT:
        return "paused"
    if five >= FABLE_WARN_5H_PCT or seven >= FABLE_WARN_7D_PCT:
        return "warn"
    return "ok"


def fable_ok(usage, now):
    """True when a new eligible spawn may run on Fable: unknown usage never does."""
    return fable_state(usage, now) in ("ok", "warn")


def pace_cap(usage, now, base):
    """Always None: usage pacing no longer caps sessions (job 282); machine_ok and the overlap rules gate instead.
    Kept for continue.py (outside this repo), which skips its tick when this is not None."""
    return None


def merge_limits(old, new, now):
    """New rate_limits over old: per window the later resets_at wins (tie: higher used_percentage); expired old windows drop."""
    def ok(w):
        return isinstance(w, dict) and is_num(w.get("used_percentage")) and is_num(w.get("resets_at"))
    merged = dict(new)
    for key, _ in WINDOWS:
        o = old.get(key) if isinstance(old, dict) else None
        if not ok(o) or o["resets_at"] <= now:
            continue
        n = new.get(key)
        if not ok(n) or (n["resets_at"], n["used_percentage"]) < (o["resets_at"], o["used_percentage"]):
            merged[key] = o
    return merged


def save_limits(path, limits, probe=False):
    """Merge limits into the usage.json at path (merge_limits, written_at now) under its lock: temp file + os.replace.
    probe=True (refresh_usage only, a live API reading): each window the probe carries replaces the stored one outright,
    even when lower on the same resets_at (a free reset); windows it lacks keep the merge rule. It sets probed_at; every
    write carries the stored probed_at forward."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(f"{path.name}.lock")
    with open(lock, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)  # read old, merge, write as one step
        probed = None
        try:
            stored = json.loads(path.read_text())
            old, probed = stored.get("rate_limits"), stored.get("probed_at")
        except (OSError, ValueError, AttributeError):
            old = None
        now = int(time.time())
        merged = merge_limits(old, limits, now)
        if probe:
            merged.update({k: limits[k] for k, _ in WINDOWS if isinstance(limits.get(k), dict)})
            probed = now
        out = {"rate_limits": merged, "written_at": now}
        if is_num(probed):
            out["probed_at"] = probed
        _write_json(path, out, indent=None)
        # ponytail: unlinking under the lock can let a racing session lock a new inode; the worst case is one lost merge
        lock.unlink(missing_ok=True)


def usage_from_stream(text):
    """rate_limits from `claude -p --output-format stream-json` output: per rate_limit_event, each unifiedWindows
    five_hour/seven_day entry as {used_percentage: utilization*100, resets_at}; later events win; {} when none or malformed.
    Verified live 2026-11-26 (owa and default accounts, haiku turn): unifiedWindows held only seven_day, never five_hour, so a
    headless refresh cannot freshen the 5h window; its pace and hold read the old five_hour (kept while open) until a status line writes it."""
    out = {}
    for line in str(text).splitlines():
        try:
            ev = json.loads(line)
            wins = ev["rate_limit_info"]["unifiedWindows"] if ev.get("type") == "rate_limit_event" else None
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if not isinstance(wins, dict):
            continue
        for key, _ in WINDOWS:
            w = wins.get(key)
            if isinstance(w, dict) and is_num(w.get("utilization")) and is_num(w.get("resetsAt")):
                out[key] = {"used_percentage": w["utilization"] * 100, "resets_at": w["resetsAt"]}
    return out


USAGE_REFRESH_SECS = 180  # a usage.json older than this is due a headless refresh


USAGE_PROBE_SECS = 1800  # a live probe at least this often, even while chats keep written_at fresh


def usage_refresh_due(acc, now):
    """True when the account's usage.json is missing, its written_at is older than USAGE_REFRESH_SECS, or its probed_at
    is missing or older than USAGE_PROBE_SECS."""
    u = read_usage(acc.name) or {}
    at, probed = u.get("written_at"), u.get("probed_at")
    return not is_num(at) or now - at > USAGE_REFRESH_SECS or not is_num(probed) or now - probed > USAGE_PROBE_SECS


def account_env(acc, env=None):
    """The env an account's claude runs under, edited in place (os.environ copy when None): CLAUDE_CONFIG_DIR removed, then set
    to the account's dir only when it is not the first account, since Claude Code reads a set var on the first (main) as
    "Not logged in" (job 2088). spawn and refresh_usage both build their env here."""
    env = dict(os.environ) if env is None else env
    env.pop("CLAUDE_CONFIG_DIR", None)
    if acc != accounts()[0]:
        env["CLAUDE_CONFIG_DIR"] = str(acc.dir)
    return env


# Headless helper calls load no MCP servers and run no hooks. A --tools list leaves out ToolSearch, so every connector's
# tools load in full: an estimate call sent 521k tokens on turn 1 (25k with these), 11% of all spend 2026-12-13/14.
SLIM_FLAGS = ("--strict-mcp-config", "--settings", '{"disableAllHooks": true}')


def refresh_usage(acc, run=subprocess.run, _real=subprocess.run):
    """Headless usage refresh: one tiny haiku turn under the account's CLAUDE_CONFIG_DIR, its rate_limit_event windows
    saved to the account's usage.json through save_limits whatever the exit code. True when it wrote, False when nothing parsed or on any failure (never raises).
    Under unittest the real subprocess.run is refused (False), so no test ever launches a headless claude."""
    if run is _real and "unittest" in sys.modules:
        return False
    try:
        with tempfile.TemporaryDirectory() as cwd:
            r = run(["claude", "-p", ".", "--output-format", "stream-json", "--verbose", "--max-turns", "1", "--model", "haiku", *SLIM_FLAGS],
                    cwd=cwd, env=account_env(acc), capture_output=True, text=True, timeout=90)
        # job 2088: the stream holds the rate_limit_event even when the probe exits nonzero, so the exit code is not checked
        limits = usage_from_stream(r.stdout)
        if not limits:
            return False
        save_limits(usage_path(acc.name), limits, probe=True)
        return True
    except Exception:
        return False


def cmd_statusline(text):
    """Claude Code's status line: save stdin's rate_limits to usage.json (temp file + os.replace), return the line."""
    try:
        limits = json.loads(text).get("rate_limits")
    except (ValueError, AttributeError):
        return ""
    if not isinstance(limits, dict):
        return ""  # no rate_limits (yet): leave the old file alone
    save_limits(usage_path(), limits)
    return " · ".join(f"{label} {round(w['used_percentage'])}%" for key, label in WINDOWS
                      if isinstance(w := limits.get(key), dict) and is_num(w.get("used_percentage")))


KNOWN_EXTS = {"py", "md", "json", "js", "jsx", "ts", "tsx", "html", "css", "sh", "yml", "yaml", "toml", "txt", "sql", "prisma", "mjs", "cjs"}


def repo_path(p):
    """True when a PATH_RE token can be a repo file: not a version number, a bracket-led token, a dotted code name (`board.spawn`),
    or a home/URL path without a known extension (`~/.local`, `/login`; `/other/repo/x.py` stays so outside_repo_files can see it)."""
    ext = p.rsplit(".", 1)[-1] in KNOWN_EXTS and "." in p
    if p[:1] in "([" or re.match(r"\d+(\.\d+)+$", p):
        return False
    return ext if p[:1] in "~/" else "/" in p or ext


def child_files(jobs_dir, job_id):
    """A child's Likely files: from spec.md, or from feature.md (plan-apply's Parallel: paths) while it has no spec.
    Its own `## Held files` list (other jobs' files, held_section) is dropped first (job 2170)."""
    for name in ("spec.md", "feature.md"):
        if (f := Path(jobs_dir) / job_id / name).is_file():
            return text_files(Path(jobs_dir).parent.parent, drop_held(f.read_text(encoding="utf-8", errors="replace")),
                              spec=name == "spec.md")
    return set()


def text_files(root, text, spec=False):
    """child_files for one text in repo `root`: a spec.md's when `spec`, else a feature.md's (serve.py's shop_tick also
    reads a backlog item not claimed yet this way)."""
    if not spec and TERMINAL_BATCH_TITLE in text:
        # the Terminal batch has no spec: its files are the .claude/ paths its bullets name (not the bare `.claude/` folder)
        return {p for p in re.findall(r"`([^`\s]+)`", text)
                if p.startswith(".claude/") and len(p) > 8 and PATH_RE.match(p)}
    found = likely_files(text)
    if found or spec and re.search(r"^#+\s*Likely files", text, re.M | re.I):
        return found  # a Likely files heading that names no path still means "files unknown"
    # no spec, or a spec with no Likely files section: the paths the text names; slash-less names must resolve in git
    root = Path(root)
    tracked = git_tracked(root)
    # a folder named in prose (`src/lib/`, a place to look) would hold every file under it, so only a Likely files heading may name one
    return {full_path(root, p, tracked)
            for p in prose_paths(text) if "/" in p and not p.endswith("/")} | bare_name_paths(text, tracked)


def full_path(repo, path, tracked):
    """`path`, or the one tracked path ending in `/<path>` when it was named without its leading folder. A path that
    is tracked or exists on disk as written (even git-ignored, like scrum/backlog.md) is never remapped."""
    if path in tracked or (repo / path).exists():
        return path
    matches = [t for t in tracked if t.endswith("/" + path)]
    return matches[0] if len(matches) == 1 else path


def holder_files(jobs_dir, job):
    """An outside holder's files while it has no spec.md: the backticked PATH_RE paths in its feature.md, plus the
    paths its worktree diff touches (_route_diff). Prose words are never read, so an unwritten spec holds nothing; a folder
    (path ending /) is kept only when feature.md lists it under a Likely files heading."""
    try:
        text = (Path(jobs_dir) / job["id"] / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    diff = _route_diff(job) if job.get("worktree") else None
    folders = likely_files(text)  # a folder (path ending /) counts only under a Likely files heading, never named in prose
    return {p for p in re.findall(r"`([^`\s]+)`", text) if PATH_RE.match(p) and repo_path(p) and (not p.endswith("/") or p in folders)} \
        | set(diff[1] if diff else ())


def strip_line_ref(token):
    """token without one trailing `:<line>`, `:<line>-<line>` or `:<line>:<col>` (`a.py:12-40` -> `a.py`)."""
    return re.sub(r":\d+(?:-\d+|:\d+)?$", "", token)


def prose_paths(text):
    """Every backticked token, and every bare token with a /, in text that matches PATH_RE."""
    def wraps(t):  # True when the first ( closes at the last char: `(a/b.ts)` wraps, `(shop)/page.tsx` does not
        depth = 0
        for i, c in enumerate(t):
            depth += (c == "(") - (c == ")")
            if depth == 0:
                return i == len(t) - 1
        return False

    def unparen(t):  # an unmatched leading ( or trailing ) is prose punctuation; a balanced pair is a Next.js route folder
        if t.count("(") != t.count(")"):
            t = t[1:] if t.startswith("(") else t[:-1] if t.endswith(")") else t
        elif t.startswith("(") and wraps(t):
            t = t[1:-1]  # a pair wrapping the whole token is prose: `(e2e/x.spec.ts).`
        return t
    bare = (unparen(strip_line_ref(t.rstrip(".,;:"))) for t in re.sub(r"`[^`]*`", " ", text).split())
    ticked = (strip_line_ref(p) for p in re.findall(r"`([^`\s]+)`", text))
    return {p for p in ticked if PATH_RE.match(p) and repo_path(p)} | \
           {t for t in bare if PATH_RE.match(t) and repo_path(t) and "/" in t}


_GIT_TRACKED = {}  # repo -> (stat of its .git/index, the `git ls-files` list taken at that stat)
_GIT_TRACKED_LOCK = threading.Lock()


def git_tracked(repo):
    """`git ls-files` of repo as a list, or [] with no repo or when git fails. The last list is reused while the stat of
    the repo's .git/index (inode, mtime_ns, size) is unchanged (jobs 2945, 2948: one run per child took 16 s)."""
    try:
        st = (Path(repo) / ".git" / "index").stat()
        key = (st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        key = None  # no index to trust (a worktree's .git is a file, a fresh repo): list every time
    with _GIT_TRACKED_LOCK:
        if key and (hit := _GIT_TRACKED.get(str(repo))) and hit[0] == key:
            return list(hit[1])
        try:
            out = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True, timeout=20, check=True).stdout.splitlines()
        except (OSError, subprocess.SubprocessError):
            return []
        if key:
            _GIT_TRACKED[str(repo)] = (key, out)
        return list(out)


def bare_name_paths(text, tracked):
    """Tracked full paths for the slash-less file names in text (`useX.ts`) that exactly one tracked entry (git_tracked) carries by base name."""
    names = {strip_line_ref(t.lstrip("`(").rstrip(".,;:`)")) for t in text.split()}
    names = {n for n in names if "/" not in n and PATH_RE.match(n) and repo_path(n)}
    return {m[0] for n in names if len(m := [t for t in tracked if t.rsplit("/", 1)[-1] == n]) == 1}


def shared_files(a, b):
    """The paths of a that clash with b: equal, or one is a folder holding the other (`src/app/` holds `src/app/x.ts`).
    Of each clashing pair the longer path is kept. A path with a folder segment named `scrum` is skipped on both sides:
    no job commits under the board's own scrum/ folder (job 2815)."""
    under = lambda p, q: q.startswith(p.rstrip("/") + "/")
    skip = lambda p: "scrum" in p.split("/")[:-1]
    return {max(p, q, key=len) for p in a if not skip(p) for q in b if not skip(q) and (p == q or under(p, q) or under(q, p))}


def likely_files(spec_text):
    """The backtick-quoted paths in a spec's `## Likely files` section, plus the first token of each bullet that has no backticks."""
    found = set()
    for line in (md_section(spec_text, "Likely files") or "").splitlines():
        if "`" in line:
            found.update(re.findall(r"`([^`\s]+)`", line))
        elif line.startswith("- ") and line[2:].split():
            found.add(re.sub(r"[:,]$", "", line[2:].split()[0]))
    return {p for p in found if PATH_RE.match(p) and repo_path(p)}


def spec_funcs(jobs_dir, job_id):
    """likely_funcs of a job's spec.md, or {} with no readable spec."""
    try:
        return likely_funcs((Path(jobs_dir) / job_id / "spec.md").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def likely_funcs(spec_text):
    """{path: set of function names} for each `## Likely files` bullet whose backticked path is followed by
    `(functions: a, b)`; slot_conflict uses them so fast jobs may share a BIG_SHARED_FILES path."""
    found = {}
    for line in (md_section(spec_text, "Likely files") or "").splitlines():
        if m := re.match(r"\s*- `([^`\s]+)`.*?\(functions:\s*((?:[^()]|\(\))*)\)", line):
            names = {n.strip(" `").removesuffix("()") for n in m.group(2).split(",")} - {""}
            if names:
                found.setdefault(m.group(1), set()).update(names)
    return found


def parse_plan(text):
    """(goal, tickets) from plan.md, or SystemExit naming the first problem. Each ticket's depends are ticket names."""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if first != "PLAN: READY":
        raise SystemExit(f"plan.md: first line must be PLAN: READY, not {first[:60]!r}")
    tickets, cur = [], None
    for line in (md_section(text, "Tickets") or "").splitlines():
        if m := TICKET_RE.match(line):
            cur = {"ticket": m.group(1), "title": m.group(2), "text": []}
            tickets.append(cur)
        elif cur is not None:
            key, sep, value = line.partition(":")
            if sep and PLAN_FIELDS.get(key.strip()) and PLAN_FIELDS[key.strip()] not in cur:
                cur[PLAN_FIELDS[key.strip()]] = value.strip()
            else:
                cur["text"].append(line)
    if not 2 <= len(tickets) <= 5:
        raise SystemExit(f"plan.md has {len(tickets)} tickets under ## Tickets; 2-5 allowed")
    names = [t["ticket"] for t in tickets]
    if len(set(names)) != len(names):
        raise SystemExit("plan.md: two tickets share a name")
    for t in tickets:
        name = t["ticket"]
        missing = next((k for k, v in PLAN_FIELDS.items() if v not in t), None)
        if missing or not t["title"]:
            raise SystemExit(f"plan.md {name}: missing {missing + ': line' if missing else 'title'}")
        deps = [] if t["depends"].lower() == "none" else [d.strip() for d in t["depends"].split(",") if d.strip()]
        if name in deps:
            raise SystemExit(f"plan.md {name}: depends on itself")
        if bad := [d for d in deps if d not in names]:
            raise SystemExit(f"plan.md {name}: depends on unknown ticket {bad[0]}")
        t["depends"] = deps
        # the backticked paths on a Parallel: yes line become the child's Likely files until its spec has some
        t["paths"] = [p for p in dict.fromkeys(re.findall(r"`([^`\s]+)`", t["parallel"])) if PATH_RE.match(p)]
        for key in ("parallel", "exposure"):
            if not (m := re.match(r"(yes|no)\b", t[key], re.I)):
                raise SystemExit(f"plan.md {name}: {key.capitalize()}: must start with yes or no")
            t[key] = m.group(1).lower() == "yes"
        t["text"] = "\n".join(t["text"]).strip()
    merged, todo = set(), {t["ticket"]: set(t["depends"]) for t in tickets}
    while todo:
        free = [k for k, deps in todo.items() if deps <= merged]
        if not free:
            raise SystemExit(f"plan.md: dependency cycle among {', '.join(sorted(todo))}")
        merged.update(free)
        for k in free:
            del todo[k]
    exposure = [t for t in tickets if t["exposure"]]
    if len(exposure) != 1:
        raise SystemExit(f"plan.md has {len(exposure)} Exposure: yes tickets; exactly 1 allowed")
    if tickets[-1] is not exposure[0]:
        raise SystemExit(f"plan.md: the Exposure: yes ticket {exposure[0]['ticket']} must be the last ticket")
    return (md_section(text, "Goal") or "").strip(), tickets


def add_child(root, board, parent, t, depends_on, goal, plain=False):
    """Create one waiting child job for ticket t and write its feature.md (just t's text when plain).
    Caller holds the board lock. It copies the parent's started_by (runall when the parent has none)."""
    job_id = add_job(root, board, short_title(t["title"]), started_by=parent.get("started_by") or "runall")
    setup = t.get("setup", "none")
    setup = None if setup.lower() == "none" else setup
    feature = feature_text(t["text"], t.get("points")) if plain else \
        f"{t['title']}\n\n{t['text']}\n\nTicket {t['ticket']} of BigBoy {parent['id']}: {parent['title']}.\n" \
        + (f"Goal: {goal}\n" if goal else "") + f"Hard stops: {t.get('hard', 'none')}\n" \
        + (f"Human setup: {setup}\n" if setup else "") \
        + ("\n## Likely files\n" + "".join(f"- `{p}`\n" for p in t["paths"]) if t["parallel"] and t.get("paths") else "")
    (Path(root) / "jobs" / job_id / "feature.md").write_text(feature)
    board["jobs"][-1].update(stage="waiting", files=["feature.md"], parent=parent["id"], ticket=t["ticket"],
                             depends_on=depends_on, parallel=t["parallel"], setup=setup and "pending", setup_text=setup)
    return job_id


def cmd_plan_apply(root, parent_id, fix=False):
    """Create the children from plan.md (or, with fix, the one FIX child from bigboy-review.md) under the lock.
    Every check runs before the first job is created, so a refused plan creates nothing. The parent gets a childSpecs
    mark (child_specs_pending) until BigBoy step 3's `ready --specs-done`."""
    d = Path(root) / "jobs" / check_id(parent_id)
    read = lambda name: (d / name).read_text(encoding="utf-8", errors="replace") if (d / name).is_file() else ""
    with locked_board(root) as board:
        parent = live(board, parent_id)
        kids = parent.get("children") or []
        if fix:
            if not kids:
                raise SystemExit(f"job {parent_id} has no children yet; run plan-apply without --fix first")
            if any(find(board, k).get("ticket") == "FIX" for k in kids):
                raise SystemExit(f"job {parent_id} already has its one FIX child")
            text = (md_section(read("bigboy-review.md"), "Fix ticket") or "").strip()
            if not text:
                raise SystemExit(f"job {parent_id}: bigboy-review.md has no ## Fix ticket text")
            ticket = {"ticket": "FIX", "title": f"Fix {parent['title']}", "text": text, "parallel": False}
            new = [add_child(root, board, parent, ticket, [], "")]
        else:
            if kids:
                raise SystemExit(f"job {parent_id} already has children: {', '.join(kids)}")
            goal, tickets = parse_plan(read("plan.md"))
            ids = {}
            for t in tickets:  # create all first: a ticket may depend on one listed after it
                ids[t["ticket"]] = add_child(root, board, parent, t, [], goal)
            for t in tickets:
                find(board, ids[t["ticket"]])["depends_on"] = [ids[x] for x in t["depends"]]
            new = list(ids.values())
        # childSpecs: no claim until BigBoy step 3's `ready --specs-done` (child_specs_pending)
        parent.update(children=kids + new, stage="running", reason=None, updatedAt=now(), childSpecs=now())
        parent["files"], parent["diverged"] = job_files(d), diverged(d)
        return {"children": new}


def match_words(text, match):
    """True when text holds every whitespace-separated word of match, case-insensitive; a blank match matches nothing."""
    words = match.lower().split()
    return bool(words) and all(w in text.lower() for w in words)


def cmd_runall_start(root, match=None):
    """One Run-all parent whose waiting children are every open backlog item, claimed in priority order (priority_key) under the lock.
    An item that waits, directly or through its prerequisites, on a job claimed outside this run stays open, and so does
    one held by an {after repo:job} marker or the requeue loop guard (waiting_on), with every item that needs it. A child
    whose item needs another item claimed here depends_on that sibling's child. An item waiting on Human setup stays
    open, and so does every item that needs it. With match only items match_words accepts are claimed: the rest are held,
    so a matching item that needs one stays open too. Cool-down refuses it (COOLING_CLAIM). The parent gets a
    childSpecs mark, as in cmd_plan_apply."""
    if cooling_down():
        raise SystemExit(COOLING_CLAIM)
    with locked_board(root) as board:
        lines, items = read_backlog(root)
        waits = {i["index"]: waiting_on(i, items, board) for i in items if not i["done"]}  # once: after refs read other boards
        held = {i["index"] for i in items if not i["done"]  # indexes of open items left open
                and (i["setup"] or not auto_claim_ok(root, i["text"]) or origin_open(i, board) or any(w not in i["needs"] for w in waits[i["index"]])
                     or match is not None and not match_words(i["text"], match))}
        while True:
            more = {i["index"] for i in items if not i["done"] and i["index"] not in held
                    and any(o["id"] == n and (o["done"] or o["index"] in held)
                            for n in waits[i["index"]] for o in items)}
            if not more:
                break
            held |= more
        todo = sorted((i for i in items if not i["done"] and i["index"] not in held), key=priority_key)
        if not todo:
            return {"id": None, "children": []}
        parent_id = add_job(root, board, "Run all", started_by="runall")
        parent = board["jobs"][-1]
        kids, by_id = [], {}
        for item in todo:
            t = {"ticket": None, "title": short_title(item["text"]), "text": item_feature(item), "parallel": True,
                 "points": item["points"]}
            kids.append(add_child(root, board, parent, t, [], "", plain=True))
            take_spec(root, item["text"], kids[-1])
            claim_item(lines, item, kids[-1])
            if item["id"]:
                by_id.setdefault(item["id"], []).append(kids[-1])
        for item, kid in zip(todo, kids):  # after all are created: an item may need one listed after it
            find(board, kid)["depends_on"] = list(dict.fromkeys(k for n in item["needs"] for k in by_id.get(n, [])
                                                                if k != kid))
        write_backlog(root, lines)
        parent.update(lane="runall", stage="running", children=kids, updatedAt=now(), childSpecs=now())  # as plan-apply
        return {"id": parent_id, "children": kids}


MIN_FREE_RAM_PCT = 20  # machine_ok: no new claim or resume below this much free RAM
MIN_FREE_DISK_GB = 10  # ... or below this much free disk on the repo volume
MAX_SWAP_PCT = 25  # ... or with more swap in use than this much of physical RAM (4 GB on 16 GB): memory_pressure's
#                    free % counts inactive pages as free, so 19 sessions ran at "32% free" with 9 GB swapped (2026-10-24).
#                    A share of RAM, not of the swap file: macOS resizes the swap file as it frees, so used/total lies too
MAX_CPU_BUSY_PCT = 90  # ... or with the CPU busier than this (cpu_busy_pct, 0-100 over all cores): under about 10% idle an
#                       8-core Mac has less than one core free, where E2E runs and next dev start time out; below it more
#                       sessions still add throughput. The load is gated too (MAX_CPU_LOAD_PCT): busy % misses threads
#                       queued behind the cores, and the 1-minute average lets a post-reboot spike (681%) clear in minutes
MAX_CPU_LOAD_PCT = 300  # ... or with the 1-minute load average above this share of the cores (cpu_load_pct): load 13.4 on 8
#                        cores (168%) timed out next dev, jest and Playwright while busy read 51% (2026-10-26, job 459);
#                        150 -> 300 by job 958: load counts disk/swap waits; 150 held claims ~16 h in 3 days at 30% idle
# Jobs 1373, 1403, 1420, 1386: cache-tax drops a cold session's wake prompt, so the -p session exits mid-job.
# Job 1240: agent-model-clamp.py keeps a sonnet/haiku-pinned scrum agent off an Opus `model` override; --settings
# hooks merge with settings.json's (code.claude.com/docs/en/hooks: "Hook entries merge across settings levels")
# Job 3130: send-guard.py denies gmail-send.py and imsg-send.sh sends to anyone but Trevor
NO_CACHE_TAX = json.dumps({"enabledPlugins": {"cache-tax@claude-code-mods": False}, "hooks": {"PreToolUse": [
    {"matcher": matcher, "hooks": [{"type": "command", "command": "python3 " + shlex.quote(
        str(Path(__file__).resolve().parent / script))}]}
    for matcher, script in (("Agent|Task", "agent-model-clamp.py"), ("Bash", "send-guard.py"))]}})
SESSION_NICE = 10  # spawn: every headless claude -p session runs at this nice level, below Trevor's own apps
MAX_LAUNCH_CPU_LOAD_PCT = 500  # serve.spawn queues every non-manual job launch (resume, approve, rework, start) above this load
CPU_SAMPLES = 3  # cpu_busy_pct: the mean of at most this many watchdog samples (record_cpu_sample) ...
CPU_SAMPLE_SECS = 300  # ... from the last this many seconds (about 3 watchdog ticks), so one spike never flips the gate
SWAP_FREE_RAM_PCT = 35  # ... but swap alone is stale (macOS keeps it until pressure returns): it blocks only below this free RAM
SWAP_GROWTH_SECS = 600  # ... or when swap grew within this window (2026-10-25: idle machine, 71% free, blocked for an hour)
IDLE_HOLD_SECS = 1800  # machine_ok: a memory warn or swap hold with no live session releases one claim after this long
#                        (2026-11-24: warn with no job running and the biggest process 0.3 GB held the queue about 14 h)
WARN_SESSIONS = 3  # vm_pressure_reason: up to this many live sessions, kernel level 2 with free RAM at SWAP_FREE_RAM_PCT or
#                    more and swap flat is no reason (Trevor 2026-11-23: held 81% of a day at 36-43% free, 1 session live).
#                    pulse.log 11-10 to 11-23, 15 min after a warn: critical 0 of 749 readings at 0-4 sessions, 5.4% of 445 at 5+
SESSION_RAM_PCT = 5  # ram_room: share of RAM one new headless session takes when session_rss_pct is unknown; tune here
LIGHT_SESSION_RAM_PCT = 3  # ram_room(light=True): a fast or simple job's share (no E2E, related tests only), never above
#                           the standard share; a guess, tune here
MIN_SESSION_RAM_PCT = 2  # ram_room: the measured share (session_rss_pct) never counts below this (claude only, not its children)
MAX_SESSIONS = 14  # machine_ok: headless sessions may hold 70% of RAM in all (SESSION_RAM_PCT each); the rest is macOS and
#                   apps. Derived from the RAM share, not the fixed 8 job 279 removed; 19 sessions crashed the Mac (2026-10-24).
#                   14, not 12: Trevor keeps it as a backstop until further notice in case the RAM reading misleads (job 284)
SESSION_RAMP_SECS = 120  # ram_room: a session younger than this has not grown into its RAM yet, so free RAM % overstates
#                          the room; two projects claiming within that minute both burst (the 2026-10-24 pile-up)
MAX_YOUNG_SESSIONS = 2  # ram_room: at most this many sessions younger than SESSION_RAMP_SECS at once, so starts ramp 2 per
#                         2 min and the CPU gates see each pair's load first (2026-11-04: 10 started on wake, load 70 on 8 cores)
FREE_RAM_RE = re.compile(r"System-wide memory free percentage: (\d+(?:\.\d+)?)%")  # memory_pressure; serve.py: the shop Mac


_READINGS = threading.local()  # machine_readings(): .cache is a dict on a thread inside the block, None outside


@contextmanager
def machine_readings():
    """While open on this thread, free_ram_pct, swap_used_pct, vm_pressure_level, session_ages and session_rss_pct keep
    their first value (a None too), so a pass that checks several held launches runs memory_pressure, sysctl and ps once
    (job 2309). spawn drops the values when it starts a session, so a start later in the pass is still counted (job 624).
    Nested blocks share the outer one's values."""
    outer = getattr(_READINGS, "cache", None)
    if outer is None:
        _READINGS.cache = {}
    try:
        yield
    finally:
        if outer is None:
            _READINGS.cache = None


def _once_per_readings(fn):
    """Return fn's first value while machine_readings() is open on this thread (a list result is copied)."""
    @functools.wraps(fn)
    def wrapper():
        cache = getattr(_READINGS, "cache", None)
        if cache is None:
            return fn()
        if fn.__name__ not in cache:
            cache[fn.__name__] = fn()
        got = cache[fn.__name__]
        return list(got) if isinstance(got, list) else got
    return wrapper


@_once_per_readings
def free_ram_pct():
    """System-wide free memory in percent, or None when unknown (no memory_pressure, as on Linux). SCRUM_FREE_RAM
    stands in for the reading."""
    fake = os.environ.get("SCRUM_FREE_RAM")
    if fake:
        return float(fake)
    try:
        out = subprocess.run(["/usr/bin/memory_pressure"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = FREE_RAM_RE.search(out)
    return float(m.group(1)) if m else None


@_once_per_readings
def swap_used_pct():
    """Swap in use as a percent of physical RAM, or None when unknown (no sysctl, as on Linux, or unreadable output).
    SCRUM_SWAP_PCT stands in for the reading."""
    fake = os.environ.get("SCRUM_SWAP_PCT")
    if fake:
        return float(fake)
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", "vm.swapusage", "hw.memsize"], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"used = ([\d.]+)M.*\n(\d+)\s*$", out)
    return float(m.group(1)) * 1048576 / int(m.group(2)) * 100 if m and int(m.group(2)) else None


@_once_per_readings
def vm_pressure_level() -> int | None:
    """The kernel's memory pressure level (1 normal, 2 warn, 4 critical), or None when unknown (no sysctl, as on Linux,
    or a non-integer reading). Unlike free_ram_pct it does not count inactive pages as free: on 2026-11-17 it read 2
    while free RAM flickered between 32% and 61% (job 966). SCRUM_VM_PRESSURE stands in for the reading."""
    fake = os.environ.get("SCRUM_VM_PRESSURE")
    if fake:
        return int(fake)
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True,
                             text=True, timeout=10).stdout
        return int(out.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def cpu_busy_sample():
    """How busy the CPU is right now, 0-100 over all cores: 100 - idle from top's second sample (the first covers no
    interval). Takes 1-2 s, so only the serve.py watchdog calls it (record_cpu_sample). None when unknown (no top -l, as
    on Linux, a timeout or no CPU usage line)."""
    try:
        out = subprocess.run(["top", "-l", "2", "-n", "0", "-s", "1"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    idle = re.findall(r"CPU usage: .*?(\d+(?:\.\d+)?)% idle", out or "")
    return 100 - float(idle[-1]) if idle else None


def cpu_log_path():
    return os.environ.get("SCRUM_CPU_LOG") or os.path.join(tempfile.gettempdir(), "scrum-cpu-log.json")


def cpu_samples(now):
    """The [time, busy] samples in the CPU log from the last CPU_SAMPLE_SECS; a missing or corrupt log has none."""
    try:
        return [[t, float(v)] for t, v in json.loads(Path(cpu_log_path()).read_text()) if now - t < CPU_SAMPLE_SECS]
    except (OSError, ValueError, TypeError):
        return []


def record_cpu_sample():
    """Append one cpu_busy_sample to SCRUM_CPU_LOG (default: system temp dir), keeping the last CPU_SAMPLES from the
    last CPU_SAMPLE_SECS. The serve.py watchdog is its one writer, so no lock. A None sample is not recorded; with
    SCRUM_CPU_BUSY_PCT set it does nothing."""
    if os.environ.get("SCRUM_CPU_BUSY_PCT"):
        return
    busy = cpu_busy_sample()
    if busy is None:
        return
    now = time.time()
    keep = (cpu_samples(now) + [[now, busy]])[-CPU_SAMPLES:]  # read before open(..., "w") truncates the log
    try:
        with open(cpu_log_path(), "w") as fh:
            json.dump(keep, fh)
    except OSError:
        pass


def cpu_busy_pct():
    """The mean of the CPU log's recent samples (cpu_samples), or None when there are none. Never runs top: the
    dashboard reads it every 2 s. SCRUM_CPU_BUSY_PCT stands in for the reading."""
    fake = os.environ.get("SCRUM_CPU_BUSY_PCT")
    if fake:
        return float(fake)
    samples = cpu_samples(time.time())
    return sum(v for _, v in samples) / len(samples) if samples else None


def cpu_load_pct():
    """The 1-minute load average as a percent of all cores (100 = one runnable thread per core), or None when unknown
    (no getloadavg, or no core count). The kernel already smooths it, so no sample log; the 5-minute one read near 0
    right after sleep, so a wake burst passed it. SCRUM_CPU_LOAD_PCT stands in
    for the reading."""
    fake = os.environ.get("SCRUM_CPU_LOAD_PCT")
    if fake:
        return float(fake)
    try:
        load = os.getloadavg()[0]
    except (OSError, AttributeError):
        return None
    cores = os.cpu_count()
    return load / cores * 100 if cores else None


def free_disk_gb(path):
    """Free disk in GB on path's volume, or None when unknown. SCRUM_FREE_DISK_GB stands in for the reading."""
    fake = os.environ.get("SCRUM_FREE_DISK_GB")
    if fake:
        return float(fake)
    try:
        return shutil.disk_usage(path).free / 1e9
    except OSError:
        return None


COOLING = "cooling down"  # machine_ok's reason (claim=True) while Trevor's cool-down flag is on
COOLING_CLAIM = f"{COOLING}: no new backlog claim. Fix: click Resume work in the header."


def cooldown_path(worker=None):
    """Trevor's cool-down flag (the dashboard's Cool down button): while it exists no new work starts on its own (backlog
    claims, Run-all and BigBoy child claims, wake-waiting, auto-continue, the next roadmap step, the
    bad-window digest); a running job finishes its agent step and parks at its next column (cmd_set, park_caller; job
    1994) until the flag is gone, and Trevor's own clicks still start work. The shop Mac (serve.shop_tick) and the
    cloud (cloud-claim, serve.offload_tick; Trevor 2026-12-05) are not held: they still claim and launch work while cool-down is on. worker= (a shop.workers() alias) names that worker's own flag beside it,
    cooldown-<alias> (its Cool down button in the meter): while it exists serve.shop_worker sends that worker no new work."""
    path = Path(os.environ.get("SCRUM_COOLDOWN") or Path.home() / ".claude" / "trevskills-scrum" / "cooldown")
    return path.with_name(f"cooldown-{worker}") if worker else path


def cooling_down(worker=None):
    return cooldown_path(worker).exists()


COOLDOWN_CHAT = "Cool down is on: nothing started. Resume work first, or click it on the dashboard."
COOLDOWN_GATED = ("start", "resume", "rework")  # `B spawn` actions that start work; approve and run-all are not held


def cooldown_spawn_refusal(root, action, bypass=False, caller=None):
    """None, or COOLDOWN_CHAT when `B spawn <id> <action>` must start nothing (job 2021): this Mac's cool-down flag is
    on, action starts work (COOLDOWN_GATED), --cooldown-bypass was not given, and caller (caller_claude_pid) is no board
    job's recorded pid. A running job session's own hand-off (simple, a BigBoy child start) is let through; a chat's
    start is held like an automatic claim. serve.py cooldown_refusal returns the same string for the dashboard API."""
    if action not in COOLDOWN_GATED or bypass or not cooling_down():
        return None
    if caller is not None and any(j.get("pid") == caller for j in read_board(root)["jobs"]):
        return None
    return COOLDOWN_CHAT


BOOTTIME_RE = re.compile(r"\bsec\s*=\s*(\d+)\s*,\s*usec\s*=\s*(\d+)")  # `sysctl -n kern.boottime`: { sec = N, usec = N } ...


def parse_boottime(text):
    """The boot time in epoch seconds from `sysctl -n kern.boottime` output (`{ sec = 1794958309, usec = 184855 } Tue
    Nov 17 15:31:49 2026`), found anywhere in `text` (serve.py's shop stats command prints it among other lines); None
    when no such line is there."""
    m = BOOTTIME_RE.search(text or "")
    return int(m[1]) + int(m[2]) / 1e6 if m else None


def boot_time():
    """This Mac's last boot in epoch seconds (`sysctl -n kern.boottime`, parse_boottime), or None when sysctl fails or
    its line does not parse."""
    try:
        out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_boottime(out)


def cooldown_stale(worker=None, boot=None):
    """True when the cool-down flag (worker's, else this Mac's) exists and its mtime is older than `boot`, the Mac's
    last boot in epoch seconds (job 1994: a restart ends the cool down, serve.py cooldown_boot_end). With no boot, this
    Mac's flag reads boot_time() (only once the flag exists, so no sysctl runs without one); a worker's flag never takes
    this Mac's boot. No flag, no boot time or a flag at or after the boot is never stale."""
    try:
        at = cooldown_path(worker).stat().st_mtime
    except OSError:
        return False
    if boot is None and worker is None:
        boot = boot_time()
    return boot is not None and at < boot


STAGE_MEDIAN_JOBS = 50  # job 1994: each lane's newest done jobs whose stage spans stage_medians reads
SHOP_ETA_WALK = ("spec", "build", "check", "review")  # job 1994: the columns a shop job runs before it comes home


def _stage_spans(root, job_id, job):
    """[(stage, secs)] of one done local job from its file times, as _timing_row reads them (job 1994): spec from
    claimed-at.txt (when between feature.md and spec.md) else feature.md to spec.md; build from the latest of the last
    mark, the build start log (_build_start) and the previous round's newest file to build.md (build.md is the last
    round's); check to the last round's check.md; review to that round's newest review-*.md; approve to decision.md;
    merging to the board's updatedAt, only when approve was the stage just before it (job 2688: a simple job writes
    no decision.md, so its whole life from the first mark would read as a merge). A missing file skips its stage, so
    the next one runs from the last mark; a negative span is dropped and moves nothing."""
    folder = Path(root) / "jobs" / job_id
    spec_at = _mtime(folder / "spec.md")
    created = _mtime(folder / "feature.md") or spec_at
    try:  # cmd_ready's claim, sane only between feature.md and spec.md
        claimed = float((folder / "claimed-at.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        claimed = None
    prev = claimed if claimed and created and created <= claimed <= (spec_at or claimed) else created
    rounds = sorted((int(p.name[6:]), p) for p in folder.glob("round-*") if re.fullmatch(r"round-\d+", p.name) and p.is_dir())
    last = rounds[-1][1] if rounds else None
    before = max((t for q in rounds[-2][1].iterdir() if (t := _mtime(q))), default=None) if len(rounds) > 1 else None
    out = []
    for stage, end, starts in (("spec", spec_at, ()), ("build", _mtime(folder / "build.md"), (before, _build_start(root, job_id))),
                               ("check", _mtime(last / "check.md") if last else None, ()),
                               ("review", max((t for q in last.glob("review-*.md") if (t := _mtime(q))), default=None) if last else None, ()),
                               ("approve", _mtime(folder / "decision.md"), ()), ("merging", _epoch(job.get("updatedAt")), ())):
        start = max((t for t in (prev, *starts) if t is not None), default=None)
        if start is None or end is None or end < start or (stage == "merging" and (not out or out[-1][0] != "approve")):
            continue
        out.append((stage, end - start))
        prev = end
    return out


def stage_medians(root):
    """{(lane, stage): sorted span seconds} over each lane's STAGE_MEDIAN_JOBS newest done jobs (by updatedAt) on root's
    board, from _stage_spans (job 1994: the history cooldown_eta reads; job 2416: the spans themselves, so an overrun
    step can use the past spans longer than its elapsed time). Shop and API runs (board `worker`, `shop` or
    `runner` api) are skipped: their files are stamped when they come home, as _timing_row says. No lane is standard;
    an unreadable board gives {}."""
    try:
        jobs = [j for j in read_board(root)["jobs"] if isinstance(j, dict)]
    except (OSError, SystemExit, KeyError, TypeError):
        return {}
    picked = {}
    for j in sorted(jobs, key=lambda j: _epoch(j.get("updatedAt")) or 0, reverse=True):
        if j.get("stage") == "done" and isinstance(j.get("id"), str) and not (j.get("worker") or j.get("shop") or j.get("runner") == "api"):
            lane = picked.setdefault(j.get("lane") or "standard", [])
            if len(lane) < STAGE_MEDIAN_JOBS:
                lane.append(j)
    spans = {}
    for lane, done in picked.items():
        for j in done:
            for stage, secs in _stage_spans(root, j["id"], j):
                spans.setdefault((lane, stage), []).append(secs)
    return {k: sorted(v) for k, v in spans.items()}


def cooldown_eta(jobs, medians, now):
    """Epoch seconds when the last of `jobs` (the running steps) should end (job 1994; job 2416): each step's start
    (updatedAt) plus the median of the past spans in medians[(lane, stage)] (stage_medians' sorted lists; no lane:
    standard) that are longer than the time the step has already run, so an on time step ends at about its usual
    median and an overrun one at a later real end. A step that has run longer than every past span has no ETA: None,
    never a made up minute. A lane with no spans for merging (the same CI and squash merge in every lane; job 2688)
    uses medians[("standard", "merging")]. A stage-cloud shop job, whose column is not known here, walks SHOP_ETA_WALK from its
    "shop_at" (the dispatch epoch in jobs/<id>/shop-at.txt): a column whose plain median ends by now is finished, the
    first one that does not is the column now falls in and ends at its start plus the median of its spans longer than
    the time run in it; None once every column is finished. None too when nothing runs, or any step has no start or
    lacks the spans it needs."""
    ends = []
    for j in jobs:
        lane = j.get("lane") or "standard"
        if j.get("stage") == "cloud":
            start, walk = (j["shop_at"] if is_num(j.get("shop_at")) else None), SHOP_ETA_WALK
        else:
            start, walk = _epoch(j.get("updatedAt")), (j.get("stage"),)
        if start is None:
            return None
        end = None
        for stage in walk:
            spans = medians.get((lane, stage)) or (medians.get(("standard", stage)) if stage == "merging" else None)
            if not spans:
                return None
            if len(walk) == 1 or start + statistics.median(spans) > now:
                longer = [x for x in spans if x > now - start]  # a start in the future: all
                if not longer:
                    return None
                end = start + statistics.median(longer)
                break
            start += statistics.median(spans)
        if end is None:
            return None
        ends.append(end)
    return max(ends, default=None)


def shop_jobs_by_worker(clone=None):
    """Counter of the jobs in flight on the shop Macs per worker alias: every registered board's jobs in stage cloud
    with a `shop` field (no `worker` field: shopmac, the alias jobs ran under before workers.txt). `clone`: only the boards whose repo folder has that name, the jobs
    in the worker's ~/scrum-work/<clone>."""
    return Counter(j.get("worker") or "shopmac" for r in projects().values() if clone in (None, r.name)
                               for j in read_board(r / "scrum")["jobs"] if j.get("stage") == "cloud" and j.get("shop"))


def shop_quick_by_worker():
    """shop_jobs_by_worker's count of only the quick jobs (quick_job), so the rest of each worker's count is its builds
    against the reserved quick slot (serve.shop_slot_refusal)."""
    return Counter(j.get("worker") or "shopmac" for r in projects().values() for j in read_board(r / "scrum")["jobs"]
                   if j.get("stage") == "cloud" and j.get("shop") and quick_job(r / "scrum", j))


def swap_grew(swap):
    """True when swap is more than 1 point of RAM above the oldest reading of the last SWAP_GROWTH_SECS, or more than
    5 points above the lowest reading in that window (a large rebound after a fall). Records swap
    in SCRUM_SWAP_LOG (default: system temp dir), pruned to that window; a missing or corrupt file means no growth."""
    log = os.environ.get("SCRUM_SWAP_LOG") or os.path.join(tempfile.gettempdir(), "scrum-swap-log.json")
    now = time.time()
    try:
        keep = [[t, v] for t, v in json.loads(Path(log).read_text()) if now - t < SWAP_GROWTH_SECS]
    except (OSError, ValueError, TypeError):
        keep = []
    grew = bool(keep) and (swap - keep[0][1] > 1 or swap - min(v for _, v in keep) > 5)
    try:
        with open(log, "w") as fh:
            json.dump(keep + [[now, swap]], fh)
    except OSError:
        pass
    return grew


def vm_pressure_reason(new=None) -> str | None:
    """Why the kernel memory pressure level (vm_pressure_level) refuses new work: level 2 or more, else None (level 1 or
    an unknown reading). With `new` (the sessions about to start: machine_ok 1, heavy_hold 0; job 1312) level 2 is also
    no reason while the live sessions plus `new` are at most WARN_SESSIONS, free RAM is at least SWAP_FREE_RAM_PCT and
    swap is not growing (swap_grew); an unknown RAM or swap reading keeps the hold. Without `new` level 2 always refuses:
    the UI sweep and the full E2E on main (serve.py), which are no job's work."""
    level = vm_pressure_level()
    if level == 2 and new is not None:
        ram, swap = free_ram_pct(), swap_used_pct()
        if ram is not None and ram >= SWAP_FREE_RAM_PCT and swap is not None and not swap_grew(swap) \
                and live_sessions() + new <= WARN_SESSIONS:
            return None
    if level is not None and level >= 2:
        return f"memory pressure {'critical' if level >= 4 else 'warn'} (kernel level {level})"
    return None


def swap_pressing(ram, swap, limit):
    """True when swap is past `limit` and either free RAM is under SWAP_FREE_RAM_PCT or swap grew over the window."""
    return swap is not None and swap > limit and ((ram is not None and ram < SWAP_FREE_RAM_PCT) or swap_grew(swap))


def idle_hold_release(held) -> bool:
    """True when `held` (a memory warn or swap reason from machine_ok) has refused work for IDLE_HOLD_SECS with no live
    session, so one claim may start (job 1460). The first refusal time is kept in SCRUM_IDLE_HOLD (default: system temp
    dir, like swap_grew's log) and dropped when nothing is held or a session is live, so the next release waits another
    IDLE_HOLD_SECS. Critical memory pressure (kernel level 4+) never releases. The release is one line in pulse.log:
    {"t", "idle_release": reason}. An unreadable or unwritable file never releases."""
    log = Path(os.environ.get("SCRUM_IDLE_HOLD") or os.path.join(tempfile.gettempdir(), "scrum-idle-hold.json"))
    level = vm_pressure_level()
    if not held or (level is not None and level >= 4) or live_sessions() > 0:
        log.unlink(missing_ok=True)
        return False
    now = time.time()
    try:
        state = json.loads(log.read_text())
        since = float(state["since"])
    except (OSError, ValueError, TypeError, KeyError):
        state, since = {}, None
    if since is None or since > now:
        try:
            log.write_text(json.dumps({"since": now}))
        except OSError:
            pass
        return False
    if now - since < IDLE_HOLD_SECS:
        return False
    if not state.get("released"):  # one pulse line a release, not one a caller
        try:
            with open(pulse_path(), "a") as fh:
                fh.write(json.dumps({"t": int(now), "idle_release": held}) + "\n")
            log.write_text(json.dumps({"since": since, "released": now}))
        except OSError:
            pass
    return True


def machine_ok(path, manual=False, claim=False, own_load=False, cool=True, pace_light=False):
    """None when the machine has room for new work, else why not: cool-down (only for an automatic start of new or
    not-yet-started work, claim=True, and skipped for Trevor's manual clicks and with cool=False, the cloud runner's
    claim: serve.offload_tick), then free RAM, then the kernel memory
    pressure level (vm_pressure_reason: 4 and 3 refuse, 2 past its limits), then swap, then free
    disk, then CPU busy, then CPU load (the 5-minute load average over the cores; both CPU checks also skipped for
    manual clicks; CPU load also skipped with own_load, a resume whose own idle session is already in it: resume_gate),
    then the session ceiling (session_limit(): this Mac's adaptive limit, MAX_SESSIONS at most; job 3138). pace_light
    (behind-pace light work, pace_light(), job 3173) skips the CPU busy and CPU load checks only.
    Gates new claims, resumes and auto-continue starts only; a running job's heavy steps wait on heavy_hold instead.
    An unknown reading passes."""
    if claim and not manual and cool and cooling_down():
        return COOLING
    ram = free_ram_pct()
    if ram is not None and ram < MIN_FREE_RAM_PCT:
        return f"free RAM {ram:g}% (< {MIN_FREE_RAM_PCT}%)"
    swap = swap_used_pct()
    held = vm_pressure_reason(new=1)
    if not held and swap_pressing(ram, swap, MAX_SWAP_PCT):
        held = f"swap used {swap:.1f}% of RAM (> {MAX_SWAP_PCT}%)"
    if not idle_hold_release(held):
        if held:
            return held
    disk = free_disk_gb(path)
    if disk is not None and disk < MIN_FREE_DISK_GB:
        return f"free disk {disk:.1f} GB (< {MIN_FREE_DISK_GB} GB)"
    cpu = None if manual or pace_light else cpu_busy_pct()
    if cpu is not None and cpu > MAX_CPU_BUSY_PCT:
        return f"CPU busy {cpu:.0f}% (> {MAX_CPU_BUSY_PCT}%)"
    load = None if manual or own_load or pace_light else cpu_load_pct()
    if load is not None and load > MAX_CPU_LOAD_PCT:
        return f"CPU load {load:.0f}% of {os.cpu_count()} cores (> {MAX_CPU_LOAD_PCT}%)"
    live, ceiling = live_sessions(), session_limit()
    if live >= ceiling:
        return f"{live} sessions running (ceiling {ceiling})"
    return None


def heavy_hold(warn_ok=False, cpu=True) -> str | None:
    """machine_ok's CPU load reason (skipped with cpu=False, for a now task's hand start), else its memory pressure reason (vm_pressure_reason, kernel level 2+), else its swap
    reason, else None: gates running jobs' Build, Test/Typecheck/Lint, E2E and render.py starts (buildlock.py on
    build.lock, check.lock and e2e.lock, render.py; jobs 1227, 1312) and the hot stop of a UI sweep or full E2E on main
    (serve.py hot_stop_tick). No cool-down, disk, busy or session check; free RAM is read only when swap is over
    MAX_SWAP_PCT. An unknown reading passes. warn_ok=True lets kernel level 2 (warn) pass, so the swap check still
    runs; critical, CPU load and swap still hold (serve.py hot_stop_tick keeps a full E2E that caused the warn)."""
    load = cpu_load_pct() if cpu else None
    if load is not None and load > MAX_CPU_LOAD_PCT:
        return f"CPU load {load:.0f}% of {os.cpu_count()} cores (> {MAX_CPU_LOAD_PCT}%)"
    if (mem := vm_pressure_reason(new=0)) and not (warn_ok and vm_pressure_level() == 2):
        return mem
    swap = swap_used_pct()
    if swap is not None and swap > MAX_SWAP_PCT and swap_pressing(free_ram_pct(), swap, MAX_SWAP_PCT):
        return f"swap used {swap:.1f}% of RAM (> {MAX_SWAP_PCT}%)"
    return None


def hand_hold(root, now_task=False) -> str | None:
    """Why Trevor's hand start (Run now, Start now, a chat hand-off) of a not-yet-started job waits: heavy_hold, else
    machine_ok(root, manual=True) (memory, swap, disk; no CPU checks), else None (job 1312). With now_task (see now_task),
    heavy_hold skips its CPU load check too."""
    return heavy_hold(cpu=not now_task) or machine_ok(root, manual=True)


LIGHT_LANES = ("fast", "simple", "task")  # light_job: lanes that run no E2E, so ram_room sizes them at LIGHT_SESSION_RAM_PCT


def job_lane(root, job: dict):
    """The job's board `lane`; with none, feature.md's header `Lane:`, or, with no such line there, spec.md's. None when
    the job has no id, no folder or no lane."""
    lane = job.get("lane")
    if not lane and job.get("id"):
        d = Path(root) / "jobs" / str(job["id"])
        lane = header_value(d / "feature.md", "Lane", LANES) or header_value(d / "spec.md", "Lane", LANES)
    return legacy_lane(lane)


def now_task(root, job: dict, manual: bool = False) -> bool:
    """A `start` of a Lilguy lane job (job_lane task) that is Trevor's: `manual`, his queued click (play_queued_manual)
    or a parentless hand start (started_by "hand"). A Run all or BigBoy child nobody clicked is not one. It skips the CPU
    gates, goes first in the hand queue and runs one at a time (serve.spawn)."""
    trevors = manual or job.get("play_queued_manual") or not job.get("parent") and job.get("started_by") == "hand"
    return bool(trevors) and job_lane(root, job) == "task"


QUICK_LANES = ("fast", "simple", "task")  # job 3106: the lanes an urgent job may take a shop worker's reserved slot in


def quick_job(root, job: dict) -> bool:
    """A job added with urgency Now (`urgent`) whose job_lane is in QUICK_LANES: it may take a shop worker's
    reserved quick slot."""
    return bool(job.get("urgent")) and job_lane(root, job) in QUICK_LANES


def _has_ui_no(text) -> bool:
    """True when project.md text has a `- Has UI:` line whose first word is `no`; a missing line is False."""
    ui = _project_list(text, "Has UI")
    return bool(ui) and ui[0].lower().rstrip(".,;:") == "no"


def _project_light(root) -> bool:
    """True when root/project.md has a `- Build:` line of `none` and a `- Has UI:` line whose first word is `no`;
    a missing file or line is False."""
    try:
        text = (Path(root) / "project.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _project_list(text, "Build") == [] and _has_ui_no(text)


def project_has_no_ui(root) -> bool:
    """True when root/project.md says `- Has UI: no` (_has_ui_no); a missing file or line is False."""
    try:
        return _has_ui_no((Path(root) / "project.md").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False


def _ask_only_ops_data(root, job: dict) -> bool:
    """True when the job is ops-data (the board `kind`, else feature.md's `Kind:` line) and feature.md has no `Run: `
    line, so it only asks Trevor and runs nothing (job 1872). No Jev call; a missing id or feature.md is False."""
    if not job.get("id"):
        return False
    try:
        text = (Path(root) / "jobs" / str(job["id"]) / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return (job.get("kind") == "ops-data" or ops_kind(text) == "ops-data") and not RUN_LINE_RE.search(text)


def light_job(root, job: dict, project_light=None) -> bool:
    """True when the job's lane (job_lane) is in LIGHT_LANES, project.md says no Build and no UI (_project_light), or
    it is an ops-data job with no `Run: ` line (_ask_only_ops_data). A job with no id or no folder is not light by lane.
    `project_light` (a caller's one _project_light(root) read, job 3186) skips that project.md read."""
    return job_lane(root, job) in LIGHT_LANES or (_project_light(root) if project_light is None else project_light) \
        or _ask_only_ops_data(root, job)


HEAVY_PER_MAC = 2  # job 1314: heavy jobs (heavy_job) this Mac runs at once; further heavy work waits for the shop Mac.
#                   Job 3138: the start and no-file value of heavy_limit, which serve.py's mac_limit_tick moves
HEAVY_PER_MAC_MAX = 4  # job 3138: the highest heavy_limit climbs to (the shop's most, shop.AUTO_CEILING // 2)
SHOP_HEAVY_PER_WORKER = 1  # the fewest heavy jobs one shop worker runs at once: shoplimit.heavy_slots' floor (job 3098)


def mac_limits() -> dict:
    """{"sessions": state, "heavy": state} from mac_limit_path() (shoplimit.next_limit states; job 3138); {} when the
    file is missing, unreadable or not a JSON object, and a record that is not an object is left out. Under unittest
    it reads only with SCRUM_REGISTRY or SCRUM_MAC_LIMIT set, so no test reads the real file (as serve.shop_limits)."""
    if "unittest" in sys.modules and not (os.environ.get("SCRUM_REGISTRY") or os.environ.get("SCRUM_MAC_LIMIT")):
        return {}
    try:
        data = json.loads(mac_limit_path().read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _mac_limit(name):
    """The stored limit of mac_limits()[name], or None when missing or not a positive int."""
    v = mac_limits().get(name, {}).get("limit")
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else None


def session_limit() -> int:
    """How many headless sessions this Mac runs at once (job 3138): the stored session limit clamped to WARN_SESSIONS
    .. MAX_SESSIONS, or MAX_SESSIONS with none. A limit under the live count refuses new starts only."""
    v = _mac_limit("sessions")
    return MAX_SESSIONS if v is None else max(WARN_SESSIONS, min(v, MAX_SESSIONS))


def heavy_limit() -> int:
    """How many heavy jobs this Mac runs at once (job 3138): the stored heavy limit clamped to 1 .. HEAVY_PER_MAC_MAX,
    or HEAVY_PER_MAC with none."""
    v = _mac_limit("heavy")
    return HEAVY_PER_MAC if v is None else max(1, min(v, HEAVY_PER_MAC_MAX))


def heavy_job(root, job: dict, parent_lane=None, items=None) -> bool:
    """True when `job` is heavy (job 1314: it runs jest, tsc and lint). A board job (it has a `stage`): job_lane
    standard or debug, no readable lane (crash prevention; with points read by _job_points, light under BIG_POINTS), or a child of a BigBoy parent (`parent_lane` bigboy, else
    the parent's lane on root's board). A backlog item (no `stage`): points of BIG_POINTS or more; with no points, a
    `Lane:` of its pre-written spec or its text that is not fast or simple, and no `Lane:` at all; any other points
    are light. `items` (read_backlog(root)[1], job 2323) goes to _job_points. Never in a no-git project (no_git): an edit job runs none of them, and has no lane until its Route."""
    if no_git(root):
        return False
    if "stage" in job:
        if parent_lane is None and job.get("parent"):
            try:
                parent_lane = job_lane(root, find(read_board(root), job["parent"]))
            except (SystemExit, OSError):
                parent_lane = None
        lane = job_lane(root, job)
        if parent_lane != "bigboy" and lane is None and job.get("id"):
            try:
                pts = _job_points(root, job["id"], items)  # job 1631: no readable lane, so its points decide, as a backlog item's do
            except (SystemExit, OSError):
                pts = None
            if pts is not None:
                return pts >= BIG_POINTS
        return parent_lane == "bigboy" or lane in ("standard", "debug", None)
    points = job.get("points")
    if points is not None:
        return points >= BIG_POINTS
    text = str(job.get("text") or "")
    lane = header_value(spec_path(root, text), "Lane", LANES) if text else None
    if not lane:
        lane = header_in(feature_text(text), "Lane", LANES)  # job 3150: only a clause feature_text pins, never prose
    return lane not in LIGHT_LANES


def heavy_jobs(root, skip=None) -> list[dict]:
    """The heavy_job jobs on this Mac's boards (job 1314), as their board dicts: jobs on any registered board (and
    root's, first) in a WATCHED stage with no `shop` field, no queued launch and not paused by Trevor (a paused job runs
    no session), except the job id `skip` on root's board. Reads each board.json once (job 2544)."""
    here = Path(root).resolve()
    roots = {here: Path(root)}
    for repo in projects().values():
        roots.setdefault((repo / "scrum").resolve(), repo / "scrum")
    out = []
    for key, r in roots.items():
        try:
            jobs = read_board(r)["jobs"]
        except (SystemExit, OSError):
            continue
        by_id = {j["id"]: j for j in jobs}
        for j in jobs:
            if j.get("stage") not in WATCHED or j.get("shop") or j.get("queued_launch") or j.get("paused") \
                    or (skip == j["id"] and key == here):
                continue
            pl = job_lane(r, by_id[j["parent"]]) if j.get("parent") in by_id else None
            if heavy_job(r, j, parent_lane=pl):
                out.append(j)
    return out


def heavy_ids(root, skip=None) -> list[str]:
    """The ids of heavy_jobs(root, skip)."""
    return [j["id"] for j in heavy_jobs(root, skip)]


def heavy_counted(root, skip=None) -> tuple[list[str], int]:
    """(heavy_ids(root, skip), how many of them count): the heavy jobs whose own session is alive, headless or
    interactive, by session_alive_fn() (jobs 1381, 1392: a WATCHED job with no running session fills no slot; job 2689:
    live_sessions() counts every headless session, light ones and other projects' included, so it never bounds this).
    One heavy_jobs read feeds both, so each board.json is parsed once per call (job 2544)."""
    jobs = heavy_jobs(root, skip)
    ids = [j["id"] for j in jobs]
    if not ids:  # no heavy job: no ps scan (the watchdog tests count scans)
        return ids, 0
    alive = session_alive_fn()
    return ids, sum(1 for j in jobs if alive(j))


def heavy_count(root, skip=None) -> int:
    """How many heavy jobs run on this Mac: heavy_counted(root, skip)'s count."""
    return heavy_counted(root, skip)[1]


def heavy_cap_reason(root, job=None) -> str | None:
    """None, or why this Mac takes no more heavy work (job 1314): heavy_count(root), leaving out `job` itself, is
    heavy_limit() (job 3138: this Mac's adaptive heavy limit) or more; the text names the first N counted job ids (job 1381). With `job` (a board job or a backlog
    item) that is not heavy, None."""
    if job is not None and not heavy_job(root, job):
        return None
    ids, n = heavy_counted(root, skip=(job or {}).get("id") if job is not None and "stage" in job else None)
    cap = heavy_limit()
    return f"heavy_cap({n}/{cap}): {n} heavy jobs on this Mac ({', '.join(ids[:n])})" if n >= cap else None


def shop_heavy_by_worker():
    """Counter of the heavy (heavy_job) stage-cloud `shop` jobs per worker alias, every registered board (shop_jobs_by_worker's
    alias rule); serve.py shop_tick keeps a worker at shoplimit.heavy_slots of its shop limit (job 3098), never under
    SHOP_HEAVY_PER_WORKER."""
    return Counter(j.get("worker") or "shopmac" for r in projects().values()
                   for j in read_board(r / "scrum")["jobs"]
                   if j.get("stage") == "cloud" and j.get("shop") and heavy_job(r / "scrum", j))


def ram_share(light=False):
    """The RAM % ram_room counts per new session: the measured session_rss_pct (SESSION_RAM_PCT when unknown, never
    below MIN_SESSION_RAM_PCT), or for a light job that capped at LIGHT_SESSION_RAM_PCT."""
    share = max(session_rss_pct() or SESSION_RAM_PCT, MIN_SESSION_RAM_PCT)
    return min(share, LIGHT_SESSION_RAM_PCT) if light else share


def outside_repo_files(files, repo):
    """True when `files` is non-empty and every path is absolute outside `repo`, `~`-prefixed, or a relative path whose
    first folder is not in `repo`. An empty set is False: unknown files may touch anything."""
    repo = Path(repo)
    def foreign(f):
        if f.startswith("~"):
            return True
        if f.startswith("/"):
            return not Path(f).is_relative_to(repo)
        return not (repo / Path(f).parts[0]).exists() if Path(f).parts else False
    return bool(files) and all(foreign(f) for f in files)


def ram_room_reason(light=False):
    """The queue-gates.txt token for a RAM hold, no whitespace: ram_room(free=<x>%,est=<share>%,min=<MIN_FREE_RAM_PCT>%,
    young=<n>/<MAX_YOUNG_SESSIONS>,sessions=<n>/<session_limit()>); free=unknown when free_ram_pct is None."""
    free, ages = free_ram_pct(), session_ages()
    young = sum(a < SESSION_RAMP_SECS for a in ages)
    return (f"ram_room(free={'unknown' if free is None else f'{free:.0f}%'},est={round(ram_share(light), 1):g}%,"
            f"min={MIN_FREE_RAM_PCT}%,young={young}/{MAX_YOUNG_SESSIONS},sessions={len(ages)}/{session_limit()})")


def ram_room(floor=1, light=False):
    """How many new sessions one claim batch may start once machine_ok passed: the free RAM above MIN_FREE_RAM_PCT
    split into shares of the measured session_rss_pct (SESSION_RAM_PCT when unknown, never below MIN_SESSION_RAM_PCT),
    minus one share per session younger than SESSION_RAMP_SECS (its RAM is spoken
    for but not used yet), never past session_limit() (job 3138) in all nor MAX_YOUNG_SESSIONS young ones, at least `floor`. An unknown reading allows 1, so a batch never
    bursts blind, and so does swap past MAX_SWAP_PCT / 2 while free RAM is low or swap is growing (swap_pressing); stale swap at healthy free RAM uses the RAM math.
    A kernel memory pressure level (vm_pressure_level) of 2 or more also allows 1.
    floor=0 (serve.py's launch gate) returns the raw room, 0 or less when full, and in the swap, pressure or unknown case 1 only
    while no session is younger than SESSION_RAMP_SECS. light (serve.py, light_job): the free RAM left after the young
    sessions' standard shares, split into ram_share(light=True) shares; the swap, unknown and ceiling cases are the same."""
    ram = free_ram_pct()
    swap = swap_used_pct()
    if ram is None or (vm_pressure_level() or 0) >= 2 or swap_pressing(ram, swap, MAX_SWAP_PCT / 2):
        return 1 if floor or not any(a < SESSION_RAMP_SECS for a in session_ages()) else 0
    ages = session_ages()
    young = sum(a < SESSION_RAMP_SECS for a in ages)
    share = ram_share()
    if light:
        fit = int((ram - MIN_FREE_RAM_PCT - young * share) // ram_share(True))
    else:
        fit = int((ram - MIN_FREE_RAM_PCT) // share) - young
    young_room = MAX_YOUNG_SESSIONS - young if light else (MAX_YOUNG_SESSIONS - young) // 2  # a heavy start counts as 2 young
    room = min(fit, session_limit() - len(ages), young_room)
    return max(floor, room) if floor else room


SESSION_RE = re.compile(r"(\S*/)?claude -p (Slim simple session for (?=/trevskills-scrum resume ))?/trevskills-scrum [a-z-]+")
ETIME_RE = re.compile(r"\s*(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+) (.*)")  # ps etime: [[dd-]hh:]mm:ss, then the command


@_once_per_readings
def session_ages():
    """Age in seconds of every headless `/trevskills-scrum <action>` session (start, resume, approve, run-all, ...) on
    this machine, any project and any launcher (ps sees them all; serve.py's RUNS only knows its own). SCRUM_PS names
    a file read in place of ps's output; its lines may start with an etime token, and a line without one is old.
    A ps that times out or fails counts as a full machine: MAX_SESSIONS old sessions."""
    fake = os.environ.get("SCRUM_PS")
    if fake:
        out = Path(fake).read_text()
    else:
        try:
            out = subprocess.run(["ps", "-Ao", "etime=,command="], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            # ponytail: unknown counts as full (fails closed, like session_alive_fn); a slow ps is itself heavy load
            return [10 ** 9] * MAX_SESSIONS
    ages = []
    for line in out.splitlines():
        m = ETIME_RE.match(line)
        d, h, mi, sec, cmd = m.groups() if m else (None, None, None, None, line)
        if SESSION_RE.match(cmd):
            ages.append(int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi) * 60 + int(sec) if m else 10 ** 9)
    return ages


@_once_per_readings
def session_rss_pct():
    """The mean RSS of the running sessions SESSION_RE matches, as a percent of physical RAM (ps rss is KB), or None
    when no session runs or ps/sysctl fails. SCRUM_SESSION_RSS_PCT stands in for the reading; with SCRUM_PS set and
    no stand-in it is None, so a test never reads the real ps."""
    fake = os.environ.get("SCRUM_SESSION_RSS_PCT")
    if fake:
        return float(fake)
    if "SCRUM_PS" in os.environ:
        return None
    try:
        out = subprocess.run(["ps", "-Ao", "rss=,command="], capture_output=True, text=True, timeout=10).stdout
        mem = int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                                 timeout=10).stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    rss = [int(m.group(1)) for line in out.splitlines()
           if (m := re.match(r"\s*(\d+) (.*)", line)) and SESSION_RE.match(m.group(2))]
    return sum(rss) / len(rss) * 1024 / mem * 100 if rss and mem > 0 else None


def live_sessions():
    """How many headless scrum sessions run on this machine (see session_ages)."""
    return len(session_ages())


# Files nearly every job names; two jobs may share one, the third waits (git merges edits to different parts).
BIG_SHARED_FILES = {"skills/trevskills-scrum/board.py", "skills/trevskills-scrum/serve.py"}
SHARED_BIG_LIMIT = 2


def big_shared(root):
    """BIG_SHARED_FILES plus the exact paths of project.md's `- Shared files:` line (none, empty or missing adds nothing)."""
    return BIG_SHARED_FILES | set(_project_md_list(root, "Shared files") or [])
OVERLAP_HOLD_MAX_S = 2 * 3600  # a waiting child held on an overlap longer than this is claimed anyway
CHILD_SPECS_MAX_S = 3600  # a parent's childSpecs mark older than this holds nothing: it died in BigBoy step 2


def child_specs_pending(parent) -> bool:
    """True while a parent's childSpecs mark (plan-apply, runall-start: BigBoy step 2 is writing the child specs) is
    at most CHILD_SPECS_MAX_S old; cmd_ready claims none of its children then (job 1275). A malformed mark holds nothing."""
    try:
        return time.time() - datetime.fromisoformat(parent["childSpecs"]).timestamp() <= CHILD_SPECS_MAX_S
    except (KeyError, TypeError, ValueError):
        return False


def is_test_path(p):
    """True for a test file: under tests/ or __tests__/, or named test_*.py, *_test.py, *.test.* or *.spec.*."""
    parts = p.split("/")
    return bool({"tests", "__tests__"} & set(parts[:-1] if not p.endswith("/") else parts)) or bool(
        re.fullmatch(r"test_.*\.py|.*_test\.py|.*\.(test|spec)\..*", parts[-1]))


# A holder past review (only approve, merge and deploy remain) no longer holds a slot.
PAST_REVIEW = {"approve", "merging", "deploying"}
# A holder that has finished building holds no overlap slot in cmd_ready or resume_blocker (job 865); back in build it holds again.
POST_BUILD = ("check", "review", "approve", "merging", "deploying")


def slot_conflict(k, busy, files, extra=(), fast=False, funcs=None, big=BIG_SHARED_FILES):
    """(text, sibling ids) when child k may not run beside the in-progress siblings `busy`, else None. files maps a
    child id to its Likely files (child_files). The rules `ready` and `resume_blocker` share: parallel=no, or
    no readable Likely files, runs alone; anything else never beside such a sibling or one sharing a Likely file
    (shared_files: a folder shares every file under it), except `big` (BIG_SHARED_FILES plus the project's big_shared(root)), which clash only once 2 siblings name one.
    Siblings in PAST_REVIEW stages never hold, and shared test files (is_test_path) never clash. `extra` is the
    other pool's holders (cmd_ready's outside jobs or in-tree slots): they count toward the BIG_SHARED_FILES limit only.
    `fast` (a Lane: fast kid) with readable Likely files of its own is held only by a sharing or parallel=no holder:
    one with unreadable Likely files no longer clashes. `funcs` maps an id to its likely_funcs: a fast k does not
    share a BIG_SHARED_FILES path with a holder when both name functions for it and the two sets are disjoint."""
    busy = [o for o in busy if o["id"] != k["id"] and o.get("stage") not in PAST_REVIEW]
    if not busy:
        return None
    extra = [o for o in extra if o["id"] != k["id"] and o.get("stage") not in PAST_REVIEW]
    alone = lambda j: not j.get("parallel") or not files.get(j["id"])  # unknown Likely files = may touch anything
    if alone(k):
        return "this job runs alone", [o["id"] for o in busy]
    lone = (lambda o: not o.get("parallel")) if fast else alone  # k has files here, so a fast k skips unknown-file holders
    fn = funcs or {}
    mine = fn.get(k["id"]) or {}
    apart = lambda o, p: fast and p in BIG_SHARED_FILES and bool(mine.get(p)) \
        and bool((fn.get(o["id"]) or {}).get(p)) and not mine[p] & fn[o["id"]][p]  # named, disjoint functions
    shared = {o["id"]: set() if lone(o) else
              {p for p in shared_files(files[k["id"]], files.get(o["id"], set())) if not is_test_path(p) and not apart(o, p)}
              for o in busy}
    extra_shared = [set() if lone(o) or not files.get(o["id"]) else
                    {p for p in shared_files(files[k["id"]], files[o["id"]]) if not is_test_path(p) and not apart(o, p)}
                    for o in extra]
    held = lambda p: p not in big or sum(p in s for s in [*shared.values(), *extra_shared]) >= SHARED_BIG_LIMIT
    clash = [(o["id"], "runs alone" if lone(o) else f"shares {min(p for p in shared[o['id']] if held(p))}")
             for o in busy if lone(o) or any(held(p) for p in shared[o["id"]])]
    return ("; ".join(f"sibling {i} {why}" for i, why in clash), [i for i, _ in clash]) if clash else None


def unbuilt(root, job) -> bool:
    """True when `job` is in stage spec or stalled and has no commits on its branch (no worktree or base recorded,
    or `<base>..HEAD` is empty). A Critical waiting kid skips such a holder in cmd_ready (job 855). A git failure
    or a base starting with `-` counts as built, so the holder still holds."""
    if job.get("stage") != "spec" and not stalled(job):
        return False
    wt, base = job.get("worktree"), job.get("base")
    if not wt or not base:
        return True
    if str(base).startswith("-"):
        return False
    try:
        return int(_git(wt, "rev-list", "--count", f"{base}..HEAD", "--")) == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


class Blocker(str):
    """resume_blocker's text; .ids names the siblings it waits on."""
    def __new__(cls, text, ids):
        self = super().__new__(cls, text)
        self.ids = ids
        return self


CLOSED_DONE = ("obsolete:", "looks already fixed:")  # an abort reason for work already done (job 1715)


def dep_met(job) -> bool:
    """True when a depends_on job lets its dependents start: done, or aborted with a CLOSED_DONE reason (its work was
    already done, so a BigBoy child that closed itself that way never blocks its siblings)."""
    return bool(job) and (job.get("stage") == "done"
                          or job.get("stage") == "aborted" and str(job.get("reason") or "").startswith(CLOSED_DONE))


def requeued_dep(root, dep):
    """For an aborted job whose request is open again on the backlog (its `requeued` item_key): the item's job id once a
    new job claimed it, "" while it waits there, None when `dep` was not requeued or the item is gone (Trevor removed
    it). A job waiting on `dep` waits on the request, never on the dead job id (jobs 2852, 2867)."""
    if dep.get("stage") != "aborted" or not dep.get("requeued"):
        return None
    item = next((i for i in read_backlog(root)[1] if item_key(i) == dep["requeued"]), None)
    return None if item is None else (item.get("job") or "")


def drop_dead_deps(root, job_id) -> list[str]:
    """Remove from the job's depends_on each id that is missing from the board or aborted without dep_met (the "gone"
    test of wake_waiting); Trevor's answer that runs the job is the decision to go without it. Returns the dropped ids."""
    with locked_board(root) as board:
        by_id = {j["id"]: j for j in board["jobs"]}
        job = by_id.get(job_id)
        deps = (job or {}).get("depends_on") or []
        gone = [d for d in deps if (by_id.get(d) or {}).get("stage") in (None, "aborted") and not dep_met(by_id.get(d))]
        if gone:
            job["depends_on"] = [d for d in deps if d not in gone]
        return gone


def parked_bigboy(k, by_id, live, root) -> bool:
    """A running, unpaused BigBoy job that runs no session: it has children, all idle and none live, and none waits
    to start (a waiting child with setup not pending and every depends_on job done is about to be claimed), and no
    chain lock is held. Such a job
    holds no Run-all slot, so it never blocks a sibling's overlap check."""
    kids = [by_id[c] for c in k.get("children") or [] if c in by_id]
    # A waiting child behind a not-done sibling (e.g. one with setup pending) can't be claimed, so it isn't starting.
    starts = lambda c: c.get("stage") == "waiting" and c.get("setup") != "pending" \
        and all(dep_met(by_id.get(d)) for d in c.get("depends_on") or [])
    return k.get("lane") == "bigboy" and k.get("stage") == "running" and not k.get("paused") and bool(kids) \
        and all(idle(c) and c["id"] not in live and not starts(c) for c in kids) and not chain_lock_live(root, k["id"])


def resume_blocker(root, job_id, live=(), jobs=None, alive_fn=None, memo=None):
    """Why a stalled child may not resume now (a Blocker), or None. Applies `ready`'s overlap rules
    (slot_conflict) against its in-progress siblings: the ids in `live` (serve.py's running sessions, which still
    read needs-human until they write the board) and the non-idle ones with a live session (see below); a sibling in
    POST_BUILD never blocks, live or not. Reads the board without writing anything. `jobs` (the caller's already-read
    job list) skips the read_board, and `alive_fn` (default session_alive_fn) returns the one ps result: serve.py's
    board.json build passes both through resume_refusal's memo, so its 36 calls per build read and scan once. `memo`
    (that same dict, job 3186) also holds each sibling's child_files, spec_funcs and spec_lane under its "reads" key, so
    a busy sibling's files are read once per build, not once per call."""
    jobs_dir = Path(root) / "jobs"
    jobs = {j["id"]: j for j in (read_board(root)["jobs"] if jobs is None else jobs)}
    job = jobs.get(job_id)
    parent = jobs.get(job.get("parent")) if job else None
    if not parent:
        return None
    kids = [jobs[k] for k in parent.get("children") or [] if k in jobs]
    if job not in kids:
        kids.append(job)
    # A sibling holds a slot only with a live session: `live`, or a WATCHED stage whose claude process is alive.
    # Needs-human, paused and limit-held (limitResetAt) siblings run nothing, so they never block each other.
    maybe = [k for k in kids if k["id"] not in live and k["id"] != job_id and not idle(k) and not k.get("limitResetAt")
             and not parked_bigboy(k, jobs, live, root)]
    alive = (alive_fn or session_alive_fn)() if any(k.get("stage") in WATCHED for k in maybe) else None  # ps only when needed
    busy = [k for k in kids if k["id"] != job_id and k.get("stage") not in POST_BUILD and (k["id"] in live or (
        k in maybe and (alive(k) if k.get("stage") in WATCHED else True)))]
    if not busy:
        return None
    held = [job, *busy]  # slot_conflict reads only these ids' files and functions, so an idle sibling's are never read
    reads = memo.setdefault("reads", {}) if memo is not None else {}

    def once(name, jid):
        return reads[name, jid] if (name, jid) in reads else reads.setdefault((name, jid), globals()[name](jobs_dir, jid))
    files = {k["id"]: once("child_files", k["id"]) for k in held}
    fast = once("spec_lane", job_id) == "fast"  # as cmd_ready
    hit = slot_conflict(job, busy, files, fast=fast, big=big_shared(root), funcs={k["id"]: once("spec_funcs", k["id"]) for k in held})
    return Blocker(*hit) if hit else None


def stuck_on(kids, aborted):
    """True when some waiting child depends on an aborted id, directly or through other waiting children."""
    deps = {k["id"]: k.get("depends_on") or [] for k in kids if k["stage"] == "waiting"}
    stuck, grew = set(), True
    while grew:
        grew = False
        for kid, on in deps.items():
            if kid not in stuck and any(d in aborted or d in stuck for d in on):
                stuck.add(kid)
                grew = True
    return bool(stuck)


def overlap_gate(holder, mine, theirs):
    """queue-gates.txt's `overlap:<holder>:<file>` for the first shared file (a non-test one when any), or a bare
    `overlap:<holder>` when nothing is shared (the holder runs alone)."""
    shared = shared_files(mine, theirs)
    shared = {p for p in shared if not is_test_path(p)} or shared
    return f"overlap:{holder}:{min(shared)}" if shared else f"overlap:{holder}"


CURRENT_GATES = "current-gates.json"  # {gate head: {"at": epoch seconds last hit, "text": why, "held": secs held, "spans": [[start, end], ...]}} (a bare epoch number is the old shape); serve.py gate_heads reads it (job 1408)
GATE_HELD_GAP_SECS = 600  # note_current_gate: a hit this soon after the head's last one adds the gap to its "held" secs (job 1485)
GATE_RESTAMP_SECS = 60  # note_current_gate: a repeat of the same head and text this soon after its last write writes nothing (job 3203)


STALL_GATES = "stall-gates.json"  # note_queue_gate's stall-holds.txt heads in current-gates.json's shape; _timing_row's Stalls cell prints their held time


def note_current_gate(root, job_id: str, gate: str, reason: str | None = None, name: str = CURRENT_GATES,
                      at: float | None = None) -> None:
    """Stamp `gate`'s head (text before `(`) with {"at": time now, "text": reason, else the full gate string} in
    jobs/<id>/current-gates.json, so serve.py gate_heads and held_by name only gates hit lately while queue-gates.txt
    stays the cumulative log. When the head's last hit was under GATE_HELD_GAP_SECS ago, the gap is added to its
    "held" seconds (kept only once above 0; a malformed one starts over), which _timing_row's Queue gate cell prints
    (job 1485). Read, set and os.replace run under one
    flock on jobs/<id>/.current-gates.lock, so a board.py and a serve.py writer never drop each other's entry. A
    malformed record starts over; a write error never blocks the queue. `name` is the file written (stall-gates.json
    for stall holds), with its own lock. A repeat of the head with the same text under GATE_RESTAMP_SECS after its last
    write leaves the file as it is (job 3203); the next write adds the whole gap since that one. `at` is the time the
    hold was seen when a late writer makes the write (job 3266; default now)."""
    folder = Path(root) / "jobs" / job_id
    path = folder / name
    try:
        with open(folder / f".{Path(name).stem}.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                seen = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                seen = {}
            if not isinstance(seen, dict):
                seen = {}
            head, now = gate.split("(", 1)[0], time.time() if at is None else at
            prior = seen.get(head)
            last = prior.get("at") if isinstance(prior, dict) else prior
            held = prior.get("held", 0) if isinstance(prior, dict) else 0
            held = held if type(held) in (int, float) and held > 0 else 0
            spans = prior.get("spans") if isinstance(prior, dict) else None  # job 1593: the spans the head was held; malformed starts over
            legacy = held and type(last) in (int, float) and spans in (None, [])  # job 1595: old entry, held time but no spans
            spans = [[a, b] for sp in spans if isinstance(sp, (list, tuple)) and len(sp) == 2
                     for a, b in [sp] if type(a) in (int, float) and type(b) in (int, float)] if isinstance(spans, list) else []
            if legacy:  # seed [last - held, last] so legacy held time is not reclassified as unnamed
                spans = [[last - held, last]]
            near = type(last) in (int, float) and 0 <= now - last < GATE_HELD_GAP_SECS
            if near and head == "sweep_turn":  # job 2611: sweep_turn is not a hold; time another head was stamped in between was held by that gate
                near = not any(h != head and type(v.get("at") if isinstance(v, dict) else v) in (int, float)
                               and last < (v.get("at") if isinstance(v, dict) else v) <= now for h, v in seen.items())
            if near and now - last < GATE_RESTAMP_SECS and isinstance(prior, dict) and prior.get("text") == (reason or gate):
                return
            if near:
                held += now - last
            if near and spans and spans[-1][1] == last:
                spans[-1][1] = now
            else:
                spans.append([now, now])
            seen[head] = {"at": now, "text": reason or gate, **({"held": held} if held else {}), "spans": spans}
            _write_json(path, seen, indent=None)
    except (OSError, ValueError):
        pass


def note_queue_gate(root, job_id, gate, reason=None, name="queue-gates.txt", at=None):
    """Add `gate` (ram_room(<readings>), ram_room:<live id>, cpu_load(<pct>%), depends_on:<id>) to jobs/<id>/<name>
    (queue-gates.txt) once per head (the text before `(`), so a job held twice keeps its first readings, for timing.md's
    Queue gate column; a repeat hold touches the file's mtime (gate_heads' fallback with no current-gates.json). For
    queue-gates.txt it also stamps the head in current-gates.json (note_current_gate, with the optional `reason` text,
    else the gate string; `at` is the time the hold was seen, job 3266). A write error never blocks the queue."""
    path = Path(root) / "jobs" / job_id / name
    head = lambda g: g.split("(", 1)[0]
    try:
        if head(gate) not in (map(head, path.read_text(encoding="utf-8").split()) if path.exists() else []):
            with path.open("a", encoding="utf-8") as f:
                f.write(gate + "\n")
        else:
            os.utime(path)  # held again: the mtime is when a gate was last hit
    except OSError:
        pass
    if name == "queue-gates.txt":
        note_current_gate(root, job_id, gate, reason, at=at)
    elif name == "stall-holds.txt":
        note_current_gate(root, job_id, gate, reason, STALL_GATES, at)


def untimed(_name, fn, *args, **kw):
    """The default `timed`: runs fn(*args, **kw) with no timing (serve.py's step_timer is the timed one)."""
    return fn(*args, **kw)


def cmd_ready(root, parent_id, live=(), manual=False, only: str | None = None, shop: str | None = None,
              specs_done=False, timed=None):
    """Claim (stage -> spec) every waiting child that may start now, under the lock, so no child starts twice.
    While child_specs_pending(parent) (BigBoy step 2 writing the child specs, job 1275) it claims nothing and leaves
    the parent, as for a paused one; `specs_done` (step 3's `ready --specs-done`, never serve.py) first drops the mark.
    `live` ids count as in progress whatever their stage (see resume_blocker). A sibling or outside job in POST_BUILD
    holds no slot (it still counts in in_progress), and a `Lane: fast` kid (spec.md header, else feature.md) passes
    slot_conflict's `fast`, with every kid's and holder's spec_funcs as its `funcs`. Paused and stalled siblings with readable Likely files keep their
    overlap slot (one that runs alone holds nothing without a live session, job 951), and every live or in-progress (not paused, stalled or needs-human) leaf job of another tree is an outside holder: a child clashes with
    one only by shared Likely files or unreadable ones (slot_conflict, both sides parallel), never by parallel=no; one
    with no spec.md uses holder_files and holds nothing when that is empty. An overlap gate names the file (overlap_gate).
    Paused or stalled work never holds a claim otherwise (job 751). Cool-down holds every claim (Run-all and
    BigBoy alike) unless `manual` (Trevor's Setup done or Play), and so does finish_first, held like a machine wait, except
    that a hold finish_first(light=True) does not repeat (job 3171) still claims the light_job children whose depends_on
    are met (`held` keeps naming it; with none claimed the parent waits as for any hold); a parent whose children all finished still reports
    all_merged, so its final review runs. A child held on an overlap gets `overlap_hold` {ids, text, since} (the card's
    "Waiting on" line; `since` is set once and a hold past OVERLAP_HOLD_MAX_S is released); a claim or a depends_on wait drops it.
    `only` (serve.py's idle_claim) claims that one waiting child or nothing, as a parallel child checked only against
    siblings and outside jobs with a live session or in stage cloud (parked ones do not count), with room 1 in place of
    ram_room(); machine_ok and a zero usage allowance still hold it, and the parent's stage and reason change only on a claim.
    `shop` (serve.py's shop_tick) claims that one waiting child or nothing, with room 1, for a session on the shop Mac:
    it skips machine_ok and ram_room but keeps the usage cap and every overlap rule of a normal call (a parallel: no
    child still runs alone), and the parent's stage and reason change only on a claim.
    Otherwise room is ram_room(floor=0): with none, nothing is claimed and the parent is left as it was, except that
    one light kid (LIGHT_LANES, its lane read as for the skip below) still claims when ram_room(floor=0, light=True),
    spawn's size for it, is at least 1 and the call has claimed nothing else. `held` in the output: the machine_ok or usage refusal,
    `ram_room` when the standard room is 0, else None (serve.py's start_ready notes it as a queue gate).
    Runs on (job 1155): a call without `shop` never claims a `shop` child (it waits for a worker, the parent keeps
    running) and a `shop` call never claims a `main` one. When shop_room(root) says a worker has room, a call without
    `shop` (only= and manual included) first tags each waiting child that is not shop_excluded with tag_runs_on, before
    the lock (Jev is a network call), then leaves an `any` child (an untagged one counts as any; under the lock only the
    header and stored field are read) in waiting for the shop, setting `shop_first_since` once, until it is older than
    SHOP_FIRST_MAX_S; a claim keeps the stamp (job 1612: a shop claim put back to waiting never restarts the 300 s). Job 1314: a call without `shop` and not `manual`, while heavy_cap_reason(root)
    holds, leaves each heavy_job child waiting for the shop Mac (like a `shop` tag), so only light children claim here.
    `timed` (serve.py's step_timer, default untimed; job 2945) times the slow parts as cmd_ready.shop_first, .lock,
    .machine_ok, .finish_first and, per child, .heavy_job and .slot_conflict, so a slow-step line names the slow part.
    The backlog is read once per call and goes to heavy_job as `items` (billmeez's 1882-item backlog.md was parsed once per lane-less child)."""
    timed = timed or untimed
    jobs_dir = Path(root) / "jobs"
    shop_first = not shop and shop_room(root)  # a worker has room: an `any` child goes there first

    def tag_waiting():
        jobs = read_board(root)["jobs"]
        by_id = {j["id"]: j for j in jobs}
        for k in [by_id[i] for i in (by_id.get(parent_id) or {}).get("children") or [] if i in by_id]:
            if k["stage"] == "waiting" and k.get("setup") != "pending" and not k.get("wake") \
                    and only in (None, k["id"]) and not shop_excluded(root, k, jobs):
                try:
                    tag_runs_on(root, k["id"], k)
                except SystemExit:
                    pass  # gone meanwhile: the lock below reads the live board
    if shop_first:
        timed("cmd_ready.shop_first", tag_waiting)
    with ExitStack() as _locks:
        board = timed("cmd_ready.lock", _locks.enter_context, locked_board(root))
        parent = find(board, check_id(parent_id))
        was = parent["stage"]
        kids = [find(board, k) for k in parent.get("children") or []]
        if not kids:
            raise SystemExit(f"job {parent_id} has no children")
        sibs = {k["id"] for k in kids}
        stage = {j["id"]: j["stage"] for j in board["jobs"]}  # a non-sibling dep (a Terminal batch) counts by its stage
        met = {j["id"] for j in board["jobs"] if dep_met(j)}  # done, or aborted obsolete:/looks already fixed:
        runall = parent.get("lane") == "runall"  # aborted children count as finished
        reason = parent.get("reason") or ""
        # A legacy needs-human parent (blocked before WAITING_ON existed, or parked on the chain lock) is
        # re-evaluated so existing boards recover.
        legacy = parent["stage"] == "needs-human" and reason.startswith((BLOCKED, RUNALL_BLOCKED, CHAIN_LOCKED))
        if specs_done:
            parent.pop("childSpecs", None)
        # a paused parent, or one still writing its child specs, claims nothing and keeps its stage and reason
        held = bool(parent.get("paused")) or child_specs_pending(parent)
        blocked = not held and (legacy or (parent["stage"] == "running"
                                           and reason.startswith((WAITING_ON, MACHINE_WAIT))))
        go = not held and (parent["stage"] == "running" or legacy)
        # checked once: a machine-wide state, so it gates the whole call
        machine = go and not shop and timed("cmd_ready.machine_ok", machine_ok, root, manual=manual, claim=True)  # a shop claim runs off this Mac
        light_hold, lights = None, set()  # job 3171: a finish_first hold that only these light children pass
        if go and not shop and not manual and not machine:  # job 971: work in flight finishes before new claims
            machine = timed("cmd_ready.finish_first", finish_first, root, board["jobs"]) or False
            if machine and not timed("cmd_ready.finish_first", finish_first, root, board["jobs"], light=True):
                lights = {k["id"] for k in kids if k["stage"] == "waiting" and k.get("setup") != "pending"
                          and not k.get("wake") and not k.get("paused")
                          and all(d in met for d in k.get("depends_on") or []) and light_job(root, k)}
                if lights:
                    light_hold, machine = machine, False
        cap = None  # the usage ladder's slots left this call; None = no taper
        if go and not machine:
            n_live = live_sessions()
            allow = pick_account(time.time(), n_live)[1]
            if allow is not None:
                cap = max(0, allow - n_live)
                if not cap:  # no slot under the budget: held like a machine wait, never needs-human
                    machine = allow.reason
        # a machine hold claims nothing (the claim loop is the only reader of files and funcs), so it reads no spec
        files = {} if machine else timed("cmd_ready.child_files", lambda: {k["id"]: child_files(jobs_dir, k["id"]) for k in kids})
        busy = [k for k in kids if not idle(k) or k["id"] in live]
        # held kids run no session: when the taper leaves fewer slots than there are held kids, they yield their
        # overlap slot; busy itself is kept so the parent stays running and in_progress counts them
        limited = [k for k in busy if k.get("limitResetAt") and not idle(k) and k["id"] not in live]
        slots = [k for k in busy if k not in limited] if cap is not None and allow < len(limited) else list(busy)
        by_id = {j["id"]: j for j in board["jobs"]}
        slots = [k for k in slots if not parked_bigboy(k, by_id, live, root)]  # a parked BigBoy child runs no session
        parked = lambda j: (j.get("paused") or stalled(j)) and j["stage"] not in ("done", "aborted")
        # a paused or stalled sibling resumes on its files; one that runs alone and has no live session holds nothing (job 951)
        slots += [k for k in kids if k not in busy and parked(k) and k.get("parallel") and files.get(k["id"])]
        slots = [k for k in slots if k["stage"] not in POST_BUILD]  # built: holds no slot, still counts in busy
        outside = [dict(j, parallel=True) for j in board["jobs"] if go and not machine and j["id"] not in sibs
                   and j["id"] != parent["id"] and not j.get("children") and j["stage"] not in POST_BUILD
                   and j["stage"] not in ("waiting", "done", "aborted") and (not idle(j) or j["id"] in live)]
        if only:  # the idle claim: only jobs with a live session, local or on the shop Mac (stage cloud), hold it
            alive = session_alive_fn() if any(j.get("stage") in WATCHED for j in slots + outside) else None
            has_session = lambda j: j["id"] in live or j.get("stage") == "cloud" \
                or (not idle(j) and j.get("stage") in WATCHED and alive(j))
            slots = [k for k in slots if has_session(k)]
            outside = [j for j in outside if has_session(j)]
        specced = {j["id"] for j in outside if (jobs_dir / j["id"] / "spec.md").is_file()}
        files.update({j["id"]: child_files(jobs_dir, j["id"]) if j["id"] in specced else holder_files(jobs_dir, j)
                      for j in outside})
        outside = [j for j in outside if j["id"] in specced or files[j["id"]]]  # a no-spec holder naming no file holds nothing
        outside = [j for j in outside if not outside_repo_files(files[j["id"]], Path(root).parent)]  # another repo's job cannot clash
        funcs = {} if machine else timed("cmd_ready.spec_funcs", lambda: {j["id"]: spec_funcs(jobs_dir, j["id"]) for j in kids + outside})  # (functions: ...) per Likely file
        big = big_shared(root)
        overlap = []  # outside holder ids that alone hold a waiting child
        room = (1 if only or shop else max(0, ram_room(floor=0))) if go and not machine else 0  # one claim = one new session
        ram_full = not room and go and not machine  # no RAM room: claim nothing, leave the parent; start_ready retries
        ram_raw = room  # the RAM room before the usage cap trims it (job 1689: a cap-trimmed room is no RAM hold)
        if cap is not None:
            room = min(room, cap)
        light_room = None  # read once a light kid meets a spent standard room: spawn's size for it (job 955)
        ready = []
        backlog_items = None  # read_backlog(root)[1], read once at the first child that needs it
        heavy_n = heavy_cap = None  # heavy_count and heavy_limit read once the first heavy waiting child is met (job 1314)
        left = []  # children left in waiting for a shop Mac: the parent keeps running
        heavy_left = []  # children held at this Mac's heavy cap (job 1623: noted heavy_cap, never runs_on_shop)
        critical = lambda j: str(j.get("title") or "").startswith("Critical")
        built = {}  # holder id -> not unbuilt(), so each holder's branch is read once per call
        held_by = lambda pool: [o for o in pool  # a Critical kid skips holders that produced nothing (job 855)
                                if built.setdefault(o["id"], not unbuilt(root, o))]
        # Critical kids first, so they take the first ram_room slots; sorted is stable, so the rest keep plan order
        for k in sorted(kids, key=lambda j: not critical(j)) if go and not machine else []:
            if k["stage"] != "waiting" or k.get("setup") == "pending" or k.get("wake") or k.get("paused") \
                    or only and k["id"] != only or shop and k["id"] != shop:  # a held (replaced) child is never claimed
                continue
            if light_hold and k["id"] not in lights:
                continue
            if hold := k.get("overlap_hold"):  # a pass that skips the overlap check below (no room, heavy cap) must not keep finished holders
                live = [i for i in hold.get("ids") or [] if stage.get(i) not in ("done", "aborted")]
                if live:
                    hold["ids"] = live
                else:
                    k.pop("overlap_hold")
            tag = stored_runs_on(root, k) or "any"  # never Jev under the lock: untagged counts as any
            if tag == ("main" if shop else "shop"):
                left.append(k["id"])
                continue
            undone = [dep for dep in k.get("depends_on") or [] if dep not in met]
            if backlog_items is None and not shop and not manual and "stage" in k:
                try:
                    backlog_items = read_backlog(root)[1]  # once per call, for every lane-less child's _job_points
                except (SystemExit, OSError):
                    backlog_items = None  # heavy_job reads for itself and keeps its own handler
            heavy = not shop and not manual and timed("cmd_ready.heavy_job", heavy_job, root, k, parent_lane=parent.get("lane"), items=backlog_items)
            if heavy:  # job 1314: counted once per call, then each heavy claim adds one
                if heavy_n is None:
                    heavy_n, heavy_cap = heavy_count(root), heavy_limit()
                if heavy_n >= heavy_cap and not undone:  # job 2401: a kid still waiting on depends_on is never noted heavy_cap; it falls through to its depends_on gate
                    heavy_left.append(k["id"])  # at this Mac's heavy cap: waits for the shop Mac
                    continue
            file_lane = spec_lane(jobs_dir, k["id"])  # read once: the light and fast checks below both use it
            light = (k.get("lane") or file_lane) in LIGHT_LANES
            if len(ready) >= room:  # machine_ok passed for the first claim only: never burst past the free RAM
                # standard room spent; a light kid may still fit the light share, as spawn sizes it, but only as the
                # call's first claim: spawn counts each earlier claim as a young standard session
                if light and not ready:
                    if light_room is None:
                        light_room = ram_room(floor=0, light=True)
                    no_room = light_room < 1
                else:
                    no_room = True
                if no_room:
                    if not undone and ram_raw <= len(ready):  # job 1687: a child ready but for RAM names the hold in its queue-gates.txt; job 1689: not when the usage cap, with RAM free, shrank the room
                        note_queue_gate(root, k["id"], "ram_room")
                    continue
            if undone:
                k.pop("overlap_hold", None)
                for dep in undone:
                    note_queue_gate(root, k["id"], f"depends_on:{dep}")
                continue
            try:
                feature = (jobs_dir / k["id"] / "feature.md").read_text(errors="replace")
            except OSError:
                feature = ""
            if twin := e2e_full_duplicate(board, jobs_dir, feature, k["id"]):  # job 1301: never claimed, never ready
                abort_job(root, k, False, f"duplicate of {twin}")
                continue
            k_slots, k_outside = (held_by(slots), held_by(outside)) if critical(k) else (slots, outside)
            skipped = []
            if light:  # skips a holder still in spec (nothing in its tree yet) unless Likely files meet
                skipped = [o["id"] for o in k_slots + k_outside
                           if o.get("stage") == "spec" and not shared_files(files[k["id"]], files[o["id"]])]
                k_slots, k_outside = ([o for o in pool if o["id"] not in skipped] for pool in (k_slots, k_outside))
            fast = file_lane == "fast"
            hit = timed("cmd_ready.slot_conflict", slot_conflict, dict(k, parallel=True) if only else k, k_slots, files, k_outside, fast, funcs, big=big)  # only: never runs alone
            out_hit = None if hit else slot_conflict(dict(k, parallel=True), k_outside, files, k_slots, fast, funcs, big)
            since = (k.get("overlap_hold") or {}).get("since")
            try:  # a hold older than OVERLAP_HOLD_MAX_S is released: the Merge Conflicts step handles any clash
                expired = bool(since) and time.time() - datetime.fromisoformat(since).timestamp() > OVERLAP_HOLD_MAX_S
            except (TypeError, ValueError):
                expired = False
            if (hit or out_hit) and not expired:
                if out_hit and not hit:
                    overlap += out_hit[1]
                hit = hit or out_hit
                k["overlap_hold"] = {"ids": list(hit[1]), "text": hit[0], "since": since or now()}  # serve.py's waitingOn for the card
                for g in [f"runs_alone:{i}" for i in hit[1]] if hit[0] == "this job runs alone" \
                        else [overlap_gate(i, files[k["id"]], files.get(i, set())) for i in hit[1]]:
                    note_queue_gate(root, k["id"], g)
                continue
            if shop_first and tag == "any" and not shop_excluded(root, k, board["jobs"]):
                try:
                    waited = time.time() - datetime.fromisoformat(k["shop_first_since"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    k["shop_first_since"], waited = now(), 0  # set once; a malformed one starts again
                if waited <= SHOP_FIRST_MAX_S:
                    k.pop("overlap_hold", None)
                    left.append(k["id"])
                    continue
            for i in skipped:
                note_queue_gate(root, k["id"], f"overlap_skipped:{i}")
            k.update(stage="spec", updatedAt=now())
            k.pop("overlap_hold", None)
            try:  # the claim time, written once, for timing.md's Spec start (see _timing_row)
                with (jobs_dir / k["id"] / "claimed-at.txt").open("x", encoding="utf-8") as f:
                    f.write(f"{int(time.time())}\n")
            except OSError:
                pass
            busy.append(k)
            slots.append(k)
            ready.append(k["id"])
            if heavy:
                heavy_n += 1
        shop_left = list(left)  # the BLOCKED branch below reuses `left` for its own list
        merged = sum(k["stage"] == "done" for k in kids)
        finished = sum(k["stage"] in ("done", "aborted") for k in kids)  # an aborted child never runs again
        new = parent["stage"], parent.get("reason")
        if (only or shop or ram_full) and not ready:  # an idle or shop claim that claimed nothing leaves the parent as it was
            pass
        elif machine or light_hold and not ready:  # wait for RAM, disk or usage; never needs-human, and a legacy parent keeps its reason to re-evaluate
            if parent["stage"] == "running" and finished < len(kids):
                new = "running", MACHINE_WAIT + (machine or light_hold)
        elif blocked and (ready or busy or left or heavy_left or finished == len(kids)):
            new = "running", None
        elif not ready and not busy and finished < len(kids) and go:
            human = [k["id"] for k in kids if k["stage"] == "needs-human" or k.get("paused")]
            waits = human or [k["id"] for k in kids
                           if k.get("setup") == "pending" and k["stage"] not in ("done", "aborted")]
            waits = waits or list(dict.fromkeys(  # a live outside job a waiting child depends on; a missing one blocks
                d for k in kids if k["stage"] == "waiting" for d in k.get("depends_on") or []
                if d not in sibs and stage.get(d) not in (None, "done", "aborted")))
            waits = waits or [f"{k['id']} until {_iso(k['wake_at'])[:10]}" for k in kids  # cmd_wait_until: wake_waiting claims it
                              if k["stage"] == "waiting" and isinstance(k.get("wake_at"), (int, float)) and k["wake_at"] > time.time()]
            aborted = [k["id"] for k in kids if k["stage"] == "aborted" and k["id"] not in met]
            if waits:  # every action is on a child, so the parent keeps running and names them
                new = "running", WAITING_ON + ", ".join(waits)
            elif overlap:  # another tree's job holds the files; sweep_parents' start_ready retries each tick
                new = "running", OVERLAP_WAIT + ", ".join(dict.fromkeys(overlap))
            elif left or heavy_left:  # a child waits for a shop Mac or the heavy cap: shop_tick or a later call here claims it
                new = "running", None
            elif any(stalled(k) for k in kids):  # a child stalled in its own stage is auto-resumed; keep running
                new = "running", None
            elif not runall and aborted and stuck_on(kids, set(aborted)):  # Resume skips the dependents
                new = "needs-human", f"{BLOCKED}: {', '.join(aborted)}. Fix: click Resume to skip the children " \
                    "that depend on them and run the final review."
            else:  # nothing on a child is actionable (e.g. a depends_on that is not a finished sibling)
                left = [k["id"] for k in kids if k["stage"] not in ("done", "aborted")]
                new = "needs-human", f"{BLOCKED}: {', '.join(left)}. Fix: check each listed child's Depends on, " \
                    "then click Run now on a waiting child."
        if new != (parent["stage"], parent.get("reason")):
            if (new[1] or "").startswith(MACHINE_WAIT) and not (new[1].startswith(OVERLAP_WAIT)
                                                                or reason.startswith(MACHINE_WAIT)):  # once per hold
                # every machine wait (RAM, swap, CPU, cooling down, usage) clears on its own while the parent keeps
                # running: no stop for Trevor
                log_stop(root, parent["id"], "machine", new[1], auto=True)
            elif (new[1] or "").startswith(BLOCKED):
                log_stop(root, parent["id"], "bigboy", new[1])
            parent.update(stage=new[0], reason=new[1], updatedAt=now())
            if new[0] == "needs-human":
                parent["stopTitle"] = "BIGBOY_BLOCKED"
        out = {"ready": ready, "merged": merged, "total": len(kids), "in_progress": len(busy),
               "all_merged": finished == len(kids), "held": machine or light_hold or ("ram_room" if ram_full else None),
               **({"left": shop_left} if shop_left else {}), **({"heavy": heavy_left} if heavy_left else {})}  # `left`: waiting children kept for the shop (serve.py start_ready notes it; `heavy`: those held at the heavy cap)
    if was != "needs-human" and parent["stage"] == "needs-human":
        play(sound("needs-human"))
    return out


CHAIN_LOCK_STALE = 1800  # seconds; a crashed chaining session's lock is taken over after this


def chain_lock_live(root, parent_id) -> bool:
    """True when jobs/<parent>/.chain.lock exists and is no older than CHAIN_LOCK_STALE (a crashed holder's lock is not)."""
    try:
        return time.time() - (Path(root) / "jobs" / parent_id / ".chain.lock").stat().st_mtime <= CHAIN_LOCK_STALE
    except OSError:
        return False


def cmd_chain_lock(root, parent_id, holder, wait=540):
    """Take jobs/<parent>/.chain.lock for holder, polling every 2 s for up to `wait` seconds.
    The same holder re-acquires (refreshing it); a lock older than CHAIN_LOCK_STALE is taken over."""
    root, holder = Path(root), check_id(holder)
    lock = root / "jobs" / check_id(parent_id) / ".chain.lock"
    if not lock.parent.is_dir():
        raise SystemExit(f"no job folder {lock.parent}")
    deadline = time.monotonic() + wait
    while True:
        # The guard makes read-check-take atomic, so two waiters can never both take over a stale lock.
        with open(root / ".board.lock", "w") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                other = lock_holder(lock)
                if other != holder and time.time() - lock.stat().st_mtime <= CHAIN_LOCK_STALE:
                    fd = None
                else:
                    fd = os.open(lock, os.O_WRONLY | os.O_TRUNC)
            if fd is not None:
                with os.fdopen(fd, "w") as f:
                    f.write(json.dumps({"holder": holder, "at": now()}) + "\n")
                return {"acquired": True, "holder": holder}
        if time.monotonic() >= deadline:
            return {"acquired": False, "holder": other}
        time.sleep(2)


def lock_holder(lock):
    try:
        return json.loads(lock.read_text()).get("holder") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def cmd_chain_unlock(root, parent_id, holder):
    """Remove jobs/<parent>/.chain.lock only when holder holds it."""
    root = Path(root)
    lock = root / "jobs" / check_id(parent_id) / ".chain.lock"
    with open(root / ".board.lock", "w") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        if lock.is_file() and lock_holder(lock) == check_id(holder):
            lock.unlink()
            return {"released": True}
    return {"released": False}


def simple_in_checkout(job: dict) -> bool:
    """True for a manual simple job: it runs in the main checkout with no worktree, builder or PR to wait on. A simple
    job with a worktree (Simple scrum lane Worktree mode) is a normal PR job. A job with a runlog was launched by the
    pipeline (`spawn` writes it on every headless launch), so one that died before `B set worktree=` is stalled, not
    hand-run."""
    return legacy_lane(job.get("lane")) == "simple" and not job.get("worktree") and not job.get("runlog")


def no_pr_job(job: dict, root=None) -> bool:
    """True for an ops job (lanes/ops.md) or a Lilguy lane job (lane task, lanes/task.md): no worktree, branch, PR or
    builder session, so nothing resumes it. Given `root`, a job with no board lane whose feature.md header says
    `Lane: task` counts too (job_lane; job 3107)."""
    return job.get("lane") in ("ops", "task") or (root is not None and job_lane(root, job) == "task")


NO_PR_REFUSAL = "not done: no PR recorded"


def merge_refusal(job: dict) -> str | None:
    """Why `job` may not move to done, or None. Its PR must be MERGED; a PR-less job may finish only on a parent
    (bigboy/runall) lane, an edit job (lanes/edit.md: no worktree or PR), an ops or task job (no_pr_job) or a simple
    job in the main checkout."""
    pr = job.get("pr")
    if not pr:
        return None if job.get("lane") in ("bigboy", "runall", "edit", "ops", "task") or simple_in_checkout(job) else NO_PR_REFUSAL
    m = PR_URL_RE.fullmatch(pr)
    if not m:
        return f"not done: could not confirm PR {pr} is merged: not a GitHub pull request URL"
    try:  # REST, not `gh pr view`: cloud sessions block GitHub GraphQL (SKILL.md Cloud lane)
        r = subprocess.run(["gh", "api", f"repos/{m[1]}/{m[2]}/pulls/{m[3]}", "--jq",
                            'if .merged then "MERGED" else (.state | ascii_upcase) end'],
                           capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        why = "timed out"
    except OSError as e:  # FileNotFoundError names the missing executable
        why = str(e)
    else:
        if r.returncode == 0:
            state = r.stdout.strip()
            return None if state == "MERGED" else f"not done: PR {pr} is {state}, not merged"
        why = next((l.strip() for l in r.stderr.splitlines() if l.strip()), f"gh exited {r.returncode}")
    return f"not done: could not confirm PR {pr} is merged: {why}"


def nothing_to_merge_refusal(root, job) -> str | None:
    """Job 2288: why a headless job with no PR may not finish with nothing to merge, or None. scrum/<id> must hold no
    commits beyond its base, its worktree no uncommitted change, and jobs/<id>/verified.md must say what was checked.
    A git error or timeout refuses."""
    def git(cwd, *args):
        try:
            r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=15)
        except (subprocess.TimeoutExpired, OSError):
            return None
        return r.stdout.strip() if r.returncode == 0 else None
    branch, repo, wt = f"scrum/{job['id']}", Path(root).resolve().parent, job.get("worktree")
    base, proof = job.get("base") or "origin/main", Path(root) / "jobs" / job["id"] / "verified.md"
    found = git(repo, "branch", "--list", branch)
    ahead = git(repo, "rev-list", "--count", "--end-of-options", f"{base}..{branch}") if found else "0"
    dirty = git(wt, "status", "--porcelain") if wt and Path(wt).is_dir() else ""
    if None in (found, ahead, dirty):
        return f"git could not read {branch} or its worktree"
    if ahead != "0":
        return f"{branch} has commits not on {base}, so it needs a PR"
    if dirty:
        return f"its worktree {wt} has uncommitted changes"
    if not (proof.is_file() and proof.read_text(errors="replace").strip()):
        return f"write what you verified to jobs/{job['id']}/verified.md first"
    return None


SPEC_SIZE_RE = re.compile(r"^\W*Size:\s*about\s+(\d+)\s+files?,\s*(\d+)\s+lines?", re.M | re.I)


FAST_SIZED_MSG = "set lane=fast: spec.md Size is within 100 lines, 10 files (New job step 3c)"


def fast_sized_spec(d) -> bool:
    """True when job folder d's spec.md has `Size: about <n> files, <m> lines` within FAST_MAX_FILES and FAST_MAX_LINES
    and a `Hard stops:` line of `none`, and its feature.md header names no lane (digests 060, 061: job 949 was set
    standard by hand at that size). A missing file, Size line or Hard stops line is False."""
    try:
        spec = (d / "spec.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    size, hard = SPEC_SIZE_RE.search(spec), re.search(r"^\s*Hard stops:(.*)$", spec, re.M)
    return bool(size and hard and int(size[1]) <= FAST_MAX_FILES and int(size[2]) <= FAST_MAX_LINES
                and hard[1].strip().rstrip(".").lower() == "none"
                and not header_value(d / "feature.md", "Lane", LANES))


PROMPT_GLOBS = ("agents/*.md", "skills/trevskills-scrum/lanes/*.md", "skills/trevskills-scrum/SKILL.md")


def prompt_growth_waived(job_dir, rel) -> bool:
    """True when feature.md has a `Prompt growth: <rel> - <reason>` line above its first `## ` heading."""
    try:
        text = (Path(job_dir) / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    above = re.split(r"^## ", text, maxsplit=1, flags=re.M)[0]
    return bool(re.search(rf"^Prompt growth:\s*{re.escape(rel)}\s*(?:\u2014|-)", above, re.M))


def prompt_growth_refusal(job_dir, job) -> str | None:
    """Refusal text when the job's branch grows a prompt .md file past the size rule (serve.prompt_growth_refused), else
    None. A `Prompt growth: <file> - <reason>` line above feature.md's first `## ` heading passes that file. A job with no
    worktree or base, or any git failure, never blocks (job 2625)."""
    wt, base = job.get("worktree"), job.get("base")
    if not wt or not base:
        return None
    import serve  # here, not at the top: serve imports board

    def git(*a):
        try:
            r = subprocess.run(["git", "-C", str(wt), *a], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    names = git("diff", "--name-only", "--no-renames", "--diff-filter=AM", f"{base}...HEAD")
    if names is None:
        return None
    for rel in names.split("\n"):
        if not rel or not any(fnmatch.fnmatchcase(rel, g) and rel.count('/') == g.count('/') for g in PROMPT_GLOBS):
            continue
        after = git("cat-file", "-s", f"HEAD:{rel}")
        if after is None:
            continue
        sb = git("cat-file", "-s", f"{base}:{rel}")
        before, after = int(sb) if sb and sb.strip().isdigit() else 0, int(after)
        if not serve.prompt_growth_refused(before, after):
            continue
        if prompt_growth_waived(job_dir, rel):
            continue
        return (f"not merging: {rel} grows the prompt ({before:,} bytes on {base}, {after:,} now; the cap is "
                f"{serve.AGENT_FILE_CAP:,}): merge the new rule into the line it overlaps or cut the line it supersedes. "
                f"Only from chat: add `Prompt growth: {rel} \u2014 <reason>` above feature.md's first `## ` heading")
    return None


def cmd_set(root, job_id, pairs, unpause=False, expect=None, internal=False, spawn_pid=None, park=False):
    """unpause writes to a paused job. Only the caller grants it: serve.py's Play and spawn bookkeeping, and
    `set --unpause`, which resume and rework use. Only an unpause write with stage= clears `paused`. expect: write only
    while the job is still in that stage (checked under the lock), else raise SystemExit and write nothing.
    stage=needs-human is refused (a stop is a closed question: `ask`) unless internal, which only cmd_cloud_sync passes.
    Entering stage=merging is refused for a fast or standard job with no round-N/review-code.md, decision.md or
    human-approval.md. park (only the CLI `set` passes it, job 1994): while cooling down, a stage= move the job's own
    headless session makes (park_caller) also writes `stalled` and reason STALL + COOLDOWN_PARK in the same locked
    write, keeping the new stage, then SIGTERMs that session; serve.py auto_resume restarts it once cool down ends."""
    if "stage=needs-human" in pairs and not internal:
        raise SystemExit(f'use board.py ask {job_id} "<question>" --a "Label=command" --b "Label=command" --title TITLE: '
                         "set never parks a job at needs-human")
    d = Path(root) / "jobs" / check_id(job_id)
    files, div = job_files(d), diverged(d)
    pairs = [f"lane={legacy_lane(p[5:])}" if p.startswith("lane=") else p for p in pairs]  # legacy lilguy = simple
    given = dict(pair.partition("=")[::2] for pair in pairs)
    pid = (caller_claude_pid() if given["tty"] else None) if "tty" in given else None  # ps before the lock, never under it
    if "stage" in given:
        hoist_feature(d)  # a Lane:/Complex: line below the first `## ` heading moves above it before a gate reads it (job 2338)
    park_pid = feature_at = None
    if park and "stage" in given and cooling_down():
        park_pid = headless_caller_pid()  # ps before the lock, never under it
        try:
            feature_at = (d / "feature.md").stat().st_mtime
        except OSError:
            pass
    if isinstance(spawn_pid, int) and "tty" in given and not given["tty"]:  # int: a mock Popen has a MagicMock pid
        pid = spawn_pid  # job 1274: spawn passes its child's pid (a keyword, not a set key), so a short-id prompt reads alive
    if given.get("stage") == "done":
        # Read without the lock so `gh` never runs while holding it; only one orchestrator marks a given job done,
        # so the read-then-write race is accepted.
        job = dict(live(read_board(root), job_id, unpause))
        if job["stage"] != "done":
            job.update({k: given[k] or None for k in ("pr", "lane") if k in given})
            msg = merge_refusal(job)
            if msg == NO_PR_REFUSAL and job.get("runlog"):  # headless: nothing to merge is a done path
                why = nothing_to_merge_refusal(root, job)
                msg = why and f"{msg}; with nothing to merge, {why}"
            if msg:
                raise SystemExit(msg)
    with locked_board(root) as board:
        job = live(board, check_id(job_id), unpause)
        was = job["stage"]
        if expect and was != expect:
            raise SystemExit(f"job {job_id} is {was}, not {expect}; left alone")
        lane = given.get("lane") or job.get("lane")  # job 1044: a shop fast job merged with no reviewer
        if given.get("stage") == "merging" and was != "merging" and lane in ("fast", "standard") \
                and not any((d / f).exists() for f in ("decision.md", "human-approval.md")) \
                and not any(d.glob("round-*/review-code.md")):
            raise SystemExit(f"not merging: {lane} job {job_id} has no round-N/review-code.md, decision.md or "
                             "human-approval.md; run the code review (Fast lane step 2 / Review) first")
        if given.get("stage") == "merging" and was != "merging" and (why := prompt_growth_refusal(d, job)):
            raise SystemExit(why)
        if os.environ.get("SCRUM_SHOP") and given.get("lane") in ("fast", "standard") and not fit_file(d).exists() \
                and (not job.get("parent") or next((j.get("lane") for j in board["jobs"] if j["id"] == job["parent"]), None) == "runall"):
            raise SystemExit(f"run B simple-fit {job_id} first (New job step 3 Simple scrum route)")  # digest 113: shop jobs skipped the route
        if os.environ.get("SCRUM_SHOP") and given.get("lane") in ("fast", "standard") and job.get("lane") != "simple" \
                and _health_file(fit_file(d), dict).get("fit") is True:
            raise SystemExit(f"simple-fit says fit: true for {job_id}: run it in the Simple scrum lane "
                             f"(B set {job_id} lane=simple first; a Promotion then sets lane=fast)")  # job 2511 ran fast
        if given.get("lane") == "standard" and not job.get("lane") and fast_sized_spec(d):
            print(FAST_SIZED_MSG)  # job 2502: a refusal left the lane unset, so the job ran as standard
            given["lane"] = "fast"
            pairs = ["lane=fast" if p == "lane=standard" else p for p in pairs]
        parks = park_caller(job, given["stage"], park_pid, feature_at) if park_pid is not None else False
        for pair in pairs:
            key, sep, value = pair.partition("=")
            if not sep or key not in FIELDS:
                raise SystemExit(f"bad field {pair!r}; allowed: {', '.join(FIELDS)}")
            if key == "stage" and value not in STAGES:
                raise SystemExit(f"bad stage {value!r}; allowed: {', '.join(STAGES)}")
            if value and key in SHAPES and not SHAPES[key].fullmatch(value):
                raise SystemExit(f"bad field {pair!r}; {key} must match {SHAPES[key].pattern}")
            if key == "waiting":
                value = clean(value, 200)
            if key == "outcome":
                value = clean(value, 300)
            job[key] = int(value) if key in ("round", "limit") else (value == "true" or None) if key == "band" else (value or None)
        if unpause and "stage" in given:
            job.pop("holdPause", None)  # Trevor's Play: a later overload pause may be auto-played again
            job.pop("paused", None)  # resume and rework re-enter a stage; spawn bookkeeping keeps the pause
            job.pop("limitResetAt", None)  # resume re-enters the same stage, so the stage-change drop below never runs
            job.pop("stalled", None)
        if job["stage"] != was and "outcome" not in given:
            job.pop("outcome", None)  # the last dashboard run's outcome describes the stage it left
        if "tty" in given:
            job["host"] = this_host()  # an interactive session start (spawn sets it for headless ones)
            job["pid"] = pid  # internal, not in FIELDS: a hand-set pid could mark a job alive forever
        if job["stage"] != was:
            job.pop("limitResetAt", None)  # serve.py's usage-limit hold ends when the job leaves its stage
            job.pop("stalled", None)  # so does a stall in that stage
            job.pop("soloRun", None)  # and a solo run's reservation (job 1361)
            job.pop("soloAt", None)
        if parks:  # job 1994: parked at its next column; auto_resume restarts it here once cool down ends
            job["stalled"], job["reason"] = True, STALL + COOLDOWN_PARK
        job["files"], job["diverged"] = files, div
        job["updatedAt"] = now()
    if parks:
        try:
            os.kill(park_pid, signal.SIGTERM)  # after the lock: the session ends having written its new column
        except OSError:
            pass
    if job["stage"] != was and job["stage"] in ("done", "needs-human"):
        play(sound(job["stage"]))


def questions_log(root, entry):
    """Append one JSON line to <scrum>/questions.log. Caller holds the board lock, so lines never interleave."""
    with open(Path(root) / "questions.log", "a") as f:
        f.write(json.dumps(entry) + "\n")


def log_stop(root, job_id, kind, reason, auto=False, **extra):
    """Append one stop line (kind: stall, machine, bigboy or refused) to questions.log. Caller holds the board lock.
    `auto`: the scrum clears it on its own (a stall auto_resume retries, any machine wait); the line carries
    "auto": true and process-health counts it for no metric. `extra` keys go on the line as they are."""
    questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id, "kind": kind,
                         "reason": reason, **({"auto": True} if auto else {}), **extra})


UNBLOCK_KINDS = ("round-limit", "check-fail", "ci-fail", "conflict", "blocked", "render", "stuck")
UNBLOCK_MAX = 2  # unblocks per job, ever; a kind is unblocked at most once (the loop guard compares kinds, not text)


GUARD_ASK_PREFIXES = ("Uncommitted change in", "Unpushed commits in")  # SKILL.md Merge "Main checkout guard" asks
GUARD_ASK_WRONG_BRANCH = " main checkout is on "  # the WRONG_BRANCH ask opens with the repo name, so it is matched inside


def is_guard_ask(reason) -> bool:
    """True when reason opens like one of Merge's Main checkout guard asks (SKILL.md)."""
    reason = str(reason or "")
    return reason.startswith(GUARD_ASK_PREFIXES) or GUARD_ASK_WRONG_BRANCH in reason[:80]


def park(root, job, question, parsed, title, recommend=None, auto=False, runlog=None):
    """The needs-human field update and questions.log line of cmd_ask. Caller holds the board lock and plays the sound.
    auto: the scrum answers it itself (claude_batch's Terminal batch), so the line carries "auto": true.
    runlog: the run log the stop names (park_spent), so the line carries "runlog" for process_health's sign-out check."""
    if job.get("reason") != question:
        job.pop("outcome", None)  # a new blocker: the last run's outcome no longer applies
    job.update(stage="needs-human", reason=question, question=question, options=parsed, stopTitle=title,
               updatedAt=now())
    job.pop("stalled", None)  # a question, not a stall: a later `set --unpause stage=` must not bring the flag back
    job.pop("limitResetAt", None)
    job.pop("stuck", None)  # job 2761: a new stop is not the one the stuck pass gave up on
    job.pop("stuckFiled", None)
    entry = {"date": now(), "project": Path(root).resolve().parent.name, "job": job["id"],
             "question": question, "options": parsed, "reason": question, "stopTitle": title,
             "kind": "bigboy" if question.startswith(("bigboy review: main not updated", BLOCKED)) else "ask"}
    if auto or is_guard_ask(question):
        entry["auto"] = True  # the scrum resumes or answers it itself: no stop for process_health
    if runlog:
        entry["runlog"] = runlog
    if recommend:
        job["recommend"] = entry["recommend"] = recommend
    else:
        job.pop("recommend", None)  # a re-ask without one drops the old question's advice
    questions_log(root, entry)


def _behind_main_prisma(root, job_id):
    """True when the job's worktree lacks its base and base differs under prisma/, with no behind-main rework yet:
    the Merge step "Auto-rework: behind main" applies, not a DATABASE_CHANGE ask. Any git failure is False."""
    job = next((j for j in read_board(root)["jobs"] if j["id"] == job_id), None)
    wt, base = (job or {}).get("worktree"), (job or {}).get("base")
    if not wt or not base or not Path(wt).is_dir() or base.startswith("-"):
        return False
    rework = Path(root) / "jobs" / job_id / "rework.md"
    if rework.exists() and any(l.startswith("Auto-rework: behind main") for l in rework.read_text(errors="replace").splitlines()):
        return False
    try:
        if subprocess.run(["git", "-C", str(wt), "merge-base", "--is-ancestor", base, "HEAD"], capture_output=True, timeout=60).returncode == 0:
            return False
        return bool(_git(wt, "diff", "--name-only", f"HEAD...{base}", "--", "prisma").strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def main_head(root, job=None, fetch=False):
    """The commit sha of the project's default branch from local refs, "" when none resolves. fetch=True first runs
    `git fetch -q origin <branch>` (60 s timeout; an error leaves the local ref). Used by the MAIN_WAIT hold."""
    repo = Path(root).resolve().parent
    try:
        ref, sha = default_head(repo)
        if fetch and ref.startswith("origin/"):
            subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", "--", ref[len("origin/"):]],
                           capture_output=True, timeout=60, check=False)
            ref, sha = default_head(repo)
        return sha
    except (ValueError, OSError, subprocess.SubprocessError):
        return ""


def _owned_dev_drift(root, job_id):
    """Why a DATABASE_CHANGE ask is refused (billmeez jobs 704, 768): every migration folder dev holds that the job lacks
    belongs to an open job, so wait-on or accept-drift settles it. None asks as before: a folder with no owner, an empty
    list, a failed dev-orphans run, an owner that is the job's parent (wait-on refuses it) or, when every owner waits on
    this job, folders drift-accepted.md already lists (the stop left is something else)."""
    try:
        orphans = cmd_dev_orphans(root, job_id)
        if not all(o["job"] for o in orphans):  # an empty list passes here and is caught by the all() below
            return None
        others = list(dict.fromkeys(o["job"] for o in orphans if not o["waits_on_me"]))
        if others:
            if worktree_job(root, job_id).get("parent") in others:
                return None
            return ("dev only differs by open jobs' migrations: do not ask. Run "
                    f'`B wait-on {job_id} {" ".join(others)} --then "approve {job_id}"`')
        accepted = Path(root) / "jobs" / job_id / "drift-accepted.md"
        listed = {l.split()[0] for l in accepted.read_text(errors="replace").splitlines() if l.strip()} \
            if accepted.exists() else set()
        if all(o["folder"] in listed for o in orphans):
            return None
        lines = "; ".join(f'{o["folder"]} {o["job"]}' for o in orphans)
        return (f"every job owning dev's extra migrations waits on this one: do not ask. Append `{lines}` (one per line) "
                f"to jobs/{job_id}/drift-accepted.md and re-run Migrate with accept-drift (lanes/migrate.md dev waits on me)")
    except (SystemExit, ValueError, OSError, subprocess.SubprocessError):
        return None


def cmd_ask(root, job_id, question, options, kind=None, recommend=None, *, title):
    """Park the job at needs-human with a closed question: options are 2-3 "label=command" strings, keyed a, b, c in
    order. recommend is an optional (key, why) naming the option the agent advises. Returns the stored option dicts.
    An eligible kind (lanes/unblock.md) leaves the job in its stage and returns {"unblock": True, "n": N} instead.
    title must be a STOP_TITLES key; it is stored as stopTitle on a parked job (not on an unblock, a stall or a queue wait: a check job asking `waiting on the
    E2E|Check|Build queue` stays in check with reason E2E_QUEUE_WAIT, CHECK_QUEUE_WAIT or BUILD_QUEUE_WAIT and returns {"waiting": True})."""
    if title not in STOP_TITLES:
        raise SystemExit(f"ask needs --title, one of: {', '.join(STOP_TITLES)} (got {title!r})")
    question = question.strip()
    if not question:
        raise SystemExit("ask needs a question")
    if kind is not None and not re.fullmatch(r"[a-z][a-z-]*", kind):
        raise SystemExit(f"bad kind {kind!r}; expected lowercase words joined by hyphens")
    if not 2 <= len(options) <= 3:
        raise SystemExit(f"ask needs 2 or 3 options, got {len(options)}")
    parsed = []
    for key, raw in zip("abc", options):
        label, sep, command = raw.partition("=")
        label, command = label.strip(), command.strip()
        if not sep or not label:
            raise SystemExit(f"bad option {raw!r}; expected label=command")
        if not ASK_COMMAND_RE.fullmatch(command):
            raise SystemExit(f"bad option command {command!r}; allowed: approve <id>, rework <id> \"<text>\", "
                             "followup <id> \"<fix>\", abort <id> [--requeue|--cascade], resume <id>, simple <id>, apply <id>, datafix <id>, shell: <command>")
        parsed.append({"key": key, "label": label, "command": command})
    if recommend is not None:
        rkey, why = recommend[0].strip(), clean(recommend[1])
        if rkey not in [o["key"] for o in parsed]:
            raise SystemExit(f"bad recommend key {rkey!r}; the question offers {', '.join(o['key'] for o in parsed)}")
        if not why:
            raise SystemExit("recommend needs a reason")
        recommend = {"key": rkey, "why": why}
    if title == "DATABASE_CHANGE" and _behind_main_prisma(root, job_id):
        raise SystemExit("this job is behind main with a prisma diff: do not ask. Append `Auto-rework: behind main` to "
                         "rework.md, merge origin/<default> per Conflicts sub-steps 1-4, go to the Check gate (no `B ask`)")
    if title == "DATABASE_CHANGE" and (why := _owned_dev_drift(root, job_id)):
        raise SystemExit(why)
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        if title == "EDIT_APPROVE" and job.get("lane") == "edit":  # job 2581: Trevor needs a page, a View app or a picture to judge from
            import serve  # here, not at the top: serve imports board
            after = {**job, "stage": "needs-human", "stopTitle": "EDIT_APPROVE"}
            r = Path(root)
            tries = [serve.view_target(r, after, True), serve.view_target(r, after)]
            if not any(t[0] for t in tries) and not serve.preview_files(r, after):
                raise SystemExit("EDIT_APPROVE needs something to open: " + "; ".join(t[2] for t in tries)
                                 + "; and preview.md lists no valid picture. Write view.md or preview.md first, then ask again")
        # job 1536: a CHECKS_FAILING ask whose last local Test or E2E run had load5 over cores is load too
        # job 2063: unless the question itself says the failure is on main or not from load
        loaded = title == "CHECKS_FAILING" and job["stage"] in WATCHED and job["stage"] not in ("merging", "deploying") \
            and not NOT_LOAD_RE.search(question) and checks_load(job)
        if job["stage"] in WATCHED and (_load_ask(question, title) or loaded):  # the machine, not the bug: wait, no unblocker
            if job.get("loadParked"):  # Trevor picked Carry on after a park: start the counts over, stall until load drops
                for k in ("loadWaits", "loadSolo", "loadParked"):
                    job.pop(k, None)
            waits = job.get("loadWaits", 0)
            solo = waits >= LOAD_WAITS_MAX and not job.get("loadSolo")
            if waits < LOAD_WAITS_MAX or solo:
                wait = LOAD_SOLO_WAIT if solo else f"{QUIET_CHECK_WAIT} {loaded}" if loaded else LOAD_BLOCK_WAIT
                reason = f"{STALL}{wait}"
                for k in ("question", "options", "recommend", "stopTitle", "outcome"):
                    job.pop(k, None)
                job.update(stalled=True, reason=reason, updatedAt=now(), **({"loadSolo": 1, "soloSince": now()} if solo else {"loadWaits": waits + 1}))
                questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id,
                                     "question": question, "reason": reason, "kind": "stall", "auto": True})
                return {"stalled": True}
            if not any(o["command"].startswith("rework ") for o in parsed):  # job 2082: never a resume/abort-only park
                detail = question[len(QUIET_PREFIX):].lstrip(" :") if question.lower().startswith(QUIET_PREFIX) else question
                what = " ".join(re.sub(r'["`$\\]', " ", detail or question).split()).rstrip(" .")  # shlex-safe in "..."
                if recommend and recommend["key"] == "c":
                    recommend = None  # it named the option the send-back takes the place of
                note = f"'{what}' failed the same way after a solo run on a quiet machine: find the cause in the code or its test setup"
                parsed = parsed[:2] + [{"key": "c", "label": "Send back with a note", "command": f'rework {job["id"]} "{note}"'}]
            job["loadParked"] = 1  # the next load ask after Trevor's Carry on starts loadWaits and loadSolo over
            question = f"Failed under machine load {LOAD_WAITS_MAX} times on a quiet machine: {question}"
            kind = None  # parked for Trevor: never spend an unblocker session on it
        kinds = job.get("unblockKinds", [])
        if kind in UNBLOCK_KINDS and job.get("unblocks", 0) < UNBLOCK_MAX and kind not in kinds:
            n = job.get("unblocks", 0) + 1
            job.update(unblocks=n, unblockKinds=[*kinds, kind], updatedAt=now())
            questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id,
                                 "kind": kind, "unblock": n, "question": question})
            return {"unblock": True, "n": n}
        was = job["stage"]
        if was == "check" and question.lower().startswith(MAIN_WAIT):  # main itself fails: held until main moves, no try spent
            reason = f"{STALL}{MAIN_WAIT} {question[len(MAIN_WAIT):].strip()}"
            for k in ("question", "options", "recommend", "stopTitle", "outcome"):
                job.pop(k, None)
            job.update(stalled=True, reason=reason, mainHead=main_head(root, job), updatedAt=now())
            questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id,
                                 "question": question, "reason": reason, "kind": "stall", "auto": True})
            return {"stalled": True}
        if was == "check" and (m := QUEUE_ASK_RE.match(question)):  # a capacity wait, not a stall: no try spent
            reason = {"E2E": E2E_QUEUE_WAIT, "BUILD": BUILD_QUEUE_WAIT}.get(m[1].upper(), CHECK_QUEUE_WAIT)
            for k in ("question", "options", "recommend", "stopTitle", "outcome", "stalled"):
                job.pop(k, None)
            job.update(reason=reason, updatedAt=now())
            questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id,
                                 "reason": reason, "kind": "queue-wait", "auto": True})
            return {"waiting": True}
        # a session that did not load the scrum agent types is a session fault: stalled in its stage, so
        # auto_resume retries it; not a human stop, so no question and no sound. A GitHub billing CI refusal stalls
        # the same way: its answer is always Try again, which auto_resume gives
        billing = was in WATCHED and CI_BILLING_RE.search(question)
        if billing or (was in WATCHED and AGENT_TYPES_RE.search(question)):
            reason = f"{STALL}{CI_BILLING_WAIT if billing else question}"
            hit = [job]
            if billing:  # one refusal parks every job waiting on CI, and alerts Trevor once (the first time only)
                alert = not any(j.get("reason") == reason for j in board["jobs"] if j["stage"] not in ("done", "aborted"))
                hit += [j for j in board["jobs"] if j is not job and j["stage"] == "merging"
                        and not j.get("paused") and not j.get("stalled")]
            for j in hit:
                if j.get("reason") != reason:
                    j.pop("outcome", None)
                for k in ("question", "options", "recommend", "stopTitle"):
                    j.pop(k, None)
                j.update(stalled=True, reason=reason, updatedAt=now())
                questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": j["id"],
                                     "question": question, "reason": reason, "kind": "stall", "auto": True})
            if billing and alert:
                play(sound("needs-human"))
            return {"stalled": True}
        park(root, job, question, parsed, title, recommend)
    if was != "needs-human":
        play(sound("needs-human"))
    return parsed


def _waits_on(jobs: list, start: str, target: str) -> bool:
    """True when following depends_on from job `start` (itself included), directly or through other jobs, reaches
    `target`. A loop that never reaches it ends the walk."""
    seen, todo = set(), [start]
    while todo:
        i = todo.pop()
        if i == target:
            return True
        if i not in seen:
            seen.add(i)
            todo += next((j.get("depends_on") or [] for j in jobs if j["id"] == i), [])
    return False


def cmd_wait_on(root, job_id, blocker, then=None) -> dict:
    """Park a builder-blocked job at stage waiting on other jobs on this board (SKILL.md New job step 5), so
    wake_waiting restarts it once all have merged. blocker is a full id or a number matching one id's NNN- start, or a
    list of them (lanes/migrate.md Migrate step 2): every blocker passes every check before anything changes.
    then="approve <job_id>" keeps the worktree and records it as `wake`: wake_waiting then
    parks the job at needs-human with Try again, and serve.py spawns approve. Appends `<epoch> <blocker>` to
    dep-waits.txt and a `depends_on:<blocker>` queue gate per blocker, for timing.md. Returns waiting_on as the id
    for one blocker, a list for several."""
    if then is not None and then != f"approve {job_id}":
        raise SystemExit(f"bad --then {then!r}; expected \"approve {job_id}\"")
    many = not isinstance(blocker, str)
    blockers = list(blocker) if many else [blocker]
    if not blockers:
        raise SystemExit("wait-on needs at least one blocker")
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        if then and not job.get("worktree"):  # its Try again is `approve`, which commands.md refuses without a worktree
            raise SystemExit(f"job {job_id} has no worktree, so --then \"approve {job_id}\" could never run; wait without --then")
        ids = [j["id"] for j in board["jobs"]]
        dep_ids = []
        for b in blockers:
            hits = [b] if b in ids else [i for i in ids if b.isdigit() and i.startswith(b + "-")]
            if len(hits) != 1:
                raise SystemExit(f"blocker {b!r} matches {len(hits)} jobs on the board; expected one")
            dep = find(board, hits[0])
            if dep["id"] == job_id:
                raise SystemExit(f"job {job_id} cannot wait on itself")
            if dep["id"] == job.get("parent"):
                raise SystemExit(f"job {job_id} cannot wait on its parent {dep['id']}; the parent waits on its children")
            if dep["stage"] == "done" or dep["stage"] == "aborted" and requeued_dep(root, dep) is None:
                raise SystemExit(f"blocker {dep['id']} is {dep['stage']}; there is nothing to wait for")
            if _waits_on(board["jobs"], dep["id"], job_id):  # reaching job_id would leave the whole cycle waiting for good
                raise SystemExit(f"blocker {dep['id']} already waits on {job_id}")
            if dep["id"] not in dep_ids:
                dep_ids.append(dep["id"])
        job.update(stage="waiting", depends_on=dep_ids, reason=f"waiting on {', '.join(dep_ids)}", updatedAt=now(),
                   **({"wake": then} if then else {"worktree": None}))
        job.pop("wake_at", None)  # an old cmd_wait_until time must not hold this wait
    try:  # timing.md: _timing_row moves this wait from Spec to Queue
        with (Path(root) / "jobs" / job_id / "dep-waits.txt").open("a", encoding="utf-8") as f:
            for d in dep_ids:
                f.write(f"{int(time.time())} {d}\n")
    except OSError:
        pass
    for d in dep_ids:
        note_queue_gate(root, job_id, f"depends_on:{d}")
    return {"id": job_id, "waiting_on": dep_ids if many and len(dep_ids) > 1 else dep_ids[0]}


MISSING_LOCALLY = ("from the database are not found locally in",
                   "applied to the database but missing from the local migrations directory")
MIGRATE_STATUS_MARKERS = ("migrations found in", "Database schema is up to date", "have not yet been applied",
                          "following migration", "Datasource")


def parse_missing_migrations(text) -> list:
    """The folders `prisma migrate status` lists under "The migration(s) from the database are not found locally in
    prisma/migrations:" (Prisma 5.22 and 6.19, printed when local and dev histories diverge), one per line, in order.
    A name is letters, digits, `_` and `-`; the list ends at a blank line, and any other line inside it raises ValueError."""
    out, on = [], False
    for line in (text or "").splitlines():
        t = line.strip()
        if any(h in t for h in MISSING_LOCALLY):
            on = True
        elif on and not t:
            if out:
                on = False  # the list ended
        elif on:
            if not re.fullmatch(r"[\w-]+", t):
                raise ValueError(f"unreadable line in the dev-only migration list: {t!r}")
            out.append(t)
    return out


DEV_ORPHANS_PROBE = "99999999999999_scrum_dev_orphans_probe"


def migrate_status_text(wt, timeout=120):
    """`npx prisma migrate status` run from the worktree with the dev env (.env.local, as /trevskills-migrate Step 0b:
    `npx dotenv -e .env.local --` when the worktree has one) against a temp copy of its prisma/ folder plus one
    unapplied probe folder: Prisma 5.22 and 6.19 list the dev-only folders only when local also holds a folder dev
    lacks, and print "Database schema is up to date!" otherwise. Status only reads the database. Returns the combined
    output (a non-zero exit is normal for drift), or None with no prisma/schema.prisma, a failed copy, a spawn failure
    or a timeout. Never prints env values."""
    src = Path(wt) / "prisma"
    if not (src / "schema.prisma").is_file():
        return None
    env = ["npx", "dotenv", "-e", ".env.local", "--"] if (Path(wt) / ".env.local").exists() else []
    try:
        with tempfile.TemporaryDirectory(prefix="dev-orphans-") as tmp:
            copy = Path(tmp) / "prisma"
            shutil.copytree(src, copy)
            probe = copy / "migrations" / DEV_ORPHANS_PROBE
            probe.mkdir(parents=True)
            (probe / "migration.sql").write_text("SELECT 1;\n", encoding="utf-8")
            r = subprocess.run(env + ["npx", "prisma", "migrate", "status", "--schema", str(copy / "schema.prisma")],
                               cwd=wt, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, shutil.Error):
        return None
    return (r.stdout or "") + (r.stderr or "")


def branch_paths(wt, job_id):
    """Every path on branch scrum/<job_id> (`git ls-tree -r --name-only`), or None when git fails."""
    try:
        r = subprocess.run(["git", "-C", str(wt), "ls-tree", "-r", "--name-only", f"scrum/{job_id}", "--"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.splitlines() if r.returncode == 0 else None


def _on_ref(wt, ref, path):
    """True when `<ref>:<path>` exists in the repo at wt (`git cat-file -e`), False when the ref resolves but lacks the
    path, None on any git failure (no repo, an unknown ref, a ref starting `-`, a timeout)."""
    if not ref or str(ref).startswith("-"):
        return None
    try:
        r = subprocess.run(["git", "-C", str(wt), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return None
        r = subprocess.run(["git", "-C", str(wt), "cat-file", "-e", f"{ref}:{path}"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode == 0


def cmd_dev_orphans(root, job_id) -> list:
    """[{"folder", "job", "gone", "down", "waits_on_me"}] for each migration folder dev holds that the job's worktree lacks (parsed from
    `prisma migrate status`), job being the one board job not done or aborted whose branch tree has a path containing
    `/<folder>/`, else None. With job None, gone is the first aborted job whose branch tree has that path, whose
    jobs/<gone>/ folder exists with neither migrated.md nor prod-migrate-started.md (Merge writes the latter before the
    prod migrate, so a missing migrated.md alone is no proof it never reached prod) and whose base lacks prisma/migrations/<folder>/
    migration.sql; down is `scrum/<gone>:prisma/migrations/<folder>/down.sql` when that branch has it. A git failure
    reading a gone job's tree or base leaves both None. Raises SystemExit (main prints [] and exits 1) when status fails
    or is unrecognisable. waits_on_me is True when job is set and _waits_on(job, job_id) holds (the cmd_wait_on circle)."""
    job = worktree_job(root, job_id)
    text = migrate_status_text(job["worktree"])
    if text is not None and DEV_ORPHANS_PROBE not in text:
        raise SystemExit("prisma migrate status did not name the probe folder, so its listing cannot be trusted")
    try:
        folders = parse_missing_migrations(text)
    except ValueError as e:
        raise SystemExit(str(e))
    if not folders and not (text and any(m in text for m in MIGRATE_STATUS_MARKERS)):
        raise SystemExit("prisma migrate status gave no recognisable output")
    if not folders and any(h in text for h in MISSING_LOCALLY):
        raise SystemExit("prisma migrate status listed dev-only migrations but no folder name could be read")
    jobs = read_board(root)["jobs"]
    open_ids = [j["id"] for j in jobs if j["stage"] not in ("done", "aborted") and j["id"] != job_id]
    aborted = [j for j in jobs if j["stage"] == "aborted" and j["id"] != job_id]
    trees, out = {}, []

    def tree(i):
        if i not in trees:
            trees[i] = branch_paths(job["worktree"], i)
            if trees[i] is None:
                print(f"dev-orphans: cannot list branch scrum/{i}", file=sys.stderr)
        return trees[i] or []
    for f in folders:
        owner = next((i for i in open_ids if any(f"/{f}/" in "/" + p for p in tree(i))), None)
        gone = down = None
        for j in aborted if owner is None else []:
            i = j["id"]
            jd = Path(root) / "jobs" / i
            if not any(f"/{f}/" in "/" + p for p in tree(i)) or not jd.is_dir() \
                    or (jd / "migrated.md").exists() or (jd / "prod-migrate-started.md").exists():
                continue
            on_base = _on_ref(job["worktree"], j.get("base"), f"prisma/migrations/{f}/migration.sql")
            if on_base is None:
                print(f"dev-orphans: cannot read base of {i}", file=sys.stderr)
                break
            if on_base:
                continue
            gone = i
            if f"prisma/migrations/{f}/down.sql" in tree(i):
                down = f"scrum/{i}:prisma/migrations/{f}/down.sql"
            break
        out.append({"folder": f, "job": owner, "gone": gone, "down": down,
                    "waits_on_me": owner is not None and _waits_on(jobs, owner, job_id)})
    return out


def dev_migration_state(wt, folders, timeout=120) -> str:
    """"free" when the dev _prisma_migrations table holds none of folders, "held" when it holds one, "unreadable" when it
    cannot be asked. One read-only DO block through `prisma db execute` with the env migrate_status_text uses."""
    if not all(re.fullmatch(r"[\w-]+", f) for f in folders):
        return "unreadable"
    names = ", ".join(f"'{f}'" for f in folders)
    sql = ('DO $$ BEGIN IF EXISTS (SELECT 1 FROM "_prisma_migrations" WHERE migration_name IN (' + names + ')) '
           "THEN RAISE EXCEPTION 'scrum_migration_held'; END IF; END $$;\n")
    env = ["npx", "dotenv", "-e", ".env.local", "--"] if (Path(wt) / ".env.local").exists() else []
    try:
        r = subprocess.run(env + ["npx", "prisma", "db", "execute", "--stdin", "--schema", "prisma/schema.prisma"],
                           cwd=wt, input=sql, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return "unreadable"
    if r.returncode == 0:
        return "free"
    return "held" if "scrum_migration_held" in (r.stdout or "") + (r.stderr or "") else "unreadable"


# prod-migrate-started.md is not one: Migrate step 1 writes it before prod is touched; dev, migrated first, holds an applied folder
APPLIED_MARKERS = ("migrated.md", "dev-migrated.md")


def cmd_migration_order(root, job_id, fix=False) -> dict:
    """{"ok": true} when every prisma/migrations folder the branch adds sorts after the newest one on the base branch at
    origin (fetched first), else {"ok": false, "why", "stale", "newest"} (jobs 703, 1059, 1760). With fix, the stale
    folders, and any added one a rename would otherwise jump past, take the next free timestamps with git mv, the files
    the branch changed take the new names, and it is committed: {"ok": true, "renamed": {old: new}}. It never renames a
    folder that may be applied: an APPLIED_MARKERS file in the job folder, or dev holding it or being unreadable."""
    job = worktree_job(root, job_id)
    wt = Path(job["worktree"])

    def fail(why, **more):
        return {"ok": False, "why": why, **more}

    def names(*args):
        return [p for p in _git(wt, *args).decode(errors="replace").split("\0") if p]

    try:
        if not names("ls-files", "-z", "--", "prisma/migrations"):
            return {"ok": True}
        ref = job["base"]
        if not ref.startswith("origin/"):
            branch = base_branch(root)
            ref = f"origin/{branch}" if branch else default_head(wt)[0]
        if not ref.startswith("origin/"):
            return fail("no base branch at origin to compare with")
        try:
            _git(wt, "fetch", "-q", "origin")
        except (ValueError, subprocess.SubprocessError) as e:
            return fail(f"git fetch origin failed: {e}")
        on_base = {p.split("/")[2] for p in names("ls-tree", "-d", "-z", "--name-only", ref, "--", "prisma/migrations/")}
        added = sorted({p.split("/")[2] for p in names("diff", "--diff-filter=A", "--name-only", "-z", f"{ref}...HEAD",
                                                      "--", "prisma/migrations")
                        if re.fullmatch(r"prisma/migrations/[^/]+/migration\.sql", p)} - on_base)
        newest = max(on_base, default="")
        stale = [f for f in added if f <= newest]
        if not stale:
            return {"ok": True}
        found = {"stale": stale, "newest": newest}
        why = f"{', '.join(stale)} does not sort after {newest} on {ref}"
        if not fix:
            return fail(why, **found)
        marker = next((m for m in APPLIED_MARKERS if (Path(root) / "jobs" / job_id / m).exists()), None)
        if marker:
            return fail(f"{why}; not renamed: {marker} says it may be applied", **found)
        renamed, prev = {}, newest
        for f in added:
            if f > prev:
                prev = f
                continue
            now_at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
            after = datetime.strptime(prev[:14], "%Y%m%d%H%M%S") + timedelta(seconds=1)
            prev = renamed[f] = max(now_at, after).strftime("%Y%m%d%H%M%S") + f[14:]
        state = dev_migration_state(wt, list(renamed))
        if state != "free":
            held = "the dev database holds it" if state == "held" else "cannot read the dev _prisma_migrations table"
            return fail(f"{why}; not renamed: {held}", **found)
        if _git(wt, "status", "--porcelain", "--untracked-files=no").strip():
            return fail(f"{why}; not renamed: the worktree has uncommitted changes", **found)
        changed = names("diff", "--name-only", "-z", "--diff-filter=d", f"{ref}...HEAD")
        for old, new in renamed.items():
            _git(wt, "mv", "--", f"prisma/migrations/{old}", f"prisma/migrations/{new}")
        pattern = re.compile("|".join(map(re.escape, renamed)).encode())
        touched = []
        for path in changed:
            parts = path.split("/")
            if parts[:2] == ["prisma", "migrations"] and len(parts) > 3 and parts[2] in renamed:
                parts[2] = renamed[parts[2]]
            file = wt.joinpath(*parts)
            if file.is_symlink() or not file.is_file():
                continue
            data = file.read_bytes()
            out = pattern.sub(lambda m: renamed[m[0].decode()].encode(), data)
            if out != data:
                file.write_bytes(out)
                touched.append("/".join(parts))
        if touched:
            _git(wt, "add", "--", *touched)
        _git(wt, "commit", "-q", "-m", f"Rename migration folders to sort after {ref}")
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        return fail(str(e))
    return {"ok": True, "renamed": renamed}


def cmd_wait_until(root, job_id, when) -> dict:
    """Park a job at stage waiting until an outside limit resets at `when` (UTC ISO time): wake_at is its epoch and
    `wake` is "approve <job_id>", so the worktree stays and wake_waiting retries it once that time passes."""
    try:  # a time with no offset is UTC, never this Mac's local time
        t = datetime.fromisoformat(when)
        at = (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError):
        at = None
    if at is None:
        raise SystemExit(f"bad time {when!r}; expected a UTC ISO time like 2026-12-02T18:00:00Z")
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        job.update(stage="waiting", depends_on=[], wake=f"approve {job_id}", wake_at=at,
                   reason=f"waiting until {_iso(at)}", updatedAt=now())
    return {"id": job_id, "wake_at": at}


STRAY_FRESH_S = 30 * 60  # an edit on main touched within this long may still be another chat's live work


def cmd_main_heal(root, job_id) -> int:
    """Merge guard (job 2758): the main checkout (parent of root) holds uncommitted edits to tracked files. None listed:
    print CLEAN. Any listed file modified within STRAY_FRESH_S: print WAIT <file> and change nothing (a deleted file has no
    mtime and counts as stale). Otherwise save `git diff --binary` of them as attachments/stray-<YYYYMMDD-HHMM>-<id>.patch (`-2`, `-3` … when that name is taken),
    check it reverses, `git checkout --` the files, check it applies to the clean tree, and add a --top simple backlog
    item that applies the patch; print HEALED <patch> <item id>. A failing check restores the tree and deletes the patch:
    print FAIL <why>, return 1. The job's worktree is never touched."""
    check_id(job_id)
    repo = Path(root).resolve().parent

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=60)

    def err(r):
        return r.stderr.decode(errors="replace").strip()[:200]

    st = git("status", "--porcelain", "-z", "--untracked-files=no")
    if st.returncode:
        print(f"FAIL git status failed: {err(st)}")
        return 1
    files, parts, i = [], st.stdout.decode(errors="replace").split("\0"), 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) > 3:
            files.append(e[3:])
            if e[0] in "RC":
                i += 1  # a rename lists its old path as the next entry
    if not files:
        print("CLEAN")
        return 0
    for f in files:
        try:
            fresh = time.time() - (repo / f).stat().st_mtime < STRAY_FRESH_S
        except OSError:
            fresh = False  # deleted: no mtime
        if fresh:
            print(f"WAIT {f}")
            return 0
    stamp = f"stray-{datetime.now().strftime('%Y%m%d-%H%M')}-{job_id}"
    d = git("diff", "--binary", "HEAD", "--", *files)
    if d.returncode or not d.stdout:
        print(f"FAIL git diff gave no patch: {err(d)}")
        return 1
    (Path(root) / "attachments").mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):  # exclusive creation: a heal in the same minute never overwrites an earlier patch
        name = f"{stamp}.patch" if n == 1 else f"{stamp}-{n}.patch"
        patch = Path(root) / "attachments" / name
        try:
            with open(patch, "xb") as f:
                f.write(d.stdout)
            break
        except FileExistsError:
            continue
    else:
        print("FAIL no free patch name")
        return 1
    cleaned = False

    def fail(why):
        if cleaned:  # the checkout ran: put the edit back
            if git("apply", str(patch)).returncode:  # the patch is the only copy of the edit: keep it
                print(f"FAIL {why}; edit not restored, saved at {patch}")
                return 1
        patch.unlink(missing_ok=True)
        print(f"FAIL {why}")
        return 1

    r = git("apply", "--check", "-R", str(patch))
    if r.returncode:
        return fail(f"patch does not reverse: {err(r)}")
    r = git("checkout", "HEAD", "--", *files)
    if r.returncode:
        return fail(f"git checkout failed: {err(r)}")
    cleaned = True
    r = git("apply", "--check", str(patch))
    if r.returncode:
        return fail(f"patch does not apply to the clean tree: {err(r)}")
    item = (f"Lane: simple — mechanical. Complex: no. git apply scrum/attachments/{name}: another chat's uncommitted "
            f"edit to {', '.join(files)}, saved by job {job_id}'s merge guard; land it as is (a conflict: rework the patch "
            f"onto main).")
    try:
        added = cmd_backlog_add(root, [item], top=True)
    except BaseException as e:  # SystemExit from a refused item too
        return fail(f"backlog add failed: {e}")
    if not added:
        return fail("backlog add stored nothing")
    first = next((l for l in (Path(root) / "backlog.md").read_text().splitlines() if l.startswith("- [ ]")), "")
    m = re.search(r" \{#([a-z0-9]{4})\}", first)
    print(f"HEALED {patch} {m[1] if m else clean(item, 40)}")
    return 0


def parked_waiting(job) -> bool:
    """A job wake_waiting may claim or park: waiting on depends_on or on a wake_at (cmd_wait_until) that has passed, with
    no parent (cmd_ready's) unless it has `wake`, and no Human setup or pause."""
    at = job.get("wake_at")
    return bool(job["stage"] == "waiting" and (job.get("wake") or not job.get("parent")) and job.get("setup") != "pending"
                and not job.get("paused") and (job.get("depends_on") or at) and not (at and time.time() < at))


def moved_to(dep):
    """The folder of a job newjob.md 3b aborted with `moved to <folder> backlog`, else None."""
    m = CLOUD_MOVED.fullmatch(str((dep or {}).get("reason") or ""))
    return m[1] if m else None


def move_after(root, job_id, dep, folder, deps=None) -> bool:
    """A waiting job whose blocker `dep` newjob.md 3b moved to registered repo `folder`: file its feature.md first in that
    repo's backlog with ` (moved from <job_id>)` and a `{needs #<id>}` for every blocker in `deps` (default `[dep]`) that
    is not done here: each must be a job moved to `folder` whose own open item (`(moved from <blocker>)`) that backlog
    holds (a claimed one still blocks). Then abort the job here as `moved to <folder> backlog` so its own waiters follow.
    False (nothing filed or aborted here, today's ask stands) when the folder is not registered, the job has no
    feature.md, any blocker is unmapped (still running here, moved elsewhere or not found there), or the add or abort fails."""
    try:
        dest = add_target(root, folder)
        if dest is None or Path(dest).resolve() == Path(root).resolve():
            return False
        text = " ".join((Path(root) / "jobs" / job_id / "feature.md").read_text(encoding="utf-8", errors="replace").split())
        if not text:
            return False
        jobs = {j["id"]: j for j in read_board(root)["jobs"]}
        backlog = read_backlog(dest)[1]
        tags = []
        for d in dict.fromkeys(deps or [dep]):
            if (jobs.get(d) or {}).get("stage") == "done":
                continue
            items = [i for i in backlog if i["id"] and i["text"].endswith(f"(moved from {d})")]
            if moved_to(jobs.get(d)) != folder or not items:
                return False
            tags.append(next((i["id"] for i in items if not i["done"]), items[-1]["id"]))
        needs = "".join(f" {{needs #{t}}}" for t in tags)
        cmd_backlog_add(dest, [f"{text} (moved from {job_id}){needs}"], top=True, unless_open=f"(moved from {job_id})")
        cmd_abort(root, job_id, False, f"moved to {folder} backlog")
        return True
    except (OSError, ValueError, SystemExit) as e:
        print(f"wake_waiting: {job_id}: move to {folder} failed: {e}", file=sys.stderr)
        return False


def wake_waiting(root, room=None, hold=None) -> dict:
    """Claim (stage -> spec) up to room (None = no cap) parentless waiting jobs whose depends_on are all done; drop a
    dependency that was aborted or is gone (reason and jobs/<id>/dependency.log name it; the job goes on); a job whose blocker
    moved to a registered repo's backlog is filed there and aborted instead (move_after), else asked. A BigBoy/Run-all child is left to cmd_ready. A `wake` job
    (cmd_wait_on then=, child or not) is never claimed into spec: it goes back to needs-human with Try again, counts
    against room and is listed under "retry" (only when any is). A job for which `hold(job)` is truthy (a sibling blocks
    the restart) is left as it is, waiting with its wake, outside room. Returns {"ready", "lost"[, "retry"]}."""
    ready, lost, retry = [], {}, []
    if not any(map(parked_waiting, read_board(root)["jobs"])):  # nothing parked: never rewrite board.json each tick
        return {"ready": ready, "lost": []}
    with locked_board(root) as board:
        stage = {j["id"]: j["stage"] for j in board["jobs"]}
        by_id = {j["id"]: j for j in board["jobs"]}
        for j in filter(parked_waiting, board["jobs"]):
            for n, d in enumerate(j.get("depends_on") or []):  # a requeued blocker: wait on the job that took its item
                if (new := requeued_dep(root, by_id.get(d) or {})) and new in by_id and new not in j["depends_on"]:
                    j["depends_on"][n] = new
            deps = j.get("depends_on") or []
            gone = [d for d in deps if stage.get(d) in (None, "aborted") and not dep_met(by_id.get(d))
                    and requeued_dep(root, by_id.get(d) or {}) is None]
            pending = [d for d in deps if stage.get(d) == "aborted" and requeued_dep(root, by_id[d]) is not None]
            if pending:
                continue  # its request is on the backlog again: wait for the job that runs it
            dropped = [d for d in gone if not moved_to(by_id.get(d))]  # removed for good: nobody needs to answer for it
            note = f"dropped {', '.join(dropped)} from depends_on: aborted or removed, so this job no longer waits on it"
            deps = [d for d in deps if d not in dropped]
            gone = [d for d in gone if d not in dropped]

            def apply_drop(j=j, deps=deps, dropped=dropped, note=note):
                j["depends_on"] = deps
                j["reason"] = note
                try:  # a line in the job's own folder so Trevor can undo it
                    (Path(root) / "jobs" / j["id"]).mkdir(parents=True, exist_ok=True)
                    with open(Path(root) / "jobs" / j["id"] / "dependency.log", "a") as f:
                        f.write(f"{now()} {note}\n")
                except OSError as e:
                    print(f"wake_waiting: {j['id']}: dependency.log: {e}", file=sys.stderr)

            # with nothing left to wait on, the drop waits for the claim: a held or over-room job keeps its depends_on so a later tick sees it
            if dropped and (deps or j.get("wake_at") or gone):
                apply_drop()
            if gone:
                dep = next((d for d in gone if moved_to(by_id.get(d))), gone[0])  # any moved blocker, not only the first gone
                lost[j["id"]] = (dep, j.pop("wake", None), moved_to(by_id.get(dep)), list(deps))
            elif all(dep_met(by_id.get(d)) for d in deps) and (room is None or len(ready) + len(retry) < room):  # rest wait a tick
                if hold and hold(j):  # inside the lock: hold must not re-read board.json
                    continue
                if dropped and j.get("depends_on") != deps:
                    apply_drop()
                if j.get("wake"):  # no sound: serve.py spawns the retry right away, the card only covers a dead session
                    q = (f"retry: {deps[0]} is done, so this job tries again." if deps else
                         f"retry: {', '.join(dropped)} was aborted or removed, so this job tries again." if dropped else
                         "retry: the limit is reset, so this job tries again.")
                    j.update(stage="needs-human", question=q, reason=q, stopTitle="DEPENDENCY", updatedAt=now(), options=[
                        {"key": "a", "label": "Try again", "command": f"approve {j['id']}"},
                        {"key": "b", "label": "Remove this job", "command": f"abort {j['id']} --cascade"}])
                    j.pop("wake")
                    j.pop("wake_at", None)
                    j.pop("recommend", None)
                    retry.append(j["id"])
                else:
                    j.update(stage="spec", reason=j["reason"] if dropped else None, updatedAt=now())
                    ready.append(j["id"])
                j["started_by"] = "wake"  # serve.py's cool-down refusal lets a woken start through
    for job_id, (dep, wake, folder, all_deps) in lost.items():
        try:  # one refused ask (the job was aborted meanwhile) must not hide the claimed ready jobs from the caller
            if folder and move_after(root, job_id, dep, folder, all_deps):
                continue  # filed in that repo's backlog and aborted here: its own waiters follow next tick
            if folder:  # newjob.md 3b moved the blocker to another repo's backlog: it never merges here
                cmd_ask(root, job_id, f"blocked: {dep} moved to the {folder} backlog, so it will never merge here and this job "
                        f"has nothing to wait for. If this change belongs in {folder} too, move it there.",
                        [f"Put back on the backlog=abort {job_id} --requeue", f"Remove this job=abort {job_id} --cascade"],
                        title="DEPENDENCY")
        except SystemExit as e:
            print(f"wake_waiting: {job_id}: {e}", file=sys.stderr)
    return {"ready": ready, "lost": list(lost), **({"retry": retry} if retry else {})}


APPROVAL_FILE = "approval.json"  # jobs/<id>/approval.json, never feature.md: job text alone grants no send approval


DRAFT_ID_RE = re.compile(r"[0-9a-f]{16}")  # message_helper.py DRAFT_ID; also keeps a path out of the drafts folder
DRAFT_TTL_S = 3600  # message_helper.py DRAFT_TTL_S: it never sends an older draft
NEED_DRAFT = ("approved_by_trevor takes only Message Helper's own draft: ask Message Helper for a draft "
              "(message_draft), read it to him and pass its id as draft_id")


def drafts_dir():
    """Where message_helper.py keeps its drafts: $MESSAGE_HELPER_DRAFTS, else ~/.claude/message-helper-drafts."""
    return Path(os.environ.get("MESSAGE_HELPER_DRAFTS") or Path.home() / ".claude" / "message-helper-drafts")


def read_draft(draft_id):
    """(the Message Helper draft record, "") or (None, why it cannot be read)."""
    if not isinstance(draft_id, str) or not DRAFT_ID_RE.fullmatch(draft_id):
        return None, "draft_id must be 16 lowercase hex characters"
    try:
        record = json.loads((drafts_dir() / f"{draft_id}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "there is no draft with that id"
    except (OSError, UnicodeDecodeError, ValueError):
        return None, "the draft file is unreadable"
    if not isinstance(record, dict) or not all(isinstance(record.get(k), str) for k in ("person", "channel", "text")) \
            or not isinstance(record.get("created"), (int, float)):
        return None, "the draft file is unreadable"
    return record, ""


def draft_check(draft_id, person, channel, message):
    """(draft record, "") when Message Helper's draft draft_id is unsent, under an hour old and holds exactly this
    person, channel and message; else (None, the reason)."""
    record, why = read_draft(draft_id)
    if record is None:
        return None, why
    if record.get("sent") is not None:
        return None, "that draft was already sent or replaced"
    if not 0 <= time.time() - record["created"] < DRAFT_TTL_S:
        return None, f"that draft is over {DRAFT_TTL_S // 60} minutes old"
    if person != record["person"]:
        return None, "person differs from the draft's"
    if channel != record["channel"]:
        return None, "channel differs from the draft's"
    if _same_words(message) != _same_words(record["text"]):
        return None, "message differs from the draft's words"
    return record, ""


def approval_record(raw):
    """scrum_add's approved_by_trevor as the approval.json dict, or SystemExit with a plain error (job 2983). Only a
    Message Helper draft counts, so a chat can never approve words it wrote itself (messageManager 483 and 487)."""
    if not isinstance(raw, dict):
        raise SystemExit(f"approved_by_trevor must be an object with draft_id, person, channel and message. {NEED_DRAFT}")
    for key in ("draft_id", "person", "channel", "message"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise SystemExit(f"approved_by_trevor.{key} must be a non-blank string. {NEED_DRAFT}")
    record, why = draft_check(raw["draft_id"], raw["person"], raw["channel"], raw["message"])
    if record is None:
        raise SystemExit(f"approved_by_trevor refused: {why}. {NEED_DRAFT}")
    return {"draft_id": raw["draft_id"], "person": record["person"], "channel": record["channel"],
            "message": record["text"], "approved_by": "trevor", "at": now()}


def _same_words(text):
    return " ".join(text.split())


def cmd_approval_check(root, job_id, recipient, message):
    """Whether jobs/<id>/approval.json approves sending this message to this recipient, and its Message Helper draft
    still holds those words; never raises (job 2983). A yes carries what `message_helper send` needs."""
    if not isinstance(job_id, str) or not ID_RE.match(job_id):
        return {"approved": False, "reason": f"bad job id {job_id!r}"}
    try:
        stored = json.loads((Path(root) / "jobs" / job_id / APPROVAL_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"approved": False, "reason": "no approval recorded for this job; ask Trevor"}
    except (OSError, UnicodeDecodeError, ValueError):
        return {"approved": False, "reason": "approval.json is unreadable or not JSON; ask Trevor"}
    if not isinstance(stored, dict) or not stored.get("draft_id"):
        return {"approved": False, "reason": "approval.json names no Message Helper draft; ask Trevor"}
    if not all(isinstance(stored.get(k), str) and stored[k].strip() for k in ("person", "channel", "message")):
        return {"approved": False, "reason": "approval.json has no person, channel and message; ask Trevor"}
    if _same_words(recipient or "") != _same_words(stored["person"]):
        return {"approved": False, "reason": "recipient differs from the approved one; ask Trevor"}
    if _same_words(message or "") != _same_words(stored["message"]):
        return {"approved": False, "reason": "message differs from the approved one; ask Trevor"}
    record, why = draft_check(stored["draft_id"], stored["person"], stored["channel"], stored["message"])
    if record is None:
        return {"approved": False, "reason": f"{why}; draft it again and ask Trevor"}
    return {"approved": True, "reason": "matches the approval", "draft_id": stored["draft_id"],
            "person": record["person"], "channel": record["channel"], "message": record["text"]}


def cmd_approval_audit(since):
    """(exit code, lines) for every registered project's jobs/*/approval.json dated on or after `since` (YYYY-MM-DD):
    1 with a line per job whose approval has no draft_id or differs from its draft file (sent or expired drafts still
    count), 75 when there are none yet, else 0. Reads only."""
    checked, bad = 0, []
    for name, repo in projects().items():
        for path in sorted((repo / "scrum" / "jobs").glob(f"*/{APPROVAL_FILE}")):
            job = f"{name} job {path.parent.name}"
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
                at = datetime.fromisoformat(stored["at"]).astimezone().date().isoformat()  # his local day
            except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
                bad.append(f"{job}: approval.json is unreadable or has no date")
                continue
            if at < since:
                continue
            checked += 1
            if not stored.get("draft_id"):
                bad.append(f"{job}: no draft_id")
                continue
            record, why = read_draft(stored["draft_id"])
            if record is None:
                bad.append(f"{job}: {why}")
            elif stored.get("person") != record["person"] or stored.get("channel") != record["channel"] \
                    or _same_words(str(stored.get("message") or "")) != _same_words(record["text"]):
                bad.append(f"{job}: person, channel or message differ from draft {stored['draft_id']}")
    if bad:
        return 1, bad
    if not checked:
        return 75, [f"no send approvals since {since} yet"]
    return 0, [f"{checked} send approvals since {since} hold Message Helper's own words"]


def cmd_unblock_log(root, job_id):
    """Log the verdict of the job's latest scrum-unblocker file (jobs/<id>/unblock-<unblocks>.md) to questions.log."""
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        n, kind = job.get("unblocks", 0), (job.get("unblockKinds") or [None])[-1]
        try:
            lines = (Path(root) / "jobs" / job_id / f"unblock-{n}.md").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            lines = []
        first = lines[0].strip() if lines else ""
        verdict = first[9:] if first in ("VERDICT: REWORK", "VERDICT: RESPEC", "VERDICT: ESCALATE") else "INVALID"
        blocker = lines[1].strip() if len(lines) > 1 else ""
        questions_log(root, {"date": now(), "job": job_id, "kind": kind, "verdict": verdict, "blocker": blocker})
    return {"verdict": verdict, "blocker": blocker, "kind": kind, "n": n}


STUCK_KIND = "stuck"  # job 2761: the unblock kind of serve.py stuck_tick's pass on a stop auto-answer left open
STUCK_QUESTION_MAX = 120  # characters of the stop's question quoted in the stuck backlog item
STUCK_EVIDENCE_MAX = 600  # characters of the unblocker's verdict file (else stop.md) quoted in the stuck backlog item


def _stuck_refusal(job, job_id, cmd):
    """Raise SystemExit when `job` may never be marked stuck: an edit-lane job keeps its own approval path (job 2761)."""
    if job.get("lane") == "edit":
        raise SystemExit(f"{cmd}: job {job_id} is an edit-lane job; it keeps its own approval path and is never stuck")


def cmd_stuck_start(root, job_id, expect=None):
    """`stuck-start <id>` (job 2761, serve.py stuck_tick): start one `stuck` unblock on a needs-human job. While its
    unblocks are under UNBLOCK_MAX and `stuck` is not in its unblockKinds, count the unblock, set `stuck` (the dashboard's
    Stuck: Claude clears column), log it to questions.log and return {"unblock": True, "n": N}; the job stays parked,
    question and all. Already unblocked for `stuck`, or at UNBLOCK_MAX: cmd_stuck_escalate at once and {"unblock": False}.
    A job not at needs-human, or (given `expect`) whose updatedAt changed since the caller read it, gets {"unblock": False}
    and no write. An edit-lane job is refused (SystemExit)."""
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        _stuck_refusal(job, job_id, "stuck-start")
        if job["stage"] != "needs-human" or (expect is not None and job.get("updatedAt") != expect):
            return {"unblock": False}
        kinds = job.get("unblockKinds", [])
        if job.get("unblocks", 0) < UNBLOCK_MAX and STUCK_KIND not in kinds:
            n = job.get("unblocks", 0) + 1
            job.update(unblocks=n, unblockKinds=[*kinds, STUCK_KIND], stuck=True, updatedAt=now())
            questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id,
                                 "kind": STUCK_KIND, "unblock": n, "question": job.get("question") or job.get("reason") or ""})
            return {"unblock": True, "n": n}
    cmd_stuck_escalate(root, job_id)
    return {"unblock": False}


def cmd_stuck_escalate(root, job_id):
    """`stuck-escalate <id>` (job 2761): the stuck pass could not clear the stop (ESCALATE, INVALID, the unblock cap or a
    session that never started or ended with no verdict). Sets `stuck` and `stuckFiled` (serve.py stuck_tick files no
    second time) on the needs-human job (its question stays open) and adds one --top backlog
    item `Fix at its source: stop <TITLE> on job <id> parked as stuck (<question, first STUCK_QUESTION_MAX chars>); name
    the repo files it changes. Project: <name>[. Evidence (<file>): <first STUCK_EVIDENCE_MAX chars of jobs/<id>/unblock-<unblocks>.md, else stop.md>]` to the trevskills-scrum board (add_target; this board when none is registered), skipped
    while an open item already holds `stop <TITLE> on job <id> parked as stuck`, so a rerun adds no second item.
    Refuses (SystemExit) a job not at needs-human or in the edit lane. Returns {"stuck": True, "added": [texts]}."""
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        _stuck_refusal(job, job_id, "stuck-escalate")
        if job["stage"] != "needs-human":
            raise SystemExit(f"stuck-escalate: job {job_id} is {job['stage']}, not needs-human; left alone")
        job.update(stuck=True, stuckFiled=True, updatedAt=now())
        title = job.get("stopTitle") or "UNTITLED"
        question = re.sub(r"[{}→]", " ", str(job.get("question") or job.get("reason") or ""))  # no backlog markers
        question = " ".join(question.split())[:STUCK_QUESTION_MAX].strip()
        evidence = ""
        for name in (f"unblock-{job.get('unblocks', 0)}.md", "stop.md"):  # job 2804: the stop's own evidence
            try:
                text = (Path(root) / "jobs" / job_id / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            evidence = " ".join(re.sub(r"[{}→]", " ", text[:STUCK_EVIDENCE_MAX]).split())
            if evidence:
                break
    key = f"stop {title} on job {job_id} parked as stuck"
    item = (f"Fix at its source: {key} ({question}); name the repo files it changes"
            f". Project: {Path(root).resolve().parent.name}" + (f". Evidence ({name}): {evidence}" if evidence else ""))
    target = add_target(root, "trevskills-scrum") or Path(root)
    return {"stuck": True, "added": cmd_backlog_add(target, [item], top=True, unless_open=key)}


def cmd_answer(root, job_id, key, note=None, auto=False, by=None):
    """Log Trevor's pick on the job's open question and return that option; the stage is left to the command it names.
    A non-blank note he typed with the pick goes on the same line; auto (the scrum picked it) adds "auto": true;
    by (who picked it for him, e.g. "auto-answer") adds "by": by."""
    with locked_board(root) as board:
        job = find(board, check_id(job_id))
        if job["stage"] != "needs-human" or not job.get("options"):
            raise SystemExit(f"job {job_id} has no open question")
        option = next((o for o in job["options"] if o["key"] == key), None)
        if option is None:
            raise SystemExit(f"no option {key!r}; the question offers {', '.join(o['key'] for o in job['options'])}")
        entry = {"date": now(), "job": job_id, "pick": option["label"]}
        check_item_length(note or "")
        if note := clean(note or "", ITEM_MAX):
            entry["note"] = note
        if auto:
            entry["auto"] = True
        if by:
            entry["by"] = by
        job.pop("stuck", None)  # job 2761: an answered stop leaves the Stuck column
        job.pop("stuckFiled", None)
        questions_log(root, entry)
    return option


FOLLOWUP_REASON = "prod check failed; fix filed on the backlog"


def cmd_followup(root, job_id, fix):
    """A `followup <id> "<fix>"` answer: add "<fix> (from <id>)" to the backlog, then set the job stage=done with
    FOLLOWUP_REASON. Each write takes its own lock; unless_open skips the item when it is still open, so a re-run after
    a failed done write adds no second copy. The PR merged before the Prod check, so merge_refusal passes."""
    fix = clean(fix or "", ITEM_MAX + 1)
    item = f"{fix} (from {check_id(job_id)})"
    if not fix:
        raise SystemExit("followup needs the fix text")
    if len(item) > ITEM_MAX:
        raise SystemExit(f"followup fix text is too long; the backlog item must fit {ITEM_MAX} characters")
    job = live(read_board(root), job_id)  # an unknown or aborted job files nothing
    cmd_backlog_add(root, [item], unless_open=item)
    if not job.get("pr") and merge_refusal(job) == NO_PR_REFUSAL:  # a weekly job before Build it: abort keeps its spec.md
        cmd_abort(root, job_id, False, reason="filed on the backlog")
        return
    cmd_set(root, job_id, ["stage=done", f"reason={FOLLOWUP_REASON}"])


def _rewrite_project_md(root, cmd, edit) -> bool:
    """The one project.md writer (job 1865): under an fcntl lock on <root>/.project.md.lock, call edit(text) with
    project.md decoded as UTF-8; a None result writes nothing and returns False. Otherwise the old bytes go to
    project.md.bak, the new text is written through a tmp file (removed when the write fails) and os.replace, and it
    returns True. Raises SystemExit `<cmd>: scrum/project.md is missing` when there is no file; never creates one."""
    path = Path(root) / "project.md"
    if not path.is_file():
        raise SystemExit(f"{cmd}: scrum/project.md is missing")
    with open(path.with_name(".project.md.lock"), "w") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        try:
            before = path.read_bytes()
        except FileNotFoundError:
            raise SystemExit(f"{cmd}: scrum/project.md is missing") from None
        out = edit(before.decode())
        if out is None:
            return False
        path.with_name("project.md.bak").write_bytes(before)
        tmp = path.with_name(f"project.md.{os.getpid()}.tmp")  # the flock makes one writer at a time
        try:
            tmp.write_bytes(out.encode())
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
    return True


# --- {confirm: <question> | <safe choice> | <other>} tags (job 3087): a fact only Trevor can confirm later. Work goes on with
# the safe (first) choice; confirm-scan raises one CONFIRM card per question, and confirm-answer fills every tagged place. ---
CONFIRM_RE = re.compile(r"\{confirm:\s*([^{};]*)\}")
CONFIRM_SCAN_RE = re.compile(r"(```.*?```|`[^`\n]*`)|\{confirm:\s*([^{};]*)\}", re.S)  # a code span quotes the syntax: no tag
CONFIRM_TYPED = "Type my own answer"  # the typed-answer option; its answers entry is None, so a note must come with it
CONFIRM_SAFE = "Keep the safe option"  # the safe option of a tag with no choices
CONFIRM_Q_WORDS = 30  # words of the tag's question the ask keeps; the rest of the 40-word cap is the tail it adds
CONFIRM_BATCH_MIN = 3  # job 3088: this many small questions (a safe choice named, a short question) share one card


def confirm_key(question):
    """The matching key of a tag's question: whitespace collapsed, lower-cased."""
    return " ".join(str(question or "").split()).lower()


def confirm_parts(body):
    """(question, choices) of a tag's body: split on "|", each part's whitespace collapsed, empty choices dropped."""
    parts = [" ".join(p.split()) for p in str(body or "").split("|")]
    return parts[0], [p for p in parts[1:] if p]


def confirm_tags(text):
    """The {confirm:} tag bodies in text, skipping any inside a backtick code span or fence (documentation quoting it)."""
    return [m[2] for m in CONFIRM_SCAN_RE.finditer(text) if m[2] is not None]


def confirm_features(root, board):
    """jobs/*/feature.md paths whose job is not done or aborted on board: a finished job's record is never a place."""
    shut = {j["id"] for j in board.get("jobs", []) if j.get("stage") in ("done", "aborted")}
    return [p for p in sorted((Path(root) / "jobs").glob("*/feature.md")) if p.parent.name not in shut]


def confirm_places(root):
    """Every place carrying a {confirm:} tag outside a code span, in this order: backlog.md item lines (where
    `backlog.md {#id}`, else `backlog.md line N`), each open job's feature.md (`jobs/<id>/feature.md`, confirm_features)
    and project.md. A place is {where, question, choices}; a tag with an empty question is skipped. An unreadable file
    adds nothing."""
    root, out = Path(root), []

    def add(where, text):
        for body in confirm_tags(text):
            question, choices = confirm_parts(body)
            if question:
                out.append({"where": where, "question": question, "choices": choices})
    lines, items = read_backlog(root)
    for item in items:
        add(f"backlog.md {{#{item['id']}}}" if item["id"] else f"backlog.md line {item['line'] + 1}", lines[item["line"]])
    for path in [*confirm_features(root, read_board(root)), root / "project.md"]:
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        add(path.relative_to(root).as_posix(), text)
    return out


def confirm_ask_question(question):
    """The CONFIRM card's question, at most 40 words: the tag's question and what happens until he answers, or its first
    CONFIRM_Q_WORDS words and where the rest is."""
    words = question.split()
    if len(words) > CONFIRM_Q_WORDS:
        return " ".join(words[:CONFIRM_Q_WORDS]) + "… (the full question is in the stop.md tab)"
    return f"{question} Until you answer, work goes on with the recommended option."


def confirm_open_card(board, key):
    """The open CONFIRM card that holds key: the card of that question, or a batch card listing it (job 3088)."""
    return next((j for j in board["jobs"] if (c := j.get("confirm")) and j.get("stage") not in ("done", "aborted")
                 and (c.get("key") == key or any(m["key"] == key for m in c.get("batch") or []))), None)


def confirm_small(group):
    """A question a batch card may carry: its tag names a safe choice and its question fits the card's ask."""
    return bool(group["choices"]) and len(group["question"].split()) <= CONFIRM_Q_WORDS


def confirm_batch_question(members):
    return f"{len(members)} small questions, each with its safe option in the stop.md tab. Until you answer, work goes on with the safe options."


def _confirm_batch_stop_md(members):
    return ("# Confirm: small questions\n\n`{confirm:}` tags ask these. Work goes on with each safe option (its first choice) "
            "until they are answered; Keep the safe option for all fills every tag below with it.\n\n"
            + "".join(f"## {m['question']}\n\n" + "".join(f"- {c}\n" for c in m["choices"])
                      + "\nPlaces:\n" + "".join(f"- {p}\n" for p in m["places"]) + "\n" for m in members))


def _confirm_write_stop(root, card):
    conf = card["confirm"]
    text = (_confirm_batch_stop_md(conf["batch"]) if conf.get("batch") is not None
            else _confirm_stop_md(conf["question"], conf["choices"], conf["places"]))
    (Path(root) / "jobs" / card["id"] / "stop.md").write_text(text)


def _confirm_new_card(root, board, key, g):
    """One CONFIRM card for the question group g ({question, choices, places}), made and parked in this board write."""
    job_id = add_job(root, board, short_title(f"Confirm: {g['question']}"), started_by="confirm")
    choices = g["choices"]
    labels = choices[:3] if choices else [CONFIRM_SAFE]
    answers = dict(zip("abc", choices[:3] if choices else [f"not confirmed: {g['question']}"]))
    if len(labels) < 3:
        answers["abc"[len(labels)]] = None
        labels = labels + [CONFIRM_TYPED]
    (Path(root) / "jobs" / job_id / "stop.md").write_text(_confirm_stop_md(g["question"], choices, g["places"]))
    card = find(board, job_id)
    card["files"] = job_files(Path(root) / "jobs" / job_id)  # the dashboard's stop.md tab
    card["confirm"] = {"key": key, "question": g["question"], "choices": choices, "places": g["places"], "answers": answers}
    parsed = [{"key": k, "label": label, "command": f"shell: board.py confirm-answer {job_id} {k}"}
              for k, label in zip("abc", labels)]
    why = "it is the safe choice the tag names first" if choices else "work already goes on this way"
    park(root, card, confirm_ask_question(g["question"]), parsed, "CONFIRM", recommend={"key": "a", "why": why})
    return job_id


def _confirm_batch_options(job_id, n):
    labels = {"a": f"Keep the safe option for all {n}", "b": "Ask each on its own card"}
    return [{"key": k, "label": label, "command": f"shell: board.py confirm-answer {job_id} {k}"} for k, label in labels.items()]


def _confirm_new_batch(root, board, groups):
    """Job 3088: one CONFIRM card for several small questions. `confirm.batch` lists each {key, question, choices, places}."""
    members = [{k: g[k] for k in ("question", "choices", "places")} | {"key": confirm_key(g["question"])} for g in groups]
    job_id = add_job(root, board, short_title(f"Confirm: {len(members)} small questions"), started_by="confirm")
    card = find(board, job_id)
    card["confirm"] = {"key": f"batch:{job_id}", "question": f"{len(members)} small questions", "choices": [],
                       "places": [p for m in members for p in m["places"]], "batch": members,
                       "answers": {"a": "the safe option of each question", "b": "each question on its own card"}}
    _confirm_write_stop(root, card)
    card["files"] = job_files(Path(root) / "jobs" / job_id)
    park(root, card, confirm_batch_question(members), _confirm_batch_options(job_id, len(members)), "CONFIRM",
         recommend={"key": "a", "why": "each tag names its safe choice first"})
    return job_id


def _confirm_stop_md(question, choices, places):
    return (f"# Confirm: {question}\n\nA `{{confirm:}}` tag asks this. Work goes on with the safe option (the first choice) "
            "until it is answered; the answer replaces the tag in every place below.\n\n## Question\n\n" + question
            + "\n\n## Choices\n\n" + ("".join(f"- {c}\n" for c in choices) or f"- {CONFIRM_SAFE} (none given)\n")
            + "\n## Places\n\n" + "".join(f"- {p}\n" for p in places))


def cmd_confirm_scan(root):
    """`confirm-scan`: one CONFIRM needs-human card per distinct tag question (confirm_key) in confirm_places. A question
    with an open card (board `confirm.key`, stage not done or aborted) gets no second card: places it does not list yet
    are added to its `confirm.places` and stop.md. A new card is a board job titled `Confirm: <question>`, made and
    parked (park, cmd_ask's field update) in one board write, so it never sits in a watched stage; its stop.md lists the
    question, every choice and every place. Its options are the tag's first 3 choices (the first, the safe one,
    recommended) plus CONFIRM_TYPED when there is room, or CONFIRM_SAFE and CONFIRM_TYPED for a tag with no choices.
    Each option runs `shell: board.py confirm-answer <id> <key>`; `confirm.answers` maps a key to the text the answer
    writes (None: his typed note). Job 3088: CONFIRM_BATCH_MIN or more new small questions (confirm_small: a safe choice
    named, a short question) share one batch card (`confirm.batch`), and an open batch card takes every later small one.
    Returns {"new": [ids], "updated": [ids]}."""
    groups = {}
    for place in confirm_places(root):
        g = groups.setdefault(confirm_key(place["question"]), {"question": place["question"], "choices": [], "places": []})
        g["choices"] = g["choices"] or place["choices"]
        if place["where"] not in g["places"]:
            g["places"].append(place["where"])
    new, updated = [], []
    with locked_board(root) as board:
        pending = {}
        for key, g in groups.items():
            card = confirm_open_card(board, key)
            if not card:
                pending[key] = g
                continue
            conf = card["confirm"]
            member = next((m for m in conf.get("batch") or [] if m["key"] == key), conf)
            if more := [p for p in g["places"] if p not in member["places"]]:
                member["places"] = member["places"] + more
                conf["places"] = conf["places"] + [p for p in more if p not in conf["places"]]
                _confirm_write_stop(root, card)
                updated.append(card["id"])
        small = {k: g for k, g in pending.items() if confirm_small(g)}
        batch = next((j for j in board["jobs"] if (j.get("confirm") or {}).get("batch") is not None
                      and j.get("stage") not in ("done", "aborted")), None)
        if batch and small:  # an open batch card takes every new small question
            conf = batch["confirm"]
            for k, g in small.items():
                conf["batch"].append({"key": k, "question": g["question"], "choices": g["choices"], "places": g["places"]})
                conf["places"] = conf["places"] + [p for p in g["places"] if p not in conf["places"]]
            conf["question"] = f"{len(conf['batch'])} small questions"
            _confirm_write_stop(root, batch)
            batch["title"] = short_title(f"Confirm: {conf['question']}")
            park(root, batch, confirm_batch_question(conf["batch"]), _confirm_batch_options(batch["id"], len(conf["batch"])),
                 "CONFIRM", recommend=batch.get("recommend"))
            updated.append(batch["id"])
            pending = {k: g for k, g in pending.items() if k not in small}
        elif len(small) >= CONFIRM_BATCH_MIN:
            new.append(_confirm_new_batch(root, board, list(small.values())))
            pending = {k: g for k, g in pending.items() if k not in small}
        for key, g in pending.items():
            new.append(_confirm_new_card(root, board, key, g))
    if new:
        play(sound("needs-human"))
    return {"new": new, "updated": updated}


def confirm_scan_quiet(root):
    """cmd_confirm_scan for a write path (a backlog add or edit, the dashboard's add Now): a failed scan is printed to
    stderr and never fails the write that carried the tag; the next scan raises the card."""
    try:
        return cmd_confirm_scan(root)
    except (Exception, SystemExit) as e:
        print(f"confirm-scan: {e}", file=sys.stderr, flush=True)
        return None


def _confirm_fill(text, key, answer):
    """text with every {confirm:} tag whose question matches key replaced by answer; other tags and code spans are kept."""
    return CONFIRM_SCAN_RE.sub(lambda m: answer if m[2] is not None and confirm_key(confirm_parts(m[2])[0]) == key
                               else m[0], text)


def cmd_confirm_answer(root, job_id, answer, literal=False):
    """`confirm-answer <id> <answer>`: fill the CONFIRM card's question in every place carrying it, then close the card.
    answer is the text to write, or an option key (a, b, c) of the card whose `confirm.answers` entry is not None;
    literal=True (the dashboard's typed note) always writes answer as typed, so a typed `a` is never option a.
    A backlog item's tag marker becomes part of its text (`<text> <answer>`, its other markers kept, its pre-written
    spec moved with it); a tag inside its text, a feature.md or project.md tag becomes `<answer>`. Every backlog item is
    length-checked before backlog.md is written and specs move only after it, so a refusal writes and moves nothing.
    Braces are dropped from the answer so it never forms a new marker. The card goes to stage done with reason `confirmed: <answer>`, and one
    questions.log line records the pick. A tag already removed by hand changes nothing and does not fail.
    Returns {"id", "answer", "places": [where filled]}."""
    root = Path(root)
    filled = []
    with locked_board(root) as board:
        job = find(board, check_id(job_id))
        conf = job.get("confirm")
        if not conf:
            raise SystemExit(f"job {job_id} is not a confirm card")
        if job["stage"] in ("done", "aborted"):
            raise SystemExit(f"job {job_id} is already {job['stage']}")
        if conf.get("batch") is not None:
            return _confirm_answer_batch(root, board, job, answer, literal)
        answers = conf.get("answers") or {}
        raw = answer if literal or answer not in answers else answers.get(answer)
        if raw is None:
            raise SystemExit("type the answer: that option takes your own words")
        check_item_length(raw)
        text = clean(str(raw).replace("{", "").replace("}", ""), ITEM_MAX)
        if not text:
            raise SystemExit("confirm-answer needs the answer text")
        filled = _confirm_fill_places(root, board, conf["key"], text)
        job.update(stage="done", reason=clean(f"confirmed: {text}"), updatedAt=now())
        questions_log(root, {"date": now(), "project": root.resolve().parent.name, "job": job["id"], "pick": text,
                             "stopTitle": "CONFIRM", "question": conf.get("question"), "places": filled})
    return {"id": job["id"], "answer": text, "places": filled}


def _confirm_answer_batch(root, board, job, answer, literal):
    """Job 3088: a batch card's option a fills every question's tags with its own safe (first) choice and closes the card;
    option b makes one card of its own for each question and closes the batch. Nothing else is an answer."""
    members = job["confirm"]["batch"]
    if literal or answer not in ("a", "b"):
        raise SystemExit("a batch card takes option a (keep the safe options) or b (ask each on its own card)")
    filled = []
    if answer == "b":
        for m in members:
            if not confirm_open_card({"jobs": [j for j in board["jobs"] if j is not job]}, m["key"]):
                _confirm_new_card(root, board, m["key"], m)
        text = f"asked as {len(members)} cards"
    else:
        for m in members:
            safe = clean(str(m["choices"][0]).replace("{", "").replace("}", ""), ITEM_MAX)
            check_item_length(safe)
            filled += [p for p in _confirm_fill_places(root, board, m["key"], safe) if p not in filled]
        text = f"the safe option of {len(members)} questions"
    job.update(stage="done", reason=clean(f"confirmed: {text}"), updatedAt=now())
    questions_log(root, {"date": now(), "project": root.resolve().parent.name, "job": job["id"], "pick": text,
                         "stopTitle": "CONFIRM", "question": job["confirm"]["question"], "places": filled})
    return {"id": job["id"], "answer": text, "places": filled}


def _confirm_fill_places(root, board, key, text):
    """Fill every place carrying the question key with text (backlog.md, open jobs' feature.md, project.md); the
    places filled. A refusal (an item too long) raises before backlog.md is written."""
    root, filled = Path(root), []
    lines, items = read_backlog(root)
    moves = []
    for item in items:
        had = item["text"]
        rest = [c for c in item["confirm"] if confirm_key(confirm_parts(c)[0]) != key]
        tagged = len(rest) < len(item["confirm"])
        inline = _confirm_fill(had, key, text)
        if not tagged and inline == had:
            continue
        new_text = f"{inline} {text}" if tagged else inline
        check_item_length(new_text)  # never cut the item's text to fit the answer, marker or inline tag alike
        item["text"], item["confirm"] = clean(new_text, ITEM_MAX), rest
        lines[item["line"]] = format_item(item)
        filled.append(f"backlog.md {{#{item['id']}}}" if item["id"] else f"backlog.md line {item['line'] + 1}")
        if not item["done"]:
            moves.append((had, item["text"]))
    if filled:
        write_backlog(root, lines)
    for had, new_text in moves:  # only once every item fit and backlog.md is written
        if spec_path(root, had).is_file() and not spec_path(root, new_text).exists():
            os.replace(spec_path(root, had), spec_path(root, new_text))  # the pre-written spec follows its item
    for path in confirm_features(root, board):
        try:
            before = path.read_text()
        except OSError:
            continue
        if (after := _confirm_fill(before, key, text)) != before:
            tmp = path.with_name(f"feature.md.{os.getpid()}.tmp")
            tmp.write_text(after)
            os.replace(tmp, path)
            filled.append(path.relative_to(root).as_posix())
    if (root / "project.md").is_file() and _rewrite_project_md(
            root, "confirm-answer", lambda t: None if (a := _confirm_fill(t, key, text)) == t else a):
        filled.append("project.md")
    return filled


def cmd_project_note(root, line) -> dict:
    """`project-note '<line>'` (job 1369): append a spec's `Project note:` line to the first `- Notes:` line of
    <root>/project.md, or add `- Notes: <line>` as a new last line when there is none. A line whose stripped text is
    already in the file writes nothing ({"added": false}); the write goes through _rewrite_project_md (lock,
    project.md.bak, tmp file, os.replace). Every other byte, line endings included, stays. Never creates project.md."""
    note = (line or "").strip()
    if not note or "\n" in note or "\r" in note:
        raise SystemExit("project-note: the line is empty or has a newline")

    def edit(text):
        if note in text:
            return None
        lines = re.findall(r"[^\n]*\n|[^\n]+", text)  # each keeps its own line ending
        hit = next((i for i, l in enumerate(lines) if l.startswith("- Notes:")), None)
        if hit is None:
            lines.append(("\n" if text and not text.endswith("\n") else "") + f"- Notes: {note}\n")
        else:
            body = lines[hit].rstrip("\r\n")
            lines[hit] = f"{body.rstrip()} {note}" + lines[hit][len(body):]
        return "".join(lines)

    return {"added": _rewrite_project_md(root, "project-note", edit)}


def cmd_project_line(root, line) -> dict:
    """`project-line '<Label>: <value>'` (job 1854): add `- <Label>: <value>` (an optional leading `- ` is accepted) as
    the last line of <root>/project.md, for a spec's `Project line:` form, through _rewrite_project_md. Writes nothing
    ({"added": false}) when project.md already has a line starting `- <Label>:`. Every other byte stays. Never
    creates project.md."""
    text_in = (line or "").strip().removeprefix("- ").strip()
    label = text_in.partition(":")[0].strip()
    if not text_in or not label or ":" not in text_in or "\n" in text_in or "\r" in text_in:
        raise SystemExit("project-line: the line needs `<Label>: <value>` on one line")

    def edit(text):
        if re.search(r"^- " + re.escape(label) + r":", text, re.M):
            return None
        return text + ("\n" if text and not text.endswith("\n") else "") + f"- {label}: {text_in.partition(':')[2].strip()}\n"

    return {"added": _rewrite_project_md(root, "project-line", edit)}


def log_note(root, job_id, action, text):
    """Append Trevor's typed rework or discuss text to questions.log as a `kind: note` line; blank text logs nothing.
    Takes the board's flock only, like serve.py `refused`: board.json is left as it was."""
    check_item_length(text or "")
    if not (note := clean(text or "", ITEM_MAX)):
        return
    with open(Path(root) / ".board.lock", "w") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        questions_log(root, {"date": now(), "project": Path(root).resolve().parent.name, "job": job_id, "kind": "note",
                             "action": action, "note": note})


# job 2389: a PASS ui/ux review that left a screen unrendered (billmeez jobs 789, 824, 880); review.md step 4 re-spawns it
UNRENDERED_RE = re.compile(r"\bnot\s+(?:\w+\s+)?(?:rendered|exercised|compared)\b|^\s*[-*]\s+Manual smoke:", re.I | re.M)


def _left_unrendered(path):
    """Whether a PASS ui/ux review file says `not rendered`/`not exercised`/`not compared` (one word allowed between) or has a
    `- Manual smoke:` bullet, with no `Rendered: n/a` line and no `Rendered: blocked` line that names the `/tmp`
    harness it tried (jobs 3026, 3033, 3034: `Rendered: blocked` with no harness tried passed). A `Rendered: blocked`
    line without `/tmp` counts as unrendered."""
    if first_word(path, ("PASS", "CHANGES")) != "PASS":
        return False
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if re.search(r"^Rendered:\s*n/a\b", text, re.M | re.I):
        return False
    if blocked := re.search(r"^Rendered:\s*blocked\b.*$", text, re.M | re.I):
        return "/tmp" not in blocked.group(0)
    return bool(UNRENDERED_RE.search(text))


# jobs 3202 and 3204: build.md said no render ran while the orchestrator skipped review-ui and review-ux
BUILD_NO_RENDER_RE = re.compile(r"\bno\s+(?:browser\s+walkthrough|render)\s+run\b|walkthrough[^\n]*\bNOT RUN\b|\bNOT RUN\b[^\n]*walkthrough", re.I)


def _skipped_unrendered(d, round_dir):
    """Whether the last round's review-ui.md and review-ux.md both read `Skipped by orchestrator:` and build.md says
    no render or browser walkthrough ran. A skip that says there is nothing to render (no UI files, a deletion diff, no
    markup, styling or copy change) never counts, and neither does a job whose spec.md lacks a `UI surface: yes` line (a
    fast lane job with no UI file gets `Skipped by orchestrator: fast lane.` too)."""
    spec = d / "spec.md"
    if not spec.is_file() or not re.search(r"^UI surface:\s*yes\b", spec.read_text(encoding="utf-8", errors="replace"), re.M | re.I):
        return False
    for r in ("ui", "ux"):
        f = round_dir / f"review-{r}.md"
        text = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
        if "Skipped by orchestrator:" not in text or any(k.splitlines()[1] in text for k in (UI_SKIP, DELETION_SKIP, NOMARKUP_SKIP)):
            return False
    b = d / "build.md"
    return b.is_file() and bool(BUILD_NO_RENDER_RE.search(b.read_text(encoding="utf-8", errors="replace")))


def _promoted_lane(folder) -> str | None:
    """The lane folder's promoted.md says the job ended on: standard on any line starting `Promoted to standard` (it can
    follow a fast promotion), else fast on a `Promoted to fast` line; None for a missing or unreadable file or neither."""
    try:
        lines = (folder / "promoted.md").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    return next((lane for lane in ("standard", "fast") if any(l.startswith(f"Promoted to {lane}") for l in lines)), None)


def cmd_sync(root, job_id):
    d = Path(root) / "jobs" / check_id(job_id)
    if not d.is_dir():
        raise SystemExit(f"no job folder {d}")
    round_dirs = sorted((p for p in d.iterdir() if p.is_dir() and re.fullmatch(r"round-\d+", p.name)),
                        key=lambda p: int(p.name[6:]))
    rounds = [{"check": first_word(p / "check.md", ("PASS", "FAIL")) or "pending",
               **{r: first_word(p / f"review-{r}.md", ("PASS", "CHANGES")) or "pending" for r in REVIEWERS}}
              for p in round_dirs]
    files = job_files(d)
    decision = first_word(d / "decision.md", ("APPROVE", "REWORK", "ESCALATE"))
    reworks = sum(first_word(p / "decision.md", ("APPROVE", "REWORK", "ESCALATE")) == "REWORK" for p in round_dirs)
    last = rounds[-1] if rounds else None
    last_n = int(round_dirs[-1].name[6:]) if round_dirs else 0
    reviews = {r: last[r] for r in REVIEWERS} if last else {r: "pending" for r in REVIEWERS}
    with locked_board(root) as board:
        job = live(board, job_id)
        job.update(rounds=rounds, files=files, diverged=diverged(d), reviews=reviews, round=max(job["round"], last_n), updatedAt=now())
        if not job.get("lane"):  # job 3135: a cloud PR body can miss its `Scrum lane:` line
            lane = _promoted_lane(d) or job_lane(root, job)
            if lane:
                job["lane"] = lane
    complete = bool(last) and "pending" not in reviews.values()
    # Optional e2e review: counts toward verdict and invalid when present, never reported missing.
    e2e = first_word(round_dirs[-1] / "review-e2e.md", ("PASS", "CHANGES")) if round_dirs else None
    counted = {**reviews, **({"e2e": e2e} if e2e else {})}
    invalid = [r for r, v in counted.items() if v == "INVALID"]
    unrendered = [r for r in REVIEWERS if r in ("ui", "ux") and round_dirs
                  and _left_unrendered(round_dirs[-1] / f"review-{r}.md")]
    if round_dirs and "ui" not in unrendered and _skipped_unrendered(d, round_dirs[-1]):
        unrendered.append("ui")
    verdict = None if not complete else "INVALID" if invalid else \
        ("UNRENDERED" if unrendered else "PASS") if all(v == "PASS" for v in counted.values()) else "CHANGES"
    missing = [f"review-{r}.md" for r, v in reviews.items() if v == "pending"]
    return {"round": last_n, "complete": complete, "verdict": verdict, "invalid": invalid, "missing": missing,
            "check": last["check"] if last else None, "decision": decision, "reworks": reworks, "e2e": e2e,
            "unrendered": unrendered}


# --- cloud-sync: lanes/cloud.md Sync's PR lookup and board updates, in plain Python (serve.py polls it) ---
CLOUD_PULLS = "repos/{owner}/{repo}/pulls?state=all&per_page=100&sort=created&direction=desc"  # gh fills in origin
CLOUD_MARK = "<!-- scrum needs-human -->"  # second line of the cloud session's needs-human comment
CLOUD_LABEL = "scrum:needs-human"
CLOUD_CLOSED = "requeue: cloud PR closed without merging"
CLOUD_CLOSED_GRACE_S = 300  # a closed, unmerged PR younger than this may be a merge in flight (messageManager job 384)
CLOUD_SELF_ABORT = ("requeue:", "obsolete:", "looks already fixed:")  # the cloud job aborted itself (Auto-abort)
CLOUD_MOVED = re.compile(r"moved to ([\w.-]+) backlog")  # New job 3b Wrong-project abort (job 1521); fullmatch only
CLOUD_LANE = re.compile(r"^(?:[-*] )?Scrum lane: (fast|standard|debug|simple|lilguy)[ \t]*$", re.M)  # the PR body's lane line, one optional bullet; legacy lilguy = simple (cmd_set stores it)
CLOUD_PENDING_HOURS = 24  # how long a moved job waits for its scrum-artifacts/<id> push; fixed, not a setting
# Job 1917: an API (Managed Agents) job pushes branches only; this Mac opens its PR from jobs/<id>/api-result.json.
API_READY = "API job ready to merge"  # a ready job's needs-human reason; the Cloud-home tail's API merge spawns approve
API_NO_RESULT = "API job left no readable result. Fix: read its session, then rework or abort the job."
API_OUTCOMES = ("ready", "needs-human", "abort")
API_LANES = ("fast", "standard", "debug")
GH_TITLE_MAX = 256  # GitHub refuses a longer PR title
GH_BODY_MAX = 65536  # GitHub refuses a longer PR body


class GhError(Exception):
    """A failed `gh api` call; the message is the reason."""


def gh_api(repo: Path, endpoint: str, *flags: str) -> list | dict:
    """`gh api <flags> <endpoint>` in repo, parsed. REST only: cloud sessions block GitHub GraphQL. Raises GhError."""
    try:
        r = subprocess.run(["gh", "api", *flags, endpoint], cwd=repo, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise GhError(f"gh api {endpoint} timed out") from None
    except OSError as e:  # FileNotFoundError names the missing executable
        raise GhError(str(e)) from None
    if r.returncode != 0:
        raise GhError(next((l.strip() for l in r.stderr.splitlines() if l.strip()), f"gh exited {r.returncode}"))
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError as e:
        raise GhError(f"gh api {endpoint} printed no JSON ({e})") from None


def cloud_worktree(repo: Path, job_id: str, ref: str | None = None) -> str | None:
    """`git fetch origin`, then `git worktree add <repo>/.claude/worktrees/scrum-<id> <ref>` (ref defaults to
    scrum/<id>; the PR's head ref can be the short scrum/<number>), as rework does. Returns the path, or None when the
    add failed. A failed or timed-out add that still left a clean worktree on the ref's commit counts as added."""
    repo = Path(repo).resolve()
    path = repo / ".claude" / "worktrees" / f"scrum-{check_id(job_id)}"  # an id starts with a digit, never "-"
    git = ["git", "-C", str(repo)]
    ref = ref or f"scrum/{job_id}"
    error = None
    try:
        subprocess.run(git + ["fetch", "origin"], capture_output=True, timeout=120)
        add = git + ["worktree", "add", str(path), ref]
        r = subprocess.run(add, capture_output=True, timeout=60)
        if r.returncode != 0:  # a stale worktree record or an old fetch: prune, fetch, add once more
            subprocess.run(git + ["worktree", "prune"], capture_output=True, timeout=60)
            subprocess.run(git + ["fetch", "origin"], capture_output=True, timeout=120)
            r = subprocess.run(add, capture_output=True, timeout=60)
        if r.returncode != 0:
            lines = r.stderr.decode(errors="replace").strip().splitlines()
            error = lines[0] if lines else f"git exited {r.returncode}"
    except (subprocess.TimeoutExpired, OSError) as e:
        error = type(e).__name__  # a loaded Mac: git can finish the add after the 60 s timeout (job 2537)
    if error is None:
        return str(path)
    if _worktree_on_ref(git, path, ref):
        log_process("Cloud jobs", "worktree reused", job=job_id)
        return str(path)
    log_process("Cloud jobs", "worktree failed", job=job_id, error=error)
    return None


def _worktree_on_ref(git: list[str], path: Path, ref: str) -> bool:
    """True when path is a git worktree whose HEAD is the commit of origin/<ref> (else <ref>) and whose tracked tree
    is clean; any git failure is False."""
    if not (path / ".git").exists():
        return False

    def out(*args: str) -> str | None:
        try:
            r = subprocess.run(args, capture_output=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            return None
        return r.stdout.decode(errors="replace").strip() if r.returncode == 0 else None

    head = out(*git[:2], str(path), "rev-parse", "HEAD")
    want = out(*git, "rev-parse", "--verify", "-q", f"origin/{ref}^{{commit}}") or out(*git, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
    status = out(*git[:2], str(path), "status", "--porcelain", "--untracked-files=no")
    return bool(head) and head == want and status == ""


def cloud_worktree_remove(repo: Path, path: str) -> None:
    """`git -C <repo> worktree remove <path>` for a worktree cloud_worktree just added; a failure is printed, not
    raised. path is cloud_worktree's absolute path, so it never starts with "-"."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "worktree", "remove", path], capture_output=True, timeout=60)
        err = r.returncode and (r.stderr.decode(errors="replace").strip() or f"git exited {r.returncode}")
    except (subprocess.TimeoutExpired, OSError) as e:
        err = str(e)
    if err:
        print(f"cloud-sync: worktree remove {path} failed: {err}", file=sys.stderr)


def remote_branch_pushed(repo: Path, branch: str) -> bool:
    """Whether origin has refs/heads/<branch>. An offline or failed ls-remote reads as no branch."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-remote", "--exit-code", "origin",
                            f"refs/heads/{branch}"], capture_output=True, timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0


def artifacts_pushed(repo: Path, job_id: str) -> bool:
    """Whether the cloud session pushed scrum-artifacts/<id> (Artifacts home then has work to do)."""
    return remote_branch_pushed(repo, f"scrum-artifacts/{check_id(job_id)}")


def branch_pushed(repo: Path, job_id: str) -> bool:
    """Whether an ended shop session pushed scrum/<id> (job 1414: its work, with no PR, comes home)."""
    return remote_branch_pushed(repo, f"scrum/{check_id(job_id)}")


def _login(item):
    """item's user.login (a REST PR or comment), or None."""
    user = item.get("user")
    return user.get("login") if isinstance(user, dict) else None


def _cloud_trusted(pr, job_id):
    """Whether pr is this job's: its head is this repo's own scrum/<id> (or scrum/<number>, or scrum/<number>-<one or
    more chars> for this job's own number: a session's own slug, job 1414) branch, and a leading `[scrum <tag>]` names
    the id or its number. An untagged title is matched by its head; a fork PR, another branch or another job's tag
    steers nothing."""
    head, base = pr.get("head"), pr.get("base")
    number = job_id.split("-", 1)[0]
    names = {job_id, number}
    ref = head.get("ref") if isinstance(head, dict) else None
    if not isinstance(base, dict) or not isinstance(ref, str) or not (
            ref in {f"scrum/{n}" for n in names} or re.fullmatch(rf"scrum/{re.escape(number)}-.+", ref)):
        return False
    tag = re.match(r"\[scrum ([^\]]*)\]", str(pr.get("title") or ""))
    if tag and tag[1] not in names:
        return False
    full = [r.get("full_name") if isinstance(r, dict) else None for r in (head.get("repo"), base.get("repo"))]
    return bool(full[0]) and full[0] == full[1]


def _cloud_arrivals(root, repo):
    """Re-check every job carrying artifactsPending: return those whose scrum-artifacts/<id> exists, keeping their mark
    until cloud_pending_clear runs once cloud-home spawns; drop the mark, unreturned, when the branch is missing and
    the mark is CLOUD_PENDING_HOURS old or unreadable."""
    pending = [j for j in read_board(root)["jobs"] if j.get("artifactsPending")]
    cutoff = datetime.now(timezone.utc) - timedelta(hours=CLOUD_PENDING_HOURS)
    arrived, drop = [], set()
    for job in pending:
        if artifacts_pushed(repo, job["id"]):
            arrived.append(job["id"])
            continue
        try:
            stale = datetime.fromisoformat(job["artifactsPending"]) < cutoff
        except (TypeError, ValueError):
            stale = True  # an unreadable mark would cost an ls-remote every poll forever
        if stale:
            drop.add(job["id"])
    if drop:
        with locked_board(root) as board:
            for job in board["jobs"]:
                if job["id"] in drop:
                    job.pop("artifactsPending", None)
    return arrived


def cloud_pending_mark(root: Path, job_id: str) -> None:
    """Set job_id's artifactsPending mark to now() under the board lock, so cloud-sync reports it once its
    scrum-artifacts/<id> branch arrives (serve.py cloud_tick, after a shop `moved to <folder> backlog` abort: job 1504).
    A missing job is a no-op."""
    with locked_board(root) as board:
        for job in board["jobs"]:
            if job["id"] == job_id:
                job["artifactsPending"] = now()  # internal, not in FIELDS, like pid


def cloud_pending_clear(root: Path, job_id: str) -> None:
    """Drop job_id's artifactsPending mark under the board lock (serve.py calls it once cloud-home spawned). A missing
    job or mark is a no-op."""
    with locked_board(root) as board:
        for job in board["jobs"]:
            if job["id"] == job_id:
                job.pop("artifactsPending", None)


def _cloud_home_plan(job_id, head, url=None, ref=None):
    """_cloud_plan's HOME tuple for an ended shop job (job 1414): its open PR (url, head, base ref), or, with url None,
    its pushed scrum/<id> branch head. reason is the spec stall's; pairs are the needs-human fallback's cmd_set pairs,
    used when its worktree cannot be added. No lane: the local New job's spec decides it."""
    left = f"PR {url} open" if url else f"branch {head} pushed with no PR"
    reason = f"{STALL}shop session ended leaving {left}; {f'its branch {head}' if url else 'it'} is home for the local pipeline"
    pairs = ["stage=needs-human", *([f"pr={url}"] if url else []), *([f"base=origin/{ref}"] if url and ref else []),
             f"reason=shop session ended leaving {left}, but its worktree could not be added here. "
             f"Fix: free .claude/worktrees/scrum-{job_id}, then rework or abort the job."]
    return "HOME", pairs, reason, True, None, head


def _cloud_plan(repo, job_id, prs, ended=False):
    """(state, pairs, reason, needs a worktree, abort, head ref) for this job's newest PR (_cloud_trusted), or None while it still
    runs. abort is None, or (requeue, PR number to close or None). Makes the one comments call a needs-human PR needs;
    raises GhError. ended (its shop session ended, job 1414): an open PR without the scrum:needs-human label is HOME
    (_cloud_home_plan) instead of None."""
    pr = next((p for p in prs if isinstance(p, dict) and _cloud_trusted(p, job_id)), None)
    if not pr:
        return None
    url, head = pr.get("html_url") or "", pr["head"]["ref"]  # _cloud_trusted checked head is a dict with a ref
    lane = [f"lane={m[1]}"] if (m := CLOUD_LANE.search(str(pr.get("body") or ""))) else []  # first line wins
    if pr.get("merged_at"):
        return "MERGED", ["stage=done", f"pr={url}", "reason="] + lane, None, False, None, head
    if pr.get("state") == "closed":
        closed = free_reset_epoch(pr.get("closed_at"))  # no or unparsable closed_at: closed long ago
        if closed is not None and time.time() - closed < CLOUD_CLOSED_GRACE_S:
            return None  # merged_at may not be set yet: the next poll reads it again
        return "CLOSED", [f"pr={url}"] + lane, CLOUD_CLOSED, False, (True, None), head
    if CLOUD_LABEL not in [l.get("name") for l in pr.get("labels") or [] if isinstance(l, dict)]:
        return _cloud_home_plan(job_id, head, url, (pr.get("base") or {}).get("ref")) if ended else None
    number = pr.get("number")
    if not isinstance(number, int):
        raise GhError(f"PR {url} has no number")
    comments = gh_api(repo, f"repos/{{owner}}/{{repo}}/issues/{number}/comments?per_page=100")
    if not isinstance(comments, list):
        raise GhError(f"gh api comments for PR {url} did not return a list")
    author = _login(pr)  # only the PR author (the cloud session's account) may steer the job
    bodies = [str(c.get("body") or "") for c in comments
              if isinstance(c, dict) and author and _login(c) == author and CLOUD_MARK in str(c.get("body") or "")]
    reason = clean(bodies[-1].split("\n")[0], 300) if bodies else ""
    reason = reason or f"cloud job needs a human; no reason comment on {url}. Fix: read the PR."
    prefix = next((p for p in CLOUD_SELF_ABORT if reason.lower().startswith(p)), None)
    if prefix:  # a capitalised `Obsolete:` counts; its prefix is lower-cased as serve.py shop_closed does
        reason = prefix + reason[len(prefix):]
    if prefix or CLOUD_MOVED.fullmatch(reason):
        return "ABORTED", [f"pr={url}"] + lane, reason, False, (reason.startswith("requeue:"), number), head
    pairs = ["stage=needs-human", f"pr={url}"]
    ref = (pr.get("base") or {}).get("ref")
    if ref:
        pairs.append(f"base=origin/{ref}")
    return "NEEDS-HUMAN", pairs + lane + [f"reason={reason}"], reason, True, None, head


def _cloud_abort(root, job_id, url, requeue, reason, lane=None):
    """Record pr= (and lane= when given) and abort a job still in stage cloud, atomically. With requeue, a BigBoy child
    is aborted without a requeue (Auto-abort rule); a Run-all child is requeued, as cmd_abort's cascade does."""
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        if job["stage"] != "cloud":
            raise SystemExit(f"job {job_id} is {job['stage']}, not cloud; left alone")
        job["pr"] = url
        if lane:
            job["lane"] = lane
        abort_job(root, job, requeue and (not job.get("parent") or runall_child(board, job)), reason)


def _cloud_retry(root, job_id) -> bool:
    """Job 2135: put a stage-cloud shop job whose session ended on a usage limit or a subscription refusal (no PR, no
    branch) back in this Mac's pool once, in one locked_board that re-reads it (not in stage cloud: SystemExit, left alone). It loses its shop,
    worker and account, gets the internal shopRetry mark and runs_on main (never re-sent to the shop clone holding its
    scrum/<id>); a child goes to stage waiting (claimed-at.txt removed), a parentless job to stage spec as a queued
    `start` launch (as queue_start writes it). False, with nothing changed, when it already carries shopRetry or is a
    child of a parent that is not Run-all (a BigBoy child): serve.py cloud_tick then aborts it with SHOP_ENDED."""
    with locked_board(root) as b:
        job = live(b, check_id(job_id))
        if job["stage"] != "cloud":
            raise SystemExit(f"job {job_id} is {job['stage']}, not cloud; left alone")
        if job.get("shopRetry") or (job.get("parent") and not runall_child(b, job)):
            return False
        for key in ("shop", "worker", "account"):
            job.pop(key, None)
        job.update(shopRetry=now(), runs_on="main", reason=None, updatedAt=now())  # shopRetry: internal, like pid
        if job.get("parent"):
            job["stage"] = "waiting"
            (Path(root) / "jobs" / job_id / "claimed-at.txt").unlink(missing_ok=True)
        else:
            job.update(stage="spec", play_queued=now(),
                       queued_launch={"action": "start", "prompt": f"/trevskills-scrum start {job_id}", "stage": "spec"})
        return True


def _cloud_home(root: Path, job_id: str, url: str | None, base: str | None, worktree: str, head: str,
                reason: str) -> None:
    """Bring an ended shop job's work home (job 1414) in one locked_board: still in stage cloud (else SystemExit, the
    job left as it was), it becomes a spec stall on worktree and branch head, with pr and base when given, and loses its
    shop pid. No lane is written. serve.py auto_resume's spec-stall rule then resumes it."""
    with locked_board(root) as board:
        job = live(board, check_id(job_id))
        if job["stage"] != "cloud":
            raise SystemExit(f"job {job_id} is {job['stage']}, not cloud; left alone")
        job.update(stage="spec", stalled=True, reason=reason, worktree=worktree, branch=head, updatedAt=now())
        if url:
            job["pr"] = url
        if base:
            job["base"] = base
        job.pop("shop", None)


def _api_file(repo: Path, job_id: str, name: str) -> str | None:
    """scrum/jobs/<id>/<name> from origin's scrum-artifacts/<id>, fetched into refs/scrum-home/<id> as the Cloud-home
    tail's Artifacts home does and read only when that commit's subject is exactly `[scrum <id>] artifacts`. None when
    the fetch, the subject check or the read fails. The ref is dropped after, whatever happened."""
    job_id = check_id(job_id)  # an id starts with a digit, so no argument below starts with "-"
    git, ref = ["git", "-C", str(repo)], f"refs/scrum-home/{job_id}"
    try:
        if subprocess.run([*git, "fetch", "origin", f"+refs/heads/scrum-artifacts/{job_id}:{ref}"],
                          capture_output=True, timeout=120).returncode:
            return None
        subject = subprocess.run([*git, "log", "-1", "--format=%s", ref, "--"], capture_output=True, text=True,
                                 timeout=30)
        if subject.returncode or subject.stdout.rstrip("\n") != f"[scrum {job_id}] artifacts":
            return None
        r = subprocess.run([*git, "show", f"{ref}:scrum/jobs/{job_id}/{name}"], capture_output=True, timeout=30)
        return r.stdout.decode("utf-8", errors="replace") if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, OSError):
        return None
    finally:
        try:
            subprocess.run([*git, "update-ref", "-d", ref], capture_output=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            pass


def api_result(repo: Path, job_id: str) -> dict:
    """The API job's jobs/<id>/api-result.json from its scrum-artifacts/<id> branch (_api_file): {"outcome", "lane",
    "title", "reason"}, title and reason through clean (the title cut to fit GitHub's limit beside its `[scrum <id>] `
    tag, the reason to 300 like _cloud_plan's), or {"outcome": "needs-human", "reason": API_NO_RESULT} for a missing
    file, bad JSON, or an outcome or lane not in API_OUTCOMES or API_LANES."""
    text = _api_file(repo, job_id, "api-result.json")
    try:
        data = json.loads(text) if text is not None else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("outcome") not in API_OUTCOMES or data.get("lane") not in API_LANES:
        return {"outcome": "needs-human", "reason": API_NO_RESULT}
    return {"outcome": data["outcome"], "lane": data["lane"],
            "title": clean(data.get("title") or "", GH_TITLE_MAX - len(f"[scrum {job_id}] ")),
            "reason": clean(data.get("reason") or "", 300)}


@contextmanager
def _api_pr_lock(root: Path, job_id: str):
    """jobs/<id>/.api-pr.lock: the PR list read, the live stage re-check and the PR create, comment and label for one API
    job run inside it, so two syncs at once never open two PRs."""
    folder = Path(root) / "jobs" / check_id(job_id)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".api-pr.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _pulls(repo: Path) -> list:
    """The CLOUD_PULLS list. Raises GhError."""
    prs = gh_api(repo, CLOUD_PULLS)
    if not isinstance(prs, list):
        raise GhError(f"gh api {CLOUD_PULLS} did not return a list")
    return prs


def _labelled(pr: dict) -> bool:
    return CLOUD_LABEL in [l.get("name") for l in pr.get("labels") or [] if isinstance(l, dict)]


def api_open_pr(repo: Path, job_id: str, result: dict, pr: dict | None) -> None:
    """Open (pr None) or finish (pr, its open trusted PR without the label) an API job's PR, as the cloud session's
    Needs-human step does: `[scrum <id>] <title>` from scrum/<id> into the repo's default branch, its body the
    `Scrum lane: <lane>` line (none without a valid lane) then the artifacts branch's pr-body.md; then the comment
    whose first line is the reason (API_READY for ready, API_NO_RESULT for none) and second line CLOUD_MARK, and last
    the scrum:needs-human label, so a PR without it is one this Mac has yet to finish. A refused create counts as
    created when a fresh list holds this job's open trusted PR (GitHub refuses a second PR for one head). Call it under
    _api_pr_lock. Raises GhError."""
    job_id = check_id(job_id)
    if pr is None:
        meta = gh_api(repo, "repos/{owner}/{repo}")
        base = meta.get("default_branch") if isinstance(meta, dict) else None
        if not isinstance(base, str) or not base:
            raise GhError("gh api repos/{owner}/{repo} named no default branch")
        lane = result.get("lane")
        parts = [f"Scrum lane: {lane}"] if lane in API_LANES else []
        if text := _api_file(repo, job_id, "pr-body.md"):
            parts.append(text)
        body = "\n\n".join(parts)
        if len(body) > GH_BODY_MAX:  # cut with a note, never silently: the whole file comes home with the job folder
            note = f"\n\n(cut at GitHub's {GH_BODY_MAX}-character limit; the whole body is jobs/{job_id}/pr-body.md)"
            body = body[:GH_BODY_MAX - len(note)] + note
        title = f"[scrum {job_id}] {result.get('title') or job_id}"
        try:
            pr = gh_api(repo, "repos/{owner}/{repo}/pulls", "-X", "POST", "-f", f"title={title}",
                        "-f", f"head=scrum/{job_id}", "-f", f"base={base}", "-f", f"body={body}")
        except GhError:
            pr = next((p for p in _pulls(repo) if isinstance(p, dict) and _cloud_trusted(p, job_id)), None)
            if not pr or pr.get("state") != "open" or pr.get("merged_at"):
                raise
    number = pr.get("number") if isinstance(pr, dict) else None
    if not isinstance(number, int):
        raise GhError(f"the PR for {job_id} has no number")
    if _labelled(pr):
        return
    reason = API_READY if result.get("outcome") == "ready" else result.get("reason") or API_NO_RESULT
    gh_api(repo, f"repos/{{owner}}/{{repo}}/issues/{number}/comments", "-X", "POST", "-f", f"body={reason}\n{CLOUD_MARK}")
    gh_api(repo, f"repos/{{owner}}/{{repo}}/issues/{number}/labels", "-X", "POST", "-f", f"labels[]={CLOUD_LABEL}")


def _api_prs(root: Path, repo: Path, jobs: list, prs: list) -> bool:
    """cmd_cloud_sync's PR step for API jobs (runner api, no shop key, stage cloud in jobs): one whose newest trusted PR
    is missing while its scrum-artifacts/<id> branch is pushed, or is open without the label, gets api_open_pr under
    _api_pr_lock, after a fresh PR list and a live board re-check made there. A gh failure (or a job that left stage
    cloud) is printed and leaves that job as it was for the next sync. Returns whether a PR changed, so the caller
    re-reads the list."""
    acted = False
    for job in jobs:
        job_id = job["id"]
        pr = next((p for p in prs if isinstance(p, dict) and _cloud_trusted(p, job_id)), None)
        if pr and (pr.get("merged_at") or pr.get("state") != "open" or _labelled(pr)):
            continue  # _cloud_plan's to move
        if not pr and not artifacts_pushed(repo, job_id):
            continue  # still running
        try:
            with _api_pr_lock(root, job_id):
                if live(read_board(root), job_id)["stage"] != "cloud":
                    continue
                pr = next((p for p in _pulls(repo) if isinstance(p, dict) and _cloud_trusted(p, job_id)), None)
                if not (pr and (pr.get("merged_at") or pr.get("state") != "open" or _labelled(pr))):
                    result = api_result(repo, job_id)
                    if not result.get("title"):
                        result = {**result, "title": clean(job.get("title") or "", GH_TITLE_MAX - len(f"[scrum {job_id}] "))}
                    api_open_pr(repo, job_id, result, pr)
                acted = True  # opened here, or by a sync that held the lock first
        except (GhError, SystemExit) as e:
            print(f"cloud-sync: {job_id}: API PR not opened: {e}", file=sys.stderr)
    return acted


def _for_trevor(root, job_id):
    """The `## For Trevor` lines (label=command) of the job's newest unblock-N.md, else stop.md, that ASK_COMMAND_RE
    accepts for this job; [] when no such file or line is on this board."""
    folder = Path(root) / "jobs" / job_id
    files = sorted(folder.glob("unblock-*.md"), key=lambda f: int(re.sub(r"\D", "", f.stem) or 0), reverse=True)
    for f in [*files, folder / "stop.md"]:
        try:
            text = f.read_text()
        except OSError:
            continue
        m = re.search(r"^## For Trevor\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        lines = [ln.strip().lstrip("-* ").strip() for ln in (m.group(1).splitlines() if m else [])]
        ok = [ln for ln in lines if "=" in ln and ASK_COMMAND_RE.fullmatch(ln.partition("=")[2].strip())]
        if ok:
            return ok[:3]
    return []


def cmd_home_options(root, job_id):
    """A homed needs-human job always has options (castatsea 023, 028: an API job came home with options [] so the card
    had no button and serve.py's auto Try again never fired). With none, park it with the session's own `## For Trevor`
    lines (_for_trevor), else Try again (resume) / Remove (abort). A job still on the fallback (homeFallback) is upgraded
    once those lines have come home. Returns whether options were written."""
    job_id = check_id(job_id)
    own = _for_trevor(root, job_id)
    with locked_board(root) as board:
        job = live(board, job_id)
        if job["stage"] != "needs-human" or (job.get("options") and not (own and job.get("homeFallback"))):
            return False
        if own:
            opts = [{"key": k, "label": ln.partition("=")[0].strip(), "command": ln.partition("=")[2].strip()} for k, ln in zip("abc", own)]
            job.pop("homeFallback", None)
        else:
            opts = [{"key": "a", "label": "Try again", "command": f"resume {job_id}"},
                    {"key": "b", "label": "Remove this job", "command": f"abort {job_id} --cascade"}]
            job["homeFallback"] = 1
        keep = job.get("stopTitle") if job.get("stopTitle") in STOP_TITLES else "REVIEW_ESCALATED"
        job.update(question=job.get("question") or job.get("reason") or "", options=opts, stopTitle=keep,
                   recommend={"key": "a", "why": "the first choice is the one the session itself advised" if own else "running it again is the cheapest fix"})
        return True


def _guard_options(root, job_id, reason):
    """A Merge guard ask (is_guard_ask) that reached needs-human through cloud sync carries only its reason line, so
    the card had no button and serve.py's guard auto retry (needs a resume option) never fired: give it its options."""
    if not is_guard_ask(reason):
        return
    head = reason.startswith("Uncommitted change in")
    title = "UNCOMMITTED_CHANGES" if head else "MERGE_BLOCKED" if reason.startswith("Unpushed") else "WRONG_BRANCH"
    with locked_board(root) as board:
        job = live(board, job_id)
        if job["stage"] != "needs-human" or job.get("options"):
            return
        job.update(question=reason, options=[{"key": "a", "label": "Keep my changes and carry on" if head else "Carry on", "command": f"resume {job_id}"},
                            {"key": "b", "label": "Remove this job", "command": f"abort {job_id} --cascade"}],
                   stopTitle=title, recommend={"key": "a", "why": "the main copy is fixed by hand, then the merge goes on"})


def cmd_cloud_sync(root: Path, ended=()) -> dict:
    """Move every stage-`cloud` job whose PR finished: MERGED -> done, CLOSED -> aborted and requeued, open with the
    scrum:needs-human label -> needs-human with the comment's reason and a local worktree, or, for a requeue:,
    obsolete: or looks already fixed: reason or exactly `moved to <folder> backlog` (CLOUD_MOVED, no requeue), aborted
    with the PR closed. ended (serve.py cloud_tick: ids whose shop
    session ended, job 1414) brings that job's work home (HOME): its open unlabelled PR, or with no trusted PR at all its
    pushed scrum/<id> branch (branch_pushed), gets a local worktree (cloud_worktree on the PR head, or scrum/<id>) and the
    job becomes a spec stall on it (_cloud_home), the PR left open; when the worktree add fails it goes to needs-human
    instead; a job with neither is left in cloud for cloud_tick's abort. Without ended an open unlabelled PR's job stays
    in cloud. Every gh and branch read runs before any write, so a gh failure changes nothing. A job that left stage
    cloud meanwhile is skipped, and a worktree added for it removed. A moved job with no artifacts branch yet gets the
    internal artifactsPending mark (a HOME plan's move never does, nor reads that branch); every run re-checks marked
    jobs and lists those whose branch arrived. An API job (runner api, job 1917) pushes branches only: before the plans,
    _api_prs opens its PR from its api-result.json and labels it, and the plans then move it by the same rules.
    Returns {"moved": [{"id","state","pr","reason","worktree","artifacts"}], "arrived": [ids], "error"}."""
    root = Path(root)
    repo = root.parent
    jobs = [j for j in read_board(root)["jobs"] if j.get("stage") == "cloud"]
    cloud = [j["id"] for j in jobs]
    arrived = _cloud_arrivals(root, repo)
    if not cloud:
        return {"moved": [], "arrived": arrived, "error": None}
    ended = set(ended)
    try:
        prs = _pulls(repo)
        if _api_prs(root, repo, [j for j in jobs if j.get("runner") == "api" and not j.get("shop")], prs):
            prs = _pulls(repo)
        plans = [(job_id, plan) for job_id in cloud if (plan := _cloud_plan(repo, job_id, prs, job_id in ended))]
    except GhError as e:
        return {"moved": [], "arrived": arrived, "error": str(e) or type(e).__name__}
    planned = {job_id for job_id, _ in plans}
    plans += [(job_id, _cloud_home_plan(job_id, f"scrum/{job_id}")) for job_id in cloud
              if job_id in ended and job_id not in planned
              and not any(isinstance(p, dict) and _cloud_trusted(p, job_id) for p in prs) and branch_pushed(repo, job_id)]
    moved, homed = [], set()
    for job_id, (state, pairs, reason, wants_worktree, abort, head) in plans:
        worktree, url = None, next((p[3:] for p in pairs if p.startswith("pr=")), None)
        try:
            if live(read_board(root), job_id)["stage"] != "cloud":
                continue  # moved meanwhile: add no worktree for it
            if state == "HOME":
                homed.add(job_id)
                worktree = cloud_worktree(repo, job_id, head) if url else cloud_worktree(repo, job_id)
                if worktree:
                    _cloud_home(root, job_id, url, next((p[5:] for p in pairs if p.startswith("base=")), None),
                                worktree, head, reason)
                else:  # with no worktree, New job step 4 would branch afresh from BASE and lose the shop commits
                    state, reason = "NEEDS-HUMAN", pairs[-1][len("reason="):]
                    cmd_set(root, job_id, pairs, expect="cloud", internal=True)
            elif abort:
                lane = next((p[5:] for p in pairs if p.startswith("lane=")), None)
                if reason.startswith("obsolete: needs Trevor") and "features to" not in reason.lower():  # newjob 3b's manual-add, lost on the cloud's own board
                    try:
                        cmd_manual_add(root, [f"{reason[len('obsolete: '):]} (from {job_id})"])
                    except (OSError, SystemExit) as e:  # never blocks the abort
                        print(f"cloud-sync: {job_id}: manual-add failed: {e}", file=sys.stderr)
                if reason.startswith("obsolete:") and "features to" not in reason.lower():  # newjob 3b's Closed unwatched check, for Trevor's own words; a feature filed in another backlog needs none
                    try:
                        first = (Path(root) / "jobs" / job_id / "feature.md").read_text().splitlines()[:1]
                    except OSError:  # no readable feature.md adds nothing
                        first = []
                    if first and not re.search(r" \(from [^)]*\)\s*$", first[0]):
                        try:
                            cmd_manual_add(root, [f"Closed unwatched, check: {reason[len('obsolete:'):].strip()} (from {job_id})"])
                        except (OSError, SystemExit) as e:  # never blocks the abort
                            print(f"cloud-sync: {job_id}: manual-add failed: {e}", file=sys.stderr)
                _cloud_abort(root, job_id, url, abort[0], reason, lane)
            else:
                lane = next((p[5:] for p in pairs if p.startswith("lane=")), None)
                fit = fit_file(Path(root) / "jobs" / job_id)
                if state == "MERGED" and lane in ("fast", "standard") and fit.parent.is_dir() and not fit.exists():
                    verdict = _simple_verdict(root, job_id)  # read before cmd_set records the lane: a recorded lane makes it "already on"
                    _write_json(fit, {**verdict, "at": "home"})  # job 2168: a shop job's artifacts never came home, so no fit file
                    if verdict["fit"]:
                        log_process("Cloud jobs", "lane over fit", job=job_id, lane=lane)
                worktree = cloud_worktree(repo, job_id, head) if wants_worktree else None
                cmd_set(root, job_id, pairs + ([f"worktree={worktree}"] if worktree else []), expect="cloud",
                        internal=True)
                if wants_worktree:  # branch is not in FIELDS, so cmd_set cannot write it
                    with locked_board(root) as board:
                        job = live(board, job_id)
                        if job["branch"] != head:
                            job["branch"] = head
                if state == "NEEDS-HUMAN":
                    _guard_options(root, job_id, reason)
                    cmd_home_options(root, job_id)
        except SystemExit as e:  # aborted or moved meanwhile, or the done guard refused: it stays where it is
            print(f"cloud-sync: {job_id}: {e}", file=sys.stderr)
            if worktree:  # added for a move that did not happen: leave no orphan behind
                cloud_worktree_remove(repo, worktree)
            continue
        if abort and abort[1]:
            try:  # best effort: the job is already aborted, so a later poll skips it either way
                gh_api(repo, f"repos/{{owner}}/{{repo}}/pulls/{abort[1]}", "-X", "PATCH", "-f", "state=closed")
            except GhError as e:
                print(f"cloud-sync: {job_id}: PR close failed: {e}", file=sys.stderr)
        moved.append({"id": job_id, "state": state, "pr": url, "reason": reason, "worktree": worktree,
                      "artifacts": job_id not in homed and artifacts_pushed(repo, job_id)})
    pending = {m["id"] for m in moved if not m["artifacts"] and m["id"] not in homed}  # HOME: rebuilt locally
    if pending:  # the session pushes scrum-artifacts/<id> last, so a poll can land between its label and that push
        with locked_board(root) as board:
            for job in board["jobs"]:
                if job["id"] in pending:
                    job["artifactsPending"] = now()  # internal, not in FIELDS, like pid
    return {"moved": moved, "arrived": arrived, "error": None}


# --- `waiting`: Claude Code hooks in the orchestrator's terminal mark the job paused on Trevor, and clear it ---
def caller_tty():
    """The calling terminal's tty: the first ancestor (at most 10 up) with a ttysN, since Claude Code may start hooks
    under a detached parent whose tty is ??. The same tty "Record your terminal" stores. "??" when none has one."""
    pid = os.getppid()
    for _ in range(10):
        out = subprocess.run(["ps", "-o", "ppid=,tty=", "-p", str(pid)], capture_output=True, text=True,
                             timeout=2).stdout.split()
        if len(out) != 2:
            break
        if SHAPES["tty"].fullmatch(out[1]):
            return out[1]
        if not out[0].isdigit() or int(out[0]) <= 1:
            break
        pid = int(out[0])
    return "??"


def caller_claude_pid():
    """The pid of the nearest claude ancestor (at most 10 up), so `set tty=` and the hook know which session they are.
    None when no ancestor is claude or ps fails; never raises."""
    pid = os.getppid()
    try:
        for _ in range(10):
            out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True,
                                 timeout=2).stdout.strip().split(None, 1)
            if len(out) != 2:
                return None
            if _is_claude(out[1]):
                return pid
            if not out[0].isdigit() or int(out[0]) <= 1:
                return None
            pid = int(out[0])
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def ancestor_pids() -> set:
    """Every ancestor of this process, from one ps scan (empty when ps fails): a chat's own `zsh -c` line holds the job id."""
    try: rows = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError): return set()
    parent, found, pid = dict(zip(rows[::2], rows[1::2])), [], str(os.getppid())
    while pid.isdigit() and int(pid) > 1 and int(pid) not in found:
        found.append(int(pid))
        pid = parent.get(pid, "")
    return set(found)


def caller_headless() -> bool:
    """True when the nearest claude ancestor runs with `-p`/`--print` (unattended), and also when none is found or ps
    fails (fail closed: an unattended session can't approve a `.claude/` edit)."""
    pid = caller_claude_pid()
    if pid is None:
        return True
    try:
        toks = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=2).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return True
    return not toks or "-p" in toks or "--print" in toks


def headless_caller_pid():
    """The nearest claude ancestor's pid when its argv holds `-p`/`--print` (a headless lane session), else None: an
    interactive chat, no claude ancestor, or a failed ps (job 1994: cmd_set's cool-down park never stops a session on a
    guess, unlike caller_headless, which fails closed)."""
    pid = caller_claude_pid()
    if pid is None:
        return None
    try:
        toks = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=2).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    return pid if "-p" in toks or "--print" in toks else None


def cmd_claude_paths(root, job_id: str) -> dict:
    """{"paths", "headless"}: spec.md's terminal_paths, [] for a missing spec; headless from caller_headless
    (lanes/newjob.md step 3c)."""
    try:
        text = (Path(root) / "jobs" / check_id(job_id) / "spec.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {"paths": terminal_paths(root, text), "headless": caller_headless()}


def terminal_paths(root, spec: str) -> list[str]:
    """The `## Likely files` paths only a Terminal window can edit, in file order. A spec with no such section (the fast
    lane's `cp feature.md spec.md`) gives the home ~/.claude files its text names instead."""
    repo = Path(root).resolve().parent
    if md_section(spec, "Likely files") is None:
        return [p for p in dict.fromkeys(HOME_CLAUDE_RE.findall(spec)) if is_outside_claude_path(p, repo)]
    return [p for p in likely_backticked(spec) if is_claude_path(p) or is_outside_claude_path(p, repo)]


def likely_backticked(spec: str) -> list[str]:
    """spec.md's `## Likely files` backticked paths, deduplicated in file order."""
    return list(dict.fromkeys(re.findall(r"`([^`\s]+)`", md_section(spec, "Likely files") or "")))


# A headless acceptEdits session edits these like any file (tested 2026-12-05, Claude Code 2.1.337); .claude/hooks/ is
# refused as sensitive, and settings*.json and the rest stay batched for a Terminal window. Trevor 2026-12-05: "I would
# like for you to haver permisson to edit this as long as it is for improving our claude strucre, for bettering our apps
# and our scrum production".
HEADLESS_CLAUDE_DIRS = (".claude/worktrees/", ".claude/skills/", ".claude/rules/", ".claude/agents/", ".claude/commands/")


def is_claude_path(path: str) -> bool:
    return path.startswith(".claude/") and not path.startswith(HEADLESS_CLAUDE_DIRS)


TERMINAL_BATCH_TITLE = "Terminal batch: project .claude edits"
# The old lanes/newjob.md 3c park reason; cmd_claude_migrate moves such jobs into the batch once.
LEGACY_CLAUDE_PARK = "blocked: this job changes files in the project .claude folder"
# Never starts with a RESUMABLE prefix: a parked batch is run in a Terminal window, never resumed headless.
TERMINAL_BATCH_QUESTION = ("project .claude edits: Claude Code refuses hooks and settings files in a session that runs on its own; "
                           "approve each in a Terminal window.")
TERMINAL_BATCH_INTRO = ("Lane: simple\nComplex: no\n\n# Terminal batch: project .claude edits\n\n"
                        "Headless jobs moved these project `.claude/` edits here, because Claude Code refuses hooks and settings files in a "
                        "session that runs on its own. Make every edit below in this repo as one change.\n")
# Opens each batch section that names an is_outside_claude_path file, so a batch already open gets it too.
OUTSIDE_CLAUDE_NOTE = ("A `~/.claude/` path is outside this repo: edit that file in place, never in the worktree. When the repo "
                       "itself then has no change to merge, run `board.py abort <this job> --reason 'looks already fixed: "
                       "<the files> edited in place'`.\n\n")


def claude_split(root, job, only_paths=None) -> tuple[str, list[str], bool]:
    """(spec text, its terminal_paths, only): only is True when every backticked Likely file is one. Raises
    SystemExit, before any write, for the batch job itself or a spec naming no .claude/ path."""
    if job.get("title") == TERMINAL_BATCH_TITLE:
        raise SystemExit(f"job {job['id']} is the Terminal batch; run it in a Terminal window")
    try:
        spec = (Path(root) / "jobs" / job["id"] / "spec.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        spec = ""
    paths = only_paths or terminal_paths(root, spec)
    if only_paths:
        return spec, paths, False
    if not paths:
        raise SystemExit(f"job {job['id']} names no project .claude/ path")
    return spec, paths, len(paths) == len(likely_backticked(spec))


def open_batch(board):
    return next((j for j in board["jobs"] if j["title"] == TERMINAL_BATCH_TITLE and j["stage"] == "needs-human"), None)


def redirect_dependents(board, old_id: str, new_id: str) -> list[str]:
    """Replace old_id with new_id (same position, duplicates dropped) in the depends_on of every job not done or aborted;
    returns the ids changed. Caller holds the lock."""
    changed = []
    for j in board["jobs"]:
        deps = j.get("depends_on") or []
        if j["id"] == old_id or old_id not in deps or j["stage"] in ("done", "aborted"):
            continue
        j["depends_on"] = list(dict.fromkeys(new_id if d == old_id else d for d in deps))
        j["updatedAt"] = now()
        changed.append(j["id"])
    return changed


def claude_batch(root, board, job, only_paths=None, edits_body="") -> tuple[dict, bool]:
    """cmd_claude_batch's body; caller holds the lock and plays the needs-human sound when the bool (a batch was
    created) is True."""
    spec, paths, only = claude_split(root, job, only_paths)
    job_id = job["id"]
    moved = md_section(spec, "Moved to Terminal batch")
    if moved is not None and only_paths:
        raise SystemExit(f"job {job_id} spec.md already moved to a Terminal batch")  # build edits would be lost
    if moved is not None:
        m = re.search(r"`(\d{3,}-[a-z0-9-]+)`", moved)
        if only and m:
            redirect_dependents(board, job_id, m[1])
        return {"batch": m and m[1], "only": only, "created": False}, False
    batch, created = open_batch(board), False
    if batch is not None and only_paths:
        fp = Path(root) / "jobs" / batch["id"] / "feature.md"
        if fp.is_file() and re.search(rf"^## From {re.escape(job_id)}:", fp.read_text(encoding="utf-8", errors="replace"), re.M):
            raise SystemExit(f"batch {batch['id']} already has edits from {job_id}")
    if batch is None:
        bid = add_job(root, board, TERMINAL_BATCH_TITLE)
        (Path(root) / "jobs" / bid / "feature.md").write_text(TERMINAL_BATCH_INTRO)
        batch = find(board, bid)
        batch["base"] = job.get("base")
        park(root, batch, TERMINAL_BATCH_QUESTION,
             [{"key": "a", "label": "Run it in a Terminal window", "command": f"simple {bid}"},
              {"key": "b", "label": "Remove this job", "command": f"abort {bid} --cascade"}],
             "BUILDER_BLOCKED", {"key": "a", "why": "Only a Terminal window can approve project .claude edits."},
             auto=True)  # serve.py terminal_batch_tick opens it
        created = True
    bid = batch["id"]
    feature_path = Path(root) / "jobs" / bid / "feature.md"
    feature = feature_path.read_text(encoding="utf-8", errors="replace") if feature_path.is_file() else ""
    if not re.search(rf"^## From {re.escape(job_id)}:", feature, re.M):
        body = (edits_body if only_paths else "") or (md_section(spec, "Claude edits") or "").strip() or edits_body
        if not body:
            criteria = [l.strip() for l in (md_section(spec, "Acceptance criteria") or "").splitlines()
                        if CLAUDE_DIR_RE.search(l) or any(p in l for p in paths)]
            body = "\n".join([f"- `{p}`" for p in paths] + (["", "Criteria that name them:", *criteria] if criteria else [])
                             + ["", f"Read `{(Path(root) / 'jobs' / job_id / 'spec.md').resolve()}` for the full requirements."])
        note = OUTSIDE_CLAUDE_NOTE if any(is_outside_claude_path(p, Path(root).resolve().parent) for p in paths) else ""
        with open(feature_path, "a", encoding="utf-8") as f:
            f.write(f"\n## From {job_id}: {job.get('title', job_id)}\n{note}{body}\n")
    marker = (f"\n## Moved to Terminal batch\nBatch job: `{bid}`. Paths: {', '.join(f'`{p}`' for p in paths)}.\n"
              "This job's diff makes none of those edits. A criterion only they meet is met by the batch job.\n")
    with open(Path(root) / "jobs" / job_id / "spec.md", "a", encoding="utf-8") as f:
        f.write(marker if spec.endswith("\n") or not spec else "\n" + marker)
    if only:
        redirect_dependents(board, job_id, bid)
    return {"batch": bid, "only": only, "created": created}, created


def cmd_claude_batch(root, job_id: str) -> dict:
    """{"batch", "only", "created"}: move the job's project .claude/ edits into the open Terminal batch job (the first
    TERMINAL_BATCH_TITLE job at needs-human; else a new one, parked BUILDER_BLOCKED), and mark its spec.md
    `## Moved to Terminal batch`. only: every Likely file is a .claude/ path. A re-run writes nothing (lanes/newjob.md 3c)."""
    with locked_board(root) as board:
        out, created = claude_batch(root, board, live(board, check_id(job_id)))
    if created:
        play(sound("needs-human"))
    return out


def legacy_claude_parks(board):
    return [j for j in board["jobs"] if j["stage"] == "needs-human" and j.get("title") != TERMINAL_BATCH_TITLE
            and (j.get("reason") or "").startswith(LEGACY_CLAUDE_PARK)]


def cmd_claude_migrate(root, dry_run=False) -> list[dict]:
    """[{"id", "batch", "only"}]: the one-time move of jobs parked on the old lanes/newjob.md 3c question
    (LEGACY_CLAUDE_PARK) into the Terminal batch. An `only` job is aborted `moved to Terminal batch <batch>`; any
    other is left stalled in spec, so resume re-enters New job step 3. A job claude_split refuses stays parked.
    dry_run writes nothing (batch: the open batch's id, None when one would be created). Nothing to move writes no
    board.json (serve.py's watchdog runs this every tick)."""
    snapshot = read_board(root)  # a read first: most ticks find nothing and write nothing
    if not legacy_claude_parks(snapshot):
        return []
    if dry_run:
        batch, out = open_batch(snapshot), []
        for job in legacy_claude_parks(snapshot):
            try:
                out.append({"id": job["id"], "batch": batch and batch["id"], "only": claude_split(root, job)[2]})
            except SystemExit:
                continue
        return out
    out, sound_due = [], False
    with locked_board(root) as board:
        for job in legacy_claude_parks(board):  # re-read under the lock
            try:
                res, created = claude_batch(root, board, job)
            except SystemExit:
                continue  # the checks run before any write, so this job is left exactly as it was
            sound_due = sound_due or created
            note = f"moved to Terminal batch {res['batch']}"
            if res["only"]:
                abort_job(root, job, False, note)
            else:
                job.update(stage="spec", stalled=True, reason=f"{STALL}.claude edits {note}", updatedAt=now())
            out.append({"id": job["id"], "batch": res["batch"], "only": res["only"]})
    if sound_due:
        play(sound("needs-human"))
    return out


ACTION_NEEDED_RE = re.compile(r"[\s*_>•-]*action needed[\s*_:–—-]*(.*)", re.I)


def waiting_text(event):
    """The `waiting` value a hook event sets, None for an event that clears it, KEEP for one that changes nothing."""
    name, tool, inp = event.get("hook_event_name"), event.get("tool_name"), event.get("tool_input") or {}
    if name == "PermissionRequest":
        cmd = inp.get("command") if tool == "Bash" else None
        return f"permission: {tool}" + (f": {str(cmd)[:80]}" if cmd else "")
    if name == "PreToolUse" and tool == "AskUserQuestion":
        try:
            return f"question: {inp['questions'][0]['question']}"
        except (KeyError, IndexError, TypeError):
            return "question"
    if name == "Stop":
        for line in str(event.get("last_assistant_message") or "").splitlines():
            m = ACTION_NEEDED_RE.match(line)
            if m:  # only a session that asks Trevor something waits; a plain status report clears it
                rest = m.group(1).rstrip("*_ \t")[:160]
                return f"reply needed: {rest}" if rest else "reply needed"
        return None
    if name in ("UserPromptSubmit", "PostToolUse"):
        return None
    return KEEP


class _Gone(Exception):
    """The matched job changed under the lock; leave the board unwritten."""


def cmd_hook(event, tty, pid=None):
    """Set or clear `waiting` on the active job recorded on this claude pid, or on this tty when the job has no pid
    (newest updatedAt across every registered repo). Writes nothing when no job matches or a clear finds it already clear, so PostToolUse stays cheap."""
    if event.get("hook_event_name") == "PreToolUse" and event.get("tool_name") == "AskUserQuestion" and notifier_disabled():
        play(sound("question"))  # the notifier skips silenced (scrum-launched) sessions, so the question sound comes from here
    text = waiting_text(event)
    if text is KEEP or not SHAPES["tty"].fullmatch(tty or ""):
        return
    text = clean(text, 200) if text else None
    # A job with a recorded claude pid is this session's only by pid: macOS reuses ttys, so a later chat on the same
    # tty must not write into a dead job. A job without one (recorded before pids were) still matches by tty.
    mine = lambda job: job.get("pid") == pid if job.get("pid") else job.get("tty") == tty
    match = None
    for repo in read_registry():
        root = Path(repo) / "scrum"
        try:
            jobs = json.loads((root / "board.json").read_text())["jobs"]
            for job in jobs:
                if mine(job) and job.get("stage") in ACTIVE and (
                        match is None or str(job.get("updatedAt")) > str(match[1].get("updatedAt"))):
                    match = (root, job)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    if match is None or (text is None and match[1].get("waiting") is None):
        return
    try:
        with locked_board(match[0]) as board:
            job = next((j for j in board["jobs"] if j.get("id") == match[1].get("id")), None)
            if not job or not mine(job) or job.get("stage") not in ACTIVE or (text is None and job.get("waiting") is None):
                raise _Gone
            job.update(waiting=text, updatedAt=now())
    except _Gone:
        pass


# --- watchdog: a job whose orchestrator session died stays in its stage forever; flag it stalled in that stage ---
WATCHED = ("spec", "build", "check", "review", "approve", "merging", "deploying")
STALL_MINUTES = 30  # fixed, the same as the dashboard's STALE_MS; not a setting (UB-24)
IDLE_HOURS = 2  # a live session with no board or job-dir change this long is flagged too; fixed, not a setting
LIVE_IDLE = "(session alive but idle)"  # cmd_watchdog's live-idle stall reason ends on it; resume_gate reads it
STALLED = "stalled in "  # reason prefix: serve.py's resume, the dashboard's Resume button and SKILL.md read it
STALL = "stalled: "  # new-shape reason prefix: the job keeps its WATCHED stage and has board `stalled` true
AGENT_TYPES_RE = re.compile(r"not loaded as agent types|agent types (?:are )?not loaded|^agent missing:|^waiting on the (?:E2E|Check) queue", re.I)
QUEUE_ASK_RE = re.compile(r"^waiting on the (E2E|Check|Build) queue", re.I)  # cmd_ask holds a check job on it as waiting, not stalled
E2E_QUEUE_WAIT, CHECK_QUEUE_WAIT = "waiting: E2E queue", "waiting: Check queue"  # serve.py auto_resume starts it once the lock frees
BUILD_QUEUE_WAIT = "waiting: Build queue"  # a second Build 124 (job 1250): auto_resume starts it once build.lock frees
CI_BILLING_RE = re.compile(r"failed account payments|spending limit|CI refused: GitHub billing", re.I)
LOAD_BLOCK_RE = re.compile(r"CPU load|machine load|overload|load average|\bload \d|swap|out of memory|low memory|memory pressure|free RAM", re.I)
LOAD_BLOCK_WAIT = "failed under machine load; retrying on a quiet machine"  # serve.py auto_resume re-runs the stage
LOAD_WAITS_MAX = 3  # load waits per job; the next load ask waits for a solo run, the one after parks at needs-human
LOAD_SOLO_WAIT = "waiting for a solo run: failed under machine load 3 times"  # serve.py auto_resume resumes when live_sessions() == 0 (SOLO_ALONE_MAX_S)
QUIET_SOLO_AFTER_S = 6 * 3600  # a QUIET_CHECK_WAIT stall older than this (updatedAt) becomes a LOAD_SOLO_WAIT stall: quiet_to_solo
SOLO_ALONE_MAX_S = 6 * 3600  # a LOAD_SOLO_WAIT stall older than this (soloSince) resumes beside one other live session, not none
SOLO_RUN_MAX_S = 3 * 3600  # a solo run (soloRun/soloAt, mark_solo_run) holds the Mac at most this long: solo_hold
LOAD_ASK_TITLES = ("CHECKS_FAILING", "BUILDER_BLOCKED", "REVIEW_ESCALATED")
QUIET_PREFIX = "waiting on a quiet machine"  # a lane asks it on purpose
NOT_LOAD_RE = re.compile(r"main itself|fails on main|not from (?:machine )?load", re.I)  # the question rules load out (job 2063)


def _load_ask(question, title) -> bool:
    """True for a stop that is machine load, not the job's code: the explicit QUIET_PREFIX, `debug: blocked` or a
    LOAD_ASK_TITLES stop whose text matches LOAD_BLOCK_RE."""
    q = question.lower()
    return q.startswith(QUIET_PREFIX) or bool(LOAD_BLOCK_RE.search(question) and not NOT_LOAD_RE.search(question) and (q.startswith("debug: blocked") or title in LOAD_ASK_TITLES))


MAC_PERMISSION = "blocked: macOS permission: "  # task lane: only a person at the Mac can clear it, so Carry on=resume is the right option
MAIN_WAIT = "waiting on main:"  # the Check gate's Typecheck or Build fails on the base too; serve.py auto_resume waits for a new main commit
QUIET_CHECK_WAIT = f"{QUIET_PREFIX}: the checks ran at load5"  # serve.py auto_resume re-runs them at cpu_load_pct <= 100
HEAVY_CHECK_STEMS = ("check", "e2e")  # heavy-steps.log stems of a Test or Typecheck (check.lock) and an E2E (e2e.lock) run


def checks_load(job) -> str | None:
    """`<load5> on <cores> cores` when the last heavy-steps.log line (buildlock.log_step; SCRUM_HEAVY_STEPS_LOG
    overrides the path) of a HEAVY_CHECK_STEMS run in the job's worktree shows load5 over cores, else None (job 1536).
    A job with no worktree, an unreadable log or no such line gives None."""
    if not job.get("worktree"):
        return None
    name = Path(job["worktree"]).name
    log = Path(os.environ.get("SCRUM_HEAVY_STEPS_LOG") or Path.home() / ".claude" / "trevskills-scrum" / "heavy-steps.log")
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        parts = line.split()
        if len(parts) >= 3 and parts[1] in HEAVY_CHECK_STEMS and parts[2] == name:
            m = re.search(r"\bload5=(\d+(?:\.\d+)?) cores=(\d+)\b", line)
            return f"{m[1]} on {m[2]} cores" if m and int(m[2]) and float(m[1]) > int(m[2]) else None
    return None
CI_BILLING_WAIT = "waiting on GitHub billing to run CI"  # serve.py auto_resume retries it after 60 s, then when the banner clears
# Every needs-human reason prefix whose card offers Resume (serve.py's resume action, the dashboard, SKILL.md `resume`).
RESUMABLE = (STALLED, STALL, "bigboy off track", "bigboy review: main not updated", BLOCKED, "Base branch ")
# Pause keeps the job in its stage with board `paused` true and the watchdog's stalled reason, so Play is the
# existing resume path.
PAUSABLE = ("spec", "build", "check", "review", "approve", "merging", "deploying", "plan", "running")
PAUSED = "paused by Trevor"
PAUSED_RE = re.compile(rf"^{STALLED}(\w+): {PAUSED}")
ORPHANED = "requeue: orphaned claim, the session died before writing feature.md"


def stalled(job: dict) -> bool:
    """Stalled and not paused, in either shape: legacy (needs-human, reason `stalled in <stage>: `) or new (its own
    WATCHED stage with board `stalled` true). A leftover `stalled` on any other stage is ignored."""
    if job.get("paused"):
        return False
    if job.get("stalled"):
        return job.get("stage") in WATCHED
    return job.get("stage") == "needs-human" and str(job.get("reason") or "").startswith(STALLED)


def queue_waiting(job: dict) -> bool:
    """A check job cmd_ask holds on the E2E, Check or Build queue (reason E2E_QUEUE_WAIT, CHECK_QUEUE_WAIT or
    BUILD_QUEUE_WAIT): not stalled, not paused; serve.py auto_resume starts it as soon as that lock is free, spending no try."""
    return job.get("stage") == "check" and not job.get("paused") and not job.get("stalled") \
        and str(job.get("reason") or "").startswith((E2E_QUEUE_WAIT, CHECK_QUEUE_WAIT, BUILD_QUEUE_WAIT))


WAIT_CLAIM_SECS = 900  # job 1939: a hand start queued longer than this (since play_queued) no longer holds finish_first
FINISH_FIRST = "finishing work in flight first"  # finish_first's reason prefix; serve.py held_gate's finish_first token
FLIGHT_HOLD_SECS = 600  # job 3171: a queue or resume wait older than this no longer holds another project's claims


def resume_waits(job: dict, by_id: dict, root=None) -> bool:
    """A stalled job serve.py auto_resume restarts once the machine lets it: stalled in its own WATCHED stage (never
    needs-human, never paused: job 751), not simple-in-checkout, not parked for cool down or GitHub billing, with no
    parent or a running, unpaused Run-all/BigBoy parent."""
    reason = str(job.get("reason") or "")
    if not stalled(job) or job.get("stage") == "needs-human" or simple_in_checkout(job) or no_pr_job(job, root) \
            or reason.startswith((STALL + COOLDOWN_PARK, STALL + CI_BILLING_WAIT)):
        return False
    p = by_id.get(job.get("parent")) if job.get("parent") else None
    return not job.get("parent") or bool(p) and p.get("stage") == "running" and not p.get("paused") \
        and p.get("lane") in ("runall", "bigboy")


def quiet_to_solo(root, job) -> bool:
    """True when job is stalled on QUIET_CHECK_WAIT and its updatedAt is over QUIET_SOLO_AFTER_S old (a load that never
    drops, billmeez 105 and 704 sat 2.7 days): its board reason becomes STALL + LOAD_SOLO_WAIT, so serve.py auto_resume
    runs it through the solo path (mark_solo_run, solo_hold, SOLO_RUN_MAX_S), and job["reason"] is updated to match."""
    if not str(job.get("reason") or "").startswith(STALL + QUIET_CHECK_WAIT):
        return False
    since = _epoch(job.get("updatedAt"))
    if since is None or time.time() - since <= QUIET_SOLO_AFTER_S:
        return False
    reason = STALL + LOAD_SOLO_WAIT
    with locked_board(root) as b:
        live = find(b, job["id"])
        if not str(live.get("reason") or "").startswith(STALL + QUIET_CHECK_WAIT):
            return False
        live.update(reason=reason, loadSolo=1, soloSince=now())
    job["reason"] = reason
    return True


def mark_solo_run(root, job_id) -> None:
    """Reserve the Mac for job_id's solo run (job 1361): soloRun = its current stage, soloAt = now. serve.py auto_resume
    calls it just before it resumes a LOAD_SOLO_WAIT job; solo_hold reads it, cmd_set drops it on a stage change."""
    with locked_board(root) as b:
        job = find(b, job_id)
        job["soloRun"], job["soloAt"] = job.get("stage"), now()


SCRUM_PATHS: dict[Path, Path] = {}  # job 3186: registry repo path -> its resolved <repo>/scrum path, kept for the process


def solo_hold(root=None, jobs=None, waiting=True, read=read_board) -> str | None:
    """`<project>/<id> runs alone` for the first solo holder on root's board (`jobs` when given) or any registered
    project's, else, only when `waiting`, `<project>/<id> waits for a solo run` for the first solo waiter, else None
    (job 1361). A holder has soloRun equal to its stage (not needs-human, done or aborted), is not paused, has a soloAt
    at most SOLO_RUN_MAX_S old, and is not stalled, or still stalled on its LOAD_SOLO_WAIT reason (resumed, its session
    has not cleared the stall yet). A waiter is stalled on LOAD_SOLO_WAIT with no soloRun and resume_waits. `read` loads
    a project board (serve.py passes cached_board, which raises OSError or ValueError instead of SystemExit)."""
    here = Path(root).resolve() if root else None
    first_wait = None
    for scrum in dict.fromkeys(([here] if here else []) + [SCRUM_PATHS.get(p) or SCRUM_PATHS.setdefault(p, (p / "scrum").resolve())
                                                              for p in projects().values()]):
        try:
            js = jobs if jobs is not None and scrum == here else read(scrum)["jobs"]
        except (SystemExit, OSError, ValueError):
            continue
        name, by_id = scrum.parent.name, {j.get("id"): j for j in js}
        for j in js:
            solo = str(j.get("reason") or "").startswith(STALL + LOAD_SOLO_WAIT)
            at = _epoch(j.get("soloAt"))
            if j.get("soloRun") and j.get("soloRun") == j.get("stage") \
                    and j.get("stage") not in ("needs-human", "done", "aborted") and not j.get("paused") \
                    and at is not None and time.time() - at <= SOLO_RUN_MAX_S and (not stalled(j) or solo):
                return f"{name}/{j.get('id')} runs alone"
            if waiting and first_wait is None and solo and not j.get("soloRun") and stalled(j) and resume_waits(j, by_id, scrum):
                first_wait = f"{name}/{j.get('id')} waits for a solo run"
    return first_wait


def hand_queued(root, job: dict) -> bool:
    """A start Trevor or a chat queued by hand (job 1454): a parentless, unpaused job with play_queued and a `start`
    queued_launch still in its stage, not tagged Runs on shop (stored_runs_on), that a dashboard click queued
    (play_queued_manual) or a hand claim made (started_by "hand": cmd_new, `next <index>`). serve.py hand_queue_tick
    launches these first, oldest first across projects; finish_first holds every new claim while one waits."""
    launch = job.get("queued_launch") or {}
    return not job.get("parent") and bool(job.get("play_queued")) and launch.get("action") == "start" \
        and launch.get("stage") == job.get("stage") and not job.get("paused") \
        and bool(job.get("play_queued_manual") or job.get("started_by") == "hand") \
        and stored_runs_on(root, job) != "shop"


def flight_wait_secs(job: dict) -> float | None:
    """Seconds since job's updatedAt, or since play_queued when that is older; None when neither parses."""
    since = [t for t in (_epoch(job.get("updatedAt")), _epoch(job.get("play_queued"))) if t is not None]
    return time.time() - min(since) if since else None


def finish_first(root=None, jobs=None, light=False) -> str | None:
    """Why no automatic new claim (backlog next, a Run-all or BigBoy child, auto-continue, wake) may start now, or None
    (job 971: finish the task at hand first). Read across root's board (`jobs` when given: the
    caller's locked copy) and every registered project's: a job held on the E2E, Check or Build queue (queue_waiting, or
    stalled on E2E_WAIT_REASON or CHECK_WAIT_REASON), else a hand-queued start still waiting (hand_queued, job 1454; not one queued over WAIT_CLAIM_SECS, job 1939),
    else a stalled job auto_resume restarts (resume_waits) that waits
    on the machine gate: spawn's gate queued its resume (queued_launch), or resume_gate refuses it. Paused and
    needs-human jobs never hold it (job 751); Trevor's clicks (Play, Resume, Run now) never ask it. Before those checks, a
    solo run in flight or a job waiting for one (solo_hold, job 1361) holds it too.
    Job 3171: a queue or resume wait on another project's board (every board with no `root`) stops holding once its
    flight_wait_secs is over FLIGHT_HOLD_SECS (an unreadable time still holds), and neither holds a `light` claim
    (light_job) on any board. The solo and hand-queued-start holds apply to every claim."""
    if solo := solo_hold(root, jobs):
        return f"{FINISH_FIRST}: {solo}"
    here = Path(root).resolve() if root else None
    waiting, hand = [], None

    def flight_holds(scrum, job):  # job 3171: another project's wait stops holding once it is over FLIGHT_HOLD_SECS old
        return not light and (scrum == here or (age := flight_wait_secs(job)) is None or age <= FLIGHT_HOLD_SECS)
    for scrum in dict.fromkeys(([here] if here else []) + [(p / "scrum").resolve() for p in projects().values()]):
        try:
            js = jobs if jobs is not None and scrum == here else read_board(scrum)["jobs"]
        except SystemExit:
            continue
        name, by_id = scrum.parent.name, {j.get("id"): j for j in js}
        for j in js:
            reason = str(j.get("reason") or "")
            if (queue_waiting(j) or stalled(j) and j.get("stage") != "needs-human"
                    and reason.startswith((STALL + E2E_WAIT_REASON, STALL + CHECK_WAIT_REASON))) and flight_holds(scrum, j):
                queue = "E2E" if reason.startswith((E2E_QUEUE_WAIT, STALL + E2E_WAIT_REASON)) \
                    else "Build" if reason.startswith(BUILD_QUEUE_WAIT) else "Check"
                return f"{FINISH_FIRST}: {name}/{j.get('id')} waits on the {queue} queue"
            if hand is None and hand_queued(scrum, j) \
                    and not ((at := _epoch(j.get("play_queued"))) is not None and time.time() - at > WAIT_CLAIM_SECS):
                hand = f"{FINISH_FIRST}: {name}/{j.get('id')} hand start is queued"
            if resume_waits(j, by_id, scrum) and flight_holds(scrum, j):
                waiting.append((scrum, name, j))
    if hand:  # after every board's queue waits, before the resume waits
        return hand
    for scrum, name, j in waiting:  # the machine readings only when a stalled job could be waiting on them
        why = "its launch is queued" if j.get("queued_launch") else resume_gate(scrum, j)
        if why:
            return f"{FINISH_FIRST}: {name}/{j.get('id')} waits to resume ({why})"
    return None


def resume_gate(root, job: dict, manual=False, memo: dict | None = None) -> str | None:
    """machine_ok for resuming `job`. A stalled job whose own session is still alive and idle (cmd_watchdog's LIVE_IDLE
    stall, and session_alive_fn still sees it) skips the CPU load gate: that session is already counted in the load.
    So does a stalled job at review or later whose decision.md says APPROVE (approved_stall): only its light merge is
    left, so it never waits behind new work's CPU hold (job 2480). RAM and disk still hold it.
    `memo`, one dict per board build, keeps each machine_ok result by its (manual, own_load) arguments, so a board of
    many resumable jobs reads the machine once, not once per job."""
    def gate(**kw):
        key = (manual, bool(kw))
        if memo is not None and key in memo:
            return memo[key]
        why = machine_ok(root, manual=manual, **kw)
        if memo is not None:
            memo[key] = why
        return why

    why = gate()
    if why and why.startswith("CPU load") and stalled(job) and (
            LIVE_IDLE in str(job.get("reason") or "") and session_alive_fn()(job) or approved_stall(root, job)):
        why = gate(own_load=True)
    return why


def approved_stall(root, job: dict) -> bool:
    """True when `job` is stalled at review or later and its decision.md first word is APPROVE (job 2480)."""
    return stall_stage(job) in ("review", "approve", "merging", "deploying") and first_word(
        Path(root) / "jobs" / str(job.get("id")) / "decision.md", ("APPROVE", "REWORK", "ESCALATE")) == "APPROVE"


def stall_stage(job: dict) -> str | None:
    """The stage a stalled job stalled in, or None when `stalled(job)` is False."""
    if not stalled(job):
        return None
    if job.get("stalled"):
        return job["stage"]
    m = re.match(rf"{STALLED}(\w+):", job.get("reason") or "")
    return m and m.group(1)


LEGACY_STALL_RE = re.compile(rf"^{STALLED}(\w+): (.*)$", re.S)

# --- cool down drains fast: lock waiters are served by progress, and far-off jobs park at their next checkpoint ---
COOLDOWN_PARK = "parked for cool down; resumes when cool down ends"  # serve.py auto_resume resumes it after cool down
PARK_STAGES = ("spec", "build")  # a job that has not reached its first Check gate (board round 0)


def park_caller(job, new_stage, caller_pid, feature_at=None) -> bool:
    """True when cmd_set must park this job at new_stage for cool down (job 1994): the flag is on, the caller is a
    headless session (caller_pid, from headless_caller_pid) and the job's own (its recorded `pid` is unset or that pid),
    and the job moves from one WATCHED stage to another. Skipped: Trevor's Play / Run now (`manual_run`), a job he started
    by hand after the flag went on (`started_by` hand, feature.md's mtime feature_at newer than the flag), and lane
    simple (one short step). No I/O beyond the flag's stat."""
    if caller_pid is None or new_stage not in WATCHED or job.get("stage") not in WATCHED or new_stage == job["stage"]:
        return False
    if job.get("manual_run") or job.get("lane") == "simple" or job.get("pid") not in (None, caller_pid):
        return False
    try:
        flag_at = cooldown_path().stat().st_mtime
    except OSError:
        return False  # not cooling down
    return not (job.get("started_by") == "hand" and feature_at is not None and feature_at > flag_at)


def lock_rank(cwd) -> int:
    """buildlock.py's place in the cool-down queue for a waiter in cwd: 3 approved or merging (stage approve, merging,
    deploying, or an APPROVE round-*/decision.md: the Merge Conflicts re-check), 2 back from a review round (stage
    review or board round >= 2), 1 a first check, 0 anything else: no matching job (serve.py's full E2E run on main)
    or any read error. The job is the one not done or aborted, on any registered board, whose worktree holds cwd."""
    try:
        cwd = os.path.realpath(cwd)
        for repo in projects().values():
            try:
                jobs = read_board(repo / "scrum")["jobs"]
            except (OSError, SystemExit, KeyError, TypeError):
                continue  # one broken board never ranks another project's waiter
            for job in jobs:
                wt = job.get("worktree")
                if job.get("stage") in ("done", "aborted") or not wt:
                    continue
                wt = os.path.realpath(wt)
                if cwd != wt and not cwd.startswith(wt + os.sep):
                    continue
                stage = job.get("stage")
                folder = repo / "scrum" / "jobs" / check_id(job["id"])
                if stage in ("approve", "merging", "deploying") or any(
                        first_word(d, ("APPROVE", "REWORK", "ESCALATE")) == "APPROVE"
                        for d in folder.glob("round-*/decision.md")):
                    return 3
                if stage == "review" or int(job.get("round") or 0) >= 2:
                    return 2
                return 1 if stage == "check" else 0
    except (Exception, SystemExit):
        pass
    return 0


def migrate_paused(board: dict) -> list[str]:
    """Rewrite each legacy needs-human job in place: a PAUSED_RE reason to its stage plus `paused`, keeping the
    reason; any other `stalled in <WATCHED stage>: <rest>` (not paused) to that stage plus `stalled`, reason
    `stalled: <rest>`, with no question. A non-WATCHED stage stays legacy (stalled() reads `stalled` only in WATCHED).
    Returns the migrated ids; a second run finds none."""
    out = []
    for job in board["jobs"]:
        if job.get("stage") != "needs-human":
            continue
        reason = job.get("reason") or ""
        if m := PAUSED_RE.match(reason):
            job.update(stage=m.group(1), paused=True)
            out.append(job["id"])
        elif (m := LEGACY_STALL_RE.match(reason)) and m.group(1) in WATCHED and not job.get("paused"):
            for k in ("question", "options", "recommend", "stopTitle"):
                job.pop(k, None)
            job.update(stage=m.group(1), stalled=True, reason=f"{STALL}{m.group(2)}")
            out.append(job["id"])
    return out


def clear_heavy_wait(board: dict) -> list[str]:
    """Drop the `reason` of each job still carrying the removed usage hold's text; returns the cleaned ids."""
    out = []
    for job in board["jobs"]:
        if "heavy jobs" + " wait" in (job.get("reason") or ""):
            del job["reason"]
            out.append(job["id"])
    return out


_MIGRATE_PAUSED_SEEN: dict = {}  # {str(root): (st_mtime_ns, st_size)} of a board.json cmd_migrate_paused found idle


def cmd_migrate_paused(root) -> list[str]:
    """migrate_paused on board.json, written only when something migrated or a stale heavy-wait reason needs
    cleaning (locked_board does both on every write). Returns the migrated ids only."""
    key = str(root)
    try:
        st = os.stat(Path(root) / "board.json")
        stamp = (st.st_mtime_ns, st.st_size)  # taken before the read: a write during it changes the key
    except OSError:
        _MIGRATE_PAUSED_SEEN.pop(key, None)
        stamp = None
    if stamp is not None and _MIGRATE_PAUSED_SEEN.get(key) == stamp:
        return []  # board.json unchanged since a read that found nothing
    b = read_board(root)  # a read first: most ticks find nothing and write nothing
    ids = migrate_paused(b)
    if ids or clear_heavy_wait(b):
        _MIGRATE_PAUSED_SEEN.pop(key, None)
        with locked_board(root):
            pass
    elif stamp is not None:
        _MIGRATE_PAUSED_SEEN[key] = stamp
    return ids


def pause_in_progress(board, job):
    """Pause `job` and its children in progress inside an open locked board: each keeps its stage, gets `paused` and a
    stalled reason naming its stage, and every other field is kept. Returns the paused ids."""
    by_id = {j["id"]: j for j in board["jobs"]}
    hit = [job] + [by_id[k] for k in job.get("children") or []
                   if k in by_id and by_id[k]["stage"] in PAUSABLE and not by_id[k].get("paused")]
    for j in hit:
        j.update(paused=True, reason=f"{STALLED}{j['stage']}: {PAUSED}. Fix: click Play.", updatedAt=now())
        j.pop("limitResetAt", None)
        j.pop("play_queued", None)  # a pause cancels a queued Play
        j.pop("play_queued_manual", None)
        j.pop("queued_launch", None)
        j.pop("ram_hold", None)
        j.pop("machine_hold", None)
        if j.get("autoPlayed"):
            j["holdPause"] = True  # re-paused after an auto-play: deliberate, so the watchdog leaves it paused
    return [j["id"] for j in hit]


def cmd_pause(root, job_id):
    """Pause a job in progress (and its children in progress): it keeps its stage, gets `paused` and a stalled reason
    naming its stage. Every other field is kept, so resume picks up where it stopped. Returns the paused ids; plays no
    sound."""
    with locked_board(root) as board:
        job = find(board, check_id(job_id))
        if job["stage"] not in PAUSABLE:
            raise SystemExit(f"job {job_id} is {job['stage']}; only a job in progress can be paused")
        if job.get("paused"):
            raise SystemExit(f"job {job_id} is already paused; click Play to restart it")
        return pause_in_progress(board, job)


REPLACE_STAGES_REFUSED = ("merging", "deploying", "done")  # already merging, shipping or shipped: nothing to replace
SENT_LINE_RE = re.compile(r"^\s*(?:[-*]\s+)?(?:Step \d+:\s*)?sent\b", re.I | re.M)  # a send line of report.md; "Nothing sent" and "Not sent" do not match
PR_NOT_MERGED_RE = re.compile(r"not done: PR \S+ is \w+, not merged")


def replaced_hold(job) -> bool:
    """True for a needs-human or waiting job that cmd_replace holds: `paused` on a stage cmd_pause refuses, so only a
    replace can have set it."""
    return bool(job and job.get("paused") and job.get("stage") in ("needs-human", "waiting"))


def replace_find(jobs, ref):
    """The one job `ref` names: its full id, or its leading number when exactly one job matches. SystemExit otherwise."""
    ref = str(ref).strip()
    hit = [j for j in jobs if j["id"] == ref]
    if not hit and ref.isdigit():
        hit = [j for j in jobs if j["id"].split("-", 1)[0].isdigit() and int(j["id"].split("-", 1)[0]) == int(ref)]
    if not ref or len(hit) != 1:
        raise SystemExit(f"cannot replace job {ref!r}: " + ("no such job on this project's board" if not hit
                                                             else "that number matches several jobs; use the full id"))
    return hit[0]


def replace_refusal(root, job):
    """Why `job` may not be replaced (it is merging, deploying or done, or report.md records a send), or None."""
    if job["stage"] in REPLACE_STAGES_REFUSED:
        return f"job {job['id']} is {job['stage']}; it can no longer be replaced"
    if job["stage"] != "aborted" and job["stage"] not in PAUSABLE and job["stage"] not in ("needs-human", "waiting"):
        return f"job {job['id']} is {job['stage']}; it cannot be paused to replace it"
    try:
        report = (Path(root) / "jobs" / job["id"] / "report.md").read_text(errors="replace")
    except OSError:
        report = ""
    if SENT_LINE_RE.search(report):
        return f"job {job['id']} already sent a message (report.md says so); it cannot be replaced"
    return None


def cmd_replace(root, job_id) -> dict:
    """The phone connector's replace (job 3134): stop the job a new one replaces. A job in progress (PAUSABLE) and its
    children in progress are paused, as cmd_pause does; a needs-human or waiting job is held (`paused`, stage and question
    kept). Refused (SystemExit naming the job, nothing changed) when the id is unknown or ambiguous, the job is merging,
    deploying or done, its PR is merged or cannot be confirmed either way, or report.md has a send line. An aborted job
    is returned as is. Returns {"id", "title", "stage", "held", "paused": the ids paused now}."""
    ref = str(job_id if job_id is not None else "").strip()
    first = replace_find(read_board(root)["jobs"], ref)
    if first["stage"] == "aborted":
        return {"id": first["id"], "title": first.get("title"), "stage": "aborted", "held": False, "paused": []}
    if why := replace_refusal(root, first):
        raise SystemExit(why)
    if first.get("pr"):  # outside the lock: gh can take 15 s. Only a PR confirmed open or closed unmerged may be replaced
        why = merge_refusal(first)
        if why is None or not PR_NOT_MERGED_RE.fullmatch(why):
            raise SystemExit(f"job {first['id']} has a PR that is merged or could not be checked ({why or 'merged'}); it cannot be replaced")
    with locked_board(root) as board:
        job = replace_find(board["jobs"], first["id"])  # a fresh read
        if job["stage"] == "aborted":
            return {"id": job["id"], "title": job.get("title"), "stage": "aborted", "held": False, "paused": []}
        if why := replace_refusal(root, job):
            raise SystemExit(why)
        held = job["stage"] in ("needs-human", "waiting")
        if held:
            job.update(paused=True, updatedAt=now())
            for k in ("play_queued", "play_queued_manual", "queued_launch", "ram_hold", "machine_hold"):
                job.pop(k, None)  # a queued Play would start it past the hold (play_queue_tick)
            ids = []
        else:
            ids = [] if job.get("paused") else pause_in_progress(board, job)
        job["holdPause"] = True  # the watchdog's auto-play and the weekly reset leave a replaced job paused until Trevor's Play
        for k in ids:
            find(board, k)["holdPause"] = True
        return {"id": job["id"], "title": job.get("title"), "stage": job["stage"], "held": held, "paused": ids}


def _is_claude(command):
    """True when claude is the program: argv0 named `claude`, a bare `claude` token, or the claude-code package.
    A path that merely passes through `.claude/` (a worktree's dev server) does not count, nor does a checkout slug
    holding `claude-code`."""
    toks = command.split()
    return bool(toks) and (os.path.basename(toks[0]) == "claude" or "claude" in toks
                                  or "claude-code" in re.sub(r"/\.claude/worktrees/[^/\s]+", "", command))


ESTIMATE_TOOLS = "--tools Read,Grep,Glob"  # serve.py estimate(): only a backlog estimate session runs with exactly these tools


def session_alive_fn(skip: int | set | None = None):
    """One `ps` scan; a job is alive when a claude process line has its id (or `/trevskills-scrum <action> <its short
    number>`, the id's leading digits as a whole token), or when its recorded claude pid is live
    (a job with no pid: when a claude process runs on its recorded tty). When ps can't be read, every job counts as
    alive, so the watchdog never flags on a guess. `skip` (spawn's caller, job 1275) is a pid or set of pids whose lines
    are left out: the calling session never counts as the job's live session (job 1329: nor its Bash `zsh -c` line)."""
    try:
        r = subprocess.run(["ps", "-axo", "pid=,tty=,command="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return lambda job: True
    out = r.stdout or ""
    if r.returncode != 0 or not out.strip():  # denied (a sandboxed call) or empty: unknown, never "all dead"
        return lambda job: True
    skipped = {str(p) for p in ({skip} if isinstance(skip, int) else skip or ())}
    lines = [l.strip() for l in out.splitlines() if _is_claude((l.split(None, 2) + ["", ""])[2]) and l.split()[0] not in skipped
             and ESTIMATE_TOOLS not in l]  # job 2153: an estimate session's prompt can hold a job id (a "(from <id>)" item)
    pids = {int(l.split()[0]) for l in lines if l.split()[0].isdigit()}
    ttys = {l.split()[1] for l in lines if len(l.split()) > 1}
    # job 2706: a session started by hand with the short number (`/trevskills-scrum rework 029`) is the job's too
    shorts = {toks[i + 2] for toks in (l.split() for l in lines)
              for i, t in enumerate(toks[:-2]) if t == "/trevskills-scrum" and toks[i + 2].isdigit()}
    # ponytail: a reused tty (pid-less jobs only), a recycled claude pid, an id inside another command, or another
    # repo's job with the same short number reads as alive; an accepted miss, never a false flag
    return lambda job: any(job["id"] in l for l in lines) or job["id"].split("-", 1)[0] in shorts or (
        job["pid"] in pids if job.get("pid") else (job.get("tty") or "") in ttys)


def stalled_since(job, cutoff):
    try:
        return datetime.fromisoformat(job["updatedAt"]) < cutoff
    except (KeyError, TypeError, ValueError):
        return False


def job_dir_idle(root, job_id, cutoff):
    """True when no file under root/jobs/<id>/ (any depth) has an mtime at or after the epoch-seconds cutoff."""
    for d, _, names in os.walk(Path(root) / "jobs" / job_id):
        for n in names:
            try:
                if os.stat(os.path.join(d, n)).st_mtime >= cutoff:
                    return False
            except OSError:
                pass
    return True


def last_log_line(root, runlog):
    """The last non-empty line of the last 8 KB of root/<runlog>, cut to 300 characters; None when there is no runlog,
    the file can't be read or holds no text."""
    if not runlog:
        return None
    try:
        with (Path(root) / runlog).open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(f.tell() - 8192, 0))
            tail = f.read().decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return None
    return next((l.strip()[:300] for l in reversed(tail.splitlines()) if l.strip()), None)


DEAD_HOURS = 24  # job 1498: no board update this long, no live session and not held by anything: dead, whatever skipped it


def dead_net_job(job):
    """job 1498 (a): a WATCHED job the watchdog's skip reasons passed over that is nobody's to wait for: not paused or
    stalled, no wait on Trevor, no queue wait (it starts itself), no shop or cloud worker holding it, no future
    limitResetAt and no play queue holding it. Its age is the caller's test."""
    return job.get("stage") in WATCHED and not job.get("paused") and not job.get("stalled") and not job.get("waiting") \
        and not queue_waiting(job) and not (job.get("shop") or job.get("worker") or job.get("cloud")) \
        and not job.get("play_queued") and not job.get("queued_launch") \
        and not (is_num(job.get("limitResetAt")) and job["limitResetAt"] > time.time())


def dead_wait_cause(job, by_id):
    """job 1498 (b): why a `waiting` job can never wake (its parent is done, aborted or missing; a depends_on id is
    aborted or missing), else None. A live or unmerged sibling is no cause."""
    parent = job.get("parent")
    if parent and (by_id.get(parent) or {}).get("stage") in (None, "done", "aborted"):
        return f"its parent {parent} is {(by_id.get(parent) or {}).get('stage') or 'gone'}"
    gone = next((d for d in job.get("depends_on") or ()
                 if (by_id.get(d) or {}).get("stage") in (None, "aborted") and not dep_met(by_id.get(d))
                 and not (by_id.get(d) or {}).get("requeued")), None)
    return f"{gone} was aborted or removed" if gone else None


QUEUE_WAIT_HOURS = 24  # job 1519: a queue wait this old with no live session is stalled for auto_resume; its lock may be held by a dead process
QUEUE_NAMES = {E2E_QUEUE_WAIT: "E2E", CHECK_QUEUE_WAIT: "Check", BUILD_QUEUE_WAIT: "Build"}


def cmd_watchdog(root, alive=None, exits=None, hold=None):
    """Flag every job stuck in a WATCHED stage with no board update for STALL_MINUTES and no live session (for a parent,
    a live child session or its live chain lock counts as its own): it keeps
    its stage with `stalled` true and a STALL reason, and plays no sound. Its stall line carries "exit" (exits, serve.py's
    {run log: exit code}, looked up by the job's runlog) and "last_log" (last_log_line), each None when unknown.
    Every stall line is "auto" when auto_resume will retry it (no parent, or a running unpaused runall/bigboy parent).
    A live-idle stall for which `hold(job)` (serve.py stall_hold) names a gate token (e2e_lock, cpu_load(<pct>%)) is
    logged "auto" with that "hold": the gate, not the session, held it, so process-health counts no stop.
    A job whose launch serve.py queued (`play_queued`) is waiting on its own gate and is never flagged.
    A stuck spec job with no feature.md is an orphaned claim instead: aborted and requeued, not flagged.
    A queue wait (queue_waiting) with no update for QUEUE_WAIT_HOURS and no live session is stalled (auto_resume restarts it), and a `waiting` job that can never wake is requeued: no ask for either.
    A billingHold with no numeric limitResetAt is cleared (job 2706: no resume path picks such a job up).
    Returns the flagged ids; writes board.json only when it flags, requeues or clears something."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=STALL_MINUTES)
    flagged, requeued = [], []
    try:
        with locked_board(root) as board:
            cleared = [j for j in board["jobs"] if j.get("billingHold") and not is_num(j.get("limitResetAt"))]
            for j in cleared:
                j.pop("billingHold")
            # a simple job in the main checkout has no pipeline to resume: no worktree or builder.
            # limitResetAt: serve.py holds the job until its usage limit resets, then auto_resume restarts it.
            # play_queued: serve.py's own CPU/RAM launch gate holds the launch: waiting, not stalled.
            stale = [j for j in board["jobs"] if j.get("stage") in WATCHED and not j.get("waiting") and not queue_waiting(j)
                     and not j.get("paused") and not simple_in_checkout(j) and not no_pr_job(j, root) and not j.get("limitResetAt") and not j.get("play_queued")
                     and not j.get("stalled") and stalled_since(j, cutoff)]
            # job 1498: a net for a job that sat DEAD_HOURS with no update under any skip reason above
            dead_cutoff = datetime.now(timezone.utc) - timedelta(hours=DEAD_HOURS)
            net = [j for j in board["jobs"] if j not in stale and dead_net_job(j) and stalled_since(j, dead_cutoff)]
            net_ids = {j["id"] for j in net}
            stale += net
            alive = alive or (session_alive_fn() if stale else None)  # ps only when something could be stalled
            idle_cutoff = datetime.now(timezone.utc) - timedelta(hours=IDLE_HOURS)
            for job in stale:
                # auto: serve.py's auto_resume retries it (its run_child test), so it is no stop for Trevor
                parent = next((j for j in board["jobs"] if j["id"] == job.get("parent")), None)
                auto = not job.get("parent") or bool(parent and parent.get("stage") == "running"
                                                     and not parent.get("paused")
                                                     and parent.get("lane") in ("runall", "bigboy"))
                live_idle = False
                # a parent's final review runs in its child's session (onewitharts 1091): its family counts as its own
                kids = [j for j in board["jobs"] if j["id"] in (job.get("children") or ())]
                if alive(job) or (kids and (chain_lock_live(root, job["id"]) or any(alive(k) for k in kids))):
                    if job["id"] in net_ids:
                        continue  # a live session is no dead job; the 2 h idle rule is for the jobs above
                    if not (stalled_since(job, idle_cutoff) and job_dir_idle(root, job["id"], idle_cutoff.timestamp())):
                        continue
                    live_idle = True
                if live_idle:
                    job.update(stalled=True, updatedAt=now(), reason=f"{STALL}no board or job-dir "
                               f"change for {IDLE_HOURS} h {LIVE_IDLE}")
                    gate = hold(job) if hold else None
                    log_stop(root, job["id"], "stall", job["reason"], auto=auto or bool(gate), **({"hold": gate} if gate else {}))
                    roadmap_stall_locked(root, job)
                    flagged.append(job["id"])
                elif job["stage"] == "spec" and not job.get("parent") \
                        and not (Path(root) / "jobs" / job["id"] / "feature.md").exists():
                    abort_job(root, job, True, ORPHANED)  # nothing to resume: put the item back, no human needed
                    requeued.append(job["id"])
                else:
                    job.update(stalled=True, updatedAt=now(), reason=f"{STALL}no board update "
                               + (f"for {DEAD_HOURS} h" if job["id"] in net_ids else f"for {STALL_MINUTES} min") + " and no live session")
                    log_stop(root, job["id"], "stall", job["reason"], auto=auto,
                             exit=(exits or {}).get(job.get("runlog")), last_log=last_log_line(root, job.get("runlog")))
                    roadmap_stall_locked(root, job)
                    flagged.append(job["id"])
            by_id = {j["id"]: j for j in board["jobs"]}
            lost = [(j, cause) for j in board["jobs"]
                    if j.get("stage") == "waiting" and j.get("setup") != "pending" and not j.get("paused")
                    and stalled_since(j, dead_cutoff) and (cause := dead_wait_cause(j, by_id))]
            queue_cutoff = datetime.now(timezone.utc) - timedelta(hours=QUEUE_WAIT_HOURS)
            queued = [j for j in board["jobs"] if queue_waiting(j) and stalled_since(j, queue_cutoff)]
            alive = alive or (session_alive_fn() if queued else None)  # ps only when something could be stuck
            queued = [j for j in queued if not alive(j)]
            for job, cause in lost:  # nothing can wake it: put the item back, no ask
                reason = f"requeued: {cause}, so this job had nothing to wait for"
                abort_job(root, job, True, reason)
                log_stop(root, job["id"], "stall", reason, auto=True)
                requeued.append(job["id"])
            for job in queued:  # the fix is known: a fresh start takes the queue lock again once it is free
                name = next(n for r, n in QUEUE_NAMES.items() if job["reason"].startswith(r))
                job.update(stalled=True, updatedAt=now(), reason=f"{STALL}waited on the {name} queue "
                           f"for over {QUEUE_WAIT_HOURS} h with no live session")
                log_stop(root, job["id"], "stall", job["reason"], auto=True)
                roadmap_stall_locked(root, job)
                flagged.append(job["id"])
            if not flagged and not requeued and not cleared:
                raise _Gone
    except _Gone:
        pass
    return flagged  # no sound: a stall is not a human stop, serve.py resumes it


# --- roadmap.md: ordered phases of bigboy/standard steps; the orchestrator's resume doc ---
ROADMAP_STEP_RE = re.compile(r"^- \[(?P<status>[ ~x!])\] S(?P<n>\d+) (?P<kind>bigboy|standard)"
                             r"(?: (?P<job>\d{3,}-[a-z0-9-]+))?: (?P<request>.*)$")
ROADMAP_PHASE_RE = re.compile(r"^## P(\d+) (.+)$")
ROADMAP_BOX = {" ": "todo", "~": "running", "x": "done", "!": "stopped"}
ROADMAP_STATUS_BOX = {v: k for k, v in ROADMAP_BOX.items()}
ROADMAP_KINDS = ("bigboy", "standard")


def parse_roadmap(lines):
    """The parsed roadmap; each phase and step remembers its line index. SystemExit names a malformed line."""
    first = next((i for i, line in enumerate(lines) if line.strip()), 0)
    m = re.match(r"^ROADMAP: (.*\S)", lines[first].strip() if lines else "")
    if not m:
        raise SystemExit(f"roadmap.md line {first + 1}: first line must be 'ROADMAP: <name>'")
    rm, phase = {"name": m.group(1), "phases": []}, None
    for i, line in enumerate(lines):
        if line.startswith("## "):
            pm = ROADMAP_PHASE_RE.match(line)
            phase = pm and {"n": int(pm.group(1)), "title": pm.group(2).strip(), "line": i, "steps": []}
            if phase:
                rm["phases"].append(phase)
        elif phase is not None and line.strip():
            if not (sm := ROADMAP_STEP_RE.match(line)):
                raise SystemExit(f"roadmap.md line {i + 1}: not a step "
                                 f"'- [ |~|x|!] S<n> <bigboy|standard>[ <job-id>]: <request>': {line[:80]!r}")
            phase["steps"].append({"n": int(sm["n"]), "kind": sm["kind"], "job": sm["job"],
                                   "status": ROADMAP_BOX[sm["status"]], "request": sm["request"].strip(), "line": i})
    return rm


def read_roadmap(root):
    """(lines, roadmap), or None when roadmap.md is missing. Split on \\n so writing the lines back is byte-exact."""
    path = Path(root) / "roadmap.md"
    if not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8").split("\n")
    return lines, parse_roadmap(lines)


def write_roadmap(root, lines):
    path = Path(root) / "roadmap.md"
    tmp = path.with_name("roadmap.md.tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, path)


def roadmap_steps(rm):
    return [(ph, st) for ph in rm["phases"] for st in ph["steps"]]


def roadmap_next_step(rm):
    """The first todo step as {p, s, kind, request}, or None."""
    return next(({"p": ph["n"], "s": st["n"], "kind": st["kind"], "request": st["request"]}
                 for ph, st in roadmap_steps(rm) if st["status"] == "todo"), None)


def roadmap_show(root):
    """The roadmap for the orchestrator, serve.py and the dashboard, or None when there is no roadmap.md."""
    got = read_roadmap(root)
    if got is None:
        return None
    rm, steps = got[1], roadmap_steps(got[1])
    cur = next(((ph, st) for ph, st in steps if st["status"] in ("running", "stopped")), None) \
        or next(((ph, st) for ph, st in steps if st["status"] == "todo"), None)
    blocker = None
    if cur and cur[1]["job"]:
        job_id, jobs = cur[1]["job"], read_board(root)["jobs"]
        stopped = lambda j: j.get("stage") == "needs-human" or j.get("paused") or stalled(j)
        hit = next((j for j in jobs if j.get("id") == job_id and stopped(j)), None) \
            or next((j for j in jobs if j.get("parent") == job_id and stopped(j)), None)
        blocker = hit and {"job": hit["id"], "reason": hit.get("reason") or ""}
    return {"name": rm["name"],
            "phases": [{"n": ph["n"], "title": ph["title"],
                        "steps": [{k: st[k] for k in ("n", "kind", "job", "status", "request")} for st in ph["steps"]]}
                       for ph in rm["phases"]],
            "current": cur and {"p": cur[0]["n"], "s": cur[1]["n"]}, "next": roadmap_next_step(rm), "blocker": blocker}


def format_step(st):
    box = ROADMAP_STATUS_BOX[st["status"]]
    return f"- [{box}] S{st['n']} {st['kind']}" + (f" {st['job']}" if st["job"] else "") + f": {st['request']}"


def roadmap_log(lines, p, s, event):
    """Append one log line at the end of ## Log, creating the section at the end of the file when missing."""
    entry = f"- {datetime.now().strftime('%Y-%m-%d %H:%M')} P{p} S{s} {clean(event, ITEM_MAX)}"
    head = next((i for i, line in enumerate(lines) if line.rstrip() == "## Log"), None)
    if head is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines.extend(["", "## Log", entry, ""])
        return
    end = next((i for i in range(head + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    while end > head + 1 and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, entry)


def roadmap_locked(root):
    """(lines, roadmap) under the caller's lock; SystemExit when there is no roadmap.md."""
    got = read_roadmap(root)
    if got is None:
        raise SystemExit(f"no roadmap.md in {root}")
    return got


def roadmap_job_step(rm, job_id):
    return next(((ph, st) for ph, st in roadmap_steps(rm) if st["job"] == job_id), None)


def cmd_roadmap_link(root, p, s, job_id):
    """Write job_id into step P/S and mark it running (also resumes a stopped step)."""
    check_id(job_id)
    with locked_board(root):
        lines, rm = roadmap_locked(root)
        st = next((st for ph, st in roadmap_steps(rm) if ph["n"] == p and st["n"] == s), None)
        if st is None:
            raise SystemExit(f"roadmap.md has no step P{p} S{s}")
        st.update(job=job_id, status="running")
        lines[st["line"]] = format_step(st)
        roadmap_log(lines, p, s, f"started: {job_id}")
        write_roadmap(root, lines)


ROADMAP_GATE_FMT = "Wait for roadmap step: {} (Later of {})"


def close_step_gate(root, request):
    """Under the caller's board lock: close (`- [x]`) the first open gate item `roadmap-insert --later-of` filed for the
    step with this request, so its dependents release. Nothing changes when there is none."""
    lines, items = read_backlog(root)
    head = ROADMAP_GATE_FMT.format(request, "").removesuffix(")")
    gate = next((i for i in items if not i["done"] and i["text"].startswith(head)), None)
    if gate:
        gate["done"] = True
        lines[gate["line"]] = format_item(gate)
        write_backlog(root, lines)


def cmd_roadmap_next(root, job_id):
    """Mark job_id's step done and return the next todo step. A job in no step (or no roadmap.md) changes nothing.
    Cool-down holds the next step: the step stays running and None is returned; Roadmap resume marks it done later."""
    if cooling_down() or not (Path(root) / "roadmap.md").is_file():
        return None
    with locked_board(root):
        lines, rm = roadmap_locked(root)
        hit = roadmap_job_step(rm, job_id)
        if hit is None:
            return None
        ph, st = hit
        st["status"] = "done"
        lines[st["line"]] = format_step(st)
        roadmap_log(lines, ph["n"], st["n"], f"done: {job_id}")
        write_roadmap(root, lines)
        close_step_gate(root, st["request"])
        return roadmap_next_step(parse_roadmap(lines))


def cmd_roadmap_insert(root, p, after, kind, request, later_of=None):
    """Add a todo step S<after+1> to phase P and renumber the later steps of that phase by position.
    later_of (a job id): when the backlog item claimed by that job has open dependents, the same lock also files a gate
    item `Wait for roadmap step: <request> (Later of <job id>)` and adds its {#id} to their {needs}; cmd_roadmap_next
    closes it when the step is done. Every check runs before any write."""
    check_item_length(request or "")
    request = clean(request, ITEM_MAX)
    if kind not in ROADMAP_KINDS:
        raise SystemExit(f"bad kind {kind!r}; allowed: {', '.join(ROADMAP_KINDS)}")
    if not request:
        raise SystemExit("roadmap step request is empty")
    with locked_board(root):
        lines, rm = roadmap_locked(root)
        ph = next((ph for ph in rm["phases"] if ph["n"] == p), None)
        if ph is None:
            raise SystemExit(f"roadmap.md has no phase P{p}")
        steps = ph["steps"]
        if not 0 <= after <= len(steps):
            raise SystemExit(f"roadmap.md P{p} has {len(steps)} steps; cannot insert after S{after}")
        for st in steps[after:]:
            st["n"] += 1
            lines[st["line"]] = format_step(st)
        at = steps[after - 1]["line"] + 1 if after else steps[0]["line"] if steps else ph["line"] + 1
        new = {"n": after + 1, "kind": kind, "job": None, "status": "todo", "request": request}
        gate = None
        if later_of:
            b_lines, b_items = read_backlog(root)
            own = next((i["id"] for i in b_items if i["job"] == later_of and i["id"]), None)
            deps = [d for d in b_items if own and not d["done"] and own in d["needs"]]
            if deps:
                gate_text = ROADMAP_GATE_FMT.format(request, later_of) + " - close it by hand"
                check_item_length(gate_text)
                gate_id = new_item_id(b_items)
                gate = {"done": False, "points": None, "priority": None, "text": gate_text, "job": None, "why": None,
                        "setup": ["roadmap step done"], "by": None, "id": gate_id}
        lines.insert(at, format_step(new))
        roadmap_log(lines, p, after + 1, f"inserted: {request}")
        write_roadmap(root, lines)
        if gate:
            for d in deps:
                d["needs"] = d["needs"] + [gate_id]
                b_lines[d["line"]] = format_item(d)
            b_lines.append(format_item(gate))
            write_backlog(root, b_lines)
    return {"p": p, "s": after + 1, "kind": kind, "request": request}


def roadmap_stop_locked(root, job_id, reason, parent=None):
    """Under the caller's board lock: mark the step of job_id (else of parent) stopped and log the reason.
    False, changing nothing, when there is no roadmap.md, no such step, or the step is done.
    SystemExit when roadmap.md is malformed."""
    got = read_roadmap(root)
    if got is None:
        return False
    lines, rm = got
    hit = roadmap_job_step(rm, job_id) or (parent and roadmap_job_step(rm, parent))
    if not hit or hit[1]["status"] == "done":
        return False
    ph, st = hit
    st["status"] = "stopped"
    lines[st["line"]] = format_step(st)
    roadmap_log(lines, ph["n"], st["n"], f"stopped: {reason}")
    write_roadmap(root, lines)
    return True


def roadmap_stall_locked(root, job):
    """A stalled job (just flagged `stalled` in its stage) stops its roadmap step; a roadmap problem never undoes the
    flag."""
    try:
        roadmap_stop_locked(root, job["id"], f"{job['id']} {job['reason']}", job.get("parent"))
    except SystemExit as e:
        print(f"watchdog: roadmap: {e}", file=sys.stderr, flush=True)


def cmd_roadmap_stop(root, job_id, reason):
    """Mark job_id's step stopped (needs a human) and log the reason."""
    with locked_board(root):
        lines, rm = roadmap_locked(root)
        if roadmap_job_step(rm, job_id) is None:
            raise SystemExit(f"job {job_id!r} is in no roadmap.md step")
        roadmap_stop_locked(root, job_id, reason)


KEEP_PORTS = (3001, 8765)  # Trevor's prod-env dev port and serve.py itself: never stopped


def listeners() -> list[tuple[int, int, str]]:
    """(pid, port, realpath cwd) of every listening TCP socket this user owns: one lsof for the sockets, one for their
    cwds. lsof missing, failing or timing out (5 s) gives [], so nothing is killed."""
    def lsof(*args):
        out = subprocess.run(["lsof", *args], capture_output=True, text=True, timeout=5)
        if out.returncode:
            raise OSError(out.stderr.strip())
        return out.stdout.splitlines()
    try:
        ports, pid = [], None
        for line in lsof("-nP", "-iTCP", "-sTCP:LISTEN", "-Fpn"):
            if line[:1] == "p":
                pid = int(line[1:])
            elif line[:1] == "n" and pid is not None and (pid, int(line.rsplit(":", 1)[1])) not in ports:
                ports.append((pid, int(line.rsplit(":", 1)[1])))
        if not ports:
            return []
        cwds, pid = {}, None
        for line in lsof("-a", "-d", "cwd", "-Fpn", "-p", ",".join(str(p) for p in dict.fromkeys(p for p, _ in ports))):
            if line[:1] == "p":
                pid = int(line[1:])
            elif line[:1] == "n" and pid is not None:
                cwds[pid] = os.path.realpath(line[1:])
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return [(p, port, cwds[p]) for p, port in ports if p in cwds]


LOCAL_DB_HOSTS = ("localhost", "127.0.0.1", "::1")
COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")


def port_open(host: str, port: int) -> bool:
    """True when a TCP connect to host:port succeeds within 2 s."""
    try:
        socket.create_connection((host, port), timeout=2).close()
        return True
    except OSError:
        return False


def start_local_db(cwd=None, sleep=time.sleep) -> str | None:
    """Start the local database: `brew services start` the first postgres* service `brew services list` names, else
    `npm run db:up` when cwd's package.json has that script (when it fails, the compose path below still runs), else
    `docker compose up -d` when cwd (default the current folder) holds a compose file, after waiting up to 120 s for
    Docker (`open -a Docker`, then `docker info` every 5 s). Returns None when the start command succeeded, else the
    reason; never raises."""
    def run(*argv):
        return subprocess.run(list(argv), capture_output=True, text=True, timeout=120)
    try:
        listed = run("brew", "services", "list").stdout.splitlines()[1:]
        name = next((ln.split()[0] for ln in listed if ln.split() and ln.split()[0].startswith("postgres")), None)
    except (OSError, subprocess.SubprocessError):
        name = None
    try:
        if name:
            r = run("brew", "services", "start", name)
            return None if r.returncode == 0 else f"brew services start {name} exited {r.returncode}: {r.stderr.strip()}"
        try:
            has_script = "db:up" in (json.loads((Path(cwd or ".") / "package.json").read_text()).get("scripts") or {})
        except (OSError, ValueError, AttributeError):
            has_script = False
        npm_failed = None
        if has_script:  # the project's own script knows its compose file and port
            r = subprocess.run(["npm", "run", "db:up"], capture_output=True, text=True, timeout=300, cwd=cwd)
            if r.returncode == 0:
                return None
            npm_failed = f"npm run db:up exited {r.returncode}: {r.stderr.strip()}"  # fall through to compose
        if not any((Path(cwd or ".") / f).exists() for f in COMPOSE_FILES):
            return npm_failed or "no postgres brew service and no compose file"
        if run("docker", "info").returncode != 0:
            run("open", "-a", "Docker")
            for _ in range(24):
                sleep(5)
                if run("docker", "info").returncode == 0:
                    break
            else:
                return "Docker did not start within 120 s"
        r = subprocess.run(["docker", "compose", "up", "-d"], capture_output=True, text=True, timeout=300, cwd=cwd)
        return None if r.returncode == 0 else f"docker compose up -d exited {r.returncode}: {r.stderr.strip()}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"database start failed: {e}"


ENV_LINE_RE = re.compile(r"(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)")


def env_values(text) -> dict:
    """The KEY=value pairs of dotenv text: blank lines, `#` comments and lines with no `=` or a key that is not a plain
    name are skipped, an `export ` prefix is dropped, the value is trimmed and one pair of matching quotes around it is
    stripped. A key set twice keeps its last value. cloud_runner.read_env/write_env, db_up and serve.py reply_tick
    all read dotenv files through it (job 2054). Values are never printed."""
    out = {}
    for line in text.splitlines():
        m = ENV_LINE_RE.fullmatch(line.strip())
        if not m:
            continue
        value = m.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[m.group(1)] = value
    return out


def db_up(env_file, wait=120, start=None, probe=None, sleep=None) -> dict:
    """The Check gate's database probe. Reads DATABASE_URL (quotes stripped) from env_file and TCP-probes its host:port
    (5432 when the URL has none). Open: {"up": true, "started": false}. Refused on a LOCAL_DB_HOSTS host: call start
    (default start_local_db in env_file's folder) once, re-probe every 5 s for up to wait seconds, and return {"up", "started": true}, plus
    "error" when the start failed. A missing file, a missing or unparsable URL, or a non-local host returns
    {"up": null, "skipped": reason} and starts nothing."""
    probe, sleep = probe or port_open, sleep or time.sleep
    try:
        text = Path(env_file).read_text()
    except (OSError, UnicodeDecodeError):
        return {"up": None, "skipped": f"no readable env file {env_file}"}
    url = env_values(text).get("DATABASE_URL")
    if not url:
        return {"up": None, "skipped": "no DATABASE_URL"}
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port or 5432
    except ValueError:
        host = None
    if not host:
        return {"up": None, "skipped": "DATABASE_URL has no parsable host:port"}
    if host not in LOCAL_DB_HOSTS:
        return {"up": None, "skipped": f"{host} is not a local host"}
    if probe(host, port):
        return {"up": True, "started": False}
    try:
        error = start() if start else start_local_db(cwd=Path(env_file).parent)  # compose file sits beside env_file
    except Exception as e:  # a starter failure is reported, never raised
        error = f"database start failed: {e}"
    up = False
    for _ in range(max(1, int(wait // 5))):
        sleep(5)
        if probe(host, port):
            up = True
            break
    return {"up": up, "started": True, **({"error": error} if error and not up else {})}


def pid_gone(pid) -> bool:
    """True when no process has pid (os.kill signal 0 finds none); a pid that is not ours (PermissionError) is alive."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        pass
    return False


def term_kill(pids, wait) -> list[int]:
    """SIGTERM each pid, then, with wait > 0, SIGKILL each one still alive after polling every 0.25 s for wait
    seconds; a pid gone or not ours (ProcessLookupError, PermissionError) is skipped. Returns the pids sent SIGTERM.
    The stop loop stop_worktree_servers and serve.py's e2e stops share."""
    killed = []
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
            killed.append(pid)
        except (ProcessLookupError, PermissionError):
            pass
    alive = list(killed)
    for _ in range(int(wait / 0.25)):
        if not alive:
            break
        time.sleep(0.25)
        alive = [pid for pid in alive if not pid_gone(pid)]
    for pid in alive if wait > 0 else []:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return killed


def stop_worktree_servers(repo: Path, wt: str | None, listening=None, wait: float = 0.0,
                          job_id: str | None = None) -> list[int]:
    """SIGTERM every listener whose cwd is the job worktree wt, its wt + "-base" sibling (the Check gate's base copy)
    or, with job_id, /tmp/scrum-base-<job_id> (the Review BASE copy), or a path under one; returns the pids signalled,
    in order. wt must sit strictly inside <repo>/.claude/worktrees/, else nothing is read or signalled (a main-checkout
    job never loses Trevor's own server); it need not exist, so a removed worktree's servers still stop. Never a pid
    that also listens on a KEEP_PORTS port, never this process. listening defaults to listeners(). With wait > 0,
    each pid still alive after polling every 0.25 s for wait seconds gets SIGKILL: a wedged Node event loop may never
    run its SIGTERM handler."""
    if not wt:
        return []
    base = os.path.realpath(Path(repo) / ".claude" / "worktrees") + os.sep
    wt = os.path.realpath(wt)
    if not wt.startswith(base):
        return []
    roots = [wt, wt + "-base"]
    if isinstance(job_id, str) and job_id and os.sep not in job_id:
        roots.append(os.path.join(os.path.realpath("/tmp"), f"scrum-base-{job_id}"))
    listening = listeners() if listening is None else listening
    keep = {pid for pid, port, _ in listening if port in KEEP_PORTS} | {os.getpid()}
    pids = []
    for pid, _, cwd in listening:
        if pid in keep or pid in pids or not any(cwd == r or cwd.startswith(r + os.sep) for r in roots):
            continue
        pids.append(pid)
    return term_kill(pids, wait)


NEXT_DIR_RE = re.compile(r"^\.next-[^/]+$")


def _tsconfig_only_next_includes(wt: Path) -> bool:
    """True when `git diff` of tsconfig.json adds only .next- include entries (a comma moved onto the line above one
    counts as that line unchanged) and removes nothing else."""
    out = _git(wt, "diff", "-U0", "--", "tsconfig.json").decode(errors="replace")
    add = [l[1:] for l in out.splitlines() if l.startswith("+") and not l.startswith("+++")]
    rem = [l[1:] for l in out.splitlines() if l.startswith("-") and not l.startswith("---")]
    bare = lambda l: l.strip().rstrip(",")
    rem_set, add_set = {bare(l) for l in rem}, {bare(l) for l in add}
    return bool(add) and all(".next-" in l or bare(l) in rem_set for l in add) and all(bare(l) in add_set for l in rem)


def _dir_in_use(path: Path) -> bool:
    """True when a running process has a file open under path (lsof); an lsof that cannot run counts as in use."""
    try:
        r = subprocess.run(["lsof", "-t", "+D", str(path)], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(r.stdout.strip())


def cmd_review_clean(wt, in_use=None) -> dict:
    """Review's clean-up once every reviewer finished (lanes/review.md): a reviewer's dev server leaves a tsconfig.json
    include edit and .next-* folders in the job worktree. Restores tsconfig.json only when its diff adds nothing but
    .next- include entries; removes untracked .next-* folders at the worktree root that no process uses; every other
    uncommitted file is left alone and listed under "kept"."""
    in_use = _dir_in_use if in_use is None else in_use
    res = {"restored": [], "removed": [], "kept": []}
    if not wt or not Path(wt).is_dir():
        return res
    wt = Path(wt)
    status = _git(wt, "status", "--porcelain").decode(errors="replace").splitlines()
    for line in status:
        code, name = line[:2], line[3:].strip('"')
        if name == "tsconfig.json" and code.strip() == "M" and _tsconfig_only_next_includes(wt):
            _git(wt, "restore", "--", "tsconfig.json")
            res["restored"].append(name)
        elif code == "??" and NEXT_DIR_RE.match(name.rstrip("/")) and (wt / name).is_dir() and not (wt / name).is_symlink():
            if in_use(wt / name):
                res["kept"].append(name + " (in use)")
            else:
                shutil.rmtree(wt / name)
                res["removed"].append(name)
        else:
            res["kept"].append(name)
    return res


NPM_INSTALL_RE = re.compile(r"^npm (ci|install)( |$)")
NODE_CACHE_KEEP = 2
SHELL_OP_RE = re.compile(r"&&|\|\||[;|]")
LOCAL_DEP_RE = re.compile(r"^(file|link):")


def _node_version(env=None) -> str:
    """The `node --version` text ('' when node is missing): part of the cache key, since native modules built by one node
    major fail under another."""
    try:
        r = subprocess.run(["node", "--version"], capture_output=True, text=True, env=env, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _cache_unsafe(pkg_path: Path) -> bool:
    """True when package.json cannot be installed once and cloned: unreadable, root preinstall/install hooks, workspaces,
    or a file:/link: dependency (each depends on the target's own tree, which the cache fill does not have)."""
    try:
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not isinstance(pkg, dict):
        return True
    scripts = pkg.get("scripts")
    if isinstance(scripts, dict) and any(k in scripts for k in ("preinstall", "install")):
        return True
    if pkg.get("workspaces"):
        return True
    for field in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        deps = pkg.get(field)
        if isinstance(deps, dict) and any(isinstance(v, str) and LOCAL_DEP_RE.match(v.strip()) for v in deps.values()):
            return True
    return False


def node_cache_root() -> Path:
    """Job 2549: where `install` keeps one shared npm install per project and lockfile sha. `$SCRUM_NODE_CACHE` when set,
    else under the real user's home from `pwd` (never `$HOME`), so review.md's isolated `HOME="$T"` still finds it."""
    if env := os.environ.get("SCRUM_NODE_CACHE"):
        return Path(env)
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cache" / "trevskills-scrum" / "node_modules"


def prune_node_cache(project_dir: Path, keep: int = NODE_CACHE_KEEP) -> None:
    """Keep only the `keep` most recently used `<sha>` keys under one project's cache dir (a hit refreshes its key's
    mtime). Dot entries (`.lock`, a `.fill-*` temp dir) are never keys. The caller holds the project lock."""
    keys = sorted((p for p in Path(project_dir).iterdir() if p.is_dir() and not p.name.startswith(".")),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for old in keys[keep:]:
        shutil.rmtree(old)


def _install_log(project, target, mode, rc) -> None:
    """One tab-separated row (time, project, target, mode, rc) in `<cache root>/install.log`; `install-report` reads it."""
    try:
        cache = node_cache_root()
        cache.mkdir(parents=True, exist_ok=True)
        with open(cache / "install.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}\t{project}\t{target}\t{mode}\t{rc}\n")
    except OSError as e:
        print(f"install: log not written: {e}", file=sys.stderr)


def _remove_node_modules(nm: Path) -> None:
    if nm.is_symlink() or nm.is_file():
        nm.unlink()
    elif nm.exists():
        shutil.rmtree(nm)


def _fill_node_cache(proj: Path, key: Path, target: Path, install: str, env) -> int:
    """Under the project lock: fill `key` once from target's package.json (root `scripts` removed), package-lock.json
    and .npmrc in a `.fill-*` temp dir (Install with --ignore-scripts, then `npm rebuild` for dependency install
    scripts), renamed to `key` only when both exit 0. A hit refreshes the key's mtime. Returns 0, or the Install step's failing
    code; a failing `npm rebuild` raises OSError (cmd_install then falls back to the plain Install)."""
    if (key / "node_modules").is_dir() and not (key / "node_modules").is_symlink():
        os.utime(key)
        return 0
    tmp = Path(tempfile.mkdtemp(prefix=".fill-", dir=proj))
    try:
        pkg = json.loads((target / "package.json").read_text(encoding="utf-8"))
        if isinstance(pkg, dict):
            pkg.pop("scripts", None)
        (tmp / "package.json").write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")
        shutil.copyfile(target / "package-lock.json", tmp / "package-lock.json")
        if (target / ".npmrc").is_file():
            shutil.copyfile(target / ".npmrc", tmp / ".npmrc")
        for cmd, shell in ((f"{install} --ignore-scripts", True), (["npm", "rebuild"], False)):
            rc = subprocess.run(cmd, shell=shell, cwd=tmp, env=env).returncode
            if rc != 0:
                if cmd == ["npm", "rebuild"]:  # optional native builds can fail; plain Install only warns
                    raise OSError(f"npm rebuild exited {rc}")
                return rc
        (tmp / "node_modules").mkdir(exist_ok=True)  # `npm ci` with no dependencies writes none; empty is still a fill
        if key.exists():  # a key dir with no node_modules is no hit; the whole fill replaces it
            shutil.rmtree(key)
        os.rename(tmp, key)
        prune_node_cache(proj)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_install(root: Path, target: Path, home: str | None = None) -> int:
    """Job 2549: run project.md `Install` in `target`. An `npm ci`/`npm install` with a package-lock.json fills (once per
    lockfile sha plus node version, under `<cache root>/<project>/.lock`) a shared install and APFS-clones it (`cp -cR`) into
    `target/node_modules`, replacing any there, then runs the root postinstall and prepare scripts in `target`. A failed
    clone or cache step falls back to the Install in `target`; so does an Install with a shell operator, and a package.json
    with root preinstall/install scripts, workspaces or file:/link: dependencies (never cached). Any other Install runs in `target` unchanged; `none` or
    empty runs nothing. `home` sets HOME, CLAUDE_HOME and CODEX_HOME for the npm subprocesses only. Returns the exit code."""
    target = Path(target).resolve()
    try:
        text = (Path(root) / "project.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    install = project_value(text, "Install").strip().strip("`").strip()
    install = re.sub(r"\s+\([^()]*\)$", "", install)  # a trailing `(note)` is a comment, never part of the command
    if not install or install == "none":
        return 0
    env = None
    if home:
        env = {**os.environ, "HOME": home, "CLAUDE_HOME": str(Path(home) / ".claude"),
               "CODEX_HOME": str(Path(home) / ".codex")}
    lock_file = target / "package-lock.json"
    if (not NPM_INSTALL_RE.match(install) or SHELL_OP_RE.search(install) or not lock_file.is_file()
            or _cache_unsafe(target / "package.json")):
        return subprocess.run(install, shell=True, cwd=target, env=env).returncode
    project = Path(root).resolve().parent.name
    nm = target / "node_modules"
    mode = "fill"
    try:
        proj = node_cache_root() / project
        proj.mkdir(parents=True, exist_ok=True)
        key = proj / hashlib.sha256(lock_file.read_bytes() + b"\0" + _node_version(env).encode()).hexdigest()
        with open(proj / ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            if (key / "node_modules").is_dir():
                mode = "clone"
            rc = _fill_node_cache(proj, key, target, install, env)
        if rc != 0:
            _install_log(project, target, mode, rc)
            return rc
        _remove_node_modules(nm)
        cp = subprocess.run(["cp", "-cR", "--", str(key / "node_modules"), str(nm)])
        if cp.returncode != 0:
            raise OSError(f"cp -c exited {cp.returncode}")
    except OSError as e:
        print(f"install: fallback, {e}")
        try:
            _remove_node_modules(nm)
        except OSError as e2:
            print(f"install: could not remove {nm}: {e2}", file=sys.stderr)
        rc = subprocess.run(install, shell=True, cwd=target, env=env).returncode
        _install_log(project, target, "fallback", rc)
        return rc
    rc = 0
    for script in ("postinstall", "prepare"):
        r = subprocess.run(["npm", "run", script, "--if-present"], cwd=target, env=env).returncode
        rc = rc or r
    _install_log(project, target, mode, rc)
    return rc


def cmd_install_report(project: str) -> int:
    """Job 2549's live check: 75 when `install.log` has no row for `project` yet; 0 when its newest row is a `clone` or
    `fill` with rc 0 whose target's node_modules is a real directory (or the target is gone); else 1."""
    try:
        lines = (node_cache_root() / "install.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    rows = [r for r in (line.split("\t") for line in lines) if len(r) == 5 and r[1] == project]
    if not rows:
        print(f"install-report: no install logged for {project} yet")
        return 75
    _, _, target, mode, rc = rows[-1]
    t = Path(target)
    nm = t / "node_modules"
    ok = mode in ("clone", "fill") and rc == "0" and (not t.exists() or (nm.is_dir() and not nm.is_symlink()))
    print(f"install-report: {project} {mode} rc={rc} {target}: {'ok' if ok else 'not ok'}")
    return 0 if ok else 1


def require_scrum_dir(d: Path) -> Path:
    """Refuse a git checkout root: .board.lock and runs/ would land in the repo (a worktree has a .git file)."""
    if (d / ".git").exists():
        raise SystemExit(f"--dir must be the project's scrum/ folder, not the repo root: {d}")
    return d


def _simple_reads():
    """(lanes/simple.md, the command printing SKILL.md's Merge steps 1-2, the one printing its Headless sessions block):
    what a slim simple session loads in place of SKILL.md."""
    skill = shlex.quote(str(LANE_DIR.parent / "SKILL.md"))
    merge = f"awk '/^## Merge/{{f=1}} f&&/^Read .*lanes\\/merge\\.md/{{exit}} f' {skill}"  # Merge steps 1-2, found by heading
    headless = f"grep '^\\*\\*Headless sessions block\\.\\*\\*' {skill}"  # the paragraph simple.md step 3 waits on a background check by
    return LANE_DIR / "simple.md", merge, headless


def simple_resume_prompt(root, job) -> str:
    """Job 3127: the prompt a note-less `resume` of a lane `simple` job runs, loading what simple_prompt loads instead of
    SKILL.md, then simple.md's **Resume** paragraph. Only the states that paragraph covers get it: a held (stalled,
    paused or limit-held) job with a worktree and base in build, check or merging, or in spec with a `pr`. Any other
    resume (an answered question, a deploying or unbuilt spec stall, a BigBoy child) keeps the plain
    `/trevskills-scrum resume <id>`."""
    job_id, stage, base = job.get("id"), job.get("stage"), job.get("base")
    plain = f"/trevskills-scrum resume {job_id}"
    held = (job.get("stalled") or job.get("paused") or job.get("limitResetAt")
            or str(job.get("reason") or "").startswith("stalled in "))
    covered = stage in ("build", "check", "merging") or (stage == "spec" and job.get("pr"))
    if job.get("lane") != "simple" or not (held and covered and job.get("worktree") and base):
        return plain
    try:
        if job.get("parent") and find(read_board(root), job["parent"]).get("lane") != "runall":
            return plain
    except (SystemExit, OSError, ValueError, KeyError):
        return plain
    lane, merge, headless = _simple_reads()
    root = os.path.abspath(root)
    defs = (f"REPO={shlex.quote(str(Path(root).parent))}; F={shlex.quote(root)}; ID={job_id}; "
            f"WT={shlex.quote(job['worktree'])}; BASE={shlex.quote(base)}; "
            f"DEFAULT={shlex.quote(base.removeprefix('origin/'))}; "
            f"B() {{ python3 {shlex.quote(str(Path(__file__).resolve()))} --dir \"$F\" \"$@\"; }}")
    return (f"Slim simple session for /trevskills-scrum resume {job_id} (a stalled simple-lane job in stage {stage}). "
            f"Do not invoke the trevskills-scrum skill and never read SKILL.md. In your first message make these three "
            f"Bash calls together (one call each, so no output passes the 30,000-character preview cut), each starting "
            f"with `{defs}; `: (1) `cat {shlex.quote(str(lane))}`; (2) `{merge}`; (3) `{headless}`. (2) prints SKILL.md's "
            f"`## Merge` steps 1-2, which Merge needs; (3) prints its Headless sessions block, which says how to wait on "
            f"a background check without ending the turn. If any of the three prints nothing, run the plain "
            f"`/trevskills-scrum resume {job_id}` command instead, by invoking the trevskills-scrum skill with the "
            f"argument `resume {job_id}`. Otherwise run `B set --unpause $ID stage={stage} reason=` (before any other "
            f"write; if it is refused, stop), then run the **Resume** paragraph of {lane} for job {job_id}, reading no "
            f"other lane or SKILL file except as that lane says.")


def simple_prompt(root, job) -> str:
    """Job 1869, moved here by job 1927: the prompt a `start` of a board job runs. A job that _simple_verdict calls fit
    (no parent or a Run-all parent, simple_read() found its anchors, not an ops job) gets a slim prompt that loads
    lanes/simple.md and only the read parts, not the whole SKILL.md every Bash turn would re-read. It runs `B simple-fit`
    itself (writes simple-fit.json) and falls back to the full /trevskills-scrum command when that says fit: false.
    Any job that is not fit, or whose files cannot be read, gets the plain `/trevskills-scrum start <id>`. A task job
    (job_lane task, the Lilguy lane, job 2976) gets task_prompt, which loads lanes/task.md only."""
    job_id = job.get("id")
    plain = f"/trevskills-scrum start {job_id}"
    if job_lane(root, job) == "task":
        return task_prompt(root, job_id)
    try:
        jobs = read_board(root)["jobs"]
        parent = next((j for j in jobs if j["id"] == job.get("parent")), None) if job.get("parent") else None
        if job.get("parent") and (parent is None or parent.get("lane") != "runall"):
            return plain
        feature = (Path(root) / "jobs" / job_id / "feature.md").read_text(encoding="utf-8", errors="replace")
        if ops_kind(feature) or job.get("kind") in ("ops-data", "ops-content"):
            return plain  # New job step 1d (Ops route) runs in the full skill, never the simple build flow
        read = simple_read()
        if not read or not _simple_verdict(root, job_id)["fit"]:
            return plain
    except (SystemExit, OSError, ValueError, KeyError):
        return plain
    lane, merge, headless = _simple_reads()
    boardpy = Path(__file__).resolve()
    root = os.path.abspath(root)  # job 1944: the session runs in root.parent, so a relative --dir must not reach $F (abspath keeps symlinks)
    defs = (f"REPO={shlex.quote(str(Path(root).parent))}; F={shlex.quote(root)}; ID={job_id}; "
            f"B() {{ python3 {shlex.quote(str(boardpy))} --dir \"$F\" \"$@\"; }}")
    return (f"Slim simple session for /trevskills-scrum start {job_id}. Do not invoke the trevskills-scrum skill and never read SKILL.md "
            f"(about 60k tokens re-read every turn). In your first message make these five Bash calls together (one call each, "
            f"so no output passes the 30,000-character preview cut), each starting with `{defs}; `: "
            f"(1) `B simple-fit $ID`; (2) `cat {shlex.quote(str(lane))}`; (3) `{read}`; (4) `{merge}`; (5) `{headless}`. "
            f"The read command's New job steps set WT, BASE and DEFAULT (derive them as those steps say); the awk prints "
            f"SKILL.md's `## Merge` steps 1-2 (gh precondition, clean worktree, Schema guard, Main checkout guard, "
            f"`B set $ID stage=merging`, push), which Merge needs and the lane's merge.md read does not hold; (5) prints SKILL.md's "
            f"Headless sessions block, which says how to wait on the background check without ending the turn. "
            f"When B simple-fit prints fit: true, follow the Simple scrum lane in {lane} for job {job_id} (the job is already "
            f"claimed and its feature.md written: begin at its step 1), reading no other lane or SKILL file except as "
            f"that lane says. When it prints fit: false, run the plain `/trevskills-scrum start {job_id}` command "
            f"as your prompt would have been, by invoking the trevskills-scrum skill with the argument `start {job_id}`.")


def task_prompt(root, job_id) -> str:
    """Job 2976: the slim prompt a Lilguy lane (lane task) job's `start` runs: lanes/task.md only, never SKILL.md."""
    lane = LANE_DIR / "task.md"
    root = os.path.abspath(root)
    defs = (f"REPO={shlex.quote(str(Path(root).parent))}; F={shlex.quote(root)}; ID={job_id}; "
            f"B() {{ python3 {shlex.quote(str(Path(__file__).resolve()))} --dir \"$F\" \"$@\"; }}")
    return (f"Lilguy lane session for /trevskills-scrum start {job_id}. Do not invoke the trevskills-scrum skill and never "
            f"read SKILL.md. Every Bash call that runs B starts with `{defs}; `. First run `cat {shlex.quote(str(lane))}`, "
            f"then follow the Lilguy lane in it for job {job_id} (the job is already claimed and its feature.md written: "
            f"begin at its step 1), reading no other lane or SKILL file except as that lane says.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", type=Path, default=Path("scrum"))
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("title")
    n.add_argument("--id")
    n.add_argument("--by", choices=STARTED_BY, default="hand")
    s = sub.add_parser("set")
    s.add_argument("--unpause", action="store_true")
    s.add_argument("id")
    s.add_argument("pairs", nargs="+")
    sub.add_parser("sync").add_argument("id")
    sub.add_parser("raise-red").add_argument("id")
    ak = sub.add_parser("ask")
    ak.add_argument("id")
    ak.add_argument("question")
    ak.add_argument("--a", required=True, metavar="LABEL=COMMAND")
    ak.add_argument("--b", required=True, metavar="LABEL=COMMAND")
    ak.add_argument("--c", metavar="LABEL=COMMAND")
    ak.add_argument("--kind")
    ak.add_argument("--title")
    ak.add_argument("--recommend", nargs=2, metavar=("KEY", "WHY"))
    sub.add_parser("main-heal").add_argument("id")
    wu = sub.add_parser("wait-until")
    wu.add_argument("id")
    wu.add_argument("when")
    wo = sub.add_parser("wait-on")
    wo.add_argument("id")
    wo.add_argument("blocker", nargs="+")
    wo.add_argument("--then")
    sub.add_parser("dev-orphans").add_argument("id")
    mo = sub.add_parser("migration-order")
    mo.add_argument("id")
    mo.add_argument("--fix", action="store_true")
    sub.add_parser("unblock-log").add_argument("id")
    ac = sub.add_parser("approval-check")
    ac.add_argument("id")
    ac.add_argument("--to", required=True)
    ac.add_argument("--message", required=True)
    sub.add_parser("approval-audit").add_argument("--since", required=True, type=datetime.fromisoformat)
    sub.add_parser("stuck-start").add_argument("id")
    sub.add_parser("stuck-escalate").add_argument("id")
    an = sub.add_parser("answer")
    an.add_argument("id")
    an.add_argument("key", choices=("a", "b", "c"))
    sub.add_parser("project-note").add_argument("line")
    sub.add_parser("confirm-scan")
    ca = sub.add_parser("confirm-answer")
    ca.add_argument("id")
    ca.add_argument("answer")
    sub.add_parser("project-line").add_argument("line")
    fu = sub.add_parser("followup")
    fu.add_argument("id")
    fu.add_argument("fix")
    sub.add_parser("next").add_argument("--index", type=int)
    sub.add_parser("cloud-claim").add_argument("n", type=int)
    sub.add_parser("held-clash").add_argument("id")
    sub.add_parser("late-clash").add_argument("id")
    ba = sub.add_parser("backlog-add")
    ba.add_argument("--setup", metavar="TEXT", help='Human setup checklist "step; step"')
    ba.add_argument("--priority", type=int, metavar="N", help="importance 1-5, highest claimed first")
    ba.add_argument("--top", action="store_true", help="insert first with {p:5}, so next claims it first")
    src = ba.add_mutually_exclusive_group()
    src.add_argument("--trevor", action="store_true", help="Trevor's item: {by:t}, p:4 (p:5 with --priority 5)")
    src.add_argument("--back", action="store_true", help="Trevor's item for the back of the backlog: {by:back}, p:1")
    ba.add_argument("--critical", action="store_true", help="agent item jev-gate.py critical confirmed: p:5")
    ba.add_argument("--later-of", metavar="JOB", dest="later_of",
                    help="BigBoy PASS: open items that need the item claimed by JOB also wait on the new item (with --job, "
                         "filed that way at home)")
    ba.add_argument("--job", metavar="ID", help="write each item as jobs/<id>/followups/add-<n>.md, not backlog.md")
    ba.add_argument("--project", metavar="FOLDER", help="with --job: the repo folder whose backlog files it at home")
    ba.add_argument("items", nargs="+")
    sub.add_parser("manual-add").add_argument("items", nargs="+")
    sub.add_parser("port-sweep").add_argument("--dry-run", action="store_true")
    sub.add_parser("rank-backlog").add_argument("--all", action="store_true", dest="all_items")
    sub.add_parser("roadmap-show")
    rl = sub.add_parser("roadmap-link")
    rl.add_argument("p", type=int)
    rl.add_argument("s", type=int)
    rl.add_argument("id")
    sub.add_parser("roadmap-next").add_argument("id")
    ri = sub.add_parser("roadmap-insert")
    ri.add_argument("p", type=int)
    ri.add_argument("after", type=int)
    ri.add_argument("kind")
    ri.add_argument("request", nargs="+")
    ri.add_argument("--later-of", metavar="JOB", dest="later_of",
                    help="BigBoy PASS: open items that need the item claimed by JOB also wait on this step")
    rs = sub.add_parser("roadmap-stop")
    rs.add_argument("id")
    rs.add_argument("reason", nargs="+")
    sub.add_parser("backlog-spec").add_argument("id")
    sub.add_parser("item-status").add_argument("id")
    sub.add_parser("register").add_argument("repo", type=Path)
    ab = sub.add_parser("abort")
    ab.add_argument("id")
    ab.add_argument("--requeue", action="store_true")
    ab.add_argument("--cascade", action="store_true")
    ab.add_argument("--reason")
    sub.add_parser("artifacts").add_argument("id")
    sub.add_parser("dev-clear").add_argument("id")
    sub.add_parser("review-clean").add_argument("id")
    sub.add_parser("db-up").add_argument("--env", required=True)
    sub.add_parser("digest-due")
    sub.add_parser("digest-start")
    sub.add_parser("digest-trim").add_argument("digest")
    sub.add_parser("pipeline-fit").add_argument("digest")
    sub.add_parser("digest-trevor").add_argument("digest")
    sub.add_parser("digest-questions").add_argument("digest")
    sub.add_parser("weekly-stops").add_argument("digest")
    sub.add_parser("process-health").add_argument("digest")
    sub.add_parser("e2e-weekly").add_argument("--live", action="store_true")
    sub.add_parser("window-report")
    sr = sub.add_parser("size-report")
    sr.add_argument("--split", metavar="YYYY-MM-DD")
    sr.add_argument("--file-backlog", action="store_true")
    sub.add_parser("move-ratio").add_argument("id")
    sub.add_parser("one-way-doors").add_argument("id")
    sub.add_parser("skip-markers").add_argument("id")
    sub.add_parser("build-criteria").add_argument("id")
    sub.add_parser("simple-fit", aliases=["lilguy-fit"]).add_argument("id")  # legacy lilguy = simple
    sub.add_parser("lane-read").add_argument("part", choices=list(PIPELINE_READ_PARTS))
    sub.add_parser("claude-paths").add_argument("id")
    sub.add_parser("claude-batch").add_argument("id")
    sub.add_parser("claude-migrate").add_argument("--dry-run", action="store_true")
    rc = sub.add_parser("route-check")
    rc.add_argument("id")
    rc.add_argument("--check-fails", type=int, default=0)
    rc.add_argument("--clean-start", action="store_true")
    sub.add_parser("triage-start")
    sub.add_parser("triage-apply").add_argument("triage")
    sub.add_parser("hook")
    sub.add_parser("git-guard")
    sub.add_parser("statusline")
    sm = sub.add_parser("spec-models")
    sm.add_argument("ids", nargs="+")
    sub.add_parser("ops-kind").add_argument("id")
    fo = sub.add_parser("fable-ok")
    fo.add_argument("id")
    fo.add_argument("role")
    po = sub.add_parser("prod-ok")
    po.add_argument("id")
    po.add_argument("bullet")
    sub.add_parser("live-record").add_argument("id")
    pa = sub.add_parser("plan-apply")
    pa.add_argument("id")
    pa.add_argument("--fix", action="store_true")
    rd = sub.add_parser("ready")
    rd.add_argument("id")
    rd.add_argument("--specs-done", action="store_true")
    sub.add_parser("runall-start").add_argument("--match")
    sub.add_parser("watchdog")
    sub.add_parser("cloud-sync")
    sub.add_parser("home-options").add_argument("id")
    cl = sub.add_parser("chain-lock")
    cl.add_argument("id")
    cl.add_argument("holder")
    cl.add_argument("--wait", type=int, default=540)
    rp = sub.add_parser("review-plan")
    rp.add_argument("id")
    rp.add_argument("--incremental", action="store_true")
    rp.add_argument("--behind-main", action="store_true")
    es = sub.add_parser("e2e-specs")
    es.add_argument("id", nargs="?")
    es.add_argument("--worktree")
    es.add_argument("--base")
    es.add_argument("--project")
    dm = sub.add_parser("dev-migrate-safe")
    dm.add_argument("id")
    dm.add_argument("--sql")
    eb = sub.add_parser("e2e-budget")
    eb.add_argument("id")
    eb.add_argument("log")
    es2 = sub.add_parser("e2e-stopped")
    es2.add_argument("id")
    es2.add_argument("--since", type=float)
    sub.add_parser("check-reuse").add_argument("id")
    sub.add_parser("related-tests").add_argument("id")
    sub.add_parser("guard-tests").add_argument("id")
    sub.add_parser("simple-tests", aliases=["lilguy-tests"]).add_argument("id")  # legacy lilguy = simple
    sub.add_parser("render-paths").add_argument("id")
    sub.add_parser("ui-sweep-record").add_argument("review")
    cu = sub.add_parser("chain-unlock")
    cu.add_argument("id")
    cu.add_argument("holder")
    ins = sub.add_parser("install")
    ins.add_argument("target", metavar="dir", type=Path)
    ins.add_argument("--home")
    sub.add_parser("install-report").add_argument("project")
    sp = sub.add_parser("spawn")
    sp.add_argument("id")
    sp.add_argument("action")
    sp.add_argument("prompt", nargs="?")
    sp.add_argument("--model")
    sp.add_argument("--cooldown-bypass", action="store_true")
    a = p.parse_args(argv)
    a.cmd = {"lilguy-fit": "simple-fit", "lilguy-tests": "simple-tests"}.get(a.cmd, a.cmd)  # legacy lilguy = simple
    if a.cmd == "hook":
        # Never block Claude Code: no output, exit 0, whatever happens (exit 2 would block the tool call).
        try:
            cmd_hook(json.loads(sys.stdin.read()), caller_tty(), caller_claude_pid())
        except (Exception, SystemExit):
            pass
        return 0
    if a.cmd == "git-guard":
        # Retired (job 812): the Go binary gitguard/gitguard is the hook now. Kept as a silent exit-0 no-op because a
        # settings.json not yet migrated by ./install.sh still calls it, and an unknown subcommand's exit 2 would block
        # every Bash call.
        return 0
    if a.cmd == "statusline":
        # Never show a traceback in the status line: an empty line and exit 0 whatever happens.
        try:
            line = cmd_statusline(sys.stdin.read())
        except (Exception, SystemExit):
            line = ""
        print(line)
        return 0
    if a.cmd == "db-up":
        out = db_up(a.env)
        print(json.dumps(out))
        return 1 if out["up"] is False else 0
    if a.cmd == "install-report":  # reads the shared node cache's install.log, not --dir
        return cmd_install_report(a.project)
    if a.cmd == "e2e-weekly":  # reads every registered project, not --dir
        out = cmd_e2e_weekly()
        print(json.dumps(out))
        return 75 if a.live and not out["ready"] else 0
    require_scrum_dir(a.dir)
    if a.cmd == "install":
        return cmd_install(a.dir, a.target, a.home)
    if a.cmd == "new":
        print(cmd_new(a.dir, a.title, a.id, started_by=a.by, refuse=a.id is None))
    elif a.cmd == "set":
        cmd_set(a.dir, a.id, a.pairs, unpause=a.unpause, park=True)
    elif a.cmd == "sync":
        print(json.dumps(cmd_sync(a.dir, a.id)))
    elif a.cmd == "raise-red":
        cmd_raise_red(a.dir, a.id)
    elif a.cmd == "ask":
        if unreadable_question(a.question):
            raise SystemExit("ask refused: keep the question to 40 words or fewer, with no file path or "
                             "\"rule N\"; move the detail into stop.md and ask again.")
        commands = [o.partition("=")[2].strip() for o in (a.a, a.b, a.c) if o is not None]
        q = a.question.strip()  # cmd_ask stores it stripped
        # the automatic asks process_health already ignores keep Carry on=resume / Remove this job=abort
        exempt = is_guard_ask(q) or QUEUE_ASK_RE.match(q) or CI_BILLING_RE.search(q) or AGENT_TYPES_RE.search(q) \
            or q.lower().startswith((QUIET_PREFIX, MAIN_WAIT)) or q.startswith(MAC_PERMISSION) \
            or a.title in RESUME_ANSWER_TITLES
        if resume_abort_only(commands) and not exempt:
            raise SystemExit('ask refused: add a followup <id> "<fix>" option, or run B wait-on <id> <blocker> '
                             'instead of asking')
        out = cmd_ask(a.dir, a.id, a.question, [o for o in (a.a, a.b, a.c) if o is not None], a.kind,
                      a.recommend, title=a.title)
        if a.kind is not None:
            print(json.dumps(out if isinstance(out, dict) else {"unblock": False}))
    elif a.cmd == "main-heal":
        sys.exit(cmd_main_heal(a.dir, a.id))
    elif a.cmd == "wait-until":
        print(json.dumps(cmd_wait_until(a.dir, a.id, a.when)))
    elif a.cmd == "wait-on":
        print(json.dumps(cmd_wait_on(a.dir, a.id, a.blocker if len(a.blocker) > 1 else a.blocker[0], a.then)))
    elif a.cmd == "migration-order":
        out = cmd_migration_order(a.dir, a.id, a.fix)
        print(json.dumps(out))
        if not out["ok"]:
            sys.exit(1)
    elif a.cmd == "dev-orphans":
        try:
            print(json.dumps(cmd_dev_orphans(a.dir, a.id)))
        except SystemExit as e:
            print("[]")
            print(e, file=sys.stderr)
            raise SystemExit(1)
    elif a.cmd == "unblock-log":
        print(json.dumps(cmd_unblock_log(a.dir, a.id)))
    elif a.cmd == "approval-check":
        print(json.dumps(cmd_approval_check(a.dir, a.id, a.to, a.message)))
    elif a.cmd == "approval-audit":
        code, lines = cmd_approval_audit(a.since.date().isoformat())
        print("\n".join(lines))
        if code:
            sys.exit(code)
    elif a.cmd == "stuck-start":
        print(json.dumps(cmd_stuck_start(a.dir, a.id)))
    elif a.cmd == "stuck-escalate":
        print(json.dumps(cmd_stuck_escalate(a.dir, a.id)))
    elif a.cmd == "answer":
        print(json.dumps(cmd_answer(a.dir, a.id, a.key)))
    elif a.cmd == "followup":
        cmd_followup(a.dir, a.id, a.fix)
    elif a.cmd == "project-note":
        print(json.dumps(cmd_project_note(a.dir, a.line)))
    elif a.cmd == "confirm-scan":
        print(json.dumps(cmd_confirm_scan(a.dir)))
    elif a.cmd == "confirm-answer":
        print(json.dumps(cmd_confirm_answer(a.dir, a.id, a.answer)))
    elif a.cmd == "project-line":
        print(json.dumps(cmd_project_line(a.dir, a.line)))
    elif a.cmd == "next":
        print(json.dumps(cmd_next(a.dir, a.index)))
    elif a.cmd == "cloud-claim":
        print(json.dumps(cmd_cloud_claim(a.dir, a.n)))
    elif a.cmd in ("held-clash", "late-clash"):
        reason = (held_clash if a.cmd == "held-clash" else late_clash)(a.dir, a.id)
        print(reason or "clear")
        if reason:
            raise SystemExit(1)
    elif a.cmd == "roadmap-show":
        print(json.dumps(roadmap_show(a.dir)))
    elif a.cmd == "roadmap-link":
        cmd_roadmap_link(a.dir, a.p, a.s, a.id)
    elif a.cmd == "roadmap-next":
        print(json.dumps(cmd_roadmap_next(a.dir, a.id)))
    elif a.cmd == "roadmap-insert":
        print(json.dumps(cmd_roadmap_insert(a.dir, a.p, a.after, a.kind, " ".join(a.request), a.later_of)))
    elif a.cmd == "roadmap-stop":
        cmd_roadmap_stop(a.dir, a.id, " ".join(a.reason))
    elif a.cmd == "register":
        cmd_register(a.repo)
    elif a.cmd == "abort":
        aborted = cmd_abort(a.dir, a.id, a.requeue, a.reason, a.cascade)
        if a.cascade:
            print(json.dumps({"aborted": aborted}))
    elif a.cmd == "artifacts":
        print("".join(f"{line}\n" for line in cmd_artifacts(a.dir, a.id)), end="")
    elif a.cmd == "dev-clear":
        wt = find(read_board(a.dir), a.id).get("worktree")
        print(json.dumps({"killed": stop_worktree_servers(Path(a.dir).resolve().parent, wt, wait=5, job_id=a.id)}))
    elif a.cmd == "review-clean":
        res = cmd_review_clean(find(read_board(a.dir), a.id).get("worktree"))
        print(json.dumps(res))
        if res["kept"]:
            print("review-clean: uncommitted, left alone: " + ", ".join(res["kept"]), file=sys.stderr)
            return 1
    elif a.cmd == "digest-due":
        print(json.dumps(cmd_digest_due(a.dir)))
    elif a.cmd == "digest-start":
        print(json.dumps(cmd_digest_start(a.dir)))
    elif a.cmd == "digest-trim":
        print(json.dumps(cmd_digest_trim(a.dir, a.digest)))
    elif a.cmd == "pipeline-fit":
        print(json.dumps(cmd_pipeline_fit(a.dir, a.digest)))
    elif a.cmd == "digest-trevor":
        print(json.dumps(cmd_digest_trevor(a.dir, a.digest)))
    elif a.cmd == "weekly-stops":
        print(json.dumps(weekly_stops(a.digest)))
    elif a.cmd == "digest-questions":
        print(json.dumps(cmd_digest_questions(a.dir, a.digest)))
    elif a.cmd == "process-health":
        print(json.dumps(cmd_process_health(a.dir, a.digest)))
    elif a.cmd == "window-report":
        print(json.dumps(cmd_window_report(a.dir)))
    elif a.cmd == "size-report":
        print(cmd_size_report(a.dir, a.split, a.file_backlog))
    elif a.cmd == "move-ratio":
        out = cmd_move_ratio(a.dir, a.id)
        print(json.dumps(out))
        return 1 if out.get("ok") is False else 0
    elif a.cmd == "simple-fit":
        out = cmd_simple_fit(a.dir, a.id)
        read = simple_read() if out.get("fit") else None
        if read:
            out = {**out, "read": read}
        print(json.dumps(out))
    elif a.cmd == "lane-read":
        print(f"read: {pipeline_read(a.part) or 'none'}")
    elif a.cmd == "claude-paths":
        print(json.dumps(cmd_claude_paths(a.dir, a.id)))
    elif a.cmd == "claude-batch":
        print(json.dumps(cmd_claude_batch(a.dir, a.id)))
    elif a.cmd == "claude-migrate":
        print(json.dumps(cmd_claude_migrate(a.dir, a.dry_run)))
    elif a.cmd == "route-check":
        print(json.dumps(cmd_route_check(a.dir, a.id, a.check_fails, a.clean_start)))
    elif a.cmd == "triage-start":
        print(json.dumps(cmd_triage_start(a.dir)))
    elif a.cmd == "triage-apply":
        print(json.dumps(cmd_triage_apply(a.dir, a.triage)))
    elif a.cmd == "rank-backlog":
        print(json.dumps(cmd_rank_backlog(a.dir, a.all_items)))
    elif a.cmd == "item-status":
        print("\n".join(cmd_item_status(a.dir, a.id)))
    elif a.cmd == "manual-add":
        for item in a.items:
            check_item_length(item or "")  # nothing is written when any item is over the cap
        print(json.dumps(cmd_manual_add(a.dir, a.items)))
    elif a.cmd == "plan-apply":
        print(json.dumps(cmd_plan_apply(a.dir, a.id, a.fix)))
    elif a.cmd == "ready":
        print(json.dumps(cmd_ready(a.dir, a.id, specs_done=a.specs_done)))
    elif a.cmd == "runall-start":
        print(json.dumps(cmd_runall_start(a.dir, a.match)))
    elif a.cmd == "watchdog":
        print(json.dumps({"flagged": cmd_watchdog(a.dir)}))
    elif a.cmd == "cloud-sync":
        out = cmd_cloud_sync(a.dir)
        print(json.dumps(out))
        return 1 if out["error"] else 0
    elif a.cmd == "home-options":
        print(json.dumps({"written": cmd_home_options(a.dir, a.id)}))
    elif a.cmd == "chain-lock":
        print(json.dumps(cmd_chain_lock(a.dir, a.id, a.holder, a.wait)))
    elif a.cmd == "chain-unlock":
        print(json.dumps(cmd_chain_unlock(a.dir, a.id, a.holder)))
    elif a.cmd == "review-plan":
        print(json.dumps(cmd_review_plan(a.dir, a.id, a.incremental, a.behind_main)))
    elif a.cmd == "e2e-specs":
        if a.id:
            print(json.dumps(cmd_e2e_specs(a.dir, a.id)))
        elif a.worktree and a.base and a.project:
            print(json.dumps(e2e_specs(a.worktree, a.base, a.project)))
        else:
            raise SystemExit("e2e-specs needs <id>, or --worktree, --base and --project")
    elif a.cmd == "dev-migrate-safe":
        print(json.dumps(cmd_dev_migrate_safe(a.dir, a.id, a.sql)))
    elif a.cmd == "e2e-budget":
        print(json.dumps(cmd_e2e_budget(a.dir, a.id, a.log)))
    elif a.cmd == "e2e-stopped":
        print(json.dumps(cmd_e2e_stopped(a.dir, a.id, a.since)))
    elif a.cmd == "check-reuse":
        print(json.dumps(cmd_check_reuse(a.dir, a.id)))
    elif a.cmd == "related-tests":
        if files := cmd_related_tests(a.dir, a.id):
            print("\n".join(files))
    elif a.cmd == "guard-tests":
        if files := cmd_guard_tests(a.dir, a.id):
            print("\n".join(files))
    elif a.cmd == "simple-tests":
        if files := cmd_simple_tests(a.dir, a.id):
            print("\n".join(files))
    elif a.cmd == "one-way-doors":
        print(json.dumps(cmd_one_way_doors(a.dir, a.id)))
    elif a.cmd == "skip-markers":
        print(json.dumps(cmd_skip_markers(a.dir, a.id)))
    elif a.cmd == "build-criteria":
        print(json.dumps(cmd_build_criteria(a.dir, a.id)))
    elif a.cmd == "render-paths":
        print(json.dumps(cmd_render_paths(a.dir, a.id)))
    elif a.cmd == "ui-sweep-record":
        print(json.dumps(cmd_ui_sweep_record(a.dir, a.review)))
    elif a.cmd == "ops-kind":
        print(cmd_ops_kind(a.dir, a.id))
    elif a.cmd == "fable-ok":
        print(cmd_fable_ok(a.dir, a.id, a.role))
    elif a.cmd == "spec-models":
        print(json.dumps(cmd_spec_models(a.dir, a.ids)))
    elif a.cmd == "prod-ok":
        print(cmd_prod_ok(a.dir, a.id, a.bullet))
    elif a.cmd == "live-record":
        print(cmd_live_record(a.dir, a.id))
    elif a.cmd == "spawn":
        caller = caller_claude_pid()
        if why := cooldown_spawn_refusal(a.dir, a.action, a.cooldown_bypass, caller):
            raise SystemExit(why)
        prompt = a.prompt
        if prompt is None and a.action == "start":  # job 1927: a Run-all child's start gets the slim simple prompt, as serve.slim_prompt gives a queued one
            try:
                prompt = simple_prompt(a.dir, find(read_board(a.dir), a.id))
            except (SystemExit, OSError):
                prompt = None  # not on the board, or a bare job number: spawn resolves it and runs the plain prompt
        proc, log = spawn(a.dir, a.id, a.action, prompt, model=a.model, caller=caller, hot_hold=False)
        print(json.dumps({"log": log, "pid": proc.pid}))
    elif a.cmd == "port-sweep":
        if on_worker() and not a.dry_run:
            raise SystemExit("port-sweep files into other projects' backlogs, which a shop or cloud worker never syncs "
                             "home; nothing filed")
        cmd_port_sweep(a.dry_run, estimate=True)
    elif a.cmd == "backlog-spec":
        out = cmd_backlog_spec(a.dir, a.id)
        print(json.dumps(out))
        spawn_estimates(a.dir, out["added"])
        for m in out.get("moved") or []:
            if (target := add_target(a.dir, m["project"])) is not None:
                spawn_estimates(target, [m["text"]])
    else:
        by = "back" if a.back else "t" if a.trevor else None
        if a.project is not None and a.job is None:
            raise SystemExit("backlog-add --project needs --job <id>: it names the project a worker's add is filed in")
        if a.job is not None:
            worker_add(a.dir, a.job, a.items, a.project, a.setup, a.priority, a.top, by, a.critical,
                       a.later_of)
        elif on_worker():
            raise SystemExit("backlog-add on a shop or cloud worker needs --job <id>: this machine's backlog.md never "
                             "syncs home, so the add goes to jobs/<id>/followups/ instead; nothing added")
        else:
            spawn_estimates(a.dir, cmd_backlog_add(a.dir, a.items, a.setup, a.priority, a.top, by, a.critical,
                                            later_of=a.later_of, dupe=True))


def spawn_estimates(root, texts):
    """The same Sonnet estimate a dashboard add gets, detached so this returns at once. Library callers spawn nothing."""
    for text in texts:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().with_name("serve.py")), f"--estimate={text}",
                          "--dir", str(Path(root).resolve())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


# Started from the app icon, PATH can be bare, so look in the usual install spots too. Tests set SCRUM_CLAUDE.
CLAUDE = os.environ.get("SCRUM_CLAUDE") or shutil.which("claude") or next(
    (str(p) for p in (Path.home() / ".local/bin/claude", Path("/opt/homebrew/bin/claude"), Path.home() / ".claude/local/claude")
     if p.exists()), "claude")
MODEL_RE = re.compile(r"[A-Za-z0-9._-]+")
SPAWN_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]*")  # job ids plus run-all, digest, research-<hash>; it names the log file
SPAWN_ACTION_RE = re.compile(r"[a-z-]+")


BIG_LANES = ("bigboy", "roadmap")
BIG_POINTS = 5


def big_ticket(root: Path, job_id: str) -> bool:
    """A job on a BIG_LANES lane, or claimed from a backlog line of BIG_POINTS or more."""
    try:
        job = find(read_board(root), job_id)
    except SystemExit:  # not on the board (run-all, digest) or a broken board.json
        job = {}
    if job.get("lane") in BIG_LANES:
        return True
    try:
        items = read_backlog(root)[1]
    except (OSError, ValueError):  # unreadable or non-UTF-8 backlog.md: not big by points
        return False
    return any(i.get("job") == job_id and (i.get("points") or 0) >= BIG_POINTS for i in items)


SPEC_FULLY_SPECIFIED_BELOW = 0.5  # jev-gate.py spec-model score under this = "fully specified" (also its sonnet cut)


def _spec_model_score(root: Path, job_id: str) -> float:
    """The score of the last spec-model line in jobs/<id>/jev.log, else 1.0 (no log or no readable score: not fully specified)."""
    try:
        lines = (Path(root) / "jobs" / job_id / "jev.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 1.0
    for line in reversed(lines):
        f = line.split("\t")
        if len(f) > 3 and f[1] == "spec-model":
            try:
                score = json.loads(f[3]).get("score")
            except (ValueError, AttributeError):
                return 1.0
            return float(score) if is_num(score) else 1.0
    return 1.0


def cmd_fable_ok(root: Path, job_id: str, role: str) -> str:
    """fable-ok: FABLE_AGENT or "none" for a new planner, spec-writer or builder spawn (the builder on any lane, only
    within FABLE_BUILDER_RESET_H of a known 7-day reset). Only a job on the board is eligible: for
    planner and builder a job_complex one (feature.md's `Complex:`, else spec.md's); for spec-writer one whose feature.md
    header says `Complex: yes` (spec.md is the file it is about to rewrite), and only when the board lane is missing, empty
    or standard and jev.log's spec-model score is not under 0.5 (fully specified). An eligible call gets Fable
    only while fable_state is ok, and appends a tab-separated line to jobs/<id>/fable.log (skipped when that dir is
    missing); an ineligible one writes nothing."""
    if role not in ("planner", "spec-writer", "builder"):
        raise SystemExit(f"fable-ok: role must be planner, spec-writer or builder, not {role!r}")
    check_id(job_id)
    try:
        lane = find(read_board(root), job_id).get("lane")
    except SystemExit:  # not on the board, or a broken board.json
        return "none"
    if role == "spec-writer":
        eligible = lane in (None, "", "standard") and header_value(
            Path(root) / "jobs" / job_id / "feature.md", "Complex", ("yes", "no")) == "yes"
    else:
        eligible = job_complex(root, job_id)
    if not eligible:
        return "none"
    if role == "spec-writer" and _spec_model_score(root, job_id) < SPEC_FULLY_SPECIFIED_BELOW:
        return "none"  # the feature text already names the files and the fix: the Jev sonnet/opus pick writes the spec
    now = time.time()
    usage = read_usage()
    if isinstance(usage, dict) and is_num(usage.get("written_at")):
        # Only the interactive statusline refreshes usage.json, so a headless job reads it hours old. Trust its windows anyway:
        # a reset window reads 0 (fable_used) and a live one is a lower bound. ponytail: a stale 7d reading can undercount.
        usage = {**usage, "written_at": now}
    state = fable_state(usage, now)
    if role == "builder":
        try:
            left = usage["rate_limits"]["seven_day"]["resets_at"] - now
        except (KeyError, TypeError):
            left = 0
        if not 0 < left <= FABLE_BUILDER_RESET_H * 3600:
            return "none"
    model = FABLE_AGENT if state == "ok" else "none"
    job = Path(root) / "jobs" / job_id
    if job.is_dir():
        pct = {k: "—" if v is None else f"{round(v)}%" for k, v in fable_used(usage, now).items()}
        with open(job / "fable.log", "a") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')}\t{role}\t{'opus' if model == 'none' else 'fable'}"
                     f"\t5h {pct['5h']}\t7d {pct['7d']}\t{state}\n")
    return model


SPEC_MODEL_TIMEOUT = 90  # seconds per child for one jev-gate.py spec-model run
JEV_GATE_PY = Path(__file__).resolve().with_name("jev-gate.py")


def _spec_model_decision(root: Path, job_id: str) -> str | None:
    """The jev-gate.py spec-model decision for one child ("sonnet" or "opus"), else None: the last spec-model line of
    its jev.log when there is one, else a fresh gate run (which logs its own line). A timeout, a non-zero exit or any
    other output gives None."""
    folder = Path(root) / "jobs" / job_id
    try:
        lines = (folder / "jev.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in reversed(lines):
        f = line.split("\t")
        if len(f) > 4 and f[1] == "spec-model":
            return f[4] if f[4] in ("sonnet", "opus") else None
    try:
        r = subprocess.run([sys.executable, str(JEV_GATE_PY), "spec-model", str(folder)], capture_output=True, text=True,
                           timeout=SPEC_MODEL_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return None
    out = r.stdout.strip()
    return out if r.returncode == 0 and out in ("sonnet", "opus") else None


def cmd_spec_models(root: Path, ids: list[str]) -> dict:
    """spec-models: {child: model or None} for the run-all spec-writer spawn. fable-ok's model wins when it is not
    "none"; else the jev decision when sonnet or opus; else None (no override, frontmatter Opus)."""
    ids = [check_id(i) for i in ids]
    with ThreadPoolExecutor(max_workers=max(1, len(ids))) as pool:
        decisions = list(pool.map(lambda i: _spec_model_decision(root, i), ids))
    out = {}
    for job_id, decision in zip(ids, decisions):
        fable = cmd_fable_ok(root, job_id, "spec-writer")
        out[job_id] = fable if fable != "none" else decision
    return out


PROD_TOKEN_RE = re.compile(r"[A-Za-z0-9=_.:/,-]+")
PROD_DENY_RE = re.compile(r"(?i)prisma|vercel|migrate|db:push|accept-data-loss|force-reset|\b(e2e|fixtures?|test)\b")
PROD_RUN_RE = re.compile(r"- run: (.+) exit (-?\d+)")


def prod_bullet(bullet: str):
    """(script, args) of a `npm run <script>[ -- <args>]` bullet, or SystemExit("prod-ok: ...")."""
    m = re.fullmatch(r"npm run (\S+)(?: -- (\S+(?: \S+)*))?", bullet)
    args = m[2].split(" ") if m and m[2] else []
    if not m or m[1].startswith("-") or not all(PROD_TOKEN_RE.fullmatch(t) for t in [m[1], *args]):
        raise SystemExit(f"prod-ok: not an npm run bullet: {bullet!r}")
    return m[1], args


def prod_records(path: Path):
    """[(script, args, passed)] for each `- run: <bullet> exit <code>` record in prod.md; a record passes when its
    code is 0 and no output line (up to the next `- run:` line or `## ` heading) has the word error, or the record holds
    Merge's `    error found in output (Jev: handled): ` marker and no plain `    error found in output: ` marker."""
    try:
        lines = path.read_text().splitlines()
    except (OSError, UnicodeDecodeError):  # no prod.md: no records
        return []
    out, cur = [], None
    for line in lines:
        m = PROD_RUN_RE.fullmatch(line)
        if m:
            try:
                script, args = prod_bullet(m[1])
            except SystemExit:
                cur = None
                continue
            cur = [script, args, m[2] == "0", False, False, False]  # + error word, handled marker, plain marker
            out.append(cur)
        elif line.startswith("## "):
            cur = None
        elif cur is not None:
            cur[3] |= bool(re.search(r"(?i)\berror\b", line))
            cur[4] |= line.startswith("    error found in output (Jev: handled): ")
            cur[5] |= line.startswith("    error found in output: ")
    return [(s, a, ok and (not err or (handled and not plain))) for s, a, ok, err, handled, plain in out]


def cmd_prod_ok(root: Path, job_id: str, bullet: str) -> str:
    """prod-ok: gate one decision.md `## Prod runs` bullet before Merge's Prod check runs it. Refuses (SystemExit
    "prod-ok: ...") a malformed bullet, a script missing from the repo's package.json, and any schema, deploy or
    fixture script (PROD_DENY_RE over name, args and command). "dev" for a non-prod run; a prod run (name ends
    `:prod`, or its command reads .env.prod*) is "ok" only when jobs/<id>/prod.md holds a passing dev dry run (args
    without --apply) and dev apply (same args plus --apply) of the script with `:prod` stripped.
    A `--prod` arg (a script's own prod guard) is dropped before matching, since dev never takes it."""
    check_id(job_id)
    script, args = prod_bullet(bullet)
    try:
        scripts = json.loads((Path(root).parent / "package.json").read_text()).get("scripts")
    except (OSError, ValueError, AttributeError):
        raise SystemExit("prod-ok: cannot read scripts from package.json")
    if not isinstance(scripts, dict) or script not in scripts:
        raise SystemExit(f"prod-ok: {script} is not a package.json script")
    command = str(scripts[script])
    m = PROD_DENY_RE.search(" ".join([script, *args, command]))
    if m:
        raise SystemExit(f"prod-ok: refused {bullet!r}: matches {m[0]!r}")
    if not script.endswith(":prod") and ".env.prod" not in command:
        return "dev"
    if not script.endswith(":prod"):
        raise SystemExit(f"prod-ok: no dev script for {script}")
    dev = script[:-len(":prod")]
    base = [a for a in args if a not in ("--apply", "--prod")]
    records = prod_records(Path(root) / "jobs" / job_id / "prod.md")
    dry = any(s == dev and a == base and ok for s, a, ok in records)
    applied = any(s == dev and "--apply" in a and [x for x in a if x != "--apply"] == base and ok for s, a, ok in records)
    missing = [f"npm run {dev}" + (f" -- {' '.join(want)}" if want else "")
               for want, have in ((base, dry), (base + ["--apply"], applied)) if not have]
    if missing:
        raise SystemExit("prod-ok: " + "; ".join(f"no passing dev run of {b!r} in prod.md" for b in missing))
    return "ok"


# --- live-record: a decision.md or spec.md `## Live checks` bullet, run after the merge by serve.py live_check_tick ---
LIVE_DENY_RE = re.compile(r"(?i)prisma|migrate|db:push|playwright|next (build|dev)|vercel|npm run (build|dev)")
LIVE_BULLET_RE = re.compile(r"- `([^`]+)` \| from (merge|\+6h|\+1d) \| by (\+1d|\+7d) \| (.+)")
LIVE_OFFSETS = {"merge": 0, "+6h": 6 * 3600, "+1d": 86400, "+7d": 7 * 86400}
LIVE_SHAPE = "not in the shape - `<command>` | from <merge|+6h|+1d> | by <+1d|+7d> | <proves>"


def live_check_bullets(text: str) -> list[dict]:
    """The `## Live checks` bullets of text as {command, from, by, proves}, from and by as seconds after Mark done.
    No section, or only `- none`, gives []. A bullet in another shape gives {command: <bullet>, from 0, by 0, proves
    "", refused: LIVE_SHAPE}, so it is stored as refused instead of vanishing."""
    out = []
    for line in (md_section(text, "Live checks") or "").splitlines():
        line = line.strip()
        if not line.startswith("- ") or line.lower() in ("- none", "- none."):
            continue
        if m := LIVE_BULLET_RE.fullmatch(line):
            out.append({"command": m[1].strip(), "from": LIVE_OFFSETS[m[2]], "by": LIVE_OFFSETS[m[3]],
                        "proves": m[4].strip()})
        else:
            out.append({"command": line[2:].strip(), "from": 0, "by": 0, "proves": "", "refused": LIVE_SHAPE})
    return out


def live_command_refusal(repo: Path, command: str) -> str | None:
    """None when a live check may run command from repo, else why not. Two shapes only: `npm run <script>[ -- <args>]`
    (prod_bullet: PROD_TOKEN_RE tokens; the script is in repo/package.json and neither its name, args nor command
    matches LIVE_DENY_RE) and `python3 <path>[ <args>]` (PROD_TOKEN_RE tokens; a relative path with no `..` part that
    git tracks in repo)."""
    if command.startswith("npm run "):
        try:
            script, args = prod_bullet(command)
        except SystemExit:
            return "not an npm run command with plain arguments"
        try:
            scripts = json.loads((Path(repo) / "package.json").read_text()).get("scripts")
        except (OSError, ValueError, AttributeError):
            return "cannot read scripts from package.json"
        if not isinstance(scripts, dict) or script not in scripts:
            return f"{script} is not a package.json script"
        if m := LIVE_DENY_RE.search(" ".join([script, *args, str(scripts[script])])):
            return f"{script} runs {m[0]}, which a live check never may"
        return None
    tokens = command.split(" ")
    if tokens[0] != "python3" or len(tokens) < 2:
        return "only npm run <script> or python3 <tracked file> may run"
    if not all(PROD_TOKEN_RE.fullmatch(t) for t in tokens[1:]):
        return "an argument holds a character other than letters, digits or = _ . : / -"
    path = tokens[1]
    if path.startswith(("/", "-")) or ".." in path.split("/"):
        return f"{path} is not a relative path inside the repo"
    r = subprocess.run(["git", "-C", str(repo), "ls-files", "--error-unmatch", "--", path], capture_output=True,
                       timeout=60)
    return None if r.returncode == 0 else f"{path} is not a file git tracks"


def live_state(checks: list) -> str:
    """The board `liveCheck` for a live-checks.json list: failed when any check failed, else waiting while any is
    pending, else refused when any was refused, else passed."""
    states = {c.get("state") for c in checks if isinstance(c, dict)}
    return next((s for s, k in (("failed", "failed"), ("waiting", "pending"), ("refused", "refused")) if k in states),
                "passed")


def cmd_live_record(root: Path, job_id: str) -> int:
    """live-record (Merge's Mark done): write jobs/<id>/live-checks.json from decision.md's `## Live checks` section,
    else spec.md's, and set the board job's `liveCheck` (live_state) under locked_board. Each entry: command, from and
    by as epoch seconds counted from now, proves, state pending (refused, with reason, when live_command_refusal or the
    bullet shape refuses it), runs [] and done_at. Writes nothing for no section, only `- none`, a job not at stage
    done, a `merged, not live` reason, or an existing live-checks.json (a resumed Merge keeps its runs). Returns the
    number of checks recorded."""
    root = Path(root)
    d = root / "jobs" / check_id(job_id)
    path = d / "live-checks.json"
    recordable = lambda j: j.get("stage") == "done" and not str(j.get("reason") or "").startswith("merged, not live") \
        and not path.exists()
    if not recordable(find(read_board(root), job_id)):
        return 0  # no lock taken, so board.json is not rewritten
    text = ""
    for name in ("decision.md", "spec.md"):
        try:
            body = (d / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if md_section(body, "Live checks") is not None:
            text = body
            break
    bullets = live_check_bullets(text)
    if not bullets:
        return 0
    now = int(time.time())
    checks = []
    for b in bullets:
        reason = b.get("refused") or live_command_refusal(root.parent, b["command"])
        checks.append({"command": b["command"], "from": now + b["from"], "by": now + b["by"], "proves": b["proves"],
                       "state": "refused" if reason else "pending", **({"reason": reason} if reason else {}),
                       "runs": [], "done_at": now})
    with locked_board(root) as board:
        job = find(board, job_id)
        if not recordable(job):  # re-checked under the lock: a racing live-record or stage change wins
            return 0
        _write_json(path, checks, indent=1)
        job["liveCheck"] = live_state(checks)
    return len(checks)


def orchestrator_model(root: Path, job_id: str | None = None) -> str | None:
    """The `- Orchestrator model:` line of scrum/project.md: None for `inherit` (no --model), else the model.
    Missing, blank or malformed values give `sonnet`. The optional `- Big ticket model:` line wins for a big_ticket
    job; the board and backlog are only read when that line is present and valid."""
    try:
        text = (root / "project.md").read_text()
    except (OSError, ValueError):  # missing, or not UTF-8
        return "sonnet"
    big = re.search(r"^- Big ticket model: *(.*?) *$", text, re.M)
    if job_id and big and MODEL_RE.fullmatch(big.group(1)) and big_ticket(root, job_id):
        return big.group(1)
    m = re.search(r"^- Orchestrator model: *(.*)$", text, re.M)
    value = m.group(1).strip() if m else ""
    if value.lower() == "inherit":
        return None
    return value if MODEL_RE.fullmatch(value) else "sonnet"


BAND_PCT = 90  # Trevor 2026-12-19: an account at this seven_day used % or more runs its sessions at medium effort


def in_band(account, now) -> bool:
    """True when the account's usage.json is fresh (USAGE_STALE_SECS), its seven_day window has not reset and it reads
    BAND_PCT or more used. Unknown (missing, stale, malformed) is never in the band."""
    at = (read_usage(account) or {}).get("written_at")
    if not is_num(at) or now - at > USAGE_STALE_SECS:
        return False
    w = seven_day_window(account) or {}
    pct, reset = w.get("used_percentage"), w.get("resets_at")
    return is_num(pct) and is_num(reset) and reset > now and pct >= BAND_PCT


def spawn_settings(config_dir: Path, repo: Path, effort: str | None = None) -> str:
    """The --settings JSON for a headless run: NO_CACHE_TAX plus every plugin named in the account's settings.json or the
    repo's .claude/settings(.local).json turned off (job 1253: ~10k tokens a session start), read at spawn time so a newly
    installed plugin is covered too. hookify stays on while the repo has .claude/hookify.*.md rule files."""
    settings = json.loads(NO_CACHE_TAX)
    if effort:
        settings["effortLevel"] = effort
    hookify = any((repo / ".claude").glob("hookify.*.md"))
    for f in (config_dir / "settings.json", repo / ".claude" / "settings.json", repo / ".claude" / "settings.local.json"):
        try:
            plugins = json.loads(f.read_text()).get("enabledPlugins")
        except (OSError, ValueError, AttributeError):  # missing, unreadable or not a JSON object
            continue
        for name in plugins if isinstance(plugins, dict) else ():
            if not (hookify and name.startswith("hookify@")):
                settings["enabledPlugins"][name] = False
    return json.dumps(settings)


class LiveSession(SystemExit):
    """spawn's refusal (job 1275): the job already has a live session, so a second one would fight it."""


class HardStop(SystemExit):
    """spawn's refusal while hard_stop holds the account it would run on (Trevor 2026-11-20), his clicks included.
    serve.spawn keeps the launch queued like a HeldStart, so play_queue_tick starts it once the stop lifts."""


class HeldStart(SystemExit):
    """spawn's hold (job 1312): a hand start of a not-yet-started job while this Mac is hot is queued as a `start` launch
    for the shop Mac (or this one once its guard clears) instead of launching."""


def queue_start(root, job_id: str, prompt: str | None = None) -> bool:
    """Leave a spec-stage job with no `shop` field queued as a `start` launch (play_queued, queued_launch), under one
    locked_board that re-reads the job; an earlier play_queued is kept. True when it is left queued, False when the job
    is gone, past spec or already shop-bound. serve.py hold_start and spawn's hold call it."""
    prompt = prompt if prompt is not None else f"/trevskills-scrum start {job_id}"
    with locked_board(root) as b:
        live = next((j for j in b["jobs"] if j["id"] == job_id), {})
        if live.get("stage") != "spec" or live.get("shop"):
            return False
        live.setdefault("play_queued", now())
        live.setdefault("queued_launch", {"action": "start", "prompt": prompt, "stage": "spec"})
        return True


EDIT_MCP = {"edit-vector": ("vectorcraft", "~/.local/bin/vectorcraft-cli", ["mcp"]),
            "edit-photo": ("photocraft", "/Applications/PhotoCraft.app/Contents/MacOS/photocraft-cli", ["mcp"])}


def edit_mcp_config(root: Path, kind: str) -> Path | None:
    """Job 1365: write `<root>/runs/mcp-<kind>.json` with the one MCP server an edit-vector or edit-photo job needs and
    return its path; None for any other kind. The entry is `mcpServers.<name>` of the primary account's
    `Path.home()/.claude.json` (never CLAUDE_CONFIG_DIR), else the default command; only type, command and args are
    copied, never `env`, so no secret reaches the file."""
    if kind not in EDIT_MCP:
        return None
    name, command, args = EDIT_MCP[kind]
    command = os.path.expanduser(command)
    server = {"type": "stdio", "command": command, "args": list(args)}
    try:
        entry = json.loads((Path.home() / ".claude.json").read_text())["mcpServers"][name]
        if isinstance(entry.get("command"), str) and entry["command"] and isinstance(entry.get("args", []), list) \
                and all(isinstance(a, str) for a in entry.get("args", [])):
            server = {"type": "stdio", "command": entry["command"], "args": list(entry.get("args", []))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    path = Path(root) / "runs" / f"mcp-{kind}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"mcpServers": {name: server}}, indent=2) + "\n")
    return path


# Job 1469: tools no scrum session uses (headless ScheduleWakeup dies with the process; scrum runs no Workflow, review
# findings go to files). Dropping their schemas cuts ~5k tokens from every turn's re-read, measured with `claude -p`.
UNUSED_TOOLS = ("ReportFindings", "ScheduleWakeup", "Workflow", "ListAgents")


def spawn(root: Path, job_id: str, action: str, prompt: str | None = None, flags=("--permission-mode", "acceptEdits"),
          model: str | None = None, account: str | None = None, nice: int = SESSION_NICE,
          caller: int | None = None, hot_hold: bool = True, now_task: bool = False) -> tuple[subprocess.Popen, str]:
    """Start `claude -p <prompt> <flags>` in the repo, detached, logging to scrum/runs/, and set the job's runlog and account.
    A job on the board whose session reads alive (session_alive_fn, ps unreadable counting as alive) launches nothing:
    LiveSession (a SystemExit) names it. `caller` (`B spawn`'s caller_claude_pid) is left out of that scan, so the job's
    own session may hand it off (a simple hand-off, a cloud-home auto-migrate). A job not on the board is never checked.
    start/resume/run-all/cloud-home/rework/approve get `--model <Orchestrator model>` (or `<Big ticket model>`, see orchestrator_model) unless `model` is given.
    `account` None: pick_account, preferring the job's recorded account; with none free, the one whose limit ends soonest
    (the recorded account on a tie), else the first (Trevor's Play and Resume are never refused on usage). Any account but the first runs with
    CLAUDE_CONFIG_DIR=<its dir>; the first runs with CLAUDE_CONFIG_DIR removed. The session runs at `nice` (SESSION_NICE;
    the UI sweep passes 19). `flags` without their own get --strict-mcp-config and --settings spawn_settings(...); a job
    whose job_lane is not simple runs with CLAUDE_CODE_DISABLE_CLAUDE_MDS=1 and CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, and `flags` without --disallowedTools get UNUSED_TOOLS. With `hot_hold` (the `B spawn` CLI passes
    False), a `start` of a board job at stage spec with no `shop` field launches nothing while hand_hold(root) gives a
    reason (with `now_task`, serve.spawn's now task, no CPU load reason), or heavy_cap_reason(root, job) gives one (job 1314: a heavy job at this Mac's heavy cap): queue_start queues it,
    note_queue_gate names it (heavy_cap or hot_mac, job 1780) and HeldStart (a SystemExit) says so (job 1312). Returns (proc, log path relative to root)."""
    root = Path(root)  # a chat hand-off passes a str
    if not SPAWN_ID_RE.fullmatch(job_id):
        raise SystemExit(f"bad spawn id {job_id!r}")
    if not SPAWN_ACTION_RE.fullmatch(action):
        raise SystemExit(f"bad spawn action {action!r}")
    if model is not None and not MODEL_RE.fullmatch(model):
        raise SystemExit(f"bad model {model!r}; must match {MODEL_RE.pattern}")
    if job_id.isdigit():  # job 1846: `start 2577` recorded no pid or runlog, so the watchdog ran a second session beside the live one
        try:
            ids = [j["id"] for j in read_board(root)["jobs"] if j["id"].startswith(f"{job_id}-")]
        except (SystemExit, OSError):
            ids = []
        if len(ids) != 1:
            raise SystemExit(f"bare job number {job_id}: " + (f"{len(ids)} board jobs start with it ({', '.join(ids)})" if ids else "no board job starts with it"))
        job_id = ids[0]
    if model is None and action in ("start", "resume", "run-all", "cloud-home", "rework", "approve"):  # job 1261: run-all and cloud-home no longer run on the CLI default Opus; job 1344: rework and approve too
        model = orchestrator_model(root, job_id)
    prompt = prompt if prompt is not None else f"/trevskills-scrum {action} {job_id}"
    accs = accounts()
    try:
        job = find(read_board(root), job_id)
    except (SystemExit, OSError):  # not on the board (run-all, digest, weekly), or no board yet
        job = {}
    if job and session_alive_fn(skip=({caller} | ancestor_pids()) if caller else None)(job):  # job 1329: caller's whole tree  # job 1275: two sessions on one job fight over its worktree
        pid = job.get("pid") if job.get("pid") != caller else None  # the caller's own pid is not the live one
        raise LiveSession(f"job {job_id} already has a live session (pid {pid or 'unknown'})")
    if hot_hold and action == "start" and job.get("stage") == "spec" and not job.get("shop") \
            and (why := hand_hold(root, now_task=now_task) or heavy_cap_reason(root, job)) and queue_start(root, job_id, prompt):
        only = main_only_reason(root, job_id)  # job 3106: never promise the shop for a job it cannot take
        then = (f"Main Mac only ({only}): it starts here once this Mac's guard clears" if only else
                "the shop Mac takes it when a worker has room, else it starts here once this Mac's guard clears")
        why = f"job {job_id} queued, not started on this Mac: {why}; {then}"
        note_queue_gate(root, job_id, "heavy_cap" if "heavy_cap(" in why else "hot_mac", reason=why)  # job 1780
        raise HeldStart(why)
    if account is None:
        recorded = job.get("account")
        if recorded and str(job.get("reset") or "").isdigit() and time.time() >= int(job["reset"]):
            recorded = None  # its seven_day window reset since: fallback_account no longer favours it
        # job 1184: never prefer the recorded account, so a restart takes the primary whenever it has room
        account = pick_account(time.time())[0] or fallback_account(time.time(), recorded)
    acc = next((a for a in accs if a.name == account), accs[0])  # an unlisted account (its dir gone) runs on the first
    if why := hard_stop(acc.name, time.time()):
        raise HardStop(f"job {job_id} not started: {why}")
    env = dict(os.environ, CLAUDE_NOTIFIER_DISABLE="1",  # board.py plays scrum's sounds
               CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS="0")  # -p kills background agents 10 min after the last turn otherwise
    account_env(acc, env)
    env["SCRUM_SPAWN"] = "1"  # job 1261: simple-fit tells a spawn session from Trevor's interactive one
    if job_lane(root, job) in ("simple", "task"):  # its orchestrator writes the code (a task session runs skills by the global rules), so it keeps CLAUDE.md and the rules
        env.pop("CLAUDE_CODE_DISABLE_CLAUDE_MDS", None)  # a Run-all parent's own setting is inherited otherwise
        env.pop("CLAUDE_CODE_DISABLE_AUTO_MEMORY", None)  # job 1481: so is its memory setting (a spawned session sets it)
    else:  # job 1253: every other orchestrator writes no code; CLAUDE.md, rules and AGENTS.md cost ~30k tokens a start
        env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
        env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"  # job 1469: the memory index (~0.7k tokens) is never used by an orchestrator
    logs = root / "runs"
    logs.mkdir(exist_ok=True)
    log = logs / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{action}-{job_id}.log"
    mcp = None  # job 1365: edit-vector and edit-photo jobs load their one MCP server
    if "--mcp-config" not in flags:
        try:
            kind = job.get("kind") or edit_kind((root / "jobs" / job_id / "feature.md").read_text(errors="replace"))
        except OSError:
            kind = None
        mcp = edit_mcp_config(root, kind) if kind else None
    band = in_band(acc.name, time.time())  # Trevor 2026-12-19: 90%+ weekly runs at medium effort
    argv = [CLAUDE, "-p", prompt, *(("--model", model) if model else ()), *flags,
            *(() if "--strict-mcp-config" in flags else ("--strict-mcp-config",)),  # job 1253: no MCP server loads
            *(("--mcp-config", str(mcp)) if mcp else ()),
            *(() if "--settings" in flags else ("--settings", spawn_settings(acc.dir, root.parent, "medium" if band else None))),
            *(() if {"--disallowedTools", "--disallowed-tools"} & set(flags) else ("--disallowedTools", *UNUSED_TOOLS))]  # job 1469
    try:
        with open(log, "w") as fh:
            proc = subprocess.Popen(argv, cwd=root.parent,
                                    stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                                    env=env)
    except OSError:  # never started (e.g. the claude CLI missing mid-update): no empty log that reads like a dead session
        log.unlink(missing_ok=True)
        raise
    if getattr(_READINGS, "cache", None) is not None:
        _READINGS.cache.clear()  # job 2309: the new session changes the machine readings (job 624)
    try:  # job 958: below Trevor's apps (its tools inherit it); not taskpolicy -b, which pins to the efficiency cores
        os.setpriority(os.PRIO_PROCESS, proc.pid, nice)
    except (OSError, TypeError):  # already exited, or a test's mock pid
        pass
    proc.account = acc.name  # the account the session really runs on; serve.spawn records it in RUNS
    try:  # the run log link reads this; a job that isn't on the board (run-all, digest) has no row to set
        cmd_set(root, job_id, [f"runlog=runs/{log.name}", "tty=", "outcome=", f"account={acc.name}", f"reset={seven_day_reset(acc.name)}", f"host={this_host()}", f"band={'true' if band else ''}"], unpause=True, spawn_pid=proc.pid)  # Play starts on a paused job; a stale interactive tty would still match the hook and liveness checks
    except SystemExit:
        pass
    return proc, f"runs/{log.name}"


if __name__ == "__main__":
    sys.exit(main())
