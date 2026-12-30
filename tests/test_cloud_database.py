"""Job 3535: a project.md with `- Cloud database: none`, `- Cloud test:` and `- Home test:` lets the API cloud runner
take a docker project, and its returned jobs merge only past a home test on this Mac. Every command here is a harmless
shell line in a temp folder: no test reaches the network, docker, `gh` or a real board."""
import contextlib, fcntl, io, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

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


class HomeGateBase(CloudDatabaseBase):
    """A returned API job `001-a` whose worktree is a real git repo two commits past its base."""
    HOME = "true"

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                              GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
                              SCRUM_HEAVY_STEPS_LOG=str(self.base / "heavy-steps.log"))
        env.start()
        self.addCleanup(env.stop)
        self.wt = self.base / "wt"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.wt)], check=True)
        self.commit("README.md")
        self.git("branch", "base")
        self.commit("src/a.ts")
        (self.wt / "node_modules").mkdir()
        self.home(self.HOME)
        self.folder = self.root / "jobs" / "001-a"
        self.folder.mkdir()
        (self.folder / "decision.md").write_text("DECISION: APPROVE\n")
        self.api_job()

    def git(self, *a):
        return subprocess.run(["git", "-C", str(self.wt), *a], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name):
        path = self.wt / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{time.time()}\n")
        self.git("add", name)
        self.git("commit", "-qm", name)
        return self.git("rev-parse", "HEAD")

    def home(self, command, install="none"):
        self.profile(DOCKER + LINES.replace("npm run test:leak", command) + f"- Install: {install}\n")

    def api_job(self, **fields):
        job = {"id": "001-a", "stage": "approve", "lane": "standard", "runner": "api", "worktree": str(self.wt),
               "base": "base", **fields}
        self.write_board({k: v for k, v in job.items() if v is not None})

    def run_home(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = board.cmd_home_test(self.root, "001-a")
        return code, out.getvalue()

    def record(self):
        return json.loads((self.folder / "home-test.json").read_text())

    def merging(self):
        """None when `B set 001-a stage=merging` went through, else its refusal."""
        try:
            board.cmd_set(self.root, "001-a", ["stage=merging"])
        except SystemExit as e:
            self.assertEqual(self.job()["stage"], "approve")
            return str(e)
        self.assertEqual(self.job()["stage"], "merging")
        return None


class HomeTestTest(HomeGateBase):
    def test_home_test_records_head_and_copies_env(self):
        (self.repo / ".env.local").write_text("DATABASE_URL=postgres://u:longsecret@h/db\n")
        shutil.rmtree(self.wt / "node_modules")
        self.home("cp .env.local seen.txt; pwd > where.txt; cat .env.local", install="mkdir node_modules; pwd >> installs.txt")
        code, out = self.run_home()
        self.assertEqual(code, 0, out)
        self.assertEqual(out, f"home test passed at {self.git('rev-parse', 'HEAD')[:8]}\n")
        self.assertEqual((self.wt / "installs.txt").read_text(), f"{self.wt}\n")
        self.assertEqual((self.record()["head"], self.record()["exit"]), (self.git("rev-parse", "HEAD"), 0))
        self.assertEqual((self.wt / "seen.txt").read_text(), "DATABASE_URL=postgres://u:longsecret@h/db\n")
        self.assertEqual((self.wt / ".env.local").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.wt / "where.txt").read_text().strip(), str(self.wt))
        self.assertNotIn("longsecret", out)
        self.assertFalse((self.folder / "stop.md").exists())
        self.assertEqual(self.job()["stage"], "approve")
        (self.wt / ".env.local").write_text("MINE=1\n")
        self.assertEqual(self.run_home()[0], 0)
        self.assertEqual((self.wt / "installs.txt").read_text(), f"{self.wt}\n", "node_modules is there: no second install")
        self.assertEqual((self.wt / ".env.local").read_text(), "MINE=1\n", "the worktree's own file is never overwritten")

    def test_home_test_waits_for_the_lock(self):
        done = []
        with open(self.root / "home-test.lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            t = threading.Thread(target=lambda: done.append(board.cmd_home_test(self.root, "001-a")), daemon=True)
            t.start()
            t.join(1)
            self.assertEqual((done, (self.folder / "home-test.json").exists()), ([], False))
        t.join(60)
        self.assertEqual(done, [0])

    def test_home_test_failure_asks_and_blocks(self):
        (self.repo / ".env.local").write_text('DATABASE_URL="postgres://u:longsecret@h/db"\nCOUNT=150\n')
        self.home("for i in $(seq 1 150); do echo line $i.; done; cat .env.local; exit 3")
        code, out = self.run_home()
        self.assertEqual(code, 3)
        self.assertIn("home test failed (exit 3); the job is parked, stop here\n", out)
        job = self.job()
        self.assertEqual((job["stage"], job["stopTitle"]), ("needs-human", "CHECKS_FAILING"))
        self.assertEqual(job["question"], "The home test for i in $(seq 1 150); do echo line $i.; done; cat .env.local; "
                         "exit 3 failed (exit 3), so this cloud job was not merged. The output is in the stop.md tab of this job.")
        self.assertEqual([(o["label"], o["command"]) for o in job["options"]], [
            ("Try again", "approve 001-a"),
            ("Send back with a note", 'rework 001-a "fix the failing home test in stop.md"'),
            ("Remove this job", "abort 001-a --cascade")])
        stop = (self.folder / "stop.md").read_text()
        self.assertIn("line 150.\n", stop, "a short value stays, so the log is readable")
        self.assertIn("line 53.\n", stop)
        self.assertNotIn("line 52.\n", stop, "only the last 100 lines")
        self.assertNotIn("longsecret", stop + out)
        self.assertEqual(self.record()["exit"], 3)
        self.api_job()
        self.assertEqual(self.merging(), "not merging: run B home-test 001-a first")

    def test_home_test_timeout_and_failed_install_are_failures(self):
        (self.repo / ".env.local").write_text("DATABASE_URL=postgres://u:longsecret@h/db\n")
        self.home("sleep 300 & echo $! > child.txt; sleep 300")
        started = time.monotonic()
        with mock.patch.object(board, "HOME_TEST_SECS", 1):
            code, _ = self.run_home()
        self.assertEqual((code, self.record()["exit"]), (124, 124))
        self.assertLess(time.monotonic() - started, 45)
        self.assertIn("ran past its 1 s limit", (self.folder / "stop.md").read_text())
        child, deadline = int((self.wt / "child.txt").read_text()), time.monotonic() + 30
        with self.assertRaises(ProcessLookupError, msg="a process the command left behind is killed too"):
            while time.monotonic() < deadline:
                os.kill(child, 0)
                time.sleep(0.05)
        shutil.rmtree(self.wt / "node_modules")
        self.home("touch ran.txt", install="mkdir node_modules; cat .env.local; echo prisma broke >&2; exit 7")
        self.api_job()
        code, out = self.run_home()
        self.assertEqual((code, self.record()["exit"], (self.wt / "ran.txt").exists()), (7, 7, False))
        stop = (self.folder / "stop.md").read_text()
        self.assertIn("DATABASE_URL=[.env.local value]\nprisma broke\n", stop)
        self.assertIn("\nThe install failed (exit 7), so the home test did not run.\n", stop)
        self.assertNotIn("longsecret", stop + out)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertFalse((self.wt / "node_modules").exists(), "Try again installs again")
        self.home("touch ran.txt", install="mkdir node_modules; sleep 300")
        self.api_job()
        with mock.patch.object(board, "HOME_TEST_SECS", 3):
            self.assertEqual(self.run_home()[0], 124)
        self.assertIn("The install ran past its 3 s limit and was stopped.", (self.folder / "stop.md").read_text())
        self.assertFalse((self.wt / "ran.txt").exists())

    def test_home_test_needs_a_worktree_and_the_lines(self):
        self.api_job(worktree=None)
        with self.assertRaisesRegex(SystemExit, "home-test: job 001-a has no worktree"):
            board.cmd_home_test(self.root, "001-a")
        self.api_job()
        self.profile(DOCKER)
        with self.assertRaisesRegex(SystemExit, "home-test: project.md has no"):
            board.cmd_home_test(self.root, "001-a")
        self.home("true")
        self.api_job(worktree=str(self.base / "gone"))
        with self.assertRaisesRegex(SystemExit, "home-test: job 001-a has no worktree"):
            board.cmd_home_test(self.root, "001-a")
        self.assertFalse((self.folder / "home-test.json").exists())

    def test_home_test_cut_short_leaves_no_older_pass(self):
        self.assertEqual(self.run_home()[0], 0)
        self.assertEqual(self.record()["exit"], 0)
        with mock.patch.object(board, "_run_home_test", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_home()
        self.assertFalse((self.folder / "home-test.json").exists())

    def test_home_test_cli_exit_code(self):
        for command, code in (("true", 0), ("exit 5", 5)):
            with self.subTest(command=command):
                self.home(command)
                self.api_job()
                r = subprocess.run([sys.executable, board.__file__, "--dir", str(self.root), "home-test", "001-a"],
                                   capture_output=True, text=True, env={**os.environ, "HOME": str(self.base)})
                self.assertEqual(r.returncode, code, r.stderr)

    def test_merging_refused_without_home_test_at_head(self):
        refusal = "not merging: run B home-test 001-a first"
        path = self.folder / "home-test.json"
        head = self.git("rev-parse", "HEAD")
        for text in (None, "{", "[]", json.dumps({"head": head, "exit": 1}), json.dumps({"head": "0" * 40, "exit": 0}),
                     json.dumps({"head": head}), json.dumps({"head": head, "exit": False})):
            with self.subTest(text=text):
                path.unlink(missing_ok=True)
                if text is not None:
                    path.write_text(text)
                self.assertEqual(self.merging(), refusal)
        for lane in ("simple", "fast", "debug", "bigboy"):  # every lane
            with self.subTest(lane=lane):
                path.unlink(missing_ok=True)
                self.api_job(lane=lane)
                self.assertEqual(self.merging(), refusal)
        path.unlink(missing_ok=True)
        self.api_job()
        board.cmd_set(self.root, "001-a", ["stage=build"])
        self.assertEqual(self.job()["stage"], "build", "only merging needs the home test")
        self.api_job(stage="merging")
        board.cmd_set(self.root, "001-a", ["stage=merging"])
        self.assertEqual(self.job()["stage"], "merging", "a job already merging is not refused again")
        path.write_text(json.dumps({"head": head, "exit": 0}))
        for worktree in (None, str(self.base / "gone")):
            self.api_job(worktree=worktree)
            self.assertEqual(self.merging(), refusal)
        path.write_text(json.dumps({"head": None, "exit": 0}))
        self.assertEqual(self.merging(), refusal, "no HEAD never equals a record without one")
        path.write_text(json.dumps({"head": head, "exit": 0}))
        self.api_job()
        self.assertIsNone(self.merging())
        self.api_job()
        self.commit("src/b.ts")
        self.assertEqual(self.merging(), refusal, "a new commit needs a new run")
        for fields in ({"runner": None}, {"shop": "4242"}):
            with self.subTest(fields=fields):
                self.api_job(**fields)
                self.assertIsNone(self.merging())
        self.profile(DOCKER)
        self.api_job()
        self.assertIsNone(self.merging(), "an API job of any other project has no home test")
        self.api_job()
        with mock.patch.object(board, "prompt_growth_refusal", return_value="not merging: a prompt file grew"):
            self.assertEqual(self.merging(), "not merging: a prompt file grew", "the older refusal still holds")

    def test_merging_refused_until_home_review_for_page_diff(self):
        def tested():
            head = self.git("rev-parse", "HEAD")
            (self.folder / "home-test.json").write_text(json.dumps({"head": head, "exit": 0}))
            self.api_job()
            return head

        def refusal(paths, head):
            return (f"not merging: the cloud could not render these pages or run these specs: {paths}. Run the Check gate, "
                    f"E2E included, and a review round in the worktree, then write {head} as the first line of "
                    "jobs/001-a/home-review.md")

        tested()
        self.assertIsNone(self.merging(), "src/a.ts alone needs no home review")
        old = self.commit("src/app/Page.TSX")
        head = tested()
        self.assertEqual(self.merging(), refusal("src/app/Page.TSX", head))
        review = self.folder / "home-review.md"
        review.write_text(f"reviewed\n{head}\n")
        self.assertEqual(self.merging(), refusal("src/app/Page.TSX", head), "only the first line counts")
        review.write_text(f"{head}\nall green\n")
        self.assertIsNone(self.merging())
        for name in ("web/e2e/caf\u00e9.ts", "public/x.html", "src/x.css", "e2e/cart.spec.ts"):
            self.commit(name)
        head = tested()
        self.assertEqual(self.merging(), refusal("e2e/cart.spec.ts, public/x.html, src/app/Page.TSX, src/x.css, "
                                                 "web/e2e/caf\u00e9.ts", head), "a review of an older HEAD does not count")
        self.git("branch", "-f", "base", old)
        self.git("rm", "-q", "src/app/Page.TSX", "web/e2e/caf\u00e9.ts", "public/x.html", "src/x.css", "e2e/cart.spec.ts")
        self.git("commit", "-qm", "remove the pages")
        self.assertEqual(self.merging_after(tested), refusal("src/app/Page.TSX", tested()), "a deleted page counts")
        self.git("reset", "-q", "--hard", old)
        self.git("mv", "src/app/Page.TSX", "src/app/page.ts")
        self.git("commit", "-qm", "rename the page")
        self.assertEqual(self.merging_after(tested), refusal("src/app/Page.TSX", tested()), "a page renamed away counts")
        review.unlink()
        for base in ("no-such-ref", None):
            with self.subTest(base=base):
                self.api_job(base=base)
                self.assertIn("could not render these pages", self.merging(), "a diff git cannot read is refused")

    def merging_after(self, step):
        step()
        return self.merging()


class CloudProofTest(CloudDatabaseBase):
    def setUp(self):
        super().setUp()
        self.profile(DOCKER + LINES)

    def manual(self):
        return [i["text"] for i in board.read_manual(self.root)[1]]

    def proof(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return board.cmd_cloud_proof(self.root), out.getvalue()

    def test_cloud_proof_hold_one_job(self):
        self.write_board()
        self.assertIsNone(board.cloud_proof_hold(self.root), "no proof job yet")
        board.cloud_proof_record(self.root, "001-a")
        held = "cloud proof: job 001-a is the one proof job until project.md says `- Cloud proof: passed`"
        self.assertEqual(board.cloud_proof_hold(self.root), held, "a job missing from the board is not aborted")
        for stage in ("cloud", "needs-human", "done"):
            with self.subTest(stage=stage):
                self.write_board({"id": "000-old", "stage": "aborted"}, {"id": "001-a", "stage": stage})
                self.assertEqual(board.cloud_proof_hold(self.root), held)
        for text in ("[]", "{", "{}", '{"job": ""}', '{"job": 5}'):
            with self.subTest(text=text):
                (self.root / "cloud-proof.json").write_text(text)
                self.assertEqual(board.cloud_proof_hold(self.root), "cloud proof: cloud-proof.json is unreadable")
        board.cloud_proof_record(self.root, "001-a")
        self.profile(DOCKER + LINES + "- Cloud proof: failed\n")
        self.assertEqual(board.cloud_proof_hold(self.root), held)
        self.profile(DOCKER + LINES + "- Cloud proof: passed\n")
        self.assertIsNone(board.cloud_proof_hold(self.root))
        self.profile(DOCKER)
        self.assertIsNone(board.cloud_proof_hold(self.root), "no Cloud database project")

    def test_cloud_proof_requeued_job_allows_another(self):
        board.cloud_proof_record(self.root, "001-a")
        self.write_board({"id": "001-a", "stage": "aborted"})
        self.assertIsNone(board.cloud_proof_hold(self.root))
        board.cloud_proof_record(self.root, "002-a")
        self.assertIn("job 002-a", board.cloud_proof_hold(self.root))

    def test_cloud_proof_cost_reported_once(self):
        text = ('Cloud proof job {} merged; API cost ${} (cap ${}). To open the rest of the backlog to the cloud, add '
                f'"- Cloud proof: passed" to {self.root.resolve()}/project.md.')
        board.cloud_proof_report(self.root)
        board.cloud_proof_record(self.root, "001-a")
        for job in ({"stage": "cloud", "apiCost": 1.5}, {"stage": "done"}, {"stage": "done", "apiCost": None}):
            with self.subTest(job=job):
                self.write_board({"id": "001-a", **job})
                board.cloud_proof_report(self.root)
                self.assertEqual(self.manual(), [])
        self.write_board({"id": "001-a", "stage": "done", "apiCost": 1.5, "apiCap": 8.0})
        board.cloud_proof_report(self.root)
        self.assertEqual(self.manual(), [text.format("001-a", "1.50", "8")])
        path = self.root / "manual-checks.md"
        path.write_text(path.read_text().replace("- [ ]", "- [x]"))
        board.cloud_proof_report(self.root)
        self.assertEqual(len(self.manual()), 1, "a ticked item is not added again")
        board.cloud_proof_record(self.root, "002-a")
        self.write_board({"id": "002-a", "stage": "done", "apiCost": 0})
        board.cloud_proof_report(self.root)
        self.assertEqual(self.manual()[1:], [text.format("002-a", "0.00", "unknown")], "a new proof job reports its own cost")

    def test_cloud_proof_command_exit_codes(self):
        self.write_board()
        self.assertEqual(self.proof(), (75, "cloud proof: no proof job yet\n"))
        board.cloud_proof_record(self.root, "001-a")
        self.assertEqual(self.proof(), (75, "cloud proof: job 001-a, not on the board, no API cost yet\n"))
        for job, want in (({"stage": "cloud", "apiCost": 2}, (75, "cloud proof: job 001-a, cloud, API cost $2.00\n")),
                          ({"stage": "done"}, (75, "cloud proof: job 001-a, done, no API cost yet\n")),
                          ({"stage": "done", "apiCost": 2.345}, (0, "cloud proof: job 001-a, done, API cost $2.35\n"))):
            with self.subTest(job=job):
                self.write_board({"id": "001-a", **job})
                self.assertEqual(self.proof(), want)
        r = subprocess.run([sys.executable, board.__file__, "--dir", str(self.root), "cloud-proof"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, "cloud proof: job 001-a, done, API cost $2.35\n"), r.stderr)
        (self.root / "cloud-proof.json").write_text("{")
        self.assertEqual(self.proof(), (75, "cloud proof: cloud-proof.json is unreadable\n"))


if __name__ == "__main__":
    unittest.main()
