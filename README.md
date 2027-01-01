# Trevskills Scrum

`/trevskills-scrum <feature>` turns a feature request into a squash-merged PR. A spec writer, a builder, four parallel reviewers and an approver hand off through markdown files, and a one-file dashboard shows each job's progress.

```
feature → spec-writer → builder → check gate → security · ux · ui · code → approver
                           ▲          (tests/lint/build)   (wait for all;       │
                           │                               code runs codex too) │
                           └──────── CHANGES, round < 2 ◄───────────────────────┤
                                                    APPROVE → PR → CI → squash-merge
                                                    REWORK  → one more round (once)
                                                    ESCALATE → needs-human (hard stops only)
```

**Codex as a second model family, read-only only.** `scrum-review-code` runs `codex exec review` in the background once per round while it does its own review, confirms each finding, and tags the ones it keeps `(codex)`. Codex never edits, never spawns agents, and adds no step: if it fails, or hasn't finished 10 minutes after it started, the review notes `codex: skipped`, which never passes or fails the round. Both engines share one rubric, `codex/AGENTS.md`.

**Escalates only for:** DB schema/migrations, money, auth, secrets, a blocked builder, or infrastructure (no `gh`, or merge conflicts or CI still failing after 2 automatic fixes). The approver decides everything else. It runs on Opus, or on Sonnet when the round is all green (check PASS, every review PASS, no schema files, not a conflict round).

**E2E reviewer (optional).** When `scrum/project.md` has an `E2E:` line that isn't `none`, `scrum-review-e2e` replays the saved Playwright specs, covers changed UI that has none, and sorts failures into real bug, stale test or flake. It runs when the E2E check fails and when the diff touches `UI globs`; a `real bug` makes the round `CHANGES`.

**Skips the ux and ui reviewers** when no file in the diff matches `UI globs` in `scrum/project.md`; the orchestrator writes their review files as `VERDICT: PASS`. A missing or `none` line means all four run.

## Install (once)

```bash
brew install gh && gh auth login   # needed to open and merge PRs
./install.sh                       # links skills/trevskills-scrum, skills/trevskills-e2e and agents/* into ~/.claude
```

`install.sh` also links `codex/AGENTS.md` to `~/.codex/AGENTS.md` (or `$CODEX_HOME/AGENTS.md`), the review rules Codex reads. It refuses to replace a real file there.

## Use (in any repo, from its main checkout)

| Command | Does |
| --- | --- |
| `/trevskills-scrum <feature>` | runs a new job |
| `/trevskills-scrum simple "<feature>"` | makes the change in the job's own worktree with no subagents, runs the checks, then squash-merges it as a PR |
| `/trevskills-scrum lilguy "<task>"` (or `task`) | does a one-off task that is not a code change (a text, an email, a skill run, a check) right away and writes what it did to the job's report.md: no spec, worktree, PR or review |
| `/trevskills-scrum next` | runs the first `- [ ]` item in `scrum/backlog.md` |
| `/trevskills-scrum approve <id>` | merges a needs-human job |
| `/trevskills-scrum rework <id> "<feedback>"` | sends a job back to the builder with 2 more rounds |
| `/trevskills-scrum discuss <id> ["<note>"]` | talks a stopped job through with you first, then runs the approve or rework you agree on (dashboard: Discuss first) |
| `/trevskills-scrum cloud [N]` | runs up to N backlog items in cloud sessions (see Cloud lane) |
| `/trevskills-scrum` | shows the board |

## Dashboard

One dashboard shows every project. Each repo joins it automatically the first time `/trevskills-scrum` runs there, and its jobs and backlog stay in that repo's `scrum/` folder.

- **App:** run `./app/make-app.sh` once to build **Trevskills Scrum.app** in `~/Applications`, then drag it to your Dock. Clicking it starts the server if needed and opens the dashboard in its own window.
- **Or by hand:** `python3 ~/.claude/skills/trevskills-scrum/serve.py`, then open http://localhost:8765.

Each card carries a project tag, and the **All projects** menu filters to one project.

- Cards move across the stages, and each review round is one row of reviewer chips.
- A stuck (needs-human) card opens with **Approve & merge** and **Send back to builder**. Each click starts a background `claude -p` run, logged to `scrum/runs/`, and the card shows "● running" until it finishes.
- **Backlog** opens the queue:
  - **+** adds an item, and Sonnet estimates it in Fibonacci points (1 2 3 5 8 13, colour-coded). Change the points or text inline.
  - ↑/↓ reorders the queue; `/trevskills-scrum next` takes the top item.
  - ▶ starts a job now, and ✕ deletes an item. Both ask once on the button.
- A card whose job has a `routing.log` shows one tag per routed step, such as `builder cloud` or `codex-review skip`; hover for the model, seconds and outcome. The header shows Claude and Codex 5h and weekly use, refreshed every minute.
- **Pipelines** shows each pipeline's chart with each agent's model, in tabs: All (the orchestrator fanning out to all four), Fast, Standard, Debug, BigBoy and Maintenance. Click an agent for its prompt, tools and skills; **+** adds an installed skill to its frontmatter (live on the next spawn, and an uncommitted change in this checkout).

The server listens on localhost only and refuses requests from other websites.

The first run writes `scrum/project.md` (stack, test/lint/build commands, convention files). Edit it if detection got something wrong. To run several jobs at once, open several Claude sessions; each job gets its own worktree.

## Phone connector (MCP)

`skills/trevskills-scrum/mcp_bridge.py` lets a Claude chat (phone, voice, web) see what's waiting on you, answer a stopped job's question, approve or rework it, and add or start backlog items. It forwards every call to the dashboard's own JSON API, so the dashboard's checks still apply.

Claude's connectors call in from Anthropic's servers, which can't reach the tailnet, and claude.ai only connects on port 443, which on this Mac is the dashboard, so a Vercel project, scrum-phone (`https://scrum-phone.vercel.app`, source `~/Developer/home/claude/scripts/scrum-phone`), forwards `/mcp/<secret>` to this Mac's `:8443/mcp` through Tailscale Funnel. `~/.claude/trevskills-scrum/mcp-public-url` (one line, that address) makes `--print-url` print it; without the file it prints the tailnet address. The dashboard on :8765 stays tailnet-only. Every request needs the secret in `~/.claude/trevskills-scrum/mcp-secret` (made on first run, 0600). Anyone with the URL can start jobs and merge PRs, so keep it private. To rotate it, delete the file and restart.

```bash
python3 ~/.claude/skills/trevskills-scrum/mcp_bridge.py --launchagent    # runs it now and at login, on 127.0.0.1:8766
tailscale funnel --bg --https=8443 --set-path=/mcp http://127.0.0.1:8766/mcp   # expose only /mcp
python3 ~/.claude/skills/trevskills-scrum/mcp_bridge.py --print-url      # the connector URL, secret included
```

When the bridge starts it also installs `connector_watch.py` as the LaunchAgent `com.trevskills.scrum-watch`. The watch probes the bridge, the dashboard and the public address, restarts the bridge or `serve.py` when one stops answering, and texts you once when an outage passes 3 minutes while the Mac is awake. It logs to `~/.claude/trevskills-scrum/connector-watch.log`. To check that it is loaded, probing and that `serve.py` runs above the job sessions:

```bash
python3 ~/.claude/skills/trevskills-scrum/connector_watch.py --check     # exit 0 when all is well, else says what is not
```

In Claude: Settings → Connectors → Add custom connector, then paste that URL. Three tools, `read`, `act` and `decide`, each taking an `action` and a `params` object (flat inputs and an old tool name still work, unlisted). The three are fixed for good, so Claude asks you to allow them once: a new phone ability is a new action, never a tool change, and `tests/mcp_tools_list.json` holds the list byte for byte. The read action `actions` lists every action and its inputs. Actions: `call_status` (whether a send or answer whose reply was lost was done), `scrum_waiting`, `scrum_job`, `scrum_answer`, `scrum_job_action` (approve, rework, resume, pause), `scrum_board`, `scrum_backlog`, `scrum_add`, `scrum_run_next`, `scrum_projects`, `scrum_map` (reads `~/.claude/scrum-map.md`; with `note` set it returns that note of the Claude structure map instead, so a chat starts at note `index`), `scrum_find`, `send_me_text`, `empty_trash` (permanent: empties the main Mac's Trash and iCloud Drive Trash right away, never an external drive's, with no job or Claude launch, so it works under the scrum launch floor), `message_draft` (Message Helper writes a text, Instagram DM or reply email and returns its exact words; a `draft_id` with new facts redrafts it), `message_send` (sends that draft after his yes, quoted as `his_yes`; a reply to a vendor's email needs no yes), `notes_search`, `notes_read`, `scrum_messages` (a read-only digest of the last 1 to 30 days, default 7, of texts, WhatsApp, OWA Instagram DMs and calls per person; 1 to 7 days answer at once from `~/.claude/trevskills-scrum/messages-list.json`, which the connector updates about every 30 seconds with `messages_feed.py`, Instagram about every 5 minutes, `as_of` says when it was read and `fresh` reads again first; 8 to 30 days run `python -m message_manager.core.recent_activity` on the Mac; `python3 skills/trevskills-scrum/messages_check.py` times one call through the public address; it sends and marks nothing, so a chat can run `trevskills-owa-message-check urgent` with its own Gmail connector), `print_ink_label` (prints One With Arts' ink label for an ink or tub, 1 to 5 copies, on `upstairs` POLONO_PL60 or `downstairs` Knaon_Printer_1 over `ssh shopmac`; try it with `python3 skills/trevskills-scrum/ink_label.py --dry-run --tub 121`), `open_order` (puts a One With Arts order, by order number or customer name, on the `main` or `shop` Mac's screen in Chrome and says opened only once the front tab shows it; try it with `python3 skills/trevskills-scrum/open_order.py --dry-run --order 560 --mac shop`) `owa_orders` (read-only: One With Arts' live orders under the dashboard's column titles, Needs Review to Payment Needed, or one `column`, each with due date, pieces, garments and prints; no price or contact detail), `owa_top_customers` (read-only: One With Arts' top customers or businesses by total or order count, with date, order size and difficulty filters, each with its difficulty and opt-outs), `owa_schema` (read-only: the tables and columns `owa_query` may read), `owa_query` (read-only: one checked SELECT on One With Arts' database, at most 200 rows, run as the `claude_read` role, which gets no password, token or other secret column; it and `owa_schema` work only after `python3 ~/.claude/skills/trevskills-scrum/owa_read.py --setup` has run once) `owa_customer`, `owa_order_detail` and `owa_recent_quotes` (read-only: one customer by name, one order by number, the newest orders; fixed SELECTs on the same `claude_read` read) `owa_order_discount` (sets a discount or credit on a One With Arts order: previews the before and after numbers, saves only with `confirm` after your spoken yes; needs `AGENT_API_TOKEN` in the onewitharts checkout's `.env.prod`) `botwork_needs` (read-only: each botwork Mac's Needs you jobs, with project, title, the ask and how long it has waited, from one `ssh` per Mac over its `~/ClaudeProjects/*/jobs/*.md`; Macs from `~/.claude/trevskills-scrum/botwork-hosts.txt`, default `chang weslee korbin`; try it with `python3 skills/trevskills-scrum/botwork_needs.py`) `save_defect_photo` (saves the photo of a defective garment he texted to himself in the last 60 minutes under `~/Developer/defect-photos/order-<order>/`, named with its order, garment, color, size and defect, a shirt he says is fine kept apart in its `fine/` folder; on the Mac, `python3 skills/trevskills-scrum/defect_photo.py --order N --garment G --color C --size S --defect D --file PATH` saves a given file, `--fine` for a fine one) `handoff` (reads the left off note, or adds, changes or removes one line in its `open`, `timers`, `drafts` or `sent` section; it is the memory note `voice-chat-handoff`, made with empty sections when missing) `mistake` (one line per chat mistake, `{at, words, happened}`, in `~/.claude/trevskills-scrum/phone-mistakes.log`, never a job) and `memory_save`. Every new chat on either account opens with the 27 numbered rules of `phone-chat-rules.md`, a line pointing at scrum_map note `phone rules` (the newer rules and the open orders), and the left off note's open items, all within the first 3,999 characters because claude.ai cuts the rest near 4,000; then the know-this part, the "Waiting on you" line, the tool hints, the actions and the open orders. `scrum_add` refuses an item that looks like open work already queued or running and returns the matches, unless `force` is true. `scrum_add` takes an optional `approved_by_trevor` (`{draft_id, person, channel, message}`, the Message Helper draft Trevor heard and said yes to in the chat) only with urgency `now`; serve.py writes it to `jobs/<id>/approval.json`, never `feature.md`, and `board.py approval-check <id> --to <person> --message <text>` prints `approved: true` only for that exact pair while the draft is unsent and under an hour old. `send_me_text` sends an iMessage from the Mac's Messages app, and only to the number or Apple ID saved in `~/.claude/trevskills-scrum/notify-to` (for example `echo '+1…' > ~/.claude/trevskills-scrum/notify-to`). The first send asks macOS to let the bridge control Messages. To turn it off, run `tailscale funnel --https=8443 --set-path=/mcp off`, never `funnel --https=8443 off` (8443 "/" is OWA Vectorize, vc-trace, 127.0.0.1:8787).

The local files on the Mac are the source of truth, and the connector says the same rule to every chat (the full text is the structure map note `what lives where`, read with `scrum_map` note `what lives where`). `notes_search` and `notes_read` reach only the local notes: the home memory folder, `~/Developer/home` (`CLAUDE.md`, `claude/`, `repos/`), `~/.claude/scrum-map.md`, each folder linked from `~/.claude/skills`, `~/Developer/repos/.claude` and `~/Developer/repos/nextjs/.claude`, and each registered project's `CLAUDE.md`, `AGENTS.md`, `README.md`, `.claude/`, `docs/`, `skills/` and `agents/`, never a secrets file, a job file under `scrum/` or a link out of those folders. The connector keeps an index of the searchable files in memory (`notes_index.py`), and `python3 skills/trevskills-scrum/notes_timing.py` prints how long the logged searches took (`--bench` times the index on this Mac). `memory_save` writes a short fact or preference to a memory note in `~/.claude/projects/<home repo folder>/memory` and lists it in `MEMORY.md`; it adds to an existing note rather than starting a second one on the same topic, and a retried call changes nothing. `take_note` queues each thing he teaches in his own words, and `scrum-note-taker` files the queued notes together, each in its one file, once he stops talking or says save. Shop, pricing, business and code knowledge goes to its repo or skill as a knowledge save job through `scrum_add`, never a hand edit. No note holds a password or key, and claude.ai memory holds only pointers to these places.

The Claude structure map is a set of linked notes on where every CLAUDE.md, rules file, chat topic file, skill, agent, hook, setting and memory folder lives, for the home repo, `~/.claude` and each registered project, plus a `suggested moves` note (repeated text, names defined twice, oversized files, memory notes MEMORY.md does not list). It names files, links them and keeps the one-line description from their frontmatter; it copies no file body and never opens secrets files. The connector builds it fresh on each `scrum_map` call with a `note` and writes nothing. To browse it in Obsidian, write it to a folder outside any git repo (it refuses one inside), then open that folder as a vault; run it again to refresh it. It removes only notes an earlier run wrote, and leaves your own files and `.obsidian/` alone:

```bash
python3 ~/.claude/skills/trevskills-scrum/claude_map.py               # writes ~/Developer/claude-map (or CLAUDE_MAP_DIR)
python3 ~/.claude/skills/trevskills-scrum/claude_map.py --out ~/Notes/claude-map
```

## Change the scrum

- Agents: `agents/scrum-*.md` (including `scrum-review-e2e`, which loads the `trevskills-e2e` skill). A repo can override one with its own `.claude/agents/<same name>.md`.
- E2E flow: `skills/trevskills-e2e/SKILL.md`, also runnable directly as `/trevskills-e2e`
- The loop: `skills/trevskills-scrum/SKILL.md`
- Review rules shared by Claude and Codex: `codex/AGENTS.md`
- Tests: `python3 tests/run_parallel.py` (all modules, one shard per CPU); one module: `python3 -m unittest tests.test_<name>`; the Go git-guard hook: `cd skills/trevskills-scrum/gitguard && go test ./...` (`tests/test_gitguard.py` runs it when Go is installed)

## Cloud lane

`/trevskills-scrum cloud [N]` runs up to N (default 4) backlog items in Claude Code cloud sessions (claude.ai/code), paid by cloud-session credit instead of the weekly plan. Each session first reruns `cloud/setup.sh` to refresh the skill, since the environment caches an old copy, verifies its skill copy (`~/scrum` HEAD matches origin main and `lanes/cloud.md` has the Artifacts step, else it stops as needs-human), reads SKILL.md from disk instead of the skill text loaded at session start, then runs the normal pipeline and squash-merges its own `[scrum <id>]` PR, or labels it `scrum:needs-human` with a comment saying why. `/trevskills-scrum cloud-sync` (also run by `cloud` and bare `/trevskills-scrum`) moves those results onto the board. Its PR lookup and board update are plain Python, `board.py cloud-sync` (one GitHub REST call, no LLM), and the dashboard server runs that every 10 minutes while any job is in stage `cloud`, so a merged or stopped cloud job lands without a session. Each cloud job also pushes its folder to a `scrum-artifacts/<id>` branch that `cloud-sync` fetches into the local board (follow-ups go to the backlog) and then deletes. When the poll moves a job with such a branch, or one stopped on a schema or agent-rules hard stop, the server starts a headless `/trevskills-scrum cloud-home <id>` for just that work. Before each batch the orchestrator checks the cloud-session credit, with no Chrome read: the balance from https://claude.ai/settings/usage is typed on the dashboard and cached for 7 days in `~/.claude/trevskills-scrum/cloud-credit.json` (the dashboard also shows the owa account's API credit grant, typed the same way into `api-credit.json`), and a batch runs with no question while that value is under 7 days old and above $25 plus $5 per job dispatched since. Otherwise an interactive session asks Trevor once for the balance and refuses under $25, and a headless one refuses until it is typed on the dashboard. The rules are in `skills/trevskills-scrum/lanes/cloud.md`.

Set up the cloud environment once:

1. At claude.ai/code, open the environment menu and add an environment named `scrum`, with network access **Trusted**.
2. Setup script: `curl -fsSL https://raw.githubusercontent.com/trevorwhecht/scrum/main/cloud/setup.sh | bash` (or paste [cloud/setup.sh](cloud/setup.sh)). It clones this repo to `~/scrum` and runs `install.sh`, so the session loads the same skill and agents through symlinks, never a copy; it also installs Playwright and Chromium for the dashboard browser tests. Add the project's own setup after it, such as `service postgresql start` when its tests need Postgres.
3. Environment variables: whatever the project's tests need from `.env` (cloud sessions have no `.env`).
4. Copy the environment's id (`env_...`). If the settings page doesn't show it, ask any cloud session to run its `list_environments` tool. Add `- Cloud environment: env_...` to the project's `scrum/project.md`. Without that line, `claude --cloud` uses your default environment.

## Routing

Every agent runs on cloud Claude. `local/route.py codex-review` answers `skip` when Codex is not installed or its 5h or weekly quota is at its threshold, and `cloud` otherwise; every step is logged to `routing.log`. See [local/README.md](local/README.md).
