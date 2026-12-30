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
The ~/Developer tier adds, read-only, any other text file under ~/Developer, by its ~/... path: search() finds it
(the walk prunes skipped, blocked and scrum/ folders and the billmeez-deploy* copies), read() returns it and list_dir()
lists a folder. search() puts the memory notes and the screenprint skill's notes first, then .md files. In the running
connector it asks an index kept in memory (notes_index.py); anywhere else it walks and reads the files.
Never listed, searched or read there: a BLOCK name (secrets, keys, logins, dumps, exports, .git) or a DEV_SKIP folder anywhere in the path, by the name used or the real target, in any case and case-folded as APFS opens names
(paßwords.txt is passwords.txt); a path with a .. part; a link whose real target is outside the real ~/Developer and
not a note on the list; a media file, a file with a NUL in its first PEEK bytes and a file over SIZE_MAX bytes
(checked before it is opened). Secret values in what comes back are redacted.
A note on the list keeps its own rules and comes back as it is. save() and handoff() (the left off note a new voice
chat opens with, made empty when it is missing) write only to the home memory folder, under one lock, replacing each
file whole. Nothing here writes, moves or runs anything under ~/Developer. Stdlib only;
errors are mcp_bridge.ToolError.
"""
import contextlib, datetime, fcntl, functools, json, os, re, stat, sys  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import claude_map  # noqa: E402
import mcp_bridge  # noqa: E402
from mcp_bridge import ToolError  # noqa: E402

INDEX = None  # the connector's notes_index.Index (notes_index.start sets it); None: search() reads the files itself
SHOP_SKILL = "trevskills-screenprint"  # the skill whose notes rank first in a search, with the memory notes
DEPLOY_COPY = "billmeez-deploy"  # folders named like this are deploy copies of a repo: readable by path, never searched
SEARCH_MAX = 20  # notes in one search reply
LINES_MAX = 3  # matching lines shown for each note
LINE_MAX = 500  # characters of one shown line in a search reply
PROJECT_ENTRIES = ("CLAUDE.md", "AGENTS.md", "README.md", ".claude", "docs", "skills", "agents")
PART = mcp_bridge.MAP_MAX - 300  # characters of a long note in one notes_read reply, leaving room for its header
NAME = re.compile(r"[a-z0-9_-]{1,80}")  # a memory note's file name, without .md
TYPES = ("user", "feedback", "project", "reference")
FACT_MAX = 4000  # characters in one saved fact
LIST_PART = 500  # entries of a big folder in one notes_list reply
SIZE_MAX = 512 * 1024  # bytes in the biggest ~/Developer file a chat may search or read
PEEK = 8192  # bytes read to tell a binary file: a NUL in them makes it one
# Extensions of images, media, fonts and PDFs: binary, so never listed, searched or read.
MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".ico", ".icns", ".bmp", ".tif", ".tiff", ".psd",
         ".mp3", ".mp4", ".mov", ".m4a", ".m4v", ".wav", ".aac", ".flac", ".ogg", ".webm", ".avi", ".mkv",
         ".ttf", ".otf", ".woff", ".woff2", ".eot", ".pdf"}
# A KEY=value or key: value pair whose key names a secret: the value (inside its quotes, if any) becomes [redacted].
# A key is a whole word holding one of the words, looked for from the word's start only, so each word of a long text
# is scanned once whatever its length. A quoted value runs to its own closing quote, skipping a backslash-escaped
# character (a line break too): a triple-quoted one across lines to its closing three, or to the text's end when they
# never come; any other to the line's end when it is never closed.
SECRET_PAIR = re.compile(r"""((?<![\w.-])["']?(?=[\w.-]*?(?:key|token|secret|passw(?:or)?d|credential|auth|[_.-](?:pass|pwd)\b))[\w.-]+"""
                         r"""["']?[ \t]*[:=][ \t]*)(?:(["'])(?:\2\2(?:\\[\s\S]|[\s\S])*?(?:\2\2\2|\Z)"""
                         r"""|(?:\\[\s\S]|(?!\2)[^\\\n])*\2?)|(?!=)[^\s"',;][^\n"',;]*)""", re.I)
# Secrets known by their shape, each replaced whole by [redacted], one kind a line.
SECRET_SHAPES = (
    r"-----BEGIN [A-Z0-9 ]*-----[\s\S]*?(?:-----END [A-Z0-9 ]*-----|\Z)",  # PEM blocks, to the end when unclosed
    r"\bsk-[A-Za-z0-9_-]{16,}",  # OpenAI and Anthropic keys
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",  # GitHub tokens
    r"\bxox[a-z]-[A-Za-z0-9-]{10,}",  # Slack tokens
    r"\bAKIA[0-9A-Z]{16}\b",  # AWS access keys
    r"\beyJ[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_-]+)*",  # JWTs
    r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}",  # Stripe keys
    r"\bAIza[0-9A-Za-z_-]{35}",  # Google API keys
    r"\bshp(?:at|ss)_[A-Za-z0-9]{20,}",  # Shopify tokens
    r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",  # SendGrid keys
)
# A password in a URL: scheme://user:PASSWORD@host keeps scheme, user and host.
URL_PASSWORD = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]*://[^\s:/@]*:)[^\s@/]+(?=@)")
SHAPES = re.compile("|".join(f"(?:{s})" for s in SECRET_SHAPES))
# Folders under ~/Developer never listed, searched or read: packages, build output, caches and worktrees
# (claude_map.SKIP_DIRS brings node_modules, __pycache__, .git, .trash, synced and worktrees).
DEV_SKIP = {".next", "dist", "build", "out", ".venv", "venv"} | claude_map.SKIP_DIRS
# File and folder names under ~/Developer never listed, searched or read, one kind a line (matched whole, any case).
BLOCK = (
    claude_map.NEVER_OPEN.pattern,  # .env*, .credentials.json, .claude.json, mcp-secret, mcp-public-url
    r".*\.(?:pem|key|p12|pfx|crt|cer|der|p8|jks|keystore)",  # keys and certificates
    r"id_(?:rsa|ed25519|ecdsa|dsa).*",  # ssh keys
    r".*(?:token|secret|credential|login|password|auth\.json|\.netrc|\.npmrc|\.pypirc).*",  # names holding a secret
    r"\.git",  # a repo's history and config
    r".*\.(?:sql|dump|bak|backup|sqlite|sqlite3|db|gz|zip|tar|tgz)",  # dumps, databases and backups
    r".*\.enc",  # encrypted logins (contract-code's logins/*.enc)
    r"recoverCodes",  # account recovery codes
    r".*\.(?:csv|xlsx|xls)|exports?|customers",  # customer exports
    r"\.auth(?:-\d+)?",  # Playwright's saved browser logins
)
NEVER = re.compile("|".join(f"(?:{b})" for b in BLOCK), re.I)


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


def below(path, folder):
    """claude_map.under() for two whole paths, without building a Path for each folder on the way."""
    return path == folder or str(path).startswith(str(folder).rstrip(os.sep) + os.sep)


def hidden_or_skipped(real, reals):
    """True when `real` sits under a hidden or skipped folder, or is a hidden file, inside the root it is under (a link
    named like a plain note must not list what walk() would skip)."""
    inside = [real.relative_to(r).parts for r in reals if below(real, r) and r != real]
    return bool(inside) and all(any(x.startswith(".") or x in claude_map.SKIP_DIRS for x in parts) for parts in inside)


def note_files(only=None):
    """{~/... path: real file} of every note a chat may search or read; `only` keeps those listed from these roots."""
    rs = [(p, d) for p, d in roots() if (p.is_dir() if d else p.is_file())]
    reals = [claude_map.realpath(p) for p, _d in rs]
    scrum = [claude_map.realpath(p / "scrum") for p in projects()]
    out, seen = {}, set()
    for p, d in rs:
        if only is not None and p not in only:
            continue
        for f in walk(p) if d else [p]:
            real = claude_map.realpath(f)
            if d and f != real and hidden_or_skipped(real, reals):
                continue
            if (real in seen or real.suffix != ".md" or not real.is_file()
                    or not any(below(real, r) for r in reals) or any(below(real, s) for s in scrum)):
                continue
            seen.add(real)
            out[shown(f)] = real
    return out


def dev_root():
    return home() / "Developer"


def head(real, size):
    """Up to `size` bytes from the start of a regular file, or None when it is not one or cannot be read."""
    try:
        if not stat.S_ISREG(os.stat(real).st_mode):  # a FIFO or device would block or never end
            return None
        with open(real, "rb") as f:
            return f.read(size)
    except OSError:
        return None


def binary(data):
    return b"\x00" in data[:PEEK]


def text_of(real):
    """The text of a regular text file of at most SIZE_MAX bytes (undecodable bytes replaced), or None when it is not
    one or cannot be read."""
    data = head(real, SIZE_MAX + 1)  # one byte over shows a file that grew past the cap
    if data is None or len(data) > SIZE_MAX or binary(data):
        return None
    return data.decode("utf-8", errors="replace")


def redact(text):
    """`text` with each secret-shaped token, PEM block and secret key's value replaced by [redacted]."""
    text = SHAPES.sub("[redacted]", text)
    text = URL_PASSWORD.sub(lambda m: m[1] + "[redacted]", text)
    return SECRET_PAIR.sub(lambda m: m[1] + (f"{m[2]}[redacted]{m[2]}" if m[2] else "[redacted]"), text)


def blocked(name):
    """True for a file or folder name under ~/Developer a chat never gets: a secret, key, login, dump or export. The
    name is matched as typed and case-folded, since APFS opens a name by its case folding (paßwords.txt opens
    passwords.txt)."""
    return bool(NEVER.fullmatch(name) or NEVER.fullmatch(name.casefold()))


def refusal(parts, folder):
    """Why a path under ~/Developer (its parts below it, `folder` when the last one is a folder) is never listed,
    searched or read; "" when it may be. Names are compared case-folded, as blocked() matches them."""
    for i, part in enumerate(parts):
        if blocked(part):
            return f"{part} is a secret, key, login, dump or export, never shown"
        if (folder or i < len(parts) - 1) and part.casefold() in DEV_SKIP:
            return f"{part} holds packages, build output, caches or worktrees, never shown"
    if parts and not folder and Path(parts[-1]).suffix.casefold() in MEDIA:
        return "is an image, media, font or PDF file, never shown"
    return ""


def dev_check(p, folder, listed=frozenset):
    """(real path, "") for `p`, a path under ~/Developer a chat may read (a file) or list (`folder`), else (None, why).
    A path with a .. part is refused; links are followed, and the real target must be under the real ~/Developer, or
    be a note on the list (`listed()` gives their real files), and pass the same rules by its own name."""
    root = dev_root()
    if ".." in p.parts:
        return None, "has a .. part: use the plain ~/Developer/... path"
    if not claude_map.under(p, root):
        return None, "is not under ~/Developer or one of the notes: use a ~/... path notes_search or notes_list returned"
    if why := refusal(p.relative_to(root).parts, folder):
        return None, why
    real, real_root = claude_map.realpath(p), claude_map.realpath(root)
    if claude_map.under(real, real_root):
        why = refusal(real.relative_to(real_root).parts, folder)
    elif real in listed():
        why = refusal((real.name,), folder)
    else:
        return None, "leads outside ~/Developer"
    if why:
        return None, "is a link to a file or folder never shown"
    if folder:
        return (real, "") if real.is_dir() else (None, "is not a folder under ~/Developer")
    try:
        st = os.stat(real)
    except OSError:
        return None, "is not a file under ~/Developer"
    if not stat.S_ISREG(st.st_mode):
        return None, "is not a file under ~/Developer"
    if st.st_size > SIZE_MAX:  # checked before the file is opened
        return None, "is over 512 KB, never shown"
    return real, ""


def dev_path(path, folder=False, listed=frozenset):
    """(~/... path, real path) of a ~/Developer path a chat may read (a file) or list (`folder`); a ToolError says why
    another path is refused, before any file is opened. `listed` is as dev_check takes it."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ToolError("path takes a ~/Developer/... path")
    s = path.strip()
    p = home() / s[2:] if s.startswith("~/") else Path(s)
    real, why = dev_check(p, folder, listed)
    if real is None:
        raise ToolError(f"{s}: {why}")
    return shown(p), real


@functools.lru_cache(maxsize=65536)
def kept_name(name, folder):
    """True for the name of a file or `folder` under ~/Developer that search() may enter or show (refusal() by name)."""
    if folder:
        return not refusal((name,), True) and name.casefold() != "scrum" and not deploy_copy(name)
    return not refusal((name,), False)


def deploy_copy(folder):
    return folder.casefold().startswith(DEPLOY_COPY)


def in_deploy_copy(path):
    """True when a folder above the file `path` is a deploy copy."""
    return f"/{DEPLOY_COPY}" in str(path).casefold().rpartition("/")[0]


def dev_files(top=None):
    """[(~/... path, real file)] of every file under ~/Developer (or its folder `top`) a chat may search, in walk order,
    links to a file last (so a file reached both ways is found by its own path); blocked and skipped folders, the
    projects' scrum/ folders (jobs and digests, well over half the files, which scrum_find reaches) and the deploy
    copies are pruned before they are entered, and links to folders are not followed. A plain file is checked by its
    own name and size alone, as every folder above it was checked on the way down; a link goes through dev_check."""
    plain, linked = [], []
    top = top or dev_root()
    real_top = str(claude_map.realpath(top))
    for dirpath, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if kept_name(d, True))
        folder, real_folder = shown(Path(dirpath)), real_top + dirpath[len(str(top)):]
        for name in sorted(files):
            if not kept_name(name, False):
                continue
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                real, _why = dev_check(Path(dirpath) / name, False)
                if real is not None and not in_deploy_copy(real):
                    linked.append((f"{folder}/{name}", real))
            elif stat.S_ISREG(st.st_mode) and st.st_size <= SIZE_MAX:
                plain.append((f"{folder}/{name}", Path(real_folder, name)))
    return plain + linked


def shop_roots():
    return [memory_dir(), home() / ".claude" / "skills" / SHOP_SKILL]


def shop_files():
    """[(~/... path, real file, to be redacted)] of the notes a search shows first: the memory notes and the notes of the
    screenprint skill, then the skill folder's other text files when it lies under ~/Developer."""
    listed = note_files(only=shop_roots())
    out, seen = [(p, r, False) for p, r in listed.items()], set(listed.values())
    skill, dev = claude_map.realpath(shop_roots()[1]), claude_map.realpath(dev_root())
    if below(skill, dev) and all(kept_name(x, True) for x in skill.relative_to(dev).parts):
        out += [(p, r, True) for p, r in dev_files(dev_root() / skill.relative_to(dev)) if r not in seen]
    return out


def scan_files():
    """[(~/... path, real file, to be redacted)] of every other file a search may show, in search order, once each: the
    notes on the list as they are, then the ~/Developer tier."""
    seen = {r for _p, r, _secret in shop_files()}
    every = [(p, r, False) for p, r in note_files().items() if not (in_deploy_copy(p) or in_deploy_copy(r))]
    listed = {r for _p, r, _secret in every}
    every += [(p, r, True) for p, r in dev_files() if r not in listed]
    return [f for f in every if not (f[1] in seen or seen.add(f[1]))]


def scan_text(real, secret):
    """The text of one of those files as a search may show it ("" for a binary or a big one), None when it cannot be read."""
    if not secret:
        return claude_map.read(real)
    data = head(real, SIZE_MAX + 1)
    if data is None:
        return None
    return "" if len(data) > SIZE_MAX or binary(data) else redact(data.decode("utf-8", errors="replace"))


def list_dir(path, part=1):
    """{"path", "entries": [{"name", "kind": file or folder}]} of one folder under ~/Developer, sorted by name, without
    the entries dev_check refuses; a folder of more than LIST_PART entries comes in parts, `part` from 1, with "part"
    and "parts" set."""
    shown_path, real = dev_path(path, folder=True)
    if isinstance(part, bool) or not isinstance(part, int):
        raise ToolError("part is a whole number from 1")
    try:
        names = sorted(os.listdir(real))
    except OSError as e:
        raise ToolError(f"could not list {shown_path} ({e.__class__.__name__})")
    folder, old = home() / shown_path[2:], functools.cache(lambda: set(note_files().values()))
    out = []
    for name in names:
        is_dir = (real / name).is_dir()
        r = dev_check(folder / name, is_dir, old)[0]
        if r is not None and (is_dir or ((data := head(r, PEEK)) is not None and not binary(data))):
            out.append({"name": name, "kind": "folder" if is_dir else "file"})
    total = max(1, -(-len(out) // LIST_PART))
    if not 1 <= part <= total:
        raise ToolError(f"part is 1 to {total} for {shown_path}")
    reply = {"path": shown_path, "entries": out[(part - 1) * LIST_PART:part * LIST_PART]}
    if total > 1:
        reply.update(part=part, parts=total)
    return reply


def search_hit(query, q, path, text, secret=False):
    """(rank key, hit) when `text` at `path` matches `query`, else None; `secret` matches and shows the text redacted.
    A cheap substring test on the lowered text comes first, so a file with too few of the words is never redacted or
    split into words (redacting only removes words, and adds "redacted")."""
    low = f"{path}\n{text}".lower()
    if sum(w in low or (secret and w == "redacted") for w in q) < (len(q) if len(q) <= 2 else len(q) - 1):
        return None
    if secret:
        text = redact(text)
    if not mcp_bridge.matches(query, f"{path}\n{text}"):
        return None
    lines = [ln.strip() for ln in text.splitlines() if q & mcp_bridge.words(ln)]
    return (-len(q & mcp_bridge.words(path)), -len(lines)), {"path": path, "lines": [clip(ln, q) for ln in lines[:LINES_MAX]]}


def first_word(line, q):
    """(start, end) of the first word of `line` in `q`, split and lowered as mcp_bridge.words() does, else None."""
    i, n = 0, len(line)
    while i < n:
        if not line[i].isalnum():
            i += 1
            continue
        j = i
        while j < n and line[j].isalnum():
            j += 1
        if "".join(c.lower() for c in line[i:j]) in q:
            return i, j
        i = j
    return None


def clip(line, q):
    """`line` cut to at most LINE_MAX characters around its first word in `q` (the query's mcp_bridge.words), that word
    starting near the middle, with an ellipsis (counted in) at each cut end. A line with no such word, or one too long
    to fit, gives its first LINE_MAX - 1 characters and an ellipsis."""
    if len(line) <= LINE_MAX:
        return line
    head = line[:LINE_MAX - 1] + "\u2026"
    span = first_word(line, q)
    if span is None or span[1] - span[0] > LINE_MAX - 2:
        return head
    s, e = span
    start = max(0, s - LINE_MAX // 2, e - (LINE_MAX - 2))  # leaves room for a … on each side of the word
    if start == 0:
        return head
    if s >= len(line) - (LINE_MAX - 1):
        return "\u2026" + line[-(LINE_MAX - 1):]
    return "\u2026" + line[start:start + LINE_MAX - 2] + "\u2026"


def is_md(path):
    return Path(path).suffix.lower() == ".md"


def search(query):
    """At most SEARCH_MAX notes and ~/Developer files matching `query` (mcp_bridge.matches on the path and text), each
    with up to LINES_MAX lines holding a query word: the memory and screenprint notes first (shop_files), then .md files
    first, then by how many query words the path holds, then by matching lines. A file reached by two paths is searched
    once, by its note_files() path when it has one; a ~/Developer file is matched redacted, and a lower rank's files are
    not read when the ranks above fill the reply."""
    return find(query)[0]


def find(query):
    """(search()'s hits, True when files are missing from them because the connector's index is not built yet)."""
    q = mcp_bridge.words(query)
    if not q:
        raise ToolError("query needs at least one real word")
    if INDEX is not None and not INDEX.failed:
        return INDEX.search(query)
    hits = []
    for files in (shop_files, functools.cache(scan_files)):
        for md in (True, False):
            if len(hits) >= SEARCH_MAX:
                break  # every place already holds a file that ranks before these
            rank = []
            for path, real, secret in files():
                if is_md(path) == md:
                    text = (text_of(real) if secret else claude_map.read(real)) or ""
                    if hit := search_hit(query, q, path, text, secret=secret):
                        rank.append(hit)
            hits += [h[1] for h in sorted(rank, key=lambda h: h[0])]
    return hits[:SEARCH_MAX], False


def read(path, part=1):
    """The text of one listed note (`path` as note_files() or search() gives it); a note over MAP_MAX characters comes
    in parts of PART characters, `part` from 1, each headed with its number and the count. Anything not listed is
    refused before a file is opened."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ToolError("path takes a ~/... path that notes_search returned")
    path = path.strip()
    if path.startswith(str(home()) + os.sep):
        path = shown(path)
    notes = note_files()
    real = notes.get(path)
    listed = real is not None
    if not listed:
        path, real = dev_path(path, listed=lambda: set(notes.values()))
    if isinstance(part, bool) or not isinstance(part, int):
        raise ToolError("part is a whole number from 1")
    text = claude_map.read(real) if listed else text_of(real)
    if text is None:
        raise ToolError(f"could not read {path}" + ("" if listed else ": it is binary, over 512 KB or unreadable"))
    if not listed:
        text = redact(text)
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


def same_subject(title, description, name, other_title, other_description):
    """Whether a new note's title or description matches another note's (mcp_bridge.matches)."""
    return (mcp_bridge.matches(title, f"{other_title} {name}")
            or mcp_bridge.matches(description, f"{other_description} {other_title}"))


def same_topic(folder, idx, title, description):
    """The memory notes in `folder` whose title or description matches the new note's (same_subject)."""
    titles = dict((m.group(2), m.group(1)) for m in re.finditer(r"^\s*[-*]\s*\[([^\]]*)\]\(([^)]+)\)", idx, re.M))
    out = []
    for f in claude_map.entries(folder):
        if f.suffix != ".md" or f.name == "MEMORY.md" or not f.is_file():
            continue
        fm = claude_map.frontmatter(claude_map.read(f) or "")
        t, d = titles.get(f.name, ""), fm.get("description", "")
        if same_subject(title, description, fm.get("name") or f.stem, t, d):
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


def memory_paths(name):
    """(folder, note, index) of the memory note `name`; a ToolError when there is no memory folder, or when the note or
    MEMORY.md leads outside it."""
    folder = memory_dir()
    if not folder.is_dir():
        raise ToolError(f"no memory folder at {shown(folder)}; nothing was saved")
    note, index = folder / f"{name}.md", folder / "MEMORY.md"
    for path in (note, index):  # a link there would be followed and its target overwritten
        if not claude_map.under(claude_map.realpath(path), claude_map.realpath(folder)):
            raise ToolError(f"{shown(path)} leads outside the memory folder; nothing was saved")
    return folder, note, index


def with_line(idx, name, title, description):
    """MEMORY.md's text `idx` with the note's line added at the end."""
    return (idx if not idx or idx.endswith("\n") else idx + "\n") + f"- [{title}]({name}.md) — {description}\n"


def save(name, fact, title="", description="", type="", replace="", force=False, dry=False):  # noqa: A002 - the tool's field name
    """Save `fact` as the memory note `name` in the home memory folder and list it in MEMORY.md; returns the reply.
    `dry` runs every refusal and writes nothing (note_filing.py checks a whole plan before its first write)."""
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
    folder, note, index = memory_paths(name)
    with locked(folder):
        old, idx = load(note), load(index) or ""
        if old is None:
            if not (title and description and type):
                raise ToolError("a new note needs title, description and type")
            if not force and name != HANDOFF_NAME and (dupes := same_topic(folder, idx, title, description)):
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
        if dry:
            return ""
        listed = f"]({name}.md)" in idx
        if text == old and listed:
            return f"Nothing changed: this fact is already saved in {shown(note)}."
        if text != old:
            write(note, text)
        if not listed:  # a new note, or one whose earlier save stopped before its index line
            fm = claude_map.frontmatter(text)
            title, description = title or one_line(fm.get("name")) or name, description or one_line(fm.get("description"))
            idx = with_line(idx, name, title, description)
            write(index, idx)
    reply = f"Saved {shown(note)}" + ("." if listed else " and added its line to MEMORY.md.")
    lines = len(idx.splitlines())
    if lines > claude_map.MEMORY_INDEX_MAX_LINES:
        reply += (f" MEMORY.md now has {lines} lines and Claude Code loads only the first "
                  f"{claude_map.MEMORY_INDEX_MAX_LINES}, so the new line will not load until the index is trimmed.")
    return reply


HANDOFF_NAME = "voice-chat-handoff"
HANDOFF_SECTIONS = {"open": "Open", "timers": "Timers", "drafts": "Drafts waiting on his yes",
                    "sent": "Already sent, never send again",
                    "parked": "Parked while printing"}  # the handoff action's section: its heading in the note
HANDOFF_SHOWN = (("timers", "Timers"), ("drafts", "Drafts waiting on his yes"), ("sent", "Never send again"),
                 ("open", "Open"))  # the opening text's order: what goes wrong first when a chat does not know it
HANDOFF_OPS = ("add", "change", "remove")
HANDOFF_LINE_MAX = 200
SENT_SHOWN_CHARS = 150  # the opening text's room for sent lines, so a long list never pushes Open out
HANDOFF_ABOUT = ("where the last voice chat left off: open work, timers, drafts waiting on his yes and what was "
                 "already sent")
# A missing note starts with no items: this repo is public, so no fact about his work is written here. The parked
# section is left out, as in every note made before job 3158: park() adds its heading with the first item.
HANDOFF_SEED = (f'---\nname: {HANDOFF_NAME}\ndescription: "{HANDOFF_ABOUT}"\nmetadata:\n  type: project\n---\n\n'
                + "\n".join(f"## {h}\n" for k, h in HANDOFF_SECTIONS.items() if k != "parked"))
TIMER_RUNNING = re.compile(r"\brunning\b", re.I)  # job 3158: a Timers line marked running is printing
TIMER_STOPPED = re.compile(r"\b(?:paused|stopped)\b", re.I)
PRINTING_FILE = "phone-printing.json"  # beside phone-mistakes.log (mcp_bridge.state_dir()), never in the note


def handoff_seeded(note, index):
    """The left off note's text; a missing note is first made with its empty headings and its MEMORY.md line. Call it
    inside locked(). The index line goes first, so a seed that stops half way is finished by the next call."""
    text = load(note)
    if text is not None:
        return text
    idx = load(index) or ""
    if f"]({HANDOFF_NAME}.md)" not in idx:
        write(index, with_line(idx, HANDOFF_NAME, "Voice chat handoff", HANDOFF_ABOUT))
    write(note, HANDOFF_SEED)
    return HANDOFF_SEED


def handoff_items(lines):
    """{section: (its heading's line number, [(line number, item), ...])} of the note's `lines`. An item is a `- ` line
    under one of the HANDOFF_SECTIONS headings; any other heading ends the section."""
    out, now = {}, None
    for i, ln in enumerate(lines):
        if re.match(r"##?\s", ln):
            now = next((k for k, h in HANDOFF_SECTIONS.items() if ln.strip() == f"## {h}" and k not in out), None)
            if now:
                out[now] = (i, [])
        elif now and ln.startswith("- ") and (item := one_line(ln[2:])):
            out[now][1].append((i, item))
    return out


def handoff_line(field, text):
    """The `text` of input `field` as one item: one line, without a leading dash."""
    item = re.sub(r"^-(?: |$)", "", one_line(text))
    if not 1 <= len(item) <= HANDOFF_LINE_MAX:
        raise ToolError(f"{field} is 1 to {HANDOFF_LINE_MAX} characters; nothing was saved")
    if redact(item) != item:
        raise ToolError(f"{field} looks like it holds a password or key, so nothing was saved; send it without the secret")
    return item


def handoff(section=None, op=None, line=None, new=None):
    """The left off note: whole with no inputs, else one line of one section added (first), changed to `new` or
    removed. A repeated add or change saves nothing new and gives the same reply."""
    if section in (None, "") and op in (None, "") and line in (None, "") and new in (None, ""):
        folder, note, index = memory_paths(HANDOFF_NAME)
        with locked(folder):
            return handoff_seeded(note, index)
    if section not in HANDOFF_SECTIONS:
        raise ToolError(f"section is one of {', '.join(HANDOFF_SECTIONS)}; nothing was saved")
    if op not in HANDOFF_OPS:
        raise ToolError(f"op is one of {', '.join(HANDOFF_OPS)}; nothing was saved")
    line = handoff_line("line", line)
    new = handoff_line("new", new) if op == "change" else line
    folder, note, index = memory_paths(HANDOFF_NAME)
    with locked(folder):
        old = handoff_seeded(note, index)
        lines = old.split("\n")
        heading, items = handoff_items(lines).get(section, (None, []))
        hits, there = [i for i, item in items if item == line], any(item == new for _i, item in items)
        if op == "add":
            if not there:
                if heading is None:  # its heading was taken out by hand
                    lines = [*old.rstrip("\n").split("\n"), "", f"## {HANDOFF_SECTIONS[section]}", ""]
                    heading = len(lines) - 2
                lines.insert(heading + 1, f"- {new}")
        elif not hits and not (op == "change" and there):
            raise ToolError(f"that line is not in the {section} section, so nothing was saved; act action handoff with "
                            "no inputs reads the whole note")
        elif op == "remove" or new != line:
            if op == "change" and not there:
                lines[hits.pop(0)] = f"- {new}"
            for i in reversed(hits):
                del lines[i]
        text = "\n".join(lines)
        if text != old:
            write(note, text)
    return "Saved to the left off note."


def handoff_open_part(limit):
    """The left off note's items as a new chat gets them in the initialize instructions, one line per section that has
    any: whole items are left off the end to stay within `limit` characters, and the closing pointer always stays. Of
    the sent items only the newest (an add goes first) within SENT_SHOWN_CHARS, at least one, are shown, then how many
    older ones the whole note holds; the note itself keeps them all."""
    folder, note, index = memory_paths(HANDOFF_NAME)
    text = load(note)  # each save replaces the file whole, so reading needs no lock
    if text is None:
        with locked(folder):
            text = handoff_seeded(note, index)
    found = {key: [item for _i, item in items] for key, (_heading, items) in handoff_items(text.split("\n")).items()}
    sent = found.get("sent", [])
    newest = 1
    while newest < len(sent) and len("; ".join(sent[:newest + 1])) <= SENT_SHOWN_CHARS:
        newest += 1
    if len(sent) > newest:
        found["sent"] = [*sent[:newest], f"{len(sent) - newest} older in the whole note"]

    def shown_with(kept):
        rows = [f"{label}: " + "; ".join(item for k, item in kept if k == key)
                for key, label in HANDOFF_SHOWN if any(k == key for k, _item in kept)]
        return "\n".join(["Left off:", *rows, "Whole note: act action handoff."])
    kept = []
    for one in [(key, item) for key, _label in HANDOFF_SHOWN for item in found.get(key, [])]:
        if len(shown_with([*kept, one])) > limit:
            break
        kept.append(one)
    return shown_with(kept)


def timer_running(item):
    """Job 3158: True for a Timers item marked running: the whole word `running`, any case, without `paused` or
    `stopped`."""
    return bool(TIMER_RUNNING.search(item or "")) and not TIMER_STOPPED.search(item or "")


def handoff_timers_running(text):
    """Job 3158: True when the note `text` has a Timers item marked running (timer_running)."""
    return any(timer_running(item) for _i, item in handoff_items((text or "").split("\n")).get("timers", (0, []))[1])


def printing_flag(value=None):
    """Job 3158: the printing flag the handoff action sets (`printing`). With no value it reads it; True writes it,
    False removes it. Returns the flag as it now stands."""
    path = mcp_bridge.state_dir() / PRINTING_FILE
    if value is None:
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("on") is True
        except (OSError, ValueError, AttributeError):
            return False
    try:
        if value:
            path.parent.mkdir(parents=True, exist_ok=True)
            claude_map.replace(path, json.dumps({"on": True, "at": int(datetime.datetime.now().timestamp())}))
        else:
            path.unlink(missing_ok=True)
    except OSError as e:
        raise ToolError(f"could not save the printing flag ({e.__class__.__name__}); nothing was saved")
    return bool(value)


def handoff_text():
    """The left off note's text, "" when there is no memory folder or note; never seeds it. A note that cannot be read is
    a ToolError, as load() gives."""
    try:
        _folder, note, _index = memory_paths(HANDOFF_NAME)
    except ToolError:
        return ""
    return load(note) or ""


def printing_on(text=None):
    """Job 3158: printing mode: a running Timers line in the note (`text`, else the note on disk) or the printing flag.
    A note that cannot be read leaves the flag alone to decide."""
    if text is None:
        try:
            text = handoff_text()
        except ToolError:
            text = ""
    return handoff_timers_running(text) or printing_flag()


def park_line(text):
    """The parked item for `text`: one line without a leading dash, cut at a word (with an ellipsis) to stay within
    HANDOFF_LINE_MAX, never refused for length; one holding a password or key is refused as handoff_line does."""
    item = re.sub(r"^-(?: |$)", "", one_line(text))
    if len(item) > HANDOFF_LINE_MAX:
        head = item[:HANDOFF_LINE_MAX]
        item = (head.rsplit(" ", 1)[0] if " " in head else head[:HANDOFF_LINE_MAX - 1]).rstrip() + "\u2026"
    return handoff_line("parked", item)


def park(text):
    """Job 3158: add `text` to the "Parked while printing" section (its heading added when the note lacks it); the
    same item parked twice is stored once. Returns the item as stored."""
    item = park_line(text)
    handoff("parked", "add", item)
    return item


def parked_items(text=None):
    """The parked items of the note `text` (else the note on disk), oldest first."""
    found = handoff_items((handoff_text() if text is None else text).split("\n")).get("parked", (0, []))[1]
    return [item for _i, item in reversed(found)]


def parked_flush(send):
    """Job 3158: when printing is off and something is parked, send(items) them (the caller makes one text) and take
    those items out of the note. The read, the printing check, the send and the clear run under the note's one lock,
    so two calls at once send once. send returns the items it sent (all of them when it returns nothing); only those
    are taken out. Returns the items sent ([] when nothing was sent); a send that raises leaves every item parked and
    the error goes on to the caller."""
    folder, note, _index = memory_paths(HANDOFF_NAME)
    with locked(folder):
        text = load(note)
        if text is None:
            return []
        items = parked_items(text)
        if not items or printing_on(text):
            return []
        sent = send(items) or items
        lines = text.split("\n")
        gone = {i for i, item in handoff_items(lines).get("parked", (0, []))[1] if item in sent}
        write(note, "\n".join(ln for i, ln in enumerate(lines) if i not in gone))
    return list(sent)
