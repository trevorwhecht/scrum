Apply digest 224 p3 to agents/scrum-review-ux.md (contract tests failed: test_review_ui_ux_read_shared_render_base): Recurring finding 2x "UI reviewer could not render BASE" (jobs 2734-size-curve-popover-tells-a-signed-in-use and 2694-set-up-costs-and-order-totals-makeover-p). In 2734's cloud container the UX reviewer could not run Install offline and symlinked node_modules instead. Turbopack refused the link, so the reviewer wrote "BASE could not be rendered" under a PASS; `next dev --webpack` serves a symlinked node_modules. To keep the length-capped file no longer than it is now, the additive clause takes review-ui's wording and the isolation rule takes fewer words with the same meaning. 2694's crashed BASE server is not covered.

## Pre-written spec

# Apply digest 224 p3 to agents/scrum-review-ux.md
UI surface: no
Hard stops: none
Lane: fast

## Problem
Digest 224 proposal p3 changes `agents/scrum-review-ux.md`. Why:

Recurring finding 2x "UI reviewer could not render BASE" (jobs 2734-size-curve-popover-tells-a-signed-in-use and 2694-set-up-costs-and-order-totals-makeover-p). In 2734's cloud container the UX reviewer could not run Install offline and symlinked node_modules instead. Turbopack refused the link, so the reviewer wrote "BASE could not be rendered" under a PASS; `next dev --webpack` serves a symlinked node_modules. To keep the length-capped file no longer than it is now, the additive clause takes review-ui's wording and the isolation rule takes fewer words with the same meaning. 2694's crashed BASE server is not covered.

## Scope
In:
- `agents/scrum-review-ux.md`: swap the old text below for the new text, once.

Out:
- Any other change.

Old text:
```
those are the only exceptions, so a change to an existing UI-glob file such as `dashboard.html` is never called additive, and you never write "additive" or "adds only", before BASE is rendered. When your prompt has `RENDER_BASE_DIR=<dir>`, Read the BASE `-390.png` and `-1440.png` of each `ok` page in `<dir>/manifest.json` instead of adding the BASE worktree; add it only for a changed existing screen not listed or not `ok`. Run `git -C WORKTREE worktree add --detach /tmp/scrum-base-ux-<id> BASE`, run PROJECT's `Install` there (with `HOME`, `CLAUDE_HOME` and `CODEX_HOME` inside a fresh `$T` of its own, so it never touches the real `~/.claude` or `~/.codex`),
```

New text:
```
those are the only exceptions: a change to an existing UI-glob file is never called additive ("additive", "adds only") before BASE renders. When your prompt has `RENDER_BASE_DIR=<dir>`, Read the BASE `-390.png` and `-1440.png` of each `ok` page in `<dir>/manifest.json` instead of a BASE worktree; add it only for a changed existing screen not listed or not `ok`. Run `git -C WORKTREE worktree add --detach /tmp/scrum-base-ux-<id> BASE`, run PROJECT's `Install` there (with `HOME`, `CLAUDE_HOME` and `CODEX_HOME` inside its own fresh `$T`, never the real `~/.claude` or `~/.codex`) or, offline, symlink WORKTREE's `node_modules` and run `next dev --webpack`,
```

## Acceptance criteria
1. replace the one occurrence of the old text in `agents/scrum-review-ux.md` with the new text (the fenced blocks above, byte for byte); if the old text does not occur exactly once, the job is obsolete: change nothing and say so in build.md. (verify: diff `agents/scrum-review-ux.md`)

## Likely files
- `agents/scrum-review-ux.md`
- `tests/test_contracts.py`

## Assumptions
- The old and new text are the digest proposal; do not reword them.
- `tests/test_contracts.py` pins the old text of these files; change those pins in the same commit.
