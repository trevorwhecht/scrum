#!/usr/bin/env python3
"""Every botwork person's Needs you lane, read-only, for the phone connector (botwork_needs) or the CLI.

  python3 botwork_needs.py [PERSON]

One ssh call per Mac runs a fixed read-only shell script over ~/ClaudeProjects/*/jobs/*.md and prints the job files
whose `Status:` starts with `needs` (the helper's own test). Parsing and wording happen here; text from a Mac is
only ever parsed, never run. Stdlib only. Env: SCRUM_BOTWORK_HOSTS (space separated ssh aliases, wins over the
file), SCRUM_BOTWORK_BIN (a folder of fake `ssh`, required under unittest).
"""
import os, re, shlex, signal, subprocess, sys, time  # noqa: E401
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_HOSTS = ["chang", "weslee", "korbin"]  # deploy.sh's default hosts
HOSTS_FILE = "~/.claude/trevskills-scrum/botwork-hosts.txt"
HOST_OK = re.compile(r"[A-Za-z0-9._-]+")
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
MAC_TIMEOUT = 30
TEXT_MAX = 300
SCRIPT = r"""for f in "$HOME"/ClaudeProjects/*/jobs/*.md; do
[ -f "$f" ] || continue
if grep -i -m1 '^Status:' "$f" | grep -iqE '^Status:[[:space:]]*needs'; then
p=${f#"$HOME"/ClaudeProjects/}; p=${p%%/*}
printf 'JOB\t%s\t%s\t%s\n' "$p" "${f##*/}" "$(stat -f %m "$f" || stat -c %Y "$f")"
printf 'TITLE\t%s\n' "$(grep -m1 '^# ' "$f")"
printf 'NEEDS\t%s\n' "$(grep -i -m1 '^Needs:' "$f")"
fi
done
true"""


class BotworkError(Exception):
    """A refused call. Its text says why."""


class _Down(Exception):
    """A Mac that did not answer: ssh failed to connect, or timed out."""


class _Failed(Exception):
    """A Mac that answered with a failure."""


def _script():
    return SCRIPT


def hosts():
    """The ssh aliases to read: SCRUM_BOTWORK_HOSTS, else the hosts file, else the default; a bad entry is skipped."""
    raw = os.environ.get("SCRUM_BOTWORK_HOSTS", "").split()
    if not raw:
        try:
            lines = Path(os.path.expanduser(HOSTS_FILE)).read_text().splitlines()
        except OSError:
            lines = []
        raw = [w for line in lines for w in [line.split("#")[0].strip()] if w]
    good = []
    for h in raw:
        if HOST_OK.fullmatch(h) and h.lower() not in good:
            good.append(h.lower())
    return good or list(DEFAULT_HOSTS)


def _refuse_in_tests():
    if "unittest" in sys.modules and not os.environ.get("SCRUM_BOTWORK_BIN"):
        raise BotworkError("A test may not reach a real Mac: set SCRUM_BOTWORK_BIN to a folder of fake ssh.")


def _on_mac(host):
    """The script's stdout from one ssh call; the call and all it started are killed after MAC_TIMEOUT seconds."""
    _refuse_in_tests()
    fake = os.environ.get("SCRUM_BOTWORK_BIN")
    ssh = str(Path(fake) / "ssh") if fake else "/usr/bin/ssh"
    cmd = [ssh, *SSH_OPTIONS, "--", host, "/bin/sh -c " + shlex.quote(_script())]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    try:
        out, err = proc.communicate(timeout=MAC_TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise _Down(f"no answer in {MAC_TIMEOUT} s") from None
    if proc.returncode == 255:
        raise _Down(((err or "").strip().splitlines() or ["ssh failed"])[-1])
    if proc.returncode != 0:
        raise _Failed(((err or out or "").strip().splitlines() or [f"exit {proc.returncode}"])[-1])
    return out


def _cut(text):
    text = " ".join(text.split())
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX].rstrip() + "…"


def _waited(secs):
    if secs < 60:
        return "just now"
    if secs < 3600:
        n, unit = int(secs // 60), "minute"
    elif secs < 2 * 86400:
        n, unit = int(secs // 3600), "hour"
    else:
        n, unit = int(secs // 86400), "day"
    return f"{n} {unit}{'' if n == 1 else 's'}"


def _parse(out, now):
    """Jobs as dicts (project, file, title, needs, waited) from the script's output. Text is only read, never run."""
    jobs, cur = [], None
    for line in out.splitlines():
        kind, _, rest = line.partition("\t")
        if kind == "JOB":
            parts = rest.split("\t")
            if len(parts) < 3:
                cur = None
                continue
            try:
                mtime = float(parts[2])
            except ValueError:
                mtime = now
            cur = {"project": parts[0], "file": parts[1], "title": "", "needs": "", "mtime": mtime}
            jobs.append(cur)
        elif cur is not None and kind == "TITLE":
            cur["title"] = rest[2:] if rest.startswith("# ") else rest
        elif cur is not None and kind == "NEEDS":
            cur["needs"] = rest.split(":", 1)[1] if ":" in rest else rest
    for j in jobs:
        j["title"] = _cut(j["title"]) or j["file"]
        j["needs"] = _cut(j["needs"]) or "no ask written"
        j["waited"] = _waited(now - j["mtime"])
    return jobs


def _read(host, now):
    name = host.capitalize()
    try:
        jobs = _parse(_on_mac(host), now)
    except _Down:
        return f"{name}: asleep or not reachable."
    except _Failed as e:
        return f"{name}: could not read ({e})."
    if not jobs:
        return f"{name}: nothing waiting."
    lines = [f"{name}: {len(jobs)} waiting."]
    for j in jobs:
        wait = "Waited just now" if j["waited"] == "just now" else f"Waited {j['waited']}"
        lines.append(f"{j['project']}, {j['title']}. Needs: {j['needs']}. {wait}.")
    return "\n".join(lines)


def needs(person=None):
    """The answer text: each Mac's Needs you jobs, read at once. Raises BotworkError on an unknown person."""
    _refuse_in_tests()
    known = hosts()
    if person is not None and not isinstance(person, str):
        raise BotworkError("person must be a name.")
    if person and person.strip():
        pick = [h for h in known if h == person.strip().lower()]
        if not pick:
            raise BotworkError(f"No botwork person {person.strip()!r}. Known: {', '.join(h.capitalize() for h in known)}.")
        known = pick
    now = time.time()
    with ThreadPoolExecutor(max_workers=len(known)) as pool:
        return "\n".join(pool.map(lambda h: _read(h, now), known))


if __name__ == "__main__":
    try:
        print(needs(sys.argv[1] if len(sys.argv) > 1 else None))
    except BotworkError as e:
        sys.exit(str(e))
