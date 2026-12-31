---
name: trevskills-e2e
description: Cheap, repeatable Playwright E2E check. Replays the saved specs first, writes a new spec only for changed UI that no spec covers, and sorts each failure into real bug, stale test or flake (asking Jev yes/no questions). Run it as /trevskills-e2e, or let the scrum-review-e2e agent load it.
---

# /trevskills-e2e

One E2E pass over a repo: replay what is saved, cover only what is new, and explain every failure. **No human is watching** when an agent runs this, so never ask questions; make the reasonable call and say so in the report.

Inputs: the repo root (the current directory, or `WORKTREE` when an agent runs it), an optional `BASE` (e.g. `origin/main`) and an optional `PROJECT` (the project profile path an agent was given). Run every command from the repo root.

When `SCRUM_PW_CHANNEL` is set (a machine with no Playwright Chromium, and no WebKit on the shop Mac: list its `@webkit` and `@phone` specs as skipped without probing for the browser), every `playwright test` run adds `--config "$HOME/.claude/skills/trevskills-e2e/channel.config.mjs"`, which loads the repo's own `playwright.config.*` and sets that browser channel (a set `SCRUM_CHROME` binary is used instead of the channel); `e2e-specs`' `command` already carries it.

**The E2E/test directory** is `testDir` from `playwright.config.*` when there is one; otherwise `e2e/` when it exists, else `tests/`. New specs go there and nowhere else.

## 1. Find the E2E command

1. Read the `- E2E:` line of the `PROJECT` file when an agent supplied one. Only on a direct run with no `PROJECT`, read it from `scrum/project.md` (relative to the repo root). When the line is present and not `none`, that is the command.
2. When the line is missing or `none`, and `package.json` has a `test:e2e` script, the command is `npm run test:e2e`.
3. When there is neither, stop here. The whole report is the one line `E2E: no command`.

## 2. Map changed files to routes/pages

- **With a base:** run `python3 "$HOME/.claude/skills/trevskills-scrum/board.py" e2e-specs --worktree . --base <BASE> --project <PROJECT, else scrum/project.md>` and use its JSON (`mode`, `command`, `specs`, `uncovered`, `trigger`) instead of mapping by hand. With no `PROJECT` and no `scrum/project.md`, skip the helper: the target is all routes, as with no base. It lists the changed files (`git diff --name-only <BASE>...HEAD`) and keeps only the runtime files, using the same exclusion as the Check gate (`grep -vE '(^|/)(__tests__|e2e|tests?|docs?)/|\.(test|spec)\.[cm]?[jt]sx?$|\.(md|mdx|txt)$'`): test files (including `*.test.tsx` and `*.spec.ts`), files under test, e2e or docs directories, and `.md`/`.mdx`/`.txt` files map to no route. It maps each remaining `UI globs` file to its route (`app/` and `pages/` files by path, any other file through the source files that import it) and finds the spec files in the E2E/test directory whose string literals name that route. `specs` are the saved specs that cover the target routes; `uncovered` are the changed UI files no spec covers (section 4); `mode` `full` means a shared file changed (`trigger`) and the target is all routes.
- **Run directly with no base:** the target is all routes.

## 3. Replay the saved suite first

Replay needs no AI and runs once. With a base, run section 2's `command`: for `mode` `scoped` it runs only the saved specs that cover the target routes, built like this (build it the same way yourself when `command` is null because section 1 found the command in `package.json`). When the `E2E:` command is an `npm run` script or a `playwright test` command, the spec files are appended to it, keeping any env prefix such as `E2E_PORT=...`; an `npm run` script takes them after `--`. For any other `E2E:` command, run `npx playwright test <spec files>` with that command's env prefix kept. When `mode` is `none` and section 4 adds no spec, nothing runs and the report says `Specs run: 0 — none`. Apart from `mode` `full`, run the whole command only when no base is given. On timeout/`over budget`, run only unrun diff specs. List all under `Specs run:`.

## 4. Cover changed UI that has no spec

Only for a target route (or a new element on it) that no saved spec covers:

1. When the repo has Playwright's generator agent output (from `npx playwright init-agents --loop=claude`, e.g. `.claude/agents/playwright-test-generator.md` or a `specs/` plan folder), use it: follow that generator's instructions for this route.
2. Otherwise drive the page once yourself with Playwright (start the project's dev server on a free port when the config has no `webServer`) and note the roles, labels and test ids of the new elements. Stop every server you start afterwards: kill only the process listening on its own port (`kill $(lsof -ti tcp:<port> -sTCP:LISTEN)`), never `pkill -f next dev` or any name-based kill, which kills other worktrees' servers, then check that `lsof -ti tcp:<port> -sTCP:LISTEN` prints nothing.
3. Save one spec file for the route in the E2E/test directory. It uses only `getByRole`, `getByLabel` or `data-testid` (`getByTestId`) locators, never CSS or XPath selectors, and asserts real page content (text, a value, a count, an HTTP status), never only that it loaded. It types into a free-text field with `pressSequentially`, never only `fill`, and asserts the whole text landed. It polls what moves or loads under a long `test.setTimeout`, and awaits the fetch (`waitForResponse`) an action starts. Missing data never skips: setup adds it by API, not page loads, if notes allow dev writes, else fails naming it.
4. Run that spec alone. When it fails because the spec itself is wrong (a locator or expected value that does not match what step 2 observed), fix the spec and run it again. When the spec is correct and still fails, keep it saved and send it through section 5 (retry once, then classify); with no pass on the retry it is a `real bug`, and the never-weaken rule in section 5 applies to it. Record it under `Specs added:`.

Never install Playwright or run `init-agents`; if missing, report `Specs added: none (Playwright not installed)`; no WebKit: list skipped specs; go on.

## 5. On failure

For each failing spec:

1. Read only its trace/error-context (`test-results/**/error-context.md`, or the trace's error) and the page's `innerText` at the failure (from it, or a one-off `await page.locator('body').innerText()`).
2. Outside the diff, on a `scrum/backlog.md` line with no merged fix: cite it, stop. Else retry once with `--workers=1`: only a pass is `flake`.
3. Otherwise decide:
   - `real bug`: the app does the wrong thing (the asserted content is wrong or missing because of the code).
   - `stale test`: the app is right, the spec out of date (renamed label, moved route, new copy). Fix the spec and re-run it.
   - `flake`: timing, no browser (judge by `--project` runs with one) or `does not exist in the current database` (rerun on the project's scratch clone if any).

An assertion is never weakened or deleted to make a test pass: a `stale test` fix changes what is asserted to the new correct value, never removes the check. When in doubt, the verdict is `real bug`.

## 6. Jev for yes/no questions

When a verdict is unclear, ask Jev a yes/no question, e.g. `This failure is caused by an intended UI change` (with the error and the diff stat as context).

1. When `~/.claude/scripts/jev-rank.py` exists, use it first (Bash timeout 90000):
   ```bash
   printf '%s' "<context>" | python3 ~/.claude/scripts/jev-rank.py "<question>" --top 1
   ```
   The score is the first tab-separated field; `>= 0.7` means yes.
2. Otherwise POST to `https://api.typesafe.ai/v1/systemone` with model `jev-latest` and one `noul` question, the way `jev-rank.py` does. Python reads the key from `TYPESAFE_API_KEY`, or else (macOS only) Keychain service `TypeSafe`, account `typesafe`, and sets the Authorization header itself. The script and the question travel in two single-quoted heredocs (script on fd 3, question on stdin: first line the question, the rest context), so neither the key nor the question touches a command line or a double-quoted shell string (paste it unindented so the `PY` and `JEV_Q_EOF` lines end the heredocs):

```bash
python3 /dev/fd/3 3<<'PY' <<'JEV_Q_EOF'
import json, os, subprocess, sys, urllib.request
question, _, context = sys.stdin.read().partition("\n")
key = os.environ.get("TYPESAFE_API_KEY") or subprocess.run(
    ["/usr/bin/security", "find-generic-password", "-s", "TypeSafe", "-a", "typesafe", "-w"],
    capture_output=True, text=True).stdout.strip()
if not key:
    sys.exit("jev: no TYPESAFE_API_KEY and no Keychain item TypeSafe/typesafe")
body = json.dumps({"model": "jev-latest", "state": {"context": context},
                   "questions": {"q": {"type": "noul", "instructions": question}}}).encode()
req = urllib.request.Request("https://api.typesafe.ai/v1/systemone", body,
                             {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=60) as r:
    print(json.load(r)["answers"]["q"]["noul"])
PY
<question>
<context>
JEV_Q_EOF
```

   The printed score `>= 0.7` means yes.
3. Any Jev error (no script and no key, a non-zero exit, a timeout, an unparseable answer) falls back to reading the output yourself.

The Jev key is never placed in a shell variable, argv, a file or output (not the report, not a spec, not a review); only Python holds it, in memory, for the one request that sends it.

## 7. Token rules

- Never use a browser MCP when a saved spec can run; replay the spec instead.
- Read only the failing test's output, never the full log of a passing run.
- Take no screenshots unless a check needs one.

## 8. The report

    Specs run: <n> — <spec files>
    Specs added: <n> — <spec files>|none
    Failures: <n>|none
    - <spec>:<test name> — real bug|stale test|flake — <one-line reason>

One verdict per failure. A direct run writes the report to stdout only; an agent run puts it in its review file.
