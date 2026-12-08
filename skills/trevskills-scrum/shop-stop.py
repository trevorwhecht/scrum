#!/usr/bin/env python3
"""Stop hook on shop workers, wired into ~/.claude/settings.json by shop.py setup's permissions step (STOP_CHECK_CMD).

A shop session must leave its clone's main checkout clean: job edits belong in the job's worktree ($WT), and a dirty
clone blocks the next dispatch (jobs 2229, 2252). When the main checkout holds modified or staged tracked files
(`git diff --name-only HEAD`), this exits 2 with the files and the way out on stderr, which Claude reads before it
stops. Untracked files never block (stash_dirty leaves them too). `stop_hook_active` lets the next stop through, so a
session is blocked once, never in a loop. Read-only: it never writes, stashes or resets anything.
"""
import json, os, subprocess, sys

SHOWN = 10  # files named on stderr; the rest are counted
GIT_TIMEOUT = 20


def git(folder, *args):
    """git's stdout, or None when it fails. GIT_OPTIONAL_LOCKS=0: no opportunistic index refresh, so nothing is written."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, env=env, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def main_checkout(folders):
    """The clone's main checkout: the parent of the common git dir of the first folder that is a git checkout."""
    for folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        common = git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if common and common.strip():
            return os.path.dirname(common.strip().rstrip("/"))
    return None


def main():
    if not os.environ.get("SCRUM_SHOP"):
        return 0
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(data, dict) or data.get("stop_hook_active"):
        return 0
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    main_dir = main_checkout([os.environ.get("CLAUDE_PROJECT_DIR"), cwd])
    if not main_dir:
        return 0
    out = git(main_dir, "-c", "core.quotePath=false", "diff", "--name-only", "HEAD")
    files = [line for line in (out or "").splitlines() if line]
    if not files:
        return 0
    listed = "".join(f"  {name}\n" for name in files[:SHOWN])
    rest = f"  and {len(files) - SHOWN} more\n" if len(files) > SHOWN else ""
    print(f"The clone's main checkout {main_dir} has uncommitted tracked changes:\n{listed}{rest}"
          "If this session made them: run **New job**'s `B new` and worktree step when the job has no worktree yet, "
          f'move them with `git stash push` in {main_dir} and `git -C "$WT" stash pop`, then continue the job there '
          "through its PR. If this session did not make them, leave them and finish.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
