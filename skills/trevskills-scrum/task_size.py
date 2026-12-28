#!/usr/bin/env python3
"""Sorts an ask into `direct` (a script, no Claude session), `quick` (one short task session) or `build` (the lanes)."""
import contextlib, fcntl, json, os, re, shlex, signal, subprocess, sys, time  # noqa: E401
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # works through the skill symlink
import board  # noqa: E402

# The risk rule: a schema or migration, money, logins or auth, a customer-facing page. Whole words, plurals included.
RISK_RE = re.compile(r"\b(?:" + "|".join((
    r"schemas?", r"migrations?", r"migrates?", r"prisma",
    r"(?:database|db)[ -](?:tables?|columns?|fields?|index(?:es)?|indices)",
    r"money", r"payments?", r"pays?", r"refunds?", r"prices?", r"pricing", r"payouts?", r"stripe", r"invoices?",
    r"charges?", r"checkouts?",
    r"logs?[ -]?ins?", r"signs?[ -]?ins?", r"auths?", r"authentication", r"authorizations?", r"passwords?", r"oauth",
    r"permissions?",
    r"customer[ -]facing", r"public[ -]pages?", r"websites?", r"storefronts?", r"home[ -]?pages?", r"landing[ -]pages?",
    r"product[ -]pages?", r"onewitharts\.com",
)) + r")\b", re.I)
BUILD = ("build", None, {})
QUICK = ("quick", None, {})
QUICK_MAX = 300
SIZES = ("direct", "quick", "build")
# a feature.md header line: a key and one word (a Lane may add ` — why`), or the free text of the spec-style keys, so a
# `Kind: ops. Move the items` line, which is the ask itself, stays
HEADER_LINE_RE = re.compile(r"^(?:(?:Size|Lane|Complex|Runs on|Points|Kind|For later|UI surface):[ \t]*[\w-]*"
                            r"(?:[ \t]*—[^\n]*)?[ \t]*$|(?:Hard stops|Human setup):[^\n]*$)\n?", re.M | re.I)
LOOKUP_RE = re.compile(r"(?:check|find|look up|list|show|count|tell me|what|which|when|where|who|how many|is|are|did|"
                       r"text me|send me|remind me)\b", re.I)
EDIT_RE = re.compile(r"\b(?:fix(?:es)?|add|change|update|edit|build|implement|refactor|remove|delete|rename|create|"
                     r"write|make|redesign|style|bug|broken|error|code|repo|commit|merge|deploy)s?\b", re.I)
REGISTRY = Path(__file__).resolve().with_name("direct-tasks.json")
PLACEHOLDER_RE = re.compile(r"\{(\w+)(\?)?\}")  # {name} is needed, {name?} is left out when nothing was captured
OWN = ("python", "here")  # placeholders the runner fills itself: sys.executable and this module's folder
COMPOUND_RE = re.compile(r"[;\r\n\u2028\u2029]|\bthen\b|\band also\b|[.!?][\"')\]]*\s+\S", re.I)
TIMEOUT_MAX = 15
SLOW_TIMEOUT_MAX = 90  # an entry with "slow": true (a quote edit that remakes mockups) may run this long
OUTPUT_MAX = 4000
JEV_TIMEOUT = 5
DIRECT_MAX = 200  # a longer ask is more than one script call


def load_registry() -> list[dict]:
    """The registry's usable entries, each with its compiled `regexes`. A missing or malformed file gives none and a
    bad entry is skipped."""
    path = Path(os.environ.get("SCRUM_DIRECT_TASKS") or REGISTRY)
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return []
    good = []
    for entry in entries if isinstance(entries, list) else []:
        try:
            if not (isinstance(entry["name"], str) and all(isinstance(c, str) for c in entry["command"])
                    and isinstance(entry["command"], list) and isinstance(entry["patterns"], list)):
                continue
            good.append({**entry, "regexes": [re.compile(p, re.I) for p in entry["patterns"]]})
        except (KeyError, TypeError, re.error, OverflowError, RecursionError):
            continue
    return good


def unprefixed(text: str) -> str:
    """text without outer spaces and a leading `please`."""
    return re.sub(r"\Aplease\b[\s,]*", "", text.strip(), flags=re.I)


def quick_lookup(text: str) -> bool:
    """A short ask that opens with a lookup or small data verb and names no repo edit."""
    return len(text.strip()) <= QUICK_MAX and bool(LOOKUP_RE.match(unprefixed(text))) and not EDIT_RE.search(text)


def ask_size(root, text: str) -> str:
    """`quick` or `build` for a text the plain rules could not sort: Jev's size step, or the SCRUM_SIZE_JEV command."""
    if command := os.environ.get("SCRUM_SIZE_JEV"):
        try:
            code, out = spawn(shlex.split(command), JEV_TIMEOUT, text, stderr=subprocess.DEVNULL)
        except (OSError, ValueError):
            return "build"
        return "quick" if code == 0 and out.strip() == "quick" else "build"
    gate = board.jev_gate()
    return gate.run("size", lambda asked: gate.size_ticket(text, asked), Path(root) / "jev.log")


def match_direct(text: str) -> tuple[str, dict | None, dict] | None:
    """`direct` for the first entry, in file order, whose pattern matches the whole ask and fills every needed argument;
    `quick` when a pattern matched but none could be filled; None when nothing matched."""
    ask = unprefixed(text).rstrip(" .!?,:")
    if len(text.strip()) > DIRECT_MAX or COMPOUND_RE.search(ask):  # compound or oversized: the later rules decide
        return None
    matched = False
    for entry in load_registry():
        places = [m for part in entry["command"] for m in PLACEHOLDER_RE.finditer(part) if m[1] not in OWN]
        keys, needed = {m[1] for m in places}, {m[1] for m in places if not m[2]}
        for regex in entry["regexes"]:
            if m := regex.fullmatch(ask):
                matched = True
                args = {k: v.strip() for k, v in m.groupdict().items() if k in keys and v and v.strip()}
                if needed <= set(args):
                    return "direct", entry, args
    return ("quick", None, {}) if matched else None


def sort_ask(root, text: str, ask_jev: bool = True) -> tuple[str, dict | None, dict]:
    """(size, registry entry or None, args as {name: str}); the entry and args are set only for `direct`."""
    if RISK_RE.search(text) or not text.strip():
        return BUILD
    if board.chat_only_reason(f"Lane: task\n{text}"):  # asked as a task, since only a task is refused
        return BUILD
    if lane := board.header_in(board.feature_text(text), "Lane", board.LANES):
        return QUICK if lane == "task" else BUILD
    if found := match_direct(text):
        return found
    if quick_lookup(text):
        return QUICK
    return QUICK if ask_jev and ask_size(root, text) == "quick" else BUILD


def command_of(entry: dict, args: dict) -> list[str]:
    """entry's command with each placeholder filled, one list element each; an element holding an optional one that
    has no value is left out. One pass, so a placeholder inside a captured value stays as typed."""
    values = {**args, "python": sys.executable, "here": str(Path(__file__).resolve().parent)}
    return [PLACEHOLDER_RE.sub(lambda m: str(values.get(m[1], "")), part) for part in entry["command"]
            if all(m[1] in values for m in PLACEHOLDER_RE.finditer(part))]


def timeout_of(entry: dict) -> float:
    """The entry's timeout in seconds, cut to TIMEOUT_MAX (SLOW_TIMEOUT_MAX when the entry has `"slow": true`);
    that maximum when missing or not a number over 0."""
    t, top = entry.get("timeout"), SLOW_TIMEOUT_MAX if entry.get("slow") is True else TIMEOUT_MAX
    return min(t, top) if type(t) in (int, float) and t > 0 else top


def spawn(command: list[str], timeout: float, text: str = "", stderr: int = subprocess.STDOUT) -> tuple[int | None, str]:
    """(exit code, stdout plus, unless stderr says otherwise, stderr) of command with text on stdin and no shell; code
    None on a timeout, after its whole process group is killed. OSError or ValueError when it cannot start."""
    if not command:
        raise ValueError("empty command")
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                            start_new_session=True)
    try:
        out, _ = proc.communicate(text.encode(errors="replace"), timeout=timeout)
        return proc.returncode, out.decode(errors="replace")
    except subprocess.TimeoutExpired as expired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        try:
            out, _ = proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:  # a child that left the group still holds the pipe
            out = expired.output
        return None, (out or b"").decode(errors="replace")


def run_direct(entry: dict, args: dict) -> tuple[bool, str, float]:
    """Run entry's command: (exit was 0, what it printed up to OUTPUT_MAX characters, seconds). Never raises for a
    command that cannot start or runs too long."""
    start, limit = time.monotonic(), timeout_of(entry)
    try:
        code, out = spawn(command_of(entry, args), limit)
    except (OSError, ValueError) as e:
        code, out = 1, f"could not start the command: {e}"
    if code is None:
        out = f"timed out after {limit:g} s and may already have gone through\n{out}"
    return code == 0, out[:OUTPUT_MAX], time.monotonic() - start


def job_size(root, job: str) -> str:
    """The `Size:` header of the job's feature.md; with none, its text sorted by the plain rules alone."""
    try:
        text = (Path(root) / "jobs" / job / "feature.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "build"
    if size := board.header_in(text, "Size", SIZES):
        return size
    head, heading, rest = re.split(r"(^## )", text, maxsplit=1, flags=re.M) if re.search(r"^## ", text, re.M) \
        else (text, "", "")
    body = re.sub(r"\A#\s+", "", (HEADER_LINE_RE.sub("", head) + heading + rest).strip())
    if lane := board.header_in(text, "Lane", board.LANES):  # its own pin still counts once the header lines are gone
        body = f"Lane: {lane}\n{body}" if body else ""
    return sort_ask(root, body, ask_jev=False)[0]


def record_direct(root, entry_name: str, seconds: float, ok: bool) -> None:
    """Add one line for a direct run to <root>/direct-runs.jsonl under the board lock; board.json is not touched."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "entry": entry_name,
                       "seconds": seconds, "ok": ok}) + "\n"
    log, tmp = root / "direct-runs.jsonl", root / "direct-runs.jsonl.tmp"
    with open(root / ".board.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = log.read_bytes() if log.exists() else b""
        if old and not old.endswith(b"\n"):
            old += b"\n"
        tmp.write_bytes(old + line.encode())
        os.replace(tmp, log)


def run_tool(name: str, pairs: list[str]) -> int:
    """Run one connector tool's own function from `key=value` pairs; 0 done, 1 a ToolError, 2 a refused call."""
    import mcp_bridge  # here, not at the top: only a registry command needs the connector
    allowed = name in ("print_ink_label", "open_order", "take_note", "owa_orders") or name.startswith(("sonos_", "spotify_"))
    if not allowed or name not in mcp_bridge.TOOLS or not all("=" in p for p in pairs):
        print(f"task_size.py cannot run {name!r} with those arguments", file=sys.stderr)
        return 2
    fn, _, properties, _, _ = mcp_bridge.TOOLS[name]
    args = dict(p.split("=", 1) for p in pairs)
    for key, value in args.items():
        if value.lower() in properties.get(key, {}).get("enum", ()):
            args[key] = value.lower()
    try:
        mcp_bridge._typed(name, args)  # integer inputs become ints, as the connector itself does
        result = fn(args)
    except mcp_bridge.ToolError as e:
        print(e, file=sys.stderr)
        return 1
    print(result if isinstance(result, str) else json.dumps(result, indent=1))
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] != "tool":
        print("usage: task_size.py tool <tool name> [key=value ...]", file=sys.stderr)
        return 2
    return run_tool(argv[1], argv[2:])


if __name__ == "__main__":
    sys.exit(main())
