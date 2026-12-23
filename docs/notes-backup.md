# Notes backup

Once an hour the Mac copies Trevor's Claude notes to the private GitHub repo `<owner>/claude-notes`, where `<owner>` is the GitHub account `gh` is signed in to. The Mac is the only writer. The phone, an Android tablet and Claude chats only read it.

- Script: `skills/trevskills-scrum/notes_backup.py`. serve.py's `notes_backup_tick` runs `notes_backup.py push` once an hour, and once after the Mac wakes from a long sleep.
- Local clone: `~/.claude/trevskills-scrum/notes-backup`. Never edit it by hand.
- State: `~/.claude/trevskills-scrum/notes-backup.json` (last try, last good run, any failure, the left-out list).

## What is copied

- Every note the phone connector's `notes_search` can reach: the home memory folder, the home repo's `CLAUDE.md`, `claude` and `repos` folders, every skill, the scrum map, and each registered project's `CLAUDE.md`, `AGENTS.md`, `README.md`, `.claude`, `agents`, `docs` and `skills`.
- Every `.md` under each `~/.claude/projects/*/memory` folder, for every project.
- Each note sits at `notes/<its path under the home folder>` with each leading dot dropped, so `~/.claude/` is `notes/claude/`. The bytes are unchanged.
- The Claude map (`claude_map.py`) as one `.md` per map note at the top of the repo. `index.md` is the hub, and each `[[link]]` opens in Obsidian.
- `README.md` (what a chat needs to know, and the left-out list), `.gitignore` (it ignores `.obsidian/`) and `.notes-manifest.json` (each copied file and its path on the Mac).

## Left out

- A file whose name, or a folder name above it inside its root, looks like a secret, login, key, dump, database or export. These are never opened.
- Message folders: `threads`, `conversations`, `transcripts`, `messages`, `chats` and `message-helper-drafts`. These are never opened.
- Anything under a registered project's `scrum/` folder, and any file that is not a `.md`.
- A note that holds a secret value: a key block, a token, a password inside a URL, or a `NAME_TOKEN=value` line. The note is read and scanned, then left out, and the rest of the backup still goes.
- The second of two notes that would land on one path in the copy.

`README.md` in the repo and the status command list every left-out file by path, line and reason. Neither shows the matched text. To get a flagged note backed up, take the secret out of it; the next hourly run copies it.

    python3 ~/.claude/skills/trevskills-scrum/notes_backup.py status

## Safety

- Before every push the script asks GitHub for the repo's visibility and pushes only when the answer is `PRIVATE`. A public repo, or an answer it cannot read, stops the push.
- A missing repo is created private.
- The script never pulls, merges, amends, resets or force pushes. Each change is one new commit, so GitHub keeps every older version of every note.
- A Mac with no clone yet (its first run, or after the clone was lost) takes over a repo that already exists: once GitHub says the repo is private, the run fetches its history and adds its own commit on top. A repo that is not private is never fetched.
- When the Mac's clone has commits of its own and the repo holds a commit the clone lacks, the run fails with `remote has commits this Mac did not write`. Nothing is overwritten. To fix it, move `~/.claude/trevskills-scrum/notes-backup` aside; the next run starts a new clone from the repo and adds its commit on top.
- A run that has failed for a day adds one item to the scrum's manual checks and sends one text.

## Restore

To get every note back from GitHub into an empty folder:

    python3 ~/.claude/skills/trevskills-scrum/notes_backup.py restore ~/notes-restore

Each note is written at its path under the home folder, so `~/notes-restore/.claude/...` holds what was in `~/.claude/...`. The command refuses a folder that is not empty. Copy the files you need back by hand.

To check that the copy on GitHub matches the notes on the Mac:

    python3 ~/.claude/skills/trevskills-scrum/notes_backup.py verify

It prints how many notes are the same, different and missing, and exits 0 only when none is different or missing. A note edited since the last hourly run counts as different.

## Android tablet (Obsidian)

1. Install Obsidian from the Play Store.
2. On GitHub, open Settings, Developer settings, Fine-grained tokens, and make a token with only this repo (`claude-notes`) and Contents: Read-only. Copy it. It can read the notes and change nothing.
3. In Obsidian, make a new empty vault. Open Settings, Community plugins, turn on community plugins, then find and install the Obsidian Git plugin and turn it on.
4. In the plugin's settings, type your GitHub user name and paste the token.
5. Run the plugin's clone command with `https://github.com/<owner>/claude-notes` and let it finish.
6. In the plugin's settings, turn on pull on open (pull on startup), so the vault updates each time Obsidian opens.
7. Open `index.md`. Every link opens a map note; the notes themselves are under `notes/`.

Never edit a note on the tablet: the token is read-only, so an edit there stays on the tablet and blocks later pulls.

## Claude chats

1. In the Claude app, open Settings, Connectors, GitHub, and tap Connect.
2. When GitHub asks which repos, choose only selected repos and pick only `claude-notes`.
3. In a chat, add the repo from the GitHub connector when the Mac's connector does not answer.

A chat asks the Mac first (`notes_search`, `notes_read`, `scrum_map`). It reads the GitHub copy only when the Mac does not answer, starts at `index.md`, and says it is reading the copy, which can be an hour old.

## Not checked on a device

The Obsidian, Obsidian Git and Claude app menu names above were written without an Android tablet in hand. If a menu is named differently, fix the step here and in `ANDROID_TEXT` in `notes_backup.py`.
