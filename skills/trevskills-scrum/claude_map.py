#!/usr/bin/env python3
"""A linked map of the whole Claude structure on this Mac: Markdown notes joined by [[wikilinks]], for Obsidian.

  python3 ~/.claude/skills/trevskills-scrum/claude_map.py [--out DIR]   → write the notes (default CLAUDE_MAP_DIR or
                                                                         ~/Developer/claude-map)

build(home) reads, and never changes, the home repo (~/Developer/home), ~/.claude and ~/.claude-owa, every project in
the scrum registry (board.read_registry(), so SCRUM_REGISTRY applies), their memory folders under ~/.claude/projects,
the print and shop notes and the phone connector, and returns {note name: Markdown}. One real file reached by several
paths (a symlink) is listed once, with the paths that lead to it. Notes hold only names, paths, sizes, counts, links
and a one-line description: no file body is copied, secrets files are never opened, and from settings.json only the
hook event names and hook script paths are read.

write(notes, out) writes one <name>.md per note, rewriting only notes that changed and removing only notes an earlier
run wrote (its manifest) that are gone now; a file it did not write (and .obsidian/) is left alone, and a note whose
name such a file holds is refused. A folder inside a git work tree is refused before anything is written. The phone
connector's scrum_map tool returns one note by name (start at index), built fresh, writing nothing.
"""
import argparse, contextlib, fcntl, json, os, re, sys, tempfile  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import mcp_bridge  # noqa: E402

DUP_MIN_CHARS = 80  # a paragraph or bullet this long, found in two files, is a suggested move
BIG_FILE_CHARS = 20_000  # a CLAUDE.md or rules file longer than this is a suggested move
MEMORY_INDEX_MAX_LINES = 200  # Claude Code loads only this many lines of a MEMORY.md
DESCRIPTION_MAX = 300  # characters of a description kept in a note
MAP_MAX = mcp_bridge.MAP_MAX  # the connector's cap on one reply; a longer note is split into linked numbered parts
SKIP_DIRS = {".git", "node_modules", ".trash", "synced", "worktrees", "__pycache__"}  # never scanned or counted
NEVER_OPEN = re.compile(r"\.env.*|\.credentials\.json|\.claude\.json|mcp-secret|mcp-public-url")  # whole file name
BAD_NAME = re.compile(r'[\\/:#^\[\]|*"<>?\x00-\x1f]+')  # characters a note name (a file name and a link) cannot hold
CLAUDE_DIRS = (".claude", ".claude-owa")
CLAUDE_ENTRIES = ("CLAUDE.md", "settings.json", "settings.local.json", "rules", "skills", "agents", "hooks", "scripts",
                  "commands", "scrum-map.md", "projects", "trevskills-scrum")
AREAS = ("hooks", "scripts", "commands")
HUBS = ("index", "home repo", "claude home", "skills", "agents", "memory", "print and shop", "phone connector",
        "other repos", "suggested moves", "what lives where")
PRINT_WORDS = re.compile(r"\b(?:print\w*|screenprint\w*|inks?|screens?|blanks?|shops?|digitiz\w*)\b", re.I)
END = r"(?=[.,;:!?)]*(?:\s|$))"  # a URL or domain stops before trailing punctuation
CONTACT = re.compile(  # an email, URL, bare domain or phone number in a description becomes [removed]
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|(?:https?|ftp)://\S+?" + END + r"|\bwww\.\S+?" + END +
    r"|\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|ai|app|dev|co|us|me|shop|store|info|biz|xyz)\b(?:/\S*?" + END + ")?"
    r"|(?<![\w+-])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-]?)\d{3}[\s.-]?\d{4}(?![\w-])", re.I)
SCRIPT_PATH = re.compile(r"(?<![\w:/.])(?:~|\$\{?HOME\}?|\$\{?CLAUDE_PROJECT_DIR\}?)?/[\w./@+-]+")
SCRIPT_EXT = (".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".zsh", ".bash", ".pl")
SECTION_ORDER = ("Instructions", "Above the repos", "Rules linked in", "`~/.claude`", "`~/.claude-owa`", "Skills", "Agents",
                 "Memory", "Print and shop", "Hooks", "Scripts", "Commands", "Settings", "Scrum map")
VID = Path("Developer") / "vid-img-editing"
OUT = Path("Developer") / "claude-map"  # under home; CLAUDE_MAP_DIR or --out overrides it
MANIFEST = ".claude-map-manifest.json"  # the note files an earlier run wrote, so only those are ever removed
LOCK = ".claude-map.lock"  # held while a run writes, so two runs on one folder take turns
CONNECTOR = Path(".claude") / "skills" / "trevskills-scrum" / "mcp_bridge.py"


def secret(path):
    """True for a file the map never opens: env files, credentials, and the connector's secret and public URL."""
    return any(NEVER_OPEN.fullmatch(p.name) for p in (Path(path), Path(os.path.realpath(path))))


def read(path):
    """A file's text (undecodable bytes replaced), or None when it is missing, unreadable, a folder or a secrets file."""
    if secret(path):
        return None
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return data.decode("utf-8", errors="replace")


def frontmatter(text):
    """The top-level `key: value` pairs of a leading --- block (folded values joined); {} when there is none."""
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out, key = {}, None
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        m = re.match(r"([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            out[key] = "" if val in (">", "|", ">-", "|-", ">+", "|+") else val.strip("'\"")
        elif key and line[:1].isspace():
            out[key] = (out[key] + " " + line.strip()).strip()
    return {}


def plain(text):
    """Text safe in a note: one line, with no bracket, angle bracket or backtick that could make a link or markup."""
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text.translate(str.maketrans({"[": "(", "]": ")", "<": "‹", ">": "›", "`": "'"}))


def describe(text):
    """A description as one short line, with emails, phone numbers and URLs replaced by [removed]."""
    text = CONTACT.sub("[removed]", plain(text or ""))
    return text if len(text) <= DESCRIPTION_MAX else text[:DESCRIPTION_MAX - 1].rstrip() + "…"


def clean(name):
    """A note name Obsidian can link to and the Mac can store: no `\\ / : # ^ [ ] |`, no leading dot, at most 120 chars."""
    name = re.sub(r"\s+", " ", BAD_NAME.sub("-", str(name))).strip(" .")
    return name[:120].rstrip(" .") or "note"


def fsize(path):
    """A file's size for a note, or "size unknown" when it cannot be read."""
    try:
        return size(os.stat(path).st_size)
    except OSError:
        return "size unknown"


def size(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB" if n < 1 << 20 else f"{n / (1 << 20):.1f} MB"


def count(n, word, plural=None):
    return f"{n} {word if n == 1 else plural or word + 's'}"


def line_count(text):
    return (text or "").count("\n") + (1 if text and not text.endswith("\n") else 0)


def rank(title):
    """Where a section goes in its note: untitled first, then SECTION_ORDER, then the rest as added."""
    if title is None:
        return -1
    return next((i for i, p in enumerate(SECTION_ORDER) if title.startswith(p)), len(SECTION_ORDER))


def under(path, root):
    path, root = Path(path), Path(root)
    return path == root or root in path.parents


def realpath(path):
    return Path(os.path.realpath(path))


def entries(folder, dirs=None):
    """A folder's entries, sorted, without hidden names or skipped folders; [] when it cannot be read."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    out = [Path(folder) / n for n in names if not n.startswith(".") and n not in SKIP_DIRS]
    return out if dirs is None else [p for p in out if p.is_dir() == dirs]


def rule_files(folder, _seen=None):
    """Every .md file under a rules folder at any depth, sorted, without hidden names or skipped folders; [] when it
    cannot be read. A folder reached twice (a link loop) is read once."""
    seen = set() if _seen is None else _seen
    if realpath(folder) in seen:
        return []
    seen.add(realpath(folder))
    out = []
    for p in entries(folder):
        if p.is_dir():
            out += rule_files(p, seen)
        elif p.suffix == ".md":
            out.append(p)
    return out


def subdirs(folder):
    """Sub-folders that are not a nested git checkout or worktree."""
    return [d for d in entries(folder, dirs=True) if not os.path.lexists(d / ".git")]


def files_in(folder):
    """How many files a folder holds, not counting skipped folders."""
    n = 0
    for _root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        n += len(files)
    return n


def blocks(text):
    """(first line number, text with whitespace collapsed) of each paragraph and bullet, leaving out frontmatter, code
    blocks, headings, tables and rules."""
    lines, out, cur, start, fence = (text or "").splitlines(), [], [], 0, False
    first = 0
    if lines and lines[0].strip() == "---":
        first = next((i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)

    def flush():
        if cur:
            out.append((start, re.sub(r"\s+", " ", " ".join(cur)).strip()))
            cur.clear()

    for n, line in enumerate(lines[first:], first + 1):
        s = line.strip()
        if s.startswith(("```", "~~~")):
            flush()
            fence = not fence
            continue
        if fence or not s or s.startswith(("#", "|", "<!--")) or re.fullmatch(r"[-*_]{3,}", s):
            flush()
            continue
        m = re.match(r"(?:[-*+]|\d+[.)])\s+(.*)", s)
        if m:
            flush()
            start, s = n, m.group(1)
        elif not cur:
            start = n
        cur.append(s)
    flush()
    return out


def cut(line, room):
    """`line` in pieces of at most `room` characters, broken after a space and never inside a [[link]]."""
    if len(line) <= room:
        return [line]
    atoms = []
    for part in re.split(r"(\[\[[^\]]*\]\])", line):
        atoms += [part] if part.startswith("[[") else [w for w in re.split(r"(?<= )", part) if w]
    out, cur = [], ""
    for a in atoms:
        while len(a) > room:  # one word longer than a whole piece
            if cur:
                out.append(cur)
                cur = ""
            out.append(a[:room])
            a = a[room:]
        if len(cur) + len(a) > room:
            out.append(cur)
            cur = a
        else:
            cur += a
    return out + ([cur] if cur else [])


def lines_of(ns):
    return f"line {ns[0]}" if len(ns) == 1 else "lines " + ", ".join(map(str, ns))


def enc(path):
    """The folder name Claude Code gives a project under ~/.claude/projects: every other character becomes a dash."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


class Names:
    """Note names, unique ignoring case (the Mac's file system does), none holding a character a link cannot."""

    def __init__(self):
        self.used = set()

    def take(self, *choices):
        choices = [clean(c) for c in choices if c]
        for c in choices:
            if c.casefold() not in self.used:
                self.used.add(c.casefold())
                return c
        n = 2
        while f"{choices[-1]} {n}".casefold() in self.used:
            n += 1
        self.used.add(f"{choices[-1]} {n}".casefold())
        return f"{choices[-1]} {n}"


class Item:
    """One real file or folder, however many paths reach it."""

    def __init__(self, real, kind, name):
        self.real, self.kind, self.name, self.via, self.note, self.desc = real, kind, name, [], None, ""
        self.files, self.print = [], False


class Project:
    def __init__(self, path):
        self.path = Path(path)
        self.real = realpath(self.path)
        self.exists = self.real.is_dir()
        self.note = None


class Builder:
    def __init__(self, home):
        self.given = Path(home).expanduser().absolute()
        self.home = realpath(self.given)
        self.dev = self.home / "Developer"
        self.home_repo, self.repos = realpath(self.dev / "home"), realpath(self.dev / "repos")
        self.claude = [self.home / d for d in CLAUDE_DIRS]
        self.claude_real = [realpath(d) for d in self.claude]
        self.names = Names()
        for hub in HUBS:
            self.names.take(hub)
        self.items, self.broken, self.texts, self.notes = {}, {}, {}, {}
        self.topics = set()  # real paths of the chat topic files the home CLAUDE.md index points to
        paths = [p for p in dict.fromkeys(board.read_registry())
                 if "\x00" not in p and os.path.isabs(os.path.expanduser(p))]
        self.projects = [Project(os.path.expanduser(p)) for p in paths]
        for p in self.projects:
            p.note = self.names.take(p.path.name, f"{p.path.name} ({p.path.parent.name})")

    # ---- reading ----

    def show(self, path):
        s = str(path)
        for root in dict.fromkeys((str(self.home), str(self.given))):
            if s == root:
                return "~"
            if s.startswith(root + os.sep):
                return plain("~/" + s[len(root) + 1:])
        return plain(s)

    def text(self, path):
        path = Path(path)
        if path not in self.texts:
            self.texts[path] = read(path)
        return self.texts[path]

    def reach(self, path, kind):
        """The Item for what `path` leads to (one per real path; `path` is noted as a way in when a link leads there),
        or None when nothing is there. A broken link is recorded once."""
        path = Path(path)
        try:
            if not path.exists():
                if path.is_symlink():
                    try:
                        target = os.readlink(path)
                    except OSError:
                        target = "?"
                    key = realpath(path.parent) / path.name
                    self.broken.setdefault(key, (self.show(key), self.show(target)))
                return None
        except OSError:
            return None
        real = realpath(path)
        item = self.items.get(real)
        if item is None:
            item = self.items[real] = Item(real, kind, path.name)
        way = self.show(path)
        if path != real and way not in item.via:
            item.via.append(way)
        return item

    def project_of(self, real):
        best = None
        for p in self.projects:
            if p.exists and under(real, p.real) and (best is None or len(p.real.parts) > len(best.real.parts)):
                best = p
        return best

    def where(self, real):
        """(note that lists it, label for its name, folder it sits in) for a real path."""
        p = self.project_of(real)
        if p:
            return p.note, p.note, p.real
        if under(real, self.home_repo):
            return "home repo", "home repo", self.home_repo
        if under(real, self.repos):
            return "home repo", "repos folder", self.repos
        for d, label in zip(self.claude_real, ("claude home", "claude-owa")):
            if under(real, d):
                return "claude home", label, d
        return "claude home", Path(real).parent.name, Path(real).parent

    def of_kind(self, *kinds):
        return [i for i in self.items.values() if i.kind in kinds]

    # ---- notes ----

    def note(self, name, *intro):
        n = self.notes.setdefault(name, {"intro": [], "sections": {}})
        n["intro"].extend(intro)
        return n

    def add(self, name, section, *lines):
        self.note(name)["sections"].setdefault(section, []).extend(lines)

    def ways(self, item):
        return ", ".join(f"`{w}`" for w in item.via)

    # ---- scanning ----

    def claude_mds(self, root, depth):
        out = [root / "CLAUDE.md"]
        if depth > 1:
            for d in subdirs(root):
                out += self.claude_mds(d, depth - 1)
        return out

    def scan(self):
        rules = [d / "rules" for d in self.claude] + [self.home_repo / "claude" / "rules", self.home_repo / ".claude" / "rules",
                                                       self.repos / ".claude" / "rules"]
        found = [d / "CLAUDE.md" for d in self.claude] + self.claude_mds(self.home_repo, 3) + [self.repos / "CLAUDE.md"]
        skills = [d / "skills" for d in self.claude] + [self.home_repo / "claude" / "skills"]
        agents = [d / "agents" for d in self.claude] + [self.home_repo / "claude" / "agents"]
        homes = [*self.claude, self.home_repo / "claude", self.home_repo / ".claude"]
        settings = list(homes)
        for p in self.projects:
            if p.exists:
                found += self.claude_mds(p.real, 2) + [p.real / ".claude" / "CLAUDE.md"]
                rules.append(p.real / ".claude" / "rules")
                settings.append(p.real / ".claude")
                tops = [p.real / ".claude", p.real, *subdirs(p.real)]
                skills += [t / "skills" for t in tops]
                agents += [t / "agents" for t in tops]
        found += [f for folder in rules for f in rule_files(folder)]
        for f in found:
            if os.path.lexists(f):
                self.reach(f, "instruction")
        for f in entries(self.home_repo / "claude" / "topics"):
            if f.suffix == ".md" and f.is_file() and (item := self.reach(f, "instruction")):
                self.topics.add(item.real)
        for folder in skills:
            for e in entries(folder):
                if (e / "SKILL.md").is_file() or (e.is_symlink() and not e.exists()):
                    self.reach(e, "skill")
        for folder in agents:
            for e in entries(folder):
                if e.suffix == ".md" and e.name.lower() != "readme.md":
                    self.reach(e, "agent")
        for base in settings:
            for name in ("settings.json", "settings.local.json"):
                self.reach(base / name, "settings")
        for base in homes:
            self.reach(base / "scrum-map.md", "scrum map")
        self.scan_memory()

    def scan_memory(self):
        seen = set()
        for d in self.claude:
            folder = realpath(d / "projects")
            if folder in seen:
                continue
            seen.add(folder)
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                names = []
            for name in names:
                if "--claude-worktrees-" in name or name.startswith("."):
                    continue
                mem = d / "projects" / name / "memory"
                notes = [f for f in entries(mem) if f.suffix == ".md" and f.is_file()]
                if notes:
                    item = self.reach(mem, "memory")
                    item.files, item.enc = notes, name

    # ---- naming ----

    def name_all(self):
        for item in sorted(self.of_kind("instruction"), key=lambda i: str(i.real)):
            _note, label, root = self.where(item.real)
            parts = [p.lstrip(".") for p in item.real.parent.relative_to(root).parts] if under(item.real, root) else []
            item.note = self.names.take(f"{item.real.name} ({' '.join([label, *[p for p in parts if p]])})")
        for item in sorted(self.of_kind("skill"), key=lambda i: str(i.real)):
            fm = frontmatter(self.text(item.real / "SKILL.md"))
            item.desc, item.fm_name = describe(fm.get("description", "")), fm.get("name") or item.name
            item.print = bool(PRINT_WORDS.search(f"{item.name} {item.fm_name} {item.desc}"))
            item.note = self.names.take(f"skill {item.name}", f"skill {item.name} ({self.where(item.real)[1]})")
        for item in self.of_kind("agent"):
            fm = frontmatter(self.text(item.real))
            item.desc, item.fm_name = describe(fm.get("description", "")), fm.get("name") or item.real.stem
        for item in sorted(self.of_kind("memory"), key=lambda i: i.enc):
            item.project = next((p for p in self.projects if item.enc in (enc(p.path), enc(p.real))), None)
            if item.project:
                label = item.project.note
            elif item.enc == enc(self.home_repo):
                label = "home repo"
            elif item.enc in (enc(self.home), enc(self.given)):
                label = "home folder"
            else:
                label = item.enc
                for root in (enc(self.home), enc(self.given)):
                    if label.startswith(root + "-"):
                        label = label[len(root) + 1:]
            item.note = self.names.take(f"memory ({label})")

    # ---- rendering ----

    def render(self):
        kind = "git repo" if os.path.lexists(self.home_repo / ".git") else "folder" if self.home_repo.is_dir() else "missing"
        self.note("home repo", f"- Path: `{self.show(self.home_repo)}` ({kind}). It holds the global Claude files "
                               "`~/.claude` links to. Back to [[index]].")
        self.render_projects()
        self.render_instructions()
        self.render_skills()
        self.render_agents()
        self.render_areas()
        self.render_settings()
        self.render_claude_home()
        self.render_memory()
        self.render_print()
        self.render_connector()
        self.render_other_repos()
        self.render_moves()
        self.render_where()
        self.render_index()

    def render_projects(self):
        for p in self.projects:
            self.note(p.note, "Registered scrum project. Back to [[index]].")
            if not p.exists:
                self.note(p.note, f"- Repo: `{self.show(p.path)}` (missing: no such folder)")
                continue
            kind = "git repo" if os.path.lexists(p.real / ".git") else "folder"
            self.note(p.note, f"- Repo: `{self.show(p.path)}` ({kind})")
            scrum = p.real / "scrum"
            if not scrum.is_dir():
                self.note(p.note, f"- Scrum folder: `{self.show(p.path / 'scrum')}` (missing: no such folder)")
            else:
                jobs = len(entries(scrum / "jobs", dirs=True))
                todo = len(re.findall(r"^\s*- \[ \]", self.text(scrum / "backlog.md") or "", re.M))
                self.note(p.note, f"- Scrum folder: `{self.show(p.path / 'scrum')}`: {count(jobs, 'job')}, "
                                  f"{count(todo, 'open backlog item')}")
            logic = [f for f in entries(p.real / "docs" / "logic") if f.suffix == ".md" and f.is_file()]
            if logic:
                name = self.names.take(f"docs logic ({p.note})")
                self.note(name, f"`{self.show(p.path / 'docs' / 'logic')}`: {count(len(logic), 'note')} for [[{p.note}]]. "
                                "See [[print and shop]].")
                self.add(name, "Notes", *[f"- `{plain(f.name)}` ({fsize(f)})" for f in logic])
                self.add(p.note, "Print and shop", f"- [[{name}]]: {count(len(logic), 'note')}, see [[print and shop]]")
                self.add("print and shop", "docs/logic notes", f"- [[{name}]]: {count(len(logic), 'note')} for [[{p.note}]]")

    def stat_line(self, item):
        try:
            st = item.real.stat()
        except OSError:
            return f"`{self.show(item.real)}`"
        lines = line_count(self.text(item.real)) if item.real.is_file() else None
        extra = f", {count(lines, 'line')}" if lines is not None else ""
        return f"`{self.show(item.real)}` ({size(st.st_size)}{extra})"

    def render_instructions(self):
        for item in sorted(self.of_kind("instruction"), key=lambda i: i.note.casefold()):
            owner, label, _root = self.where(item.real)
            topic = item.real in self.topics
            if topic:
                self.note(item.note, f"Chat topic file, in [[{owner}]]. A chat opens it when the home `CLAUDE.md` "
                                     "index says.")
            else:
                self.note(item.note, f"Instruction file, in [[{owner}]]. Claude Code loads a CLAUDE.md or rules file "
                                     "for sessions in its folder.")
            self.add(item.note, None, f"- Real path: {self.stat_line(item)}")
            if item.via:
                self.add(item.note, None, f"- Reached from: {self.ways(item)}")
                if any(w.startswith(("~/.claude/", "~/.claude-owa/")) for w in item.via):
                    self.add(item.note, None, "- Linked into [[claude home]], so every session loads it")
            section = "Above the repos (`~/Developer/repos`)" if label == "repos folder" else "Instructions"
            if topic:
                self.add("home repo", "Chat topic files", f"- [[{item.note}]]")
            else:
                self.add(owner, section, f"- [[{item.note}]]")
        rules = self.home_repo / "claude" / "rules"
        for f in rule_files(rules):
            item = self.items.get(realpath(f))
            if item and item.note and self.where(item.real)[0] != "home repo":
                self.add("home repo", f"Rules linked in from elsewhere (`{self.show(rules)}`)",
                         f"- [[{item.note}]], from [[{self.where(item.real)[0]}]]")

    def loaded(self, item):
        if any(w.startswith("~/.claude/skills/") for w in [*item.via, self.show(item.real)]):
            return "every session (through `~/.claude/skills`)"
        p = self.project_of(item.real)
        if p and under(item.real, p.real / ".claude" / "skills"):
            return f"sessions in [[{p.note}]] (its `.claude/skills`)"
        return "no session on its own (not linked into `~/.claude/skills` or a project's `.claude/skills`)"

    def render_skills(self):
        skills = sorted(self.of_kind("skill"), key=lambda i: i.note.casefold())
        self.note("skills", "Every skill folder (one holding SKILL.md) in `~/.claude/skills`, the home repo and each "
                            "project. Back to [[index]].")
        home_skills = 0
        for item in skills:
            owner = self.where(item.real)[0]
            tail = f": {item.desc}" if item.desc else ""
            self.add("skills", None, f"- [[{item.note}]]{tail}")
            self.note(item.note, *([item.desc] if item.desc else []))
            skill_md = item.real / "SKILL.md"
            self.add(item.note, None, f"- Folder: `{self.show(item.real)}` (SKILL.md "
                                      f"{fsize(skill_md)}, {count(files_in(item.real), 'file')})")
            if item.via:
                self.add(item.note, None, f"- Reached from: {self.ways(item)}")
            self.add(item.note, None, f"- Loaded in: {self.loaded(item)}", f"- Lives in: [[{owner}]]")
            if item.print:
                self.add(item.note, None, "- Print and shop: [[print and shop]]")
                self.add("print and shop", "Skills", f"- [[{item.note}]]{tail}")
            self.add(item.note, None, "", "Back to [[skills]].")
            if owner != "home repo" and owner != "claude home":
                self.add(owner, "Skills", f"- [[{item.note}]]")
            if any(under(w, "~/Developer/home/claude/skills") for w in [*item.via, self.show(item.real)]):
                home_skills += 1
        self.add("home repo", "Skills", f"- {count(home_skills, 'skill folder')} in "
                                        f"`{self.show(self.home_repo / 'claude' / 'skills')}`, see [[skills]]")

    def render_agents(self):
        self.note("agents", "Agent files in `~/.claude/agents`, the home repo and each project's `agents` or "
                            "`.claude/agents` folder. Back to [[index]].")
        agents = sorted(self.of_kind("agent"), key=lambda i: (i.fm_name.casefold(), str(i.real)))
        home_agents = 0
        for item in agents:
            owner = self.where(item.real)[0]
            tail = f": {item.desc}" if item.desc else ""
            via = f", reached from {self.ways(item)}" if item.via else ""
            self.add("agents", None, f"- **{plain(item.fm_name)}**{tail} {self.stat_line(item)}{via}. In [[{owner}]].")
            if owner != "home repo" and owner != "claude home":
                self.add(owner, "Agents", f"- {plain(item.fm_name)}, see [[agents]]")
            if any(under(w, "~/Developer/home/claude/agents") for w in [*item.via, self.show(item.real)]):
                home_agents += 1
        self.add("home repo", "Agents", f"- {count(home_agents, 'agent file')} in "
                                        f"`{self.show(self.home_repo / 'claude' / 'agents')}`, see [[agents]]")

    def render_areas(self):
        seen = set()
        for area in AREAS:
            for base in [*self.claude, self.home_repo / "claude"]:
                folder = realpath(base / area)
                if folder in seen or not folder.is_dir():
                    continue
                seen.add(folder)
                owner = self.where(folder)[0]
                title = f"{area.capitalize()} (`{self.show(folder)}`)"
                self.add(owner, title)
                for e in entries(folder):
                    item = self.reach(e, area)
                    if item is None:
                        continue
                    if item.real.is_dir():
                        self.add(owner, title, f"- `{plain(e.name)}/` (folder, {count(files_in(item.real), 'file')})")
                    elif e != item.real:
                        self.add(owner, title, f"- `{plain(e.name)}` links to {self.stat_line(item)}, in "
                                               f"[[{self.where(item.real)[0]}]]")
                    else:
                        self.add(owner, title, f"- `{plain(e.name)}` ({fsize(item.real)})")

    def hook_lines(self, item):
        text = self.text(item.real)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            return ["  - could not be read as JSON"]
        hooks = data.get("hooks") if isinstance(data, dict) else None
        out = []
        for event, groups in (hooks.items() if isinstance(hooks, dict) else []):
            if not re.fullmatch(r"[A-Za-z][\w-]{0,40}", str(event)):
                continue
            scripts = []
            for g in groups if isinstance(groups, list) else []:
                hooks_in = g.get("hooks") if isinstance(g, dict) else None
                for h in hooks_in if isinstance(hooks_in, list) else []:
                    cmd = h.get("command") if isinstance(h, dict) else None
                    scripts += self.script_paths(cmd) if isinstance(cmd, str) else []
            shown = ", ".join(f"`{s}`" for s in dict.fromkeys(scripts)) or "no script file"
            out.append(f"  - {event}: {shown}")
        return out or ["  - no hooks"]

    def script_paths(self, cmd):
        out = []
        for tok in SCRIPT_PATH.findall(cmd):
            tok = tok.rstrip(".")
            full = re.sub(r"^(~|\$\{?HOME\}?)(?=/)", str(self.home), tok)
            if tok.lower().endswith(SCRIPT_EXT) or (full.startswith(str(self.home) + "/") and os.path.isfile(full)
                                                     and os.access(full, os.X_OK)):
                out.append(self.show(full) if not full.startswith("$") else plain(full))
        return out

    def render_settings(self):
        for item in sorted(self.of_kind("settings"), key=lambda i: str(i.real)):
            owner = self.where(item.real)[0]
            via = f", reached from {self.ways(item)}" if item.via else ""
            self.add(owner, "Settings (hook events and the scripts they run)", f"- {self.stat_line(item)}{via}",
                     *self.hook_lines(item))
        for item in sorted(self.of_kind("scrum map"), key=lambda i: str(i.real)):
            via = f", reached from {self.ways(item)}" if item.via else ""
            self.add(self.where(item.real)[0], "Scrum map", f"- {self.stat_line(item)}{via}. The phone connector's "
                                                            "`scrum_map` returns it, see [[phone connector]]")

    def entry_line(self, p):
        shown = f"`{self.show(p)}`"
        if not p.exists():
            return f"- {shown}: broken link" if p.is_symlink() else None
        real = realpath(p)
        linked = real != p
        item = self.items.get(real)
        if real.is_file():
            if item and item.note:
                return f"- {shown}: {'links to ' if linked else ''}[[{item.note}]]"
            owner = self.where(real)[0]
            if linked and owner != "claude home":
                return f"- {shown}: links to the copy in [[{owner}]]"
            return f"- {shown}: see Settings below" if item and item.kind == "settings" else f"- {shown}"
        head = f"- {shown}: folder" + (f", links to `{self.show(real)}`" if linked else "")
        if p.name == "skills":
            return f"{head}, {count(sum(1 for e in entries(p) if (e / 'SKILL.md').is_file()), 'skill')}, see [[skills]]"
        if p.name == "agents":
            return f"{head}, see [[agents]]"
        if p.name == "rules":
            notes = [self.items[realpath(f)].note for f in rule_files(p)
                     if realpath(f) in self.items and self.items[realpath(f)].note]
            return f"{head}: " + (", ".join(f"[[{n}]]" for n in notes) or "no rules")
        if p.name == "projects":
            return f"{head}, holds the memory folders, see [[memory]]"
        if p.name == "trevskills-scrum":
            return f"{head}, the scrum registry lists {count(len(self.projects), 'project')} (see [[index]])"
        owner = self.where(real)[0]
        return f"{head}, listed in [[{owner}]]" if owner != "claude home" else head

    def render_claude_home(self):
        self.note("claude home", "`~/.claude` is where Claude Code reads global instructions, settings, skills, agents "
                                 "and hooks; `~/.claude-owa` is a second profile. Back to [[index]].")
        for d in self.claude:
            if not d.is_dir():
                self.add("claude home", f"`{self.show(d)}`", "- missing: no such folder")
                continue
            for name in CLAUDE_ENTRIES:
                if os.path.lexists(d / name):
                    line = self.entry_line(d / name)
                    if line:
                        self.add("claude home", f"`{self.show(d)}`", line)
        for item in self.of_kind("instruction"):
            if self.where(item.real)[0] == "claude home" and self.where(item.real)[1] not in ("claude home", "claude-owa"):
                self.add("claude home", "Instructions elsewhere", f"- [[{item.note}]]")

    def render_memory(self):
        self.note("memory", "Claude Code's memory folders (`~/.claude/projects/<folder>/memory`) that hold at least one "
                            "note. Back to [[index]].")
        for item in sorted(self.of_kind("memory"), key=lambda i: i.note.casefold()):
            notes = [f for f in item.files if f.name != "MEMORY.md"]
            self.add("memory", None, f"- [[{item.note}]]: {count(len(notes), 'note')}")
            whose = f"[[{item.project.note}]]" if item.project else "sessions started in that folder"
            if not item.project and item.note == "memory (home repo)":
                whose = "[[home repo]]"
            self.note(item.note, f"Claude Code memory for {whose}. Back to [[memory]].")
            if item.project:
                self.add(item.project.note, "Memory", f"- [[{item.note}]]: {count(len(notes), 'note')}")
            if item.note == "memory (home repo)":
                self.add("home repo", "Memory", f"- [[{item.note}]]")
            self.add(item.note, None, f"- Folder: `{self.show(item.real)}`")
            if item.via:
                self.add(item.note, None, f"- Reached from: {self.ways(item)}")
            index = item.real / "MEMORY.md"
            if index.is_file():
                lines = (self.text(index) or "").count("\n")
                self.add(item.note, None, f"- `MEMORY.md`: {count(lines, 'line')} (Claude Code loads the first "
                                          f"{MEMORY_INDEX_MAX_LINES} lines)")
            import notes as names  # here, not at the top: notes.py imports this file
            for f in notes:
                # job 3162: a note the name filter leaves out (its own name or its real file's) is never opened here
                named_out = names.blocked(f.name) or names.blocked(realpath(f).name)
                desc = "" if named_out else describe(frontmatter(self.text(f)).get("description", ""))
                gap = " (not listed in MEMORY.md)" if f.name in self.unlisted(item) else ""
                self.add(item.note, "Notes", f"- `{plain(f.name)}` ({fsize(f)}){gap}"
                                             + (f": {desc}" if desc else ""))

    def render_print(self):
        self.note("print and shop", "Skills about printing, ink, screens, blanks, the shop or digitizing, each project's "
                                    "`docs/logic` notes, and the notes in `~/Developer/vid-img-editing`. Back to [[index]].")
        vid = self.home / VID
        found = [f for f in entries(vid) if f.suffix == ".md"] + [f for f in entries(vid / "notes") if f.suffix == ".md"]
        found += [f for d in subdirs(vid) for f in entries(d / "notes") if f.suffix == ".md"]
        p = self.project_of(realpath(vid)) if vid.is_dir() else None
        title = f"vid-img-editing notes (`{self.show(vid)}`" + (f", [[{p.note}]])" if p else ")")
        for f in sorted(found, key=lambda f: str(f.relative_to(vid))):
            self.add("print and shop", title, f"- `{plain(f.relative_to(vid))}` ({fsize(f)})")
        if p:
            self.add(p.note, "Print and shop", "- Its notes are listed in [[print and shop]]")
        for item in self.of_kind("skill"):
            owner = self.where(item.real)[0]
            if item.print and owner not in ("home repo", "claude home"):
                self.add(owner, "Print and shop", f"- [[{item.note}]], see [[print and shop]]")
                self.add("print and shop", "Projects", f"- [[{owner}]]")

    def render_connector(self):
        name = "phone connector"
        self.note(name, "The scrum MCP connector (`mcp_bridge.py`) lets a Claude chat on the phone or the web read the "
                        "board and this map. Back to [[index]].")
        item = self.reach(self.home / CONNECTOR, "connector")
        if item:
            via = f", reached from {self.ways(item)}" if item.via else ""
            self.add(name, None, f"- Script: {self.stat_line(item)}{via}, in [[{self.where(item.real)[0]}]]")
        else:
            self.add(name, None, f"- Script: not found at `{self.show(self.home / CONNECTOR)}`")
        agent = self.home / "Library" / "LaunchAgents" / f"{mcp_bridge.LABEL}.plist"
        state = "present" if os.path.lexists(agent) else "missing"
        self.add(name, None, f"- LaunchAgent: `{self.show(agent)}` ({state})")
        for f in ("mcp-secret", "mcp-public-url"):
            p = self.home / ".claude" / "trevskills-scrum" / f
            self.add(name, None, f"- `{self.show(p)}`: {'present' if os.path.lexists(p) else 'missing'} (never opened)")
        self.add(name, None, f"- Tools: {', '.join(mcp_bridge.TOOLS)}",
                 "- `scrum_map` with no note returns the scrum map (see [[home repo]]); with `note` set to a note name "
                 "it returns that note of this map, built fresh from the files. Start at [[index]].",
                 "- `notes_search`, `notes_read` and `notes_list` reach the local notes (see [[what lives where]]) and, "
                 "read-only, any text file under `~/Developer`: secrets, keys, logins, dumps, exports, `.git`, build "
                 "and package folders, binaries and files over 512 KB are never shown, and secret values come back "
                 "as `[redacted]`.")

    def render_other_repos(self):
        self.note("other repos", "Folders the home CLAUDE.md repo map names that are not registered scrum projects. "
                                 "Back to [[index]].")
        text = self.text(self.home_repo / "CLAUDE.md") or ""
        m = re.search(r"^##\s+Repo map\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
        seen = set()
        for tok in re.findall(r"~/[^\s,;:()`'\"\[\]]+", m.group(1) if m else ""):
            p = self.home / tok[2:].rstrip(".")
            real = realpath(p)
            if (real in seen or not real.is_dir() or self.project_of(real) or under(real, self.home_repo)
                    or real in (self.home, realpath(self.dev), self.repos)):
                continue
            seen.add(real)
            kind = "git repo" if os.path.lexists(real / ".git") else "folder"
            self.add("other repos", None, f"- `{plain(p.name)}`: `{self.show(p)}` ({kind})")
        if not seen:
            self.add("other repos", None, "- none")

    def unlisted(self, item):
        """Names of the memory notes in a memory folder that its MEMORY.md does not mention."""
        index = self.text(item.real / "MEMORY.md") or ""
        return [f.name for f in item.files if f.name != "MEMORY.md"
                and not re.search(r"(?<![\w.-])" + re.escape(f.name) + r"(?![\w-])", index)]

    def sources(self):
        """(real path, note that names it, scope, is global) of every instruction, SKILL.md and memory file, each real
        file once however many paths (a linked SKILL.md or memory note) reach it."""
        out, seen = [], set()

        def add(path, note, scope, glob):
            real = realpath(path)
            if real not in seen:
                seen.add(real)
                out.append((real, note, scope, glob))
        for item in self.of_kind("instruction"):
            glob = any(w.startswith(("~/.claude/", "~/.claude-owa/")) for w in [*item.via, self.show(item.real)])
            add(item.real, item.note, self.where(item.real)[1], glob)
        for item in self.of_kind("skill"):
            add(item.real / "SKILL.md", item.note, self.where(item.real)[1], False)
        for item in self.of_kind("memory"):
            for f in item.files:
                add(item.real / f.name, item.note, item.project.note if item.project else item.note, False)
        return out

    def repeated(self):
        """Suggested moves for each set of files sharing paragraphs or bullets of DUP_MIN_CHARS or more."""
        seen = {}
        for real, note, scope, glob in self.sources():
            for n, text in blocks(self.text(real)):
                if len(text) >= DUP_MIN_CHARS:
                    seen.setdefault(text, {}).setdefault((real, note, scope, glob), []).append(n)
        groups = {}
        for where in seen.values():
            if len(where) > 1:
                for src, ns in where.items():
                    groups.setdefault(frozenset(where), {}).setdefault(src, []).extend(ns)
        out = []
        for key, where in groups.items():
            srcs = sorted(where, key=lambda s: self.show(s[0]))
            names = " and ".join(f"`{self.show(r)}` {lines_of(sorted(set(where[(r, nt, sc, g)])))} ([[{nt}]])"
                                 for r, nt, sc, g in srcs)
            cross = len({sc for _r, _n, sc, _g in srcs}) > 1
            globs = [r for r, _n, _s, g in srcs if g]
            mems = [r for r, _n, _s, _g in srcs if r.parent.name == "memory"]
            if globs:
                move = f"keep it only in `{self.show(globs[0])}`, which every session loads, and delete the other copies"
            elif cross:
                move = ("put it once in a shared file (the global CLAUDE.md or a `~/.claude/rules` file) and delete "
                        "the project copies")
            elif mems and len(mems) < len(srcs):
                keep = next(r for r, _n, _s, _g in srcs if r not in mems)
                move = f"keep it in `{self.show(keep)}` and drop it from the memory notes"
            else:
                move = f"keep it in `{self.show(srcs[0][0])}` and delete the other copies"
            blocks_n = max(len(ns) for ns in where.values())
            out.append((not cross, -blocks_n, names, f"- **Repeated text** ({count(blocks_n, 'paragraph')}) in {names}. "
                                                    f"Move: {move}."))
        return [line for *_k, line in sorted(out)]

    def twice(self):
        """Suggested moves for each skill or agent name that two different real files define."""
        out = []
        for kind, label in (("skill", "Skill"), ("agent", "Agent")):
            by = {}
            for item in self.of_kind(kind):
                by.setdefault(item.fm_name.casefold(), []).append(item)
            for name, items in sorted(by.items()):
                files = {}  # real file → the first item it defines, so a linked SKILL.md is one file, not two
                for i in sorted(items, key=lambda i: str(i.real)):
                    files.setdefault(realpath(i.real / "SKILL.md" if kind == "skill" else i.real), i)
                if len(files) > 1:
                    shown = " and ".join(f"`{self.show(f)}`" + (f" ([[{i.note}]])" if i.note else "")
                                         for f, i in files.items())
                    out.append(f"- **{label} name `{plain(items[0].fm_name)}`** is defined by {shown}. Move: keep one, "
                               "and delete or rename the other.")
        return out

    def oversized(self):
        out = []
        for item in sorted(self.of_kind("instruction"), key=lambda i: str(i.real)):
            n = len(self.text(item.real) or "")
            if n > BIG_FILE_CHARS:
                out.append(f"- **Long file** `{self.show(item.real)}` ([[{item.note}]]) is {n:,} characters, over "
                           f"{BIG_FILE_CHARS:,}. Move: move the sections only some sessions need into rules files or skills.")
        for item in sorted(self.of_kind("memory"), key=lambda i: i.note.casefold()):
            n = line_count(self.text(item.real / "MEMORY.md"))
            if n > MEMORY_INDEX_MAX_LINES:
                out.append(f"- **Long index** `{self.show(item.real / 'MEMORY.md')}` ([[{item.note}]]) has {n:,} lines; "
                           f"Claude Code loads only the first {MEMORY_INDEX_MAX_LINES}. Move: shorten its entries or fold "
                           "older ones into topic notes.")
        return out

    def gaps(self):
        out = []
        for item in sorted(self.of_kind("memory"), key=lambda i: i.note.casefold()):
            names = self.unlisted(item)
            if names:
                shown = ", ".join(f"`{plain(n)}`" for n in names)
                out.append(f"- **{count(len(names), 'memory note')} not in MEMORY.md** in [[{item.note}]]: {shown}. "
                           "Move: add a line for each to its MEMORY.md, or delete the ones no longer needed.")
        return out

    def render_moves(self):
        name = "suggested moves"
        self.note(name, "Suggestions only: nothing here has been moved, and no file text is quoted. Back to [[index]].")
        found = False
        for title, lines in (("Repeated text", self.repeated()), ("Names defined twice", self.twice()),
                             ("Oversized files", self.oversized()), ("Notes missing from MEMORY.md", self.gaps())):
            if lines:
                found = True
                self.add(name, title, *lines)
        if not found:
            self.add(name, None, "Nothing to flag: no repeated text, no name defined twice, no oversized file and no "
                                 "memory note missing from its MEMORY.md.")

    def render_where(self):
        name = "what lives where"
        self.note(name, "Where a fact, preference, rule or piece of knowledge is kept, so a Claude app chat, Claude Code "
                        "and the scrum all read one copy. The local files on the Mac are the source of truth. Back to "
                        "[[index]].")
        self.add(name, "Trevor's setup",
                 "- Short facts and preferences go to a memory note in the home repo's memory folder "
                 f"(`~/.claude/projects/{enc(self.home_repo)}/memory`, see [[memory]]); from an app chat, the "
                 "connector's `memory_save` writes it.",
                 "- Things he teaches in a chat go one by one to the connector's `take_note`, in his words: "
                 "`scrum-note-taker` files them together, each fact in its one file.",
                 "- Shop, pricing, business and code knowledge goes to the matching repo or skill `.md` (see "
                 "[[print and shop]] and [[skills]]): a chat queues it with `scrum_add` as `Lane: simple — knowledge "
                 "save`, and it is never hand edited in a scrum repo.",
                 "- Rules go in CLAUDE.md, a rules file or a skill (see [[home repo]]). A chat rule goes in its "
                 "`claude/topics/` file.",
                 "- Secrets are never saved in any note or in chat memory: no password, key or token.",
                 "- claude.ai memory holds only what a chat needs to find things, as pointers to these places (the "
                 "phone connector, `notes_search`, this note), never the facts themselves.",
                 "- On a conflict the local file wins: fix the pointer, never the file from chat memory.",
                 "- An app chat finds and reads these files with `notes_search` and `notes_read`, and lists a "
                 "`~/Developer` folder with `notes_list`, see [[phone connector]].")
        self.add(name, "botwork (Trevor's friends and family)",
                 "- The same split. A friend's memory is `~/ClaudeProjects/knowledge.md` and each project's "
                 "`knowledge.md`; rules are in their CLAUDE.md and skills; secrets are never saved in a note.",
                 "- Trevor's updates ship through the botwork template and `deploy.sh`, without overwriting their "
                 "`knowledge.md`, `backlog.md` or `jobs/`.",
                 "- Local: more powerful and portable, but needs a computer awake and Trevor's support.",
                 "- App only: no setup, but limited memory, no structure from Trevor, no autonomy.",
                 "- The botwork connector is not built yet, so a friend's app chat cannot read or save these files.")

    def render_index(self):
        self.note("index", "Where everything in Trevor's Claude setup lives, built from this Mac's files by "
                           "`claude_map.py`. Each note names files and links; none copies a file.")
        hubs = [("home repo", f"`{self.show(self.home_repo)}`, the global instructions, rules, skills, hooks, scripts, "
                              "agents, commands and settings"),
                ("claude home", "`~/.claude` and `~/.claude-owa`, and what each entry links to"),
                ("skills", count(len(self.of_kind("skill")), "skill")),
                ("agents", count(len(self.of_kind("agent")), "agent")),
                ("memory", count(len(self.of_kind("memory")), "memory folder")),
                ("print and shop", "print, ink, screen, blank, shop and digitizing notes"),
                ("phone connector", "the MCP connector that serves this map to a chat"),
                ("other repos", "repo-map folders that are not scrum projects"),
                ("suggested moves", "repeated text, names defined twice, oversized files and memory gaps"),
                ("what lives where", "which facts, preferences, rules and knowledge go where, here and on botwork")]
        self.add("index", "Areas", *[f"- [[{n}]]: {d}" for n, d in hubs])
        for p in self.projects:
            missing = "" if p.exists else " (missing)"
            self.add("index", "Projects", f"- [[{p.note}]]: `{self.show(p.path)}`{missing}")
        if self.broken:
            self.add("index", "Broken links", *[f"- `{a}` → `{b}`" for a, b in self.broken.values()])

    def markdown(self):
        out = {}
        for name, n in self.notes.items():
            parts = [f"# {name}", ""]
            parts += n["intro"]
            for title, lines in sorted(n["sections"].items(), key=lambda kv: rank(kv[0])):
                parts += ["", f"## {title}", ""] if title else [""]
                parts += lines
            out.update(self.split(name, "\n".join(parts).rstrip() + "\n"))
        return out

    def split(self, name, text):
        """{name: text} when the note fits in MAP_MAX characters, else its numbered parts (`<name> part 2`, ...), each
        within MAP_MAX, joined by Continued in / Part N of links, so the connector never has to cut one."""
        if len(text) <= MAP_MAX:
            return {name: text}
        room = max(MAP_MAX - 3 * len(name) - 120, 200)  # what a part's own title and links leave for its lines
        pieces, cur = [], ""
        for line in text.rstrip("\n").split("\n"):
            for chunk in cut(line, room):
                if cur and len(cur) + 1 + len(chunk) > room:
                    pieces.append(cur)
                    cur = chunk
                else:
                    cur = f"{cur}\n{chunk}" if cur else chunk
        pieces.append(cur)
        names = [name] + [self.names.take(f"{name} part {i}") for i in range(2, len(pieces) + 1)]
        out = {}
        for i, (part, piece) in enumerate(zip(names, pieces)):
            head = f"# {part}\n\nPart {i + 1} of [[{name}]].\n\n" if i else ""
            tail = f"\n\nContinued in [[{names[i + 1]}]].\n" if i + 1 < len(names) else "\n"
            out[part] = head + piece.strip("\n") + tail
        return out


def build(home=None):
    """{note name: Markdown} for the whole Claude structure under `home` (default: this user's home)."""
    b = Builder(home or Path.home())
    b.scan()
    b.name_all()
    b.render()
    return b.markdown()


def git_tree(path):
    """The nearest folder at or above `path` that holds .git (a work tree or a worktree), or None. Links are resolved
    first (a missing tail too), so a link into a repo's folder is seen as inside that repo."""
    p = realpath(Path(path).expanduser())
    return next((d for d in (p, *p.parents) if os.path.lexists(d / ".git")), None)


def replace(path, text):
    """Write `text` to a temp file beside `path`, then rename it over `path` in one step."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def write(notes, out_dir):
    """Write one <name>.md per note into out_dir and return the names refused because a file the map did not write
    already holds that name. Raises SystemExit, writing nothing, when out_dir is inside a git work tree."""
    out = Path(out_dir).expanduser()
    repo = git_tree(out)
    if repo:
        raise SystemExit(f"claude_map: refusing to write into {out}: it is inside the git work tree {repo}. "
                         "Pick a folder outside git with --out or CLAUDE_MAP_DIR.")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / LOCK, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return write_locked(notes, out)


def write_locked(notes, out):
    """write()'s body, run while this process holds the output folder's lock."""
    try:
        ours = json.loads((out / MANIFEST).read_text())
    except (OSError, ValueError):
        ours = []
    ours = [n for n in ours if isinstance(n, str) and n == Path(n).name and n.endswith(".md")
            and not n.startswith(".")] if isinstance(ours, list) else []
    mine = {n.casefold() for n in ours}
    todo, refused = [], []
    for name, text in notes.items():
        f = out / f"{name}.md"
        if f.is_dir() or f.is_symlink() or (os.path.lexists(f) and f.name.casefold() not in mine):
            refused.append(name)
        else:
            todo.append((f, text))
    written = [f.name for f, _text in todo]
    keep = {n.casefold() for n in written}
    # Listed before any note is written, so a run that stops part-way still owns what it wrote.
    replace(out / MANIFEST, json.dumps(sorted(written + [n for n in ours if n.casefold() not in keep]), indent=1) + "\n")
    for f, text in todo:
        try:
            same = f.read_text() == text
        except (OSError, UnicodeDecodeError):
            same = False
        if not same:
            replace(f, text)
    for n in ours:
        stale = out / n
        if n.casefold() not in keep and stale.is_file() and not stale.is_symlink():
            stale.unlink()
    replace(out / MANIFEST, json.dumps(sorted(written), indent=1) + "\n")
    return refused


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write the linked map of the Claude structure as Markdown notes.")
    ap.add_argument("--out", help="output folder (default: CLAUDE_MAP_DIR, else ~/Developer/claude-map)")
    args = ap.parse_args(argv)
    out = Path(args.out or os.environ.get("CLAUDE_MAP_DIR") or Path.home() / OUT).expanduser()
    notes = build()
    refused = write(notes, out)
    for name in refused:
        print(f"claude_map: refused {name}.md: a file of that name is already in {out} and this script did not "
              "write it. Rename or move it, then run again.", file=sys.stderr)
    print(f"claude_map: wrote {len(notes) - len(refused)} notes to {out}")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
