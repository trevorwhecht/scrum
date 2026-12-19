An interrupted unblock session can permanently strand a job without recovery or escalation. The new action also bypasses existing launch resource gates.

Full review comments:

- [P1] Recover stuck passes that exit before resolving the stop — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2761-waiting-on-you-holds-only-a-conversation/skills/trevskills-scrum/serve.py:6535-6536
  If an unblock session starts successfully but exits or is interrupted before changing stage or calling `stuck-escalate`, this filter permanently excludes the job from recovery. `respawn_exited` only handles start/resume actions in WATCHED stages, so it cannot recover this needs-human unblock run either. The job remains stuck without a running pass or source-fix backlog item, and the dashboard hides its answer buttons. Detect abandoned stuck passes and escalate them or resume their existing attempt.

- [P2] Route unblock launches through the resource gates — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2761-waiting-on-you-holds-only-a-conversation/skills/trevskills-scrum/serve.py:6584-6584
  When CPU or RAM is exhausted, this new launch still starts because `unblock` is absent from `serve.GATED`. Consequently `spawn` bypasses its CPU, RAM, network and reinstall gates, even though the unblock lane can subsequently resume the builder and run the full check pipeline. Add this action to the gated launch path and distinguish queued launches from failed launches before escalating.