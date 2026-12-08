#!/usr/bin/env python3
"""Read macOS out-of-memory reports (JetsamEvent-*.ips) and name the scrum step behind each (job 2185).

SCRUM_JETSAM_DIR overrides the reports folder (/Library/Logs/DiagnosticReports). Stdlib only; reads, never writes.
"""
import json, math, os, sys
from datetime import datetime
from pathlib import Path

REPORTS_DIR = Path("/Library/Logs/DiagnosticReports")
AGE_TICKS_PER_S = 24e6  # a process's `age` counts 24 MHz ticks (one process aged 72875 s between reports 72876 s apart)


def reports_dir() -> Path:
    return Path(os.environ.get("SCRUM_JETSAM_DIR") or REPORTS_DIR)


def number(value) -> float:
    """value as a float when it is a finite int or float (never a bool), else 0."""
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else 0.0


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
    return {"at": at, "name": str(largest.get("name") or "?"), "gb": number(largest.get("rpages")) * page / 1e9,
            "started": at - number(largest.get("age")) / AGE_TICKS_PER_S,
            "node_gb": sum(number(p.get("rpages")) for p in procs if p.get("name") == "node") * page / 1e9,
            "scrum_node": largest.get("name") == "node" and coalition is not None and any(
                str(p.get("name") or "").startswith("claude") and p.get("coalition") == coalition for p in procs)}


def events(since: float | None = None) -> list[dict]:
    """One entry per JetsamEvent-*.ips report in reports_dir() dated at or after `since` (every one when None), oldest
    first: `at` (the body's `date`, epoch s), the largest process (most `rpages`) as `name`, `gb` (rpages * pageSize /
    1e9) and `started` (at minus its `age` / 24e6 s), `node_gb` (every `node` process summed) and `scrum_node` (the
    largest is `node` and a process named `claude*` shares its `coalition`). A missing folder or a report read_event
    cannot read is skipped. Under unittest with no SCRUM_JETSAM_DIR: [] (no test reads this Mac's reports)."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_JETSAM_DIR"):
        return []
    try:
        paths = sorted(reports_dir().glob("JetsamEvent-*.ips"))
    except OSError:
        return []
    found = [e for p in paths if (e := read_event(p)) is not None and (since is None or e["at"] >= since)]
    return sorted(found, key=lambda e: e["at"])
