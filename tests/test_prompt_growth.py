import os, subprocess, sys, tempfile, unittest
from pathlib import Path

os.environ["SCRUM_MUTE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import board  # noqa: E402
import serve  # noqa: E402

LANE = "skills/trevskills-scrum/lanes/x.md"


class PromptGrowthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wt = Path(self.tmp.name) / "wt"
        self.jd = Path(self.tmp.name) / "job"
        self.jd.mkdir()
        self.wt.mkdir()

    def git(self, *a):
        subprocess.run(["git", "-C", str(self.wt), "-c", "user.email=a@b", "-c", "user.name=t", *a], check=True, capture_output=True)

    def write(self, rel, n):
        p = self.wt / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x" * n)

    def run_case(self, rel, before, after, feature=""):
        self.git("init", "-q", "-b", "main")
        if before is not None:
            self.write(rel, before)
        self.write("README.md", 1)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-qb", "branch")
        self.write(rel, after)
        self.git("add", "-A")
        self.git("commit", "-qm", "change")
        (self.jd / "feature.md").write_text(feature)
        return board.prompt_growth_refusal(self.jd, {"worktree": str(self.wt), "base": "main"})

    def test_over_cap_grows_fails(self):
        msg = self.run_case(LANE, 30000, 30001)
        self.assertIn(LANE, msg)
        self.assertIn("30,000", msg)
        self.assertIn("30,001", msg)
        self.assertIn("merge the new rule into the line it overlaps or cut the line it supersedes", msg)

    def test_over_cap_shrinks_passes(self):
        self.assertIsNone(self.run_case(LANE, 30000, 29000))

    def test_under_cap_crossing_fails(self):
        self.assertIn("25,001", self.run_case("agents/a.md", 24990, 25001))

    def test_under_cap_staying_under_passes(self):
        self.assertIsNone(self.run_case("agents/a.md", 100, 25000))

    def test_prompt_growth_line_passes(self):
        fb = f"# T\nPrompt growth: {LANE} — chat asked for it\n\n## Spec\n"
        self.assertIsNone(self.run_case(LANE, 30000, 30500, fb))

    def test_prompt_growth_line_below_heading_does_not_pass(self):
        fb = f"# T\n\n## Spec\nPrompt growth: {LANE} — x\n"
        self.assertIsNotNone(self.run_case(LANE, 30000, 30500, fb))

    def test_file_outside_globs_passes(self):
        self.assertIsNone(self.run_case("docs/big.md", 30000, 40000))

    def test_new_file_over_cap_fails(self):
        self.assertIn("0 bytes", self.run_case("agents/new.md", None, 26000))

    def test_rename_into_prompt_dir_and_grow_fails(self):
        self.git("init", "-q", "-b", "main")
        self.write("docs/old.md", 30000)
        self.write("README.md", 1)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-qb", "branch")
        (self.wt / "skills/trevskills-scrum/lanes").mkdir(parents=True)
        self.git("mv", "docs/old.md", "skills/trevskills-scrum/lanes/old.md")
        self.write("skills/trevskills-scrum/lanes/old.md", 30001)
        self.git("add", "-A")
        self.git("commit", "-qm", "rename and grow")
        (self.jd / "feature.md").write_text("")
        msg = board.prompt_growth_refusal(self.jd, {"worktree": str(self.wt), "base": "main"})
        self.assertIn("skills/trevskills-scrum/lanes/old.md", msg)

    def test_no_worktree_never_blocks(self):
        self.assertIsNone(board.prompt_growth_refusal(self.jd, {"worktree": None, "base": None}))

    def test_git_failure_never_blocks(self):
        self.assertIsNone(board.prompt_growth_refusal(self.jd, {"worktree": str(self.wt), "base": "main"}))

    def test_shared_size_rule(self):
        self.assertTrue(serve.prompt_growth_refused(25001, 25002))
        self.assertFalse(serve.prompt_growth_refused(25001, 25001))
        self.assertTrue(serve.prompt_growth_refused(25000, 25001))
        self.assertFalse(serve.prompt_growth_refused(25000, 25000))


if __name__ == "__main__":
    unittest.main()


class BuildCriteriaPromptGrowthTest(PromptGrowthTest):
    """cmd_build_criteria lists prompt growth in missing, so the Check gate fails round 1 before any reviewer (job 2788)."""

    def criteria(self, feature=""):
        self.git("init", "-q", "-b", "main")
        self.write("agents/a.md", 30000)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-qb", "branch")
        self.write("agents/a.md", 30001)
        self.git("add", "-A")
        self.git("commit", "-qm", "grow")
        root = Path(self.tmp.name) / "scrum"
        job = board.cmd_new(root, "Growth")
        board.cmd_set(root, job, [f"worktree={self.wt}", "base=main"])
        (root / "jobs" / job / "feature.md").write_text(feature)
        return board.cmd_build_criteria(root, job)

    def test_growing_over_cap_file_is_missing(self):
        missing = self.criteria()["missing"]
        self.assertEqual([m["n"] for m in missing], ["prompt growth"])
        self.assertIn("agents/a.md", missing[0]["why"])

    def test_prompt_growth_line_leaves_missing_empty(self):
        self.assertEqual(self.criteria("# T\nPrompt growth: agents/a.md \u2014 chat asked\n\n## Spec\n"), {"missing": []})
