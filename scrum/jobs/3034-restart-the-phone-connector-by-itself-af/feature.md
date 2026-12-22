# Restart the phone connector by itself after a merge that changes it
UI surface: no
Hard stops: none
Human setup: none
Lane: standard
Complex: no

## Problem
On 2026-12-21 `scrum_status`, `contacts_search` and `scrum_messages` merged into `skills/trevskills-scrum/mcp_bridge.py`, but the running `com.trevskills.scrum-mcp` LaunchAgent kept serving its old 32 tools, so chats were told quick message checks did not exist. Merge's Clean up only restarts what the decision.md `Restart:` line names (serve.py or a dev server), never the connector.

## Scope
In:
- New stdlib script `skills/trevskills-scrum/bridge_restart.py` with `python3 bridge_restart.py <old HEAD> [--wait SECONDS]`, run by Merge Clean up after a successful fast-forward. It:
  1. Decides whether to restart: `git -C <repo> diff --name-only <old HEAD> HEAD` names `skills/trevskills-scrum/mcp_bridge.py` or a sibling module the bridge imports. The set comes from parsing `mcp_bridge.py` with `ast` for `import X` / `from X import` (top level and inside functions) where `skills/trevskills-scrum/X.py` exists, followed transitively. Any other diff prints `bridge: unchanged` and does nothing.
  2. Waits until no call is in flight, then runs `launchctl kickstart -k gui/$(id -u)/com.trevskills.scrum-mcp` (only that label).
  3. Checks that the restarted server's `tools/list` names equal the names in `mcp_bridge.TOOLS` of the checked-out code, and prints one result line: `bridge: restarted, <n> tools match`, or `bridge: restarted but tools/list differs: missing <names>, extra <names>`, or `bridge: restart pending - <reason>`.
- `mcp_bridge.py` (functions: `call_tool`, `rpc`, new `inflight_count`): count `tools/call` requests running now (lock-protected counter, decremented in `finally`), and answer a new JSON-RPC method `scrum/inflight` with `{"inflight": <n>}` (behind the same secret gate as every request). Update the module docstring line list.
- `lanes/merge.md` Clean up: one bullet after **Restart**, "Phone connector", running `python3 "$HOME/.claude/skills/trevskills-scrum/bridge_restart.py" <old HEAD>` and putting its output line in the job result (final report). The file is 24,560 characters against the 25,500 cap in `test_merge_md_under_fact_check_limit`; the bullet stays under 600 characters and the detail lives in the script docstring.
- A mismatch or pending restart never blocks the merge and never sets `merged, not live`; it is only reported.
Out:
- Restarting any other service, the funnel or the secret. Never print the secret or the connector URL.
- Changing the `Restart:` line format or the decision.md contract.
- Follow-up: none needed.

## Acceptance criteria
1. A diff naming `skills/trevskills-scrum/mcp_bridge.py` makes `bridge_restart` run exactly one `launchctl kickstart -k gui/<uid>/com.trevskills.scrum-mcp`. (verify: `tests/test_bridge_restart.py` `test_bridge_change_restarts`, with a fake runner and git diff output)
2. A diff naming only a module the bridge imports, directly or transitively, restarts it too. (verify: `test_imported_module_change_restarts`, building the import set from a temp tree)
3. A diff naming neither runs no `launchctl`, prints `bridge: unchanged`, exits 0. (verify: `test_other_change_does_not_restart`)
4. The restart waits while the bridge reports `inflight` > 0, polling until 0, and kickstarts only then; when still busy after `--wait` seconds (default 120) it does not kick, prints `bridge: restart pending - calls still in flight`, exits 0. A bridge that does not answer `scrum/inflight` counts as idle. (verify: `test_waits_for_inflight_calls`, `test_busy_past_deadline_is_pending`, `test_old_bridge_without_inflight_method_counts_idle`)
5. After the kick, `tools/list` is read (retrying up to 30 s) and compared to `mcp_bridge.TOOLS` names: equal prints `bridge: restarted, <n> tools match`; unequal prints the missing and extra names and exits 0; never answering prints `bridge: restart pending - tools/list unreachable`. The output never holds the secret or the URL. (verify: `test_tools_match_reported`, `test_tools_mismatch_reported`, `test_unreachable_reported`, plus a secret-absent assertion)
6. In `mcp_bridge`, `inflight_count()` is 0 idle, 1 while a `tools/call` runs, 0 after the tool raises; `scrum/inflight` returns `{"inflight": n}` and an unauthenticated request still gets 404. (verify: `tests/test_mcp_bridge.py` `test_inflight_counts_running_call`, `test_inflight_released_on_error`, `test_inflight_method_needs_secret`)
7. `lanes/merge.md` Clean up names the script, its old-HEAD argument, "never blocks the merge" and the result line in the job's final report, and stays under the length cap. (verify: `tests/test_contracts.py` `test_merge_md_phone_connector_restart`; `test_merge_md_under_fact_check_limit` still passes)
8. A failed `git diff` or a failed launchctl prints `bridge: restart pending - <short reason>` and exits 0. (verify: `test_git_failure_is_pending`, `test_launchctl_failure_is_pending`)

## Likely files
- `skills/trevskills-scrum/bridge_restart.py` (new)
- `skills/trevskills-scrum/mcp_bridge.py`
- `skills/trevskills-scrum/lanes/merge.md`
- `tests/test_bridge_restart.py` (new)
- `tests/test_mcp_bridge.py`
- `tests/test_contracts.py`

## Assumptions
- Size: about 5 files, 260 lines
- Port is `mcp_bridge.PORT` (8766), secret from `mcp_bridge.load_secret()`; Bearer auth to `http://127.0.0.1:8766/mcp`. Tests use a `--port` option and `SCRUM_MCP_SECRET_FILE`.
- Old HEAD is the one Merge Clean up records before `git pull --ff-only`; run only after a successful fast-forward, from the main checkout.
- "No call in flight" means no `tools/call` running inside the bridge.
- Scrum map: phone connector section gets one line (applied by Merge step 7).
