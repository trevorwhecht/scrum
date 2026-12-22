STATUS: READY
## Summary
New `bridge_restart.py` (diff check with ast import closure, in-flight wait, one launchctl kickstart, tools/list compare, one `bridge:` line, always exit 0). `mcp_bridge.py` gets a lock-protected in-flight counter and a `scrum/inflight` method. `lanes/merge.md` gets a "Phone connector" bullet after Restart (451 chars; file 25,012 of 25,500).

## Acceptance criteria
1. test_bridge_change_restarts (`python3 -m unittest tests.test_bridge_restart`) — PASS
2. test_imported_module_change_restarts (direct, in-function, transitive) — PASS
3. test_other_change_does_not_restart (same command); also ran the script on `HEAD` once, read-only: printed `bridge: unchanged`, rc=0 — PASS
4. test_waits_for_inflight_calls, test_busy_past_deadline_is_pending, test_old_bridge_without_inflight_method_counts_idle — PASS
5. test_tools_match_reported, test_tools_mismatch_reported, test_unreachable_reported, test_output_never_holds_secret_or_url — PASS
6. `python3 -m unittest tests.test_mcp_bridge`: test_inflight_counts_running_call, test_inflight_released_on_error (RED: `AttributeError: module 'mcp_bridge' has no attribute 'inflight_count'`, then GREEN, 77 tests OK), test_inflight_method_needs_secret (pins existing 404 gate; passed before the source change, no mutation run) — PASS
7. `python3 -m unittest tests.test_contracts` (534 tests incl. test_merge_md_phone_connector_restart and test_merge_md_under_fact_check_limit) — PASS
8. test_git_failure_is_pending, test_launchctl_failure_is_pending — PASS

Also ran test_sonos, test_open_order, test_claude_map, test_spotify, test_notes (they import mcp_bridge): OK. No typecheck/lint (none). RED for tests/test_bridge_restart.py: source file is new in this job.

## Rulings
- Ruling: a bridge that is not listening counts as idle during the wait — a restart then starts it, the safe direction — none.
- Ruling: the import closure is read from the checked-out `mcp_bridge.py` (ast), siblings only when `X.py` exists beside it.

## Scrum map
- Scrum map: add "bridge_restart.py: after a merge that changes mcp_bridge.py or a module it imports, Merge Clean up restarts com.trevskills.scrum-mcp once no tools/call is in flight and reports one `bridge:` line" under the phone connector section (and update its `Last verified` date)

## Commits
- 5d411629 Restart the phone connector after a merge that changes it
- ace28402 bridge_restart: Merge passes --repo, old HEAD after --end-of-options

## Round 1 response
- review-code finding 1: fixed in ace28402. merge.md command is now `... <old HEAD> --repo "$REPO"` (file 25,014 chars, under the cap); test_merge_md_phone_connector_restart asserts it; new test_repo_without_scrum_skills_is_unchanged (a repo with no skills/trevskills-scrum/ prints `bridge: unchanged`). Ran `python3 -m unittest tests.test_bridge_restart tests.test_contracts`: OK.
- security note: git diff now runs with `--end-of-options` before the old HEAD (git 2.37.1 accepts it); test_old_head_cannot_become_a_git_option.
- finding 2 [minor]: declined. The spec (criterion 4) says a bridge that does not answer counts as idle; no change.

## Round 2 response (merge.md size)
- 24081bf6 merge.md is 24,555 bytes (origin/main 24,560, cap 25,000). Phone connector bullet shortened (every phrase test_merge_md_phone_connector_restart asserts kept, test unchanged); trimmed redundant wording from the Prisma client bullet (the "Skip it when..." sentence), the Scrum map bullet ("so a re-run changes nothing") and the Background shells bullet. `python3 -m unittest tests.test_contracts tests.test_bridge_restart`: OK. Ruling: the removed Prisma/Background wording only restated rules already in the same bullets; cost if wrong: a builder reads slightly terser text.
