"""claude_map.py: the linked map of the Claude structure, built from a made-up home in a temp folder (never the real one)."""
import builtins, fcntl, json, os, re, subprocess, sys, tempfile, threading, unittest  # noqa: E401
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import claude_map  # noqa: E402

LINK = re.compile(r"\[\[([^\]]*)\]\]")
PARA = "Always run the focused tests before a commit and write the result line into the build notes file today."
PARA2 = "Keep every price in whole cents and round only when the total is shown on the screen to the customer."


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.write_bytes if isinstance(text, bytes) else path.write_text)(text)
    return path


def link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)


def enc(path):
    """How Claude Code names a project's folder under ~/.claude/projects: every other character becomes a dash."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def make_home(root):
    """A made-up home: home repo, ~/.claude and ~/.claude-owa linked into it, three registered projects (one with
    no scrum folder, one missing), memory folders, print notes and secrets files. Returns (home, registry path)."""
    h = Path(root) / "home"
    dev, c, o = h / "Developer", h / ".claude", h / ".claude-owa"
    hr = dev / "home"
    put(hr / ".git" / "HEAD", "ref\n")
    put(hr / "CLAUDE.md", "# Home\n\n## Repo map\n- lab (a made-up lab): ~/Developer/lab. More words.\n"
                          "- ghost: ~/Developer/ghost\n- acme: ~/Developer/repos/acme\n\n## Other\nHOME BODY CANARY\n")
    put(hr / "claude" / "CLAUDE.md", "# Global\n\nGLOBAL BODY CANARY\n")
    put(hr / "claude" / "rules" / "style.md", "Keep it short. STYLE BODY CANARY\n")
    put(hr / "claude" / "skills" / "alpha" / "SKILL.md", "---\nname: alpha\ndescription: Alpha helper\n---\nALPHA BODY CANARY\n")
    put(hr / "claude" / "skills" / "alpha" / "notes.txt", "x\n")
    put(hr / "claude" / "skills" / ".trash" / "t1" / "old-skill" / "SKILL.md", "---\nname: old-skill\n---\n")
    put(hr / "claude" / "skills" / "synced" / "u1" / "synced-skill" / "SKILL.md", "---\nname: synced-skill\n---\n")
    link(hr / "claude" / "skills" / "zskill", dev / "repos" / "zeta" / "skills" / "zskill")
    link(hr / "claude" / "skills" / "dead", hr / "claude" / "skills" / "nowhere")
    put(hr / "claude" / "hooks" / "guard.py", "print('x')\n")
    put(hr / "claude" / "scripts" / "tool.sh", "echo\n")
    put(hr / "claude" / "agents" / "helper.md", "---\nname: helper\ndescription: Helps out.\n---\nHELPER BODY CANARY\n")
    link(hr / "claude" / "agents" / "zagent.md", dev / "repos" / "zeta" / "agents" / "zagent.md")
    put(hr / "claude" / "agents" / "README.md", "---\nname: readme-agent\ndescription: About this folder.\n---\n")
    put(hr / "claude" / "commands" / "go.md", "go\n")
    put(hr / "claude" / "scrum-map.md", "# map\n")
    put(hr / "claude" / "settings.json", json.dumps({
        "permissions": {"allow": ["SETTINGS CANARY"]}, "env": {"TOKEN": "SETTINGS CANARY"},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "python3 ~/.claude/hooks/guard.py --flag SETTINGS-CANARY"}]}],
                  "not an EVENT CANARY": [{"hooks": [{"type": "command", "command": "~/.claude/hooks/guard.py"}]}]}}))
    put(hr / "repos" / "CLAUDE.md", "# repos\n")
    link(dev / "repos" / "CLAUDE.md", hr / "repos" / "CLAUDE.md")
    put(dev / "repos" / ".claude" / "rules" / "naming.md", "names\n")
    for n in ("CLAUDE.md", "rules", "skills", "agents", "hooks", "scripts", "commands", "scrum-map.md", "settings.json"):
        link(c / n, hr / "claude" / n)
    put(c / "settings.local.json", json.dumps({"permissions": {"allow": ["LOCAL CANARY"]}}))
    put(c / ".credentials.json", "CRED CANARY")
    put(h / ".claude.json", "CLAUDEJSON CANARY")
    put(c / "trevskills-scrum" / "mcp-secret", "SECRET CANARY")
    put(c / "trevskills-scrum" / "mcp-public-url", "https://secret.example.org/URL-CANARY")
    for n in ("CLAUDE.md", "skills", "settings.json"):
        link(o / n, c / n)
    acme, zeta, vid = dev / "repos" / "acme", dev / "repos" / "zeta", dev / "vid-img-editing"
    put(acme / ".git" / "HEAD", "ref\n")
    put(acme / "CLAUDE.md", "# acme\n\nACME BODY CANARY\n")
    put(acme / ".claude" / "rules" / "api.md", "api rules\n")
    put(acme / ".claude" / "skills" / "printy" / "SKILL.md", "---\nname: printy\ndescription: Screen print quotes.\n---\n")
    put(acme / "docs" / "logic" / "pricing.md", "LOGIC BODY CANARY\n")
    put(acme / ".env", "ENV CANARY")
    put(acme / ".claude" / "settings.json", json.dumps({"env": {"KEY": "PROJECT SETTINGS CANARY"}, "hooks": {
        "PostToolUse": [{"hooks": [{"type": "command", "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/lint.sh CANARY"}]}]}}))
    put(acme / ".claude" / "settings.local.json", json.dumps({"permissions": {"allow": ["PROJECT LOCAL CANARY"]}}))
    put(acme / "scrum" / "backlog.md", "- [ ] one\n- [ ] two\n- [x] done\n")
    (acme / "scrum" / "jobs" / "001-a").mkdir(parents=True)
    put(zeta / "CLAUDE.md", "# zeta\n")
    put(zeta / "skills" / "zskill" / "SKILL.md", "---\nname: zskill\ndescription: Zeta skill.\n---\n")
    put(zeta / "agents" / "zagent.md", "---\nname: zagent\ndescription: Zeta agent.\n---\n")
    (zeta / "scrum").mkdir()
    put(vid / "one-current-version.md", "v\n")
    put(vid / "motion" / "notes" / "clip.md", "c\n")
    (vid / "scrum").mkdir()
    put(dev / "repos" / "noscrum" / "CLAUDE.md", "# no scrum\n")
    put(dev / "repos" / "unlisted" / "CLAUDE.md", "# not registered\n")
    put(dev / "lab" / ".git" / "HEAD", "ref\n")
    real = h.resolve()
    mem = c / "projects" / enc(real / "Developer" / "repos" / "acme") / "memory"
    put(mem / "MEMORY.md", "- [Pref](pref.md) — a pref\n")
    put(mem / "pref.md", "---\nname: pref\ndescription: Prefers short answers.\n---\nMEMORY BODY CANARY\n")
    put(c / "projects" / enc(real / "Developer" / "repos" / "zeta") / "memory" / "MEMORY.md", "- [Z](z.md)\n")
    put(c / "projects" / enc(real / "Developer" / "repos" / "zeta") / "memory" / "z.md", "---\nname: z\n---\nz\n")
    put(c / "projects" / enc(real / "Developer" / "repos" / "acme" / ".claude" / "worktrees" / "wt1") / "memory" / "wt.md", "w\n")
    put(c / "projects" / "-tmp-empty" / "memory" / "readme.txt", "x\n")
    registry = put(Path(root) / "projects.json", json.dumps(
        [str(acme), str(zeta), str(vid), str(dev / "repos" / "gone"), str(dev / "repos" / "noscrum")]))
    return h, registry


def register(registry, *paths):
    registry.write_text(json.dumps(json.loads(registry.read_text()) + [str(p) for p in paths]))


class ClaudeMapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home, self.registry = make_home(self.root)
        self.dev = self.home / "Developer"
        self.out = self.root / "out"
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "SCRUM_REGISTRY": str(self.registry),
                                           "CLAUDE_MAP_DIR": str(self.out)})
        env.start()
        self.addCleanup(env.stop)

    def build(self):
        return claude_map.build(self.home)

    def run_script(self, *args):
        env = {**os.environ, "HOME": str(self.home), "SCRUM_REGISTRY": str(self.registry), "CLAUDE_MAP_DIR": str(self.out)}
        return subprocess.run([sys.executable, str(SKILL / "claude_map.py"), *args], env=env, capture_output=True,
                              text=True, timeout=120)

    def snapshot(self):
        """Every path under the temp folder outside the output folder, with its bytes, link target and mtime."""
        out = {}
        for dirpath, dirs, files in os.walk(self.root):
            d = Path(dirpath)
            if d == self.out or self.out in d.parents:
                dirs[:] = []
                continue
            for name in dirs + files:
                p = d / name
                if p == self.out:
                    continue
                if p.is_symlink():
                    out[p] = ("link", os.readlink(p))
                elif p.is_file():
                    out[p] = ("file", p.read_bytes(), p.stat().st_mtime_ns)
                else:
                    out[p] = ("dir",)
        return out

    def test_build_covers_every_area(self):
        n = self.build()
        for name in ("index", "home repo", "claude home", "skills", "agents", "memory", "print and shop",
                     "phone connector", "suggested moves", "other repos", "acme", "zeta", "vid-img-editing",
                     "memory (acme)", "CLAUDE.md (acme)", "skill alpha", "docs logic (acme)"):
            self.assertIn(name, n)
        for part in ("[[style.md (home repo claude rules)]]", "guard.py", "tool.sh", "go.md", "scrum-map.md",
                     "[[skills]]", "[[agents]]", "PreToolUse", "[[CLAUDE.md (home repo claude)]]"):
            self.assertIn(part, n["home repo"])
        for entry in ("`~/.claude/CLAUDE.md`", "`~/.claude/settings.json`", "`~/.claude/skills`", "`~/.claude/agents`",
                      "`~/.claude/hooks`", "`~/.claude/rules`", "`~/.claude-owa/skills`"):
            self.assertIn(entry, n["claude home"])
        acme = n["acme"]
        for part in ("`~/Developer/repos/acme` (git repo)", "[[CLAUDE.md (acme)]]", "[[api.md (acme claude rules)]]",
                     "`~/Developer/repos/acme/scrum`", "1 job", "2 open backlog items", "[[skill printy]]"):
            self.assertIn(part, acme)
        self.assertIn("zagent", n["zeta"])
        self.assertNotIn("readme-agent", n["agents"])  # an agents folder's README.md is not an agent
        self.assertIn("- [[agents]]: 2 agents", n["index"])
        self.assertIn("- 2 agent files in", n["home repo"])
        self.assertNotIn("unlisted", "\n".join(n.values()))  # only registered projects (SCRUM_REGISTRY) get a note
        self.assertIn("[[skill printy]]", n["print and shop"])
        self.assertIn("[[docs logic (acme)]]", n["print and shop"])
        self.assertIn("`motion/notes/clip.md`", n["print and shop"])
        self.assertIn("`one-current-version.md`", n["print and shop"])
        self.assertIn("`pricing.md`", n["docs logic (acme)"])
        self.assertIn("Prefers short answers.", n["memory (acme)"])
        self.assertIn("scrum_map", n["phone connector"])
        self.assertIn("read-only, any text file under `~/Developer`", n["phone connector"])
        self.assertIn("lists a `~/Developer` folder with `notes_list`", n["what lives where"])
        self.assertIn("`~/Developer/lab`", n["other repos"])
        self.assertNotIn("ghost", n["other repos"])  # a repo-map line whose folder does not exist
        self.assertNotIn("`~/Developer/repos/acme`", n["other repos"])  # registered, so it has its own note

    def test_missing_project_is_marked(self):
        n = self.build()
        self.assertIn("- Repo: `~/Developer/repos/gone` (missing: no such folder)", n["gone"])
        self.assertIn("- Scrum folder: `~/Developer/repos/noscrum/scrum` (missing: no such folder)", n["noscrum"])
        self.assertIn("- Repo: `~/Developer/repos/noscrum` (folder)", n["noscrum"])
        self.assertIn("[[gone]]", n["index"])

    def test_links_resolve_and_no_orphans(self):
        put(self.dev / "repos" / "zeta" / "agents" / "zagent.md",
            "---\nname: zagent\ndescription: See [[ghost note]] and ![[embed]] for more.\n---\n")  # copied text, no link
        skills = self.dev / "home" / "claude" / "skills"
        put(skills / 'we^ird [x] #1|a:b\\c*d?"e<f>' / "SKILL.md", "---\nname: weird\ndescription: Odd name.\n---\n")
        put(skills / ("w" * 150) / "SKILL.md", "---\nname: long\ndescription: Long name.\n---\n")
        n = self.build()
        self.assertIn("See ((ghost note)) and !((embed)) for more.", n["agents"])
        self.assertIn("skill we-ird -x- -1-a-b-c-d-e-f-", n)
        self.assertIn("skill " + "w" * 114, n)
        linked = set()
        for name, text in n.items():
            self.assertIsNone(re.search(r'[\\/:#^\[\]|*"<>?]', name), name)
            self.assertLessEqual(len(name), 120, name)
            for target in LINK.findall(text):
                self.assertIn(target, n, f"{name} links to a note that does not exist: {target}")
                if target != name:
                    linked.add(target)
        self.assertEqual(set(n) - linked - {"index"}, set())
        for a, b in (("acme", "memory (acme)"), ("acme", "print and shop"), ("zeta", "skill zskill"),
                     ("vid-img-editing", "print and shop")):
            self.assertIn(f"[[{b}]]", n[a], f"{a} does not link {b}")
            self.assertIn(f"[[{a}]]", n[b], f"{b} does not link {a}")

    def test_same_names_get_distinct_notes(self):
        other = self.dev / "clients" / "acme"
        put(other / "CLAUDE.md", "# the other acme\n")
        (other / "scrum").mkdir()
        put(self.home / ".claude" / "projects" / enc(other.resolve()) / "memory" / "MEMORY.md", "- none\n")
        put(self.dev / "repos" / "Skills" / "CLAUDE.md", "# a project named like a hub\n")
        acme = self.dev / "repos" / "acme"
        for folder in (acme / ".claude" / "skills", acme / "skills", acme / "tools" / "skills"):
            put(folder / "dup" / "SKILL.md", "---\nname: dup\ndescription: Same folder name.\n---\n")
        register(self.registry, other, self.dev / "repos" / "Skills")
        n = self.build()
        self.assertEqual(len({k.casefold() for k in n}), len(n))
        rows = {path: LINK.findall(line)[0] for line in n["index"].splitlines()
                for path in ("`~/Developer/repos/acme`", "`~/Developer/clients/acme`", "`~/Developer/repos/Skills`")
                if path in line}
        self.assertEqual(len(rows), 3)
        self.assertNotEqual(rows["`~/Developer/repos/acme`"], rows["`~/Developer/clients/acme`"])
        self.assertNotEqual(rows["`~/Developer/repos/Skills`"].casefold(), "skills")
        self.assertEqual(len([k for k in n if k.startswith("CLAUDE.md (acme")]), 2)
        self.assertEqual(len([k for k in n if k.startswith("memory (acme")]), 2)
        self.assertEqual(sorted(k for k in n if k.startswith("skill dup")),
                         ["skill dup", "skill dup (acme)", "skill dup (acme) 2"])

    def test_memory_note_with_a_secret_name_shows_no_description(self):
        """Job 3162: a memory note the name filter (notes.blocked) leaves out is listed by name only, by its own name
        or by the name of the real file a link leads to."""
        mem = self.home / ".claude" / "projects" / enc((self.dev / "repos" / "acme").resolve()) / "memory"
        put(mem / "reference_site_logins.md", "---\nname: logins\ndescription: NAMED OUT CANARY\n---\nbody\n")
        put(self.home / "vault" / "api_token_notes.md", "---\nname: t\ndescription: LINKED OUT CANARY\n---\nbody\n")
        link(mem / "plain.md", self.home / "vault" / "api_token_notes.md")
        put(self.home / "vault" / "hint.md", "---\nname: h\ndescription: LINK NAME CANARY\n---\nbody\n")
        link(mem / "wifi_password.md", self.home / "vault" / "hint.md")
        n = self.build()
        note = n["memory (acme)"]
        self.assertIn("- `wifi_password.md` (", note)
        self.assertNotIn("LINK NAME CANARY", "\n".join(n.values()))
        self.assertIn("- `reference_site_logins.md` (", note)
        self.assertIn("- `plain.md` (", note)
        self.assertIn("Prefers short answers.", note)
        every = "\n".join(n.values())
        self.assertNotIn("NAMED OUT CANARY", every)
        self.assertNotIn("LINKED OUT CANARY", every)

    def test_symlinks_listed_once(self):
        put(self.dev / "home" / "claude" / "CLAUDE.md", f"# Global\n\n{PARA}\n")  # reached by three paths, one file
        hr, acme, zeta = self.dev / "home", self.dev / "repos" / "acme", self.dev / "repos" / "zeta"
        put(hr / "claude" / "skills" / "beta" / "SKILL.md", f"---\nname: beta\ndescription: Beta.\n---\n{PARA2}\n")
        link(acme / ".claude" / "skills" / "beta-copy" / "SKILL.md", hr / "claude" / "skills" / "beta" / "SKILL.md")
        amem, zmem = (self.home / ".claude" / "projects" / enc(p.resolve()) / "memory" for p in (acme, zeta))
        put(amem / "shared.md", "---\nname: shared\n---\nWrite each new fixture into a temp folder so that no test "
                                "ever reads or changes the real home folder of the Mac.\n")
        link(zmem / "shared.md", amem / "shared.md")  # one memory note, linked into a second memory folder
        put(amem / "MEMORY.md", "- [Pref](pref.md) — a pref\n- [Shared](shared.md)\n")
        put(zmem / "MEMORY.md", "- [Z](z.md)\n- [Shared](shared.md)\n")
        n = self.build()
        self.assertIn("[[skill beta-copy]]", n["skills"])
        self.assertIn("`shared.md`", n["memory (zeta)"])
        self.assertIn("Nothing to flag", n["suggested moves"])  # one real SKILL.md and one real memory note
        every = "\n".join(n.values())
        for real, ways in (("~/Developer/home/claude/CLAUDE.md", ["~/.claude/CLAUDE.md", "~/.claude-owa/CLAUDE.md"]),
                           ("~/Developer/repos/zeta/skills/zskill",
                            ["~/Developer/home/claude/skills/zskill", "~/.claude/skills/zskill"]),
                           ("~/Developer/repos/zeta/agents/zagent.md", ["~/Developer/home/claude/agents/zagent.md"])):
            self.assertEqual(every.count(f"`{real}`"), 1, real)
            holder = next(t for t in n.values() if f"`{real}`" in t)
            for way in ways:
                self.assertIn(f"`{way}`", holder)
        for name in ("zagent", "zskill", "CLAUDE.md (home repo claude)"):
            self.assertNotIn(name, n["suggested moves"])

    def test_skipped_folders(self):
        acme = self.dev / "repos" / "acme"
        put(acme / "node_modules" / "skills" / "nm-skill" / "SKILL.md", "---\nname: nm-skill\n---\n")
        put(acme / "wt-copy" / ".git", "gitdir: elsewhere\n")
        put(acme / "wt-copy" / "CLAUDE.md", "# a worktree copy\n")
        put(acme / "wt-copy" / "skills" / "wt-skill" / "SKILL.md", "---\nname: wt-skill\n---\n")
        put(acme / ".git" / "skills" / "git-skill" / "SKILL.md", "---\nname: git-skill\n---\n")
        put(acme / "worktrees" / "skills" / "wt2-skill" / "SKILL.md", "---\nname: wt2-skill\n---\n")
        put(self.dev / "home" / "claude" / "skills" / "alpha" / "__pycache__" / "x.pyc", b"\0")
        n = self.build()
        every = "\n".join(n.values())
        for name in ("old-skill", "synced-skill", "nm-skill", "wt-skill", "git-skill", "wt2-skill", "wt-copy", "wt.md",
                     "-tmp-empty"):
            self.assertNotIn(name, every)
        self.assertIn("2 files)", n["skill alpha"])  # SKILL.md and notes.txt, not __pycache__
        self.assertEqual({k for k in n if k.startswith("memory (")}, {"memory (acme)", "memory (zeta)"})

    def test_suggested_moves_each_kind(self):
        acme, zeta = self.dev / "repos" / "acme", self.dev / "repos" / "zeta"
        put(acme / "CLAUDE.md", f"# acme\n\n{PARA}\n\n{PARA2}\n")
        put(zeta / "CLAUDE.md", "# zeta\nAlways run the focused   tests before a commit\nand write the result line into the "
                                "build notes file today.\n")
        put(acme / ".claude" / "rules" / "api.md", f"- {PARA2}\n")
        put(acme / ".claude" / "skills" / "dupe-a" / "SKILL.md", "---\nname: twin\ndescription: One.\n---\n")
        put(zeta / "skills" / "dupe-b" / "SKILL.md", "---\nname: twin\ndescription: Two.\n---\n")
        put(acme / ".claude" / "rules" / "big.md", "word " * 4001)
        zmem = self.home / ".claude" / "projects" / enc(zeta.resolve()) / "memory"
        put(zmem / "MEMORY.md", "- [Z](z.md)\n" + "- line\n" * 200)
        put(self.home / ".claude" / "projects" / enc(acme.resolve()) / "memory" / "stray.md",
            "---\nname: stray\ndescription: Not in the index.\n---\nbody\n")
        n = self.build()
        m = n["suggested moves"]
        self.assertIn("[[suggested moves]]", n["index"])
        for part in ("`~/Developer/repos/acme/CLAUDE.md` line 3", "`~/Developer/repos/zeta/CLAUDE.md` line 2",
                     "`~/Developer/repos/acme/CLAUDE.md` line 5", "`~/Developer/repos/acme/.claude/rules/api.md` line 1"):
            self.assertIn(part, m)
        self.assertLess(m.index("`~/Developer/repos/zeta/CLAUDE.md` line 2"),
                        m.index("`~/Developer/repos/acme/.claude/rules/api.md` line 1"))  # cross-project first
        twin = next(line for line in m.splitlines() if "twin" in line)
        self.assertIn("`~/Developer/repos/acme/.claude/skills/dupe-a/SKILL.md`", twin)
        self.assertIn("`~/Developer/repos/zeta/skills/dupe-b/SKILL.md`", twin)
        big = next(line for line in m.splitlines() if "big.md" in line)
        self.assertIn("`~/Developer/repos/acme/.claude/rules/big.md`", big)
        self.assertIn("20,005 characters", big)
        index = next(line for line in m.splitlines() if "MEMORY.md" in line and "201 lines" in line)
        self.assertIn(f"`~/.claude/projects/{enc(zeta.resolve())}/memory/MEMORY.md`", index)
        stray = next(line for line in m.splitlines() if "stray.md" in line)
        self.assertIn("[[memory (acme)]]", stray)
        entries = [line for line in m.splitlines() if line.startswith("- ")]
        self.assertEqual(len(entries), 6, m)
        for line in entries:
            self.assertEqual(line.count("Move:"), 1, line)
        self.assertNotIn("Nothing to flag", m)
        every = "\n".join(n.values())
        for quoted in ("focused tests before a commit", "whole cents", "word word"):
            self.assertNotIn(quoted, every)

    def test_suggested_moves_empty(self):
        m = self.build()["suggested moves"]
        self.assertIn("Nothing to flag", m)
        self.assertNotIn("Move:", m)

    def test_no_secrets_or_bodies_in_notes(self):
        hr = self.dev / "home"
        put(hr / "claude" / "skills" / "alpha" / "SKILL.md",
            "---\nname: alpha\ndescription: Alpha helper. Mail ann@example.com, call (208) 555-0147 or +1 208 555 0148, see "
            "https://example.com/x or www.example.net/y or shop.example.io\n---\nALPHA BODY CANARY\n")
        link(hr / "claude" / "rules" / "keys.md", self.home / ".claude" / ".credentials.json")
        opened = []
        real_open, real_os_open = builtins.open, os.open

        def spy(f, *a, **k):
            opened.append(str(f))
            return real_open(f, *a, **k)

        def spy_os(f, *a, **k):
            opened.append(str(f))
            return real_os_open(f, *a, **k)
        with mock.patch("builtins.open", spy), mock.patch("io.open", spy), mock.patch("os.open", spy_os):
            n = self.build()
        every = "\n".join(n.values())
        self.assertNotIn("CANARY", every)
        for contact in ("ann@example.com", "555-0147", "555 0148", "example.com", "example.net", "example.io"):
            self.assertNotIn(contact, every)
        self.assertIn("Alpha helper. Mail [removed], call [removed] or [removed], see [removed] or [removed] or "
                      "[removed]", n["skill alpha"])
        self.assertIn("  - PreToolUse: `~/.claude/hooks/guard.py`", n["home repo"])
        self.assertNotIn("EVENT", every)  # a hooks key that is not an event name is never copied
        acme =n["acme"].split("## Settings", 1)[1]  # a registered project's own settings, under its note
        self.assertIn("`~/Developer/repos/acme/.claude/settings.json`", acme)
        self.assertIn("  - PostToolUse: `$CLAUDE_PROJECT_DIR/.claude/hooks/lint.sh`", acme)
        self.assertIn("`~/Developer/repos/acme/.claude/settings.local.json`", acme)
        names = {Path(f).name for f in opened}
        self.assertIn("SKILL.md", names)  # the spy sees the files the map does read
        for name in (".env", ".credentials.json", ".claude.json", "mcp-secret", "mcp-public-url"):
            self.assertNotIn(name, names)
        self.assertFalse([f for f in opened if f.endswith("keys.md")])

    def test_write_is_rerunnable_and_keeps_user_files(self):
        before = self.snapshot()
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.snapshot(), before)  # nothing outside the output folder changed
        notes = self.build()
        self.assertEqual({p.name for p in self.out.glob("*.md")}, {f"{k}.md" for k in notes})
        self.assertEqual((self.out / "index.md").read_text(), notes["index"])
        put(self.out / "my notes.md", "mine\n")
        put(self.out / ".obsidian" / "app.json", "{}\n")
        self.registry.write_text(json.dumps([str(self.dev / "repos" / "acme"), str(self.dev / "repos" / "newproj")]))
        (self.dev / "repos" / "newproj").mkdir()
        put(self.out / "newproj.md", "my own note\n")
        victim, mine = put(self.root / "victim.md", "keep\n"), put(self.root / "mine.txt", "mine\n")
        put(self.out / "sub" / "x.md", "keep\n")
        manifest = self.out / ".claude-map-manifest.json"
        manifest.write_text(json.dumps(json.loads(manifest.read_text()) + ["../victim.md", "sub/x.md", "/etc/x.md"]))
        (self.out / "agents.md").unlink()
        (self.out / "agents.md").mkdir()  # a folder where a note was
        for name in ("skills.md", "memory (zeta).md"):  # a link where a live note and a stale note were
            (self.out / name).unlink()
            (self.out / name).symlink_to(mine)
        stamp = (self.out / "skill alpha.md").stat().st_mtime_ns
        before = self.snapshot()
        r = self.run_script()
        self.assertNotEqual(r.returncode, 0)
        for name in ("newproj.md", "agents.md", "skills.md"):
            self.assertIn(f"refused {name}", r.stderr)
        self.assertNotIn("memory (zeta).md", r.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((victim.read_text(), (self.out / "sub" / "x.md").read_text(), mine.read_text()),
                         ("keep\n", "keep\n", "mine\n"))
        self.assertTrue((self.out / "agents.md").is_dir())
        self.assertEqual([os.readlink(self.out / n) for n in ("skills.md", "memory (zeta).md")], [str(mine)] * 2)
        self.assertEqual((self.out / "newproj.md").read_text(), "my own note\n")
        self.assertEqual((self.out / "my notes.md").read_text(), "mine\n")
        self.assertEqual((self.out / ".obsidian" / "app.json").read_text(), "{}\n")
        self.assertFalse((self.out / "zeta.md").exists())  # written by the first run, stale now
        self.assertNotIn("[[zeta]]", (self.out / "index.md").read_text())
        self.assertEqual((self.out / "skill alpha.md").stat().st_mtime_ns, stamp)  # unchanged, so not rewritten
        self.assertEqual({p.name for p in self.out.glob("*.md")},
                         {f"{k}.md" for k in self.build()} | {"my notes.md", "memory (zeta).md"})

    def test_refuses_output_inside_git(self):
        repo = self.root / "repo"
        (repo / ".git").mkdir(parents=True)
        r = self.run_script("--out", str(repo / "sub" / "map"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("git work tree", r.stderr)
        self.assertFalse((repo / "sub").exists())
        worktree = self.root / "wt"
        put(worktree / ".git", "gitdir: elsewhere\n")
        with self.assertRaises(SystemExit):
            claude_map.write({"index": "# index\n"}, worktree / "map")
        self.assertEqual([p.name for p in worktree.iterdir()], [".git"])
        (repo / "inner").mkdir()
        link(self.root / "into-repo", repo / "inner")  # a link from outside git to a folder inside it
        for out in (self.root / "into-repo", self.root / "into-repo" / "map"):
            r = self.run_script("--out", str(out))
            self.assertNotEqual(r.returncode, 0, out)
            self.assertIn("git work tree", r.stderr)
            self.assertEqual(list((repo / "inner").iterdir()), [], out)

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_bad_sources_do_not_stop_build(self):
        hr, acme = self.dev / "home", self.dev / "repos" / "acme"
        put(hr / "claude" / "settings.json", "{not json")
        put(self.home / ".claude" / "settings.local.json",
            json.dumps({"hooks": {"Stop": [{"hooks": 5}, 7, {"hooks": [{"command": 9}]}], "PreToolUse": "x"}}))
        put(acme / "CLAUDE.md", b"# acme\n\xff\xfe bad \x80 bytes\n")
        put(hr / "claude" / "skills" / "bare" / "SKILL.md", "---\nname: bare\n---\nno description here\n")
        put(hr / "claude" / "skills" / "open" / "SKILL.md", "---\nname: open\ndescription: NEVER CLOSED\n")
        put(hr / "claude" / "agents" / "odd.md", "no frontmatter at all\n")
        link(hr / "claude" / "rules" / "loop-a.md", hr / "claude" / "rules" / "loop-b.md")
        link(hr / "claude" / "rules" / "loop-b.md", hr / "claude" / "rules" / "loop-a.md")
        for p in (acme / ".claude" / "rules" / "api.md", acme / ".claude" / "skills", self.home / ".claude" / "projects"):
            p.chmod(0)
            self.addCleanup(p.chmod, 0o755)
        n = self.build()
        self.assertIn("[[acme]]", n["index"])
        self.assertIn("CLAUDE.md (acme)", n)
        self.assertIn("api.md (acme claude rules)", n)
        self.assertIn("could not be read as JSON", n["home repo"])
        self.assertIn("  - Stop: no script file", n["claude home"])
        self.assertIn("  - PreToolUse: no script file", n["claude home"])
        self.assertIn("[[skill bare]]", n["skills"])
        self.assertIn("[[skill open]]", n["skills"])
        self.assertIn("**odd**", n["agents"])
        broken = n["index"].split("## Broken links", 1)[1]
        for way in ("~/Developer/home/claude/rules/loop-a.md", "~/Developer/home/claude/skills/dead"):
            self.assertIn(f"`{way}`", broken)
        self.assertNotIn("NEVER CLOSED", "\n".join(n.values()))
        self.assertFalse([k for k in n if k.startswith("memory (")])
        for text in (b"[not json", b'{"a": 1}', b"\xff[", json.dumps([1, None, "relative/x", "/no\u0000pe", str(acme)])):
            put(self.registry, text)
            n = self.build()
            self.assertIn("[[home repo]]", n["index"])
        projects = n["index"].split("## Projects", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(projects.strip(), "- [[acme]]: `~/Developer/repos/acme`")
        n = claude_map.build(self.root / "nobody")  # a home with nothing in it
        self.assertIn("[[suggested moves]]", n["index"])

    def test_concurrent_writes_are_locked(self):
        self.out.mkdir()
        notes = {"index": "# index\n", "a": "# a\n"}
        entered, result = threading.Event(), []
        real_flock = fcntl.flock

        def spy_flock(fd, op):
            entered.set()
            return real_flock(fd, op)

        def run():
            try:
                result.append(claude_map.write(notes, self.out))
            except BaseException as e:  # noqa: BLE001 - reported by the assert below
                result.append(e)
        held = open(self.out / ".claude-map.lock", "a")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX)  # another run holds the folder
        with mock.patch.object(fcntl, "flock", spy_flock):
            t = threading.Thread(target=run, daemon=True)
            t.start()
            self.assertTrue(entered.wait(30), "write() never took the folder's lock")
            self.assertEqual(list(self.out.glob("*.md")), [])  # it waits for the other run
            held.close()
            t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(result, [[]])
        self.assertEqual(sorted(p.name for p in self.out.glob("*.md")), ["a.md", "index.md"])
        replaced, opened = [], []
        real_replace, real_open = os.replace, builtins.open

        def spy_replace(src, dst, *a, **k):
            replaced.append((Path(src), Path(dst)))
            return real_replace(src, dst, *a, **k)

        def spy_open(f, mode="r", *a, **k):
            opened.append((str(f), mode))
            return real_open(f, mode, *a, **k)
        notes = {"index": "# index, changed\n", "a": "# a, changed\n"}
        with mock.patch("os.replace", spy_replace), mock.patch("builtins.open", spy_open), mock.patch("io.open", spy_open):
            claude_map.write(notes, self.out)
        self.assertEqual({d.name for _s, d in replaced} & {"index.md", "a.md"}, {"index.md", "a.md"})
        for src, dst in replaced:
            self.assertEqual(src.parent, dst.parent)
            self.assertTrue(src.name.startswith(dst.name + ".") and src.name.endswith(".tmp"), src)
        self.assertEqual([f for f, mode in opened if f.endswith(".md") and set(mode) & set("wax+")], [])
        self.assertEqual((self.out / "a.md").read_text(), "# a, changed\n")
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.endswith(".tmp")], [])

    def test_interrupted_write_is_not_refused_later(self):
        notes = {"index": "# index\n", "a": "# a\n", "b": "# b\n"}
        real_replace = claude_map.replace

        def failing(path, text):
            if path.name == "b.md":  # the disk fills up on the second note's turn
                raise OSError(28, "No space left on device")
            return real_replace(path, text)
        with mock.patch.object(claude_map, "replace", failing), self.assertRaises(OSError):
            claude_map.write(notes, self.out)
        self.assertTrue((self.out / "a.md").is_file())  # written before the failure
        self.assertEqual(claude_map.write(notes, self.out), [])
        self.assertEqual({p.name: p.read_text() for p in self.out.glob("*.md")},
                         {"index.md": "# index\n", "a.md": "# a\n", "b.md": "# b\n"})
        self.assertEqual(claude_map.write({"index": "# index\n"}, self.out), [])
        self.assertEqual([p.name for p in self.out.glob("*.md")], ["index.md"])  # a and b were ours, so removed

    def test_nested_rules_listed_in_scan_and_claude_home(self):
        rules = self.dev / "home" / "claude" / "rules"
        put(rules / "web" / "forms.md", "FORMS\n")
        put(rules / "web" / "data.txt", "x\n")
        put(rules / ".hidden" / "secret.md", "x\n")
        n = self.build()
        self.assertIn("[[forms.md (home repo claude rules web)]]", n["claude home"])
        self.assertIn("forms.md (home repo claude rules web)", n)
        self.assertNotIn("data.txt", "\n".join(n))
        self.assertNotIn("secret.md", "\n".join(n))

    def test_nested_rules_listed_in_linked_in_section(self):
        rules = self.dev / "home" / "claude" / "rules"
        put(self.dev / "repos" / "acme" / ".claude" / "rules" / "ext.md", "ext\n")
        link(rules / "web" / "ext.md", self.dev / "repos" / "acme" / ".claude" / "rules" / "ext.md")
        n = self.build()
        self.assertIn("Rules linked in from elsewhere", n["home repo"])
        section = n["home repo"].split("Rules linked in from elsewhere", 1)[1]
        self.assertIn(", from [[acme]]", section)
        self.assertEqual(len(re.findall(r"ext\.md", n["claude home"])), 1)

    def test_nested_rules_listed_for_projects_and_links_resolve(self):
        put(self.dev / "repos" / "acme" / ".claude" / "rules" / "deep" / "er" / "nested-api.md", "x\n")
        put(self.dev / "repos" / ".claude" / "rules" / "web" / "nested-shared.md", "x\n")
        n = self.build()
        text = "\n".join(n)
        self.assertIn("nested-api.md", text)
        self.assertIn("nested-shared.md", text)
        linked = set()
        for name, body in n.items():
            for target in LINK.findall(body):
                self.assertIn(target, n, f"{name} links to a note that does not exist: {target}")
                if target != name:
                    linked.add(target)
        self.assertEqual(set(n) - linked - {"index"}, set())

    def test_nested_rules_symlink_listed_once(self):
        rules = self.dev / "home" / "claude" / "rules"
        put(rules / "web" / "forms.md", "FORMS\n")
        link(rules / "other" / "again.md", rules / "web" / "forms.md")
        n = self.build()
        self.assertEqual(len([k for k in n if k.startswith(("forms.md", "again.md"))]), 1)

    def test_stale_note_removed_after_interrupted_rerun(self):
        notes = {"index": "# index\n", "a": "# a\n", "b": "# b\n"}
        real_replace = claude_map.replace

        def failing(path, text):
            if path.name == "b.md":
                raise OSError(28, "No space left on device")
            return real_replace(path, text)
        with mock.patch.object(claude_map, "replace", failing), self.assertRaises(OSError):
            claude_map.write(notes, self.out)
        claude_map.write(notes, self.out)
        claude_map.write({"index": "# index\n", "b": "# b2\n"}, self.out)
        self.assertEqual({p.name: p.read_text() for p in self.out.glob("*.md")},
                         {"index.md": "# index\n", "b.md": "# b2\n"})
        self.assertEqual(sorted(json.loads((self.out / claude_map.MANIFEST).read_text())), ["b.md", "index.md"])

    def test_project_scrum_map_gets_no_section(self):
        put(self.dev / "repos" / "acme" / ".claude" / "scrum-map.md", "# PROJECT MAP CANARY\n")
        n = self.build()
        self.assertNotIn("PROJECT MAP CANARY", "\n".join(n.values()))
        self.assertNotIn("acme/.claude/scrum-map.md", "\n".join(n.values()))
        self.assertIn("## Scrum map", n["home repo"])

    def test_long_note_is_split(self):
        self.assertEqual(claude_map.MAP_MAX, claude_map.mcp_bridge.MAP_MAX)  # the connector's cap, so it never cuts
        for i in range(40):
            put(self.dev / "home" / "claude" / "skills" / f"s{i:02d}" / "SKILL.md",
                f"---\nname: s{i:02d}\ndescription: {'Helps with a made-up chore. ' * 11}\n---\n")
        for i in range(60):  # `~/.claude/rules` links all 60 on one line, longer than a 2000-character part
            put(self.dev / "home" / "claude" / "rules" / f"r{i:02d}.md", "x\n")
        for cap in (2000, 400):
            with mock.patch.object(claude_map, "MAP_MAX", cap):
                n = self.build()
            for name, text in n.items():
                self.assertLessEqual(len(text), cap, name)
                self.assertEqual(text.count("[["), text.count("]]"), name)  # no link broken across parts
                for target in LINK.findall(text):
                    self.assertIn(target, n, f"{name} links to a note that does not exist: {target}")
            self.assertIn("skills part 2", n)
            self.assertIn("[[skills part 2]]", n["skills"])
            self.assertIn("[[skills]]", n["skills part 2"])
            self.assertTrue(n["skills part 2"].startswith("# skills part 2\n"))
            parts = "\n".join(t for k, t in n.items() if k == "skills" or k.startswith("skills part "))
            for i in range(40):
                self.assertIn(f"[[skill s{i:02d}]]", parts)
            if cap == 2000:  # lines fit, so each description (cut to DESCRIPTION_MAX) is kept whole
                self.assertEqual(parts.count("Helps with a made-up chore."), 40 * 10)
            home = "\n".join(t for k, t in n.items() if k == "claude home" or k.startswith("claude home part "))
            for i in range(60):
                self.assertIn(f"[[r{i:02d}.md (home repo claude rules)]]", home)
        n = self.build()
        self.assertNotIn("skills part 2", n)

    def test_what_lives_where_note_is_linked_from_index(self):
        n = self.build()
        self.assertIn("- [[what lives where]]: ", n["index"])
        note = n["what lives where"]
        self.assertEqual(claude_map.mcp_bridge.map_note("what lives where"), note)  # scrum_map with that note
        mine, botwork = note.split("## botwork", 1)
        for phrase in ("Short facts and preferences go to a memory note", "`memory_save`", "`take_note`",
                       "Shop, pricing, business and code knowledge goes to the matching repo or skill `.md`",
                       "`scrum_add` as `Lane: simple — knowledge save`", "never hand edited in a scrum repo",
                       "Rules go in CLAUDE.md, a rules file or a skill",
                       "Secrets are never saved in any note or in chat memory",
                       "claude.ai memory holds only what a chat needs to find things, as pointers to these places",
                       "On a conflict the local file wins"):
            self.assertIn(phrase, mine)
        for phrase in ("`~/ClaudeProjects/knowledge.md`", "each project's `knowledge.md`",
                       "the botwork template and `deploy.sh`",
                       "without overwriting their `knowledge.md`, `backlog.md` or `jobs/`",
                       "- Local: more powerful and portable, but needs a computer awake and Trevor's support.",
                       "- App only: no setup, but limited memory, no structure from Trevor, no autonomy.",
                       "The botwork connector is not built yet"):
            self.assertIn(phrase, botwork)

    def test_chat_topic_files_listed_under_home_repo(self):
        """Job 3271: each .md in the home repo's claude/topics has a note under Chat topic files; no folder, no section."""
        n = self.build()  # make_home has no topics folder
        self.assertNotIn("## Chat topic files", n["home repo"])
        topics = self.dev / "home" / "claude" / "topics"
        put(topics / "routing.md", "route\n")
        put(topics / "lanes.md", "lanes\n")
        put(topics / "notes.txt", "not a topic\n")
        (topics / "old.md").mkdir()
        n = self.build()
        section = n["home repo"].split("## Chat topic files\n", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(section.strip().splitlines(), ["- [[lanes.md (home repo claude topics)]]",
                                                        "- [[routing.md (home repo claude topics)]]"])
        for name in ("lanes.md (home repo claude topics)", "routing.md (home repo claude topics)"):
            self.assertIn("A chat opens it when the home `CLAUDE.md` index says.", n[name])
            self.assertNotIn("Claude Code loads", n[name])
        self.assertIn("A chat rule goes in its `claude/topics/` file.", n["what lives where"])


if __name__ == "__main__":
    unittest.main()
