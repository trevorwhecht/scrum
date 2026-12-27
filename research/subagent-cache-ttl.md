# Subagent prompt cache TTL (job 2718, audit 2026-12-17)

Question: can Claude Code give subagents (the builder included) the 1-hour prompt cache that job sessions already get?

**Answer: yes.** Read from the Claude Code 2.1.332 binary (`strings` on `~/.local/bin/claude`), not from docs:

- Setting `subagentPromptCacheTtl` in `settings.json`: `"5m"` or `"1h"`. Its description: "Prompt cache TTL for everything outside the main conversation: subagents, workflows, background and helper requests. Unset = automatic (5 minutes unless ENABLE_PROMPT_CACHING_1H=1)."
- Env var `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=1h` does the same and takes precedence over the setting.
- Order the binary applies: `FORCE_PROMPT_CACHING_5M` (forces 5m), then the env var, then the setting, then an agent's frontmatter value, then `ENABLE_PROMPT_CACHING_1H`.
- The main conversation has its own twin, `promptCacheTtl` / `CLAUDE_CODE_PROMPT_CACHE_TTL`; its automatic default is 1 hour on a Claude subscription within its usage limits, which is why job sessions write only 1-hour cache.
- None of these keys is set in `~/.claude/settings.json` or `~/.claude-owa/settings.json` today.

## Trial result (job 2770, 2026-12-27): removed

The key was on from 2026-12-19 to 2026-12-27 on the main Mac (every trial-week subagent write was 1h, none 5m). It is now removed from `~/.claude/settings.json` and `~/Developer/home/claude/settings.json`.

Standard jobs that ran only on this Mac, API list prices (5m write 1.25x input, 1h write 2x):

| | 12/12-18 (5m) | 12/20-26 (1h) |
|---|---|---|
| Jobs | 64 | 199 |
| Cost per job, mean / median | $9.05 / $5.11 | $6.71 / $4.57 |
| Builder cost per job, mean / median | $5.12 / $1.40 | $2.69 / $1.32 |
| First build, mean / median | $4.34 / $0.81 | $1.93 / $0.82 |
| Fix round, mean / median | $0.99 / $0.27 (n=50) | $0.85 / $0.53 (n=180) |
| Builder cache writes per first build | 319k 5m | 149k 1h |
| Builder cache writes per fix round | 67k 5m | 59k 1h |

Cost per job fell, but not because of the key: models changed between the weeks (5.5 to 5.6) and a first build went from 108 turns to 39. To isolate the key, the trial week's own turns were repriced as 5m, counting every turn more than 300 s after the one before it as rewriting what it had read:

| Trial week | With 1h (actual) | Same turns at 5m |
|---|---|---|
| Builders | $536.30 | $538.93 |
| All subagents | $1,033.30 | $936.33 |

1h saved the builder $2.63 (0.5%) and cost the other agents about $100, mostly the reviewers, spec writer and approver: they rarely pause more than 5 minutes, so they pay the 2x write and never use the longer life. Net, the key added about $97 (10%), or $0.49 per standard job. The trial's rule was to keep it only if it lowered cost per job, so it is out. A builder-only 1h would save too little to be worth setting.

## Trial plan (as filed)

1. Set `"subagentPromptCacheTtl": "1h"` in both accounts' `settings.json` (or `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=1h` in `env`).
2. Compare builder cache-write tokens per fix round, from the transcripts' `usage.cache_creation` (`ephemeral_5m_input_tokens` vs `ephemeral_1h_input_tokens`), for the trial week against the week before. Expect fewer 5m writes and more 1h writes; 1h writes cost 2x base input against 1.25x for 5m, so judge by dollars, not tokens.
3. Keep it only if cost per standard job falls.
