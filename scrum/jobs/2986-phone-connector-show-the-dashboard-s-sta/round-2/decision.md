APPROVE
Restart: none
Prod check: none
## Rulings
- build.md Ruling (shop-room.json read beside projects.json, as board.py does): accept — matches board.py; same dir in practice.
- build.md Ruling (guard text attached to each pulse gate; lone guard becomes a guard gate; claimHold gates tagged claim_hold with project): accept — fits criterion 3.
- build.md Ruling (string machine usage shown as usage.machine): accept — harmless, keeps the reading visible.
- review-code round 1 finding 1 [blocking] (held / queued_launch jobs counted as running): fixed — is_running excludes queued_launch and a future limitResetAt; tested with jobs 5 and 6.
- review-code round 2 finding 1 [minor] (expired limitResetAt not yet resumed shows as running for about 2 minutes): defer — short over-count window in a read-only view; stays in the review file.
- codex round 2 P2 (runsOn "any" reported as mac): override — spec's mac rule and criterion 5 choose the runsOn fallback explicitly.
## Follow-ups
## Dropped
- 1 minor finding and 1 codex note stay in round-2 review files (non-blocking, read-only status view).
## Manual checks
- Restart the phone connector so scrum_status appears to chats: launchctl kickstart -k gui/$(id -u)/com.trevskills.scrum-mcp (it runs as a LaunchAgent on 127.0.0.1:8766, not something the orchestrator restarts), then call scrum_status from a chat.
## Merge summary
Title: Add scrum_status phone tool and show each job's Mac
- New read-only scrum_status MCP tool: per-Mac load and cool-down, gates holding work with how long, usage, running jobs and shop workers with room
- scrum_board and scrum_job results carry the Mac or shop worker each job runs on
- Held (limit-reset) and queued-launch jobs are not counted as running
- Tests in tests/test_mcp_bridge.py
