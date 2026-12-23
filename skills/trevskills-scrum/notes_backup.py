#!/usr/bin/env python3
"""The hourly private GitHub copy of Trevor's Claude notes (job 3162): one way, from this Mac to the repo
<owner>/claude-notes, which his phone, an Android tablet (Obsidian) and Claude chats read. The Mac is the only writer.

collect() lists what is copied: every note notes.note_files() returns and every .md under each
~/.claude/projects/*/memory folder, at notes/<its ~/ path, each part's leading dot dropped>, plus every
claude_map.build() note as <name>.md at the root (index.md is the hub), a README.md for a chat, a .gitignore and
.notes-manifest.json (mirror path -> ~/ source path). push() writes that tree into a local clone (clone_dir()), makes
one commit when something changed and pushes it, never an amend, reset, pull, merge or force push. A clone with no
commit of its own first takes the history a private remote already has (adopt()), so its commit lands on top. serve.py
notes_backup_tick runs `push` once an hour; docs/notes-backup.md has the restore and device setup steps.
Stdlib only.
"""
import contextlib, fcntl, json, os, re, shutil, subprocess, sys, tempfile, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import claude_map  # noqa: E402
import notes  # noqa: E402

REPO_NAME = "claude-notes"
BRANCH = "main"
MANIFEST = ".notes-manifest.json"
KEPT = (".git", ".obsidian")  # top-level clone entries a sync never touches
GIT_S = 120  # seconds one local git command may take
NET_S = 600  # seconds one clone, ls-remote or push may take
LIVE_S = 7200  # live-check: the last good run must be younger than this
OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")  # a GitHub account name, never something git or gh reads as a flag
FOREIGN = "remote has commits this Mac did not write"
# The one-time setup text serve.py sends after the first good push ({owner} is the GitHub account): one line of
# plain ASCII with no double quote, since the iMessage step flattens anything else, and no http link, since a link
# inside a longer text loses its preview card. docs/notes-backup.md has the steps in full.
ANDROID_TEXT = (
    "Your Claude notes now back up every hour to the private GitHub repo {owner}/claude-notes. "
    "Android tablet: 1) Install Obsidian. 2) At GitHub Settings, Developer settings, Fine-grained tokens, make a "
    "read-only token with only this repo and Contents: Read-only. 3) In Obsidian make a vault, turn on community "
    "plugins and install the Obsidian Git plugin. 4) Paste the token in the plugin, clone the repo "
    "{owner}/claude-notes and turn on pull on open. Start at index.md. "
    "Claude chats: Claude app, Settings, Connectors, GitHub, Connect, pick only claude-notes. "
    "Full steps: docs/notes-backup.md in trevskills-scrum.")
# Folder names whose notes are message threads: left out by name, in any case, never opened.
MESSAGE_DIRS = ("threads", "conversations", "transcripts", "messages", "chats", "message-helper-drafts")
# Why a file is left out, as status and the README show it; the first four are scan() kinds, most serious first.
KINDS = ("key block", "token", "url password", "assignment", "name", "collision")
# The secret scan: each pattern and the kind it reports (a notes.SHAPES hit that starts a PEM block is a key block).
SCANS = ((board.SECRET_RES[0], "key block"), (notes.SHAPES, "token"), (board.SECRET_RES[1], "token"),
         (board.SECRET_RES[2], "token"), (notes.URL_PASSWORD, "url password"), (board.SECRET_RES[3], "url password"),
         (board.SECRET_RES[4], "assignment"))


class BackupError(Exception):
    """A failed run; str() is the reason notes-backup.json and the text to Trevor carry."""


def clone_dir() -> Path:
    """The local clone the mirror is built in: SCRUM_NOTES_BACKUP_DIR, else notes-backup beside pulse.log."""
    return Path(os.environ.get("SCRUM_NOTES_BACKUP_DIR") or board.pulse_path().parent / "notes-backup")


def state_path() -> Path:
    """notes-backup.json beside pulse.log: last_try, last_ok, failing_since, reason, reported, setup_texted, left_out
    and owner (the GitHub account of the last push)."""
    return board.pulse_path().with_name("notes-backup.json")


def read_state() -> dict:
    return board._health_file(state_path(), dict)


def update_state(change) -> dict:
    """Run change(state) on the freshly read state and write it back, under one lock on the state folder
    (notes.locked), so the hourly run and serve.py's tick never drop each other's keys."""
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with notes.locked(path.parent):
        state = read_state()
        change(state)
        board._write_json(path, state)
    return state


@contextlib.contextmanager
def at_home(home):
    """Run with HOME set to `home` (None: as it is), since notes.py and board.py read the home folder themselves."""
    old = os.environ.get("HOME")
    if home is None or str(home) == old:
        yield
        return
    os.environ["HOME"] = str(home)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old


def mirror_path(source: str) -> str:
    """notes/<the source's ~/ path without the ~/, each part's leading dots dropped>; "" when a part is only dots.
    A note outside the home folder keeps its whole path."""
    parts = [p.lstrip(".") for p in (source[2:] if source.startswith("~/") else source.lstrip("/")).split("/")]
    return "" if not all(parts) else "/".join(["notes", *parts])


def memory_folders() -> list:
    """Every ~/.claude/projects/*/memory folder, sorted: each project's Claude Code memory."""
    return [f for f in sorted((notes.home() / ".claude" / "projects").glob("*/memory")) if f.is_dir()]


def sources() -> dict:
    """{~/... path: real file} of every note to copy: notes.note_files(), then every .md under each
    ~/.claude/projects/*/memory folder (every project); a file reached by two paths is listed once, by its real path."""
    out = dict(notes.note_files())
    seen = set(out.values())
    for folder in memory_folders():
        for f in notes.walk(folder):
            real = claude_map.realpath(f)
            if real not in seen:
                seen.add(real)
                out[notes.shown(f)] = real
    return out


def inside(path: Path, tops: set):
    """The parts of `path` below the deepest of `tops` (a set of Path.parts tuples) that holds it (its own name alone
    when it is one of them); None when none holds it. One set lookup per folder level, since a run checks hundreds
    of notes against hundreds of roots."""
    parts = path.parts
    if parts in tops:
        return (path.name,)
    for i in range(len(parts) - 1, 0, -1):
        if parts[:i] in tops:
            return parts[i:]
    return None


def named_out(source: str, real: Path, tops: set, real_tops: set, scrum: list) -> bool:
    """True for a note left out by its name alone, before it is opened: its own name or a folder name between its
    root and it is a secret, login, dump or export name (notes.NEVER) or a message folder (MESSAGE_DIRS), by the path
    it is listed at and by its real path; its real file is not a .md, is under a project's scrum/, or is outside
    every note root (a link out of a memory folder)."""
    listed = notes.home() / source[2:] if source.startswith("~/") else Path(source)
    parts, real_parts = inside(listed, tops), inside(real, real_tops)
    if real_parts is None or not real.name.endswith(".md") or any(claude_map.under(real, s) for s in scrum):
        return True
    names = list(parts if parts is not None else listed.parts[1:]) + list(real_parts)
    folders = list(parts[:-1] if parts is not None else listed.parts[1:-1]) + list(real_parts[:-1])
    return any(notes.blocked(n) for n in names) or any(f.casefold() in MESSAGE_DIRS for f in folders)


def scan(text: str):
    """(line number, kind) of the first line of `text` that holds a secret value, else None. The kinds: `key block`,
    `token`, `url password` and `assignment` (a NAME_TOKEN=value line). The whole text is read."""
    hits = []
    for rx, kind in SCANS:
        m = rx.search(text)
        if m:
            start = m.start() + (len(m.group(0)) - len(m.group(0).lstrip())) if kind == "assignment" else m.start()
            block = kind == "token" and m.group(0).startswith("-----BEGIN")
            hits.append((text.count("\n", 0, start) + 1, KINDS.index("key block" if block else kind)))
    return (min(hits)[0], KINDS[min(hits)[1]]) if hits else None


def readme(left: list) -> str:
    """The repo's README.md: what a chat with no connector needs to know, and the left-out files. No date or time, so
    an unchanged backup makes no commit."""
    lines = ["# Claude notes (read-only copy)", "",
             "This is a read-only copy of Trevor's Claude notes, pushed hourly from Trevor's Mac. The Mac is the only "
             "writer: never edit, commit or push here.", "",
             "For a Claude chat:",
             "- Ask the Mac first (the connector's notes_search, notes_read and scrum_map). Read this copy only when "
             "the connector does not answer, and say you are reading the copy.",
             "- Start at index.md. It links to every map note; the notes themselves are under notes/, each at its path "
             "on the Mac with every leading dot dropped (notes/claude/ is ~/.claude/).",
             f"- {MANIFEST} maps each file under notes/ to its path on the Mac.",
             "- The copy can be an hour old. The last commit's time is its age.", "",
             "## Left out",
             "Files the backup leaves out, by path on the Mac, line and why. The matched text is never shown."]
    lines += [f"- `{e['source']}` line {e['line']}: {e['kind']}" for e in left] or ["- none"]
    return "\n".join(lines) + "\n"


def collect(home=None) -> tuple[dict[str, bytes], list[dict]]:
    """({mirror path: bytes} of the whole tree to commit, the left-out list of {"source", "line", "kind"}).
    A note left out by name is never opened; one the scan flags is read but never written."""
    with at_home(home):
        files, left, manifest, taken = {}, [], {}, set()
        tops = [p for p, _d in notes.roots()] + memory_folders()
        real_tops = {claude_map.realpath(p).parts for p in tops}
        tops = {p.parts for p in tops}
        scrum = [claude_map.realpath(p / "scrum") for p in notes.projects()]
        for source, real in sorted(sources().items()):
            if named_out(source, real, tops, real_tops, scrum):
                left.append({"source": source, "line": 0, "kind": "name"})
                continue
            try:
                with open(real, "rb") as f:
                    data = f.read()
            except OSError as e:  # gone or unreadable since it was listed: skipped, the run goes on
                print(f"notes-backup: skipped {source}: {type(e).__name__}", file=sys.stderr)
                continue
            hit = scan(data.decode("utf-8", errors="replace"))
            if hit:
                left.append({"source": source, "line": hit[0], "kind": hit[1]})
                continue
            path = mirror_path(source)
            if not path or path.casefold() in taken:  # two sources, one mirror path: the first by source path is kept
                left.append({"source": source, "line": 0, "kind": "collision"})
                continue
            taken.add(path.casefold())
            files[path], manifest[path] = data, source
        for name, text in sorted(claude_map.build(notes.home()).items()):
            if name.casefold() == "readme":  # the repo's own README.md holds that name
                left.append({"source": f"map note {name}", "line": 0, "kind": "collision"})
                continue
            hit = scan(text)
            if hit:  # a stub keeps every [[link]] to it working
                left.append({"source": f"map note {name}", "line": hit[0], "kind": hit[1]})
                text = f"# {name}\n\nThis map note is left out of the copy (see README.md). Back to [[index]].\n"
            files[f"{name}.md"] = text.encode()
        left.sort(key=lambda e: (e["source"], e["line"], e["kind"]))
        files["README.md"] = readme(left).encode()
        files[".gitignore"] = b".obsidian/\n"
        files[MANIFEST] = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode()
        return files, left


def git(clone, *args, check=True, timeout=GIT_S) -> subprocess.CompletedProcess:
    """One git command in `clone` (None: no -C), never prompting; a failure or timeout is a BackupError naming it."""
    argv = ["git", *(["-C", str(clone)] if clone else []), *args]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        raise BackupError(f"git {args[0]} timed out")
    except OSError:
        raise BackupError("git is not installed")
    if check and r.returncode:
        last = ([ln.strip() for ln in r.stderr.splitlines() if ln.strip()] or [f"exit {r.returncode}"])[-1]
        raise BackupError(f"git {args[0]} failed: {last[:200]}")
    return r


def sync(clone: Path, files: dict) -> None:
    """Make the clone's work tree hold exactly `files`: every stray file, link and empty folder outside KEPT goes
    (a half-written file from a killed run too), then each file whose bytes differ is written."""
    for dirpath, dirs, names in os.walk(clone, topdown=False):
        here = Path(dirpath)
        rel = here.relative_to(clone)
        if rel.parts and rel.parts[0] in KEPT:
            continue
        for name in names + dirs:
            p = here / name
            if not rel.parts and name in KEPT:
                continue
            if p.is_symlink() or not p.is_dir():
                if p.is_symlink() or (rel / name).as_posix() not in files:
                    p.unlink()
            elif not any(p.iterdir()):
                p.rmdir()
    for path, data in files.items():
        f = clone / path
        if f.is_dir():
            shutil.rmtree(f)
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            same = f.read_bytes() == data
        except OSError:
            same = False
        if not same:
            f.write_bytes(data)


def prepare(clone: Path) -> None:
    """Make `clone` a git work tree on BRANCH, and clear any lock file a killed run left in its .git (this run holds
    notes-backup.lock, so no other backup run is using it)."""
    if not (clone / ".git").exists():
        clone.mkdir(parents=True, exist_ok=True)
        git(clone, "init", "--quiet")
        git(clone, "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")
    for lock in sorted((clone / ".git").rglob("*.lock")):
        with contextlib.suppress(OSError):
            lock.unlink()


def commit(clone: Path) -> bool:
    """Stage the work tree and make one commit when it differs from the last; True when a commit was made."""
    git(clone, "add", "-A")
    changed = [ln for ln in git(clone, "diff", "--cached", "--name-only").stdout.splitlines() if ln]
    if not changed:
        return False
    git(clone, "-c", "commit.gpgsign=false", "-c", "user.name=Notes backup", "-c", "user.email=notes-backup@localhost",
        "commit", "--quiet", "-m", f"Notes backup: {len(changed)} files changed")
    return True


def rev(clone: Path, ref: str) -> str:
    """The commit `ref` names in the clone, "" when there is none."""
    r = git(clone, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def run_gh(args: list) -> subprocess.CompletedProcess:
    """One gh command; a missing gh or a timeout comes back as a failed result, never an exception."""
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True, errors="replace", timeout=GIT_S,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(args, 127, "", "gh did not answer")


def remote_url(owner: str) -> str:
    return f"https://github.com/{owner}/{REPO_NAME}.git"


def account(gh) -> str:
    """The signed-in GitHub account name. Anything that is not a plain account name is refused, so it can never be
    read as a flag by gh or git."""
    r = gh(["api", "user", "--jq", ".login"])
    owner = r.stdout.strip() if r.returncode == 0 else ""
    if not OWNER.fullmatch(owner):
        raise BackupError("could not read the GitHub account")
    return owner


def visibility(gh, owner: str) -> str:
    """The repo's visibility as GitHub reports it now (`PRIVATE`, `PUBLIC`, `INTERNAL`), "" when there is no such
    repo; an answer that cannot be read is a BackupError."""
    r = gh(["repo", "view", f"{owner}/{REPO_NAME}", "--json", "visibility"])
    if r.returncode:
        if "Could not resolve to a Repository" in (r.stderr or ""):
            return ""
        raise BackupError("could not read repo visibility")
    try:
        found = json.loads(r.stdout)["visibility"]
    except (ValueError, KeyError, TypeError):
        raise BackupError("could not read repo visibility")
    if not isinstance(found, str) or not found:
        raise BackupError("could not read repo visibility")
    return found


def ensure_private(gh, owner: str) -> None:
    """Pass only when GitHub says the repo is PRIVATE right now; a missing repo is created private first."""
    found = visibility(gh, owner)
    if not found:
        if gh(["repo", "create", f"{owner}/{REPO_NAME}", "--private"]).returncode:
            raise BackupError("could not create the repo")
        found = visibility(gh, owner)
    if found != "PRIVATE":
        raise BackupError("repo is not private")


def net(clone, *args, check=True) -> subprocess.CompletedProcess:
    """One git command that talks to the remote, signed in through gh for a github.com URL."""
    return git(clone, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", *args,
               check=check, timeout=NET_S)


def remote_head(clone, url: str) -> str:
    """The commit BRANCH names on the remote, "" when the remote has no such branch."""
    out = net(clone, "ls-remote", "--", url, f"refs/heads/{BRANCH}").stdout.split()
    return out[0] if out else ""


def set_origin(clone: Path, url: str) -> None:
    """Point the clone's `origin` at `url`."""
    had = git(clone, "remote", "get-url", "origin", check=False)
    if had.returncode:
        git(clone, "remote", "add", "--", "origin", url)
    elif had.stdout.strip() != url:
        git(clone, "remote", "set-url", "--", "origin", url)


def adopt(clone: Path, remote, gh) -> str:
    """For a clone with no commit of its own (a Mac's first run, a lost clone, a run killed before its first commit):
    when the repo exists, GitHub says it is PRIVATE right now and it has a BRANCH, fetch that branch and start the
    clone's BRANCH at it, so this run's commit lands on top of the history already there and nothing is forced over.
    A repo that is not private, or whose visibility cannot be read, is a BackupError before anything is fetched; a
    missing or empty repo changes nothing. Returns the GitHub account."""
    owner = account(gh)
    found = visibility(gh, owner)
    if not found:
        return owner
    if found != "PRIVATE":
        raise BackupError("repo is not private")
    url = remote or remote_url(owner)
    set_origin(clone, url)
    if remote_head(clone, url):
        net(clone, "fetch", "--quiet", "origin", f"refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
        git(clone, "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")  # a clone made by hand may sit on another branch
        git(clone, "update-ref", f"refs/heads/{BRANCH}", f"refs/remotes/origin/{BRANCH}")
    return owner


def build(home, remote, gh):
    """One run under the lock: (result, GitHub account or None when gh was never asked)."""
    files, left = collect(home)
    update_state(lambda s: s.update(left_out=left))
    clone = clone_dir()
    prepare(clone)
    owner = None if rev(clone, "HEAD") else adopt(clone, remote, gh)
    sync(clone, files)
    committed = commit(clone)
    head = rev(clone, "HEAD")
    if not committed and head and rev(clone, f"refs/remotes/origin/{BRANCH}") == head:
        return "no change", owner
    owner = owner or account(gh)
    ensure_private(gh, owner)
    url = remote or remote_url(owner)
    set_origin(clone, url)
    theirs = remote_head(clone, url)
    if theirs and theirs != head and git(clone, "merge-base", "--is-ancestor", theirs, head, check=False).returncode:
        raise BackupError(FOREIGN)
    sent = net(clone, "push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}", check=False)
    if sent.returncode:
        if any(word in sent.stderr for word in ("rejected", "fetch first", "non-fast-forward")):
            raise BackupError(FOREIGN)  # a commit landed between the check and the push: never forced over
        last = ([ln.strip() for ln in sent.stderr.splitlines() if ln.strip()] or [f"exit {sent.returncode}"])[-1]
        raise BackupError(f"git push failed: {last[:200]}")
    return ("pushed" if committed or theirs != head else "no change"), owner


def push(home=None, remote=None, gh=None, now=None) -> str:
    """Build the mirror in the clone, commit it when it changed and push: `pushed`, `no change` or `already running`
    (another run holds notes-backup.lock; nothing is touched). A failed run raises BackupError(reason) after writing
    failing_since (first failure only) and reason to notes-backup.json; a good run clears both."""
    now = time.time() if now is None else now
    state_path().parent.mkdir(parents=True, exist_ok=True)
    with open(state_path().with_name("notes-backup.lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "already running"
        update_state(lambda s: s.update(last_try=now))
        try:
            result, owner = build(home, remote, gh or run_gh)
        except Exception as e:
            reason = str(e) if isinstance(e, BackupError) else f"unexpected error ({type(e).__name__})"

            def failed(s):
                s.setdefault("failing_since", now)
                s["reason"] = reason
            update_state(failed)
            raise BackupError(reason) from e

        def good(s):
            s["last_ok"] = now
            for key in ("failing_since", "reason", "reported"):
                s.pop(key, None)
            if owner:
                s["owner"] = owner
        update_state(good)
        return result


def origin(remote=None) -> str:
    """The URL restore, verify and live-check read: `remote`, else the clone's own origin, else the signed-in
    account's repo."""
    if remote:
        return remote
    clone = clone_dir()
    had = git(clone, "remote", "get-url", "origin", check=False) if (clone / ".git").exists() else None
    if had is not None and had.returncode == 0 and had.stdout.strip():
        return had.stdout.strip()
    return remote_url(account(run_gh))


def restore_rel(source: str) -> str:
    """Where restore puts a manifest source under its folder: the ~/ path without the ~/; "" for a path that could
    leave the folder."""
    rel = source[2:] if source.startswith("~/") else source.lstrip("/")
    parts = rel.split("/")
    return "" if not rel or any(p in ("", ".", "..") for p in parts) or "\x00" in rel else rel


def restore(out, remote=None) -> int:
    """Clone the remote and write every file its manifest lists to <out>/<source path without ~/>, bytes unchanged;
    the number written. `out` must be missing or empty. A manifest entry that points outside `out` or at a link is
    skipped."""
    out = Path(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise BackupError("restore folder is not empty")
    url = origin(remote)
    with tempfile.TemporaryDirectory() as tmp:
        got = Path(tmp) / "clone"
        net(None, "clone", "--quiet", "--branch", BRANCH, "--", url, str(got))
        top = claude_map.realpath(got)
        try:
            manifest = json.loads((got / MANIFEST).read_bytes())
        except (OSError, ValueError):
            raise BackupError("the copy has no manifest")
        if not isinstance(manifest, dict):
            raise BackupError("the copy has no manifest")
        done = 0
        for path, source in sorted(manifest.items()):
            rel = restore_rel(source) if isinstance(source, str) else ""
            f = got / path
            if (not rel or not path.startswith("notes/") or f.is_symlink() or not f.is_file()
                    or not claude_map.under(claude_map.realpath(f), top)):  # a link, or a path through one, is not read
                continue
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f.read_bytes())
            done += 1
        return done


def verify(home=None, remote=None) -> tuple[int, int, int]:
    """Restore the remote to a temp folder and compare it byte for byte with the live notes: (same, different,
    missing). Missing counts a live note the copy lacks and a copied note that is no longer live."""
    with at_home(home):
        files, _left = collect()
        live = {restore_rel(source): files[path] for path, source in json.loads(files[MANIFEST]).items()}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "restored"
            restore(out, remote)
            got = {f.relative_to(out).as_posix(): f.read_bytes() for f in out.rglob("*") if f.is_file()}
    both = live.keys() & got.keys()
    same = sum(1 for rel in both if live[rel] == got[rel])
    return same, len(both) - same, len(live.keys() ^ got.keys())


def clock(t) -> str:
    """A saved time as the Mac's local date and time."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def status() -> int:
    """Print the last try, the last good push, any failure and every left-out file (path, line, kind; never text)."""
    s = read_state()
    print(f"notes-backup: last try {clock(s['last_try']) if s.get('last_try') else 'never'}, "
          f"last good run {clock(s['last_ok']) if s.get('last_ok') else 'never'}")
    if s.get("failing_since"):
        print(f"notes-backup: failing since {clock(s['failing_since'])}: {s.get('reason', '')}")
    left = [e for e in s.get("left_out") or [] if isinstance(e, dict)]
    print(f"notes-backup: {len(left)} left out")
    for e in left:
        print(f"  {e.get('source')}:{e.get('line')} {e.get('kind')}")
    return 0


def live_check(remote=None, gh=None, now=None) -> int:
    """0 when the last good run is under 2 hours old, the clone's HEAD is GitHub's BRANCH head and GitHub says the
    repo is PRIVATE; 75 when no run was ever tried; 1 otherwise, with the reason printed."""
    now, gh, s = time.time() if now is None else now, gh or run_gh, read_state()
    if not s.get("last_try"):
        print("notes-backup: live-check: no run tried yet")
        return 75
    try:
        if not s.get("last_ok") or now - s["last_ok"] >= LIVE_S:
            raise BackupError("no good run in the last 2 hours")
        head = rev(clone_dir(), "HEAD") if (clone_dir() / ".git").exists() else ""
        if not head or remote_head(None, origin(remote)) != head:
            raise BackupError("the clone's head is not GitHub's")
        if visibility(gh, account(gh)) != "PRIVATE":
            raise BackupError("repo is not private")
    except BackupError as e:
        print(f"notes-backup: live-check failed: {e}")
        return 1
    print("notes-backup: live-check ok")
    return 0


def android_text(owner: str) -> str:
    return ANDROID_TEXT.format(owner=owner)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv == ["push"]:
            print(f"notes-backup: {push()}")
            return 0
        if argv == ["status"]:
            return status()
        if len(argv) == 2 and argv[0] == "restore":
            print(f"notes-backup: restored {restore(Path(argv[1]))} files")
            return 0
        if argv == ["verify"]:
            same, different, missing = verify()
            print(f"notes-backup: verify {same} same, {different} different, {missing} missing")
            return 0 if not different and not missing else 1
        if argv == ["live-check"]:
            return live_check()
    except BackupError as e:
        print(f"notes-backup: failed: {e}")
        return 1
    print("usage: notes_backup.py push | status | restore <empty dir> | verify | live-check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
