#!/usr/bin/env python3
"""PostToolUse hook (Edit|Write|MultiEdit), wired into ~/.claude/settings.json by install.sh.

Only a file whose git root holds skills/trevskills-scrum/board.py (this repo, its job worktrees) is checked; any other
file exits 0 straight away with no subprocess, since the hook runs on every edit in every project.
*.py: compile, then `ruff check --select F` when ruff is on PATH. agents/*.md, SKILL.md, lanes/*.md: tests.test_contracts,
then the merge's prompt size rule against origin/main.
A failure exits 2 with the first 20 lines on stderr, which Claude sees; a pass prints nothing.
"""
import json, os, shutil, subprocess, sys, traceback

MARKER = os.path.join("skills", "trevskills-scrum", "board.py")
CONTRACT_DIRS = ("agents", os.path.join("skills", "trevskills-scrum", "lanes"))
SKILL_MD = os.path.join("skills", "trevskills-scrum", "SKILL.md")


def git_root(path):
    d = os.path.dirname(path)
    while not os.path.exists(os.path.join(d, ".git")):
        if os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)
    return d


def fail(text):
    print("\n".join(text.strip().splitlines()[:20])[:4000], file=sys.stderr)
    sys.exit(2)


def check_growth(root, rel, path):
    """Fail when the merge would refuse this prompt file's size. Any git failure (no origin/main, new file) is silent."""
    try:
        r = subprocess.run(["git", "-C", root, "cat-file", "-s", "origin/main:" + rel.replace(os.sep, "/")],
                           capture_output=True, text=True, timeout=30)
        before, after = int(r.stdout), os.path.getsize(path)
    except (OSError, ValueError, subprocess.SubprocessError):  # a failed cat-file prints nothing: int("") raises
        return
    import board, serve  # here, not at the top: the hook runs on every edit in every project
    if not serve.prompt_growth_refused(before, after):
        return
    trees, name = os.path.split(root)
    main_root = os.path.dirname(os.path.dirname(trees))
    if name.startswith("scrum-") and board.prompt_growth_waived(
            os.path.join(main_root, "scrum", "jobs", name[len("scrum-"):]), rel.replace(os.sep, "/")):
        return
    fail(f"{rel} grows the prompt: {before:,} bytes on origin/main, {after:,} now (cap {serve.AGENT_FILE_CAP:,}), "
         f"so the merge will refuse it. Trim {after - max(before, serve.AGENT_FILE_CAP):,} bytes.")


def main():
    try:
        path = json.load(sys.stdin)["tool_input"]["file_path"]
        path = os.path.realpath(path)
    except Exception:
        return
    root = git_root(path)
    if root is None or not os.path.isfile(os.path.join(root, MARKER)) or not os.path.isfile(path):
        return
    rel = os.path.relpath(path, root)
    if path.endswith(".py"):
        try:
            with open(path, "rb") as f:
                compile(f.read(), path, "exec", dont_inherit=True)  # py_compile's check, without writing a .pyc
        except (SyntaxError, ValueError) as e:
            fail("".join(traceback.format_exception_only(type(e), e)))
        ruff = shutil.which("ruff")
        if ruff:
            r = subprocess.run([ruff, "check", "--select", "F", "--no-cache", "--output-format", "concise", "--", path],
                               capture_output=True, text=True)
            if r.returncode:
                fail(r.stdout + r.stderr)
    elif rel == SKILL_MD or (rel.endswith(".md") and os.path.dirname(rel) in CONTRACT_DIRS):
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_contracts"], cwd=root, capture_output=True, text=True)
        if r.returncode:
            fail(r.stderr + r.stdout)
        check_growth(root, rel, path)


if __name__ == "__main__":
    main()
