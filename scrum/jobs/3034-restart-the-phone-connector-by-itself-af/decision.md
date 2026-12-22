APPROVE
Restart: none
Prod check: none
## Rulings
- build Ruling (a bridge that is not listening counts as idle during the wait): accept — that is what spec criterion 4 says, and a restart then just starts the bridge, which is the safe direction.
- build Ruling (import closure read with ast from the checked-out mcp_bridge.py, siblings only when X.py exists): accept — matches the spec scope.
- review-code finding 1 [blocking]: fixed — in ace28402 merge.md now passes `--repo "$REPO"`, test_merge_md_phone_connector_restart asserts it, and the new test_repo_without_scrum_skills_is_unchanged covers repos that are not the scrum repo. I re-ran tests.test_bridge_restart and tests.test_mcp_bridge: 91 tests OK.
- review-code finding 2 [minor] (a failed inflight probe counts as idle): defer — the spec says a bridge that does not answer counts as idle, and a ThreadingHTTPServer still answers while busy. The finding stays in the review file.
- review-security note (old HEAD could be read as a git option): fixed — git diff now gets `--end-of-options` before the old HEAD, tested by test_old_head_cannot_become_a_git_option.
- check.md test failures: accept — tests/test_ink_label.py fails the same way on origin/main (shop-Mac PDF size), and test_dashboard_backlog_attach_browser passes when run alone (load flake). No new failure.
## Follow-ups
## Dropped
- 1 minor review finding (review-code finding 2, inflight probe timeout) stays in the review file.
## Manual checks
## Merge summary
Title: Restart the phone connector after a merge that changes it
- New bridge_restart.py: when a merge changes mcp_bridge.py or a module it imports, it waits until no tool call is running, kickstarts com.trevskills.scrum-mcp once, then checks tools/list against mcp_bridge.TOOLS and prints one `bridge:` line
- mcp_bridge.py counts running tools/call requests and answers a new `scrum/inflight` method, which sits behind the same secret gate as every other request
- Merge Clean up gets a Phone connector step that runs the script with `--repo "$REPO"` and copies its line into the final report. It never blocks the merge
