"""Job 1917: an API (Managed Agents) cloud job pushes branches only, so this Mac's `board.py cloud-sync` reads its
jobs/<id>/api-result.json from the scrum-artifacts/<id> branch, opens its `[scrum <id>]` PR, posts the needs-human
comment and label, and the existing _cloud_plan rules then move the job. gh is a fake GitHub here; api_result's two
tests fetch from a local bare repo. No test reaches the network."""
import copy, io, json, os, re, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
tempfile.tempdir = os.path.realpath(tempfile.gettempdir())
os.environ["SCRUM_MUTE"] = "1"
os.environ.pop("SCRUM_SHOP", None)
os.environ.setdefault("SCRUM_PS", os.devnull)
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
os.environ.setdefault("SCRUM_HEAVY_STEPS_LOG", os.path.join(tempfile.mkdtemp(), "heavy-steps.log"))
import board  # noqa: E402

NO_RESULT = {"outcome": "needs-human",
             "reason": "API job left no readable result. Fix: read its session, then rework or abort the job."}
MARK = "<!-- scrum needs-human -->"
PULLS = "repos/{owner}/{repo}/pulls?state=all&per_page=100&sort=created&direction=desc"
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class FakeGitHub:
    """A thread-safe stand-in for board.gh_api over one repo `o/r` whose default branch is `trunk`. fail maps a call
    kind (meta, create, comment, label, pulls) to how many of its next calls raise GhError."""

    def __init__(self):
        self.prs, self.comments, self.calls, self.fail = [], {}, [], {}
        self.lock = threading.Lock()
        self.on_create = None  # called (outside the lock) before a create is applied

    def raise_if(self, kind):
        if self.fail.get(kind):
            self.fail[kind] -= 1
            raise board.GhError(f"gh: {kind} failed (HTTP 502)")

    def __call__(self, repo, endpoint, *flags):
        fields = dict(f.split("=", 1) for f in flags[flags.index("-f") + 1::2]) if "-f" in flags else {}
        with self.lock:
            self.calls.append((endpoint, *flags))
        if endpoint == PULLS:
            with self.lock:
                self.raise_if("pulls")
                return copy.deepcopy(self.prs)
        if endpoint == "repos/{owner}/{repo}":
            with self.lock:
                self.raise_if("meta")
                return {"default_branch": "trunk", "full_name": "o/r"}
        if endpoint == "repos/{owner}/{repo}/pulls" and flags[:2] == ("-X", "POST"):
            if self.on_create:
                self.on_create()
            with self.lock:
                self.raise_if("create")
                if any(p["head"]["ref"] == fields["head"] and p["state"] == "open" for p in self.prs):
                    raise board.GhError("gh: Validation Failed (HTTP 422)")
                n = 7 + len(self.prs)
                pr = {"number": n, "html_url": f"https://github.com/o/r/pull/{n}", "title": fields["title"],
                      "body": fields["body"], "state": "open", "merged_at": None, "labels": [],
                      "head": {"ref": fields["head"], "repo": {"full_name": "o/r"}},
                      "base": {"ref": fields["base"], "repo": {"full_name": "o/r"}}, "user": {"login": "trev"}}
                self.prs.insert(0, pr)
                return copy.deepcopy(pr)
        m = re.fullmatch(r"repos/\{owner\}/\{repo\}/issues/(\d+)/(comments|labels)(\?per_page=100)?", endpoint)
        if m:
            n = int(m[1])
            with self.lock:
                if m[2] == "comments" and m[3]:
                    return copy.deepcopy(self.comments.get(n, []))
                self.raise_if("comment" if m[2] == "comments" else "label")
                pr = next(p for p in self.prs if p["number"] == n)
                if m[2] == "comments":
                    self.comments.setdefault(n, []).append({"user": {"login": "trev"}, "body": fields["body"]})
                else:
                    pr["labels"].append({"name": fields["labels[]"]})
                return {}
        m = re.fullmatch(r"repos/\{owner\}/\{repo\}/pulls/(\d+)", endpoint)
        if m and flags == ("-X", "PATCH", "-f", "state=closed"):
            with self.lock:
                next(p for p in self.prs if p["number"] == int(m[1]))["state"] = "closed"
                return {}
        raise AssertionError(f"unexpected gh api {endpoint} {flags}")

    def count(self, kind):
        ends = {"create": "pulls", "comment": "comments", "label": "labels"}[kind]
        return sum(1 for c in self.calls if c[0].endswith(ends) and c[1:3] == ("-X", "POST"))


class ApiHomeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        env = mock.patch.dict(os.environ, {"SCRUM_USAGE": str(self.tmp / "no-usage.json"), **GIT_ENV})
        env.start()
        self.addCleanup(env.stop)
        self.root = self.tmp / "repo" / "scrum"
        self.repo = self.root.parent
        self.gh = FakeGitHub()
        self.files = {}  # job id -> {name: text} on its scrum-artifacts branch; absent: no branch
        self.err = io.StringIO()
        self.patches = {"merge_refusal": mock.patch.object(board, "merge_refusal", return_value=None),
                        "gh_api": mock.patch.object(board, "gh_api", side_effect=self.gh),
                        "artifacts_pushed": mock.patch.object(board, "artifacts_pushed",
                                                              side_effect=lambda repo, i: i in self.files),
                        "_api_file": mock.patch.object(  # the artifacts fetch
                            board, "_api_file", side_effect=lambda repo, i, name: self.files.get(i, {}).get(name)),
                        "cloud_worktree": mock.patch.object(board, "cloud_worktree",
                                                            side_effect=lambda repo, i, ref=None: f"/wt/scrum-{i}"),
                        "cloud_worktree_remove": mock.patch.object(board, "cloud_worktree_remove"),
                        "stderr": mock.patch("sys.stderr", self.err)}
        for p in self.patches.values():
            self.addCleanup(p.stop)  # a stop after a test's own stop is a no-op
            p.start()

    # --- fixtures ---
    def job(self, title="Fix the widget", stage="cloud", **fields):
        job_id = board.cmd_new(self.root, title)
        board.cmd_set(self.root, job_id, [f"stage={stage}"], internal=True)
        with board.locked_board(self.root) as b:
            board.find(b, job_id).update(fields)
        return job_id

    def api_job(self, **kw):
        return self.job(runner="api", apiSession="sesn_1", cloud="https://platform.claude.com/sessions/sesn_1", **kw)

    def result(self, job_id, outcome="ready", lane="fast", title="Fix the widget", reason="", body="## Summary\nDid it\n"):
        self.files[job_id] = {"api-result.json": json.dumps(
            {"outcome": outcome, "lane": lane, "title": title, "reason": reason}), "pr-body.md": body}

    def get(self, job_id):
        return board.find(board.read_board(self.root), job_id)

    def sync(self):
        return board.cmd_cloud_sync(self.root)

    # --- api_result: a real fetch from a local bare origin ---
    def origin(self):
        bare = self.tmp / "origin.git"
        git("init", "-q", "--bare", str(bare))
        git("init", "-q", str(self.repo))
        git("-C", str(self.repo), "remote", "add", "origin", str(bare))
        return bare

    def push_artifacts(self, bare, job_id, files, subject=None):
        work = self.tmp / f"work-{len(list(self.tmp.iterdir()))}"
        git("init", "-q", str(work))
        for name, text in files.items():
            path = work / "scrum" / "jobs" / job_id / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git("-C", str(work), "add", "-A")
        git("-C", str(work), "commit", "-q", "-m", subject or f"[scrum {job_id}] artifacts")
        git("-C", str(work), "push", "-q", "--force", str(bare), f"HEAD:refs/heads/scrum-artifacts/{job_id}")

    def no_home_ref(self, job_id):
        return subprocess.run(["git", "-C", str(self.repo), "show-ref", "--verify", f"refs/scrum-home/{job_id}"],
                              capture_output=True).returncode != 0

    def test_api_result_reads_artifacts_branch(self):
        self.patches.pop("_api_file").stop()  # the real fetch, from a local bare origin
        bare, job_id = self.origin(), "1917-fix-it"
        self.push_artifacts(bare, job_id, {"api-result.json": json.dumps(
            {"outcome": "needs-human", "lane": "standard", "title": "Fix  the\nwidget",
             "reason": "Which colour should the badge be?\n<!-- scrum needs-human -->"}), "pr-body.md": "Body\n"})
        self.assertEqual(board.api_result(self.repo, job_id),
                         {"outcome": "needs-human", "lane": "standard", "title": "Fix the widget",
                          "reason": "Which colour should the badge be? scrum needs-human"})
        self.assertTrue(self.no_home_ref(job_id))  # the fetched ref is dropped after the read
        self.push_artifacts(bare, job_id, {"api-result.json": json.dumps(
            {"outcome": "ready", "lane": "fast", "title": "Fix it", "reason": ""})})
        self.assertEqual(board.api_result(self.repo, job_id),
                         {"outcome": "ready", "lane": "fast", "title": "Fix it", "reason": ""})
        long = "word " * 80
        self.push_artifacts(bare, job_id, {"api-result.json": json.dumps(
            {"outcome": "abort", "lane": "debug", "title": long, "reason": "requeue: " + long})})
        got = board.api_result(self.repo, job_id)
        self.assertEqual(len(f"[scrum {job_id}] {got['title']}"), 256)  # GitHub's PR title limit
        self.assertEqual(len(got["reason"]), 300)

    def test_api_result_malformed_is_needs_human(self):
        self.patches.pop("_api_file").stop()
        bare, job_id = self.origin(), "1917-fix-it"
        self.assertEqual(board.api_result(self.repo, job_id), NO_RESULT)  # no branch at all
        good = {"outcome": "ready", "lane": "fast", "title": "t", "reason": ""}
        for name, files, subject in (
                ("no file", {"pr-body.md": "x"}, None),
                ("bad json", {"api-result.json": "{not json"}, None),
                ("not an object", {"api-result.json": "[]"}, None),
                ("unknown outcome", {"api-result.json": json.dumps({**good, "outcome": "done"})}, None),
                ("unknown lane", {"api-result.json": json.dumps({**good, "lane": "lilguy"})}, None),
                ("no lane", {"api-result.json": json.dumps({k: v for k, v in good.items() if k != "lane"})}, None),
                ("wrong subject", {"api-result.json": json.dumps(good)}, "[scrum 1917-fix-it] work")):
            with self.subTest(name):
                self.push_artifacts(bare, job_id, files, subject)
                self.assertEqual(board.api_result(self.repo, job_id), NO_RESULT)
                self.assertTrue(self.no_home_ref(job_id))

    # --- cmd_cloud_sync opens the PR ---
    def test_sync_opens_pr_labels_and_moves_job(self):
        job_id = self.api_job()
        self.result(job_id)
        out = self.sync()
        pr, = self.gh.prs
        self.assertEqual((pr["title"], pr["head"]["ref"], pr["base"]["ref"]),
                         (f"[scrum {job_id}] Fix the widget", f"scrum/{job_id}", "trunk"))
        self.assertEqual(pr["body"], "Scrum lane: fast\n\n## Summary\nDid it\n")  # the lane line, then pr-body.md
        self.assertEqual(pr["labels"], [{"name": "scrum:needs-human"}])
        self.assertEqual([c["body"] for c in self.gh.comments[7]], [f"API job ready to merge\n{MARK}"])
        self.assertEqual(out["moved"], [{"id": job_id, "state": "NEEDS-HUMAN", "pr": pr["html_url"],
                                         "reason": "API job ready to merge", "worktree": f"/wt/scrum-{job_id}",
                                         "artifacts": True}])
        job = self.get(job_id)
        self.assertEqual((job["stage"], job["reason"], job["pr"], job["lane"], job["worktree"], job["base"]),
                         ("needs-human", "API job ready to merge", pr["html_url"], "fast", f"/wt/scrum-{job_id}",
                          "origin/trunk"))

        other = self.api_job(title="Ask about colour")
        self.result(other, outcome="needs-human", lane="standard", title="Badge colour",
                    reason="Which colour should the badge be?", body="")
        self.sync()
        self.assertEqual(self.gh.prs[0]["body"], "Scrum lane: standard")  # an empty pr-body.md adds nothing
        self.assertEqual(self.gh.comments[8][0]["body"], f"Which colour should the badge be?\n{MARK}")
        self.assertEqual((self.get(other)["stage"], self.get(other)["reason"]),
                         ("needs-human", "Which colour should the badge be?"))

        lost = self.api_job(title="Lost its result")
        self.files[lost] = {"pr-body.md": "x"}  # a branch with no api-result.json
        self.sync()
        self.assertEqual((self.gh.prs[0]["title"], self.gh.prs[0]["body"]), (f"[scrum {lost}] Lost its result", "x"))
        self.assertEqual((self.get(lost)["stage"], self.get(lost)["reason"]), ("needs-human", NO_RESULT["reason"]))

    def test_abort_result_aborts_job(self):
        for title, reason, requeued in (("Abort one", "requeue: spec writer produced nothing", True),
                                        ("Abort two", "obsolete: the widget is gone", False),
                                        ("Abort three", "moved to other backlog", False)):
            with self.subTest(reason):
                job_id = self.api_job(title=title)
                self.result(job_id, outcome="abort", lane="standard", reason=reason)
                out = self.sync()
                self.assertEqual([m["state"] for m in out["moved"]], ["ABORTED"])
                job = self.get(job_id)
                self.assertEqual((job["stage"], job["reason"], job["lane"]), ("aborted", reason, "standard"))
                self.assertEqual(self.gh.prs[0]["state"], "closed")
                backlog = (self.root / "backlog.md").read_text() if (self.root / "backlog.md").exists() else ""
                self.assertEqual(f"- [ ] {title}" in backlog, requeued, backlog)

    def test_non_api_and_shop_jobs_get_no_pr(self):
        jobs = [self.job(title="Plain cloud"),
                self.job(title="Shop job", runner="api", shop={"host": "shop1"}),
                self.api_job(title="Already home", stage="needs-human")]
        for job_id in jobs:
            self.result(job_id)
        before = board.read_board(self.root)
        out = self.sync()
        self.assertEqual(out["moved"], [])
        self.assertEqual((self.gh.count("create"), self.gh.count("comment"), self.gh.count("label")), (0, 0, 0))
        self.assertEqual(board.read_board(self.root), before)

    # --- one PR, even on a retry ---
    def test_failed_label_is_finished_next_sync(self):
        for kind in ("label", "comment"):
            with self.subTest(kind):
                job_id = self.api_job(title=f"Retry {kind}")
                self.result(job_id, outcome="needs-human", reason="Which one?")
                self.gh.fail[kind] = 1
                self.assertEqual(self.sync()["moved"], [])
                self.assertEqual(self.get(job_id)["stage"], "cloud")
                self.assertIn(f"cloud-sync: {job_id}:", self.err.getvalue())
                creates = self.gh.count("create")
                self.sync()
                self.assertEqual(self.gh.count("create"), creates)  # no second PR
                pr = self.gh.prs[0]
                self.assertEqual(pr["labels"], [{"name": "scrum:needs-human"}])
                self.assertEqual(self.gh.comments[pr["number"]][-1]["body"], f"Which one?\n{MARK}")
                self.assertEqual((self.get(job_id)["stage"], self.get(job_id)["reason"]), ("needs-human", "Which one?"))

    def test_two_syncs_open_one_pr(self):
        job_id = self.api_job()
        self.result(job_id)
        real_flock, waiting = board.fcntl.flock, threading.Event()

        def flock(f, op):  # notes the second sync reaching the per-job lock, then takes it for real
            if str(getattr(f, "name", "")).endswith(".api-pr.lock") and threading.current_thread().name == "second":
                waiting.set()
            return real_flock(f, op)

        def on_create():  # the first sync holds the job's lock while it creates: start the second, wait for it
            if threading.current_thread().name == "first":
                second.start()
                waiting.wait(60)

        self.gh.on_create = on_create
        outs = {}
        first = threading.Thread(target=lambda: outs.update(first=self.sync()), name="first")
        second = threading.Thread(target=lambda: outs.update(second=self.sync()), name="second")
        with mock.patch.object(board.fcntl, "flock", side_effect=flock):
            first.start()
            first.join(120)
            second.join(120)
        self.assertTrue(waiting.is_set(), "the second sync never waited on the job's lock")
        self.assertEqual((self.gh.count("create"), self.gh.count("comment"), self.gh.count("label")), (1, 1, 1))
        self.assertEqual(len(self.gh.prs), 1)
        self.assertEqual(self.get(job_id)["stage"], "needs-human")

        # A create GitHub refuses because a PR for that head exists (the list read missed it) counts as created.
        late = self.api_job(title="Late list")
        self.result(late, outcome="needs-human", reason="Which?")
        self.gh.prs.insert(0, {"number": 50, "html_url": "https://github.com/o/r/pull/50", "title": f"[scrum {late}] x",
                               "body": "", "state": "open", "merged_at": None, "labels": [],
                               "head": {"ref": f"scrum/{late}", "repo": {"full_name": "o/r"}},
                               "base": {"ref": "trunk", "repo": {"full_name": "o/r"}}, "user": {"login": "trev"}})
        hidden = self.gh.prs.pop(0)
        self.gh.on_create = lambda: self.gh.prs.insert(0, hidden)  # it shows up only once the create is refused
        self.sync()
        self.assertEqual(len([p for p in self.gh.prs if p["head"]["ref"] == f"scrum/{late}"]), 1)
        self.assertEqual(hidden["number"], self.gh.prs[0]["number"])
        self.assertEqual(self.gh.prs[0]["labels"], [{"name": "scrum:needs-human"}])
        self.assertEqual((self.get(late)["stage"], self.get(late)["reason"]), ("needs-human", "Which?"))

    def test_gh_failure_changes_nothing(self):
        job_id = self.api_job()
        self.result(job_id)
        for kind in ("meta", "create", "pulls"):
            with self.subTest(kind):
                before = board.read_board(self.root)
                self.gh.fail[kind] = 1
                out = self.sync()
                self.assertEqual(out["moved"], [])
                self.assertEqual(board.read_board(self.root), before)
                self.assertEqual(self.gh.prs, [])
                self.assertEqual((self.gh.count("comment"), self.gh.count("label")), (0, 0))
        self.assertIsNotNone(out["error"])  # the PR list itself failed: the whole sync reports it
        self.sync()  # the next sync, with gh back, opens it
        self.assertEqual((len(self.gh.prs), self.get(job_id)["stage"]), (1, "needs-human"))


if __name__ == "__main__":
    unittest.main()
