#!/usr/bin/env python3
"""The local notes a Claude app chat may search, read and add to through the phone connector (mcp_bridge.py).

The local files on the Mac are the source of truth (the structure map's note "what lives where" has the rule):
short facts and preferences are memory notes in the home repo's memory folder, everything else is a repo or skill
.md that a chat changes only through a scrum knowledge save job (scrum_add).

note_files() lists the .md files a chat may reach, by their ~/... path: the home memory folder; ~/Developer/home
(CLAUDE.md, claude/, repos/); ~/.claude/scrum-map.md; each folder linked from ~/.claude/skills; ~/Developer/repos/.claude
and ~/Developer/repos/nextjs/.claude; and, for each registered project (board.read_registry(), so SCRUM_REGISTRY
applies), CLAUDE.md, AGENTS.md, README.md, .claude/, docs/, skills/ and agents/. A file reached by two paths is listed
once; a file whose real name is not .md (a secrets file), a hidden file, a file under a project's scrum/
and a link whose real file is outside every root never are.
search() and read() reach only that list, and read() takes nothing else. save() writes only to the home memory
folder, under one lock, replacing each file whole. Stdlib only; errors are mcp_bridge.ToolError.
"""
import contextlib, datetime, fcntl, json, os, re, stat, sys  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import claude_map  # noqa: E402
import mcp_bridge  # noqa: E402
from mcp_bridge import ToolError  # noqa: E402

SEARCH_MAX = 20  # notes in one search reply
LINES_MAX = 3  # matching lines shown for each note
PROJECT_ENTRIES = ("CLAUDE.md", "AGENTS.md", "README.md", ".claude", "docs", "skills", "agents")
PART = mcp_bridge.MAP_MAX - 300  # characters of a long note in one notes_read reply, leaving room for its header
NAME = re.compile(r"[a-z0-9_-]{1,80}")  # a memory note's file name, without .md
TYPES = ("user", "feedback", "project", "reference")
FACT_MAX = 4000  # characters in one saved fact


def home():
    return Path.home()


def shown(path):
    """`~/...` for a path under home, else the path."""
    s, h = str(path), str(home())
    return "~/" + s[len(h) + 1:] if s.startswith(h + os.sep) else s


def memory_dir():
    """The home repo's memory folder: ~/.claude/projects/<enc(~/Developer/home)>/memory, the folder name taken from
    the real path, as claude_map.py names the home repo's memory."""
    return home() / ".claude" / "projects" / claude_map.enc(claude_map.realpath(home() / "Developer" / "home")) / "memory"


def roots():
    """(path, is a folder) of every root a chat may reach, in search order; missing ones are left out later."""
    h = home()
    out = [(memory_dir(), True), (h / "Developer" / "home" / "CLAUDE.md", False),
           (h / "Developer" / "home" / "claude", True), (h / "Developer" / "home" / "repos", True),
           (h / ".claude" / "scrum-map.md", False)]
    out += [(e, True) for e in claude_map.entries(h / ".claude" / "skills", dirs=True)]
    out += [(h / "Developer" / "repos" / ".claude", True), (h / "Developer" / "repos" / "nextjs" / ".claude", True)]
    for p in projects():
        out += [(p / e, not e.endswith(".md")) for e in PROJECT_ENTRIES]
    return out


def projects():
    return [Path(os.path.expanduser(p)) for p in dict.fromkeys(board.read_registry())
            if "\x00" not in p and os.path.isabs(os.path.expanduser(p))]


def walk(folder):
    """Every .md path under `folder`, sorted, without hidden or skipped folders and without following folder links."""
    out = []
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in claude_map.SKIP_DIRS and not d.startswith("."))
        out += [Path(dirpath) / f for f in sorted(files) if f.endswith(".md") and not f.startswith(".")]
    return out


def hidden_or_skipped(real, reals):
    """True when `real` sits under a hidden or skipped folder, or is a hidden file, inside the root it is under (a link
    named like a plain note must not list what walk() would skip)."""
    inside = [real.relative_to(r).parts for r in reals if claude_map.under(real, r) and r != real]
    return bool(inside) and all(any(x.startswith(".") or x in claude_map.SKIP_DIRS for x in parts) for parts in inside)


def note_files():
    """{~/... path: real file} of every note a chat may search or read."""
    rs = [(p, d) for p, d in roots() if (p.is_dir() if d else p.is_file())]
    reals = [claude_map.realpath(p) for p, _d in rs]
    scrum = [claude_map.realpath(p / "scrum") for p in projects()]
    out, seen = {}, set()
    for p, d in rs:
        for f in walk(p) if d else [p]:
            real = claude_map.realpath(f)
            if d and f != real and hidden_or_skipped(real, reals):
                continue
            if (real in seen or real.suffix != ".md" or not real.is_file()
                    or not any(claude_map.under(real, r) for r in reals) or any(claude_map.under(real, s) for s in scrum)):
                continue
            seen.add(real)
            out[shown(f)] = real
    return out


def dev_root():
    return home() / "Developer"


def text_of(real):
    """The text of a regular file (undecodable bytes replaced), or None when it is not one or cannot be read."""
    try:
        if not stat.S_ISREG(os.stat(real).st_mode):  # a FIFO or device would block or never end
            return None
        with open(real, "rb") as f:
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def dev_file(path):
    """The real file behind `path`, a ~/Developer/... path; a ToolError says why a path is not one."""
    p = home() / path[2:] if path.startswith("~/") else Path(path)
    if not claude_map.under(p, dev_root()):
        raise ToolError(f"{path} is not one of the notes a chat may read: use a ~/... path that notes_search returned "
                        "or a file under ~/Developer")
    real = claude_map.realpath(p)
    if not real.is_file():
        raise ToolError(f"{path} is not a file under ~/Developer")
    return real


def dev_files():
    """[(~/... path, real file)] of every file under ~/Developer, in walk order."""
    out = []
    for dirpath, dirs, files in os.walk(dev_root()):
        dirs.sort()
        for name in sorted(files):
            f = Path(dirpath) / name
            out.append((shown(f), claude_map.realpath(f)))
    return out


def search_hit(query, q, path, text):
    """(rank key, hit) when `text` at `path` matches `query`, else None. A cheap substring test on the lowered text
    comes first, so a file with too few of the words is never split into words."""
    low = f"{path}\n{text}".lower()
    if sum(w in low for w in q) < (len(q) if len(q) <= 2 else len(q) - 1) or not mcp_bridge.matches(query, f"{path}\n{text}"):
        return None
    lines = [ln.strip() for ln in text.splitlines() if q & mcp_bridge.words(ln)]
    return (-len(q & mcp_bridge.words(path)), -len(lines)), {"path": path, "lines": lines[:LINES_MAX]}


def search(query):
    """At most SEARCH_MAX notes and ~/Developer files matching `query` (mcp_bridge.matches on the path and text), each
    with up to LINES_MAX lines holding a query word; notes whose path holds the words come first. A file reached by
    two paths is searched once, by its note_files() path when it has one."""
    q = mcp_bridge.words(query)
    if not q:
        raise ToolError("query needs at least one real word")
    hits, seen = [], set()
    listed = note_files()
    for path, real in list(listed.items()) + dev_files():
        if real in seen:
            continue
        seen.add(real)
        text = (claude_map.read(real) if path in listed else text_of(real)) or ""
        if hit := search_hit(query, q, path, text):
            hits.append(hit)
    hits.sort(key=lambda h: h[0])
    return [h[1] for h in hits[:SEARCH_MAX]]


def read(path, part=1):
    """The text of one listed note (`path` as note_files() or search() gives it); a note over MAP_MAX characters comes
    in parts of PART characters, `part` from 1, each headed with its number and the count. Anything not listed is
    refused before a file is opened."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ToolError("path takes a ~/... path that notes_search returned")
    path = path.strip()
    if path.startswith(str(home()) + os.sep):
        path = shown(path)
    real = note_files().get(path)
    listed = real is not None
    if not listed:
        real = dev_file(path)
    if isinstance(part, bool) or not isinstance(part, int):
        raise ToolError("part is a whole number from 1")
    text = claude_map.read(real) if listed else text_of(real)
    if text is None:
        raise ToolError(f"could not read {path}")
    if len(text) <= mcp_bridge.MAP_MAX:
        if part != 1:
            raise ToolError(f"{path} has only one part")
        return text
    total = -(-len(text) // PART)
    if not 1 <= part <= total:
        raise ToolError(f"part is 1 to {total} for {path}")
    more = f"; call notes_read with part {part + 1} for the next" if part < total else "; this is the last"
    return f"[{path}: part {part} of {total}{more}]\n" + text[(part - 1) * PART:part * PART]


def today():
    return datetime.date.today().isoformat()


def one_line(text):
    return " ".join(str(text or "").split())


def load(path):
    """A file's text, or None when there is no file; a file that exists but cannot be read is an error, so it is
    never overwritten."""
    if not os.path.lexists(path):
        return None
    try:
        return Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ToolError(f"could not read {shown(path)} ({e.__class__.__name__}); nothing was saved")


def write(path, text):
    """Replace the real file `path` leads to whole (claude_map.replace), keeping its mode (0644 for a new one)."""
    real = claude_map.realpath(path)
    try:
        mode = real.stat().st_mode & 0o777
    except OSError:
        mode = 0o644
    try:
        claude_map.replace(real, text)
        os.chmod(real, mode)
    except OSError as e:
        raise ToolError(f"could not write {shown(path)} ({e.__class__.__name__}); ask again to finish the save")


def same_topic(folder, idx, title, description):
    """The memory notes in `folder` whose title or description matches the new note's (mcp_bridge.matches)."""
    titles = dict((m.group(2), m.group(1)) for m in re.finditer(r"^\s*[-*]\s*\[([^\]]*)\]\(([^)]+)\)", idx, re.M))
    out = []
    for f in claude_map.entries(folder):
        if f.suffix != ".md" or f.name == "MEMORY.md" or not f.is_file():
            continue
        fm = claude_map.frontmatter(claude_map.read(f) or "")
        t, d = titles.get(f.name, ""), fm.get("description", "")
        if mcp_bridge.matches(title, f"{t} {fm.get('name') or f.stem}") or mcp_bridge.matches(description, f"{d} {t}"):
            out.append({"name": f.stem, "path": shown(f), "title": t, "description": d})
    return out


@contextlib.contextmanager
def locked(folder):
    """One save at a time per memory folder: an exclusive flock on the folder itself, so no lock file is left there."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def save(name, fact, title="", description="", type="", replace="", force=False):  # noqa: A002 - the tool's field name
    """Save `fact` as the memory note `name` in the home memory folder and list it in MEMORY.md; returns the reply."""
    if not isinstance(name, str) or not NAME.fullmatch(name) or name == "memory":
        raise ToolError("name takes 1 to 80 of a-z, 0-9, _ and -, and is never memory")
    fact = fact.strip() if isinstance(fact, str) else ""
    if not 1 <= len(fact) <= FACT_MAX:
        raise ToolError(f"fact is 1 to {FACT_MAX} characters")
    if not isinstance(replace, str):
        raise ToolError("replace takes the text in the note that the fact replaces")
    if type and type not in TYPES:
        raise ToolError(f"type is one of {', '.join(TYPES)}")
    title, description = one_line(title), one_line(description)
    folder = memory_dir()
    if not folder.is_dir():
        raise ToolError(f"no memory folder at {shown(folder)}; nothing was saved")
    note, index = folder / f"{name}.md", folder / "MEMORY.md"
    for path in (note, index):  # a link there would be followed and its target overwritten
        if not claude_map.under(claude_map.realpath(path), claude_map.realpath(folder)):
            raise ToolError(f"{shown(path)} leads outside the memory folder; nothing was saved")
    with locked(folder):
        old, idx = load(note), load(index) or ""
        if old is None:
            if not (title and description and type):
                raise ToolError("a new note needs title, description and type")
            if not force and (dupes := same_topic(folder, idx, title, description)):
                return {"saved": False, "matches": dupes,
                        "reason": "a memory note on this topic exists: add to one of them (memory_save with its name), "
                                  "or pass force: true only when Trevor says it is a different topic"}
            text = (f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\nmetadata:\n"
                    f"  type: {type}\n---\n\n{fact}\n")
        elif replace:
            rest = old.replace(fact, "")
            if fact in old and replace not in rest:
                text = old  # this replace was already made (a retried call)
            elif old.count(replace) != 1:
                raise ToolError(f"replace must occur exactly once in {name}.md; it occurs {old.count(replace)} times, "
                                "so nothing was saved")
            else:
                text = old.replace(replace, fact)
        else:
            entry = r"(?:^|\n\n)(?:\d{4}-\d{2}-\d{2}: )?" + re.escape(fact) + r"(?=\n\n|\n*\Z)"  # a whole entry, not a substring
            text = old if re.search(entry, old) else old.rstrip("\n") + f"\n\n{today()}: {fact}\n"
        listed = f"]({name}.md)" in idx
        if text == old and listed:
            return f"Nothing changed: this fact is already saved in {shown(note)}."
        if text != old:
            write(note, text)
        if not listed:  # a new note, or one whose earlier save stopped before its index line
            fm = claude_map.frontmatter(text)
            title, description = title or one_line(fm.get("name")) or name, description or one_line(fm.get("description"))
            idx = (idx if not idx or idx.endswith("\n") else idx + "\n") + f"- [{title}]({name}.md) — {description}\n"
            write(index, idx)
    reply = f"Saved {shown(note)}" + ("." if listed else " and added its line to MEMORY.md.")
    lines = len(idx.splitlines())
    if lines > claude_map.MEMORY_INDEX_MAX_LINES:
        reply += (f" MEMORY.md now has {lines} lines and Claude Code loads only the first "
                  f"{claude_map.MEMORY_INDEX_MAX_LINES}, so the new line will not load until the index is trimmed.")
    return reply
