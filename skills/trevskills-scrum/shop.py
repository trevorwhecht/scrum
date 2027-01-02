#!/usr/bin/env python3
"""The scrum's one way to talk to its worker Macs: every remote command goes through `ssh <alias>`, one alias per
workers() line of workers.txt beside projects.json (no file: the one shop MacBook Pro, `shopmac`).

usage: shop.py probe [alias]   (print the cached probe as one JSON line; exit 0 whether the worker is up or down)
       shop.py setup [alias]   (prepare the worker for a scrum job: one `<step>: <result>` line per step; exit 1 when
                                it is down or a step failed)
       shop.py md-sync [alias] (pull the worker's skill clones and copy this Mac's CLAUDE.md, memory notes, plain
                                skill folders, agents/shared and trevskills-nextjs-ui there: one line, `md-sync: ok` (exit 0), `md-sync: failed` or
                                `shop: down` (exit 1))
       alias defaults to the first workers() alias, else shopmac.

Every function that makes an ssh call takes alias= (default ALIAS, shopmac); probe and ready() caches are per alias.
run() never raises: a timeout comes back as exit 124, ssh that cannot start (or an alias off PROJECT_RE) as 127, and
ssh's own failure as 255.
probe() is one cached round trip that prints nothing when the shop Mac sleeps. setup(), ready(), env_copy(),
profile_copy() and md_sync() never print a secret or remote output. Dispatch (serve.py's shop_tick and cloud_tick) uses
clone() to clone or fast-forward a project in ~/scrum-work (with git's error when it cannot), stash_dirty() to set
that clone's modified tracked files aside when they block it, profile_copy() to give that clone this Mac's project.md and
Render auth file (and the shop's home the out-of-repo Conventions files that project.md names), start() to launch a
headless cloud-job session there (the prompt only on stdin) and ended() to read a finished session's log tail. See
lanes/shop.md.
"""
import argparse, base64, fcntl, io, json, math, os, posixpath, re, shlex, subprocess, sys, tarfile, time
from collections import namedtuple
from pathlib import Path

ALIAS = "shopmac"
SSH_OPTS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4")  # after the alias: they win over ~/.ssh/config; the keepalives end a dead link in 60 s, not INSTALL_TIMEOUT
PATH_PREFIX = 'export PATH="$HOME/.local/bin:$PATH"; '  # node, gh and claude live there; a non-interactive shell lacks it
PROBE_CMD = "sysctl -n vm.loadavg hw.ncpu; command -v node gh claude; true"  # `true`: a missing tool is not a down Mac
PROBE_TIMEOUT = 10
UP_TTL = 60
DOWN_TTL = 300  # 5 of serve.py's one-minute watchdog ticks per probe of a sleeping shop Mac
TOOLS = ("node", "gh", "claude")

NODE_VERSION = "24.22.3"  # built for macOS 13.5, runs on the shop's macOS 12.7 (checked 2026-11-17)
NODE_SHA256 = "977614af0504c81045e7fd85596dbca0e5f951b96681516dadafedcca8c447f7"
GH_VERSION = "2.103.3"
GH_SHA256 = "a2f86418f4350ae6e9ec60d5000bdf7665728436946a97fc27fe50e6ae752682"
INSTALL_TIMEOUT, STEP_TIMEOUT, ACCOUNT_TIMEOUT = 600, 60, 120
ENDED_TIMEOUT = 20  # `ended` is one ps, one tail and one small python read; a timeout reads as still running
IN_TMP = 'd=$(mktemp -d) || exit 1; (cd "$d" && {}); rc=$?; rm -rf "$d"; exit $rc'  # an install's work dir, always removed
NODE_DIR = f"node-v{NODE_VERSION}-darwin-x64"
NODE_INSTALL = IN_TMP.format(
    f"curl -fsSL -o node.tgz https://nodejs.org/dist/v{NODE_VERSION}/{NODE_DIR}.tar.gz"
    f" && echo '{NODE_SHA256}  node.tgz' | shasum -a 256 -c -"
    ' && mkdir -p "$HOME/.local/share" "$HOME/.local/bin" && tar -xzf node.tgz -C "$HOME/.local/share"'
    + "".join(f' && ln -sf "$HOME/.local/share/{NODE_DIR}/bin/{b}" "$HOME/.local/bin/{b}"' for b in ("node", "npm", "npx")))
GH_DIR = f"gh_{GH_VERSION}_macOS_amd64"
GH_INSTALL = IN_TMP.format(
    f"curl -fsSL -o gh.zip https://github.com/cli/cli/releases/download/v{GH_VERSION}/{GH_DIR}.zip"  # -L: it redirects
    f" && echo '{GH_SHA256}  gh.zip' | shasum -a 256 -c -"
    f' && unzip -q gh.zip && mkdir -p "$HOME/.local/bin" && cp {GH_DIR}/bin/gh "$HOME/.local/bin/gh"')
# Chrome for Testing: scripted Chrome on a worker (SCRUM_CHROME) never launches its Google Chrome app (job 1227).
# 150 is the shop's own Chrome version, so it runs on macOS 12; later milestones do not.
CFT_VERSION = "150.0.7871.125"
CFT_SHA256 = "b580eef196e0607f5942cfa621c6976b8fd0de96ba30fa1a57341c9b9cc9a9eb"
CFT_DIR = f"$HOME/.local/share/chrome-for-testing-{CFT_VERSION}"
CFT_BIN = f"{CFT_DIR}/chrome-mac-x64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
CFT_INSTALL = IN_TMP.format(  # rm -rf first: mv into a leftover chrome-mac-x64 would nest it
    f"curl -fsSL -o chrome.zip https://storage.googleapis.com/chrome-for-testing-public/{CFT_VERSION}/mac-x64/"
    f"chrome-mac-x64.zip && echo '{CFT_SHA256}  chrome.zip' | shasum -a 256 -c -"
    f' && unzip -q chrome.zip && rm -rf "{CFT_DIR}" && mkdir -p "{CFT_DIR}" && mv chrome-mac-x64 "{CFT_DIR}/"')
# File storage, never the keychain: the shop's login keychain is locked in SSH sessions (security exits 36).
GH_LOGIN = ("gh auth login --hostname github.com --git-protocol https --with-token --insecure-storage"
            " && chmod 600 ~/.config/gh/hosts.yml")
# ruff for edit-check.py's `ruff check --select F`: no Homebrew on the shop, so pip into ~/.local (its bin is on PATH_PREFIX).
# /usr/bin/python3: a bare python3 under PATH_PREFIX is uv's externally-managed one, which refuses pip install --user.
RUFF_CHECK = "command -v ruff"
RUFF_INSTALL = 'PYTHONUSERBASE="$HOME/.local" /usr/bin/python3 -m pip install --user -q ruff'
# Codex CLI for scrum-review-code's second review, at this Mac's version so both Macs run the same Codex. --prefix: the
# shop's npm prefix is node's own share dir, so a plain `npm i -g` would put the bin outside ~/.local/bin.
CODEX_VERSION = "0.166.0"
CODEX_CHECK = "command -v codex"
CODEX_INSTALL = 'npm install -g --prefix "$HOME/.local" @openai/codex@' + CODEX_VERSION
# Playwright for the dashboard browser tests (tests/browser_env.py reads ~/.local/lib/node_modules); no browser download:
# the tests launch the shop's Chrome (SCRUM_CHROME).
PLAYWRIGHT_VERSION = "1.49.1"
PLAYWRIGHT_CHECK = '[ -d "$HOME/.local/lib/node_modules/playwright" ]'
PLAYWRIGHT_INSTALL = ('PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install -g --prefix "$HOME/.local" playwright@'
                      + PLAYWRIGHT_VERSION)
# WebKit for render-webkit.mjs (the 430 px shots), for every ~/scrum-work/<project> clone, at the Playwright version its
# package-lock.json names: jobs run `npm ci` in their worktrees, so the clone's root node_modules may be missing or
# older. A clone with no package-lock.json (pnpm) goes by its root node_modules. The check reads `--dry-run`'s install
# locations, so a second run changes nothing; an unreadable version file or a failed or empty dry-run counts as not
# installed, and with no clone naming Playwright both commands exit 0. Run in /bin/sh: the shop's login shell is zsh,
# where a glob matching nothing is an error.
WEBKIT_VERSION_PY = (
    'import json,os,sys; d=sys.argv[1]; l=d+"/package-lock.json"; r=d+"/node_modules/playwright/package.json"; '
    'read=lambda f: json.load(open(f,"rb")) if os.path.exists(f) else {}; '
    'found=read(l).get("packages",{}).get("node_modules/playwright",{}) if os.path.exists(l) else read(r); '
    'print(found.get("version",""))')
# Ends at `||`: each command says what an unreadable version file does.
WEBKIT_EACH = ('for d in "$HOME"/scrum-work/*/; do d="${d%/}"; v=$(python3 -c ' + shlex.quote(WEBKIT_VERSION_PY)
               + ' "$d") || ')
WEBKIT_CHECK = "/bin/sh -c " + shlex.quote(
    WEBKIT_EACH + 'exit 1; [ -n "$v" ] || continue; '
    'o=$(cd "$d" && npx --yes "playwright@$v" install --dry-run webkit 2>/dev/null) || exit 1; '
    "l=$(printf '%s\\n' \"$o\" | sed -n 's/.*Install location: *//p'); [ -n \"$l\" ] || exit 1; "
    "printf '%s\\n' \"$l\" | while IFS= read -r x; do [ -d \"$x\" ] || exit 1; done || exit 1; done; true")
WEBKIT_INSTALL = "/bin/sh -c " + shlex.quote(
    'rc=0; ' + WEBKIT_EACH + '{ rc=1; continue; }; [ -n "$v" ] || continue; '
    '(cd "$d" && npx --yes "playwright@$v" install webkit) || rc=1; done; exit $rc')
# A failed step here never holds a dispatch; setup() still prints and returns its real result.
OPTIONAL_STEPS = {"ruff", "codex", "codex login", "playwright", "webkit"}
# The scrum's shared agent checks (review-checks.md, builder-rules.md) must be at ~/.claude/agents/shared as a real
# folder: shop sessions cannot Read a link into ~/code, outside their allowed folders (job 3544; md_sync copies it).
# A link or nothing there gets a copy of the shop's scrum clone's; a real folder without the file is refused, as
# install.sh's refuse_real does (job 2796).
AGENT_LINKS_CHECK = '[ -f ~/.claude/agents/shared/review-checks.md ] && [ ! -L ~/.claude/agents/shared ]'
AGENT_LINKS_INSTALL = ('p=~/.claude/agents/shared; if [ -e "$p" ] && [ ! -L "$p" ]; then '
                       'echo "refusing to replace real folder: $p" >&2; exit 1; fi; '
                       'mkdir -p ~/.claude/agents && rm -rf "$p.tmp" && cp -R ~/code/scrum/agents/shared "$p.tmp"'
                       ' && rm -f "$p" && mv "$p.tmp" "$p"')
GIT_HELPER = "git config --global --get-all credential.https://github.com.helper"
# The global commit email: unset, git falls back to <user>@<hostname>.local, which GitHub links to no account (job 2231).
GIT_EMAIL_CHECK = "git config --global user.email"
GIT_EMAIL_SET = ('e=$(gh api user --jq \'"\\(.id)+\\(.login)@users.noreply.github.com"\') && [ -n "$e" ]'
                 ' && git config --global user.email "$e"')

# Entries of this Mac's ~/.claude-owa that are links into ~/.claude (read 2026-11-17); its credentials are not.
OWA_LINKS = ("agents", "CLAUDE.md", "commands", "history.jsonl", "hooks", "plugins", "projects", "rules", "scripts",
             "settings.json", "settings.local.json", "skills")
OWA_CHECK = ('mkdir -p "$HOME/.claude-owa" || exit 1; for n in ' + " ".join(OWA_LINKS) + '; do [ -e "$HOME/.claude/$n" ]'
             ' && [ ! -e "$HOME/.claude-owa/$n" ] && [ ! -L "$HOME/.claude-owa/$n" ] && echo "$n"; done; true')
SHOP_ACCOUNTS = {"main": None, "owa": "$HOME/.claude-owa"}  # account: its CLAUDE_CONFIG_DIR (None: claude's default)
ACCOUNT_CHECK = ("claude -p 'Reply with the single word ok' --model haiku --max-turns 1 --output-format stream-json "
                 "--verbose")
RESET_MATCH_S = 60  # job 3443: two weekly resets this close are the same account's
NO_TOKEN = 3  # the account check's exit code when the account's oauth-token file is missing
# Codex logs in from a token file saved on the shop, read in the shop's own shell; never this Mac's ~/.codex/auth.json
# (a ChatGPT refresh token used on two machines can log this Mac out).
CODEX_LOGIN = f'f="$HOME/.codex/access-token"; [ -r "$f" ] || exit {NO_TOKEN}; codex login --with-access-token < "$f"'
CODEX_HINT = " (save a Codex access token to ~/.codex/access-token or run codex login on the shop)"
JEV_KEY_FILE = "$HOME/.config/typesafe/key"  # jev's TypeSafe key on a worker: its keychain is locked over ssh
JEV_KEYCHAIN = ["/usr/bin/security", "find-generic-password", "-s", "TypeSafe", "-a", "typesafe", "-w"]  # jev.api_key's
JEV_KEY_WRITE = ("umask 077 && mkdir -p ~/.config/typesafe && cat > ~/.config/typesafe/key.tmp"
                 " && mv -f ~/.config/typesafe/key.tmp ~/.config/typesafe/key")  # mv: never a partial or loose-mode key
# This Mac's ~/.claude/settings.json permissions a headless scrum job needs (read 2026-11-17), home paths as {home};
# local-only entries (MCP tools, Chrome, .env.prod, Homebrew, PR merge, safe-reset) are left out. The Edit denies keep
# shop sessions off the docs md_sync() owns.
SHOP_PERMISSIONS = {
    "allow": ["Bash", "Read", "Edit", "Write", "Glob", "Grep", "WebSearch", "WebFetch", "Skill", "Read(/{home}/**)",
              "Read(//tmp/**)", "Read(//private/tmp/**)", "Edit(/{home}/.claude/**/*.md)",
              "Edit(/{home}/.claude-owa/**/*.md)"],
    "deny": ["Bash(git reset:*)", "Bash(git rebase:*)", "Bash(git push --force:*)", "Bash(git push --force-with-lease:*)",
             "Bash(git push -f:*)", "Bash(prisma migrate reset:*)", "Bash(npx prisma migrate reset:*)",
             "Bash(prisma migrate deploy:*)", "Bash(npx prisma migrate deploy:*)",
             "Bash(prisma migrate dev:*)", "Bash(npx prisma migrate dev:*)",
             "Bash(prisma migrate resolve:*)", "Bash(npx prisma migrate resolve:*)",
             "Edit(/{home}/.claude/CLAUDE.md)", "Edit(/{home}/.claude/rules/**)",
             "Edit(/{home}/.claude/projects/*/memory/**)", "Edit(/{home}/.claude-owa/CLAUDE.md)",
             "Edit(/{home}/.claude-owa/rules/**)", "Edit(/{home}/.claude-owa/projects/*/memory/**)"],
    "ask": ["Bash(prisma db push:*)", "Bash(npx prisma db push:*)"],
    "additionalDirectories": ["/private/tmp", "{home}/scrum-work", "{home}/.claude", "{home}/.claude-owa"],
}
# The edit-check PostToolUse hook, as install.sh registers it. The path is relative to the session's cwd, so only a
# scrum-repo clone has it; the guard stops python exiting 2 (which blocks edits) in every other project.
EDIT_CHECK_CMD = "if [ -f skills/trevskills-scrum/edit-check.py ]; then python3 skills/trevskills-scrum/edit-check.py; fi"
# The shop-stop Stop hook (job 2259): blocks a shop session once when its clone's main checkout has uncommitted tracked
# edits. Silent outside shop sessions and until md_sync has pulled the script; otherwise the script's own exit code.
STOP_CHECK_CMD = ('if [ -n "$SCRUM_SHOP" ] && [ -f "$HOME/.claude/skills/trevskills-scrum/shop-stop.py" ]; then '
                  'python3 "$HOME/.claude/skills/trevskills-scrum/shop-stop.py"; fi')
# The agent-model-clamp PreToolUse hook (job 2533): the clamp board.NO_CACHE_TAX gives local spawns, so a `Complex: no`
# builder stays off Opus on shop runs. Silent until md_sync has pulled the script.
CLAMP_CMD = ('if [ -f "$HOME/.claude/skills/trevskills-scrum/agent-model-clamp.py" ]; then '
             'python3 "$HOME/.claude/skills/trevskills-scrum/agent-model-clamp.py"; fi')
# Runs on the shop's python3 after PERMS = ..., EDIT_CHECK_CMD = ..., STOP_CHECK_CMD = ... and CLAMP_CMD = ... lines: union, never
# remove; write only on a change, atomically.
MERGE_SCRIPT = r'''
home = os.path.expanduser("~")
path = os.path.realpath(os.path.join(home, ".claude", "settings.json"))
try:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
except FileNotFoundError:
    data = {}
except ValueError:
    sys.exit("settings.json is not valid JSON")
perms = data.setdefault("permissions", {}) if isinstance(data, dict) else None
if not isinstance(perms, dict):
    sys.exit("settings.json: permissions is not an object")
changed = False
for key, entries in PERMS.items():
    have = perms.setdefault(key, [])
    if not isinstance(have, list):
        sys.exit("settings.json: permissions.%s is not a list" % key)
    for entry in entries:
        entry = entry.replace("{home}", home)
        if entry not in have:
            have.append(entry)
            changed = True
hooks = data.setdefault("hooks", {})
if not isinstance(hooks, dict):
    sys.exit("settings.json: hooks is not an object")
post = hooks.setdefault("PostToolUse", [])
if not isinstance(post, list):
    sys.exit("settings.json: hooks.PostToolUse is not a list")
if "edit-check" not in json.dumps(post):
    post.append({"matcher": "Edit|Write|MultiEdit", "hooks": [{"type": "command", "command": EDIT_CHECK_CMD, "timeout": 60}]})
    changed = True
stop = hooks.setdefault("Stop", [])
if not isinstance(stop, list):
    sys.exit("settings.json: hooks.Stop is not a list")
if "shop-stop" not in json.dumps(stop):
    stop.append({"hooks": [{"type": "command", "command": STOP_CHECK_CMD, "timeout": 60}]})
    changed = True
pre = hooks.setdefault("PreToolUse", [])
if not isinstance(pre, list):
    sys.exit("settings.json: hooks.PreToolUse is not a list")
if "agent-model-clamp" not in json.dumps(pre):
    pre.append({"matcher": "Agent|Task", "hooks": [{"type": "command", "command": CLAMP_CMD}]})
    changed = True
if changed:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".settings.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)
print("changed" if changed else "same")
'''
# ponytail: a gh logout or a revoked token stays unseen for up to 10 min of an up shop; setup() clears it, and a
# dispatch that fails on it is the upgrade trigger for a shorter TTL.
READY_TTL = 600
PROJECT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # also every ssh alias: never `-`-led, never user@host
MAX_RE = re.compile(r"[1-9][0-9]*")  # a workers.txt max jobs; fullmatch
AUTO_CEILING = 8  # job 3098: shopmac's max with no workers.txt (no number set by hand); shoplimit.py finds the limit under it
Worker = namedtuple("Worker", "alias max accounts")  # a workers.txt line; accounts: SHOP_ACCOUNTS names, dispatch order
ENV_COPY = ("umask 077 && mkdir -p ~/scrum-work/{p} && cat > ~/scrum-work/{p}/.env.local.tmp"
            " && mv -f ~/scrum-work/{p}/.env.local.tmp ~/scrum-work/{p}/.env.local")
PROD_ENV_COPY = ENV_COPY.replace(".env.local", ".env.prod")
PROD_ENV_REMOVE = "rm -f ~/scrum-work/{p}/.env.prod ~/scrum-work/{p}/.env.prod.tmp"
# profile_copy() writes HOME_TOKEN for this Mac's home; the shop's sed puts its own $HOME there.
HOME_TOKEN = "@@SCRUM_SHOP_HOME@@"
# Only into an existing clone: a fake .git would break the next clone(). Then setup step 2's exclude lines, each once.
PROFILE_COPY = ('d="$HOME/scrum-work/{p}"; [ -d "$d/.git" ] || exit 3; mkdir -p "$d/scrum" "$d/.git/info"'
                ' && LC_ALL=C sed "s|{t}|$HOME|g" > "$d/scrum/project.md.tmp"'
                ' && mv -f "$d/scrum/project.md.tmp" "$d/scrum/project.md" || exit 1; x="$d/.git/info/exclude";'
                ' if [ -n "$(tail -c 1 "$x" 2>/dev/null)" ]; then echo >> "$x" || exit 1; fi;'
                ' for l in scrum/ .claude/worktrees/; do grep -qxF "$l" "$x" 2>/dev/null || echo "$l" >> "$x" || exit 1; done')
AUTH_COPY = ("umask 077 && mkdir -p ~/scrum-work/{p}/{d} && cat > ~/scrum-work/{p}/{f}.tmp"
             " && mv -f ~/scrum-work/{p}/{f}.tmp ~/scrum-work/{p}/{f}")  # {d}, {f}: shlex-quoted repo-relative paths
RENDER_AUTH_RE = re.compile(r"^\s*-\s*Render auth:(.*)$", re.M)
CONVENTIONS_RE = re.compile(r"^\s*-\s*Conventions to read:(.*)$", re.M)
CONVENTIONS_DIRS = ("Developer/", ".claude/rules/")  # home-relative; never ~/.claude/CLAUDE.md, which md-sync owns
# {d}, {f}: shlex-quoted home-relative paths. mv -f replaces a shop symlink at {f} instead of writing through it.
CONVENTIONS_COPY = "umask 077 && mkdir -p ~/{d} && cat > ~/{f}.tmp && mv -f ~/{f}.tmp ~/{f}"
REPO_URL_RE = re.compile(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*")  # fullmatch; .git or not
JOB_RE = re.compile(r"[0-9]{3,}-[a-z0-9-]+")  # board.ID_RE's shape; fullmatch, so a trailing newline fails
# Claude Code ignores a project's .claude/settings.json permissions until the folder is trusted; set the flag in each
# account's .claude.json that exists (tmp file + replace, mode 600). Idempotent. No single quote (it sits inside sh
# '...') and no brace (CLONE goes through str.format).
TRUST_PY = """import json, os, sys
d = os.path.abspath(sys.argv[1])
for f in (os.path.expanduser("~/.claude-owa/.claude.json"), os.path.expanduser("~/.claude.json")):
    if not os.path.exists(f):
        continue
    c = json.load(open(f))
    p = c.setdefault("projects", dict()).setdefault(d, dict())
    if p.get("hasTrustDialogAccepted"):
        continue
    p["hasTrustDialogAccepted"] = True
    with open(os.open(f + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as o:
        json.dump(c, o)
    os.replace(f + ".tmp", f)
"""
TRUST = "python3 -c '" + TRUST_PY + "' \"$d\""
# The clone's pre-commit hook, shared by its job worktrees: a commit on the default branch (job 2171) stops every later
# dispatch from fast-forwarding the clone. No single quote and no brace, as TRUST_PY.
HOOK_SH = """#!/bin/sh
b=$(git symbolic-ref --short -q HEAD)
[ "$b" = "$(git symbolic-ref --short refs/remotes/origin/HEAD | sed "s,^origin/,,")" ] || exit 0
echo "scrum: no commits on $b in a shop clone; build in the job worktree on scrum/<id>" >&2
exit 1
"""
HOOK = ("mkdir -p \"$d/.git/hooks\" && printf %s '" + HOOK_SH + "' > \"$d/.git/hooks/pre-commit\""
        " && chmod 755 \"$d/.git/hooks/pre-commit\"")
# An existing clone is put back on origin's default branch first (a simple shop job leaves it on scrum/<id>).
# The raw origin URL (config, not `remote get-url`, which expands insteadOf) must equal the one asked for. Never resets.
# lowSpeed: git gives up on a fetch or clone under 1 KB/s for 60 s. fetch -q: a failure's stderr (clone()'s why) starts with git's error, not fetch's ref lines.
CLONE = ('d="$HOME/scrum-work/{p}"; b={b}; if [ -d "$d/.git" ]; then [ "$(git -C "$d" config --get remote.origin.url)" = {u} ]'
         ' || exit 3; git -C "$d" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 fetch -q origin && git -C "$d" checkout -q "${{b:-$(git -C "$d" symbolic-ref --short refs/remotes/origin/HEAD'
         ' | sed "s,^origin/,,")}}" && git -C "$d" merge --ff-only "refs/remotes/origin/${{b:-HEAD}}";'
         ' else mkdir -p "$HOME/scrum-work" && if [ -n "$b" ]; then git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 clone --branch "$b" -- {u} "$d"; else git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 clone -- {u} "$d"; fi; fi && ' + HOOK + " && " + TRUST)
BRANCH_RE = re.compile(r"[A-Za-z0-9._/-]+")
WHY_MAX = 300  # clone()'s why: git's stderr on one line, cut here so a shop line stays one line
# The clone's modified or staged tracked files go into one named stash (git diff HEAD); untracked files stay. Never
# resets, cleans, checks files out, pops or drops. Paths follow the STASHED marker, so shell startup output is skipped.
STASH = ('d="$HOME/scrum-work/{p}"; [ -d "$d/.git" ] || exit 3; f=$(git -C "$d" diff --name-only HEAD) || exit 1;'
         ' if [ -n "$f" ]; then git -C "$d" stash push -q -m {m} || exit 1; fi; echo STASHED; printf "%s\\n" "$f"')
SHOP_LOGS = ".git/scrum-shop"  # a session's prompt and log, inside the clone's .git so its worktree stays clean
SHOP_ENV = (f'export SCRUM_PW_CHANNEL=chrome SCRUM_CHROME="{CFT_BIN}" SCRUM_SHOP=1 CLAUDE_NOTIFIER_DISABLE=1'
            " CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0; ")  # no braces: START is a str.format template
JEV_KEY_ENV = f'[ -r "{JEV_KEY_FILE}" ] && export TYPESAFE_API_KEY="$(cat "{JEV_KEY_FILE}")"; '  # read on the shop only
START = ("cd ~/scrum-work/{p} && (umask 077 && mkdir -p {d} && cat > {d}/{j}.prompt) || exit 1; {env}" + JEV_KEY_ENV
         + SHOP_ENV + '{art}[ ! -f scrum/backlog.md ] || {backlog}; nohup claude -p "$(cat {d}/{j}.prompt)" --permission-mode acceptEdits{model}'
         ' < /dev/null > {d}/{j}.log 2>&1 & echo $!')
# start(): one home scrum/attachments file into the clone's git-excluded scrum/attachments/ (bytes on stdin, umask
# 077), then the shop's $HOME after an ATTACHED marker, so the prompt can name the file there (job 2475). {f}: a file
# name that fullmatches ATTACH_NAME_RE, shlex-quoted; {sub}: its one folder under scrum/attachments (same rule,
# shlex-quoted), or `.` for none; mkdir -p creates it.
ATTACH_COPY = ('d="$HOME/scrum-work/{p}"; [ -d "$d/.git" ] || exit 3; a="$d/scrum/attachments"/{sub}; umask 077'
               ' && mkdir -p "$a" && cat > "$a/"{f}.tmp && mv -f "$a/"{f}.tmp "$a/"{f} && echo "ATTACHED $HOME"')
# A plain file name: no `/`, never `.`-led or `..`, so it never leaves scrum/attachments (fullmatch).
ATTACH_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*")
ATTACH_TRAIL = ".,;:)]}>'\"`"  # punctuation after a path in prose, never part of the name
# ponytail: liveness is `ps -p` showing claude; a reused pid of another claude keeps a dead job alive until it ends
# After the log tail it prints a newline and the job's `reason` from the clone's scrum/board.json when its stage there is
# `aborted` (a session that closed its own job there leaves no PR and maybe no log line); no python3 or board adds nothing.
ENDED_BOARD = ('import json,sys;d=json.load(open(sys.argv[1]));r=[j.get("reason") for j in d["jobs"] if j.get("id")==sys.argv[2]'
               ' and j.get("stage")=="aborted"];print("\\n" + " ".join(str(r[0]).split())) if r and r[0] else 0')  # no braces
ENDED = ('ps -p {pid} -o command= | grep -q claude && exit 3; f="$HOME/scrum-work/{p}/{d}/{j}.log"; [ -f "$f" ] && tail -c 8192 "$f";'
         " python3 -c '" + ENDED_BOARD + "' \"$HOME/scrum-work/{p}/scrum/board.json\" {j} 2> /dev/null; exit 0")
# stop(): TERM the pid only while `ps -p` shows claude (ENDED's check); exit 3 when it is not claude (already ended).
STOP = 'ps -p {pid} -o command= | grep -q claude || exit 3; kill {pid}'
# reclaim(): each stdin `<id> <pid>` line removes the clone's .claude/worktrees/scrum-<id> unless it is no folder, a
# symlink, or its pid still runs claude (ENDED's check); then one prune. Never a branch, a reset or a clean.
RECLAIM = ('d="$HOME/scrum-work/{p}"; if [ ! -d "$d/.git" ]; then echo RECLAIMED 0; exit 0; fi; cd "$d" || exit 1;'
           ' n=0; while read -r j pid; do w=".claude/worktrees/scrum-$j"; if [ ! -d "$w" ] || [ -L "$w" ]; then continue; fi;'
           ' if [ "$pid" -gt 0 ] && ps -p "$pid" -o command= | grep -q claude; then continue; fi;'
           ' git worktree remove --force -- "$w" > /dev/null 2>&1 && n=$((n + 1)); done; git worktree prune; echo RECLAIMED $n')

CLONES = ("~/code/scrum", "~/code/trevorhecht-skills")  # the clones the shop's ~/.claude skills, agents and rules link to
MD_PULL = " && ".join(f"git -C {c} pull --ff-only" for c in CLONES)
NOTES_DIR = "skills/trevskills-scrum/shop"  # one machine-notes-<alias>.md per worker, beside the clone path below
# ~/.claude skill links md_sync copies as folders anyway: shop sessions cannot Read a link into ~/code (job 3544).
LINKED_SKILLS = ("trevskills-nextjs-ui",)


def notes_import(alias: str) -> str:
    """The CLAUDE.md import line for worker `alias`'s own notes (its facts and the no-writes rule)."""
    return f"@~/code/scrum/{NOTES_DIR}/machine-notes-{alias}.md"


CLEANUP_MARKER = "$HOME/.md-sync-cleanup-done"
# The shop's login shell is zsh, where a glob that matches nothing is an error, so both scripts run in /bin/sh.
# Back up first; a failed backup exits before any mv and writes no marker. mv, not cp: ~/scrum-probe holds a 54 MB
# node tarball plus node_modules, too slow to copy inside STEP_TIMEOUT.
MD_CLEANUP = "/bin/sh -c " + shlex.quote(f'''[ -e "{CLEANUP_MARKER}" ] && exit 0
b="$HOME/md-sync-backup-$(date +%Y-%m-%d-%H%M%S)"
mkdir -p "$b" || exit 1
if [ -e "$HOME/.claude/CLAUDE.md" ]; then cp "$HOME/.claude/CLAUDE.md" "$b/" || exit 1; fi
for m in "$HOME"/.claude/projects/*/memory; do
  [ -d "$m" ] || continue
  k=$(basename "$(dirname "$m")")
  mkdir -p "$b/projects/$k/memory" && cp -R "$m/." "$b/projects/$k/memory/" || exit 1
done
for f in MACHINES.md code/scrum-multi-machine-spec.md scrum-probe; do
  if [ -e "$HOME/$f" ] || [ -L "$HOME/$f" ]; then mv "$HOME/$f" "$b/" || exit 1; fi
done
touch "{CLEANUP_MARKER}"''')
# stdin is the tar from _md_tar(), unpacked in a temp dir under ~/.claude so each mv is a rename. Every memory dir goes,
# then each project's moves in under the key of the shop's own $HOME/scrum-work/<name> (memory_key() in tr). Each
# skills/<name> replaces the shop's ~/.claude/skills/<name> (a link or an older copy); other shop skills stay. Last,
# agents/shared replaces the shop's ~/.claude/agents/shared the same way.
# ponytail: no remote lock; two syncs at once can nest a memory dir. Add a mkdir lock if dispatch ever syncs in parallel.
MD_COPY = "/bin/sh -c " + shlex.quote('mkdir -p "$HOME/.claude/projects" && export TMPDIR="$HOME/.claude" || exit 1; '
                                      + IN_TMP.format('''tar -xf - && mv -f CLAUDE.md "$HOME/.claude/CLAUDE.md" || exit 1
if [ -f scrum-map.md ]; then mv -f scrum-map.md "$HOME/.claude/scrum-map.md" || exit 1; fi
for m in "$HOME"/.claude/projects/*/memory; do
  if [ -e "$m" ] || [ -L "$m" ]; then rm -rf "$m" || exit 1; fi
done
for p in memory/*; do
  [ -d "$p" ] || continue
  k=$(printf %s "$HOME/scrum-work/$(basename "$p")" | tr -c 'A-Za-z0-9' -)
  mkdir -p "$HOME/.claude/projects/$k" && mv "$p" "$HOME/.claude/projects/$k/memory" || exit 1
done
for s in skills/*; do
  [ -d "$s" ] || continue
  n=$(basename "$s")
  mkdir -p "$HOME/.claude/skills" && rm -rf "$HOME/.claude/skills/$n" && mv "$s" "$HOME/.claude/skills/$n" || exit 1
done
if [ -d agents/shared ]; then
  mkdir -p "$HOME/.claude/agents" && rm -rf "$HOME/.claude/agents/shared" && mv agents/shared "$HOME/.claude/agents/shared" || exit 1
fi'''))

# ponytail: module globals with no lock; add one when a second thread calls probe(). Callers treat the dicts as read-only.
TIMED_OUT: dict[str, float] = {}  # job 3137: alias -> time.monotonic() of its last timed-out run call (serve.py shop_tick reads it)
_cache = {}  # alias -> (time.monotonic() of the probe, its result)
_ready = {}  # alias -> (time.monotonic() of the ready() check, its result)
REAL_RUN = subprocess.run  # run() refuses ssh under unittest unless a test replaced subprocess.run


def _mark_down(alias: str) -> None:
    """A timed-out or failed ssh: cache the worker down so later steps skip their own full timeout."""
    _cache[alias] = (time.monotonic(), {"up": False, "load": None, "tools": {}})
    _ready.pop(alias, None)


def run(cmd: str, timeout: float, input: str | bytes | None = None, alias: str = ALIAS) -> subprocess.CompletedProcess:
    """Run `cmd` on worker `alias` (a ~/.ssh/config Host). Secrets go in `input` (stdin), never in `cmd`. stdout and
    stderr come back as str. An alias off PROJECT_RE (an ssh option, user@host) returns 127 with no ssh, and so does
    unittest with the real subprocess.run (no test faked it), as a down shop Mac."""
    argv = ["ssh", alias, *SSH_OPTS, PATH_PREFIX + cmd]
    if not PROJECT_RE.fullmatch(alias):
        return subprocess.CompletedProcess(argv, 127, "", "bad ssh alias")
    if "unittest" in sys.modules and subprocess.run is REAL_RUN:  # a watchdog test must never dispatch to the real shop
        return subprocess.CompletedProcess(argv, 127, "", "ssh refused under unittest")
    hit = _cache.get(alias)
    if cmd != PROBE_CMD and hit and not hit[1]["up"] and time.monotonic() - hit[0] < DOWN_TTL:
        return subprocess.CompletedProcess(argv, 255, "", "worker marked down")  # one failed call per outage
    feed = {"stdin": subprocess.DEVNULL} if input is None else {
        "input": input.encode("utf-8") if isinstance(input, str) else input}
    try:
        r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, **feed)
    except subprocess.TimeoutExpired:
        TIMED_OUT[alias] = time.monotonic()
        _mark_down(alias)
        return subprocess.CompletedProcess(argv, 124, "", f"ssh {alias} timed out after {timeout} s")
    except OSError as e:
        _mark_down(alias)
        return subprocess.CompletedProcess(argv, 127, "", f"ssh {alias} could not start: {e}")
    if r.returncode == 255:  # ssh's own failure; a remote command's 127 (gh missing) leaves a live worker up
        _mark_down(alias)
    return subprocess.CompletedProcess(argv, r.returncode, r.stdout.decode("utf-8", "replace"),
                                       r.stderr.decode("utf-8", "replace"))


def probe(alias: str = ALIAS) -> dict:
    """{"up", "load", "tools"} of worker `alias` from one round trip cached per alias; `load` is the 1-minute load as a
    percent of all cores (board.cpu_load_pct's unit) or None when unreadable. Down (any non-zero exit) is silent and
    never raises."""
    now = time.monotonic()
    hit = _cache.get(alias)
    if hit and now - hit[0] < (UP_TTL if hit[1]["up"] else DOWN_TTL):
        return hit[1]
    r = run(PROBE_CMD, PROBE_TIMEOUT, alias=alias)
    lines = r.stdout.splitlines() if r.returncode == 0 else []
    try:
        load = round(float(lines[0].strip("{} ").split()[0]) / int(lines[1]) * 100, 1)
    except (IndexError, ValueError, ZeroDivisionError):
        load = None
    tools = {t: any(line.rsplit("/", 1)[-1] == t for line in lines) for t in TOOLS}
    _cache[alias] = (now, {"up": r.returncode == 0, "load": load, "tools": tools})
    return _cache[alias][1]


def account_env(name: str) -> str:
    """The shell prefix that selects shop account `name` (a SHOP_ACCOUNTS key) and loads its `claude setup-token` file
    in the shop's own shell, so the token never reaches this Mac's argv, stdout or logs. Dispatch puts it before its
    own `claude` command."""
    conf = SHOP_ACCOUNTS[name]
    return ((f'export CLAUDE_CONFIG_DIR="{conf}"; ' if conf else "")
            + f'[ -r {_token_file(name)} ] && export CLAUDE_CODE_OAUTH_TOKEN="$(cat {_token_file(name)})"; ')


def _token_file(name: str) -> str:
    return f'"{SHOP_ACCOUNTS[name] or "$HOME/.claude"}/oauth-token"'


def state_path(name: str) -> Path:
    """`name` beside pulse.log: SCRUM_PULSE's folder, else the folder of _registry() (board.pulse_path's rule)."""
    return Path(os.environ.get("SCRUM_PULSE") or _registry().parent / "pulse.log").with_name(name)


def _epoch(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def expected_emails(path: Path | None = None) -> dict:
    """{account: email} from account-emails.json beside pulse.log (or `path`); missing or malformed: {}."""
    try:
        data = json.loads((path or state_path("account-emails.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and v} if isinstance(data, dict) else {}


def token_weeks() -> dict:
    """{(alias, account): weekly reset epoch} from shop-token-weeks.json beside pulse.log; missing or malformed: {}."""
    try:
        data = json.loads(state_path("shop-token-weeks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {(a, n): _epoch(v) for a, row in data.items() if isinstance(row, dict)
            for n, v in row.items() if _epoch(v) is not None}


def _read_check(stdout: str) -> tuple[bool | None, float | None]:
    """(the check's answer ok or not from the last `result` line, None when there is none; the last rate_limit_event's
    seven_day resetsAt, None when unreadable) from ACCOUNT_CHECK's stream-json stdout. Lines that are not JSON are skipped."""
    answer = reset = None
    for line in stdout.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get("type") == "result":
            answer = "ok" in str(row.get("result", "")).lower()
        elif row.get("type") == "rate_limit_event":
            try:
                reset = _epoch(row["rate_limit_info"]["unifiedWindows"]["seven_day"]["resetsAt"])
            except (KeyError, TypeError):
                reset = None
    return answer, reset


def _save_week(alias: str, name: str, reset: float) -> None:
    """Merge `reset` into shop-token-weeks.json under flock on shop-token-weeks.lock, replacing the file with
    os.replace. A failed write is dropped."""
    path = state_path("shop-token-weeks.json")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path.with_name("shop-token-weeks.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            data = data if isinstance(data, dict) else {}
            row = data.get(alias) if isinstance(data.get(alias), dict) else {}
            data[alias] = {**row, name: reset}
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, path)
    except OSError:
        pass


def _local_resets() -> dict:
    """{account: this Mac's seven_day resets_at or None} from each SHOP_ACCOUNTS config dir's usage.json."""
    home, out = os.environ.get("HOME") or str(Path.home()), {}
    for n, conf in SHOP_ACCOUNTS.items():
        folder = conf.replace("$HOME", home) if conf else f"{home}/.claude"
        try:
            out[n] = _epoch(json.loads(Path(folder, "usage.json").read_text(encoding="utf-8"))["rate_limits"]["seven_day"]["resets_at"])
        except (OSError, ValueError, KeyError, TypeError):
            out[n] = None
    return out


def token_account(name: str, reset, now: float) -> tuple[str, str | None]:
    """Which account the token of `name` is on, from its weekly `reset`: ("ok", None) when only `name`'s own local
    reset (usage.json) is within RESET_MATCH_S of it, ("wrong", other) when exactly one other account's is and `name`'s
    is not, else ("unknown", None): a missing, malformed or past reset on the token or on `name`, two accounts sharing
    the match, or no match."""
    reset, local = _epoch(reset), _local_resets()
    if reset is None or reset <= now or local.get(name) is None or local[name] <= now:
        return "unknown", None
    hits = [n for n, r in local.items() if r is not None and r > now and abs(r - reset) <= RESET_MATCH_S]
    if hits == [name]:
        return "ok", None
    if name not in hits and len(hits) == 1:
        return "wrong", hits[0]
    return "unknown", None


def _label(name: str, emails: dict) -> str:
    return emails.get(name) or f"the Claude {name} account"


def token_path(name: str) -> str:
    return f"{SHOP_ACCOUNTS[name] or '~/.claude'}/oauth-token".replace("$HOME", "~")


def token_steps(name: str, alias: str, emails: dict | None = None) -> str:
    """From `Run claude setup-token` on: the steps that sign `name`'s shop token in and read the email back."""
    want = _label(name, expected_emails() if emails is None else emails)
    return (f"claude setup-token in the shop GUI signed in to claude.ai as {want}, save the token to {token_path(name)} "
            f"on the shop, then run python3 ~/.claude/skills/trevskills-scrum/shop.py setup {alias} on this Mac and "
            f"check account {name} reads signed in as {want}")


def token_hint(name: str, alias: str) -> str:
    """The note after a setup `account` line that needs a new token."""
    return f" (run {token_steps(name, alias)})"


def _account_read(name: str, alias: str) -> tuple[str, float | None]:
    """("ok" | "no token" | "not ready", the token's weekly reset or None). The check runs once; its reset, when
    readable whatever the exit code, is saved with _save_week."""
    r = run(f"[ -r {_token_file(name)} ] || exit {NO_TOKEN}; {account_env(name)}{ACCOUNT_CHECK}", ACCOUNT_TIMEOUT,
            alias=alias)
    answer, reset = _read_check(r.stdout)
    if reset is not None:
        _save_week(alias, name, reset)
    if answer is None:
        answer = "ok" in r.stdout.lower()
    if r.returncode == 0 and answer:
        return "ok", reset
    return ("no token" if r.returncode == NO_TOKEN else "not ready"), reset


def _account(name: str, alias: str) -> str:
    """"ok" when shop account `name` answers a headless `claude -p`, "no token" when its token file is missing, else
    "not ready"."""
    return _account_read(name, alias)[0]


def _permissions_script() -> str:
    """The Python the shop runs from stdin to merge SHOP_PERMISSIONS into its ~/.claude/settings.json; prints
    `changed` or `same`, and exits non-zero without writing on malformed JSON."""
    return (f"import json, os, sys, tempfile\nPERMS = json.loads({json.dumps(SHOP_PERMISSIONS)!r})\nEDIT_CHECK_CMD = {EDIT_CHECK_CMD!r}\n"
            f"STOP_CHECK_CMD = {STOP_CHECK_CMD!r}\nCLAMP_CMD = {CLAMP_CMD!r}\n{MERGE_SCRIPT}")


def _done(r: subprocess.CompletedProcess) -> tuple[str, str]:
    return ("changed", "") if r.returncode == 0 else ("failed", f" (exit {r.returncode})")


def _local_secret(argv: list[str]) -> tuple[str, str]:
    """(the stripped stdout of `argv` run on this Mac, "") or ("", " (exit <n>)"): 127 when it cannot start, 124 on a
    timeout, 1 for an exit 0 with no output. Never prints it."""
    try:
        local = subprocess.run(argv, capture_output=True, text=True, timeout=STEP_TIMEOUT)
    except OSError:
        return "", " (exit 127)"
    except subprocess.TimeoutExpired:
        return "", " (exit 124)"
    secret = local.stdout.strip()
    return (secret, "") if secret and not local.returncode else ("", f" (exit {local.returncode or 1})")


def _gh_login(alias: str) -> tuple[str, str]:
    """Pipe this Mac's gh token into the shop's gh login on stdin, unless the shop is already logged in."""
    if run("gh auth status", STEP_TIMEOUT, alias=alias).returncode == 0:
        return "ok", ""
    token, note = _local_secret(["gh", "auth", "token"])
    return _done(run(GH_LOGIN, STEP_TIMEOUT, input=token, alias=alias)) if token else ("failed", note)


def _gh_git(alias: str) -> tuple[str, str]:
    if "gh auth git-credential" in run(GIT_HELPER, STEP_TIMEOUT, alias=alias).stdout:
        return "ok", ""
    return _done(run("gh auth setup-git", STEP_TIMEOUT, alias=alias))


def _git_email(alias: str) -> tuple[str, str]:
    """"ok" when the shop's global user.email is set and not a hostname `.local` address; else one GIT_EMAIL_SET call
    that sets the account's GitHub noreply address, read on the shop, never with an empty value."""
    r = run(GIT_EMAIL_CHECK, STEP_TIMEOUT, alias=alias)
    lines = [line.strip() for line in r.stdout.splitlines() if line.strip()]  # a shell startup line may come first
    if r.returncode == 0 and lines and not lines[-1].endswith(".local"):
        return "ok", ""
    return _done(run(GIT_EMAIL_SET, STEP_TIMEOUT, alias=alias))


def _owa_links(alias: str) -> tuple[str, str]:
    r = run(OWA_CHECK, STEP_TIMEOUT, alias=alias)
    if r.returncode:
        return _done(r)
    missing = [n for n in r.stdout.split() if n in OWA_LINKS]
    if not missing:
        return "ok", ""
    return _done(run(" && ".join(f'ln -s "$HOME/.claude/{n}" "$HOME/.claude-owa/{n}"' for n in missing), STEP_TIMEOUT,
                     alias=alias))


def _permissions(alias: str) -> tuple[str, str]:
    r = run("python3 -", STEP_TIMEOUT, input=_permissions_script(), alias=alias)
    if r.returncode:
        return _done(r)
    return ("changed" if "changed" in r.stdout.split() else "ok"), ""  # split: a shell startup line may come first


def _account_step(name: str, alias: str) -> tuple[str, str]:
    """The setup `account <name>` result and note: ok or not ready as the check says, then what this call's weekly reset
    says of the token's account (job 3443)."""
    a, reset = _account_read(name, alias)
    result = "ok" if a == "ok" else "not ready"
    if a == "no token":
        return result, token_hint(name, alias)
    if reset is None:
        return result, ""
    emails = expected_emails()
    verdict, other = token_account(name, reset, time.time())
    if verdict == "ok":
        return result, f" (signed in as {_label(name, emails)}, by its weekly reset)"
    if verdict == "wrong":
        return result, (f" (signed in as {_label(other, emails)}, not {_label(name, emails)}, by its weekly reset)"
                        + token_hint(name, alias))
    return result, " (email not confirmed by its weekly reset)"


def _codex_login(alias: str) -> tuple[str, str]:
    """"ok" when the shop's codex is logged in; else one CODEX_LOGIN call with no input, "not ready" when its token
    file is missing."""
    if run("codex login status", STEP_TIMEOUT, alias=alias).returncode == 0:
        return "ok", ""
    r = run(CODEX_LOGIN, STEP_TIMEOUT, alias=alias)
    return ("not ready", CODEX_HINT) if r.returncode == NO_TOKEN else _done(r)


def _install(check: str, install: str, alias: str) -> tuple[str, str]:
    """"ok" when `check` exits 0 on worker `alias`; else one `install` call of INSTALL_TIMEOUT."""
    if run(check, STEP_TIMEOUT, alias=alias).returncode == 0:
        return "ok", ""
    return _done(run(install, INSTALL_TIMEOUT, alias=alias))


def _jev_key(alias: str) -> tuple[str, str]:
    """Pipe this Mac's Keychain TypeSafe key into the shop's JEV_KEY_FILE on stdin, unless that file is non-empty."""
    r = run(f'[ -s "{JEV_KEY_FILE}" ]', STEP_TIMEOUT, alias=alias)
    if r.returncode == 0:
        return "ok", ""
    if r.returncode in (124, 255):  # worker unreachable: no Keychain read for a key it cannot receive
        return _done(r)
    key, note = _local_secret(JEV_KEYCHAIN)
    return _done(run(JEV_KEY_WRITE, STEP_TIMEOUT, input=key, alias=alias)) if key else ("failed", note)


def _accounts(alias: str) -> list[str]:
    """The SHOP_ACCOUNTS names on `alias`'s workers() line, in SHOP_ACCOUNTS order; every one when it has no line."""
    line = next((w.accounts for w in workers() if w.alias == alias), SHOP_ACCOUNTS)
    return [n for n in SHOP_ACCOUNTS if n in line]


def setup(alias: str = ALIAS) -> dict[str, str]:
    """Prepare worker `alias` for a scrum job: {step: "ok"|"changed"|"failed"|"not ready"}, printing one
    `<step>: <result>` line per step and never remote output; the account steps cover _accounts(alias). Every step
    checks before it acts, so a second run changes nothing. A down worker prints `shop: down` and returns
    {"shop": "failed"} after the one probe. Drops only this alias's probe and ready() caches."""
    _cache.pop(alias, None)
    _ready.pop(alias, None)
    p = probe(alias)
    if not p["up"]:
        print("shop: down", flush=True)
        return {"shop": "failed"}
    tools = p["tools"]
    steps = {"node": lambda: ("ok", "") if tools["node"] else _done(run(NODE_INSTALL, INSTALL_TIMEOUT, alias=alias)),
             "gh": lambda: ("ok", "") if tools["gh"] else _done(run(GH_INSTALL, INSTALL_TIMEOUT, alias=alias)),
             "gh login": lambda: _gh_login(alias), "gh git": lambda: _gh_git(alias),
             "git email": lambda: _git_email(alias),
             "permissions": lambda: _permissions(alias), "owa links": lambda: _owa_links(alias),
             **{f"account {n}": (lambda n=n: _account_step(n, alias)) for n in _accounts(alias)},
             "codex": lambda: _install(CODEX_CHECK, CODEX_INSTALL, alias), "codex login": lambda: _codex_login(alias),
             "ruff": lambda: _install(RUFF_CHECK, RUFF_INSTALL, alias),
             "playwright": lambda: _install(PLAYWRIGHT_CHECK, PLAYWRIGHT_INSTALL, alias),
             "webkit": lambda: _install(WEBKIT_CHECK, WEBKIT_INSTALL, alias),
             "chrome": lambda: _install(f'[ -x "{CFT_BIN}" ]', CFT_INSTALL, alias),
             "agent links": lambda: _install(AGENT_LINKS_CHECK, AGENT_LINKS_INSTALL, alias), "jev key": lambda: _jev_key(alias)}
    out = {}
    for name, step in steps.items():
        out[name], note = step()
        print(f"{name}: {'ok (changed)' if out[name] == 'changed' else out[name]}{note}", flush=True)
    _cache.pop(alias, None)  # the steps changed what probe() and ready() report
    _ready.pop(alias, None)
    return out


def ready(alias: str = ALIAS) -> dict:
    """{"ready", "up", "gh", "node", "claude", "accounts": {<name>: bool for _accounts(alias)}}, all bools, of worker
    `alias`. `ready`: up, gh logged in, node and claude present and at least one account answering. A down worker
    returns all false at once, with no ssh beyond probe()'s cache; an up result is cached per alias for READY_TTL and
    setup(alias) clears it. Prints nothing."""
    p = probe(alias)
    if not p["up"]:
        return {"ready": False, "up": False, "gh": False, "node": False, "claude": False,
                "accounts": {n: False for n in _accounts(alias)}}
    now = time.monotonic()
    hit = _ready.get(alias)
    if hit and now - hit[0] < READY_TTL:
        return hit[1]
    gh = run("gh auth status", STEP_TIMEOUT, alias=alias).returncode == 0
    accounts = {n: _account(n, alias) == "ok" for n in _accounts(alias)}
    node, claude = p["tools"]["node"], p["tools"]["claude"]
    _ready[alias] = (now, {"ready": gh and node and claude and any(accounts.values()), "up": True, "gh": gh,
                           "node": node, "claude": claude, "accounts": accounts})
    return _ready[alias][1]


def _env_send(cmd: str, path: Path, alias: str) -> str:
    """The bytes of `path` on stdin to `cmd` on worker `alias`: "copied", "none" (no such file; no ssh) or "failed"."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return "none"
    except OSError:
        return "failed"
    if not probe(alias)["up"]:
        return "failed"
    return "copied" if run(cmd, STEP_TIMEOUT, input=data, alias=alias).returncode == 0 else "failed"


def env_copy(project: str, repo: str, alias: str = ALIAS) -> str:
    """Copy `<repo>/.env.local` to the shop's `~/scrum-work/<project>/.env.local` over stdin under umask 077:
    "copied", "none" (no .env.local; no ssh) or "failed" (a bad project name, a down shop Mac or a failed copy).
    Prints and logs nothing."""
    if not PROJECT_RE.fullmatch(project):
        return "failed"
    return _env_send(ENV_COPY.format(p=project), Path(repo) / ".env.local", alias)


def prod_env_copy(project: str, repo: str, alias: str = ALIAS) -> str:
    """env_copy for `<repo>/.env.prod` (job 3167). serve.shop_pass calls it for a board.shop_task only. Prints and logs
    nothing."""
    if not PROJECT_RE.fullmatch(project):
        return "failed"
    return _env_send(PROD_ENV_COPY.format(p=project), Path(repo) / ".env.prod", alias)


def prod_env_remove(project: str, alias: str = ALIAS) -> bool:
    """Delete the shop clone's .env.prod (and a half-sent copy) on worker `alias`: True when neither is left, False on a
    failed call, a down shop Mac or a bad project name (no ssh then)."""
    return bool(PROJECT_RE.fullmatch(project)) \
        and run(PROD_ENV_REMOVE.format(p=project), STEP_TIMEOUT, alias=alias).returncode == 0


def _render_auth(text: str) -> str | None:
    """project.md's `- Render auth:` path read from a job worktree ($WT, as lanes/review.md does) as a repo-relative
    path, or None: no line, or a path outside the repo, under .claude/ or with a character off [A-Za-z0-9._/-]."""
    m = RENDER_AUTH_RE.search(text)
    if not m:
        return None
    rel = posixpath.normpath(".claude/worktrees/scrum-x/" + m.group(1).strip())
    if rel.startswith("..") or posixpath.isabs(rel) or (rel + "/").startswith(".claude/") \
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", rel):
        return None
    return rel


def _conventions(text: str, repo: str) -> list[str]:
    """project.md's first `- Conventions to read:` line as home-relative paths, each once, in line order: the paths
    under this Mac's home and outside `repo` (as given and as realpath) whose home-relative path starts with a
    CONVENTIONS_DIRS entry, ends in .md and stays on [A-Za-z0-9._/-]. A relative, `~/` or quoted token never matches."""
    m = CONVENTIONS_RE.search(text)
    if not m:
        return []
    home, out = str(Path.home()) + "/", []
    repos = {posixpath.normpath(repo), os.path.realpath(repo)}
    for token in re.split(r"[,\s]+", m.group(1)):
        path = posixpath.normpath(token)
        if not path.startswith(home) or any(p == r or p.startswith(r + "/") for p in (path, os.path.realpath(path))
                                            for r in repos):
            continue
        rel = path[len(home):]
        if rel.startswith(CONVENTIONS_DIRS) and rel.endswith(".md") and re.fullmatch(r"[A-Za-z0-9._/-]+", rel) \
                and rel not in out:
            out.append(rel)
    return out


def profile_copy(project: str, repo: str, alias: str = ALIAS) -> str:
    """Write the shop's ~/scrum-work/<project>/scrum/project.md from this Mac's <repo>/scrum/project.md (stdin only,
    tmp file + mv -f), so a cloud-job session there keeps its E2E, Test sign-in and Render auth lines (cloud.md Setup).
    The repo path (as given and its realpath) becomes the shop clone and any other path under this Mac's home moves
    to the shop's $HOME; every other byte is unchanged. The same call adds setup's `scrum/` and `.claude/worktrees/`
    lines to the clone's .git/info/exclude. Then the file the Render auth line names, when _render_auth() accepts it
    and it exists here, goes to the same repo-relative path there (mode 600, bytes on stdin only). Then each
    Conventions file _conventions() keeps and this Mac can read goes to the same home-relative path in the shop's
    $HOME, one CONVENTIONS_COPY call each (mode 600, bytes on stdin only; every file is read before any ssh).
    "copied"; "none" with no ssh when there is no project.md here; "failed" with no ssh for a name off PROJECT_RE, or
    for a down shop Mac, no clone there or a failed or timed-out copy, which runs no later copy. Prints nothing."""
    if not PROJECT_RE.fullmatch(project):
        return "failed"
    try:
        text = (Path(repo) / "scrum" / "project.md").read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return "none"
    except OSError:
        return "failed"
    rel = _render_auth(text)
    try:
        auth = (Path(repo) / rel).read_bytes() if rel else None
    except OSError:
        auth = None
    conventions = []
    for name in _conventions(text, repo):
        try:
            conventions.append((name, (Path.home() / name).read_bytes()))
        except OSError:  # missing or unreadable here: not copied
            pass
    paths = sorted({str(repo), os.path.realpath(repo)}, key=len, reverse=True)
    text = re.sub("(?:" + "|".join(map(re.escape, paths)) + r")(?![A-Za-z0-9._-])",
                  lambda _: f"{HOME_TOKEN}/scrum-work/{project}", text)
    text = text.replace(str(Path.home()) + "/", HOME_TOKEN + "/")
    if not probe(alias)["up"] or run(PROFILE_COPY.format(p=project, t=HOME_TOKEN), STEP_TIMEOUT,
                                     input=text.encode("utf-8", "surrogateescape"), alias=alias).returncode:
        return "failed"
    if auth is not None and run(AUTH_COPY.format(p=project, d=shlex.quote(posixpath.dirname(rel)),
                                                 f=shlex.quote(rel)), STEP_TIMEOUT, input=auth, alias=alias).returncode:
        return "failed"
    for name, data in conventions:
        if run(CONVENTIONS_COPY.format(d=shlex.quote(posixpath.dirname(name)), f=shlex.quote(name)), STEP_TIMEOUT,
               input=data, alias=alias).returncode:
            return "failed"
    return "copied"


def clone(project: str, url: str, alias: str = ALIAS, branch: str | None = None) -> tuple[bool, str]:
    """Clone `url` into the shop's ~/scrum-work/<project>, or fetch and fast-forward that clone to origin's HEAD when
    its origin is `url`: (True, "") or (False, why). why is "bad project or URL" with no ssh for a name off PROJECT_RE
    or a URL off REPO_URL_RE (https GitHub only), `origin is not <url>` for another origin, else the call's stderr on
    one line (whitespace runs collapsed, cut to WHY_MAX), or `exit <code>` with none (a merge that is not a
    fast-forward, local changes it would overwrite, a failed call). `branch` (the project's `- Base branch:`, job 2949) is
    cloned, checked out and fast-forwarded instead of origin's HEAD; "bad project or URL" for one off BRANCH_RE.
    Never resets or deletes."""
    if not PROJECT_RE.fullmatch(project) or not REPO_URL_RE.fullmatch(url) or (branch and not BRANCH_RE.fullmatch(branch)):
        return False, "bad project or URL"
    r = run(CLONE.format(p=project, u=shlex.quote(url), b=shlex.quote(branch or "")), INSTALL_TIMEOUT, alias=alias)
    if r.returncode == 0:
        return True, ""
    if r.returncode == 3:
        return False, f"origin is not {url}"
    return False, " ".join(r.stderr.split())[:WHY_MAX] or f"exit {r.returncode}"


def stash_dirty(project: str, job_id: str, alias: str = ALIAS) -> list[str] | None:
    """Set the modified or staged tracked files of the shop's ~/scrum-work/<project> aside with one `git stash push`
    named `scrum <job_id>: set aside by shop dispatch <UTC time>`, so a blocked clone() can fast-forward: the paths
    set aside, [] (no stash) when there were none, or None (no .git there, a failed call). None with no ssh for a
    project off PROJECT_RE or a job id off JOB_RE. Untracked files stay; never resets, cleans, checks files out, pops
    or drops a stash: Trevor or a later session decides what happens to it."""
    if not PROJECT_RE.fullmatch(project) or not JOB_RE.fullmatch(job_id):
        return None
    msg = f"scrum {job_id}: set aside by shop dispatch {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}"
    r = run(STASH.format(p=project, m=shlex.quote(msg)), STEP_TIMEOUT, alias=alias)
    lines = r.stdout.splitlines()
    if r.returncode or "STASHED" not in lines:
        return None
    return [ln for ln in lines[lines.index("STASHED") + 1:] if ln]


def _attach(project: str, job_id: str, prompt: str, folder: str, alias: str) -> str | None:
    """Job 2475: copy each file of home's scrum/attachments `folder` that `prompt` names by its path (as given or its
    realpath) to the clone's scrum/attachments/, one ATTACH_COPY call each, and return the prompt with those paths moved
    to the shop's copy; None when a copy fails. A name is one file name or `<folder>/<file>`, each part fullmatching
    ATTACH_NAME_RE; a name off that (`../x`, `a/b/c`, `.x`, `sub/.x`) is refused: one stderr line each, nothing is sent
    and the result is None (so `start` fails and the job stays home). A name with no file here is skipped, its path
    stays as written, with one stderr line."""
    prefixes = sorted({folder.rstrip("/"), os.path.realpath(folder)}, key=len, reverse=True)
    found = re.findall("(?:" + "|".join(map(re.escape, prefixes)) + r")/(\S+)", prompt)
    # a repo-relative `scrum/attachments/<name>` (no path character before it) resolves in the clone: copy only
    rel = re.findall(r"(?<![\w./~-])scrum/attachments/(\S+)", prompt)
    names, home = [], None
    absolute = {n.rstrip(ATTACH_TRAIL) for n in found}
    raws = [n for n in dict.fromkeys(n.rstrip(ATTACH_TRAIL) for n in found + rel) if n]  # `` = a bare folder mention
    refused = [n for n in raws if not all(ATTACH_NAME_RE.fullmatch(x) for x in n.split("/")) or n.count("/") > 1]
    for raw in refused:
        print(f"shop: {project}: {job_id}: attachment {raw!r} refused (not a file name or folder/file name)",
              file=sys.stderr)
    if refused:
        return None
    for raw in raws:
        try:
            data = (Path(folder) / raw).read_bytes()
        except OSError:
            print(f"shop: {project}: {job_id}: attachment {raw!r} not found here", file=sys.stderr)
            continue
        sub, _, leaf = raw.rpartition("/")
        copy = ATTACH_COPY.format(p=project, f=shlex.quote(leaf), sub=shlex.quote(sub or "."))
        r = run(copy, STEP_TIMEOUT, input=data, alias=alias)
        marks = [ln[len("ATTACHED "):] for ln in r.stdout.splitlines() if ln.startswith("ATTACHED /")]
        if r.returncode or not marks:
            return None
        home = marks[-1].rstrip()
        if raw in absolute:
            names.append(raw)
    if not names:
        return prompt
    there = f"{home}/scrum-work/{project}/scrum/attachments/"
    return re.sub("(?:" + "|".join(map(re.escape, prefixes)) + ")/(" + "|".join(map(re.escape, names))
                  + r")(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])", lambda m: there + m.group(1), prompt)


def start(project: str, job_id: str, prompt: str, account: str, model: str | None = None,
          alias: str = ALIAS, backlog: list[str] | None = None, attachments: str | None = None,
          artifact: bool = False) -> int | None:
    """Start a headless `claude -p` cloud-job session in the shop's ~/scrum-work/<project> on SHOP_ACCOUNTS `account`,
    in the background with its output in .git/scrum-shop/<job_id>.log: its pid, or None (a non-zero exit, output that
    is not a pid). `prompt` goes only on stdin, into a umask 077 prompt file. None with no ssh for a project off
    PROJECT_RE, a job id off JOB_RE or an unknown account. `backlog` (home's open lines naming a tests/ file) replaces the
    clone's scrum/backlog.md, when it exists, as base64 in the command (never shell text); none or empty empties it.
    `attachments` (home's scrum/attachments folder): the files the prompt names there go to the clone first (_attach);
    a failed copy or a refused attachment name is None with no session. `artifact` (board.publishes_pick_page) gives the
    session the Artifact tool, as board.spawn does (13.6k tokens on every start)."""
    if not PROJECT_RE.fullmatch(project) or not JOB_RE.fullmatch(job_id) or account not in SHOP_ACCOUNTS:
        return None
    if attachments and (prompt := _attach(project, job_id, prompt, attachments, alias)) is None:
        return None
    lines = [ln for ln in backlog or [] if isinstance(ln, str)]
    write = (": > scrum/backlog.md" if not lines else "printf %s " + base64.b64encode(("\n".join(lines) + "\n").encode()).decode()
             + " | (base64 -D 2>/dev/null || base64 -d) > scrum/backlog.md")
    r = run(START.format(p=project, d=SHOP_LOGS, j=job_id, env=account_env(account), backlog=write,
                         model=f" --model {shlex.quote(model)}" if model else "",
                         art="export CLAUDE_CODE_ARTIFACT=1; " if artifact else ""), STEP_TIMEOUT, input=prompt,
            alias=alias)
    out = r.stdout.split()  # the pid is the last word: a shell startup line may come first
    return int(out[-1]) if r.returncode == 0 and out and re.fullmatch(r"[0-9]{1,10}", out[-1]) else None


def ended(project: str, job_id: str, pid: int, alias: str = ALIAS) -> str | None:
    """The last 8192 bytes of a finished shop session's log ("" with no log), then, when the job's stage in the clone's
    scrum/board.json is `aborted`, a newline and its reason (ENDED_BOARD), or None while `ps -p <pid>` still shows
    claude, the shop Mac is down, a name is off PROJECT_RE or JOB_RE, or the call fails. Prints nothing."""
    if not PROJECT_RE.fullmatch(project) or not JOB_RE.fullmatch(job_id) or not probe(alias)["up"]:
        return None
    r = run(ENDED.format(pid=int(pid), p=project, d=SHOP_LOGS, j=job_id), ENDED_TIMEOUT, alias=alias)
    return r.stdout if r.returncode == 0 else None


def stop(project: str, job_id: str, pid: int, alias: str = ALIAS) -> bool:
    """TERM the shop session `pid` of job `job_id` while `ps -p` still shows claude (job 2147: serve.py's hard stop):
    True when it was signalled or had already ended, False on a failed call, an unreachable Mac or a name off PROJECT_RE
    or JOB_RE (no ssh then). Never signals a pid that is not claude."""
    if not PROJECT_RE.fullmatch(project) or not JOB_RE.fullmatch(job_id):
        return False
    return run(STOP.format(pid=int(pid)), STEP_TIMEOUT, alias=alias).returncode in (0, 3)


def reclaim(project: str, jobs: list[tuple[str, int]], alias: str = ALIAS) -> int | None:
    """Remove the shop clone ~/scrum-work/<project>'s .claude/worktrees/scrum-<id> of each (id, pid) in `jobs` with
    `git worktree remove --force`, then `git worktree prune` once (RECLAIM, one run() call, INSTALL_TIMEOUT): the
    folders removed, 0 with no clone there, None on a failed or timed-out call. The pairs go only on stdin; a pair whose
    folder is missing or a symlink, or whose pid (0: none) still runs claude, is skipped. None with no ssh for a project
    off PROJECT_RE; an id off JOB_RE is dropped first. Never deletes a branch, resets or cleans (job 1550)."""
    if not PROJECT_RE.fullmatch(project):
        return None
    pairs = "".join(f"{j} {int(pid or 0)}\n" for j, pid in jobs if isinstance(j, str) and JOB_RE.fullmatch(j))
    r = run(RECLAIM.format(p=project), INSTALL_TIMEOUT, input=pairs, alias=alias)
    counts = [ln.split()[1] for ln in r.stdout.splitlines() if re.fullmatch(r"RECLAIMED [0-9]+", ln.strip())]
    return int(counts[-1]) if r.returncode == 0 and counts else None


def memory_key(path: str) -> str:
    """Claude Code's ~/.claude/projects/ dir name for `path`: every character outside [A-Za-z0-9] becomes `-`."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def _registry() -> Path:
    """projects.json's path: SCRUM_REGISTRY, else ~/.claude/trevskills-scrum/projects.json (read_registry's rule)."""
    return Path(os.environ.get("SCRUM_REGISTRY") or Path.home() / ".claude" / "trevskills-scrum" / "projects.json")


def workers() -> list[Worker]:
    """One Worker(alias, max, accounts) per valid line of workers.txt beside projects.json, in file order. A line is
    `<alias> <max jobs> <account>[,<account>...]`; `#` starts a comment. A line without 3 fields, an alias off
    PROJECT_RE (never an ssh option) or already listed, a max off MAX_RE, or an empty, repeated or unknown
    (SHOP_ACCOUNTS) account is skipped. No file: today's one shop Mac with AUTO_CEILING as its max (job 3098: its
    shoplimit.py limit starts at 2 and moves under it); an unreadable file or no valid line: []."""
    try:
        text = (_registry().parent / "workers.txt").read_text(encoding="utf-8")
    except FileNotFoundError:
        return [Worker(ALIAS, AUTO_CEILING, ("owa", "main"))]
    except (OSError, ValueError):
        return []
    out = []
    for line in text.splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) != 3:
            continue
        alias, most, names = fields[0], fields[1], fields[2].split(",")
        if PROJECT_RE.fullmatch(alias) and MAX_RE.fullmatch(most) and len(set(names)) == len(names) \
                and all(n in SHOP_ACCOUNTS for n in names) and alias not in (w.alias for w in out):
            out.append(Worker(alias, int(most), tuple(names)))
    return out


def _projects() -> dict[str, Path]:
    """{folder name: repo} for each projects.json entry (SCRUM_REGISTRY moves it) with a scrum/ dir whose folder name
    matches PROJECT_RE and whose memory_key() no other such entry shares (app.one and app-one would share one shop
    memory dir). Read here as board.read_registry does, since board.py and serve.py will import shop."""
    try:
        paths = json.loads(_registry().read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(paths, list):
        return {}
    repos = [Path(p) for p in paths
             if isinstance(p, str) and PROJECT_RE.fullmatch(Path(p).name) and (Path(p) / "scrum").is_dir()]
    keys = [memory_key(r.name) for r in repos]
    return {r.name: r for r in repos if keys.count(memory_key(r.name)) == 1}


def _ignored(folder: Path, names: list[str]) -> set[str]:
    """Those of names (files under folder) that folder's git repo ignores; none outside a repo or when git fails.
    REAL_RUN: a local read, not one of the calls tests fake."""
    try:
        r = REAL_RUN(["git", "-C", str(folder), "check-ignore", "-z", "--stdin"], capture_output=True,
                     input=b"".join(os.fsencode(n) + b"\0" for n in names), timeout=STEP_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return set()
    return {os.fsdecode(n) for n in r.stdout.split(b"\0")} if r.returncode == 0 else set()


def _tar_folder(tar: tarfile.TarFile, d: Path, arc: str) -> None:
    """Add folder d (a link to one is followed) to tar under arc, less what the git repo holding it ignores, its links
    copied as files (a directory link is walked, once per real path) and a broken one skipped."""
    found, direct = {}, []  # direct: not beyond a directory link, which check-ignore refuses
    root = os.path.realpath(d)
    seen = set()  # real paths of walked dirs: a directory link back up the tree is not walked twice
    for top, dirs, files in os.walk(d, followlinks=True):
        real = os.path.realpath(top)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        for f in sorted(files):
            p = Path(top, f)
            if p.is_file():  # follows a link; a broken one is skipped (tar.add would raise)
                rel = p.relative_to(d).as_posix()
                found[rel] = p
                if real == os.path.normpath(os.path.join(root, os.path.relpath(top, d))):
                    direct.append(rel)
    ignored = _ignored(d, direct)
    for rel, p in found.items():
        if rel not in ignored:
            tar.add(p, f"{arc}/{rel}")


def _md_tar(alias: str = ALIAS) -> bytes:
    """The copy step's stdin: CLAUDE.md (this Mac's bytes, a newline when they lack one, then notes_import(alias), left
    out when this repo has no notes file for that worker), scrum-map.md when this Mac has ~/.claude/scrum-map.md, memory/<name>/ for each _projects() entry that has a memory
    dir here, skills/<name>/ for each plain folder in ~/.claude/skills (not a link unless in LINKED_SKILLS, not
    `synced`, a PROJECT_RE name; jobs read files there, e.g. trevskills-email's ai-tells.md) and agents/shared/ when
    ~/.claude/agents/shared is a folder or a link to one, each less what the git repo holding it ignores, its links copied as files (a directory link is walked, once per real path) and a broken one skipped.
    Raises OSError (no CLAUDE.md, a bad read)."""
    claude = Path.home() / ".claude"
    text = (claude / "CLAUDE.md").read_bytes()
    if (Path(__file__).parent / "shop" / f"machine-notes-{alias}.md").is_file():
        text += (b"" if text.endswith(b"\n") else b"\n") + notes_import(alias).encode() + b"\n"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", dereference=True) as tar:
        info = tar.gettarinfo(claude / "CLAUDE.md", "CLAUDE.md")
        info.size = len(text)
        tar.addfile(info, io.BytesIO(text))
        if (claude / "scrum-map.md").is_file():  # shop builders quote it for `- Scrum map:` lines
            tar.add(claude / "scrum-map.md", "scrum-map.md")
        for name, repo in _projects().items():
            mem = claude / "projects" / memory_key(str(repo)) / "memory"
            if mem.is_dir():
                tar.add(mem, f"memory/{name}")
        skills = claude / "skills"
        for d in sorted(skills.iterdir()) if skills.is_dir() else ():
            if ((d.is_symlink() and d.name not in LINKED_SKILLS) or not d.is_dir() or d.name == "synced"
                    or not PROJECT_RE.fullmatch(d.name)):
                continue
            _tar_folder(tar, d, f"skills/{d.name}")
        if (claude / "agents" / "shared").is_dir():
            _tar_folder(tar, claude / "agents" / "shared", "agents/shared")
    return buf.getvalue()


def md_sync(alias: str = ALIAS) -> bool:
    """Make this Mac the single writer of what shop sessions read: pull the shop's skill clones (MD_PULL), run the
    one-time cleanup (MD_CLEANUP) and replace its CLAUDE.md, memory dirs, agents/shared and the skill folders this Mac has
    as plain folders or LINKED_SKILLS links, as real folders (MD_COPY), each one run() of STEP_TIMEOUT.
    True when all three exit 0; False at the first failure, with no later call. This Mac's files are read before any
    ssh, so a missing CLAUDE.md costs no call, and a down shop Mac costs only the probe. Prints nothing."""
    try:
        stream = _md_tar(alias)
    except OSError:
        return False
    if not probe(alias)["up"]:
        return False
    return all(run(cmd, STEP_TIMEOUT, input=data, alias=alias).returncode == 0
               for cmd, data in ((MD_PULL, None), (MD_CLEANUP, None), (MD_COPY, stream)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shop.py", description="Talk to a worker Mac over ssh <alias>.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("probe", "print the probe as one JSON line"),
                       ("setup", "prepare the worker Mac for a scrum job; one line per step"),
                       ("md-sync", "pull the worker's skill clones and copy CLAUDE.md, memory and skill folders there; one line")):
        sub.add_parser(name, help=text).add_argument("alias", nargs="?", help="default: the first workers.txt alias")
    args = parser.parse_args(argv)
    command, alias = args.command, args.alias or next((w.alias for w in workers()), ALIAS)
    if command == "setup":
        return 1 if "failed" in setup(alias).values() else 0
    if command == "md-sync":
        if not probe(alias)["up"]:
            print("shop: down")
            return 1
        ok = md_sync(alias)
        print(f"md-sync: {'ok' if ok else 'failed'}")
        return 0 if ok else 1
    print(json.dumps(probe(alias)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
