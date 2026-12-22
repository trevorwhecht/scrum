VERDICT: CHANGES
## Findings
1. [blocking] (confidence 85) (codex) skills/trevskills-scrum/lanes/merge.md:56 — a merge of any project other than trevskills-scrum (`$REPO` is that project's main checkout, and the old HEAD is recorded from it at line 34) — the documented command omits `--repo`, so `bridge_restart.py` runs `git -C <its own checkout> diff --name-only <other repo's SHA> HEAD`, which fails and reports `bridge: restart pending - git diff failed: ...` into every unrelated job's final report. For the scrum repo it only works because the two checkouts coincide. Fix: write the invocation as `... bridge_restart.py" <old HEAD> --repo "$REPO"`. For a project with no `skills/trevskills-scrum/` the script then prints `bridge: unchanged`. Update `test_merge_md_phone_connector_restart` to assert `--repo "$REPO"`. Add a `bridge_restart` test that passes a repo with no `skills/trevskills-scrum/` and expects `bridge: unchanged`.
2. [minor] (confidence 60) (codex) skills/trevskills-scrum/bridge_restart.py:86 — the bridge is busy and the `scrum/inflight` probe times out (5 s) or fails once — `inflight()` returns 0, so the `launchctl kickstart -k` kills the running call. The bridge is a ThreadingHTTPServer, so a busy bridge should still answer, and the spec says a bridge that does not answer counts as idle (criterion 4). Distinguishing connection refused and an HTTP 404 or error response (idle) from a timeout (retry until the deadline) would be safer. Taste only.

## Notes
- The `mcp_bridge.py` counter is correct: it is incremented under the lock and decremented in `finally`, the unknown-tool path returns before the increment, and `scrum/inflight` sits behind the same secret gate.
- codex: ran. Its first finding is confirmed as finding 1. Its second is finding 2.
- check.md: the only failures (`test_ink_label`, a browser load flake) are pre-existing on `origin/main`.
- build.md says `test_inflight_method_needs_secret` pins existing behaviour with no mutation run. The 404 gate is existing code, so this is acceptable.

## Out of scope
