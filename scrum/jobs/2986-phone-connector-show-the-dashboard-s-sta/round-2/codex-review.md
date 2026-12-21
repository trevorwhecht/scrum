The new status tool can misidentify both running jobs and their executing machines. Tests were inspected but not run, as instructed.

Full review comments:

- [P2] Keep expired limit holds out of the running list — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2986-phone-connector-show-the-dashboard-s-sta/skills/trevskills-scrum/mcp_bridge.py:159-160
  When a job's `limitResetAt` has passed but it has not resumed, this reports it as running. `serve.py:auto_resume` continues treating any WATCHED job carrying that marker as held, and `resume_held` waits at least another 120 seconds and can defer further. Exclude jobs until the hold marker is cleared so `scrum_status` does not invent active sessions.

- [P2] Separate routing eligibility from the executing Mac — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2986-phone-connector-show-the-dashboard-s-sta/skills/trevskills-scrum/mcp_bridge.py:146-148
  For a locally running job tagged `runsOn: "any"`, this returns `mac: "any"` instead of `main`. `serve.py:cached_runs_on` exposes routing eligibility, not execution location, and the dashboard explicitly labels it “where the job may run.” Use execution metadata for the Mac and default local jobs to `main`, rather than interpreting routing tags as machine names.