"""Job 1851: board.py port-sweep files a port item in the `- Port to:` project's backlog for every merged PR on the
default branch after `- Port since:` that no backlog line or target commit covers, and serve.py port_sweep_tick runs
it on the watchdog timer, skipping a project whose default branch head has not moved."""
import io, json, os, subprocess, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real home
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))  # never the real pulse.log
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ.pop("SCRUM_SHOP", None)  # a shop Mac sets it; the sweep files nothing there
os.environ.pop("CLAUDE_CODE_REMOTE", None)
os.environ.pop("SCRUM_API_WORKER", None)
import serve  # noqa: E402

board = serve.board
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
TAIL = " from owa main onto main; a file this repo deleted stays deleted; where this repo moved or split a file, apply the change at its new place by hand, never drop it; the PR body names the commit and every file applied by hand."


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, **GIT_ENV}).stdout.strip()


def commit(repo, subject, body=""):
    git(repo, "commit", "-q", "--allow-empty", "-m", subject, *(["-m", body] if body else []))
    return git(repo, "rev-parse", "HEAD")


class PortSweepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.src, self.tgt = base / "owa", base / "billmeez"
        for repo in (self.src, self.tgt):
            (repo / "scrum").mkdir(parents=True)
            git(repo, "init", "-q", "-b", "main")
            commit(repo, "start")
        since = git(self.src, "rev-parse", "HEAD")
        (self.src / "scrum" / "project.md").write_text(
            f"# Project\n- Test: none\n- Port to: {self.tgt}\n- Port since: {since[:9]} (billmeez start)\n")
        pr = "https://github.com/me/owa/pull/"
        (self.src / "scrum" / "board.json").write_text(json.dumps({"jobs": [
            {"id": "2599-bundled", "stage": "done", "pr": pr + "11"},
            {"id": "2604-by-pr", "stage": "done", "pr": pr + "12"},
            {"id": "2603-uncovered", "stage": "done", "pr": pr + "13"}]}))
        self.backlog = self.tgt / "scrum" / "backlog.md"
        self.backlog.write_text("# Backlog\n"
                                "- [ ] Port owa jobs 2599 (one), 2597, 2600 by hand {#ab12}\n"
                                "- [x] Port owa PR #12 (by hand) → 007-port\n")
        self.shas = [commit(self.src, "Bundled fix (#11)"), commit(self.src, "Fix by PR (#12)"),
                     commit(self.src, "Fix the user's thing (#13)")]
        env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(base / "projects.json"), SCRUM_PULSE=str(base / "pulse.log"))
        env.start()
        self.addCleanup(env.stop)
        (base / "projects.json").write_text(json.dumps([str(self.src), str(self.tgt)]))
        serve.PORT_SWEPT.clear()

    def open_items(self):
        return [i for i in board.read_backlog(self.tgt / "scrum")[1] if not i["done"]]

    def test_files_only_the_uncovered_merge_once(self):
        self.assertEqual(board.cmd_port_sweep(), ["Port owa job 2603 (Fix the users thing, PR #13): cherry-pick squash "
                                                  f"commit {self.shas[2]}" + TAIL])
        items = self.open_items()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1]["text"], f"Port owa job 2603 (Fix the users thing, PR #13): cherry-pick squash commit "
                                           f"{self.shas[2]}" + TAIL)
        self.assertEqual(items[1]["needs"], ["s37g"])
        before = self.backlog.read_text()
        self.assertEqual(board.cmd_port_sweep(), [])
        self.assertEqual(self.backlog.read_text(), before)

    def commit_file(self, subject, name):
        (self.src / name).write_text(subject)
        git(self.src, "add", name)
        return commit(self.src, subject)

    def test_item_text_carries_the_upstream_diff_size(self):
        sha = self.commit_file("Two lines (#31)", "size.ts")
        (self.src / "size.ts").write_text("a\nb\nc\n")
        git(self.src, "add", "size.ts")
        sha2 = commit(self.src, "Grow it (#32)")
        texts = board.cmd_port_sweep()
        by_sha = {s: next(t for t in texts if s in t) for s in (sha, sha2)}
        self.assertTrue(by_sha[sha].endswith(TAIL + " (upstream diff: 1 files, +1/-0)"))
        self.assertTrue(by_sha[sha2].endswith(TAIL + " (upstream diff: 1 files, +3/-1)"))
        self.assertEqual(board.cmd_port_sweep(), [])  # the same text again is not filed twice

    def test_second_commit_sharing_a_file_needs_the_first_item(self):
        a = self.commit_file("Touch shared (#21)", "shared.ts")
        b = self.commit_file("Touch shared again (#22)", "shared.ts")
        board.cmd_port_sweep()
        by_sha = {next(s for s in (a, b) if s in i["text"]): i for i in self.open_items() if a in i["text"] or b in i["text"]}
        self.assertEqual(by_sha[a]["needs"], ["s37g"])
        self.assertEqual(by_sha[b]["needs"], ["s37g", by_sha[a]["id"]])

    def test_owa_now_job_item_is_p5_and_keeps_needs_others_stay_at_most_p3(self):
        """Job 2394: a source job whose feature.md holds `OWA now` files at p:5 (by Trevor), keeping its {needs}."""
        job = self.src / "scrum" / "jobs" / "2603-uncovered"
        job.mkdir(parents=True)
        (job / "feature.md").write_text("Fix the thing\n\nOWA now: the shop needs it before the move.\n")
        a = self.commit_file("Other job (#14)", "other.ts")
        board.cmd_port_sweep()
        items = {s: i for s in (self.shas[2], a) for i in self.open_items() if s in i["text"]}
        self.assertEqual(items[self.shas[2]]["priority"], 5)
        self.assertEqual(items[self.shas[2]]["needs"], ["s37g"])
        self.assertEqual(items[self.shas[2]]["by"], "t")
        self.assertLessEqual(items[a]["priority"] or 0, 3)
        self.assertNotEqual(items[a]["by"], "t")

    def test_commits_with_no_shared_file_get_no_extra_needs(self):
        a = self.commit_file("Touch one (#21)", "one.ts")
        b = self.commit_file("Touch two (#22)", "two.ts")
        board.cmd_port_sweep()
        items = {s: i for s in (a, b) for i in self.open_items() if s in i["text"]}
        self.assertEqual(items[a]["needs"], ["s37g"])
        self.assertEqual(items[b]["needs"], ["s37g"])

    def test_later_commit_needs_an_open_item_already_in_the_target_backlog(self):
        a = self.commit_file("Touch shared (#21)", "shared.ts")
        with self.backlog.open("a") as f:
            f.write(f"- [ ] Port owa job 2700 (x, PR #21): cherry-pick squash commit {a} from owa main onto main {{#zz99}}\n")
        b = self.commit_file("Touch shared again (#22)", "shared.ts")
        board.cmd_port_sweep()
        item = next(i for i in self.open_items() if b in i["text"])
        self.assertEqual(item["needs"], ["s37g", "zz99"])

    def test_older_commit_does_not_wait_on_a_newer_open_item(self):
        a = self.commit_file("Touch shared (#21)", "shared.ts")
        b = self.commit_file("Touch shared again (#22)", "shared.ts")
        with self.backlog.open("a") as f:
            f.write(f"- [ ] Port owa job 2700 (x, PR #22): cherry-pick squash commit {b} from owa main onto main {{#zz99}}\n")
        board.cmd_port_sweep()
        item = next(i for i in self.open_items() if a in i["text"])
        self.assertEqual(item["needs"], ["s37g"])

    def test_concurrent_sweep_filing_first_leaves_one_line(self):
        real = board.cmd_backlog_add
        def racing(root, items, *a, **kw):  # another sweep files the same item after this one's coverage read
            real(root, items)
            return real(root, items, *a, **kw)
        with mock.patch.object(board, "cmd_backlog_add", side_effect=racing):
            self.assertEqual(board.cmd_port_sweep(), [])
        items = self.open_items()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1]["text"], f"Port owa job 2603 (Fix the users thing, PR #13): cherry-pick squash commit "
                                           f"{self.shas[2]}" + TAIL)

    def test_concurrent_sweep_winning_the_add_still_gives_a_later_overlap_its_needs(self):
        a = self.commit_file("Touch shared (#21)", "shared.ts")
        b = self.commit_file("Touch shared again (#22)", "shared.ts")
        real = board.cmd_backlog_add
        def racing(root, items, *args, **kw):  # another sweep files the first item just before this one's add
            if a in items[0]:
                real(root, items)
            return real(root, items, *args, **kw)
        with mock.patch.object(board, "cmd_backlog_add", side_effect=racing):
            board.cmd_port_sweep()
        first = next(i for i in self.open_items() if a in i["text"])
        second = next(i for i in self.open_items() if b in i["text"])
        self.assertEqual(second["needs"], ["s37g", first["id"]])

    def test_target_commit_naming_short_sha_covers_and_no_job_uses_pr(self):
        sha4 = commit(self.src, "Hand merge with no job (#14)")
        git(self.tgt, "commit", "-q", "--allow-empty", "-m", f"Port 'Fix the users thing'\n\nCherry-picks {self.shas[2][:9]}.")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(board.cmd_port_sweep(dry_run=True), [f"Port owa PR #14 (Hand merge with no job, PR #14): "
                                                                   f"cherry-pick squash commit {sha4}" + TAIL])
        self.assertEqual(len(self.open_items()), 1)  # a dry run writes nothing
        self.assertIn(f"Port owa PR #14 (Hand merge with no job, PR #14): cherry-pick squash commit {sha4}", out.getvalue())

    def test_commit_with_no_pr_number_is_keyed_by_sha_and_covered_by_backlog_or_target(self):
        a, b = commit(self.src, "Push straight to main"), commit(self.src, "Another direct push")
        with self.backlog.open("a") as f:
            f.write(f"- [ ] Port owa commit {b[:9]} by hand\n- [ ] Port other PR #13 and {a[:9]}x job 2603\n")
        out = board.cmd_port_sweep(dry_run=True)
        self.assertEqual(len(out), 2)  # PR #13 stays open: the other project's line does not cover it
        self.assertEqual(out[1], f"Port owa commit {a[:9]} (Push straight to main): cherry-pick commit {a} from owa main "
                                 "onto main; a file this repo deleted stays deleted; where this repo moved or split a file, apply the change at its new place by hand, never drop it; the PR body names the commit and every file applied by hand.")
        git(self.tgt, "commit", "-q", "--allow-empty", "-m", f"Port\n\nCherry-picks {a[:9]}.")
        self.assertEqual(len(board.cmd_port_sweep(dry_run=True)), 1)

    def test_project_without_port_since_gets_no_sweep(self):
        (self.src / "scrum" / "project.md").write_text(f"# Project\n- Port to: {self.tgt}\n")
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(board.cmd_port_sweep(), [])
        self.assertEqual(len(self.open_items()), 1)
        self.assertIn("port-sweep: owa: has `- Port to:` but no `- Port since: <sha>` line; nothing swept", err.getvalue())

    def test_cli_prints_one_line_per_item_filed(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(board, "spawn_estimates"):
            board.main(["port-sweep"])
        self.assertEqual(out.getvalue().count("\n"), 1)
        self.assertIn("Port owa job 2603 (Fix the users thing, PR #13)", out.getvalue())

    def test_tick_skips_until_the_default_branch_head_moves(self):
        root = self.src / "scrum"
        est = mock.patch.object(board, "spawn_estimates")
        est.start()
        self.addCleanup(est.stop)
        self.assertEqual(len(serve.port_sweep_tick("owa", self.src, root)), 1)
        with mock.patch.object(board, "_git", wraps=board._git) as spy:
            self.assertEqual(serve.port_sweep_tick("owa", self.src, root), [])
        self.assertFalse([c for c in spy.call_args_list if "log" in c.args], "an unmoved head runs no git log")
        commit(self.src, "Another fix (#15)")
        filed = serve.port_sweep_tick("owa", self.src, root)
        self.assertEqual(len(filed), 1)
        self.assertTrue(filed[0].startswith("Port owa PR #15 (Another fix, PR #15)"), filed)

    def test_tick_warns_once_per_project_when_port_since_is_missing(self):
        (self.src / "scrum" / "project.md").write_text(f"# Project\n- Port to: {self.tgt}\n")
        serve.PORT_WARNED.clear()
        err = io.StringIO()
        with redirect_stderr(err):
            serve.port_sweep_tick("owa", self.src, self.src / "scrum")
            serve.port_sweep_tick("owa", self.src, self.src / "scrum")
        line = "port-sweep: owa: has `- Port to:` but no `- Port since: <sha>` line; nothing swept"
        self.assertEqual(err.getvalue().count(line), 1)


if __name__ == "__main__":
    unittest.main()
