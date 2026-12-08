"""Shared runner for the dashboard browser tests (*_browser.py): finds a Playwright that can launch Chromium and runs a
node script under a per module time cap.

A global `@playwright/cli` install has no `playwright` module and often no Chromium (job 1994), so the first
node_modules folder whose `playwright` launches Chromium wins: $NODE_PATH's entries, then `npm root -g`, then
FALLBACK_ROOTS. With none, the test skips and names every folder tried and why it failed.
"""
import json, os, shutil, subprocess, time, unittest
from pathlib import Path

# All of one module's browser scripts together, well under the 600 s Bash cap (job 1994: 5 tests at 120 s each hit it).
MODULE_CAP_S = 300
SCRIPT_CAP_S = 120
FALLBACK_ROOTS = ("/Users/trevorhecht/Developer/repos/onewitharts/node_modules", "/opt/node22/lib/node_modules",
                  os.path.expanduser("~/.local/lib/node_modules"))  # the last: shop.py's playwright setup step installs here
# On the shop Mac (no Playwright Chromium) SCRUM_CHROME names its Chrome: every chromium.launch gets that executablePath.
# Every launched browser's newPage gets bypassCSP, so page.waitForFunction (an eval the dashboard CSP refuses without
# unsafe-eval) works; a script that watches securitypolicyviolation keeps the real policy (run() sets KEEP_CSP for it).
LAUNCH_WRAP = ('{ const c = require("playwright").chromium, l = c.launch.bind(c);'
               ' c.launch = async o => { const b = await l(process.env.SCRUM_CHROME ? {...o, executablePath: process.env.SCRUM_CHROME} : o);'
               ' if (!process.env.KEEP_CSP && b.newPage) { const np = b.newPage.bind(b); b.newPage = x => np({...x, bypassCSP: true}); } return b; }; }\n')
# Bundled Chromium, else system Chrome: the fallback the backlog attach and urgency scripts take.
PROBE = (LAUNCH_WRAP + 'const {chromium} = require("playwright"); chromium.launch().catch(e => chromium.launch({channel: "chrome"})'
         '.catch(() => { throw e; })).then(b => b.close())'
         '.then(() => process.exit(0), e => { console.log(String(e.message).split("\\n")[0]); process.exit(1); });')
SPENT = {}  # test module -> seconds its browser scripts took in this process
ROOTS = {}  # (node, NODE_PATH, PATH) -> playwright_root's answer, probed once per process


def probe(node, root):
    """None when `playwright` under `root` launches Chromium, else the first line of why not."""
    try:
        p = subprocess.run([node, "-e", PROBE], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, NODE_PATH=root))
    except subprocess.TimeoutExpired:
        return "chromium launch timed out"
    if p.returncode == 0:
        return None
    return (p.stdout.strip().splitlines() or p.stderr.strip().splitlines()[-1:] or ["failed"])[0]


def playwright_root(node, env, fallbacks=FALLBACK_ROOTS):
    """(the first node_modules folder whose playwright launches Chromium, None) or (None, why every folder failed)."""
    roots = [p for p in env.get("NODE_PATH", "").split(os.pathsep) if p]
    npm = shutil.which("npm", path=env.get("PATH", ""))
    if npm:
        roots.append(subprocess.run([npm, "root", "-g"], capture_output=True, text=True, timeout=60).stdout.strip())
    tried = []
    for root in dict.fromkeys(r for r in [*roots, *fallbacks] if r):
        if not (Path(root) / "playwright").is_dir():
            tried.append(f"{root}: no playwright module")
            continue
        why = probe(node, root)
        if why is None:
            return root, None
        tried.append(f"{root}: {why}")
    return None, "no Playwright that launches Chromium: " + "; ".join(tried or ["no node_modules folder to try"])


def found_root(node, env):
    key = (node, env.get("NODE_PATH", ""), env.get("PATH", ""))
    if key not in ROOTS:
        ROOTS[key] = playwright_root(node, env)
    return ROOTS[key]


def run(test, node, script, env):
    """Run `script` in node for `test`; return the JSON on its last stdout line. Skips with the reason when no Playwright
    is found, when the script prints {"skip": why}, or once `test`'s module has spent MODULE_CAP_S on browser scripts."""
    mod = type(test).__module__
    left = MODULE_CAP_S - SPENT.get(mod, 0)
    cap = f"{mod} spent its {MODULE_CAP_S} s browser time cap; the Check gate's Test command runs it"
    if left <= 0:
        raise unittest.SkipTest(cap)
    root, why = found_root(node, env)
    if root is None:
        raise unittest.SkipTest(why)
    timeout = min(SCRIPT_CAP_S, left)
    start = time.monotonic()
    try:
        out = subprocess.run([node, "-e", LAUNCH_WRAP + script], capture_output=True, text=True, env=dict(env, NODE_PATH=root, **({"KEEP_CSP": "1"} if "securitypolicyviolation" in script else {})),
                             timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        if timeout < SCRIPT_CAP_S:
            SPENT[mod] = MODULE_CAP_S
            raise unittest.SkipTest(cap)
        raise
    finally:
        SPENT[mod] = SPENT.get(mod, 0) + time.monotonic() - start
    got = json.loads(out.strip().splitlines()[-1])
    if isinstance(got, dict) and "skip" in got:
        raise unittest.SkipTest(got["skip"])
    return got
