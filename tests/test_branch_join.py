"""board.py join-branch (job 3401): when GitHub's copy of a job branch holds commits the worktree lacks, the command
joins them and says whether the joined code still matches what was reviewed. Real temporary repos: a bare origin, the
job's worktree (this Mac) and a second clone (the shop Mac)."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "skills" / "trevskills-scrum" / "board.py"
sys.path.insert(0, str(BOARD.parent))
os.environ["SCRUM_MUTE"] = "1"
os.environ.pop("SCRUM_SHOP", None)
import board  # noqa: E402

APP = "".join(f"app line {i}\n" for i in range(1, 11))  # line 1 is the job's change, line 9 is main's


def git(cwd, *args, check=True):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=60)
    if check and r.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout.strip()


def write(repo, rel, text):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def commit(repo, rel, text, msg):
    write(repo, rel, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def edit_line(repo, rel, n, text):
    lines = (Path(repo) / rel).read_text().splitlines(keepends=True)
    lines[n - 1] = text + "\n"
    return "".join(lines)


class BranchJoinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        cfg = t / "gitconfig"
        cfg.write_text("[user]\n\tname = Test\n\temail = test@example.com\n[commit]\n\tgpgsign = false\n"
                       "[init]\n\tdefaultBranch = main\n")
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(cfg), "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.origin = t / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.main = t / "seed"  # whoever lands work on main
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.main)], check=True, capture_output=True)
        git(self.main, "checkout", "-q", "-b", "main")
        commit(self.main, "app.txt", APP, "seed app")
        commit(self.main, "lib.txt", "lib 1\n", "seed lib")
        git(self.main, "push", "-q", "origin", "main")
        self.root = t / "scrum"
        self.id = board.cmd_new(self.root, "join me")
        self.branch = f"scrum/{self.id}"
        self.a = t / "a"  # the job worktree on this Mac
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.a)], check=True, capture_output=True)
        git(self.a, "checkout", "-q", "-b", self.branch)
        commit(self.a, "app.txt", edit_line(self.a, "app.txt", 1, "app line 1 job"), "job change")
        git(self.a, "push", "-q", "-u", "origin", self.branch)
        self.b = t / "b"  # the shop Mac's clone of the same job branch
        subprocess.run(["git", "clone", "-q", "-b", self.branch, str(self.origin), str(self.b)], check=True,
                       capture_output=True)
        d = self.root / "jobs" / self.id / "round-1"
        d.mkdir(parents=True)
        (d / "review-code.md").write_text("VERDICT: PASS\n")
        board.cmd_set(self.root, self.id, [f"worktree={self.a}", "base=origin/main", "round=1", "stage=merging"])

    def job(self):
        return next(j for j in board.read_board(self.root)["jobs"] if j["id"] == self.id)

    def stage_limit(self):
        j = self.job()
        return j["stage"], j["limit"]

    def head(self, repo=None):
        return git(repo or self.a, "rev-parse", "HEAD")

    def land_on_main(self, rel, text, msg="main work"):
        git(self.main, "pull", "-q", "--no-rebase", "origin", "main")
        commit(self.main, rel, text, msg)
        git(self.main, "push", "-q", "origin", "main")

    def shop_merges_main(self, push=True):
        git(self.b, "fetch", "-q", "origin")
        git(self.b, "merge", "-q", "--no-edit", "origin/main")
        if push:
            git(self.b, "push", "-q", "origin", self.branch)

    def join(self):
        return board.cmd_join_branch(self.root, self.id)

    # --- criterion 1 ---
    def test_cli_prints_one_json_object_and_exits_0(self):
        r = subprocess.run([sys.executable, str(BOARD), "--dir", str(self.root), "join-branch", self.id],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(sorted(out), ["files", "outcome", "prisma", "why"])
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("none", [], False))

    def test_refuses_aborted_paused_and_no_worktree(self):
        other = board.cmd_new(self.root, "no worktree")
        with self.assertRaises(SystemExit) as e:
            board.cmd_join_branch(self.root, other)
        self.assertIn("has no worktree on the board", str(e.exception))
        board.cmd_set(self.root, other, [f"worktree={self.a}"])
        with self.assertRaises(SystemExit) as e:
            board.cmd_join_branch(self.root, other)
        self.assertIn("has no base on the board", str(e.exception))
        with board.locked_board(self.root) as b:
            board.find(b, self.id)["paused"] = True
        self.shop_merges_main()
        with self.assertRaises(SystemExit) as e:
            self.join()
        self.assertIn("paused by Trevor", str(e.exception))
        with board.locked_board(self.root) as b:
            j = board.find(b, self.id)
            j.pop("paused")
            j["stage"] = "aborted"
        before = self.head()
        with self.assertRaises(SystemExit) as e:
            self.join()
        self.assertIn("aborted by Trevor", str(e.exception))
        self.assertEqual(self.head(), before)

    def test_base_branch_from_project_md(self):
        git(self.main, "checkout", "-q", "-b", "dev")
        commit(self.main, "lib.txt", "lib dev\n", "dev work")
        git(self.main, "push", "-q", "origin", "dev")
        git(self.b, "fetch", "-q", "origin")
        git(self.b, "merge", "-q", "--no-edit", "origin/dev")
        git(self.b, "push", "-q", "origin", self.branch)
        (self.root / "project.md").write_text("# p\n- Base branch: dev\n")
        out = self.join()
        self.assertEqual(out["outcome"], "joined", out)
        self.assertEqual(git(self.a, "rev-parse", "origin/dev"), git(self.main, "rev-parse", "dev"))

    def test_no_default_branch_is_none(self):
        self.shop_merges_main()
        before = self.head()
        (self.root / "project.md").write_text("# p\n- Base branch: -main\n")  # never a git option
        out = self.join()
        self.assertEqual((out["outcome"], out["why"]), ("none", "no default branch at origin"))
        (self.root / "project.md").write_text("# p\n")
        git(self.a, "remote", "set-head", "origin", "-d")
        git(self.a, "update-ref", "-d", "refs/remotes/origin/main")
        out = self.join()
        self.assertEqual((out["outcome"], out["why"]), ("none", "no default branch at origin"))
        self.assertEqual(self.head(), before)
        self.assertEqual(self.stage_limit(), ("merging", 2))

    # --- criterion 2 ---
    def test_base_merge_without_reviewed_change_joins(self):
        self.land_on_main("lib.txt", "lib 2\n")
        self.shop_merges_main()
        self.land_on_main("other.txt", "other\n")
        git(self.a, "fetch", "-q", "origin")
        git(self.a, "merge", "-q", "--no-edit", "origin/main")
        before, remote = self.head(), self.head(self.b)
        refused = subprocess.run(["git", "-C", str(self.a), "push", "-q", "origin", self.branch], capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        out = self.join()
        self.assertEqual(out, {"outcome": "joined", "why": out["why"], "files": [], "prisma": False})
        self.assertEqual(self.stage_limit(), ("merging", 2))
        git(self.a, "merge-base", "--is-ancestor", before, "HEAD")
        git(self.a, "merge-base", "--is-ancestor", remote, "HEAD")
        self.assertEqual((self.a / "app.txt").read_text(), edit_line(self.a, "app.txt", 1, "app line 1 job"))
        pushed = subprocess.run(["git", "-C", str(self.a), "push", "-q", "origin", self.branch], capture_output=True)
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertEqual(git(self.origin, "rev-parse", self.branch), self.head())

    def test_same_main_merged_twice_joins(self):
        self.land_on_main("lib.txt", "lib 2\n")
        self.shop_merges_main()
        git(self.a, "fetch", "-q", "origin")
        git(self.a, "merge", "-q", "-m", "Merge main on this Mac", "origin/main")  # same second: a twin sha otherwise
        self.assertNotEqual(self.head(), self.head(self.b))
        tree = git(self.a, "rev-parse", "HEAD^{tree}")
        self.assertEqual(tree, git(self.b, "rev-parse", "HEAD^{tree}"))
        out = self.join()
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("joined", [], False))
        self.assertEqual(git(self.a, "rev-parse", "HEAD^{tree}"), tree)
        git(self.a, "merge-base", "--is-ancestor", self.head(self.b), "HEAD")
        self.assertEqual(self.stage_limit(), ("merging", 2))
        self.assertEqual(len(git(self.a, "worktree", "list").splitlines()), 1)  # no throwaway worktree left

    # --- criterion 3 ---
    def test_base_merge_changing_reviewed_file_needs_review(self):
        self.land_on_main("app.txt", edit_line(self.main, "app.txt", 9, "app line 9 main"))
        self.shop_merges_main()
        commit(self.a, "notes.txt", "notes\n", "more job work")
        seen = []
        real = board._git

        def spy(wt, *args):
            if args and args[0] == "merge":
                seen.append(self.stage_limit())
            return real(wt, *args)
        with mock.patch.object(board, "_git", side_effect=spy):
            out = self.join()
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("review", ["app.txt"], False))
        self.assertEqual(seen, [("check", 2)])  # written before the merge ran
        self.assertEqual(self.stage_limit(), ("check", 2))
        self.assertIn("app line 9 main", (self.a / "app.txt").read_text())
        self.assertIn("app line 1 job", (self.a / "app.txt").read_text())

    def test_review_raises_limit_to_round_plus_one(self):
        board.cmd_set(self.root, self.id, ["round=3"])
        git(self.b, "pull", "-q")
        commit(self.b, "extra.txt", "extra\n", "shop work")
        git(self.b, "push", "-q", "origin", self.branch)
        out = self.join()
        self.assertEqual(out["outcome"], "review")
        self.assertEqual(self.stage_limit(), ("check", 4))

    def test_non_base_commit_needs_review(self):
        commit(self.b, "extra.txt", "extra\n", "shop work")
        git(self.b, "push", "-q", "origin", self.branch)
        commit(self.a, "notes.txt", "notes\n", "more job work")
        out = self.join()
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("review", [], False))
        self.assertEqual(self.stage_limit(), ("check", 2))
        self.assertTrue((self.a / "extra.txt").is_file())

    def test_hand_edited_merge_needs_review(self):
        self.land_on_main("lib.txt", "lib 2\n")
        git(self.b, "fetch", "-q", "origin")
        git(self.b, "merge", "-q", "--no-commit", "origin/main")
        write(self.b, "lib.txt", "lib 2 hand edit\n")
        git(self.b, "add", "-A")
        git(self.b, "commit", "-q", "--no-edit")
        git(self.b, "push", "-q", "origin", self.branch)
        out = self.join()
        self.assertEqual((out["outcome"], out["files"]), ("review", []))
        self.assertEqual(self.stage_limit(), ("check", 2))

    def test_merge_with_parent_not_on_base_needs_review(self):
        commit(self.a, "notes.txt", "notes\n", "more job work")
        git(self.a, "push", "-q", "origin", "HEAD:refs/heads/side")
        git(self.b, "fetch", "-q", "origin")
        git(self.b, "merge", "-q", "--no-ff", "--no-edit", "origin/side")  # a clean merge, but of no main commit
        git(self.b, "push", "-q", "origin", self.branch)
        out = self.join()
        self.assertEqual((out["outcome"], out["files"]), ("review", []))

    def test_octopus_merge_needs_review(self):
        self.land_on_main("lib.txt", "lib 2\n")
        git(self.b, "fetch", "-q", "origin")
        git(self.b, "checkout", "-q", "-b", "side", "HEAD~1")  # off neither tip, so git keeps all three parents
        commit(self.b, "side.txt", "side\n", "side work")
        git(self.b, "checkout", "-q", self.branch)
        git(self.b, "merge", "-q", "--no-edit", "origin/main", "side")
        self.assertEqual(len(git(self.b, "rev-list", "--parents", "-n", "1", "HEAD").split()), 4)
        git(self.b, "push", "-q", "origin", self.branch)
        out = self.join()
        self.assertEqual(out["outcome"], "review")

    def test_review_keeps_a_higher_limit_and_drops_the_stage_outcome(self):
        board.cmd_set(self.root, self.id, ["limit=5", "outcome=merging went fine"])
        commit(self.b, "extra.txt", "extra\n", "shop work")
        git(self.b, "push", "-q", "origin", self.branch)
        out = self.join()
        self.assertEqual(out["outcome"], "review")
        self.assertEqual(self.stage_limit(), ("check", 5))
        self.assertNotIn("outcome", self.job())

    def test_failed_merge_never_undoes_another_board_write(self):
        commit(self.b, "extra.txt", "extra\n", "shop work")
        git(self.b, "push", "-q", "origin", self.branch)
        write(self.a, "extra.txt", "untracked here\n")
        real = board._git

        def spy(wt, *args):
            if args and args[0] == "merge":  # another writer moves the job while the merge runs
                with board.locked_board(self.root) as b:
                    board.find(b, self.id)["stage"] = "build"
            return real(wt, *args)
        with mock.patch.object(board, "_git", side_effect=spy):
            out = self.join()
        self.assertEqual(out["outcome"], "none")
        self.assertEqual(self.job()["stage"], "build")

    def test_git_errors_raise(self):
        with self.assertRaises(ValueError):
            board._is_ancestor(self.a, "no-such-ref", "HEAD")
        with self.assertRaisesRegex(ValueError, "no-such-ref|worktree add"):
            board._merged_tree(self.a, "no-such-ref", "HEAD")
        self.assertEqual(git(self.a, "worktree", "list").count("\n"), 0)  # the throwaway worktree is gone

    # --- criterion 4 ---
    def test_conflict_left_for_builder(self):
        commit(self.b, "app.txt", edit_line(self.b, "app.txt", 1, "app line 1 shop"), "shop change")
        git(self.b, "push", "-q", "origin", self.branch)
        commit(self.a, "app.txt", edit_line(self.a, "app.txt", 1, "app line 1 job again"), "job again")
        before = self.head()
        out = self.join()
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("conflict", ["app.txt"], False))
        self.assertEqual(self.stage_limit(), ("build", 2))
        merge_head = git(self.a, "rev-parse", "MERGE_HEAD")
        self.assertEqual(merge_head, self.head(self.b))
        self.assertEqual(self.head(), before)
        calls = []
        real = board._git

        def spy(wt, *args):
            calls.append(args[0])
            return real(wt, *args)
        updated = self.job()["updatedAt"]
        with mock.patch.object(board, "_git", side_effect=spy):
            again = self.join()
        self.assertEqual((again["outcome"], again["files"]), ("conflict", ["app.txt"]))
        self.assertNotIn("merge", calls)
        self.assertNotIn("fetch", calls)
        self.assertEqual(git(self.a, "rev-parse", "MERGE_HEAD"), merge_head)
        self.assertEqual(self.job()["updatedAt"], updated)

    def test_conflict_reports_prisma_change(self):
        write(self.b, "prisma/schema.prisma", "model A {}\n")
        commit(self.b, "app.txt", edit_line(self.b, "app.txt", 1, "app line 1 shop"), "shop change")
        git(self.b, "push", "-q", "origin", self.branch)
        commit(self.a, "app.txt", edit_line(self.a, "app.txt", 1, "app line 1 job again"), "job again")
        out = self.join()
        self.assertEqual((out["outcome"], out["prisma"]), ("conflict", True))
        self.assertEqual(self.join()["prisma"], True)  # the re-run reads the merge in progress

    # --- criterion 5 ---
    def test_push_refused_for_another_reason_is_none(self):
        hook = self.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\necho protected >&2\nexit 1\n")
        hook.chmod(0o755)
        commit(self.a, "notes.txt", "notes\n", "more job work")
        refused = subprocess.run(["git", "-C", str(self.a), "push", "-q", "origin", self.branch], capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        before = self.head()
        out = self.join()
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("none", [], False))
        self.assertIn("nothing", out["why"])
        self.assertEqual(self.head(), before)
        self.assertEqual(self.stage_limit(), ("merging", 2))

    def test_unreachable_origin_is_none(self):
        self.shop_merges_main()
        git(self.a, "remote", "set-url", "origin", str(Path(self.tmp.name) / "gone.git"))
        before = self.head()
        out = self.join()
        self.assertEqual((out["outcome"], out["files"], out["prisma"]), ("none", [], False))
        self.assertIn("fetch", out["why"])
        self.assertEqual(self.head(), before)
        git(self.a, "remote", "set-url", "origin", str(self.origin))
        git(self.origin, "branch", "-D", self.branch)
        out = self.join()
        self.assertEqual(out["outcome"], "none")
        self.assertIn("fetch", out["why"])
        self.assertEqual(self.head(), before)
        self.assertEqual(self.stage_limit(), ("merging", 2))

    def test_dirty_worktree_is_none(self):
        commit(self.b, "extra.txt", "extra\n", "shop work")
        git(self.b, "push", "-q", "origin", self.branch)
        write(self.a, "lib.txt", "uncommitted\n")
        before = self.head()
        out = self.join()
        self.assertEqual((out["outcome"], out["files"]), ("none", []))
        self.assertIn("uncommitted", out["why"])
        self.assertEqual(self.head(), before)
        self.assertEqual((self.a / "lib.txt").read_text(), "uncommitted\n")
        self.assertFalse((self.a / "extra.txt").exists())
        self.assertEqual(self.stage_limit(), ("merging", 2))

    def test_merge_failing_without_conflict_is_none(self):
        commit(self.b, "extra.txt", "extra\n", "shop work")
        git(self.b, "push", "-q", "origin", self.branch)
        write(self.a, "extra.txt", "untracked here\n")  # git refuses to overwrite it, with no unmerged path
        before = self.head()
        out = self.join()
        self.assertEqual((out["outcome"], out["files"]), ("none", []))
        self.assertIn("merge", out["why"])
        self.assertEqual(self.head(), before)
        self.assertEqual((self.a / "extra.txt").read_text(), "untracked here\n")
        self.assertEqual(self.stage_limit(), ("merging", 2))
        self.assertEqual(git(self.a, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False), "")

    # --- criterion 6 ---
    def test_join_reports_prisma_change(self):
        self.land_on_main("prisma/schema.prisma", "model A {}\n")
        self.shop_merges_main()
        out = self.join()
        self.assertEqual((out["outcome"], out["prisma"]), ("joined", True))

    def test_join_without_prisma_change_reports_false(self):
        self.land_on_main("notprisma/schema.txt", "x\n")
        self.shop_merges_main()
        out = self.join()
        self.assertEqual((out["outcome"], out["prisma"]), ("joined", False))


if __name__ == "__main__":
    unittest.main()
