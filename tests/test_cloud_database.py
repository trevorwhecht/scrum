"""Job 3535: a project.md with `- Cloud database: none`, `- Cloud test:` and `- Home test:` lets the API cloud runner
take a docker project, and its returned jobs merge only past a home test on this Mac. Every command here is a harmless
shell line in a temp folder: no test reaches the network, docker, `gh` or a real board."""
import json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ["SCRUM_MUTE"] = "1"

import board  # noqa: E402

DOCKER = "# Project\n- Test: npm test\n- Notes: the local database is a docker container\n"
LINES = "- Cloud database: none\n- Cloud test: npm test -- --ci\n- Home test: npm run test:leak\n"


class CloudDatabaseBase(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.repo = self.base / "shopapp"
        self.root = self.repo / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        self.profile(DOCKER + LINES)
        self.write_board()

    def profile(self, text):
        (self.root / "project.md").write_text(text)

    def write_board(self, *jobs):
        (self.root / "board.json").write_text(json.dumps({"jobs": [{"title": "t", "reason": None, **j} for j in jobs]}))

    def job(self, job_id="001-a"):
        return board.find(board.read_board(self.root), job_id)


class CloudDatabaseProjectTest(CloudDatabaseBase):
    def test_cloud_database_opt_in(self):
        self.assertIs(board.shop_project_excluded(self.root, offload=True), False)
        self.assertEqual(board.cloud_database(self.root),
                         {"test": "npm test -- --ci", "home_test": "npm run test:leak", "build": None})
        self.assertIs(board.shop_project_excluded(self.root, shop=True), True, "the shop answers as before")
        self.assertIs(board.shop_project_excluded(self.root, shop=True, offload=True), True)
        self.assertIs(board.shop_project_excluded(self.root), True)
        self.profile(DOCKER + LINES + "- Cloud build: `npm run build`\n")
        self.assertEqual(board.cloud_database(self.root)["build"], "npm run build")
        for line in ("- Base branch: dev\n", "- Git: none\n", "- Runs on: main\n"):
            with self.subTest(line=line):
                self.profile(DOCKER + LINES + line)
                self.assertIs(board.shop_project_excluded(self.root, offload=True), True)

    def test_cloud_database_partial_lines_stay_refused(self):
        database, test, home = LINES.splitlines(keepends=True)
        for gone, instead in ((database, ""), (database, "- Cloud database: tunnel 5434\n"),
                              (test, ""), (test, "- Cloud test:\n"), (home, ""), (home, "- Home test:  \n")):
            with self.subTest(gone=gone, instead=instead):
                self.profile(DOCKER + LINES.replace(gone, instead))
                self.assertIs(board.shop_project_excluded(self.root, offload=True), True)
                self.assertIsNone(board.cloud_database(self.root))
        (self.root / "project.md").unlink()
        self.assertIsNone(board.cloud_database(self.root))

    def test_cloud_claim_dispatch_refuses_cloud_database(self):
        backlog = "# Backlog\n- [ ] Fix the widget\n"
        (self.root / "backlog.md").write_text(backlog)
        (self.root / "backlog-specs").mkdir()
        board.spec_path(self.root, "Fix the widget").write_text("# Spec\n\n## Likely files\n- `src/a.py`\n")
        with self.assertRaises(SystemExit) as e:
            board.cmd_cloud_claim(self.root, 1)
        self.assertEqual(str(e.exception), "no route: a Cloud database project takes the API route only")
        self.assertEqual((self.root / "backlog.md").read_text(), backlog)
        self.assertEqual(board.read_board(self.root)["jobs"], [])
        self.assertEqual(len(board.cmd_cloud_claim(self.root, 1, plain=True)["claimed"]), 1, "the offload still claims")

    def test_cloud_needs_home_reasons(self):
        for text, why in (("Fix prisma/seed.ts", "names prisma/"), ("Edit Schema.Prisma", "names schema.prisma"),
                          ("One MIGRATION", "names migration"), ("Then migrate it", "names migrate"),
                          ("Fix E2E/cart.spec.ts", "names e2e/"), ("x\n# Spec\nUI surface: Yes\n", "UI surface: yes"),
                          ("x\n## Likely files\n- src/a.ts\n- src/b.CSS\n", "lists a .css file"),
                          ("x\n## Likely files\n- `public/b.html`\n", "lists a .html file"),
                          ("x\n## Likely files\n- `src/[id]/page.tsx`\n", "lists a .tsx file"),
                          ("Reword page.tsx wording\nUI surface: no\n\n## Likely files\n- `src/a.ts`\n\n## Notes\nnot b.tsx\n", None),
                          ("Fix the immigrant e2e note", None)):
            with self.subTest(text=text):
                self.assertEqual(board.cloud_needs_home(text), why)


if __name__ == "__main__":
    unittest.main()
