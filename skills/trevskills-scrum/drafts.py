"""Message Helper drafts that wait for Trevor's OK (job 3104): a task lane job on the messageManager board stopped at
needs-human with a jobs/<id>/draft*.md file. serve.py texts each one to him; the phone connector reads them out.

    python3 drafts.py check    exit 0 once a draft was texted and none waits untexted, else 75. Reads only."""
import json, os, re, sys  # noqa: E401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board  # noqa: E402  (beside this file)

PROJECT_NAME = "messageManager"
LIMIT = 1500
TOLD_FILE = "draft-told.json"
SHOWN_MAX = 300  # the To and Channel summary lines; the whole file, with its own header lines, follows uncut
APPROVE_LINE = "\n\nTo approve: say yes in the voice chat, or use the dashboard."


def project_root() -> Path | None:
    """The registered messageManager scrum folder, or None. Under unittest with SCRUM_REGISTRY unset it is None, so no
    test reads the real board."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_REGISTRY"):
        return None
    repo = board.projects().get(PROJECT_NAME)
    return repo / "scrum" if repo else None


def read_told(path: Path) -> dict:
    """draft-told.json as a dict; a missing or damaged one is {} (the draft is texted once more)."""
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, UnicodeError) as e:
        print(f"drafts: can't read {path}: {e}", file=sys.stderr, flush=True)
        return {}
    return {k: v for k, v in records.items() if isinstance(v, dict)} if isinstance(records, dict) else {}


def number(job_id: str) -> str:
    return job_id.split("-")[0]


def _header(text: str, name: str) -> str:
    m = re.search(rf"^{name}:[ \t]*([^\r\n]*)", text, re.M | re.I)
    return m[1].strip() if m else ""


def waiting(root: Path) -> list[dict]:
    """Every waiting draft of the messageManager scrum folder `root`, [] for any other project's. A bad board.json
    raises (SystemExit); a draft file that can't be read is logged and left out."""
    root = Path(root)
    if root.resolve().parent.name != PROJECT_NAME:
        return []
    found = []
    for job in board.read_board(root).get("jobs", []):
        if job.get("lane") != "task" or job.get("stage") != "needs-human" or job.get("queued_launch"):
            continue
        job_id = str(job.get("id") or "")
        if not board.ID_RE.match(job_id):
            continue
        for path in sorted((root / "jobs" / job_id).glob("draft*.md")):
            try:
                text = path.read_bytes().decode("utf-8")  # bytes: read_text would rewrite \r\n
            except (OSError, UnicodeError) as e:
                print(f"drafts: can't read {path}: {e}", file=sys.stderr, flush=True)
                continue
            if not text.strip():
                continue
            to = _header(text, "To")
            channel = _header(text, "Channel") or ("email" if "@" in to else
                                                   "text" if sum(c.isdigit() for c in to) >= 10 else "")
            found.append({"job_id": job_id, "file": path.name, "to": to or "not stated",
                          "channel": channel or "not stated", "text": text})
    return found


def _shown(value: str) -> str:
    return value if len(value) <= SHOWN_MAX else value[:SHOWN_MAX] + "..."


def message_parts(item: dict, limit: int = LIMIT) -> list[str]:
    """The texts for one draft, each at most `limit` code points, holding the file's content uncut and in order."""
    title = f"\U0001F916 Draft waiting for your OK (job {number(item['job_id'])}"
    top = f"To: {_shown(item['to'])}\nChannel: {_shown(item['channel'])}\n\n"
    whole = f"{title})\n{top}{item['text']}{APPROVE_LINE}"
    if len(whole) <= limit:
        return [whole]
    room = limit - len(f"{title}, part 999 of 999)\n")
    rest, chunks = item["text"], []
    while True:
        space = room - (0 if chunks else len(top))
        if len(rest) + len(APPROVE_LINE) <= space:
            chunks.append(rest)
            break
        end = min(space, len(rest) - 1)
        cut = max(rest.rfind("\n", end // 2, end), rest.rfind(" ", end // 2, end)) + 1 or end
        chunks.append(rest[:cut])
        rest = rest[cut:]
    k = len(chunks)
    return [f"{title}, part {i} of {k})\n{top if i == 1 else ''}{chunk}{APPROVE_LINE if i == k else ''}"
            for i, chunk in enumerate(chunks, 1)]


def main(argv=None) -> int:
    if (sys.argv[1:] if argv is None else argv) != ["check"]:
        print("usage: drafts.py check", file=sys.stderr)
        return 2
    try:
        root = project_root()
        if root is None:
            print(f"no {PROJECT_NAME} project")
            return 75
        told = [e for p in (root / "jobs").glob(f"*/{TOLD_FILE}") for e in read_told(p).values()
                if isinstance(e.get("told"), str)]
        untold = [d for d in waiting(root)
                  if read_told(root / "jobs" / d["job_id"] / TOLD_FILE).get(d["file"], {}).get("told") != d["text"]]
    except (Exception, SystemExit) as e:
        print(f"drafts: {e}", file=sys.stderr)
        return 75
    print(f"{len(told)} texted, {len(untold)} waiting untexted")
    return 0 if told and not untold else 75


if __name__ == "__main__":
    sys.exit(main())
