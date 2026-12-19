# Subagent prompt cache TTL (job 2718, audit 2026-12-17)

Question: can Claude Code give subagents (the builder included) the 1-hour prompt cache that job sessions already get?

**Answer: yes.** Read from the Claude Code 2.1.332 binary (`strings` on `~/.local/bin/claude`), not from docs:

- Setting `subagentPromptCacheTtl` in `settings.json`: `"5m"` or `"1h"`. Its description: "Prompt cache TTL for everything outside the main conversation: subagents, workflows, background and helper requests. Unset = automatic (5 minutes unless ENABLE_PROMPT_CACHING_1H=1)."
- Env var `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=1h` does the same and takes precedence over the setting.
- Order the binary applies: `FORCE_PROMPT_CACHING_5M` (forces 5m), then the env var, then the setting, then an agent's frontmatter value, then `ENABLE_PROMPT_CACHING_1H`.
- The main conversation has its own twin, `promptCacheTtl` / `CLAUDE_CODE_PROMPT_CACHE_TTL`; its automatic default is 1 hour on a Claude subscription within its usage limits, which is why job sessions write only 1-hour cache.
- None of these keys is set in `~/.claude/settings.json` or `~/.claude-owa/settings.json` today.

## Trial (not run in this job)

A one-week trial on standard jobs needs a settings change on both accounts and a week of data, so it is filed as a backlog item, not done here. Plan:

1. Set `"subagentPromptCacheTtl": "1h"` in both accounts' `settings.json` (or `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=1h` in `env`).
2. Compare builder cache-write tokens per fix round, from the transcripts' `usage.cache_creation` (`ephemeral_5m_input_tokens` vs `ephemeral_1h_input_tokens`), for the trial week against the week before. Expect fewer 5m writes and more 1h writes; 1h writes cost 2x base input against 1.25x for 5m, so judge by dollars, not tokens.
3. Keep it only if cost per standard job falls.
