# Digest

Learns from finished jobs and from every process the scrum runs (`$D/processes.md`). It runs from the main checkout (Setup applies, but not the Prerequisites: it needs no remote and no `gh`), and it never opens a PR or merges a branch; its only push is step 4's applied repo edits to origin's default branch. It never edits an agent, skill, rule or memory file itself. It never asks Trevor: step 4 applies, queues or skips every proposal, then trims the digested job folders.

Each registered project's questions.log holds stop lines: kind `ask`, `stall`, `machine`, `refused` or `bigboy`, each with `date`, `project`, `job`, `kind` and `reason`. A kind `note` line holds the text Trevor typed with Send back or Discuss (`action`, `note`), and a pick line may carry the `note` he typed with his answer. A digest is also due once questions.log grows 15 lines of its own project since the last digest and that digest is 6 hours old, so `B digest-start` can claim zero jobs. The reader writes a `## Stops` section from those lines, and a `backlog` proposal is queued by `--digest-auto` and reported under `applied`.

1. Run `B digest-start` (Bash timeout 600000). Under the board lock it claims every `done` job that's in no earlier digest, and every usage-window scorecard no earlier digest lists, and prints `{"id", "jobs", "windows"}`. If `id` is null, say there is nothing to digest and stop. Otherwise `D=$F/digests/<id>`; run `B pipeline-fit <id> > $D/pipeline-fit.json`, then `B digest-trevor <id>` (Bash timeout 600000), which writes `$D/trevor.md` from Trevor's own words, then `B digest-questions <id>`, which writes `$D/questions.md` (the `## Repeated questions` and `## Stops` sections computed from questions.log, `runs/` names and trevor.md's `Since:` line, for the reader to copy), and `B process-health <id>` (it writes `$D/health.json`); a non-zero exit of any of them is named in the report only and never stops the digest. `$D/windows.json` (the claimed usage-window scorecards) already sits in DIGEST_DIR beside `pipeline-fit.json` for the reader, and `$D/history.md` (the last 5 earlier digests' proposals across all projects, plus backlog items closed in 14 days) for the digester. `B digest-start` also writes `$D/processes.md`: each process in `board.PROCESSES`, its `processes.log` lines since the last digest and its state files; and `$D/waste.md`: every project's `waste.log` catches (wasted work such as two sessions on one job) since the last digest, counted by kind; and `$D/tokens.md`: what each claimed job cost by agent, round and model since the earliest claimed job was created (at most 7 days back), its tokens per added line, and the costly jobs flagged and why.
2. Spawn `scrum-digest-reader` (see **Routing**) and wait for it. Prompt:
   ```
   DIGEST_DIR=$D
   JOBS_DIR=$F/jobs
   Write notes.md for this digest.
   ```
   If `$D/notes.md` is missing or its first line isn't exactly `DIGEST NOTES` (`head -1 "$D/notes.md"`), spawn it once more. If it still fails, write `$D/error.md` containing the one line `digest reader produced no notes` and stop.
3. Spawn `scrum-digester` and wait for it. Prompt:
   ```
   DIGEST_DIR=$D
   PROJECT=$F/project.md
   Write proposals.json for this digest.
   ```
   If `python3 -m json.tool "$D/proposals.json"` fails, or the file has no `proposals` list (`python3 -c 'import json,sys; sys.exit(not isinstance(json.load(open(sys.argv[1])).get("proposals"), list))' "$D/proposals.json"` exits non-zero), spawn it once more. If it still fails, write `$D/error.md` containing the one line `digester produced no valid proposals` and stop.
4. If the `proposals` list is empty, run `B digest-trim <id>`. Otherwise run `python3 ~/.claude/skills/trevskills-scrum/serve.py --digest-auto <id> --dir $F`. It prints `{"applied": [{"id", "target", "why"}], "queued": [{"id", "target", "why", "reason"}], "skipped": [{"id", "target", "reason"}], "job"}` and trims the digest. `applied` proposals are already edited (repo edits committed and pushed to origin under board job `job`, then main fast-forwarded; global files and git-ignored `scrum/*.md` files written in place after a backup); `queued` ones became backlog items; `skipped` ones were not applied and never will be. Report each applied proposal as `<pid> → <target>: <why>` and the commit's job id, then each queued proposal as `<pid> → <target> queued: <reason>`, then each skipped proposal as `<pid> → <target> skipped: <reason>`.
5. After step 4 (either branch), run `B rank-backlog --all` (Bash timeout 600000). It re-ranks every open backlog item under the source rule: Trevor's items stay at p:4 or p:5, back items at p:1, agent items at most p:3 unless Jev confirms a `Critical:` one, and an item Jev finds unnecessary drops to p1 (Trevor's keep their floor). A failure or timeout is named in the report only; the digest is already done.

**A refused write** (Digest and Weekly): when a write into the digest folder is refused, never save the work to `/tmp`; put the whole proposals JSON in your final report instead. serve.py writes `error.md` (`session ended without proposals.json`) for a session that ends with neither file.

## Weekly

The cross-project weekly digest. serve.py's watchdog (`weekly_tick`) claims it in the last 2 days of the 7-day usage window, only while Fable has room, and starts `/trevskills-scrum weekly-digest <NNN>` headless in the trevskills-scrum project. It reads that week's done jobs from every registered project. It runs from the main checkout like **Digest**, and never edits an agent, skill, rule or memory file, pushes, merges or opens a PR. Every proposal goes to Trevor as a question; none is applied here. A repo edit gets **Build it** / **Skip it** on its repo's board, and a global edit (`~/.claude/CLAUDE.md`, `~/.claude/rules/`, the repos-level `.claude/rules/`) gets **Apply it** / **Skip it** on the trevskills-scrum board. It never runs steps 1, 2 or 4 above, so no per-project digest is started, trimmed or applied.

1. `W=<weekly_dir>/<NNN>`, where `<weekly_dir>` is `<trevskills-scrum repo>/scrum/weekly`, the git-excluded folder beside `scrum/digests/` (board.py `weekly_dir()`; headless sessions cannot Write under `~/.claude`). If `$W/jobs.txt` is missing, say there is no such weekly digest and stop.
2. Spawn `scrum-digester` with Agent override `model: "fable"` and wait for it. Prompt:
   ```
   WEEKLY_DIR=$W
   Write proposals.json for this weekly digest.
   ```
   If the Agent tool rejects that model, write `$W/error.md` containing the one line `fable unavailable` and stop. Never respawn it without the override. Check `$W/proposals.json` exactly as step 3 above checks `$D/proposals.json`: on a failure, spawn it once more with the same override; if it still fails, write `$W/error.md` containing the one line `digester produced no valid proposals` and stop.
3. Run `python3 ~/.claude/skills/trevskills-scrum/serve.py --weekly-ask <NNN>`. It prints `{"asked": [{"id", "project", "job"}], "skipped": [{"id", "reason"}]}`. Each `asked` repo edit is now a needs-human job on its project's board with **Build it** and **Skip it**; each `asked` global edit is one on the trevskills-scrum board with **Apply it** (serve.py `weekly_apply` writes it in place after a backup) and **Skip it**; each `skipped` one never will be. Report each asked proposal as `<pid> → <project> <job>`, then each skipped proposal as `<pid> skipped: <reason>`.
