"""notes.py: what a Claude app chat may search, read and save through the connector, on a made-up home in a temp
folder with a temp SCRUM_REGISTRY (never the real memory folder or notes)."""
import builtins, json, os, re, sys, tempfile, threading, unittest  # noqa: E401
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills" / "trevskills-scrum"))
import mcp_bridge  # noqa: E402
import notes  # noqa: E402

MEM = "~/.claude/projects/{}/memory"


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)


def enc(path):
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


class NotesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = h = self.root / "home"
        self.mem_name = enc(h / "Developer" / "home")
        self.mem = h / ".claude" / "projects" / self.mem_name / "memory"
        self.mem_shown = MEM.format(self.mem_name)
        hr, repos = h / "Developer" / "home", h / "Developer" / "repos"
        self.acme = acme = repos / "acme"
        put(self.mem / "MEMORY.md", "- [Rounding pref](rounding-pref.md) — how Trevor likes quotes rounded\n")
        put(self.mem / "rounding-pref.md", "---\nname: rounding-pref\ndescription: how Trevor likes quotes rounded\n"
                                          "metadata:\n  type: feedback\n---\n\nRound zebra quotes up.\n")
        put(hr / "CLAUDE.md", "# Home\nzebra home rules\n")
        put(hr / "claude" / "rules" / "style.md", "zebra style\n")
        put(hr / "claude" / "scrum-map.md", "# map\nzebra map\n")
        put(hr / "repos" / "CLAUDE.md", "zebra repos\n")
        put(hr / "other" / "loose.md", "zebra not a root\n")
        link(h / ".claude" / "scrum-map.md", hr / "claude" / "scrum-map.md")
        put(acme / "skills" / "alpha" / "SKILL.md", "---\nname: alpha\n---\nzebra skill\n")
        put(acme / "skills" / "alpha" / "lanes" / "one.md", "zebra lane\n")
        link(h / ".claude" / "skills" / "alpha", acme / "skills" / "alpha")
        put(repos / ".claude" / "rules" / "naming.md", "zebra naming\n")
        for name in ("CLAUDE.md", "AGENTS.md", "README.md"):
            put(acme / name, f"# {name}\nzebra {name}\n")
        put(acme / ".claude" / "rules" / "api.md", "zebra api\n")
        put(acme / "docs" / "logic" / "pricing.md", "zebra pricing one\nplain\nzebra pricing two\nzebra three\n"
                                                    "zebra four\nzebra five\n")
        put(acme / "agents" / "helper.md", "zebra agent\n")
        put(acme / "src" / "inside.md", "zebra source folder\n")
        put(acme / "scrum" / "backlog.md", "zebra backlog\n")
        self.job = put(acme / "scrum" / "jobs" / "001-a" / "spec.md", "zebra job spec\n")
        link(acme / "docs" / "job-link.md", self.job)
        self.outside = put(self.root / "outside" / "private.md", "zebra outside every root\n")
        link(acme / "docs" / "outside-link.md", self.outside)
        put(acme / ".env", "zebra=1\n")
        put(acme / "docs" / "config.txt", "zebra text file\n")
        put(acme / ".claude" / "worktrees" / "wt" / "CLAUDE.md", "zebra worktree copy\n")
        registry = put(self.root / "projects.json", json.dumps([str(acme), str(repos / "gone")]))
        env = mock.patch.dict(os.environ, {"HOME": str(h), "SCRUM_REGISTRY": str(registry)})
        env.start()
        self.addCleanup(env.stop)

    def test_notes_search_finds_memory_repo_docs_and_skills(self):
        found = {r["path"]: r["lines"] for r in notes.search("zebra")}
        self.assertEqual(set(found), {
            f"{self.mem_shown}/rounding-pref.md", "~/Developer/home/CLAUDE.md", "~/Developer/home/claude/rules/style.md",
            "~/Developer/home/claude/scrum-map.md", "~/Developer/home/repos/CLAUDE.md",
            "~/.claude/skills/alpha/SKILL.md", "~/.claude/skills/alpha/lanes/one.md",
            "~/Developer/repos/.claude/rules/naming.md", "~/Developer/repos/acme/CLAUDE.md",
            "~/Developer/repos/acme/AGENTS.md", "~/Developer/repos/acme/README.md",
            "~/Developer/repos/acme/.claude/rules/api.md", "~/Developer/repos/acme/docs/logic/pricing.md",
            "~/Developer/repos/acme/agents/helper.md"})
        self.assertEqual(found["~/Developer/repos/acme/docs/logic/pricing.md"],
                         ["zebra pricing one", "zebra pricing two", "zebra three"])
        self.assertEqual(found["~/Developer/repos/.claude/rules/naming.md"], ["zebra naming"])
        self.assertEqual([r["path"] for r in notes.search("zebra pricing")],
                         ["~/Developer/repos/acme/docs/logic/pricing.md"])  # every word of a 2-word query
        for i in range(25):
            put(self.acme / "docs" / "many" / f"n{i:02}.md", "quokka\n")
        self.assertEqual(len(notes.search("quokka")), 20)
        with self.assertRaises(mcp_bridge.ToolError):
            notes.search("the a")


if __name__ == "__main__":
    unittest.main()
