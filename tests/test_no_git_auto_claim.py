"""Job 1750: in a `- Git: none` project an automatic claim takes only `Kind: knowledge` items."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
tempfile.tempdir = os.path.realpath(tempfile.gettempdir())
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")

import board  # noqa: E402
import serve  # noqa: E402

EDIT = "Kind: edit-reel. Cut the intro"
PLAIN = "Unmarked item"
KNOW = "Kind: knowledge. Note the transcript"


class NoGitAutoClaimTest(unittest.TestCase):
    def setUp(self):
        # an empty registry keeps finish_first off this Mac's real projects' live jobs (the shop Mac returned none)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": os.path.join(tmp.name, "projects.json")})
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, git_none, items):
        root = Path(tempfile.mkdtemp()) / "scrum"
        (root / "jobs").mkdir(parents=True)
        (root / "project.md").write_text("# P\n" + ("- Git: none\n" if git_none else ""))
        (root / "backlog.md").write_text("# Backlog\n" + "".join(f"- [ ] {t}\n" for t in items))
        (root / "board.json").write_text(json.dumps({"jobs": []}))
        return root

    def test_helper(self):
        none, git = self.make(True, []), self.make(False, [])
        self.assertFalse(board.auto_claim_ok(none, EDIT))
        self.assertFalse(board.auto_claim_ok(none, PLAIN))
        self.assertFalse(board.auto_claim_ok(none, "Kind: knowledgeable stuff"))
        for text in (KNOW, "Kind: knowledge", "Kind: knowledge Note it"):
            self.assertTrue(board.auto_claim_ok(none, text), text)
        for text in (EDIT, PLAIN, KNOW):
            self.assertTrue(board.auto_claim_ok(git, text), text)
        self.assertTrue(board.auto_claim_ok(none, EDIT + ". Go: Trevor 2026-12-05"))
        self.assertFalse(board.auto_claim_ok(none, EDIT + ". Go: Trevorish"))

    def test_project_idle_false_for_only_edit_item(self):
        self.assertFalse(board._project_idle(self.make(True, [EDIT]), {"jobs": []}))
        self.assertTrue(board._project_idle(self.make(True, [EDIT, KNOW]), {"jobs": []}))
        self.assertTrue(board._project_idle(self.make(False, [EDIT]), {"jobs": []}))

    def test_next_auto_skips_edit_and_takes_knowledge(self):
        root = self.make(True, [EDIT, PLAIN, KNOW])
        self.assertEqual(board.cmd_next(root)["feature"], KNOW)
        self.assertIsNone(board.cmd_next(root)["id"])

    def test_next_index_claims_edit(self):
        root = self.make(True, [EDIT, KNOW])
        self.assertEqual(board.cmd_next(root, 0)["feature"], EDIT)

    def test_next_git_root_claims_first(self):
        root = self.make(False, [EDIT, KNOW])
        self.assertEqual(board.cmd_next(root)["feature"], EDIT)

    def test_runall_children_only_knowledge(self):
        root = self.make(True, [EDIT, PLAIN, KNOW])
        res = board.cmd_runall_start(root)
        self.assertEqual(len(res["children"]), 1)
        text = (root / "backlog.md").read_text()
        self.assertIn(f"- [ ] {EDIT}", text)
        self.assertIn(f"- [ ] {PLAIN}", text)

    def test_runall_only_edit_items_starts_nothing(self):
        root = self.make(True, [EDIT, PLAIN])
        self.assertIsNone(board.cmd_runall_start(root)["id"])

    def test_claimable_count(self):
        self.assertEqual(serve.claimable_count(self.make(True, [EDIT, PLAIN])), 0)
        self.assertEqual(serve.claimable_count(self.make(True, [EDIT, KNOW])), 1)
        self.assertEqual(serve.claimable_count(self.make(False, [EDIT, PLAIN, KNOW])), 3)


if __name__ == "__main__":
    unittest.main()
