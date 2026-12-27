#!/usr/bin/env python3
"""Restart the phone connector (LaunchAgent com.trevskills.scrum-mcp) after a merge that changed it.

  python3 ~/.claude/skills/trevskills-scrum/bridge_restart.py <old HEAD> [--wait SECONDS]

Merge's Clean up runs it once, after a successful fast-forward of the main checkout; <old HEAD> is the commit main
was on before that pull. It never blocks the merge: every outcome exits 0 and prints exactly one line.

  1. `git diff --name-only <old HEAD> HEAD` must name mcp_bridge.py or a sibling module it imports (found by parsing
     mcp_bridge.py with ast for `import X` / `from X import`, top level and inside functions, where X.py sits beside
     it, followed transitively). Otherwise: `bridge: unchanged`, and nothing runs.
  2. It polls the bridge's `scrum/inflight` method until no tools/call is running (a bridge without that method, or
     none listening, counts as idle). Still busy after --wait seconds (default 120): `bridge: restart pending - calls
     still in flight`, no restart.
  3. `launchctl kickstart -k gui/<uid>/com.trevskills.scrum-mcp`, only that label.
  4. It reads tools/list for up to 30 s and compares the names with those mcp_bridge.tool_list() of this checkout serves:
     `bridge: restarted, <n> tools match`, or `bridge: restarted but tools/list differs: missing <names>, extra
     <names>`, or `bridge: restart pending - tools/list unreachable`.
  A failed git diff or launchctl prints `bridge: restart pending - <reason>`. The secret and URL are never printed.

--repo (the checkout the merge ran in; Merge passes its $REPO, which may be another project that has no
skills/trevskills-scrum/, so the result is `bridge: unchanged`; default the one this file is in), --port and SCRUM_MCP_SECRET_FILE exist for tests. Stdlib only.
"""
import argparse, ast, json, os, subprocess, sys, time, urllib.request  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mcp_bridge  # noqa: E402

LABEL = mcp_bridge.LABEL
REL = "skills/trevskills-scrum"
LIST_WAIT = 30  # seconds to keep asking tools/list after the kick
POLL = 1.0


def imported_siblings(bridge_dir: Path, start="mcp_bridge") -> set:
    """Names of the modules beside `start` that it imports, directly or through each other."""
    seen, todo = set(), [start]
    while todo:
        f = bridge_dir / f"{todo.pop()}.py"
        try:
            tree = ast.parse(f.read_text())
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for n in names:
                top = n.split(".")[0]
                if top not in seen and top != start and (bridge_dir / f"{top}.py").exists():
                    seen.add(top)
                    todo.append(top)
    return seen


def run_cmd(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def make_call(port):
    url = f"http://127.0.0.1:{port}/mcp"

    def call(method, params=None):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {mcp_bridge.load_secret()}"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read() or b"null")
    return call


def short(text, default):
    line = (text or "").strip().splitlines()
    return (line[0][:80] if line else default)


def inflight(call):
    try:
        r = call("scrum/inflight")
        return int(r["result"]["inflight"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0  # an old bridge (no such method) or none listening: nothing to wait for


def tool_names(call, deadline, sleep, now):
    while True:
        try:
            return {t["name"] for t in call("tools/list")["result"]["tools"]}
        except (OSError, ValueError, KeyError, TypeError):
            if now() >= deadline:
                return None
            sleep(POLL)


def restart(old_head, wait=120.0, repo=None, call=None, run=run_cmd, sleep=time.sleep, now=time.monotonic, uid=None):
    """The one result line."""
    repo = Path(repo or HERE.parent.parent)
    try:
        rc, out, err = run(["git", "-C", str(repo), "diff", "--name-only", "--end-of-options", old_head, "HEAD"])
    except (OSError, subprocess.SubprocessError) as e:
        rc, out, err = 1, "", str(e)
    if rc != 0:
        return f"bridge: restart pending - git diff failed: {short(err, 'no output')}"
    changed = set(out.split("\n"))
    watched = {f"{REL}/{m}.py" for m in {"mcp_bridge"} | imported_siblings(repo / REL)}
    if not changed & watched:
        return "bridge: unchanged"
    call = call or make_call(mcp_bridge.PORT)
    deadline = now() + wait
    while inflight(call) > 0:
        if now() >= deadline:
            return "bridge: restart pending - calls still in flight"
        sleep(POLL)
    target = f"gui/{os.getuid() if uid is None else uid}/{LABEL}"
    try:
        rc, _, err = run(["launchctl", "kickstart", "-k", target])
    except (OSError, subprocess.SubprocessError) as e:
        rc, err = 1, str(e)
    if rc != 0:
        return f"bridge: restart pending - launchctl failed: {short(err, 'no output')}"
    names = tool_names(call, now() + LIST_WAIT, sleep, now)
    if names is None:
        return "bridge: restart pending - tools/list unreachable"
    want = {t["name"] for t in mcp_bridge.tool_list()}
    if names == want:
        return f"bridge: restarted, {len(want)} tools match"
    return (f"bridge: restarted but tools/list differs: missing {', '.join(sorted(want - names)) or 'none'}, "
            f"extra {', '.join(sorted(names - want)) or 'none'}")


def main(argv=None, **kw):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("old_head")
    ap.add_argument("--wait", type=float, default=120)
    ap.add_argument("--repo")
    ap.add_argument("--port", type=int, default=mcp_bridge.PORT)
    a = ap.parse_args(argv)
    if "call" not in kw:
        kw["call"] = make_call(a.port)
    print(restart(a.old_head, wait=a.wait, repo=a.repo, **kw))
    return 0


if __name__ == "__main__":
    sys.exit(main())
