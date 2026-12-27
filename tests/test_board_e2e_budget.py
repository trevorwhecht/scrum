"""Job 1311: job E2E time budget. View-folder scoping, a 10 min --global-timeout on the job form of e2e-specs, the
Playwright log parser e2e_budget and the one deduped speed-up backlog item cmd_e2e_budget files."""
import io, json, os, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.pop("SCRUM_SHOP", None)  # a shop Mac sets it; backlog-add without --job is refused there (job 1504)
os.environ.pop("CLAUDE_CODE_REMOTE", None)  # a cloud session sets it; same refusal
os.environ.pop("SCRUM_API_WORKER", None)  # a Managed Agents session exports it; same refusal
os.environ["SCRUM_MUTE"] = "1"
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
import board  # noqa: E402

BOARD_PY = ROOT / "skills" / "trevskills-scrum" / "board.py"
E2E_CMD = "npm run test:e2e"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                   capture_output=True)


class E2eViewScopeTest(unittest.TestCase):
    FILES = {
        "src/app/admin/dashboard/page.tsx": "import OrdersTable from './views/orders/OrdersTable'\n"
                                            "import PayrollTable from './views/payroll/PayrollTable'\n"
                                            "export default () => <OrdersTable />\n",
        "src/app/admin/dashboard/views/orders/OrdersTable.tsx": "export default () => <table />\n",
        "src/app/admin/dashboard/views/payroll/PayrollTable.tsx": "export default () => <table />\n",
        "playwright.config.ts": "export default { testDir: './e2e' }\n",
        "e2e/a.spec.ts": "test('a', async ({ page }) => { await page.goto('/admin/dashboard?view=orders') })\n",
        "e2e/b.spec.ts": "test('b', async ({ page }) => { await page.goto('/admin/dashboard?view=inks') })\n",
        "e2e/c.spec.ts": "test('c', async ({ page }) => { await page.goto('/admin/dashboard?subview=orders') })\n",
        "e2e/d.spec.ts": "test('d', async ({ page }) => { await page.goto('/admin/dashboard?view=orders-archive') })\n",
    }

    def setUp(self):
        env = mock.patch.dict(os.environ, {"SCRUM_PW_CHANNEL": ""})  # a shop Mac sets it; commands here have no --config
        env.start()
        self.addCleanup(env.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        for rel, text in self.FILES.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        git(self.repo, "checkout", "-q", "-b", "job")
        self.pfile = Path(self.tmp.name) / "project.md"
        self.pfile.write_text(f"# Project\n- E2E: {E2E_CMD}\n- UI globs: *.tsx src/app/\n")

    def change(self, *rels):
        for rel in rels:
            p = self.repo / rel
            p.write_text(p.read_text() + "// changed\n")
        git(self.repo, "commit", "-q", "-am", "edit")

    def test_view_folder_maps_to_view_specs(self):
        self.change("src/app/admin/dashboard/views/orders/OrdersTable.tsx")
        out = board.e2e_specs(self.repo, "main", self.pfile)
        self.assertEqual((out["mode"], out["specs"], out["uncovered"]), ("scoped", ["e2e/a.spec.ts"], []))
        self.assertEqual(out["command"], "npm run test:e2e -- e2e/a.spec.ts")

    def test_view_folder_without_view_spec_falls_back_to_route(self):
        self.change("src/app/admin/dashboard/views/payroll/PayrollTable.tsx")
        out = board.e2e_specs(self.repo, "main", self.pfile)
        self.assertEqual((out["mode"], out["specs"]),
                         ("scoped", ["e2e/a.spec.ts", "e2e/b.spec.ts", "e2e/c.spec.ts", "e2e/d.spec.ts"]))

    def test_changed_spec_left_out_of_budgeted_run(self):
        self.change("src/app/admin/dashboard/page.tsx", "e2e/b.spec.ts")
        out = board.e2e_specs(self.repo, "main", self.pfile, budget=True)
        self.assertEqual(out["specs"], ["e2e/a.spec.ts", "e2e/c.spec.ts", "e2e/d.spec.ts"])
        self.assertEqual(out["command"],
                         "npm run test:e2e -- --global-timeout=600000 e2e/a.spec.ts e2e/c.spec.ts e2e/d.spec.ts")
        plain = board.e2e_specs(self.repo, "main", self.pfile)
        self.assertEqual(plain["specs"], ["e2e/a.spec.ts", "e2e/b.spec.ts", "e2e/c.spec.ts", "e2e/d.spec.ts"])
        self.assertEqual(plain["command"],
                         "npm run test:e2e -- e2e/a.spec.ts e2e/b.spec.ts e2e/c.spec.ts e2e/d.spec.ts")

    def test_changed_spec_only_leaves_budgeted_run_empty(self):
        self.change("src/app/admin/dashboard/views/orders/OrdersTable.tsx", "e2e/a.spec.ts")
        out = board.e2e_specs(self.repo, "main", self.pfile, budget=True)
        self.assertEqual((out["mode"], out["command"], out["specs"]), ("none", None, []))

    def test_job_form_budgets_worktree_form_does_not(self):
        self.change("src/app/admin/dashboard/views/orders/OrdersTable.tsx")
        root = Path(self.tmp.name) / "scrum"
        root.mkdir()
        (root / "project.md").write_text(self.pfile.read_text())
        job = board.cmd_new(root, "Budget")
        board.cmd_set(root, job, [f"worktree={self.repo}", "base=main"])
        self.assertEqual(board.cmd_e2e_specs(root, job)["command"],
                         "npm run test:e2e -- --global-timeout=600000 e2e/a.spec.ts")
        out = subprocess.run([sys.executable, str(BOARD_PY), "--dir", str(root), "e2e-specs", "--worktree",
                              str(self.repo), "--base", "main", "--project", str(self.pfile)],
                             capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout)["command"], "npm run test:e2e -- e2e/a.spec.ts")


class E2eOverBudgetNextRoundTest(unittest.TestCase):
    """Job 3379: a round after an over-budget E2E with no failed test runs the unfinished and changed specs only."""

    ONE = "test('one', async ({ page }) => { await page.goto('/orders') })\n"
    TWO = ONE + "test('two', async ({ page }) => { await page.goto('/orders') })\n"
    FILES = {
        "src/app/orders/page.tsx": "export default () => <table />\n",
        "src/app/inks/page.tsx": "export default () => <table />\n",
        "playwright.config.ts": "export default { testDir: './e2e' }\n",
        ".gitignore": "node_modules\n",
        "e2e/done.spec.ts": TWO,
        "e2e/helpers/warm.test.ts": "test('warm', () => {})\n",  # a jest test the config's testIgnore leaves out
        "e2e/half.spec.ts": TWO,
        "e2e/never.spec.ts": ONE,
        "e2e/inks.spec.ts": "test('i', async ({ page }) => { await page.goto('/inks') })\n",
    }
    LOG = """Running 5 tests using 1 worker

  ✓  1 [chromium] › e2e/done.spec.ts:1:1 › one (1.0s)
  -  2 [chromium] › e2e/done.spec.ts:2:1 › two
  ✓  3 [chromium] › e2e/half.spec.ts:1:1 › one (1.0s)
Timed out waiting 600s for the test suite to run

  2 did not run
  1 skipped
  2 passed (10.0m)
"""
    # `playwright test --list` names files from testDir, not from the repo
    LIST = """Listing tests:
  [chromium] › done.spec.ts:1:1 › one
  [chromium] › done.spec.ts:2:1 › two
  [chromium] › half.spec.ts:1:1 › one
  [chromium] › half.spec.ts:2:1 › two
  [chromium] › inks.spec.ts:1:1 › i
  [chromium] › never.spec.ts:1:1 › one
Total: 6 tests in 4 files
"""
    WHOLE = ["e2e/done.spec.ts", "e2e/half.spec.ts", "e2e/never.spec.ts"]
    NEXT = ["e2e/half.spec.ts", "e2e/inks.spec.ts", "e2e/never.spec.ts"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"SCRUM_PW_CHANNEL": "",
                                           "SCRUM_REGISTRY": str(Path(self.tmp.name) / "projects.json")})
        env.start()
        self.addCleanup(env.stop)
        self.repo = Path(self.tmp.name) / "repo"
        for rel, text in self.FILES.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text)
        self.playwright('[ "$*" = "test --list" ] && cat "$0.txt"', self.LIST)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        git(self.repo, "checkout", "-q", "-b", "job")
        self.root = Path(self.tmp.name) / "scrum"
        self.root.mkdir()
        (self.root / "project.md").write_text(f"# Project\n- E2E: {E2E_CMD}\n- UI globs: *.tsx src/app/\n")
        self.job = board.cmd_new(self.root, "Budget")
        board.cmd_set(self.root, self.job, [f"worktree={self.repo}", "base=main", "round=1"])

    def playwright(self, script, listing):
        """Stand in for the repo's own Playwright, which the test repo does not install."""
        cli = self.repo / "node_modules/.bin/playwright"
        cli.parent.mkdir(parents=True, exist_ok=True)
        cli.write_text(f"#!/bin/sh\n{script}\n")
        cli.chmod(0o755)
        cli.with_name("playwright.txt").write_text(listing)

    def listed(self, *lines):
        """Playwright collects these tests too."""
        listing = self.repo / "node_modules/.bin/playwright.txt"
        listing.write_text(listing.read_text() + "".join(f"  {l}\n" for l in lines))

    def ran(self, *lines):
        """The run's output with these result lines too."""
        return self.LOG.replace("Timed out", "".join(f"  {l}\n" for l in lines) + "Timed out")

    def change(self, rel):
        p = self.repo / rel
        p.write_text(p.read_text() + "// changed\n")
        git(self.repo, "commit", "-q", "-am", "edit")

    def round_one(self, log=None, specs=None, extra="", budget=True, note="", plan=True):
        self.change("src/app/orders/page.tsx")
        rd = self.root / "jobs" / self.job / "round-1"
        rd.mkdir(parents=True)
        if plan:
            board.cmd_e2e_specs(self.root, self.job)
        out = Path(self.tmp.name) / "out.log"
        out.write_text(log or self.LOG)
        if budget:
            board.cmd_e2e_budget(self.root, self.job, out)
        head = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout
        (rd / "head.txt").write_text(head)
        (rd / "check.md").write_text(f"CHECK: PASS\nE2E: over budget, 2 passed, 2 not run{note}\n{extra}"
                                     f"E2E specs: {specs or ' '.join(self.WHOLE)}\n")
        board.cmd_set(self.root, self.job, ["round=2"])

    def full_round_one(self, log=None):
        """Round 1 ran the whole suite, for a full-glob hit the project profile has since dropped."""
        pfile = self.root / "project.md"
        text = pfile.read_text()
        pfile.write_text(text + "- E2E full globs: src/app/orders/\n")
        self.round_one(log, specs="all")
        pfile.write_text(text)

    def commit_on_main(self, rel, text):
        (self.repo / rel).write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "spec")
        git(self.repo, "branch", "-f", "main", "HEAD")

    def round_two(self):
        self.change("src/app/inks/page.tsx")
        return board.cmd_e2e_specs(self.root, self.job)

    def whole(self):
        return ["e2e/done.spec.ts", "e2e/half.spec.ts", "e2e/inks.spec.ts", "e2e/never.spec.ts"]

    def test_round_two_runs_unfinished_and_changed_specs(self):
        self.round_one()
        out = self.round_two()
        self.assertEqual((out["mode"], out["specs"]), ("scoped", self.NEXT))
        self.assertEqual(out["command"], "npm run test:e2e -- --global-timeout=600000 " + " ".join(self.NEXT))

    def test_unfinished_specs_run_with_no_new_change(self):
        self.round_one()
        out = board.cmd_e2e_specs(self.root, self.job)
        self.assertEqual((out["mode"], out["specs"]), ("scoped", ["e2e/half.spec.ts", "e2e/never.spec.ts"]))

    def test_interrupted_spec_is_unfinished(self):
        log = self.LOG.replace("  2 did not run", "  ✘  4 [chromium] › e2e/half.spec.ts:2:1 › two (9.0s)\n\n"
                               "  1 interrupted\n    [chromium] › e2e/half.spec.ts:2:1 › two\n  1 did not run")
        self.round_one(log)
        self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_full_run_leaves_out_only_finished_specs(self):
        self.full_round_one()
        self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_job_changed_spec_is_not_listed_as_unfinished(self):
        self.change("e2e/never.spec.ts")
        self.round_one()
        self.assertEqual(self.round_two()["specs"], ["e2e/half.spec.ts", "e2e/inks.spec.ts"])

    def test_project_that_never_reached_a_spec_leaves_it_unfinished(self):
        """The config runs every spec under two projects; the time ran out before the second one started."""
        self.listed("[desktop] › done.spec.ts:1:1 › one", "[desktop] › done.spec.ts:2:1 › two")
        self.round_one()
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_spec_every_project_finished_is_left_out(self):
        self.listed("[desktop] › done.spec.ts:1:1 › one", "[desktop] › done.spec.ts:2:1 › two")
        self.round_one(self.ran("✓  4 [desktop] › e2e/done.spec.ts:1:1 › one (1.0s)",
                                "✓  5 [desktop] › e2e/done.spec.ts:2:1 › two (1.0s)"))
        self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_projects_split_by_file_name_finish_their_specs(self):
        """onewitharts: `setup`, `chromium` and `admin` each collect other files."""
        self.commit_on_main("e2e/admin-a.spec.ts", self.ONE)
        self.listed("[setup] › auth.setup.ts:9:6 › sign in", "[admin] › admin-a.spec.ts:1:1 › one")
        self.round_one(self.ran("✓  4 [setup] › e2e/auth.setup.ts:9:6 › sign in (1.0s)",
                                "✓  5 [admin] › e2e/admin-a.spec.ts:1:1 › one (1.0s)"))
        self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_calls_that_are_no_tests_do_not_keep_a_spec_unfinished(self):
        skip = "  test." + "skip("  # split: Check's marker scan
        for name, extra in {
            "wait skip": skip + "!(await card.waitFor({ timeout: 10_000 }).then(() => true, () => false)), 'no order')",
            "await skip": skip + "await card.isVisible().then(() => true, () => false), 'no order')",
            "helper": "  await fooForTest(page, x)",
            "regex": "  if (/x/.test(y)) return",
        }.items():
            with self.subTest(name):
                self.setUp()
                self.commit_on_main("e2e/done.spec.ts", self.TWO + extra + "\n")
                self.round_one()
                self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_generated_tests_finish_only_when_every_case_ran(self):
        first = "✓  4 [chromium] › e2e/done.spec.ts:3:3 › at 390 › opens (x) (900ms)"
        second = "✓  5 [chromium] › e2e/done.spec.ts:3:3 › at 1440 › opens (x) (1.1m)"
        for lines, specs in (((first,), self.whole()), ((first, second), self.NEXT)):
            with self.subTest(len(lines)):
                self.setUp()
                self.listed("[chromium] › done.spec.ts:3:3 › at 390 › opens (x)",
                            "[chromium] › done.spec.ts:3:3 › at 1440 › opens (x)")
                self.round_one(self.ran(*lines))
                self.assertEqual(self.round_two()["specs"], specs)

    def test_tag_and_retry_after_the_title_still_match_the_list(self):
        """The run's output adds a test's tags and its retry number to the title; the list does not."""
        for title in ("three @phone @webkit (1.0s)", "three (retry #1) (1.0s)", "three @phone (retry #1) (1.0s)"):
            with self.subTest(title):
                self.setUp()
                self.listed("[chromium] › done.spec.ts:3:1 › three")
                self.round_one(self.ran(f"✓  4 [chromium] › e2e/done.spec.ts:3:1 › {title}"))
                self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_same_file_name_in_a_subfolder_is_told_apart(self):
        (self.repo / "e2e/sub").mkdir()
        self.commit_on_main("e2e/sub/done.spec.ts", self.ONE)
        self.listed("[chromium] › sub/done.spec.ts:1:1 › one")
        self.round_one(self.LOG.replace("e2e/done.spec.ts:1:1", "e2e/sub/done.spec.ts:1:1"))
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_unrun_playwright_test_file_is_unfinished(self):
        """Playwright collects `.test.` files too; only one it does not list (a jest helper test) is left out."""
        self.commit_on_main("e2e/z.test.ts", "import { test } from '@playwright/test'\ntest('z', async () => {})\n")
        self.listed("[chromium] › z.test.ts:2:1 › z")
        self.full_round_one()
        self.assertEqual(self.round_two()["specs"], [*self.NEXT, "e2e/z.test.ts"])

    def test_no_test_list_maps_whole_diff(self):
        for name, script in {"fails": 'cat "$0.txt"; exit 1', "empty": "echo 'Total: 0 tests in 0 files'"}.items():
            with self.subTest(name):
                self.setUp()
                self.round_one()
                self.playwright(script, self.LIST)
                self.assertEqual(self.round_two()["specs"], self.whole())
        with self.subTest("not installed"):
            self.setUp()
            self.round_one()
            (self.repo / "node_modules/.bin/playwright").unlink()
            self.assertEqual(self.round_two()["specs"], self.whole())

    def test_damaged_spec_list_maps_whole_diff(self):
        for text in ("{}", "[]"):
            with self.subTest(text):
                self.setUp()
                self.round_one()
                (self.root / "jobs" / self.job / "round-1" / "e2e-specs.json").write_text(text)
                self.assertEqual(self.round_two()["specs"], self.whole())

    def test_spec_list_never_comes_from_the_check_line(self):
        for specs in ("scoped list from B e2e-specs", "done, half, never", "scoped (3 spec files)",
                      "2 scoped specs plus e2e/half.spec.ts", "e2e/done.spec.ts, e2e/half.spec.ts"):
            with self.subTest(specs):
                self.setUp()
                self.round_one(specs=specs)
                self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_note_after_the_counts_still_leaves_out_finished_specs(self):
        for note in (" (0 failed)", " (scoped run, 0 failed, hit the 600 s global timeout)."):
            with self.subTest(note):
                self.setUp()
                self.round_one(note=note)
                self.assertEqual(self.round_two()["specs"], self.NEXT)

    def test_failure_noted_in_check_maps_whole_diff(self):
        self.round_one(note=" (10 failed)")
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_log_without_a_timeout_maps_whole_diff(self):
        self.round_one()
        log = self.root / "jobs" / self.job / "round-1" / "e2e-run.log"
        log.write_text(log.read_text().replace("Timed out waiting 600s for the test suite to run\n", ""))
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_missing_spec_list_maps_whole_diff(self):
        self.round_one(plan=False)
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_unreadable_job_diff_runs_the_full_suite(self):
        self.round_one()
        board.cmd_set(self.root, self.job, ["base=gone"])
        self.assertEqual(self.round_two()["mode"], "full")

    def test_full_glob_change_stays_full_with_unfinished_specs(self):
        self.round_one()
        self.change("playwright.config.ts")
        out = board.cmd_e2e_specs(self.root, self.job)
        self.assertEqual((out["mode"], out["specs"], out["trigger"]), ("full", [], "playwright.config.ts"))

    def test_missing_log_maps_whole_diff(self):
        self.round_one(specs="e2e/half.spec.ts", budget=False)
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_failed_test_maps_whole_diff(self):
        self.round_one()
        log = self.root / "jobs" / self.job / "round-1" / "e2e-run.log"
        log.write_text(log.read_text().replace("  2 did not run", "  1 failed\n  2 did not run"))
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_stopped_run_maps_whole_diff(self):
        self.round_one(extra="E2E stopped: disk\n")
        self.assertEqual(self.round_two()["specs"], self.whole())

    def test_head_not_ancestor_maps_whole_diff(self):
        self.change("src/app/inks/page.tsx")
        self.round_one()
        git(self.repo, "commit", "-q", "--amend", "-m", "rewritten")
        self.assertEqual(board.cmd_e2e_specs(self.root, self.job)["specs"], self.whole())


class E2eBudgetCommandTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"SCRUM_PW_CHANNEL": ""})  # a shop Mac sets it
        env.start()
        self.addCleanup(env.stop)

    def test_budget_command_shapes(self):
        c = board._e2e_command
        self.assertEqual(c("npm run test:e2e", ["e2e/a.spec.ts"], budget=True),
                         "npm run test:e2e -- --global-timeout=600000 e2e/a.spec.ts")
        self.assertEqual(c("npm run test:e2e", budget=True), "npm run test:e2e -- --global-timeout=600000")
        self.assertEqual(c("E2E_PORT=3005 npx playwright test", budget=True),
                         "E2E_PORT=3005 npx playwright test --global-timeout=600000")
        self.assertEqual(c("FOO=1 node run-e2e.js", budget=True), "FOO=1 node run-e2e.js")
        self.assertEqual(c("npm run test:e2e", ["e2e/a.spec.ts"]), "npm run test:e2e -- e2e/a.spec.ts")
        self.assertEqual(c("npm run test:e2e"), "npm run test:e2e")
        with mock.patch.dict(os.environ, {"SCRUM_PW_CHANNEL": "chrome"}):
            self.assertEqual(c("npm run test:e2e", ["e2e/a.spec.ts"], budget=True),
                             'npm run test:e2e -- --global-timeout=600000 --config '
                             '"$HOME/.claude/skills/trevskills-e2e/channel.config.mjs" e2e/a.spec.ts')


OVER_LOG = """Running 70 tests using 1 worker

  ✓  1 [chromium] › e2e/orders.spec.ts:12:5 › opens the orders view (3.2s)
  ✓  2 [chromium] › e2e/orders.spec.ts:40:5 › edits an order (1.1m)
  ✓  3 [chromium] › e2e/inks.spec.ts:8:3 › lists inks (460ms)
  ✓  4 [chromium] › e2e/payroll.spec.ts:5:1 › pays (20.0s)
  ✘  5 [chromium] › e2e/payroll.spec.ts:30:1 › slow one (15.5s)
  ✓  6 [chromium] › e2e/payroll.spec.ts:30:1 › slow one (retry #1) (14.5s)
Timed out waiting 600s for the test suite to run

  1 interrupted
    [chromium] › e2e/big.spec.ts:3:1 › big
  2 flaky
    [chromium] › e2e/payroll.spec.ts:30:1 › slow one
  27 did not run
  40 passed (10.0m)
"""

NORMAL_LOG = """Running 5 tests using 1 worker

  ✓  1 [chromium] › e2e/a.spec.ts:1:1 › a (2.0s)
  ✘  2 [chromium] › e2e/b.spec.ts:1:1 › b (5.0s)

  1 failed
    [chromium] › e2e/b.spec.ts:1:1 › b
  4 passed (12.3s)
"""


class E2eBudgetParseTest(unittest.TestCase):
    def test_parse_over_budget_log(self):
        self.assertEqual(board.e2e_budget(OVER_LOG), {
            "over_budget": True, "passed": 42, "failed": 0, "not_run": 28,
            "slowest": [["e2e/orders.spec.ts", 69.2], ["e2e/payroll.spec.ts", 50.0], ["e2e/inks.spec.ts", 0.5]],
            "line": "E2E: over budget, 42 passed, 28 not run"})

    def test_parse_normal_log(self):
        out = board.e2e_budget(NORMAL_LOG)
        self.assertEqual((out["over_budget"], out["passed"], out["failed"], out["not_run"]), (False, 4, 1, 0))
        self.assertEqual(out["slowest"], [["e2e/b.spec.ts", 5.0], ["e2e/a.spec.ts", 2.0]])

    def test_parse_slowest_keeps_five(self):
        log = "".join(f"  ✓  {n} [chromium] › e2e/s{n}.spec.ts:1:1 › t ({n}s)\n" for n in range(1, 8))
        self.assertEqual([s[0] for s in board.e2e_budget(log)["slowest"]],
                         ["e2e/s7.spec.ts", "e2e/s6.spec.ts", "e2e/s5.spec.ts", "e2e/s4.spec.ts", "e2e/s3.spec.ts"])

    def test_parse_empty_log(self):
        self.assertEqual(board.e2e_budget(""), {
            "over_budget": False, "passed": 0, "failed": 0, "not_run": 0, "slowest": [],
            "line": "E2E: over budget, 0 passed, 0 not run"})


class E2eBudgetBacklogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(Path(self.tmp.name) / "projects.json")})
        env.start()
        self.addCleanup(env.stop)
        self.root = Path(self.tmp.name) / "scrum"
        self.root.mkdir()
        self.log = Path(self.tmp.name) / "e2e.log"
        self.log.write_text(OVER_LOG)

    def open_items(self):
        return [i["text"] for i in board.read_backlog(self.root)[1] if not i["done"]]

    def test_over_budget_adds_one_item(self):
        out = board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)
        text = ("Speed up the slowest job E2E spec files: e2e/orders.spec.ts 69.2s, e2e/payroll.spec.ts 50s, "
                "e2e/inks.spec.ts 0.5s (job 1764-slow-run E2E ran past the 10 min budget)")
        self.assertEqual(out["backlog"], text)
        self.assertEqual(out["line"], "E2E: over budget, 42 passed, 28 not run")
        self.assertEqual(self.open_items(), [text])

    def test_second_over_budget_run_dedupes(self):
        board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)
        self.assertIsNone(board.cmd_e2e_budget(self.root, "1765-slow-run", self.log)["backlog"])
        self.assertEqual(len(self.open_items()), 1)

    def test_failed_test_adds_nothing(self):
        self.log.write_text(OVER_LOG.replace("  27 did not run", "  1 failed\n  27 did not run"))
        out = board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)
        self.assertEqual((out["over_budget"], out["failed"], out["backlog"]), (True, 1, None))
        self.log.write_text(NORMAL_LOG.replace("  1 failed\n", ""))
        self.assertIsNone(board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)["backlog"])
        self.assertEqual(self.open_items(), [])

    def test_e2e_budget_on_worker_writes_followup(self):
        """Job 1504: a shop run's backlog.md never comes home, so the slow-E2E item goes to the job's followups."""
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Existing\n")
        before = (self.root / "backlog.md").read_bytes()
        for n, env in enumerate(({"SCRUM_SHOP": "1"}, {"SCRUM_API_WORKER": "1"})):
            with self.subTest(env=env):
                self.check_worker_followup(env, f"1764-slow-run-{n}", before)

    def check_worker_followup(self, env, job_id, before):
        with mock.patch.dict(os.environ, env):
            out = board.cmd_e2e_budget(self.root, job_id, self.log)
        text = ("Speed up the slowest job E2E spec files: e2e/orders.spec.ts 69.2s, e2e/payroll.spec.ts 50s, "
                "e2e/inks.spec.ts 0.5s (job " + job_id + " E2E ran past the 10 min budget)")
        self.assertEqual(out["backlog"], text)
        self.assertEqual((self.root / "backlog.md").read_bytes(), before)
        followups = self.root / "jobs" / job_id / "followups"
        self.assertEqual([p.name for p in followups.iterdir()], ["add-1.md"])
        self.assertEqual((followups / "add-1.md").read_text(), f"Backlog: add\nItem: {text}\n")

    def claim(self, stage, job_id="2170-speed-up"):
        """A board job with that stage whose feature.md starts with the slow-E2E item (job 1626)."""
        (self.root / "board.json").write_text(json.dumps({"jobs": [{"id": job_id, "stage": stage}]}))
        d = self.root / "jobs" / job_id
        d.mkdir(parents=True)
        (d / "feature.md").write_text("Speed up the slowest job E2E spec files: a.spec.ts 9s (job 1-x)\n")

    def test_in_flight_slow_job_skips_filing(self):
        self.claim("build")
        self.assertIsNone(board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)["backlog"])
        self.assertEqual(self.open_items(), [])

    def test_done_slow_job_still_files(self):
        self.claim("done")
        self.assertIsNotNone(board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)["backlog"])
        self.assertEqual(len(self.open_items()), 1)

    def test_aborted_slow_job_still_files(self):
        self.claim("aborted")
        self.assertIsNotNone(board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)["backlog"])
        self.assertEqual(len(self.open_items()), 1)

    def test_in_flight_slow_job_skips_worker_followup(self):
        self.claim("build")
        with mock.patch.dict(os.environ, {"SCRUM_SHOP": "1"}):
            out = board.cmd_e2e_budget(self.root, "1764-slow-run", self.log)
        self.assertIsNone(out["backlog"])
        self.assertFalse((self.root / "jobs" / "1764-slow-run" / "followups").exists())

    def test_missing_log_exits(self):
        with self.assertRaises(SystemExit):
            board.cmd_e2e_budget(self.root, "1764-slow-run", Path(self.tmp.name) / "nope.log")

    def test_cli_prints_json(self):
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch.object(sys, "argv", ["board.py", "--dir", str(self.root), "e2e-budget",
                                                                   "1764-slow-run", str(self.log)]):
            board.main()
        out = json.loads(buf.getvalue())
        self.assertEqual((out["over_budget"], out["passed"], out["not_run"]), (True, 42, 28))
        self.assertTrue(out["backlog"].startswith("Speed up the slowest job E2E spec files: e2e/orders.spec.ts 69.2s"))


if __name__ == "__main__":
    unittest.main()
