"""Job 1649 repro: a simple session runs in the orchestrator's own session, whose cwd is the main checkout ($REPO),
and lanes/simple.md never says every edit path is under $WT or what to do when $WT is missing. onewitharts job 2202's
session left an uncommitted docs/logic/file-storage.md edit in the main checkout that blocked 7 merges."""
import unittest
from pathlib import Path

SIMPLE = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum" / "lanes" / "simple.md"


class SimpleWorktreeOnlyEdits(unittest.TestCase):
    def setUp(self):
        self.text = SIMPLE.read_text()

    def test_every_edit_path_is_under_wt_never_repo(self):
        self.assertIn("Every edit of the target repo uses a path under `$WT/`, never `$REPO`", self.text)

    def test_missing_worktree_asks_and_never_falls_back_to_repo(self):
        self.assertIn('git -C "$WT" rev-parse --is-inside-work-tree', self.text)
        self.assertIn("never fall back to editing `$REPO`", self.text)

    def test_runs_on_main_is_the_machine_not_the_checkout(self):
        self.assertIn("`Runs on: main` names the machine, never the checkout", self.text)
        self.assertIn("still runs step 1", self.text)
        self.assertIn('git -C "$REPO" diff HEAD -- <named paths> | git -C "$WT" apply', self.text)
        self.assertIn("commits on `scrum/$ID`", self.text)
        self.assertIn("never commits or pushes on `$DEFAULT`", self.text)
        self.assertIn("never runs or offers a script or `shell:` option that does", self.text)
        self.assertIn("left for Merge's main-heal", self.text)


if __name__ == "__main__":
    unittest.main()
