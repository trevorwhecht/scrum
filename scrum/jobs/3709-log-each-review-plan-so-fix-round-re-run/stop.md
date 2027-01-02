# Why this job stopped
- At session start `~/scrum` did not exist and `~/.claude/agents` had no scrum agents, so the cloud environment's setup script had not run (or is not set) for this session.
- The launch prompt's `bash ~/scrum/cloud/setup.sh` failed for the same reason. The same script was run from the session's own clone instead. Both refresh checks then passed: HEAD and origin/main were both 3286ac66325f96dbd24f6ee07380418d9a828f49, and lanes/cloud.md holds scrum-artifacts/.
- That linked every agent file, but the session still answered `Agent type 'scrum-spec-writer' not found`, twice, 6 seconds apart. The likely cause is that agent types load only when a session starts.
- No spec, worktree or code change was made.

Likely fix for cloud sessions: paste cloud/setup.sh into the claude.ai/code environment's setup script field, so the agents are linked before a session starts.
