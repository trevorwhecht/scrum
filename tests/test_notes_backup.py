"""notes_backup.py: the hourly private GitHub copy of Trevor's Claude notes (job 3162). Every test runs in a temp
home with a local bare repo as the remote and an injected gh, so nothing reaches GitHub or the real notes."""
import json, os, re, subprocess, sys, tempfile, unittest  # noqa: E401
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills" / "trevskills-scrum"))
import notes_backup  # noqa: E402


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return path


def link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)


def enc(path):
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


class FakeGh:
    """An injected gh: answers `api user`, `repo view` and `repo create`, and records every call."""

    def __init__(self, visibility="PRIVATE", exists=True, owner="octo"):
        self.visibility, self.exists, self.owner, self.calls = visibility, exists, owner, []

    def __call__(self, args):
        self.calls.append(list(args))
        done = lambda code, out="", err="": subprocess.CompletedProcess(args, code, out, err)  # noqa: E731
        if args[:2] == ["api", "user"]:
            return done(0, self.owner + "\n")
        if args[:2] == ["repo", "view"]:
            if self.visibility is None:
                return done(1, "", "HTTP 502: Bad Gateway")
            if not self.exists:
                return done(1, "", "GraphQL: Could not resolve to a Repository with the name 'octo/claude-notes'.")
            return done(0, json.dumps({"visibility": self.visibility}))
        if args[:2] == ["repo", "create"]:
            self.exists = True
            return done(0)
        return done(1, "", "unexpected gh call")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = h = self.root / "home"
        hr, repos = h / "Developer" / "home", h / "Developer" / "repos"
        self.acme = acme = repos / "acme"
        self.mem = h / ".claude" / "projects" / enc(hr) / "memory"
        put(self.mem / "MEMORY.md", "- [Rounding pref](rounding-pref.md)\n")
        put(self.mem / "rounding-pref.md", "Round zebra quotes up.\n")
        self.other = h / ".claude" / "projects" / "-other-proj" / "memory"
        put(self.other / "fact.md", "other project fact\n")
        put(self.other / "sub" / "deep.md", "deep fact\n")
        link(h / ".claude" / "projects" / "-third" / "memory", self.other)  # one memory folder reached by two paths
        put(hr / "CLAUDE.md", "# Home\nhome rules\n")
        put(hr / "claude" / "rules" / "style.md", "style rule\n")
        put(acme / "CLAUDE.md", "# acme\n")
        put(acme / ".claude" / "rules" / "api.md", "api rule\n")
        put(acme / "docs" / "logic" / "pricing.md", "pricing v1\n")
        put(acme / "docs" / "config.txt", "not a note\n")
        put(acme / "scrum" / "backlog.md", "a job list\n")
        put(repos / ".dot" / "docs" / "c.md", "from the dot project\n")
        put(repos / "dot" / "docs" / "c.md", "from the plain project\n")
        self.registry = put(self.root / "projects.json",
                            json.dumps([str(acme), str(repos / ".dot"), str(repos / "dot")]))
        self.state_dir = h / ".claude" / "trevskills-scrum"  # so the clone sits inside the scanned home
        self.state_dir.mkdir(parents=True)
        self.clone = self.state_dir / "notes-backup"
        self.bare = self.root / "remote.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(self.bare)], check=True)
        who = {f"GIT_{role}_{field}": value for role in ("AUTHOR", "COMMITTER")
               for field, value in (("NAME", "Test Mac"), ("EMAIL", "mac@example.com"))}
        env = mock.patch.dict(os.environ, {"HOME": str(h), "SCRUM_REGISTRY": str(self.registry),
                                           "SCRUM_PULSE": str(self.state_dir / "pulse.log"),
                                           "GIT_CONFIG_NOSYSTEM": "1", **who})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SCRUM_NOTES_BACKUP_DIR", None)
        self.gh = FakeGh()

    def push(self, **kw):
        return notes_backup.push(remote=str(self.bare), gh=self.gh, **kw)

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout

    def tree(self):
        """{path: bytes} of every file in the clone's work tree, without .git."""
        return {str(f.relative_to(self.clone)): f.read_bytes() for f in self.clone.rglob("*")
                if f.is_file() and ".git" not in f.relative_to(self.clone).parts}

    def left_out(self):
        return {(e["source"], e["line"], e["kind"]) for e in notes_backup.collect()[1]}


class MirrorTest(Base):
    def test_mirror_holds_every_note_once(self):
        self.assertEqual(self.push(), "pushed")
        tree = self.tree()
        mem = f"notes/claude/projects/{enc(self.home / 'Developer' / 'home')}/memory"
        want = {f"{mem}/MEMORY.md": b"- [Rounding pref](rounding-pref.md)\n",
                f"{mem}/rounding-pref.md": b"Round zebra quotes up.\n",
                "notes/Developer/home/CLAUDE.md": b"# Home\nhome rules\n",
                "notes/Developer/home/claude/rules/style.md": b"style rule\n",
                "notes/Developer/repos/acme/CLAUDE.md": b"# acme\n",
                "notes/Developer/repos/acme/claude/rules/api.md": b"api rule\n",
                "notes/Developer/repos/acme/docs/logic/pricing.md": b"pricing v1\n"}
        for path, data in want.items():
            self.assertEqual(tree.get(path), data, path)
        self.assertEqual([p for p in tree if not p.endswith(".md") and p not in (".gitignore", ".notes-manifest.json")], [])
        self.assertNotIn("notes/Developer/repos/acme/scrum/backlog.md", tree)
        manifest = json.loads(tree[".notes-manifest.json"])
        self.assertEqual(manifest["notes/Developer/repos/acme/claude/rules/api.md"],
                         "~/Developer/repos/acme/.claude/rules/api.md")
        self.assertEqual(manifest[f"{mem}/rounding-pref.md"],
                         f"~/.claude/projects/{enc(self.home / 'Developer' / 'home')}/memory/rounding-pref.md")
        self.assertEqual(sorted(manifest), sorted(p for p in tree if p.startswith("notes/")))

    def test_memory_of_every_project(self):
        self.push()
        tree = self.tree()
        self.assertEqual(tree["notes/claude/projects/-other-proj/memory/fact.md"], b"other project fact\n")
        self.assertEqual(tree["notes/claude/projects/-other-proj/memory/sub/deep.md"], b"deep fact\n")
        # the same folder reached through the -third link is copied once, by its real path
        self.assertEqual([p for p in tree if p.startswith("notes/") and "-third" in p], [])
        self.assertEqual(len([p for p in tree if p.endswith("/fact.md")]), 1)

    def test_map_notes_at_root(self):
        self.push()
        tree = self.tree()
        root_notes = {p for p in tree if "/" not in p and p.endswith(".md")}
        self.assertIn("index.md", root_notes)
        self.assertIn("claude home.md", root_notes)
        self.assertIn(b"[[claude home]]", tree["index.md"])
        self.assertNotIn("index.md", json.loads(tree[".notes-manifest.json"]))

    def test_path_collision_left_out(self):
        self.push()
        tree = self.tree()
        self.assertEqual(tree["notes/Developer/repos/dot/docs/c.md"], b"from the dot project\n")
        self.assertEqual(json.loads(tree[".notes-manifest.json"])["notes/Developer/repos/dot/docs/c.md"],
                         "~/Developer/repos/.dot/docs/c.md")
        self.assertIn(("~/Developer/repos/dot/docs/c.md", 0, "collision"), self.left_out())
        self.assertIn("`~/Developer/repos/dot/docs/c.md` line 0: collision", tree["README.md"].decode())

    def test_every_wikilink_resolves_at_root(self):
        self.push()
        tree = self.tree()
        root = {p for p in tree if "/" not in p}
        links = {(name, target.strip()) for name in root if name.endswith(".md") and name != "README.md"
                 for target in re.findall(r"\[\[([^\]|#]+)", tree[name].decode())}
        self.assertGreater(len(links), 5)
        self.assertEqual(sorted(f"{name} -> {target}" for name, target in links if f"{target}.md" not in root), [])
        self.assertEqual(sorted(p for p in root if not p.endswith(".md")), [".gitignore", ".notes-manifest.json"])

    def test_map_note_named_readme_left_out(self):
        import claude_map
        with mock.patch.object(claude_map, "build", lambda home=None: {"index": "See [[index]].\n", "ReadMe": "x\n"}):
            self.push()
            left = self.left_out()
        tree = self.tree()
        self.assertEqual(sorted(p for p in tree if "/" not in p and p.endswith(".md")), ["README.md", "index.md"])
        self.assertIn("read-only copy", tree["README.md"].decode())
        self.assertIn(("map note ReadMe", 0, "collision"), left)

    def test_gitignore_ignores_obsidian(self):
        self.push()
        self.assertEqual(self.tree()[".gitignore"], b".obsidian/\n")
        put(self.clone / ".obsidian" / "app.json", "{}")  # a device's settings, were the clone opened in Obsidian
        self.assertEqual(self.git(self.clone, "status", "--porcelain"), "")

    def test_non_utf8_note_copied_as_bytes(self):
        raw = b"caf\xe9 \xff\xfe not utf-8\n"
        put(self.acme / "docs" / "latin.md", raw)
        self.assertEqual(self.push(), "pushed")
        self.assertEqual(self.tree()["notes/Developer/repos/acme/docs/latin.md"], raw)
        shown = subprocess.run(["git", "-C", str(self.bare), "show", "main:notes/Developer/repos/acme/docs/latin.md"],
                               check=True, capture_output=True).stdout
        self.assertEqual(shown, raw)

    def test_readme_has_no_timestamp_and_names_index(self):
        self.push()
        readme = self.tree()["README.md"].decode()
        for phrase in ("read-only copy", "pushed hourly from Trevor's Mac", "Start at index.md", "an hour old",
                       "last commit's time", "Ask the Mac first", "say you are reading the copy", "## Left out"):
            self.assertIn(phrase, readme)
        self.assertEqual(re.findall(r"\b20\d\d\b|\d{1,2}:\d\d", readme), [])  # no date or clock time


# Fixture secrets, built from pieces so no scanner reads this file as holding one.
TOKEN = "ghp_" + "A1b2C3d4" * 5
KEY_BODY = "MIIEfixturefixturefixture"
KEY_BLOCK = "-----BEGIN " + "RSA PRIVATE KEY-----\n" + KEY_BODY + "\n-----END " + "RSA PRIVATE KEY-----"
URL_PASS = "hunter2" + "fixturepw"
DB_URL = "postgres://admin:" + URL_PASS + "@db.example.com/shop"
ASSIGNED = "fixture" + "AuthValue99"
ASSIGNMENT = "TWILIO_AUTH_" + "TOKEN=" + ASSIGNED
SECRETS = (TOKEN, KEY_BODY, URL_PASS, ASSIGNED)


class ScanTest(Base):
    def flagged(self):
        docs = self.acme / "docs"
        put(docs / "deploy.md", f"# Deploy\nuse the token\n{TOKEN}\n")
        put(docs / "ssh.md", f"{KEY_BLOCK}\n")
        put(docs / "database.md", f"line one\nconnect with {DB_URL}\n")
        put(docs / "twilio.md", f"# Twilio\n\n\n{ASSIGNMENT}\n")
        put(docs / "words.md", "token: ask Trevor, the password lives in the vault\n")  # words about secrets, no value

    def test_scan_first_hit(self):
        self.assertIsNone(notes_backup.scan("plain text\ntoken: in the vault\nhttps://example.com:8080/a\n"))
        self.assertEqual(notes_backup.scan(f"a\n{ASSIGNMENT}\nb\nc\n{TOKEN}\n"), (2, "assignment"))
        self.assertEqual(notes_backup.scan(f"x\n{KEY_BLOCK}\n"), (2, "key block"))
        self.assertEqual(notes_backup.scan(f"{DB_URL}\n"), (1, "url password"))
        self.assertEqual(notes_backup.scan("see https://bob:" + URL_PASS + "@example.com/x"), (1, "url password"))
        self.assertEqual(notes_backup.scan("ok\n" * 4999 + TOKEN), (5000, "token"))  # the whole text is read

    def test_named_secret_and_message_files_never_copied(self):
        docs = self.acme / "docs"
        named = [put(self.mem / "reference_x_test_logins.md", "a login\n"),
                 put(docs / "api-tokens.md", "names a token\n"),
                 put(docs / "Credentials" / "setup.md", "folder named for credentials\n"),
                 put(docs / "id_rsa.md", "named like a key\n"),
                 put(docs / "site.dump" / "x.md", "in a dump folder\n"),
                 put(docs / "data.sqlite" / "x.md", "in a database folder\n"),
                 put(docs / "exports" / "list.md", "in an export folder\n"),
                 put(docs / "customers" / "x.md", "customer list\n"),
                 put(docs / "logic" / "password-reset.md", "named for a password\n")]
        named += [put(docs / d / "a.md", "a thread\n") for d in ("threads", "conversations", "transcripts", "messages",
                                                                "chats", "message-helper-drafts")]
        named.append(put(self.mem / "Threads" / "b.md", "a thread folder in any case\n"))
        put(self.mem / ".env.md", "hidden env\n")
        link(self.other / "job.md", self.acme / "scrum" / "backlog.md")  # a memory link into a project's scrum/
        link(self.other / "cfg.md", docs / "config.txt")  # a .md name on a file that is not one
        put(docs / "thread-notes.md", "a plain note, kept\n")
        import builtins
        import claude_map
        opened, real_open = [], builtins.open

        def spy(f, *a, **k):
            opened.append(os.path.realpath(f) if isinstance(f, (str, os.PathLike)) else f)
            return real_open(f, *a, **k)
        with mock.patch.object(claude_map, "build", lambda home=None: {"index": "hub\n"}), \
                mock.patch("builtins.open", spy):
            files, left = notes_backup.collect()
        self.assertEqual(files["notes/Developer/repos/acme/docs/thread-notes.md"], b"a plain note, kept\n")
        self.assertIn(str(docs / "thread-notes.md"), opened)  # the spy sees the copy step's reads
        for f in named:
            self.assertNotIn(str(f), opened, f)
        for f in (self.acme / "scrum" / "backlog.md", docs / "config.txt", self.mem / ".env.md"):
            self.assertNotIn(str(f), opened, f)
        paths = "\n".join(p for p in files if p != ".notes-manifest.json")
        for word in ("logins", "tokens", "Credentials", "id_rsa", "dump", "sqlite", "exports", "customers", "password",
                     "threads", "conversations", "transcripts", "messages", "chats", "drafts", "Threads", "scrum",
                     "config", "job.md", "cfg.md", ".env"):
            self.assertNotIn(word, paths, word)
        listed = {(e["source"], e["line"], e["kind"]) for e in left}
        self.assertIn(("~/Developer/repos/acme/docs/threads/a.md", 0, "name"), listed)
        self.assertIn(("~/Developer/repos/acme/docs/logic/password-reset.md", 0, "name"), listed)
        self.assertIn(("~/.claude/projects/-other-proj/memory/job.md", 0, "name"), listed)
        self.assertIn(("~/.claude/projects/-other-proj/memory/cfg.md", 0, "name"), listed)

    def test_memory_link_out_of_every_note_root_never_copied(self):
        outside = put(self.home / "private" / "plan.md", "not a note root\n")
        link(self.other / "plan.md", outside)
        files, left = notes_backup.collect()
        self.assertNotIn(b"not a note root\n", files.values())
        self.assertIn({"source": "~/.claude/projects/-other-proj/memory/plan.md", "line": 0, "kind": "name"}, left)
        self.assertEqual(files["notes/claude/projects/-other-proj/memory/fact.md"], b"other project fact\n")

    def test_flagged_file_never_reaches_the_remote(self):
        self.flagged()
        self.assertEqual(self.push(), "pushed")
        tree = self.tree()
        for name in ("deploy", "ssh", "database", "twilio"):
            self.assertNotIn(f"notes/Developer/repos/acme/docs/{name}.md", tree)
        self.assertEqual(tree["notes/Developer/repos/acme/docs/words.md"],
                         b"token: ask Trevor, the password lives in the vault\n")
        for where in (self.bare, self.clone):
            log = self.git(where, "log", "-p", "--all")
            self.assertIn("Notes backup: ", log)
            for secret in SECRETS:
                self.assertNotIn(secret, log)
        for data in tree.values():
            for secret in SECRETS:
                self.assertNotIn(secret.encode(), data)

    def test_report_names_path_line_kind_not_value(self):
        import contextlib, io  # noqa: E401
        self.flagged()
        self.push()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(notes_backup.main(["status"]), 0)
        readme = self.tree()["README.md"].decode()
        for path, line, kind in (("deploy", 3, "token"), ("ssh", 1, "key block"), ("database", 2, "url password"),
                                 ("twilio", 4, "assignment")):
            self.assertIn(f"`~/Developer/repos/acme/docs/{path}.md` line {line}: {kind}", readme)
            self.assertIn(f"~/Developer/repos/acme/docs/{path}.md:{line} {kind}", out.getvalue())
        for secret in SECRETS:
            self.assertNotIn(secret, readme)
            self.assertNotIn(secret, out.getvalue())
        self.assertEqual(sorted((e["source"], e["line"], e["kind"]) for e in notes_backup.read_state()["left_out"]
                                if e["kind"] == "token"), [("~/Developer/repos/acme/docs/deploy.md", 3, "token")])

    def test_file_that_gains_a_secret_is_removed_next_push(self):
        self.push()
        path = "notes/Developer/repos/acme/docs/logic/pricing.md"
        self.assertIn(path, self.git(self.bare, "ls-tree", "-r", "--name-only", "main").splitlines())
        put(self.acme / "docs" / "logic" / "pricing.md", f"pricing v2\n{TOKEN}\n")
        self.assertEqual(self.push(), "pushed")
        self.assertNotIn(path, self.git(self.bare, "ls-tree", "-r", "--name-only", "main").splitlines())
        self.assertNotIn(path, self.tree())
        self.assertNotIn(TOKEN, self.git(self.bare, "log", "-p", "--all"))

    def test_flagged_map_note_becomes_a_stub(self):
        import claude_map
        map_notes = {"index": "See [[leak]].\n", "leak": f"about\n{TOKEN}\n"}
        with mock.patch.object(claude_map, "build", lambda home=None: map_notes):
            files, left = notes_backup.collect()
        self.assertNotIn(TOKEN.encode(), files["leak.md"])
        self.assertIn(b"left out", files["leak.md"])
        self.assertIn({"source": "map note leak", "line": 2, "kind": "token"}, left)


PRICING = "notes/Developer/repos/acme/docs/logic/pricing.md"


class PushTest(Base):
    def count(self, repo):
        return int(self.git(repo, "rev-list", "--count", "--all").strip())

    def head(self, repo, ref="HEAD"):
        return self.git(repo, "rev-parse", ref).strip()

    def reason(self, **kw):
        with self.assertRaises(notes_backup.BackupError) as caught:
            self.push(**kw)
        return str(caught.exception)

    def main(self, *argv):
        import contextlib, io  # noqa: E401
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = notes_backup.main(list(argv))
        return code, out.getvalue()

    def test_second_run_makes_no_commit(self):
        self.assertEqual(self.push(now=1000.0), "pushed")
        self.assertEqual(self.count(self.clone), 1)
        calls = len(self.gh.calls)
        with mock.patch.object(notes_backup, "git", wraps=notes_backup.git) as spy:
            self.assertEqual(self.push(now=2000.0), "no change")
        self.assertEqual([c.args[1] for c in spy.call_args_list if c.args[1] in ("push", "ls-remote", "fetch")], [])
        self.assertEqual(len(self.gh.calls), calls)  # no visibility read either: nothing goes out
        self.assertEqual((self.count(self.clone), self.count(self.bare)), (1, 1))
        self.assertEqual(self.main("push"), (0, "notes-backup: no change\n"))
        self.assertEqual(self.count(self.clone), 1)  # the clone sits inside the scanned home and adds nothing
        state = notes_backup.read_state()
        self.assertEqual((state["last_ok"] > 2000.0, "failing_since" in state), (True, False))

    def test_one_commit_per_change_and_old_version_readable(self):
        self.push()
        first = self.head(self.bare, "main")
        put(self.acme / "docs" / "logic" / "pricing.md", "pricing v2\n")
        self.assertEqual(self.push(), "pushed")
        self.assertEqual((self.count(self.clone), self.count(self.bare)), (2, 2))
        self.assertEqual(self.git(self.bare, "log", "-1", "--format=%s", "main").strip(), "Notes backup: 1 files changed")
        self.assertEqual(self.git(self.bare, "rev-parse", "main^").strip(), first)  # the old commit is kept, not amended
        self.assertEqual(self.git(self.bare, "show", f"{first}:{PRICING}"), "pricing v1\n")
        self.assertEqual(self.git(self.bare, "show", f"main:{PRICING}"), "pricing v2\n")

    def test_unpushed_commit_goes_next_run(self):
        answer, views = self.gh.__call__, []

        def gh(args):  # the first visibility read (before the commit) answers, the one before the push does not
            if args[:2] == ["repo", "view"]:
                views.append(args)
                self.gh.visibility = "PRIVATE" if len(views) == 1 else None
            return answer(args)

        with self.assertRaises(notes_backup.BackupError) as caught:
            notes_backup.push(remote=str(self.bare), gh=gh)
        self.assertEqual(str(caught.exception), "could not read repo visibility")
        self.assertEqual((self.count(self.clone), self.count(self.bare)), (1, 0))
        self.gh.visibility = "PRIVATE"
        self.assertEqual(self.push(), "pushed")
        self.assertEqual((self.count(self.clone), self.count(self.bare)), (1, 1))
        self.assertEqual(self.head(self.bare, "main"), self.head(self.clone))

    def test_public_repo_refuses_push(self):
        for visibility, reason in (("PUBLIC", "repo is not private"), ("INTERNAL", "repo is not private"),
                                   (None, "could not read repo visibility")):
            self.gh.visibility = visibility
            self.assertEqual(self.reason(now=5000.0 + (visibility is None) * 300), reason)
            self.assertEqual(self.count(self.bare), 0, visibility)
        self.assertIn(["repo", "view", "octo/claude-notes", "--json", "visibility"], self.gh.calls)
        self.assertEqual([c for c in self.gh.calls if c[:2] == ["repo", "create"]], [])
        state = notes_backup.read_state()
        self.assertEqual((state["failing_since"], state["reason"]), (5000.0, "could not read repo visibility"))
        self.assertNotIn("last_ok", state)
        self.gh.visibility = "PRIVATE"
        self.assertEqual(self.push(now=6000.0), "pushed")  # a good run clears the failure
        state = notes_backup.read_state()
        self.assertEqual((state["last_ok"], "failing_since" in state, "reason" in state), (6000.0, False, False))

    def test_failed_run_exits_1_and_says_why(self):
        self.gh.visibility = "PUBLIC"
        with mock.patch.object(notes_backup, "run_gh", self.gh), mock.patch.object(notes_backup, "remote_url",
                                                                                   lambda owner: str(self.bare)):
            self.assertEqual(self.main("push"), (1, "notes-backup: failed: repo is not private\n"))
            self.gh.visibility = "PRIVATE"
            self.assertEqual(self.main("push"), (0, "notes-backup: pushed\n"))

    def test_state_file_a_crash_left_empty_is_read_as_new(self):
        put(self.state_dir / "notes-backup.json", "")
        self.assertEqual(self.push(now=700.0), "pushed")
        self.assertEqual(notes_backup.read_state()["last_ok"], 700.0)

    def test_missing_repo_created_private(self):
        self.gh = FakeGh(exists=False)
        self.assertEqual(self.push(), "pushed")
        self.assertEqual([c for c in self.gh.calls if c[:2] == ["repo", "create"]],
                         [["repo", "create", "octo/claude-notes", "--private"]])
        self.assertEqual(self.count(self.bare), 1)
        self.assertEqual(notes_backup.read_state()["owner"], "octo")

    def test_owner_that_could_be_a_flag_is_refused(self):
        self.gh = FakeGh(owner="--web")
        self.assertEqual(self.reason(), "could not read the GitHub account")
        self.assertEqual([c for c in self.gh.calls if c[0] == "repo"], [])

    def test_foreign_remote_commit_fails_without_force(self):
        self.push()
        other = self.root / "other"
        subprocess.run(["git", "clone", "--quiet", "--branch", "main", str(self.bare), str(other)], check=True,
                       capture_output=True)
        put(other / "foreign.md", "written elsewhere\n")
        self.git(other, "add", "-A")
        self.git(other, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "foreign")
        self.git(other, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        foreign = self.head(self.bare, "main")
        put(self.acme / "docs" / "logic" / "pricing.md", "pricing v3\n")
        self.assertEqual(self.reason(), "remote has commits this Mac did not write")
        self.assertEqual(self.head(self.bare, "main"), foreign)  # nothing forced over it
        self.assertEqual(self.reason(), "remote has commits this Mac did not write")
        self.assertEqual(self.git(self.clone, "log", "--format=%s").count("foreign"), 0)  # never pulled or merged

    def foreign_commit(self):
        other = self.root / "other"
        subprocess.run(["git", "clone", "--quiet", "--branch", "main", str(self.bare), str(other)], check=True,
                       capture_output=True)
        put(other / "foreign.md", "written elsewhere\n")
        self.git(other, "add", "-A")
        self.git(other, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "foreign")
        self.git(other, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        put(self.acme / "docs" / "logic" / "pricing.md", "pricing v3\n")

    def test_foreign_remote_commit_is_never_pushed_at(self):
        self.push()
        self.foreign_commit()
        real, pushes = notes_backup.net, []

        def net(clone, *args, **kw):
            if args[0] == "push":
                pushes.append(args)
            return real(clone, *args, **kw)

        with mock.patch.object(notes_backup, "net", net):
            self.assertEqual(self.reason(), "remote has commits this Mac did not write")
        self.assertEqual(pushes, [])  # seen before the push: git is never asked to send over it

    def test_commit_landing_between_the_check_and_the_push_is_not_forced_over(self):
        self.push()
        self.foreign_commit()
        foreign = self.head(self.bare, "main")
        seen_before = self.head(self.clone, "refs/remotes/origin/main")
        with mock.patch.object(notes_backup, "remote_head", lambda clone, url: seen_before):  # the check ran too early
            self.assertEqual(self.reason(), "remote has commits this Mac did not write")
        self.assertEqual(self.head(self.bare, "main"), foreign)

    def lose_the_clone(self):
        """A remote with two commits and a Mac with no clone and no state, as after a lost disk."""
        import shutil
        self.push()
        put(self.acme / "docs" / "logic" / "pricing.md", "pricing v2\n")
        self.push()
        shutil.rmtree(self.clone)
        (self.state_dir / "notes-backup.json").unlink()
        self.gh.calls.clear()
        return self.head(self.bare, "main")

    def test_no_clone_adopts_an_existing_private_remote(self):
        old = self.lose_the_clone()
        real, sent = notes_backup.net, []

        def net(clone, *args, **kw):
            sent.append(args)
            return real(clone, *args, **kw)

        with mock.patch.object(notes_backup, "net", net):
            self.assertEqual(self.push(), "no change")  # the same notes: the remote's history is taken as it is
            self.assertEqual((self.head(self.clone), self.head(self.bare, "main"), self.count(self.bare)), (old, old, 2))
            self.assertEqual(self.git(self.clone, "status", "--porcelain"), "")
            put(self.acme / "docs" / "logic" / "pricing.md", "pricing v3\n")
            self.assertEqual(self.push(), "pushed")
        self.assertEqual(self.git(self.bare, "rev-parse", "main^").strip(), old)  # one commit on top, nothing rewritten
        self.assertEqual(self.count(self.bare), 3)
        self.assertEqual(self.git(self.bare, "log", "-1", "--format=%s", "main").strip(), "Notes backup: 1 files changed")
        self.assertEqual(self.git(self.bare, "show", f"main:{PRICING}"), "pricing v3\n")
        self.assertEqual(self.git(self.bare, "show", f"{old}:{PRICING}"), "pricing v2\n")
        self.assertEqual([c for c in self.gh.calls if c[:2] == ["repo", "create"]], [])
        self.assertIn(["repo", "view", "octo/claude-notes", "--json", "visibility"], self.gh.calls)
        self.assertEqual([a for a in sent if any(w.startswith(("-f", "--force", "+")) for w in a if a[0] == "push")], [])
        self.assertEqual(notes_backup.read_state()["owner"], "octo")

    def test_adopted_remote_loses_what_the_mac_no_longer_has(self):
        self.lose_the_clone()
        other = self.root / "other"
        subprocess.run(["git", "clone", "--quiet", "--branch", "main", str(self.bare), str(other)], check=True,
                       capture_output=True)
        put(other / "notes" / "stale.md", "not on this Mac\n")
        self.git(other, "add", "-A")
        self.git(other, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "an older run")
        self.git(other, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        older = self.head(self.bare, "main")
        put(self.acme / "docs" / "leak.md", f"{TOKEN}\n")
        self.assertEqual(self.push(), "pushed")
        self.assertEqual(self.git(self.bare, "rev-parse", "main^").strip(), older)
        names = self.git(self.bare, "ls-tree", "-r", "--name-only", "main").splitlines()
        self.assertNotIn("notes/stale.md", names)  # the copy is the Mac's notes, nothing more
        self.assertNotIn("notes/Developer/repos/acme/docs/leak.md", names)  # the scan still runs
        self.assertEqual(self.git(self.bare, "show", f"{older}:notes/stale.md"), "not on this Mac\n")  # history kept

    def test_no_clone_never_adopts_a_remote_that_is_not_private(self):
        old = self.lose_the_clone()
        real, sent = notes_backup.net, []

        def net(clone, *args, **kw):
            sent.append(args[0])
            return real(clone, *args, **kw)

        for visibility, reason in (("PUBLIC", "repo is not private"), (None, "could not read repo visibility")):
            self.gh.visibility = visibility
            with mock.patch.object(notes_backup, "net", net):
                self.assertEqual(self.reason(), reason)
            self.assertEqual(sent, [], visibility)  # nothing fetched, nothing pushed
            self.assertEqual(self.head(self.bare, "main"), old)

    def test_killed_adoption_is_finished_next_run(self):
        old = self.lose_the_clone()
        self.git(self.root, "init", "--quiet", str(self.clone))  # a run killed after git init, before the fetch
        self.assertEqual(self.push(), "no change")
        self.assertEqual(self.head(self.clone), old)

    def test_clone_with_its_own_commit_never_adopts(self):
        old = self.lose_the_clone()
        self.git(self.root, "init", "--quiet", "--initial-branch", "main", str(self.clone))
        put(self.clone / "mine.md", "a commit the remote lacks\n")
        self.git(self.clone, "add", "-A")
        self.git(self.clone, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "local only")
        real, sent = notes_backup.net, []

        def net(clone, *args, **kw):
            sent.append(args[0])
            return real(clone, *args, **kw)

        with mock.patch.object(notes_backup, "net", net):
            self.assertEqual(self.reason(), "remote has commits this Mac did not write")
        self.assertEqual(sent, ["ls-remote"])  # the remote's commits are never fetched into a clone with its own
        self.assertEqual(self.head(self.bare, "main"), old)
        self.assertEqual(self.git(self.clone, "log", "--format=%s").splitlines()[-1], "local only")

    def test_second_run_waits_out(self):
        import fcntl
        lock = self.state_dir / "notes-backup.lock"
        with open(lock, "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.push(), "already running")
            self.assertEqual(self.main("push"), (0, "notes-backup: already running\n"))
            self.assertFalse(self.clone.exists())
            self.assertFalse((self.state_dir / "notes-backup.json").exists())
            self.assertEqual((self.gh.calls, self.count(self.bare)), ([], 0))
        self.assertEqual(self.push(), "pushed")  # the lock is free again

    def test_recovers_after_killed_run(self):
        self.push()
        want = self.tree()
        put(self.clone / ".git" / "index.lock", "")  # git's own lock, left by a killed run
        put(self.clone / PRICING, "pric")  # a half-written mirror file
        put(self.clone / "notes" / "half.md.partial", "junk")
        (self.clone / "index.md").unlink()
        self.assertEqual(self.push(), "no change")
        self.assertEqual(self.tree(), want)
        self.assertFalse((self.clone / ".git" / "index.lock").exists())
        put(self.clone / ".git" / "index.lock", "")
        put(self.acme / "docs" / "logic" / "pricing.md", "pricing v4\n")
        self.assertEqual(self.push(), "pushed")
        self.assertEqual(self.git(self.bare, "show", f"main:{PRICING}"), "pricing v4\n")
        self.assertEqual(self.head(self.bare, "main"), self.head(self.clone))

    def test_vanished_source_skipped(self):
        gone = self.acme / "docs" / "gone.md"
        real_sources = notes_backup.sources
        with mock.patch.object(notes_backup, "sources",
                               lambda: {**real_sources(), "~/Developer/repos/acme/docs/gone.md": gone}):
            self.assertEqual(self.push(), "pushed")
        tree = self.tree()
        self.assertNotIn("notes/Developer/repos/acme/docs/gone.md", tree)
        self.assertEqual(tree[PRICING], b"pricing v1\n")
        self.assertNotIn("failing_since", notes_backup.read_state())

    def test_unreadable_source_skipped(self):
        import builtins
        shut = put(self.acme / "docs" / "shut.md", "no read bit\n")
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o644)
        real_open = builtins.open

        def refuse(f, *a, **k):  # root reads a mode 0 file, so the refusal is made the same for every user
            if isinstance(f, (str, os.PathLike)) and os.path.realpath(f) == str(shut):
                raise PermissionError(13, "Permission denied")
            return real_open(f, *a, **k)

        with mock.patch("builtins.open", refuse):
            self.assertEqual(self.push(), "pushed")
        tree = self.tree()
        self.assertNotIn("notes/Developer/repos/acme/docs/shut.md", tree)
        self.assertEqual(tree[PRICING], b"pricing v1\n")
        self.assertNotIn("failing_since", notes_backup.read_state())


class RestoreTest(Base):
    SOURCES = 10  # the notes Base writes that the mirror holds

    def test_restore_matches_sources_byte_for_byte(self):
        put(self.acme / "docs" / "latin.md", b"caf\xe9 \xff\n")
        self.push()
        out = self.root / "restored"
        self.assertEqual(notes_backup.restore(out, remote=str(self.bare)), self.SOURCES + 1)
        got = {str(f.relative_to(out)): f.read_bytes() for f in out.rglob("*") if f.is_file()}
        self.assertEqual(len(got), self.SOURCES + 1)
        self.assertEqual(got["Developer/repos/acme/docs/latin.md"], b"caf\xe9 \xff\n")
        self.assertEqual(got["Developer/repos/acme/.claude/rules/api.md"], b"api rule\n")  # the dot is back
        self.assertEqual(got[".claude/projects/-other-proj/memory/sub/deep.md"], b"deep fact\n")
        self.assertEqual(got["Developer/repos/.dot/docs/c.md"], b"from the dot project\n")
        for rel, data in got.items():
            self.assertEqual((self.home / rel).read_bytes(), data, rel)

    def test_restore_refuses_non_empty_dir(self):
        self.push()
        out = self.root / "busy"
        put(out / "mine.txt", "keep me\n")
        with self.assertRaises(notes_backup.BackupError) as caught:
            notes_backup.restore(out, remote=str(self.bare))
        self.assertEqual(str(caught.exception), "restore folder is not empty")
        self.assertEqual([f.name for f in out.iterdir()], ["mine.txt"])

    def test_restore_never_writes_outside_the_folder(self):
        self.push()
        other = self.root / "other"
        subprocess.run(["git", "clone", "--quiet", "--branch", "main", str(self.bare), str(other)], check=True,
                       capture_output=True)
        manifest = json.loads((other / ".notes-manifest.json").read_text())
        manifest[PRICING] = "~/../escaped.md"
        manifest["notes/../../outside.md"] = "~/from-outside.md"  # a mirror path that leaves the clone
        put(self.root / "outside.md", "outside the clone\n")
        manifest["notes/link.md"] = "~/linked.md"  # a link in the repo is never followed
        os.symlink(self.root / "outside.md", other / "notes" / "link.md")
        put(other / ".notes-manifest.json", json.dumps(manifest))
        self.git(other, "add", "-A")
        self.git(other, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "tampered")
        self.git(other, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        out = self.root / "deep" / "restored"
        self.assertEqual(notes_backup.restore(out, remote=str(self.bare)), self.SOURCES - 1)
        self.assertFalse((self.root / "deep" / "escaped.md").exists())
        self.assertFalse((out / "from-outside.md").exists())
        self.assertFalse((out / "linked.md").exists())

    def test_verify_reports_a_changed_source(self):
        import contextlib, io  # noqa: E401
        self.push()
        self.assertEqual(notes_backup.verify(remote=str(self.bare)), (self.SOURCES, 0, 0))
        put(self.acme / "docs" / "logic" / "pricing.md", "pricing changed\n")
        self.assertEqual(notes_backup.verify(remote=str(self.bare)), (self.SOURCES - 1, 1, 0))
        put(self.acme / "docs" / "new.md", "not pushed yet\n")
        self.assertEqual(notes_backup.verify(remote=str(self.bare)), (self.SOURCES - 1, 1, 1))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(notes_backup.main(["verify"]), 1)  # no remote given: the clone's own origin
        self.assertEqual(out.getvalue(), "notes-backup: verify 9 same, 1 different, 1 missing\n")
        self.push()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(notes_backup.main(["verify"]), 0)
        self.assertEqual(out.getvalue(), "notes-backup: verify 11 same, 0 different, 0 missing\n")


class LiveCheckTest(Base):
    def check(self, now):
        import contextlib, io  # noqa: E401
        with contextlib.redirect_stdout(io.StringIO()):
            return notes_backup.live_check(remote=str(self.bare), gh=self.gh, now=now)

    def test_exit_codes(self):
        self.assertEqual(self.check(100.0), 75)  # no run tried yet
        self.push(now=1000.0)
        self.assertEqual(self.check(1000.0 + 7199), 0)
        self.assertEqual(self.check(1000.0 + 7201), 1)  # the last good run is over 2 hours old
        self.gh.visibility = "PUBLIC"
        self.assertEqual(self.check(1500.0), 1)
        self.gh.visibility = "PRIVATE"
        put(self.clone / "x.md", "an unpushed commit\n")
        self.git(self.clone, "add", "-A")
        self.git(self.clone, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "local only")
        self.assertEqual(self.check(1500.0), 1)  # the clone's head is not GitHub's


class DocsTest(unittest.TestCase):
    def test_android_text_names_each_step_and_fits(self):
        text = notes_backup.android_text("octo")
        self.assertLess(len(text), 1000)
        self.assertEqual(text, text.encode("ascii", "ignore").decode().replace("\n", " ").replace('"', ""))
        self.assertIsNone(re.match(r"\w+: ", text))  # never the look of a channel message
        self.assertNotIn("http", text)  # a link inside a longer text loses its preview card
        for part in ("octo/claude-notes", "Install Obsidian", "Obsidian Git plugin", "read-only token",
                     "GitHub Settings, Developer settings, Fine-grained tokens", "only this repo", "Contents: Read-only",
                     "clone", "pull on open", "Claude app, Settings, Connectors, GitHub, Connect",
                     "pick only claude-notes", "index.md"):
            self.assertIn(part, text, part)
        self.assertIn("{owner}/claude-notes", notes_backup.ANDROID_TEXT)

    def test_doc_holds_the_same_steps_in_full(self):
        doc = (HERE.parent / "docs" / "notes-backup.md").read_text()
        for part in ("Install Obsidian", "Obsidian Git", "Fine-grained tokens", "Contents: Read-only", "pull on open",
                     "Connectors", "pick only `claude-notes`", "notes_backup.py restore", "notes_backup.py verify",
                     "## Left out", "message-helper-drafts"):
            self.assertIn(part, doc, part)
        self.assertIsNone(notes_backup.scan(doc))  # the doc is itself a note the backup copies


if __name__ == "__main__":
    unittest.main()
