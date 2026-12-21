The new status tool can misidentify execution machines and report queued or usage-held jobs as running. Tests were inspected but not run, as requested.

Full review comments:

- [P2] Separate routing preferences from the actual execution Mac — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2986-phone-connector-show-the-dashboard-s-sta/skills/trevskills-scrum/mcp_bridge.py:142-145
  For a locally running job tagged `runsOn: "any"`, `mac_of` returns `"any"` instead of `"main"`. `serve.py:board_with_activity` populates `runsOn` using `cached_runs_on`, which describes where a job is allowed to run, not where it is executing. Consequently, `scrum_status`, `scrum_board`, and `scrum_job` report a routing preference as a machine. Determine the execution location from worker/shop metadata and default local executions to main; keep routing preferences separate.

- [P2] Exclude held and queued jobs from the running list — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2986-phone-connector-show-the-dashboard-s-sta/skills/trevskills-scrum/mcp_bridge.py:152-153
  When a job retains its active stage while waiting for a usage reset (`limitResetAt`) or has only a queued start (`queued_launch`), this predicate reports it as running despite there being no executing session. `serve.py:restart_blocking` explicitly excludes both states for that reason. Apply equivalent exclusions here so `scrum_status` does not list held work as executing or inflate its per-worker session counts.