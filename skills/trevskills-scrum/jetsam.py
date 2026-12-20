#!/usr/bin/env python3
"""Read macOS out-of-memory reports (JetsamEvent-*.ips) and name the scrum step behind each (job 2185).

usage: jetsam.py --check   (exit 1 and print each scrum-node report since this file was added; 75 when none yet but
                            under CHECK_DAYS days have passed or the start or reports folder cannot be read; else 0)

SCRUM_JETSAM_DIR overrides the reports folder (/Library/Logs/DiagnosticReports); SCRUM_HEAVY_STEPS_LOG the
heavy-steps.log buildlock.py writes;
SCRUM_MEMORY_HOLDERS_LOG the memory-holders.log serve.py writes (job 2362). Stdlib only; reads, never writes.
"""
import json, math, os, re, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

REPORTS_DIR = Path("/Library/Logs/DiagnosticReports")
AGE_TICKS_PER_S = 24e6  # a process's `age` counts 24 MHz ticks (one process aged 72875 s between reports 72876 s apart)
START_SLACK_S = 5  # cause(): a heavy step that began up to this many seconds after the process did still started it
CHECK_DAYS = 6  # --check passes once this many days since jetsam.py was added hold no scrum-node report
CMD_MAX = 200  # line(): a logged command is cut to this many characters
TEMPFAIL = 75  # --check: not decided yet (sysexits EX_TEMPFAIL)
# a buildlock.py log_step line: `<iso UTC end> <lock stem> <cwd basename> wait=<s>s run=<s>s ...`
STEP_RE = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (\S+) (\S+) wait=\S+ run=(\d+(?:\.\d+)?)s(?: |$)")


def reports_dir() -> Path:
    return Path(os.environ.get("SCRUM_JETSAM_DIR") or REPORTS_DIR)


def number(value) -> float:
    """value as a float when it is a finite int or float (never a bool), else 0."""
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else 0.0


def app_name(name) -> str:
    """A process name cut before ` Helper`, so `Google Chrome Helper (Renderer)` is `Google Chrome`."""
    return str(name or "?").split(" Helper", 1)[0]


def event_at(date) -> float | None:
    """A report body's `date` (`2026-12-04 17:11:35.14 -0800`, fraction optional) as epoch seconds; None when it is
    not one."""
    for shape in ("%Y-%m-%d %H:%M:%S.%f %z", "%Y-%m-%d %H:%M:%S %z"):
        try:
            return datetime.strptime(date, shape).timestamp()
        except (TypeError, ValueError):
            continue
    return None


def read_event(path: Path) -> dict | None:
    """One report as an events() entry; None when the file cannot be read, its body (after the one-line JSON header)
    is not a JSON object, or it has no `processes` list, readable `date` or numeric memoryStatus.pageSize."""
    try:
        body = json.loads(path.read_text(encoding="utf-8", errors="replace").split("\n", 1)[1])
    except (OSError, IndexError, ValueError):
        return None
    if not isinstance(body, dict) or not isinstance(body.get("processes"), list):
        return None
    procs = [p for p in body["processes"] if isinstance(p, dict)]
    status = body.get("memoryStatus")
    page = number(status.get("pageSize")) if isinstance(status, dict) else 0.0
    at = event_at(body.get("date"))
    if not procs or at is None or page <= 0:
        return None
    largest = max(procs, key=lambda p: number(p.get("rpages")))
    coalition = largest.get("coalition")
    beside_claude = coalition is not None and any(
        str(p.get("name") or "").startswith("claude") and p.get("coalition") == coalition for p in procs)
    apps: dict[str, float] = {}
    for p in procs:
        apps[app_name(p.get("name"))] = apps.get(app_name(p.get("name")), 0.0) + number(p.get("rpages"))
    app = max(apps, key=apps.get)
    return {"app": app, "app_gb": apps[app] * page / 1e9, "at": at, "pid": largest.get("pid"), "name": str(largest.get("name") or "?"), "gb": number(largest.get("rpages")) * page / 1e9,
            "started": at - number(largest.get("age")) / AGE_TICKS_PER_S,
            "node_gb": sum(number(p.get("rpages")) for p in procs if p.get("name") == "node") * page / 1e9,
            "scrum_node": largest.get("name") == "node" and beside_claude, "beside_claude": beside_claude}


def events(since: float | None = None) -> list[dict]:
    """One entry per JetsamEvent-*.ips report in reports_dir() dated at or after `since` (every one when None), oldest
    first: `at` (the body's `date`, epoch s), the largest process (most `rpages`) as `name`, `gb` (rpages * pageSize /
    1e9) and `started` (at minus its `age` / 24e6 s), `node_gb` (every `node` process summed) and `scrum_node` (the
    largest is `node` and a process named `claude*` shares its `coalition`) and `beside_claude` (the same test for a largest
    process of any name). A missing folder or a report read_event
    cannot read is skipped. Under unittest with no SCRUM_JETSAM_DIR: [] (no test reads this Mac's reports)."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_JETSAM_DIR"):
        return []
    try:
        paths = sorted(reports_dir().glob("JetsamEvent-*.ips"))
    except OSError:
        return []
    found = [e for p in paths if (e := read_event(p)) is not None and (since is None or e["at"] >= since)]
    return sorted(found, key=lambda e: e["at"])


def heavy_steps_log() -> Path:
    return Path(os.environ.get("SCRUM_HEAVY_STEPS_LOG")
                or Path.home() / ".claude" / "trevskills-scrum" / "heavy-steps.log")


def holder_log() -> Path:
    return Path(os.environ.get("SCRUM_MEMORY_HOLDERS_LOG")
                or Path.home() / ".claude" / "trevskills-scrum" / "memory-holders.log")


def holder_command(pid, at: float) -> str | None:
    """The command of the newest memory-holders.log line (`<iso UTC> <pid> <command>`) for `pid` dated at or before
    `at` (epoch s); None when the log is missing, `pid` is not an int or no well-formed line fits. Skips malformed lines."""
    if not isinstance(pid, int) or isinstance(pid, bool):
        return None
    try:
        lines = holder_log().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    best = None
    for text in lines:
        parts = text.split(" ", 2)
        if len(parts) != 3 or parts[1] != str(pid) or not parts[2].strip():
            continue
        try:
            when = datetime.strptime(parts[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if when <= at and (best is None or when >= best[0]):
            best = (when, parts[2].strip())
    return best[1] if best else None


def steps_at(at: float) -> list[dict]:
    """The heavy-steps.log steps whose span (the logged end time minus `run=` to that end) contains `at`, in log order:
    `stem` (lock), `folder` (cwd basename) and `start` (epoch s). A missing log gives []; a malformed line is skipped.
    A step is logged only when it ends, so one still running, or killed with its wrapper, is never found."""
    try:
        lines = heavy_steps_log().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        if not (m := STEP_RE.match(line)):
            continue
        try:
            end = datetime.strptime(m[1], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if end - float(m[4]) <= at < end + 1:  # the logged end is cut to whole seconds
            found.append({"stem": m[2], "folder": m[3], "start": end - float(m[4])})
    return found


def cause(event: dict, steps: list[dict]) -> str:
    """What made `event`: `scrum node in <stem> <folder>`, naming the latest-started of `steps` that began no more
    than START_SLACK_S after its largest process did, when that process is a scrum node; `scrum node outside any heavy
    step` when no step qualifies; else `<name> beside a claude session (job window or chat)` when another process shares a claude* coalition; else
    `<name> (not a scrum process)`."""
    if not event["scrum_node"]:
        if event.get("beside_claude"):
            return f"{event['name']} beside a claude session (job window or chat)"
        return f"{event['name']} (not a scrum process)"
    began = [s for s in steps if s["start"] <= event["started"] + START_SLACK_S]
    if not began:
        return "scrum node outside any heavy step"
    step = max(began, key=lambda s: s["start"])
    return f"scrum node in {step['stem']} {step['folder']}"


def line(event: dict, steps: list[dict], jobs: list[str] | None = None) -> str:
    """`- <UTC minute> largest <name> <x.x> GB · node total <y.y> GB · steps: <stem> <folder>, ... · jobs: <ids> ·
    cause: <cause>`, `none` for an empty list; no `jobs:` part when `jobs` is None."""
    at = datetime.fromtimestamp(event["at"], timezone.utc).isoformat(timespec="minutes")
    parts = [f"- {at} largest {event['name']} {event['gb']:.1f} GB"]
    if event.get("app") and event["app"] != app_name(event["name"]):
        parts.append(f"largest app {event['app']} {event['app_gb']:.1f} GB")
    parts += [f"node total {event['node_gb']:.1f} GB",
             "steps: " + (", ".join(s["stem"] + " " + s["folder"] for s in steps) or "none")]
    if jobs is not None:
        parts.append("jobs: " + (", ".join(jobs) or "none"))
    why = cause(event, steps)
    parts.append("cause: " + why)
    if why == "scrum node outside any heavy step" or why.endswith(("(not a scrum process)", "beside a claude session (job window or chat)")):
        cmd = holder_command(event.get("pid"), event["at"])
        if cmd:
            parts.append("cmd: " + cmd[:CMD_MAX])
    return " · ".join(parts)


def added_at() -> float | None:
    """When the commit that added this file was made (`git log --diff-filter=A --format=%ct`, the newest such commit),
    as epoch s; None when git fails or the file was never committed."""
    here = Path(__file__).resolve()
    try:
        out = subprocess.run(["git", "-C", str(here.parent), "log", "--diff-filter=A", "--format=%ct", "--", here.name],
                             capture_output=True, text=True, timeout=30).stdout.split()
        return float(out[0])
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None


def main(argv: list[str]) -> int:
    """--check: did a scrum node run macOS out of memory since this fix landed (job 2185)? Prints each such report and
    exits 1; exits TEMPFAIL when there is none but under CHECK_DAYS days have passed, or added_at() or the reports
    folder cannot be read; else 0. Reads only."""
    if argv != ["--check"]:
        print("usage: jetsam.py --check", file=sys.stderr)
        return 2
    start = added_at()
    if start is None:
        print("jetsam: cannot read when jetsam.py was added (git log)", file=sys.stderr)
        return TEMPFAIL
    try:
        os.listdir(reports_dir())
    except OSError as e:
        print(f"jetsam: cannot list the reports folder: {e}", file=sys.stderr)
        return TEMPFAIL
    found = [e for e in events(start) if e["scrum_node"]]
    for e in found:
        print(line(e, steps_at(e["at"])))
    if found:
        return 1
    days = (time.time() - start) / 86400
    if days < CHECK_DAYS:
        print(f"jetsam: no scrum node out of memory in {days:.1f} of {CHECK_DAYS} days so far", file=sys.stderr)
        return TEMPFAIL
    print(f"jetsam: no scrum node out of memory in {days:.1f} days since jetsam.py was added")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
