The new unblock launch bypasses existing resource gates. Stuck ownership and escalation persistence also have gaps that can restart parked work or suppress its recovery item.

Full review comments:

- [P1] Apply launch gates to the new unblock action — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2761-waiting-on-you-holds-only-a-conversation/skills/trevskills-scrum/serve.py:6597-6597
  When CPU or RAM is exhausted, this launch still starts an orchestrator because `serve.spawn` only gates actions in `GATED`, which excludes `unblock`. The resulting pass can also resume the builder directly through `lanes/unblock.md`, adding work despite the existing resource holds. Route unblock launches through the normal gates, and distinguish a queued launch from a failed launch before escalating.

- [P2] Exclude stuck stops from subsequent auto-answer sweeps — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2761-waiting-on-you-holds-only-a-conversation/skills/trevskills-scrum/board.py:11252-11252
  After a stuck pass escalates a job with a recommended resumable option, `auto_answer_candidate` still accepts it: neither `stuck` nor `stuckFiled` is checked. Once the session ends, a later `auto_answer_tick` can answer the original question, and `cmd_answer` clears these flags, bypassing the stuck escalation and its pending source fix. Exclude stuck jobs from auto-answer eligibility so ownership remains with the stuck workflow.

- [P2] Mark the escalation filed only after adding its backlog item — /Users/onewithartsonewitharts/scrum-work/trevskills-scrum/.claude/worktrees/scrum-2761-waiting-on-you-holds-only-a-conversation/skills/trevskills-scrum/board.py:11252-11252
  If resolving or writing the target backlog fails, `stuckFiled=True` has already been committed. Subsequent `stuck_tick` calls skip this job because it is marked filed, leaving it permanently parked without the source-fix item that should clear it. Persist the filed marker only after `cmd_backlog_add` succeeds; its existing deduplication makes retrying safe.