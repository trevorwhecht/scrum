"""Job 964: serve.py's shop_tick sends one held job to the shop Mac whenever a worker has room, and
cloud_tick requeues a shop session that ended without a PR. Every shop.py function is a mock: no test reaches ssh."""
import collections, contextlib, io, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # pulse.log, weekly/ never in the real home
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))  # never the real pulse.log (job 903)
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_HELD_INLINE"] = "1"  # note_held writes in line, as tests/test_serve.py sets (job 3347)
os.environ.pop("SCRUM_SHOP", None)  # a shop Mac sets it; cmd_set refuses lane=fast before B simple-fit (job 1400)
os.environ["SCRUM_IDLE_CLEANUP"] = "0"  # a watchdog tick never signals a real dev server or quits Docker
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"  # machine_ok passes unless a test says so; no test runs memory_pressure
os.environ["SCRUM_VM_PRESSURE"] = "1"  # kernel memory pressure normal unless a test says so; no test runs sysctl
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")  # never Trevor's real cool-down flag
os.environ["SCRUM_SWAP_PCT"] = "1"  # swap nearly empty unless a test says so; no test runs sysctl
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"  # CPU nearly idle unless a test says so; no test reads the real CPU log
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"  # load nearly nil unless a test says so; no test reads the real load average
os.environ["SCRUM_NET_UP"] = "1"  # the network lookup passes unless a test says so; no test resolves api.anthropic.com
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
os.environ["SCRUM_SIZE_JEV"] = os.devnull  # job 3168: a now add sorts to build with no live Jev call

FEATURE = "Fix the widget\n"
SPEC = "# Spec\n## Likely files\n- `src/a.py`\n"
READY = {"ready": True, "up": True, "gh": True, "node": True, "claude": True, "accounts": {"main": True, "owa": True}}
SETUP = {"node": "ok", "gh": "ok", "gh login": "ok", "gh git": "ok", "owa links": "ok", "permissions": "ok",
         "account main": "ok", "account owa": "ok", "jev key": "ok"}
SHOP_FNS = ("probe", "ready", "md_sync", "setup", "clone", "stash_dirty", "env_copy", "prod_env_copy",
            "prod_env_remove", "profile_copy", "start", "run", "ended", "stop")
PAR = "041-run-all"
AUTO = "# Project\n- Test: x\n- Auto continue: 1\n"


class ShopTickTest(unittest.TestCase):
    def setUp(self):
        import serve
        self.serve, self.board = serve, serve.board
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.main, self.owa = self.base / "acct-main", self.base / "acct-owa"
        self.main.mkdir()
        self.owa.mkdir()
        env = mock.patch.dict(os.environ, SCRUM_USAGE=str(self.main / "usage.json"), SCRUM_ACCOUNTS=json.dumps(
            [["main", str(self.main), None], ["owa", str(self.owa), [80, 90]]]),
            SCRUM_FREE_RAM="5",  # below MIN_FREE_RAM_PCT: the guard holds work unless a test says otherwise
            SCRUM_REGISTRY=str(self.base / "projects.json"),  # no workers.txt (shopmac only) unless a test writes one
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")  # no insteadOf rewrites the origin URL
        env.start()
        self.addCleanup(env.stop)
        self.week(self.owa, 3600)  # owa's week resets first: pick_account's order puts it first unless a test says otherwise
        self.projects = {}
        self.sh = mock.Mock()
        self.sh.probe.return_value = {"up": False, "load": None, "tools": {}}
        self.sh.ready.return_value = READY
        self.sh.md_sync.return_value = True
        self.sh.setup.return_value = dict(SETUP)
        self.sh.clone.return_value = (True, "")
        self.sh.stash_dirty.return_value = []
        self.sh.env_copy.return_value = "copied"
        self.sh.prod_env_copy.return_value = "copied"
        self.sh.prod_env_remove.return_value = True
        self.sh.profile_copy.return_value = "copied"
        self.sh.start.return_value = 4242
        self.sh.run.return_value = subprocess.CompletedProcess(["ssh"], 0, "", "")
        self.sh.ended.return_value = None
        for p in (mock.patch.multiple(serve.shop, **{n: getattr(self.sh, n) for n in SHOP_FNS}),
                  mock.patch.object(self.board, "projects", side_effect=lambda: dict(self.projects)),
                  mock.patch.object(self.board, "session_alive_fn", return_value=lambda job: False),
                  mock.patch.object(self.board, "jev_main_only", return_value=None),  # Jev down: the term list decides
                  mock.patch.object(self.board, "branch_pushed", return_value=False),  # job 1414: no pushed scrum/<id>, no ls-remote
                  mock.patch.object(serve, "run_terminal", side_effect=AssertionError("no Terminal window"))):
            p.start()
            self.addCleanup(p.stop)
        self.join_shop_ticks()  # job 1794: no shop thread an earlier test started still holds SHOP_TICK_LOCK
        # job 3542: the mocks start before that join, so a leftover pass meets mocks, never ssh; its calls and state go here
        self.sh.reset_mock()
        serve.SHOP_RETRY_AT.clear()
        self.addCleanup(serve.SHOP_RETRY_AT.clear)
        serve.SHOP_JOB_HOLD.clear()
        self.board.SHOP_SESSION_OVER.clear()  # job 3254: cloud_tick's probe adds ended jobs; temp boards reuse repo names and ids
        self.addCleanup(self.board.SHOP_SESSION_OVER.clear)
        self.addCleanup(serve.SHOP_JOB_HOLD.clear)
        serve.SHOP_NOTES.clear()
        self.addCleanup(serve.SHOP_NOTES.clear)
        serve.SHOP_LIMIT_VIEW = {}  # job 3098: a refresh's shop_limit_tick replaces it whole; no later test meets it
        self.addCleanup(setattr, serve, "SHOP_LIMIT_VIEW", {})
        serve.SHOP_SETUP_AT.clear()  # as after a restart: the first dispatch runs setup
        self.addCleanup(serve.SHOP_SETUP_AT.clear)
        for s in (serve.CLOUD_LAST, serve.SHOP_PROBE_LAST, serve.RUNS, serve.IDLE_SINCE):
            s.clear()
            self.addCleanup(s.clear)
        serve.SHOP_SENT.clear()  # job 1794: after that join, so no earlier pass's send skips this test's launches
        self.addCleanup(serve.SHOP_SENT.clear)  # runs after the join below, so no later test meets this one's sends
        self.addCleanup(serve.SHOP_SENDING.update, project=None, job=None)
        self.addCleanup(self.join_shop_ticks)  # added last, so it runs first: this test's shop thread ends before its mocks stop

    # --- fixtures ---
    def week(self, acct, secs):
        """acct's seven-day window resets `secs` from now, nothing else used."""
        (acct / "usage.json").write_text(json.dumps({"rate_limits": {"seven_day": {
            "used_percentage": 10, "resets_at": int(time.time()) + secs}}}))

    def project(self, name, jobs, profile="# Project\n- Test: x\n"):
        """A registered repo `name` (git, origin https://github.com/trevorwhecht/<name>.git) whose board holds `jobs`.
        A job's "feature" key is its feature.md (None: no file; default FEATURE), "likely" its spec.md Likely files."""
        repo = self.base / name
        shutil.rmtree(repo, ignore_errors=True)
        root = repo / "scrum"
        (root / "jobs").mkdir(parents=True)
        (repo / "src").mkdir()  # Likely files under src/ name this repo, not another (board.outside_repo_files)
        (root / "project.md").write_text(profile)
        (root / "backlog.md").write_text("# Backlog\n")
        board = []
        for j in jobs:
            j = dict(j)
            d = root / "jobs" / j["id"]
            d.mkdir()
            feature = j.pop("feature", FEATURE)
            if feature is not None:
                (d / "feature.md").write_text(feature)
            if likely := j.pop("likely", None):
                (d / "spec.md").write_text("# Spec\n## Likely files\n" + "".join(f"- `{p}`\n" for p in likely))
            if j.pop("fit", None):
                (d / "simple-fit.json").write_text('{"fit": true, "why": "tiny"}')
            board.append({"updatedAt": self.board.now(), "reason": None, **j})
        (root / "board.json").write_text(json.dumps({"jobs": board}))
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", f"https://github.com/trevorwhecht/{name}.git"],
                       check=True)
        self.projects[name] = repo
        return root

    def runall(self, *kids):
        """A running Run-all parent PAR and its waiting children (each kid a dict with at least an id)."""
        return [{"id": PAR, "stage": "running", "lane": "runall", "children": [k["id"] for k in kids]}] \
            + [{"stage": "waiting", "parent": PAR, **k} for k in kids]

    def queued(self, job_id="050-q", action="start", **extra):
        """A job spawn's gate queued in stage spec, with the queue fields shop dispatch must drop."""
        return {"id": job_id, "stage": "spec", "play_queued": True, "ram_hold": True,
                "queued_launch": {"action": action, "prompt": f"/trevskills-scrum {action} {job_id}", "stage": "spec"},
                **extra}

    def job(self, root, job_id):
        return self.board.find(self.board.read_board(root), job_id)

    def calls(self):
        """The shop functions called so far, in order."""
        return [c[0] for c in self.sh.mock_calls]

    def workers(self, text):
        """This test's workers.txt, beside setUp's SCRUM_REGISTRY."""
        (self.base / "workers.txt").write_text(text)

    def aliases(self, skip=()):
        """The alias= of every shop call so far but those named in `skip`, in order."""
        return [c.kwargs.get("alias") for c in self.sh.mock_calls if c[0] not in skip]

    def tick(self, name="mm"):
        """shop_tick for project `name`: (result, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = self.serve.shop_tick(name, self.projects[name], self.projects[name] / "scrum")
        return got, out.getvalue(), err.getvalue()

    def cloud(self, name="mm", project=None, now=None):
        """cloud_tick for repo `name` (shown as `project`); stderr."""
        root = self.projects[name] / "scrum"
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(self.serve, "spawn") as sp:
            self.serve.cloud_tick(project or name, root, self.board.read_board(root)["jobs"], now=now)
        sp.assert_not_called()  # nothing moved, so no cloud-home session
        return err.getvalue()

    # --- job 3355: a pass reads each job's files once, not once per refused child ---
    def refused_pool(self):
        """Run-all PAR with 20 children (101 to 120) on src/a.py, held by the outside job 200 (spec.md) and, on
        src/b.py, the spec-less outside job 201: shop_tick's claim loop asks cmd_ready for every one."""
        kids = [{"id": f"{n}-kid", "parallel": True, "likely": ["src/a.py"]} for n in range(101, 121)]
        return self.project("mm", self.runall(*kids) + [
            {"id": "200-specced", "stage": "cloud", "likely": ["src/a.py"]},
            {"id": "201-bare", "stage": "cloud", "feature": "Edit `src/b.py`\n"}])

    def spy_reads(self, seen):
        """Count in `seen`, per (reader, job id), every real call of the overlap rule's file readers."""
        def spy(name, key):
            real = getattr(self.board, name)

            def counted(*args):
                seen[name, key(args)] += 1
                return real(*args)
            p = mock.patch.object(self.board, name, counted)
            p.start()
            self.addCleanup(p.stop)
        spy("child_files", lambda a: a[1])
        spy("spec_funcs", lambda a: a[1])
        spy("holder_files", lambda a: a[1]["id"])
        spy("big_shared", lambda a: "root")

    def test_refused_pool_reads_each_jobs_files_once_per_pass(self):
        root = self.refused_pool()
        seen = collections.Counter()
        self.spy_reads(seen)
        kids = [f"{n}-kid" for n in range(101, 121)]
        once = {("child_files", i): 1 for i in kids + ["200-specced"]}
        once.update({("spec_funcs", i): 1 for i in kids + ["200-specced", "201-bare"]})
        once.update({("holder_files", "201-bare"): 1, ("big_shared", "root"): 1})
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(dict(seen), once)
        for i in kids:  # each one was still asked, and refused on the overlap
            self.assertEqual(self.job(root, i)["overlap_hold"]["ids"], ["200-specced"])
        (root / "jobs" / "200-specced" / "spec.md").write_text("# Spec\n## Likely files\n- `src/z.py`\n")
        got, _, _ = self.tick()  # the next pass reads again: the holder's new files free the first child
        self.assertEqual(got, True)
        self.assertEqual(self.job(root, "101-kid")["stage"], "cloud")
        self.assertEqual(seen["child_files", "200-specced"], 2)

    def test_slow_claim_names_the_slow_part_of_cmd_ready(self):
        self.refused_pool()

        started = time.monotonic()

        def slow(real, job_id):
            def read(*args):
                if job_id(args) in ("101-kid", "201-bare"):
                    # Under load the tick's other calls add up to more than a fixed 0.7 s, and slowest_call names the
                    # largest sum. Hold until this call outlasts everything the tick has done so far, with a deadline.
                    begun, deadline = time.monotonic(), time.monotonic() + 30
                    while (now := time.monotonic()) < deadline and now - begun < max(0.7, 2 * (begun - started)):
                        time.sleep(0.05)
                return real(*args)
            return read
        for name, job_id, want in (("child_files", lambda a: a[1], "cmd_ready.child_files"),
                                   ("holder_files", lambda a: a[1]["id"], "cmd_ready.holder_files")):
            with mock.patch.object(self.board, name, slow(getattr(self.board, name), job_id)), \
                    mock.patch.object(self.serve, "SLOW_STEP_S", 0.5), mock.patch.object(self.board, "log_process") as log:
                self.tick()
            steps = [c.kwargs["call"] for c in log.call_args_list
                     if c.args[:2] == ("Watchdog", "slow step") and c.kwargs.get("step") == "shop_tick"]
            self.assertEqual(steps, [want])

    # --- criterion 1: gates and the cap ---
    def test_dispatch_when_guard_passes(self):
        root = self.project("mm", self.runall({"id": "043-a"}))
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM=str(self.board.MIN_FREE_RAM_PCT), SCRUM_CPU_LOAD_PCT="1"):
            got, out, err = self.tick()  # this Mac's guard passes and a worker has room: the shop still takes it
        self.assertEqual((got, err), (True, ""))
        self.assertEqual(out, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n")
        self.assertEqual(self.job(root, "043-a")["stage"], "cloud")

    def test_hot_hand_start_goes_to_shop(self):
        """Job 1312: Trevor's Run now on a hot Mac queues a start launch (board.HeldStart), which shop_tick sends to a
        worker with room whatever this Mac's readings say."""
        root = self.project("mm", [{"id": "050-q", "stage": "spec"}])
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100", SCRUM_CPU_LOAD_PCT="400", SCRUM_SWAP_PCT="0"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertIsNone(self.serve.spawn("mm", root, "050-q", "start", "/trevskills-scrum start 050-q",
                                                   manual=True))
            self.assertTrue(err.getvalue().startswith("spawn held: mm/050-q start: job 050-q queued, not started on this "
                                                      "Mac: CPU load 400%"), err.getvalue())
            job = self.job(root, "050-q")
            self.assertEqual(job["queued_launch"]["action"], "start")
            self.assertTrue(job["play_queued_manual"])
            self.assertEqual((root / "jobs" / "050-q" / "queue-gates.txt").read_text(), "hot_mac\n")
            self.assertEqual([j["id"] for j in self.serve.held_work("mm", self.board.read_board(root)["jobs"])], ["050-q"])
            got, out, err = self.tick()
        self.assertEqual((got, err), (True, ""))
        self.assertEqual(out, "shop: mm: 050-q: started on shopmac (pid 4242, account owa)\n")
        self.assertEqual(self.job(root, "050-q")["stage"], "cloud")

    def test_dispatch_through_cooldown(self):
        root = self.project("mm", self.runall({"id": "043-a"}))
        flag = self.base / "cooldown"
        flag.write_text("")
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag), SCRUM_FREE_RAM=str(self.board.MIN_FREE_RAM_PCT),
                             SCRUM_CPU_LOAD_PCT="1"):
            got, out, err = self.tick()  # cool-down holds work here, so the shop takes it though the sensors pass
        self.assertEqual((got, err), (True, ""))
        self.assertEqual(out, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n")
        self.assertEqual(self.job(root, "043-a")["stage"], "cloud")

    def test_cooled_worker_gets_no_new_work(self):
        """Job 1185: a worker whose own flag (cooldown-<alias> beside board.cooldown_path()) exists is skipped by
        shop_worker, unprobed, so neither shop_tick nor shop-room.json sends it work; without the flag it is back.
        Its flag never cools this Mac, and this Mac's flag never cools a worker."""
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        flag = self.base / "cooldown"
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            (self.base / "cooldown-shopmac").write_text("")
            self.assertEqual([w.alias for w, _ in self.serve.shop_worker()], ["newmac"])
            self.assertEqual(self.sh.ready.call_args_list, [mock.call(alias="newmac")], "a cooled worker is not probed")
            self.assertFalse(self.board.cooling_down(), "a worker's flag is not this Mac's cool-down")
            self.serve.write_shop_room()
            self.assertEqual(self.room_file()["workers"], ["newmac"])
            root = self.project("mm", self.runall({"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                                                  {"id": "044-b", "parallel": True, "likely": ["src/b.py"]}))
            self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on newmac (pid 4242, account main)\n", ""))
            self.sh.reset_mock()
            self.assertEqual(self.tick(), (False, "", ""), "newmac full, shopmac cooled")
            self.assertEqual(self.calls(), [])
            self.assertEqual(self.job(root, "044-b")["stage"], "waiting")
            (self.base / "cooldown-shopmac").unlink()
            flag.write_text("")  # this Mac's cool-down on: the shop still works
            self.assertEqual([w.alias for w, _ in self.serve.shop_worker()], ["shopmac"])
            self.assertEqual(self.tick(), (True, "shop: mm: 044-b: started on shopmac (pid 4242, account owa)\n", ""))

    def shop_disk(self, readings):
        """SHOP_STATS' cached entries: alias -> free_disk_gb (None: a null reading), at 1000.0."""
        saved = dict(self.serve.SHOP_STATS)
        self.addCleanup(lambda: (self.serve.SHOP_STATS.clear(), self.serve.SHOP_STATS.update(saved)))
        self.serve.SHOP_STATS["value"] = [{"name": a, "free_ram_pct": 50.0, "cpu_load_pct": 10.0, "cpu_cores": 4,
                                           "free_disk_gb": gb, "at": 1000.0} for a, gb in readings.items()]

    def test_shop_worker_skips_low_disk_worker(self):
        """Job 1550: a worker whose cached free_disk_gb is under board.MIN_FREE_DISK_GB gets no new work (and so is not in
        shop-room.json); a null reading or no entry is not skipped. The gate reads only the cache: no ssh."""
        self.workers("shopmac 2 owa,main\nnewmac 1 main\nthird 1 main\n")
        self.shop_disk({"shopmac": 4.0, "newmac": 50.0, "third": None})
        with mock.patch.object(self.serve.shop, "run", side_effect=AssertionError("no ssh for the disk gate")):
            self.assertEqual([w.alias for w, _ in self.serve.shop_worker()], ["newmac", "third"])
            self.serve.write_shop_room()
        self.assertEqual(self.room_file()["workers"], ["newmac", "third"])
        self.assertNotIn(mock.call(alias="shopmac"), self.sh.ready.call_args_list, "a full disk is not probed")
        self.shop_disk({"newmac": 50.0})
        self.assertEqual([w.alias for w, _ in self.serve.shop_worker()], ["shopmac", "newmac", "third"],
                         "no entry: not skipped")

    def test_shop_reclaim_sends_final_jobs_only(self):
        """Job 1550: shop_reclaim(alias) sends shop.reclaim each board's done and aborted jobs with their shop pid (0 with
        none), never a job in another stage or one whose scrum-<id> folder a live job's worktree uses; a board with
        nothing to send makes no call; one Disk reclaim processes.log line per sweep with the summed count."""
        self.project("mm", [{"id": "101-done", "stage": "done", "shop": "4242"},
                            {"id": "102-gone", "stage": "aborted"},
                            {"id": "103-cloud", "stage": "cloud", "shop": "11"},
                            {"id": "104-ask", "stage": "needs-human"},
                            {"id": "105-old", "stage": "done", "shop": "12"},
                            {"id": "106-stall", "stage": "build", "worktree": "/x/.claude/worktrees/scrum-105-old"}])
        self.project("nn", [{"id": "201-done", "stage": "done", "shop": "77"}])
        self.project("oo", [{"id": "301-spec", "stage": "spec"}])
        self.sh.reclaim = mock.Mock(side_effect=lambda project, jobs, alias: {"mm": 2, "nn": None}[project])
        log = self.base / "processes.log"
        with mock.patch.object(self.serve.shop, "reclaim", self.sh.reclaim), \
                mock.patch.dict(os.environ, SCRUM_PULSE=str(self.base / "pulse.log")), \
                mock.patch.object(self.board, "_append_log", side_effect=lambda path, rec, label: log.open("a").write(
                    json.dumps(rec) + "\n")):
            self.assertEqual(self.serve.shop_reclaim("mac2"), 2)
        self.assertEqual(self.sh.reclaim.call_args_list, [
            mock.call("mm", [("101-done", 4242), ("102-gone", 0)], alias="mac2"),
            mock.call("nn", [("201-done", 77)], alias="mac2")])
        lines = [json.loads(ln) for ln in log.read_text().splitlines()]
        self.assertEqual([{k: v for k, v in r.items() if k != "t"} for r in lines],
                         [{"process": "Disk reclaim", "result": "shop", "worker": "mac2", "removed": 2}])

    def test_shop_reclaim_tick_hourly_and_on_low_disk(self):
        """Job 1550: a worker is swept (on a daemon thread, one at a time) when SHOP_RECLAIM_EVERY passed since its last
        sweep, or at once on a low free_disk_gb read after that sweep; a cooled worker is swept too. watchdog_tick calls
        it in its own guard."""
        s = self.serve
        self.workers("shopmac 2 owa,main\n")
        (self.base / "cooldown-shopmac").write_text("")
        s.SHOP_RECLAIM_AT.clear()
        self.addCleanup(s.SHOP_RECLAIM_AT.clear)
        self.shop_disk({"shopmac": 50.0})
        swept, threads = [], []

        class Thread:
            def __init__(self, target, args=(), daemon=None):
                threads.append(daemon)
                self.go = lambda: target(*args)

            def start(self):
                self.go()
        t = 10_000.0
        with mock.patch.dict(os.environ, SCRUM_SHOP_RECLAIM="1", SCRUM_COOLDOWN=str(self.base / "cooldown")), \
                mock.patch.object(s, "shop_reclaim", side_effect=lambda alias: swept.append(alias) or 0), \
                mock.patch.object(s.threading, "Thread", Thread), mock.patch.object(s.time, "time") as clock:
            self.assertTrue(self.board.cooling_down("shopmac"))
            for now, want in ((t, ["shopmac"]), (t + 60, []), (t + 3599, []), (t + 3600, ["shopmac"]),
                              (t + 3660, [])):
                with self.subTest(now=now):
                    clock.return_value = now
                    swept.clear()
                    s.shop_reclaim_tick()
                    self.assertEqual(swept, want)
            self.assertEqual(threads, [True, True])
            self.shop_disk({"shopmac": 4.0})
            s.SHOP_STATS["value"][0]["at"] = t + 3700  # a fresh low reading
            for now, want in ((t + 3720, ["shopmac"]), (t + 3780, [])):
                with self.subTest(now=now):
                    clock.return_value = now
                    swept.clear()
                    s.shop_reclaim_tick()
                    self.assertEqual(swept, want, "a low reading sweeps once, not again on the same reading")
            s.SHOP_RECLAIM["busy"] = True
            clock.return_value = t + 9000
            swept.clear()
            s.shop_reclaim_tick()
            s.SHOP_RECLAIM["busy"] = False
            self.assertEqual(swept, [], "one sweep thread at a time")
        err = io.StringIO()
        with mock.patch.object(s, "shop_reclaim_tick", side_effect=RuntimeError("boom")), \
                mock.patch.object(s, "actions_alert", return_value=None), contextlib.redirect_stderr(err):
            s.watchdog_tick()
            for t in list(s.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
        self.assertIn("watchdog: shop reclaim: boom", err.getvalue().splitlines())

    def test_cooldown_api_per_worker(self):
        """Job 1185: set_cooldown(on, worker=<alias>) sets only that worker's flag, explicitly on or off; a worker that is
        not a current shop.workers() alias is a 400 that touches nothing; no worker is this Mac's flag, as before.
        machine_status's shop entries carry each worker's cooldown."""
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        flag = self.base / "state" / "cooldown"
        names = lambda: sorted(p.name for p in flag.parent.iterdir()) if flag.parent.is_dir() else []
        bad = (400, {"error": "worker must be a current shop Mac"})
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            for _ in range(2):  # idempotent
                self.assertEqual(self.serve.set_cooldown(True, "newmac"), (200, {"cooldown": True, "worker": "newmac"}))
            self.assertEqual(names(), ["cooldown-newmac"], "creates the dir and only newmac's flag")
            self.assertEqual([self.board.cooling_down(w) for w in ("newmac", "shopmac", None)], [True, False, False])
            for worker in ("third", "../cooldown", "-newmac", "newmac/x", "", 3, ["newmac"], True):
                with self.subTest(worker=worker):
                    self.assertEqual(self.serve.set_cooldown(False, worker), bad)
                    self.assertEqual(names(), ["cooldown-newmac"], "left as it was")
            self.assertEqual(self.serve.set_cooldown("yes", "newmac"), (400, {"error": "on must be true or false"}))
            self.assertEqual(self.serve.set_cooldown(True), (200, {"cooldown": True}))
            self.assertEqual(names(), ["cooldown", "cooldown-newmac"], "no worker: this Mac's own flag, as before")
            stats = [{"name": "shopmac", "free_ram_pct": 40.0, "cpu_load_pct": 10.0, "cpu_cores": 4, "at": 1000.0},
                     {"name": "newmac", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": 1000.0}]
            with mock.patch.object(self.serve, "shop_stats", return_value=stats), \
                    mock.patch.object(self.serve, "machine_history", return_value={}):
                status = self.serve.machine_status()
            self.assertEqual([(e["name"], e["cooldown"]) for e in status["shop"]], [("shopmac", False), ("newmac", True)])
            self.assertIs(status["cooldown"], True)
            self.assertEqual(self.serve.set_cooldown(False, "newmac"), (200, {"cooldown": False, "worker": "newmac"}))
            self.assertEqual(names(), ["cooldown"], "removes only newmac's flag")
            self.workers("newmac 1 main\n")  # shopmac left workers.txt: its button is refused, not a stray flag
            self.assertEqual(self.serve.set_cooldown(True, "shopmac"), bad)
            self.assertEqual(names(), ["cooldown"])

    def test_shop_cooldown_shows_at_once_from_cache(self):
        """Job 1994 bug 1a: a slow machine_status read that began before the click caches the old cooldown; the next
        cached_machine_status return still shows the new flag for this Mac and for that shop entry, from the cache."""
        self.workers("shopmac 2 owa,main\n")
        s = self.serve
        stale = {"cooldown": False, "free_ram_pct": 50.0,
                 "shop": [{"name": "shopmac", "cooldown": False, "free_ram_pct": 40.0}]}
        ttl = mock.patch.object(s, "MACHINE_TTL", 60)
        ttl.start()
        self.addCleanup(ttl.stop)
        self.addCleanup(s.MACHINE_CACHE.clear)
        s.MACHINE_CACHE.clear()
        s.MACHINE_CACHE.update(at=time.monotonic() - 1, value=stale)
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(self.base / "state" / "cooldown")), \
                mock.patch.object(s, "machine_status", return_value=stale):  # a read that began before the click
            self.assertEqual(s.set_cooldown(True, "shopmac"), (200, {"cooldown": True, "worker": "shopmac"}))
            m = s.cached_machine_status()
            self.assertEqual([(e["name"], e["cooldown"], e["free_ram_pct"]) for e in m["shop"]], [("shopmac", True, 40.0)])
            self.assertIs(m["cooldown"], False)
            self.assertEqual(s.set_cooldown(True), (200, {"cooldown": True}))
            self.assertIs(s.cached_machine_status()["cooldown"], True)
            self.assertEqual(s.set_cooldown(False, "shopmac"), (200, {"cooldown": False, "worker": "shopmac"}))
            self.assertEqual([e["cooldown"] for e in s.cached_machine_status()["shop"]], [False])
        self.assertEqual(stale["shop"][0]["cooldown"], False, "the cached dict itself is never edited")

    def test_shop_cool_sync_mirrors_flag(self):
        """Job 1994: shop_cool_sync makes each shop Mac's own ~/.claude/trevskills-scrum/cooldown match this Mac's
        board.cooldown_path(alias): one ssh per worker whose state changed or is unknown (after a restart), none when in
        sync; a failed or raising ssh is never raised and is retried on the next call. The background shop pass
        (shop_tick_bg's thread) runs it first, also while this Mac itself cools down."""
        s = self.serve
        self.workers("shopmac 2 owa,main\nmac2 1 main\n")
        s.SHOP_COOL_SYNCED.clear()
        self.addCleanup(s.SHOP_COOL_SYNCED.clear)
        on, off = ("mkdir -p ~/.claude/trevskills-scrum && touch ~/.claude/trevskills-scrum/cooldown",
                   "rm -f ~/.claude/trevskills-scrum/cooldown")
        ran = lambda: [(c.args[0], c.kwargs.get("alias")) for c in self.sh.run.call_args_list]
        flag = self.base / "cooldown"
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            (self.base / "cooldown-shopmac").write_text("")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertIsNone(s.shop_cool_sync())
                self.assertEqual(ran(), [(on, "shopmac"), (off, "mac2")])
                self.assertEqual(s.SHOP_COOL_SYNCED, {"shopmac": True, "mac2": False})
                self.sh.run.reset_mock()
                s.shop_cool_sync()
                self.assertEqual(ran(), [], "in sync: no ssh")
                (self.base / "cooldown-shopmac").unlink()
                (self.base / "cooldown-mac2").write_text("")
                s.shop_cool_sync("shopmac")
                self.assertEqual(ran(), [(off, "shopmac")], "alias=: that worker only")
                self.sh.run.reset_mock()
                self.sh.run.return_value = subprocess.CompletedProcess(["ssh"], 255, "", "down")
                s.shop_cool_sync()
                self.assertEqual(ran(), [(on, "mac2")])
                self.assertIsNone(s.SHOP_COOL_SYNCED.get("mac2"), "a failed ssh leaves the state unknown")
                self.sh.run.side_effect = OSError("boom")
                s.shop_cool_sync()  # never raised
                self.sh.run.side_effect = None
                self.sh.run.return_value = subprocess.CompletedProcess(["ssh"], 0, "", "")
                self.sh.run.reset_mock()
                s.shop_cool_sync()
                self.assertEqual(ran(), [(on, "mac2")], "retried on the next pass")
                self.assertEqual(s.SHOP_COOL_SYNCED, {"shopmac": False, "mac2": True})
            flag.write_text("")  # this Mac cools down too: the background pass still mirrors
            order = []
            boom = lambda name: lambda *a: order.append(name) or (_ for _ in ()).throw(RuntimeError(name))
            err = io.StringIO()
            with mock.patch.object(s, "shop_cool_sync", side_effect=lambda: order.append("sync")), \
                    mock.patch.object(s, "shop_park_ended", side_effect=boom("park")), \
                    mock.patch.object(s, "shop_resume_parked", side_effect=boom("resume")), \
                    mock.patch.object(s, "shop_tick", side_effect=lambda *a: order.append("tick") and False), \
                    contextlib.redirect_stderr(err):
                self.assertTrue(s.shop_tick_bg([("mm", "r", "root")]))
                self.join_shop_ticks()
            self.assertEqual(order, ["sync", "park", "resume", "tick"], "a raising park or resume skips nothing after it")
            self.assertEqual(err.getvalue().splitlines(), ["watchdog: mm: shop park: park", "watchdog: mm: shop resume: resume"])

    def test_shop_stats_parse_boot_at_and_disk(self):
        """Job 1994: SHOP_STATS_CMD reads kern.boottime in its first sysctl call and df stays its last line, so each
        entry carries boot_at (kern.boottime's seconds; null when that line does not parse) beside the same load, cores,
        free RAM and free_disk_gb readings as before."""
        s = self.serve
        self.workers("shopmac 2 owa,main\nmac2 1 main\n")
        saved = dict(s.SHOP_STATS)
        self.addCleanup(lambda: (s.SHOP_STATS.clear(), s.SHOP_STATS.update(saved)))
        s.SHOP_STATS.update(at=None, busy=False, value=[])
        df = ("Filesystem   1024-blocks      Used Available Capacity iused ifree %iused  Mounted on\n"
              "/dev/disk1s5   488245288 470000000  12207031    98%  500000 4882452720    0%   /System/Volumes/Data\n")
        ram = "System-wide memory free percentage: 41%\n"
        outs = {"shopmac": "{ 6.00 5.00 4.00 }\n4\n{ sec = 1794958309, usec = 184855 } Tue Nov 17 15:31:49 2026\n" + ram + df,
                "mac2": "{ 6.00 5.00 4.00 }\n4\nkern.boottime: garbled\n" + ram + df}
        self.sh.run.side_effect = lambda cmd, timeout, alias: subprocess.CompletedProcess([], 0, outs[alias], "")
        with contextlib.redirect_stdout(io.StringIO()):  # job 3098: shop_limit_tick's `shop limit:` start lines
            s.refresh_shop_stats()
        cmd = self.sh.run.call_args_list[0].args[0]
        self.assertEqual(cmd.split(";")[0].split()[:2], ["sysctl", "-n"], cmd)
        self.assertIn("kern.boottime", cmd.split(";")[0].split(), "the first sysctl call reads kern.boottime")
        self.assertEqual(cmd.split(";")[-1].strip(), 'df -k "$HOME"', "df stays the last line")
        got = {e["name"]: e for e in s.SHOP_STATS["value"]}
        self.assertAlmostEqual(got["shopmac"]["boot_at"], 1794958309.184855, places=5)
        self.assertIsNone(got["mac2"]["boot_at"])
        for name in ("shopmac", "mac2"):
            self.assertEqual([got[name][k] for k in ("free_disk_gb", "cpu_load_pct", "cpu_cores", "free_ram_pct")],
                             [12.5, 150.0, 4, 41.0], name)

    DF = ("Filesystem   1024-blocks      Used Available Capacity iused ifree %iused  Mounted on\n"
          "/dev/disk1s5   488245288 470000000  12207031    98%  500000 4882452720    0%   /System/Volumes/Data\n")
    LOAD = "{ 2.00 2.00 2.00 }\n8\n{ sec = 1794958309, usec = 184855 } Tue Nov 17 15:31:49 2026\n"  # 25% of 8 cores

    def stats_state(self):
        s = self.serve
        saved = dict(s.SHOP_STATS)
        self.addCleanup(lambda: (s.SHOP_STATS.clear(), s.SHOP_STATS.update(saved)))
        s.SHOP_STATS.update(at=None, busy=False, value=[])

    def refresh(self, outs):
        """refresh_shop_stats with each worker's shop.run stdout from outs ({alias: (code, stdout)}); (stdout, stderr)."""
        self.sh.run.side_effect = lambda cmd, timeout, alias: subprocess.CompletedProcess([], *outs[alias], "")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.serve.refresh_shop_stats()
        return out.getvalue(), err.getvalue()

    def test_stats_parse_swap_and_pressure(self):
        """Job 3098: SHOP_STATS_CMD's second sysctl call reads vm.swapusage, hw.memsize and
        kern.memorystatus_vm_pressure_level, so each entry carries swap_pct (swap used as a % of RAM, 1 place, as
        board.swap_used_pct) and vm_pressure (1 normal, 2 warn, 4 critical); a missing line is null, and the other
        readings parse as before. The refresh then runs shop_limit_tick: shop-limit.json gets each worker's start."""
        s = self.serve
        self.workers("shopmac 4 owa,main\nmac2 1 main\nmac3 2 main\nmac4 1 main\n")
        self.stats_state()
        ram = "System-wide memory free percentage: 41%\n"
        outs = {"shopmac": (0, self.LOAD + "total = 2048.00M  used = 555.56M  free = 1492.44M  (encrypted)\n17179869184\n2\n"
                            + ram + self.DF),
                "mac2": (0, self.LOAD + "total = 2048.00M  used = 1638.40M  free = 409.60M  (encrypted)\n8589934592\n"
                         + ram + self.DF),  # no pressure line
                "mac3": (0, self.LOAD + ram + self.DF),  # no swap lines
                "mac4": (0, self.LOAD + "total = 0.00M  used = 0.00M  free = 0.00M\n0\n1\n" + ram + self.DF)}  # a 0 RAM size
        out, err = self.refresh(outs)
        cmd = self.sh.run.call_args_list[0].args[0]
        self.assertEqual([p.strip() for p in cmd.split(";")],
                         ["sysctl -n vm.loadavg hw.ncpu kern.boottime",
                          "sysctl -n vm.swapusage hw.memsize kern.memorystatus_vm_pressure_level",
                          "memory_pressure -Q", 'df -k "$HOME"'])
        got = {e["name"]: e for e in s.SHOP_STATS["value"]}
        self.assertIsNotNone(got["shopmac"]["load5_pct"])  # job 3131: the limit judges the 5 min load
        self.assertEqual({n: (e["swap_pct"], e["vm_pressure"]) for n, e in got.items()},
                         {"shopmac": (3.4, 2), "mac2": (20.0, None), "mac3": (None, None), "mac4": (None, 1)})
        for name in got:
            self.assertEqual([got[name][k] for k in ("free_ram_pct", "cpu_load_pct", "cpu_cores", "free_disk_gb")],
                             [41.0, 25.0, 8, 12.5], name)
            self.assertAlmostEqual(got[name]["boot_at"], 1794958309.184855, places=5)
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), ["shop limit: shopmac - -> 2: started at 2", "shop limit: mac2 - -> 1: started at 1",
                                            "shop limit: mac3 - -> 2: started at 2", "shop limit: mac4 - -> 1: started at 1"])
        self.assertEqual({a: r["limit"] for a, r in json.loads((self.base / "shop-limit.json").read_text()).items()},
                         {"shopmac": 2, "mac2": 1, "mac3": 2, "mac4": 1})

    def test_unreachable_shop_holds_limit(self):
        """Job 3098: a shop that answers nothing (every reading null) is unreachable and its limit holds, its record
        untouched, also while shop.DOWN_TTL reuses that entry; a reachable worker beside it with two tight readings
        drops one step. A failing limit step never stops the refresh, and under unittest with no SCRUM_REGISTRY it
        never touches the real file."""
        s = self.serve
        self.workers("shopmac 8 owa,main\nmac2 4 main\n")
        self.stats_state()
        self.limit(limit=4, why="raised to 4: 10 min with room", since=time.time() - 3600, at=time.time() - 3600)
        self.limit("mac2", limit=3, why="raised to 3: 10 min with room", since=time.time() - 3600, at=time.time() - 3600)
        path = self.base / "shop-limit.json"
        before = json.loads(path.read_text())["shopmac"]
        tight = (0, self.LOAD + "total = 2048.00M  used = 0.00M  free = 2048.00M  (encrypted)\n17179869184\n1\n"
                 "System-wide memory free percentage: 10%\n" + self.DF)
        outs = {"shopmac": (255, ""), "mac2": tight}
        t0 = time.time()
        with mock.patch.object(s.time, "time", return_value=t0):
            self.assertEqual(self.refresh(outs), ("", ""))
        down = s.SHOP_STATS["value"][0]
        self.assertEqual([down[k] for k in ("free_ram_pct", "cpu_load_pct", "swap_pct", "vm_pressure")], [None] * 4)
        with mock.patch.object(s.time, "time", return_value=t0 + 30):
            self.assertEqual(self.refresh(outs), ("shop limit: mac2 3 -> 2: lowered to 2: free RAM 10% (under 20%)\n", ""))
        self.assertEqual([c.kwargs["alias"] for c in self.sh.run.call_args_list], ["shopmac", "mac2", "mac2"],
                         "the down shop is reused, not re-read, inside DOWN_TTL")
        stored = json.loads(path.read_text())
        self.assertEqual(stored["shopmac"], before)
        self.assertEqual(stored["mac2"]["limit"], 2)
        with self.subTest("a failing limit step: the readings still land and the next refresh is not blocked"):
            with mock.patch.object(s.shoplimit, "update", side_effect=OSError("disk full")), \
                    mock.patch.object(s.time, "time", return_value=t0 + 400):
                self.assertEqual(self.refresh(outs), ("", "watchdog: shop limit: disk full\n"))
            self.assertEqual([e["at"] for e in s.SHOP_STATS["value"]], [t0 + 400, t0 + 400])
            self.assertFalse(s.SHOP_STATS["busy"])
        with self.subTest("a reachable worker in use with room for RAISE_SETTLE_S, past its block, goes up one; the down shop holds"):
            outs["mac2"] = (0, self.LOAD + "total = 2048.00M  used = 0.00M  free = 2048.00M  (encrypted)\n17179869184\n1\n"
                            "System-wide memory free percentage: 78%\n" + self.DF)
            on_mac2 = lambda n: [{"id": f"01{i}-x", "stage": "cloud", "shop": f"1{i}", "account": "main", "lane": "fast",
                                  "worker": "mac2"} for i in range(n)]
            self.project("aa", on_mac2(0))
            for now in (t0 + 640, t0 + 820):  # the block on 3 ends at t0 + 630
                with mock.patch.object(s.time, "time", return_value=now):
                    self.assertEqual(self.refresh(outs), ("", ""), "0 running under a limit of 2: not in use, no raise")
            self.project("aa", on_mac2(1))  # job 3106: the quick slot empty still counts as in use
            with mock.patch.object(s.time, "time", return_value=t0 + 850):
                self.assertEqual(self.refresh(outs), (
                    "shop limit: mac2 2 -> 3: raised to 3: 3 min with room (RAM 78% free, CPU 25%, swap 0%)\n", ""))
            self.assertEqual(json.loads(path.read_text())["shopmac"], before)
        with self.subTest("under unittest with no SCRUM_REGISTRY the real shop-limit.json is never touched"), \
                mock.patch.dict(os.environ), \
                mock.patch.object(s.shoplimit, "update", side_effect=AssertionError("touched the real file")):
            os.environ.pop("SCRUM_REGISTRY")
            self.assertIsNone(s.shop_limit_tick(s.SHOP_STATS["value"]))

    PARK = "parked for cool down; resumes when cool down ends"  # board.COOLDOWN_PARK, written out

    def test_cooled_worker_ended_job_parks_not_aborts(self):
        """Job 1994: while a worker's own flag exists, cloud_tick never probes that worker's stage-cloud shop jobs, so
        an ended one is no HOME move, no abort and no requeue; shop_park_ended marks an ended one reason=COOLDOWN_PARK
        (stage cloud and its shop pid kept), leaves one still running there unmarked, and probes no job on a worker that
        is not cooled. A marked job is not probed again, and cloud_tick skips it once the flag is gone too
        (shop_resume_parked owns it). The mark re-checks the live job under the lock."""
        self.assertEqual(self.board.COOLDOWN_PARK, self.PARK)
        self.workers("shopmac 2 owa,main\nmac2 1 main\n")
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa", "worker": "shopmac"},
                                   {"id": "051-y", "stage": "cloud", "shop": "4343", "account": "main"},  # no worker: shopmac
                                   {"id": "052-z", "stage": "cloud", "shop": "4444", "account": "main", "worker": "mac2"}])
        tails = {"050-x": "Parked for cool down\n", "051-y": None, "052-z": None}
        self.sh.ended.side_effect = lambda project, job_id, pid, alias: tails[job_id]
        flag = self.base / "cooldown"
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            (self.base / "cooldown-shopmac").write_text("")
            with mock.patch.object(self.board, "gh_api", return_value=[]):
                self.assertEqual(self.cloud(), "")
            self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "052-z", 4444, alias="mac2")],
                             "cloud_tick probes no job on a cooled worker")
            job = self.job(root, "050-x")
            self.assertEqual((job["stage"], job["reason"], job["shop"]), ("cloud", None, "4242"))
            self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue")
            self.sh.ended.reset_mock()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(self.serve.shop_park_ended("mm", self.projects["mm"], root), 1)
            self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "050-x", 4242, alias="shopmac"),
                                                            mock.call("mm", "051-y", 4343, alias="shopmac")])
            self.assertEqual(out.getvalue(), "shop: mm: 050-x: parked on shopmac for cool down\n")
            job = self.job(root, "050-x")
            self.assertEqual((job["stage"], job["reason"], job["shop"], job.get("stalled")),
                             ("cloud", self.PARK, "4242", None))
            self.assertEqual([self.job(root, i)["reason"] for i in ("051-y", "052-z")], [None, None])
            self.sh.ended.reset_mock()
            self.assertEqual(self.serve.shop_park_ended("mm", self.projects["mm"], root), 0)
            self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "051-y", 4343, alias="shopmac")],
                             "a marked job is not probed again")
            (self.base / "cooldown-shopmac").unlink()
            self.serve.CLOUD_LAST.clear()
            self.serve.SHOP_PROBE_LAST.clear()
            self.sh.ended.reset_mock()
            self.sh.ended.side_effect = lambda project, job_id, pid, alias: "Session over\n" if job_id == "050-x" else None
            with mock.patch.object(self.board, "gh_api", return_value=[]):
                self.assertEqual(self.cloud(), "")
            self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "051-y", 4343, alias="shopmac"),
                                                            mock.call("mm", "052-z", 4444, alias="mac2")],
                             "flag gone: a marked job is still not cloud_tick's")
            self.assertEqual(self.job(root, "050-x")["stage"], "cloud")
            self.sh.ended.reset_mock()
            self.assertEqual(self.serve.shop_park_ended("mm", self.projects["mm"], root), 0)
            self.assertEqual(self.sh.ended.call_args_list, [], "no cooled worker: no ssh")
            (self.base / "cooldown-shopmac").write_text("")

            def moved(project, job_id, pid, alias):  # the sync brought it home while the probe ran
                with self.board.locked_board(root) as b:
                    self.board.find(b, job_id).update(stage="spec", shop=None)
                return "Session over\n"
            self.sh.ended.side_effect = moved
            self.assertEqual(self.serve.shop_park_ended("mm", self.projects["mm"], root), 0)
            job = self.job(root, "051-y")
            self.assertEqual((job["stage"], job["reason"]), ("spec", None), "a job that moved meanwhile is not marked")

    def test_shop_hard_stop_parks_shop_jobs_until_reset(self):
        """Job 2147: serve.py hard_stop_tick only stopped local pids. shop_hard_stop sends shop.stop for each stage-cloud
        shop job on an account board.hard_stop holds, then marks it COOLDOWN_PARK with limitResetAt at that 7d reset less
        the final hour, so shop_resume_parked leaves it until then. Other accounts, parked jobs and finished jobs are
        untouched, and a failed stop leaves the job for the next pass."""
        s = self.serve
        self.workers("shopmac 2 owa,main\n")
        s.SHOP_COOL_SYNCED.clear()
        self.addCleanup(s.SHOP_COOL_SYNCED.clear)
        reset = int(time.time()) + 3 * 86400
        (self.main / "usage.json").write_text(json.dumps({"written_at": time.time(), "rate_limits": {"seven_day": {
            "used_percentage": 99, "resets_at": reset}}}))  # main is hard stopped; owa (setUp's week) is not
        root = self.project("mm", [
            {"id": "050-x", "stage": "cloud", "shop": "4242", "account": "main", "worker": "shopmac"},
            {"id": "051-y", "stage": "cloud", "shop": "4343", "account": "owa", "worker": "shopmac"},
            {"id": "052-z", "stage": "cloud", "shop": "4444", "account": "main", "worker": "shopmac", "reason": self.PARK},
            {"id": "053-d", "stage": "done", "shop": "4545", "account": "main", "worker": "shopmac"},
            {"id": "054-f", "stage": "cloud", "shop": "4646", "account": "main"}])  # no worker: shopmac
        self.sh.stop.side_effect = lambda project, job_id, pid, alias: job_id != "054-f"
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(self.board, "log_process") as log:
            self.assertEqual(s.shop_hard_stop("mm", self.projects["mm"], root), 1)
        self.assertEqual(self.sh.stop.call_args_list, [mock.call("mm", "050-x", 4242, alias="shopmac"),
                                                       mock.call("mm", "054-f", 4646, alias="shopmac")])
        job = self.job(root, "050-x")
        self.assertEqual((job["stage"], job["shop"], job["reason"]), ("cloud", "4242", self.PARK))
        self.assertEqual(job["limitResetAt"], reset - self.board.FINAL_HOUR_SECS)
        for job_id in ("051-y", "052-z", "053-d", "054-f"):
            self.assertNotIn("limitResetAt", self.job(root, job_id), job_id)
        self.assertEqual(self.job(root, "054-f").get("reason"), None, "a failed stop retries next pass")
        self.assertEqual(log.call_args.args[:2], ("Usage windows", "stopped"))
        self.assertEqual(out.getvalue(), "shop: mm: 050-x: stopped on shopmac at the hard stop\n")
        s.SHOP_COOL_SYNCED["shopmac"] = False  # cool down is off, but the job waits for its reset
        with mock.patch.object(self.board, "orchestrator_model", return_value="m"):
            self.sh.start.return_value = 7777
            with contextlib.redirect_stdout(io.StringIO()):  # only 052-z, parked for cool down alone, restarts
                self.assertEqual(s.shop_resume_parked("mm", self.projects["mm"], root), 1)
            self.assertEqual([c.args[1] for c in self.sh.start.call_args_list], ["052-z"])
            self.assertEqual(self.job(root, "050-x")["reason"], self.PARK)
            with self.board.locked_board(root) as b:
                self.board.find(b, "050-x")["limitResetAt"] = int(time.time()) - 1
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(s.shop_resume_parked("mm", self.projects["mm"], root), 1)
        job = self.job(root, "050-x")
        self.assertEqual((job["shop"], job["reason"], job.get("limitResetAt")), ("7777", None, None))

    def test_shop_resume_parked_restarts_after_cooldown(self):
        """Job 1994: shop_resume_parked restarts each stage-cloud job marked COOLDOWN_PARK on its own worker (no worker
        field: shopmac) with shop.start, the prompt `/trevskills-scrum resume <id>`, the job's account and its
        orchestrator model, once that worker's flag is gone here and shop_cool_sync has removed it on the shop Mac
        (SHOP_COOL_SYNCED False); it stores the new shop pid, clears the reason and returns the sessions restarted. An
        unmarked or finished job is never started; a job that moved during the start is not marked and the new session
        is stopped."""
        s = self.serve
        self.workers("shopmac 2 owa,main\nmac2 1 main\n")
        s.SHOP_COOL_SYNCED.clear()
        self.addCleanup(s.SHOP_COOL_SYNCED.clear)
        root = self.project("mm", [
            {"id": "050-x", "stage": "cloud", "shop": "4242", "account": "main", "worker": "shopmac", "reason": self.PARK},
            {"id": "051-y", "stage": "cloud", "shop": "4343", "account": "owa", "reason": self.PARK},  # no worker: shopmac
            {"id": "052-z", "stage": "cloud", "shop": "4444", "account": "owa", "worker": "shopmac"},  # not marked
            {"id": "053-d", "stage": "done", "shop": "4545", "worker": "shopmac", "reason": self.PARK},
            {"id": "054-m", "stage": "cloud", "shop": "4646", "account": "main", "worker": "mac2", "reason": self.PARK}])
        pids = {"050-x": 5050, "051-y": 5151, "054-m": 5454}
        self.sh.start.side_effect = lambda project, job_id, prompt, account, model, alias, artifact: pids[job_id]
        flag = self.base / "cooldown"
        resume = lambda: s.shop_resume_parked("mm", self.projects["mm"], root)
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)), \
                mock.patch.object(self.board, "orchestrator_model", side_effect=lambda r, job_id=None: f"m-{job_id}"):
            (self.base / "cooldown-shopmac").write_text("")
            (self.base / "cooldown-mac2").write_text("")
            s.SHOP_COOL_SYNCED.update(shopmac=False, mac2=False)
            self.assertEqual(resume(), 0, "the flag still exists here")
            (self.base / "cooldown-shopmac").unlink()
            for state in (None, True):
                with self.subTest(synced=state):
                    s.SHOP_COOL_SYNCED["shopmac"] = state
                    self.assertEqual(resume(), 0, "the shop Mac's own flag is not known to be gone")
            self.sh.start.assert_not_called()
            s.SHOP_COOL_SYNCED["shopmac"] = False
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(resume(), 2)
            self.assertEqual(self.sh.start.call_args_list, [
                mock.call("mm", "050-x", "/trevskills-scrum resume 050-x", "main", model="m-050-x", alias="shopmac", artifact=False),
                mock.call("mm", "051-y", "/trevskills-scrum resume 051-y", "owa", model="m-051-y", alias="shopmac", artifact=False)])
            self.assertEqual(out.getvalue(), "shop: mm: 050-x: resumed on shopmac (pid 5050)\n"
                                             "shop: mm: 051-y: resumed on shopmac (pid 5151)\n")
            for job_id, pid in (("050-x", "5050"), ("051-y", "5151")):
                job = self.job(root, job_id)
                self.assertEqual((job["stage"], job["shop"], job["reason"]), ("cloud", pid, None), job_id)
            self.assertEqual(self.job(root, "050-x")["worker"], "shopmac")
            self.assertEqual((self.job(root, "054-m")["shop"], self.job(root, "054-m")["reason"]), ("4646", self.PARK),
                             "mac2 still cooled")
            self.assertEqual(self.job(root, "053-d")["shop"], "4545")
            self.sh.start.reset_mock()
            self.assertEqual(resume(), 0, "nothing left marked on shopmac")
            self.sh.start.assert_not_called()
            (self.base / "cooldown-mac2").unlink()

            def aborted(project, job_id, prompt, account, model, alias, artifact):  # Trevor aborted it while the start ran
                with self.board.locked_board(root) as b:
                    self.board.find(b, job_id)["stage"] = "aborted"
                return 5454
            self.sh.start.side_effect = aborted
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(resume(), 0)
            self.assertEqual(self.sh.run.call_args_list, [mock.call("kill 5454", 60, alias="mac2")])
            self.assertEqual(self.job(root, "054-m")["shop"], "4646", "not marked")
            self.assertTrue(err.getvalue().startswith("shop: mm: 054-m: not resumed ("), err.getvalue())

    def test_shop_resume_parked_retries_failed_start(self):
        """Job 1994: a shop.start that returns None leaves the job marked COOLDOWN_PARK with its old shop pid and prints
        one `resume failed` line; the next call starts it again."""
        s = self.serve
        s.SHOP_COOL_SYNCED.clear()
        self.addCleanup(s.SHOP_COOL_SYNCED.clear)
        s.SHOP_COOL_SYNCED["shopmac"] = False
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa",
                                    "worker": "shopmac", "reason": self.PARK}])
        self.sh.start.return_value = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(s.shop_resume_parked("mm", self.projects["mm"], root), 0)
        self.assertEqual(err.getvalue(), "shop: mm: 050-x: resume failed on shopmac\n")
        job = self.job(root, "050-x")
        self.assertEqual((job["stage"], job["shop"], job["reason"]), ("cloud", "4242", self.PARK))
        self.sh.start.return_value = 6060
        self.assertEqual(s.shop_resume_parked("mm", self.projects["mm"], root), 1)
        self.assertEqual(self.sh.start.call_count, 2)
        job = self.job(root, "050-x")
        self.assertEqual((job["stage"], job["shop"], job["reason"]), ("cloud", "6060", None))

    def test_fast_job_goes_before_older_standard_job(self):
        root = self.project("mm", self.runall({"id": "043-a", "lane": "standard"}, {"id": "090-b", "lane": "fast"}))
        flag = self.base / "cooldown"
        flag.write_text("")
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            self.assertIs(self.tick()[0], True)
        self.assertEqual(self.job(root, "090-b")["stage"], "cloud")
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")

    def test_heavy_job_only_for_pool_jobs(self):
        """Job 2114: many done children on the board cost no heavy_job call, and each pool child gets its parent's lane."""
        done = [{"id": f"{100 + n}-d", "stage": "done", "parent": PAR, "lane": "standard"} for n in range(30)]
        self.project("mm", self.runall({"id": "043-a", "lane": "standard"}) + done)
        real = self.board.heavy_job
        with mock.patch.object(self.board, "heavy_job", side_effect=real) as hj:
            self.tick()
        self.assertEqual([c.args[1]["id"] for c in hj.mock_calls], ["043-a"])
        self.assertEqual(hj.mock_calls[0].kwargs["parent_lane"], "runall")

    def test_two_job_cap_across_boards(self):
        # job 3098: no workers.txt gives a ceiling of shop.AUTO_CEILING (8), and no shop-limit.json starts the limit at 2
        self.assertEqual(self.serve.shop.workers(), [("shopmac", 8, ("owa", "main"))])
        self.assertFalse((self.base / "shop-limit.json").exists())
        root = self.project("mm", self.runall({"id": "043-a"}))
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main", "lane": "fast"}])
        self.project("bb", [{"id": "020-y", "stage": "cloud", "shop": "12", "account": "owa", "lane": "fast"}])  # fast: job 1314's heavy limit never applies
        self.project("cc", [{"id": "030-z", "stage": "cloud"}])  # a claude.ai session: not on the shop
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [], "two shop jobs run: not even ready() is asked")
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        self.project("bb", [{"id": "020-y", "stage": "done"}])
        self.assertEqual(self.tick(), (False, "", ""), "job 3106: the free slot is kept for a quick job")
        self.project("aa", [{"id": "010-x", "stage": "done"}])
        self.assertIs(self.tick()[0], True)
        self.assertEqual(self.job(root, "043-a")["shop"], "4242")

    def limit(self, alias="shopmac", **state):
        """This test's shop-limit.json record for alias (job 3098), beside setUp's SCRUM_REGISTRY."""
        path = self.base / "shop-limit.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        data[alias] = {"since": time.time() - 60, "at": time.time() - 60, "peak": state.get("limit"), "blocked": {}, **state}
        path.write_text(json.dumps(data))

    def busy(self, n, name="aa"):
        """n fast (never heavy) shop jobs running on shopmac in repo `name`; its root."""
        return self.project(name, [{"id": f"01{i}-x", "stage": "cloud", "shop": f"1{i}", "account": "main", "lane": "fast"}
                                   for i in range(n)])

    def test_worker_uses_adaptive_limit(self):
        """Job 3098: shop_worker and shop_full cap shopmac at its shop-limit.json limit under the ceiling (no
        workers.txt: shop.AUTO_CEILING, 8). With limit 3, 1 running leaves room for a second build (job 3106: the third
        slot is a quick job's); 3 running is `at limit 3 of 8 (<why>)`, a shop_full gate and no probe."""
        why = "raised to 3: 10 min with room (RAM 78% free, CPU 25%, swap 0%)"
        self.limit(limit=3, why=why)
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "044-b"}))
        self.busy(1)
        self.assertEqual(self.serve.shop_full(), [])
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n", ""))
        self.sh.reset_mock()
        self.busy(2)
        self.assertEqual(self.serve.shop_full(), ["shopmac"])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [], "at its limit: never probed")
        self.assertEqual(self.serve.SHOP_WHY["shopmac"], f"at limit 3 of 8 ({why})")
        self.assertIn("shop_full:shopmac", (root / "jobs" / "044-b" / "queue-gates.txt").read_text().split())
        self.assertEqual(self.job(root, "044-b")["stage"], "waiting")
        with self.subTest("a workers.txt max under the stored limit caps it"):
            self.workers("shopmac 2 owa,main\n")
            self.busy(2)
            self.project("mm", self.runall({"id": "044-b"}))
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.serve.SHOP_WHY["shopmac"], "at limit 2 of 2 (held at the ceiling 2 (workers.txt))")
            self.assertEqual(self.serve.shop_full(), ["shopmac"])
        with self.subTest("no record yet: the start limit, 2"):
            (self.base / "workers.txt").unlink()
            (self.base / "shop-limit.json").unlink()
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.serve.SHOP_WHY["shopmac"], "at limit 2 of 8 (started at 2)")
        with self.subTest("under unittest with no SCRUM_REGISTRY the real shop-limit.json is never read"), \
                mock.patch.dict(os.environ), \
                mock.patch.object(self.serve.shoplimit, "load", side_effect=AssertionError("read the real file")):
            os.environ.pop("SCRUM_REGISTRY")
            self.assertEqual(self.serve.shop_limits(), {})

    def test_lowered_limit_stops_starts_only(self):
        """Job 3098: a limit lowered to the floor, 2, under 3 running shop jobs only stops new starts: no job starts, nothing on
        the shop is stopped or killed, and the 3 stay in stage cloud on the shop."""
        why = "lowered to 1: free RAM 15% (under 20%)"
        self.limit(limit=1, why=why, blocked={"2": time.time() + 1800})
        root = self.project("mm", self.runall({"id": "043-a"}))
        aa = self.busy(3)
        with mock.patch("os.kill") as kill, mock.patch("os.killpg") as killpg:
            self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [], "no shop.stop, no probe")
        self.assertEqual((kill.call_args_list, killpg.call_args_list), ([], []))
        self.assertEqual([(self.job(aa, f"01{i}-x")["stage"], self.job(aa, f"01{i}-x")["shop"]) for i in range(3)],
                         [("cloud", "10"), ("cloud", "11"), ("cloud", "12")])
        self.assertEqual(self.serve.SHOP_WHY["shopmac"], "at limit 2 of 8 (held at the floor 2 (quick job slot))")
        self.assertEqual(self.serve.shop_full(), ["shopmac"])
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")

    # --- job 3106: one slot of each worker's limit is reserved for a quick job ---
    def fast(self, job_id, urgent=False, **extra):
        """A queued fast launch with its own Likely file; urgent=True makes it a quick job."""
        return self.queued(job_id, lane="fast", likely=[f"src/{job_id}.py"], **({"urgent": True} if urgent else {}), **extra)

    def running_builds(self, n, name="aa", **extra):
        """n running shop builds (light, not quick) in repo `name`, each with its own Likely file."""
        return self.project(name, [{"id": f"01{i}-{name}", "stage": "cloud", "shop": f"1{i}", "account": "main",
                                    "lane": "fast", "likely": [f"src/{name}{i}.py"], **extra} for i in range(n)])

    def started(self, job_id, alias="shopmac"):
        return (True, f"shop: mm: {job_id}: started on {alias} (pid 4242, account owa)\n", "")

    def test_long_builds_never_take_the_quick_slot(self):
        self.limit(limit=3, why="raised to 3: 10 min with room")
        self.running_builds(2)
        root = self.project("mm", [self.fast("050-b")])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.job(root, "050-b")["stage"], "spec")
        self.assertEqual(self.serve.gate_entries(root, {"id": "050-b"})["shop_full:shopmac"],
                         "shop_full:shopmac (its free slot is reserved for a quick job)")
        self.assertIn("reserved for a quick job", self.serve.SHOP_WHY["shopmac"])
        root = self.project("mm", [self.fast("050-b"), self.fast("060-q", urgent=True)])
        self.assertEqual(self.tick(), self.started("060-q"))
        self.assertEqual(self.job(root, "050-b")["stage"], "spec")

    def test_shop_tick_honours_worker_pin(self):
        """Job 3235: a job a phone send pinned to a worker (runs_on_worker) goes only there; a pin whose alias left
        workers.txt is ignored."""
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        with self.subTest("an earlier worker with room is passed over"):
            self.project("mm", [self.fast("050-q", urgent=True, runs_on_worker="mac2")])
            self.assertEqual(self.tick(), self.started("050-q", "mac2"))
        with self.subTest("a pinned simple job is not under the simple hold"):
            self.project("mm", [self.queued("051-s", lane="simple", runs_on_worker="mac2")])
            self.assertEqual(self.tick(), self.started("051-s", "mac2"))
        with self.subTest("unpinned work still goes to the first worker"):
            root = self.project("mm", [self.fast("052-p", urgent=True, runs_on_worker="mac2"),
                                       self.fast("053-u", urgent=True)])
            self.serve.SHOP_JOB_HOLD[("mac2", "052-p")] = (time.time() + 600, "clone")
            self.assertEqual(self.tick(), self.started("053-u"))
            self.assertEqual((root / "jobs" / "052-p" / "queue-gates.txt").read_text(), "shop_step_failed:mac2:clone\n")
        with self.subTest("its worker full: it waits, naming that worker only"):
            self.serve.SHOP_JOB_HOLD.clear()
            self.workers("shopmac 8 owa,main\nmac2 1 owa,main\n")
            self.running_builds(1, worker="mac2")
            root = self.project("mm", [self.fast("054-p", runs_on_worker="mac2")])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual((root / "jobs" / "054-p" / "queue-gates.txt").read_text(), "shop_full:mac2\n")
        with self.subTest("its worker unready: the reason names it"):
            self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
            self.project("aa", [])
            self.sh.ready.side_effect = lambda alias=None, **kw: {**READY, "ready": alias != "mac2", "gh": alias != "mac2"}
            root = self.project("mm", [self.fast("055-p", urgent=True, runs_on_worker="mac2")])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual((root / "jobs" / "055-p" / "queue-gates.txt").read_text(), "shop_unready:mac2\n")
            self.sh.ready.side_effect = None
        with self.subTest("an alias that left workers.txt is ignored"):
            self.project("mm", [self.fast("056-p", urgent=True, runs_on_worker="gone")])
            self.assertEqual(self.tick(), self.started("056-p"))

    def test_shop_tick_sends_in_order_each_to_its_own_worker(self):
        """Job 3235: the pool's order holds with a pin in it: a pinned job goes to its worker, unpinned work to the first."""
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        pinned = lambda n="062-p", **kw: self.fast(n, runs_on_worker="mac2", **kw)
        with self.subTest("a main job goes nowhere"):
            self.project("mm", [self.fast("060-m", urgent=True, runs_on="main"), pinned(urgent=True)])
            self.assertEqual(self.tick(), self.started("062-p", "mac2"))
        with self.subTest("a job held on the first worker leaves the pinned one its turn"):
            self.project("mm", [self.fast("061-u", urgent=True), pinned(urgent=True)])
            self.serve.SHOP_JOB_HOLD[("shopmac", "061-u")] = (time.time() + 600, "clone")
            self.assertEqual(self.tick(), self.started("062-p", "mac2"))
        self.serve.SHOP_JOB_HOLD.clear()
        heavy = lambda: self.queued("070-h", lane="standard", likely=["src/h.py"])
        with self.subTest("an urgent pinned job goes before a later unpinned one"):
            self.project("mm", [heavy(), pinned("071-p", urgent=True)])
            self.assertEqual(self.tick(), self.started("071-p", "mac2"))
        with self.subTest("an unpinned job goes before a later pinned one, which says so"):
            root = self.project("mm", [self.fast("072-u", urgent=True), pinned("073-p")])
            self.assertEqual(self.tick(), self.started("072-u"))
            self.assertEqual(set(self.serve.gate_entries(root, {"id": "073-p"})), {"shop_behind:072-u"})
        with self.subTest("a heavy job held on the first worker leaves the pinned one its turn"):
            self.limit(limit=3, why="x")
            self.running_builds(1, lane="standard")
            self.project("mm", [heavy(), pinned("077-p")])
            self.assertEqual(self.tick(), self.started("077-p", "mac2"))

    def test_shop_tick_overlap_held_child_never_blocks_a_pinned_job(self):
        """Job 3235: a Run-all child cmd_ready refuses (its files are a running job's) stays held on shopmac; the job
        pinned to idle mac2 still starts, in the same pass."""
        self.workers("shopmac 4 owa,main\nmac2 4 owa,main\n")
        root = self.project("mm", self.runall({"id": "043-a", "likely": ["src/a.py"]}) + [
            {"id": "010-busy", "stage": "building", "lane": "fast", "likely": ["src/a.py"]},
            self.fast("071-p", runs_on_worker="mac2")])
        self.assertEqual(self.tick(), self.started("071-p", "mac2"))
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")

    def test_shop_tick_heavy_pinned_job_says_its_heavy_slot_is_taken(self):
        """Job 3235: mac2 has room but its heavy slot is taken: the heavy job pinned there waits with that reason, sent
        nowhere else, whether or not other work goes."""
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        self.limit("mac2", limit=3, why="x")
        self.running_builds(1, worker="mac2", lane="standard")
        heavy = lambda: self.queued("074-h", lane="standard", likely=["src/h.py"], runs_on_worker="mac2")
        for name, others, want in (("nothing else to send", [], (False, "", "")),
                                   ("other work goes", [self.fast("075-u")], self.started("075-u"))):
            with self.subTest(name):
                root = self.project("mm", [heavy(), *others])
                self.assertEqual(self.tick(), want)
                self.assertEqual(set(self.serve.gate_entries(root, {"id": "074-h"})), {"shop_heavy:mac2"})
                self.assertEqual(self.job(root, "074-h")["stage"], "spec")
        with self.subTest("a light pinned job still goes there"):
            self.project("mm", [self.fast("076-l", runs_on_worker="mac2")])
            self.assertEqual(self.tick(), self.started("076-l", "mac2"))
        with self.subTest("the heavy one starts there once the slot is free"):
            self.running_builds(1, worker="mac2")
            self.project("mm", [heavy()])
            self.assertEqual(self.tick(), self.started("074-h", "mac2"))

    def test_shop_tick_pinned_quick_job_takes_the_reserved_slot(self):
        self.workers("shopmac 8 owa,main\nmac2 2 owa,main\n")
        self.running_builds(1, worker="mac2")
        self.project("mm", [self.fast("063-q", urgent=True, runs_on_worker="mac2")])
        self.assertEqual(self.tick(), self.started("063-q", "mac2"))
        with self.subTest("a long job is no work for a worker with only its quick slot left"):
            self.workers("shopmac 2 owa,main\nmac2 8 owa,main\n")
            self.running_builds(1)
            self.project("mm", [self.fast("090-b"), self.fast("091-q", urgent=True, runs_on_worker="mac2")])
            self.assertEqual(self.tick(), self.started("091-q", "mac2"))

        with self.subTest("a pinned quick job never holds unpinned work on a worker with only its quick slot left"):
            self.running_builds(1)
            self.project("mm", [self.fast("092-b"), self.fast("093-q", urgent=True, runs_on_worker="mac2")])
            self.serve.SHOP_JOB_HOLD[("mac2", "093-q")] = (time.time() + 600, "clone")
            self.assertEqual(self.tick(), self.started("092-b", "mac2"))

    def test_shop_tick_probes_no_worker_past_the_pinned_one(self):
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\nmac3 8 owa,main\n")
        self.project("mm", [self.fast("094-u", urgent=True), self.fast("095-p", runs_on_worker="mac2")])
        self.assertEqual(self.tick(), self.started("094-u"))
        self.assertEqual({c.kwargs.get("alias") for c in self.sh.ready.call_args_list}, {"shopmac", "mac2"})

    def test_shop_tick_every_worker_full_names_only_the_pinned_one(self):
        self.workers("shopmac 1 owa,main\nmac2 1 owa,main\n")
        self.running_builds(1, name="aa")
        self.running_builds(1, name="bb", worker="mac2")
        root = self.project("mm", [self.fast("096-p", runs_on_worker="mac2"), self.fast("097-u")])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(set(self.serve.gate_entries(root, {"id": "096-p"})), {"shop_full:mac2"})
        self.assertEqual(set(self.serve.gate_entries(root, {"id": "097-u"})), {"shop_full:shopmac", "shop_full:mac2"})

    def test_shop_tick_new_work_goes_to_the_first_spare_worker(self):
        """Job 3235: a pinned job whose worker is full leaves new backlog work to the first other worker."""
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\nmac3 1 owa,main\n")
        self.running_builds(1, worker="mac3")
        root = self.project("mm", [self.fast("064-p", runs_on_worker="mac3")], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the widget label\n")
        self.assertEqual(self.tick(), self.started("065-reword-the-widget-label"))

    def test_shop_tick_cooled_pinned_worker_says_so(self):
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        root = self.project("mm", [self.fast("081-u", urgent=True), self.fast("082-p", runs_on_worker="mac2")])
        with mock.patch.object(self.board, "cooling_down", side_effect=lambda worker=None: worker == "mac2"):
            self.assertEqual(self.tick(), self.started("081-u"))
        self.assertEqual(self.serve.gate_entries(root, {"id": "082-p"})["shop_unready:mac2"],
                         "shop_unready:mac2 (cooled down)")

    def test_quick_slot_holds_new_backlog_work(self):
        self.running_builds(1)  # limit 2: the free slot is the quick one
        root = self.project("mm", [], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the widget label\n")
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.board.read_board(root)["jobs"], [])
        with self.subTest("a quick job that turns out main-only never hands its slot to new work"):
            root = self.project("mm", [self.fast("060-q", urgent=True)], profile=AUTO)
            (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the widget label\n")
            with mock.patch.object(self.board, "tag_runs_on", return_value="main"):
                self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual([j["id"] for j in self.board.read_board(root)["jobs"]], ["060-q"])
        with self.subTest("with the other slot free, the backlog item goes"):
            self.project("aa", [])
            root = self.project("mm", [], profile=AUTO)
            (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the widget label\n")
            self.assertEqual(self.tick(), self.started("001-reword-the-widget-label"))

    def test_let_through_task_job_takes_the_quick_slot(self):
        """No second rule for a task job: once shop_excluded lets it through, the reserve treats it as quick."""
        self.running_builds(1)
        root = self.project("mm", [self.queued("060-t", lane="task", urgent=True, likely=["src/t.py"])])
        self.assertEqual(self.tick(), (False, "", ""), "a task job stays home today")
        with mock.patch.object(self.board, "shop_excluded", return_value=False):
            self.assertEqual(self.tick(), self.started("060-t"))
        self.assertEqual(self.job(root, "060-t")["stage"], "cloud")

    # --- job 3167: a held One With Arts now task goes to the shop ---
    OWA = "onewitharts"

    def owa_task(self, job_id="060-t", **extra):
        """A queued now task (Trevor's own `Lane: task` start)."""
        return self.queued(job_id, **{"started_by": "hand", "lane": "task",
                                      "feature": "Look up order 1200 in .env.prod's database\nLane: task\n", **extra})

    def room(self, **env):
        """This Mac with room for a task: no criterion-1 hold unless `env` sets one."""
        return mock.patch.dict(os.environ, {"SCRUM_FREE_RAM": "80", "SCRUM_SWAP_PCT": "0", "SCRUM_VM_PRESSURE": "1",
                                            "SCRUM_PS": os.devnull, "SCRUM_FREE_DISK_GB": "500", "SCRUM_CPU_LOAD_PCT": "1",
                                            "SCRUM_SWAP_LOG": str(self.base / "swap.json"), **env})

    def owa_started(self, job_id="060-t"):
        return (True, f"shop: onewitharts: {job_id}: started on shopmac (pid 4242, account owa)\n", "")

    def owa_home(self, root, job_id="060-t", err=""):
        """The tick sends nothing and the job stays queued here."""
        self.assertEqual(self.tick(self.OWA), (False, "", err))
        self.assertEqual(self.job(root, job_id)["stage"], "spec")
        self.assertIn("queued_launch", self.job(root, job_id))
        self.sh.start.assert_not_called()

    def test_held_onewitharts_now_task_goes_to_shop(self):
        """Job 3167: each memory hold, and another running now task, sends it on the next pass, urgent or not."""
        ps = self.base / "ps"
        ps.write_text("00:10 claude -p /trevskills-scrum start 001-a\n00:20 claude -p /trevskills-scrum start 002-b\n")
        holds = {"free RAM": {"SCRUM_FREE_RAM": "5", "SCRUM_SWAP_PCT": "15"},  # that swap makes ram_room answer 1
                 "memory pressure": {"SCRUM_VM_PRESSURE": "4"},
                 "swap": {"SCRUM_SWAP_PCT": "30", "SCRUM_FREE_RAM": "30"},
                 "no RAM share": {"SCRUM_FREE_RAM": "22"}, "young sessions": {"SCRUM_PS": str(ps)}}
        for why, env in holds.items():
            for urgent in (False, True):
                with self.subTest(why, urgent=urgent), self.room(**env):
                    root = self.project(self.OWA, [self.owa_task(**({"urgent": True} if urgent else {}))])
                    self.assertEqual(self.tick(self.OWA), self.owa_started())
                    job = self.job(root, "060-t")
                    self.assertEqual((job["stage"], job["shop"], job["worker"]), ("cloud", "4242", "shopmac"))
                    self.assertNotIn("queued_launch", job)
        with self.subTest("another now task runs here"), self.room(), \
                mock.patch.object(self.board, "session_alive_fn", return_value=lambda job: job["id"] == "010-n"):
            self.project("mm", [{"id": "010-n", "stage": "building", "lane": "task", "now_task": True}])
            self.project(self.OWA, [self.owa_task()])
            self.assertEqual(self.tick(self.OWA), self.owa_started())
        del self.projects["mm"]
        with self.subTest("only the reserved quick slot is free"), self.room(SCRUM_FREE_RAM="5"):
            self.running_builds(1)
            root = self.project(self.OWA, [self.fast("050-b"), self.owa_task()])  # and it goes before a lower id
            self.assertEqual(self.tick(self.OWA), self.owa_started())
            self.assertEqual(self.job(root, "050-b")["stage"], "spec")
            self.assertEqual(self.board.shop_quick_by_worker(), {"shopmac": 1})
        del self.projects["aa"]
        with self.subTest("a clicked BigBoy child with the heavy slots full"), self.room(SCRUM_FREE_RAM="5"):
            self.workers("shopmac 8 owa,main\n")
            self.project("aa", [{"id": "011-h", "stage": "cloud", "shop": "11", "lane": "standard", "likely": ["src/h.py"]}])
            self.project(self.OWA, [{"id": PAR, "stage": "running", "lane": "bigboy", "paused": True, "children": ["060-t"]},
                                    self.owa_task(parent=PAR, started_by="runall", play_queued_manual=True)])
            with mock.patch.object(self.serve.shoplimit, "heavy_slots", return_value=1):
                self.assertEqual(self.tick(self.OWA), self.owa_started())
            self.assertNotIn("play_queued_manual", self.job(self.projects[self.OWA] / "scrum", "060-t"))
            self.assertEqual(self.board.shop_quick_by_worker(), {"shopmac": 1})  # sent, it still counts as quick

    def test_held_onewitharts_now_task_stays_home_with_no_worker(self):
        """Job 3407: no shop worker has room, so the held now task stays queued here."""
        with self.room(SCRUM_FREE_RAM="5"):
            self.running_builds(2)
            self.owa_home(self.project(self.OWA, [self.owa_task()]))
            self.serve.write_shop_room()
            self.assertEqual(self.room_file()["workers"], [])

    def test_onewitharts_task_stays_home(self):
        """Job 3167: what stays queued on this Mac."""
        ps = self.base / "ps"
        ps.write_text("10:10 claude -p /trevskills-scrum start 001-a\n" * self.board.MAX_SESSIONS)
        cool = self.base / "cooldown"
        cool.write_text("")
        free = {"SCRUM_FREE_RAM": "80"}
        for why, env in {"this Mac has room": free, "only cool-down": {**free, "SCRUM_COOLDOWN": str(cool)},
                         "only disk": {**free, "SCRUM_FREE_DISK_GB": "1"},
                         "only the session ceiling": {**free, "SCRUM_PS": str(ps)}}.items():
            with self.subTest(why), self.room(**env):
                self.owa_home(self.project(self.OWA, [self.owa_task()]))
        with self.room(SCRUM_FREE_RAM="5"):
            for why, job in {"for later": self.owa_task(feature="Look it up\nLane: task\nFor later: yes\n"),
                             "a Run all child nobody clicked": self.owa_task(started_by="runall", parent=PAR),
                             "Runs on: main": self.owa_task(feature="Look it up\nLane: task\nRuns on: main\n"),
                             "a listed term": self.owa_task(feature="Print it on the printer\nLane: task\n"),
                             "stored main": self.owa_task(runs_on="main")}.items():
                with self.subTest(why):
                    self.owa_home(self.project(self.OWA, [job]))
            with self.subTest("a waiting Run all child is claimed here"):
                root = self.project(self.OWA, self.runall({"id": "060-t", "lane": "task", "play_queued_manual": True}))
                self.assertEqual(self.tick(self.OWA), (False, "", ""))
                self.assertEqual(self.job(root, "060-t")["stage"], "waiting")
            with self.subTest("a report.md is there"):
                root = self.project(self.OWA, [self.owa_task()])
                (root / "jobs" / "060-t" / "report.md").write_text("Sent.\n")
                self.owa_home(root)
            with self.subTest("another project"):
                root = self.project("mm", [self.owa_task()])
                self.assertEqual(self.tick(), (False, "", ""))
                self.assertEqual(self.job(root, "060-t")["stage"], "spec")
            with self.subTest("the shop is down"):
                self.sh.ready.return_value = {**READY, "ready": False, "up": False}
                self.owa_home(self.project(self.OWA, [self.owa_task()]))

    def test_task_dispatch_sends_env_prod(self):
        """Job 3167: only a One With Arts task's dispatch sends .env.prod; a later non-task one takes it off again."""
        env = {"copy": ["env_copy", "prod_env_copy", "profile_copy"], "none": ["env_copy", "profile_copy"],
               "remove": ["env_copy", "prod_env_remove", "profile_copy"]}

        def steps():
            return [c for c in self.calls() if c in ("env_copy", "prod_env_copy", "prod_env_remove", "profile_copy")]
        with self.room(SCRUM_FREE_RAM="5"):
            with self.subTest("a task"):
                self.project(self.OWA, [self.owa_task()])
                self.assertEqual(self.tick(self.OWA), self.owa_started())
                self.assertEqual(steps(), env["copy"])
                self.sh.prod_env_copy.assert_called_once_with("onewitharts", str(self.projects[self.OWA]), alias="shopmac")
            for got, why in (("none", "no .env.prod in the main checkout"), ("failed", ".env.prod not copied")):
                with self.subTest("copy " + got):
                    self.sh.reset_mock()
                    self.sh.prod_env_copy.return_value = got
                    self.owa_home(self.project(self.OWA, [self.owa_task()]),
                                  err=f"shop: onewitharts: 060-t: env copy failed on shopmac: {why}\n")
                    self.assertEqual(self.serve.SHOP_JOB_HOLD.pop(("shopmac", "060-t"))[1], "env copy")
                    self.assertNotIn("shopmac", self.serve.SHOP_RETRY_AT)  # the job is held, never the worker
            self.limit(limit=6)  # room for a build beside the reserved slot
            task = {"id": "061-t", "stage": "cloud", "shop": "77", "lane": "task", "started_by": "hand", "likely": ["src/t.py"]}
            for why, other, want in (("no task there", [], "remove"), ("a task runs there", [task], "none"),
                                     ("a task on another worker", [{**task, "worker": "mac2"}], "remove"),
                                     ("a finished task", [{**task, "stage": "done"}], "remove"),
                                     ("a build runs there", [{**task, "lane": "fast"}], "remove")):
                with self.subTest("a build, " + why):
                    self.sh.reset_mock()
                    self.project(self.OWA, [self.fast("050-b"), *other])
                    self.assertEqual(self.tick(self.OWA), self.owa_started("050-b"))
                    self.assertEqual(steps(), env[want])
            with self.subTest("a build, removal failed"):
                self.sh.reset_mock()
                self.sh.prod_env_remove.return_value = False
                self.owa_home(self.project(self.OWA, [self.fast("050-b")]), "050-b",
                              "shop: onewitharts: 050-b: env copy failed on shopmac: .env.prod not removed\n")
                self.serve.SHOP_JOB_HOLD.clear()
            with self.subTest("another project"):
                self.sh.reset_mock()
                self.project("mm", [self.fast("050-b")])
                self.assertEqual(self.tick()[0], True)
                self.assertEqual(steps(), env["none"])

    def test_task_dispatch_prompt(self):
        """Job 3167: the shop session reads a `Lane: task` header even when only the home board knows the lane, and the
        home simple verdict never pins `Lane: simple` on it."""
        cases = {"board lane only": ("Look up order 1200\nPoints: 1\n", "Look up order 1200\nLane: task\nPoints: 1\n"),
                 "one line": ("Look up order 1200", "Look up order 1200\nLane: task\n"),
                 "its own header": ("Look up order 1200\nLane: task\n", "Look up order 1200\nLane: task\n"),
                 "another lane": ("Look up order 1200\nLane: fast\n", "Look up order 1200\nLane: task\nLane: fast\n")}
        with self.room(SCRUM_FREE_RAM="5"), \
                mock.patch.object(self.board, "cmd_simple_fit", return_value={"fit": True, "why": "x"}):
            for why, (feature, want) in cases.items():
                with self.subTest(why):
                    self.sh.reset_mock()
                    root = self.project(self.OWA, [self.owa_task(feature=feature)])
                    self.assertEqual(self.tick(self.OWA), self.owa_started())
                    self.assertEqual(self.sh.start.call_args.args[2], "/trevskills-scrum cloud-job 060-t " + want)
                    self.assertEqual((root / "jobs" / "060-t" / "feature.md").read_text(), feature)
            with self.subTest("a build keeps its text"):
                self.sh.reset_mock()
                self.limit(limit=6)
                self.project(self.OWA, [self.fast("050-b", feature="Reword a label\nLane: fast\n")])
                self.assertEqual(self.tick(self.OWA), self.owa_started("050-b"))
                got = self.sh.start.call_args.args[2]
                self.assertTrue(got.startswith("/trevskills-scrum cloud-job 050-b Reword a label\nLane: fast\n"), got)

    def test_ended_shop_task_never_reruns(self):
        """Job 3167: however a shop task's session ends without a result, it waits for Trevor on this Mac: it may have
        run some steps, so it is never aborted, requeued, retried or started again."""
        limit, refusal = "Working\nYou've hit your limit\n", ("Working\nClaude Code can't use your Claude subscription, "
                                                              "usually because a payment is past due\n")
        endings = {"died": ("Working on it\n", "artifacts: no branch", None), "usage limit": (limit, "artifacts: no branch", None),
                   "subscription refusal": (refusal, "artifacts: no branch", None),
                   "it closed the job itself": ("obsolete: done already\n", "artifacts: no branch", None),
                   "no artifacts branch": ("Done\n", "artifacts: no branch", None),
                   "no result file": ("Done\n", "artifacts: home", None),
                   "malformed result file": ("Done\n", "artifacts: home", "{"),
                   "failed copy home": ("Done\n", "artifacts: FAILED disk full", '{"outcome": "done", "reason": ""}')}
        for why, (tail, line, result) in endings.items():
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                self.serve.SHOP_PROBE_LAST.clear()
                root = self.project(self.OWA, [{"id": "060-t", "stage": "cloud", "shop": "4242", "account": "owa", "worker": "shopmac",
                                                "lane": "task", "now_task": True, "started_by": "hand", "feature": "Fix it\nLane: task\n"}])

                def home(repo, root, job_id):
                    if result:
                        (root / "jobs" / job_id / "task-result.json").write_text(result)
                    return line
                self.sh.ended.side_effect = lambda *a, **kw: tail
                pull = {"number": 7, "title": "[scrum 060-t] x", "state": "closed", "merged_at": None, "closed_at": "2026-01-01T00:00:00Z",
                        "labels": [], "html_url": "https://github.com/o/r/pull/7", "user": {"login": "t"},
                        "head": {"ref": "scrum/060-t", "repo": {"full_name": "o/r"}}, "base": {"ref": "main", "repo": {"full_name": "o/r"}}}
                with mock.patch.object(self.board, "artifacts_home", side_effect=home), \
                        mock.patch.object(self.board, "gh_api", return_value=[pull]), self.room(SCRUM_FREE_RAM="5"):
                    # and it starts no cloud-home session
                    self.assertEqual(self.cloud(self.OWA), f"cloud-sync: 060-t: no task result ({line})\n")
                    job = self.job(root, "060-t")
                    self.assertEqual((job["stage"], job.get("runs_on"), job["reason"]), ("needs-human", "main",
                                     "The task ended on the shop Mac without a result. It may have run some steps: check "
                                     "what it did before running it again."))
                    self.assertFalse({"queued_launch", "play_queued", "shopRetry", "recommend"} & set(job))
                    self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue")
                    self.assertEqual(self.tick(self.OWA), (False, "", ""))
                self.sh.start.assert_not_called()
        self.assertTrue((self.owa / "limit_until").exists(), "the limit end still marks its account")
        with self.subTest("the sync could not move it"):
            self.serve.CLOUD_LAST.clear()
            self.serve.SHOP_PROBE_LAST.clear()
            root = self.project(self.OWA, [{"id": "060-t", "stage": "cloud", "shop": "4242", "lane": "task", "started_by": "hand"}])
            with mock.patch.object(self.board, "cmd_cloud_sync", return_value={"moved": [], "arrived": [], "error": None}), \
                    mock.patch.object(self.board, "gh_api", return_value=[]):
                self.assertEqual(self.cloud(self.OWA), "")
            self.assertEqual(self.job(root, "060-t")["stage"], "cloud")
            self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n")

    def test_parked_shop_task_resume_prompt(self):
        """Job 3167: a parked shop task restarts knowing the rule that makes it end with its result file; a build parked
        beside it keeps today's prompt."""
        s = self.serve
        s.SHOP_COOL_SYNCED.clear()
        self.addCleanup(s.SHOP_COOL_SYNCED.clear)
        s.SHOP_COOL_SYNCED["shopmac"] = False
        parked = {"stage": "cloud", "shop": "4242", "account": "owa", "worker": "shopmac", "reason": self.PARK}
        root = self.project(self.OWA, [{"id": "060-t", "lane": "task", "started_by": "hand", **parked},
                                       {"id": "061-t", "lane": "task", "limitResetAt": time.time() - 60, **parked},
                                       {"id": "050-b", "lane": "fast", **parked}])
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(self.base / "cooldown")):
            self.assertEqual(s.shop_resume_parked(self.OWA, self.projects[self.OWA], root), 3)
        prompts = {c.args[1]: c.args[2] for c in self.sh.start.call_args_list}
        self.assertEqual(prompts["050-b"], "/trevskills-scrum resume 050-b")
        self.assertEqual(prompts["060-t"], "/trevskills-scrum resume 060-t\n\nThis is a shop run of a task job: read "
                         "jobs/060-t/report.md first, when it exists (every step it lists is done), then follow the Task job "
                         "rule under Cloud job in lanes/cloud.md, which ends by writing jobs/060-t/task-result.json and "
                         "running the Artifacts block.")
        self.assertIn("follow the Task job rule under Cloud job in lanes/cloud.md, which ends by writing "
                      "jobs/061-t/task-result.json", prompts["061-t"], "a hard stop's restart")

    def test_offload_never_takes_a_shop_task(self):
        """Job 3167: the API runner and cloud claims never take a task job, though shop_excluded now lets one through."""
        with self.room(SCRUM_FREE_RAM="5"):
            root = self.project(self.OWA, [self.owa_task(likely=["src/t.py"], feature="Look up order 1200\nLane: task\n")])
            left = []
            with mock.patch.object(self.serve, "gate_heads", return_value=["vm_pressure"]):
                self.assertIsNone(self.serve.offload_held(self.OWA, root, self.board.read_board(root)["jobs"], left))
            self.assertEqual(left, ["060-t: task job"])
            (root / "backlog.md").write_text("# Backlog\n- [ ] Lane: task. look up order 1200 {p:5}\n")
            self.assertEqual(self.board.cmd_cloud_claim(root, 1), {"claimed": []})

    def test_each_worker_keeps_its_own_reserve(self):
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        self.running_builds(1)
        root = self.project("mm", [self.fast("050-b")])
        self.assertEqual(self.serve.shop_full(), ["shopmac"])
        self.assertEqual(self.tick(), self.started("050-b", "mac2"))
        root = self.project("mm", [{"id": "050-b", "stage": "cloud", "shop": "4242", "worker": "mac2", "lane": "fast",
                                    "likely": ["src/b.py"]}, self.fast("051-c")])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.serve.shop_full(), ["shopmac", "mac2"])
        self.assertEqual(self.serve.shop_full(quick=True), [])
        self.assertEqual(self.job(root, "051-c")["stage"], "spec")

    def test_running_quick_job_leaves_a_build_slot(self):
        """A quick job already running counts against the limit but not against the builds' share."""
        self.running_builds(1, urgent=True)
        self.project("mm", [self.fast("050-b")])
        self.assertEqual(self.tick(), self.started("050-b"))

    def test_quick_job_held_on_the_reserved_worker_leaves_builds_the_other(self):
        """A quick job a failed step holds off shopmac never stops a build that only mac2 has room for."""
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        self.running_builds(1)
        self.serve.SHOP_JOB_HOLD[("shopmac", "060-q")] = (time.time() + 600, "start")
        self.serve.SHOP_JOB_HOLD[("mac2", "060-q")] = (time.time() + 600, "start")
        self.project("mm", [self.fast("050-b"), self.fast("060-q", urgent=True)])
        self.assertEqual(self.tick(), self.started("050-b", "mac2"))

    def test_ceiling_one_has_no_reserve(self):
        self.workers("shopmac 1 owa,main\n")
        self.project("mm", [self.fast("050-b")])
        self.assertEqual(self.tick(), self.started("050-b"))

    def test_shop_room_file_omits_reserved_only_worker(self):
        self.workers("shopmac 8 owa,main\nmac2 8 owa,main\n")
        self.running_builds(1)
        self.serve.write_shop_room()
        self.assertEqual(self.room_file()["workers"], ["mac2"])

    def since(self, secs):
        """The play_queued stamp board.now() would have written `secs` ago."""
        return datetime.fromtimestamp(time.time() - secs, timezone.utc).isoformat(timespec="seconds")

    def test_quick_jobs_go_oldest_first_across_projects(self):
        self.running_builds(1)  # one free slot
        build = self.fast("040-b", play_queued=self.since(900))
        newer = self.fast("060-q", urgent=True, play_queued=self.since(60))
        older = self.fast("070-q", urgent=True, play_queued=self.since(600))
        root = self.project("mm", [build, newer, older])
        self.assertEqual(self.tick(), self.started("070-q"), "the older quick job, before an older build")
        self.assertEqual([self.job(root, j)["stage"] for j in ("040-b", "060-q")], ["spec", "spec"])
        with self.subTest("the same stamp: the lowest numeric id"):
            at = self.since(300)
            self.project("mm", [self.fast("1000-q", urgent=True, play_queued=at), self.fast("999-q", urgent=True, play_queued=at)])
            self.assertEqual(self.tick(), self.started("999-q"))
        with self.subTest("across projects: the oldest quick job's project has its pass first"):
            self.sh.reset_mock()
            self.project("mm", [self.fast("060-q", urgent=True, play_queued=self.since(60))])
            self.project("nn", [self.fast("080-b", play_queued=self.since(900))])
            self.project("oo", [self.fast("090-q", urgent=True, play_queued=self.since(600))])
            shops = [(n, self.projects[n], self.projects[n] / "scrum") for n in ("nn", "mm", "oo")]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertTrue(self.serve.shop_tick_bg(shops))
                self.join_shop_ticks()
            self.assertEqual([c.args[1] for c in self.sh.start.call_args_list], ["090-q"])

    def test_shop_sends_customer_work_first(self):
        """Job 3398: a held job a customer waits on goes before an older quick job, in one project's pass and across
        projects; it never takes the slot kept for a quick job. With limit 3 and 1 running a build has room."""
        self.assertIsNone(self.serve.shop_slot_refusal(3, 1, 0, False))
        quick = lambda: self.fast("060-q", urgent=True, play_queued=self.since(900))
        cust = lambda: self.fast("070-c", customer_waiting=True, play_queued=self.since(60))
        root = self.project("mm", [quick(), cust()])
        with mock.patch.object(self.board, "quick_job", side_effect=lambda r, j: j["id"] == "060-q"):
            self.assertEqual(self.tick(), self.started("070-c"))
            self.assertEqual(self.job(root, "060-q")["stage"], "spec")
            with self.subTest("across projects"):
                self.sh.reset_mock()
                self.project("mm", [quick()])
                self.project("nn", [cust()])
                shops = [(n, self.projects[n], self.projects[n] / "scrum") for n in ("mm", "nn")]
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertTrue(self.serve.shop_tick_bg(shops))
                    self.join_shop_ticks()
                self.assertEqual(self.sh.start.call_args_list[0].args[1], "070-c")
            with self.subTest("only the reserved slot is free: the quick job takes it"):
                self.running_builds(1)
                self.project("nn", [])
                root = self.project("mm", [quick(), cust()])
                self.assertEqual(self.tick(), self.started("060-q"))
                self.assertEqual(self.job(root, "070-c")["stage"], "spec")

    def test_main_tagged_quick_job_never_opens_the_reserved_slot(self):
        """A held quick job marked Runs on: main never makes shopmac's reserved slot the pick: the build goes to mac2."""
        self.workers("shopmac 2 owa,main\nmac2 2 owa,main\n")
        self.running_builds(1)
        root = self.project("mm", [self.fast("050-b"),
                                   self.fast("060-q", urgent=True, feature="Runs on: main\n\nFix the label typo\n")])
        self.assertEqual(self.tick(), self.started("050-b", "mac2"))
        self.assertEqual(self.job(root, "060-q")["stage"], "spec")

    def test_main_tagged_quick_job_never_orders_projects(self):
        """An older quick job marked Runs on: main never puts its project ahead of one whose quick job the shop takes."""
        self.project("mm", [self.fast("060-q", urgent=True, feature="Runs on: main\n\nFix the label typo\n",
                                      play_queued=self.since(900)), self.fast("050-b")])
        self.project("nn", [self.fast("070-q", urgent=True, play_queued=self.since(60))])
        shops = [(n, self.projects[n], self.projects[n] / "scrum") for n in ("mm", "nn")]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(self.serve.shop_tick_bg(shops))
            self.join_shop_ticks()
        self.assertEqual(self.sh.start.call_args_list[0].args[1], "070-q")

    def test_build_behind_a_main_only_quick_job_names_the_reserve(self):
        """The one free slot is reserved and its quick job turns out main-only: the build still held says why."""
        self.running_builds(1)
        root = self.project("mm", [self.fast("050-b"), self.fast("060-q", urgent=True)])
        with mock.patch.object(self.board, "tag_runs_on", return_value="main"):
            self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.serve.gate_entries(root, {"id": "050-b"}).get("shop_full:shopmac"),
                         "shop_full:shopmac (its free slot is reserved for a quick job)")

    def test_quick_job_respects_pause_and_worker_holds(self):
        self.running_builds(1)
        root = self.project("mm", [self.fast("060-q", urgent=True, paused=True)])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.job(root, "060-q")["stage"], "spec")
        root = self.project("mm", [self.fast("060-q", urgent=True)])
        holds = (("backoff", mock.patch.dict(self.serve.SHOP_RETRY_AT, {"shopmac": time.time() + 600})),
                 ("cooled down", mock.patch.object(self.board, "cooling_down", side_effect=lambda alias=None: alias == "shopmac")),
                 ("low disk", mock.patch.dict(self.serve.SHOP_STATS, {"value": [{"name": "shopmac", "free_disk_gb": 1}]})))
        for why, hold in holds:
            with self.subTest(why), hold:
                self.assertEqual(self.tick(), (False, "", ""))
                self.assertIn(why, self.serve.SHOP_WHY["shopmac"])
                self.assertEqual(self.job(root, "060-q")["stage"], "spec")
        self.assertEqual(self.tick(), self.started("060-q"))

    def test_full_worker_takes_no_quick_job(self):
        """Job 3106: the reserved slot is inside the limit, so a worker running its limit takes no quick job either."""
        self.running_builds(3)  # over the limit of 2: nothing is stopped, nothing more starts
        root = self.project("mm", [self.fast("060-q", urgent=True)])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.job(root, "060-q")["stage"], "spec")
        self.assertEqual((root / "jobs" / "060-q" / "queue-gates.txt").read_text(), "shop_full:shopmac\n")

    def add_now(self, root, text):
        """A dashboard or phone add with urgency Now on project mm, with this Mac out of RAM (setUp), joined to its pass."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code, reply = self.serve.Handler.route(None, "mm", root, "/backlog",
                                                   {"op": "add", "text": text, "urgency": "now", "cooldown_bypass": True})
            self.join_shop_ticks()
        return code, reply, out.getvalue()

    def test_urgent_add_sends_quick_job_on_full_of_builds_shop(self):
        self.running_builds(1)  # limit 2: every slot a build may take is filled
        root = self.project("mm", [self.fast("040-b")])
        for lane in ("standard", None):
            with self.subTest("an add that is not quick runs no pass", lane=lane):
                self.add_now(root, "Rebuild the whole label page" + (f"\nLane: {lane}" if lane else ""))
                self.assertEqual(self.calls(), [])
        code, reply, out = self.add_now(root, "Fix the label typo\nLane: fast")
        self.assertEqual(code, 202)
        self.assertIn("held", reply)
        self.assertEqual(out, f"shop: mm: {reply['id']}: started on shopmac (pid 4242, account owa)\n")
        self.assertEqual(self.job(root, reply["id"])["stage"], "cloud")
        self.assertEqual(self.job(root, "040-b")["stage"], "spec")

    def test_urgent_add_lets_an_older_quick_job_go_first(self):
        """The add's pass covers every project, so another project's older quick job takes the one free slot."""
        self.running_builds(1, name="bb")  # limit 2: one slot free, the quick one
        aa = self.project("aa", [self.fast("060-q", urgent=True, play_queued=self.since(600))])
        mm = self.project("mm", [])
        code, reply, out = self.add_now(mm, "Fix the label typo\nLane: fast")
        self.assertEqual(code, 202)
        self.assertEqual(out, "shop: aa: 060-q: started on shopmac (pid 4242, account owa)\n")
        self.assertEqual(self.job(aa, "060-q")["stage"], "cloud")
        self.assertEqual(self.job(mm, reply["id"])["stage"], "spec")

    def test_urgent_add_naming_a_main_only_term_stays_home(self):
        """The reply's Main Mac only note holds: the job is tagged main before any pass, so Jev is never asked and
        the shop never takes it."""
        root = self.project("mm", [])
        with mock.patch.object(self.board, "main_only_terms", return_value=["Messages"]), \
                mock.patch.object(self.board, "jev_main_only", return_value=False) as jev:
            code, reply, out = self.add_now(root, "Fix the error messages on the signup form\nLane: fast")
            self.assertEqual(self.tick()[0], False)
        self.assertEqual((code, out), (202, ""))
        self.assertEqual(reply["note"], "Main Mac only: it needs Messages, which the shop Mac cannot run. "
                                        "It starts when this Mac has room.")
        self.assertNotIn("the shop Mac takes it", reply["held"])
        self.assertEqual((self.job(root, reply["id"])["stage"], self.job(root, reply["id"])["runs_on"]), ("spec", "main"))
        jev.assert_not_called()

    def test_quick_job_skips_simple_hold_and_unknown_files(self):
        unknown = {"id": "010-u", "stage": "cloud", "shop": "11", "account": "main", "lane": "fast"}  # names no file
        self.project("aa", [unknown])
        root = self.project("mm", [self.queued("050-b", lane="fast")])
        self.assertEqual(self.tick(), (False, "", ""), "a build with unknown files waits on a running job")
        root = self.project("mm", [self.queued("060-q", lane="simple", urgent=True)])  # no gate held 900 s, no spec.md
        self.assertEqual(self.tick(), self.started("060-q"))
        with self.subTest("its files known, the running job's unknown"):
            root = self.project("mm", [self.queued("061-q", lane="fast", urgent=True, likely=["src/a.py"])])
            self.assertEqual(self.tick(), self.started("061-q"))
        with self.subTest("its files unknown, the running job's known"):
            self.project("aa", [{**unknown, "likely": ["src/a.py"]}])
            self.project("mm", [{"id": "010-h", "stage": "cloud", "likely": ["src/a.py"]},
                                self.queued("062-q", lane="fast", urgent=True)])
            self.assertEqual(self.tick(), self.started("062-q"))
        with self.subTest("a shared path still holds it"):
            self.project("aa", [])
            root = self.project("mm", [{"id": "010-h", "stage": "cloud", "likely": ["src/a.py"]},
                                       self.queued("063-q", lane="fast", urgent=True, likely=["src/a.py"])])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual((root / "jobs" / "063-q" / "queue-gates.txt").read_text(), "shop_busy_files:010-h\n")

    def test_machine_status_shop_limit(self):
        """Job 3098: each refresh's shop_limit_tick leaves its view, and each machine_status shop entry whose worker is
        in it carries "limit": {"limit", "ceiling", "running", "why", "since"} (the dashboard's jobs <running>/<limit>):
        shoplimit.current's limit and why under the workers.txt max, that worker's running shop jobs and when the limit
        last moved (None when unreadable). The 2 s poll itself reads no file and no board (one read of every board.json
        took 330 ms here). Before the first tick, and for an entry whose name left workers.txt, there is no "limit"."""
        s = self.serve
        self.workers("shopmac 8 owa,main\nmac2 2 main\nmac3 4 main\nmac4 1 main\n")  # mac4: no record; gone: not a worker
        self.stats_state()
        why = "raised to 3: 10 min with room (RAM 78% free, CPU 25%, swap 0%)"
        self.limit(limit=3, why=why, since=1000.0)
        self.limit("mac2", limit=4, why="raised to 4: 10 min with room (RAM 70% free, CPU 20%, swap 0%)", since=2000.0)
        self.limit("mac3", limit=1, why="lowered to 1: free RAM 15% (under 20%)", since="x")
        self.limit("gone", limit=2, why="started at 2")
        self.busy(2)
        bb = [{"id": "020-y", "stage": "cloud", "shop": "20", "account": "main", "worker": "mac2"},
              {"id": "021-y", "stage": "done", "shop": "21", "account": "main"}]
        self.project("bb", bb)
        entry = lambda name: {"name": name, "free_ram_pct": 40.0, "cpu_load_pct": 10.0, "cpu_cores": 4, "at": 1000.0}
        stats = [entry(n) for n in ("shopmac", "mac2", "mac3", "mac4", "gone")]

        def status():
            with mock.patch.object(s, "shop_stats", return_value=stats), \
                    mock.patch.object(s, "machine_history", return_value={}), \
                    mock.patch.object(s.board, "shop_jobs_by_worker", side_effect=AssertionError("read the boards")), \
                    mock.patch.object(s.shoplimit, "load", side_effect=AssertionError("read shop-limit.json")):
                return [(e["name"], e.get("limit"), "limit" in e) for e in s.machine_status()["shop"]]

        self.assertEqual(status(), [(n, None, False) for n in ("shopmac", "mac2", "mac3", "mac4", "gone")],
                         "before the first tick")
        t0 = time.time()
        down = {a: (255, "") for a in ("shopmac", "mac2", "mac3", "mac4")}  # unreachable: every limit holds
        with mock.patch.object(s.time, "time", return_value=t0):
            self.assertEqual(self.refresh(down), ("shop limit: mac2 4 -> 2: held at the ceiling 2 (workers.txt)\n"
                                                  "shop limit: mac3 1 -> 2: held at the floor 2 (quick job slot)\n"
                                                  "shop limit: mac4 - -> 1: started at 1\n", ""))
        self.assertEqual(status(), [
            ("shopmac", {"limit": 3, "ceiling": 8, "running": 2, "why": why, "since": 1000.0}, True),
            ("mac2", {"limit": 2, "ceiling": 2, "running": 1, "why": "held at the ceiling 2 (workers.txt)", "since": t0}, True),
            ("mac3", {"limit": 2, "ceiling": 4, "running": 0, "why": "held at the floor 2 (quick job slot)", "since": t0},
             True),
            ("mac4", {"limit": 1, "ceiling": 1, "running": 0, "why": "started at 1", "since": t0}, True),
            ("gone", None, False)])
        self.assertEqual(stats, [entry(n) for n in ("shopmac", "mac2", "mac3", "mac4", "gone")], "the cached list is never edited")
        with self.subTest("the next tick's running counts land"):
            self.project("bb", bb + [{"id": "022-y", "stage": "cloud", "shop": "22", "account": "main", "worker": "mac3"}])
            with mock.patch.object(s.time, "time", return_value=t0 + 30):
                self.assertEqual(self.refresh(down), ("", ""))
            self.assertEqual([(n, lim and lim["running"]) for n, lim, _ in status()],
                             [("shopmac", 2), ("mac2", 1), ("mac3", 1), ("mac4", 0), ("gone", None)])

    def test_second_worker_when_first_full(self):
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "044-b"}))
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main"},  # no worker: shopmac
                            {"id": "011-x", "stage": "cloud", "shop": "12", "account": "owa", "worker": "shopmac"},
                            {"id": "012-x", "stage": "done", "shop": "13", "worker": "newmac"},
                            {"id": "013-x", "stage": "aborted", "shop": "14", "worker": "newmac"},
                            {"id": "014-x", "stage": "waiting", "shop": "15", "worker": "newmac"}])
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 043-a: started on newmac (pid 4242, account main)\n", ""))
        self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone", "env_copy", "profile_copy", "start"])
        self.assertEqual(self.aliases(), ["newmac"] * 7, "shopmac is full: never probed")
        job = self.job(root, "043-a")
        self.assertEqual((job["stage"], job["shop"], job["account"], job["worker"]),
                         ("cloud", "4242", "main", "newmac"))
        self.sh.reset_mock()
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [], "both workers full")
        self.assertEqual(self.job(root, "044-b")["stage"], "waiting")

    def test_full_workers_stamp_shop_full_gate(self):
        """Job 1558: when no worker is free, each pool job shop_tick passes over gets `shop_full:<alias>` for every
        worker at its max, in queue-gates.txt and through board.note_current_gate in current-gates.json, so its held
        seconds grow tick on tick for timing.md's Queue gate; a job outside the pool, a worker with a free slot that is
        backed off or down, and a dispatch get none."""
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "045-p", "paused": True}) + [self.queued("050-q")])
        busy = [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main"},  # no worker field: shopmac
                {"id": "011-x", "stage": "cloud", "shop": "12", "account": "owa", "worker": "shopmac"}]
        self.project("aa", busy + [{"id": "012-x", "stage": "cloud", "shop": "13", "account": "main", "worker": "newmac"}])
        path = lambda j: root / "jobs" / j / "queue-gates.txt"
        gates = lambda j: path(j).read_text() if path(j).exists() else None
        current = lambda j: json.loads((root / "jobs" / j / "current-gates.json").read_text())
        (root / "jobs" / "043-a" / "current-gates.json").write_text(json.dumps(
            {"shop_full:shopmac": {"at": time.time() - 120, "text": "shop_full:shopmac", "held": 60}}))
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [], "both workers full: none is probed")
        for job_id in ("043-a", "050-q"):
            self.assertEqual(gates(job_id), "shop_full:shopmac\nshop_full:newmac\n", job_id)
        self.assertEqual(sorted(current("050-q")), ["shop_full:newmac", "shop_full:shopmac"])
        self.assertGreaterEqual(current("043-a")["shop_full:shopmac"]["held"], 180)  # 60 s held plus 120 s since its last hit
        self.assertIsNone(gates("045-p"), "paused: never in the pool")
        self.assertEqual((self.job(root, "043-a")["stage"], self.job(root, "050-q")["stage"]), ("waiting", "spec"))
        with self.subTest("a job tagged Runs on main never goes to the shop: no shop_full gate"):
            root = self.project("mm", self.runall({"id": "043-a", "runs_on": "main"}, {"id": "044-b"}))
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual((gates("043-a"), gates("044-b")), (None, "shop_full:shopmac\nshop_full:newmac\n"))
        with self.subTest("newmac has a free slot but is backed off: only full shopmac is named"):
            root = self.project("mm", self.runall({"id": "043-a"}))
            self.project("aa", busy)
            self.serve.SHOP_RETRY_AT["newmac"] = time.time() + 600
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(gates("043-a"), "shop_full:shopmac\n")
        with self.subTest("the one worker is down with a free slot: no gate"):
            self.clear_holds()
            self.workers("shopmac 2 owa,main\n")
            self.sh.ready.return_value = dict(READY, ready=False)
            root = self.project("mm", self.runall({"id": "043-a"}))
            self.project("aa", [])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(gates("043-a"), "shop_unready:shopmac\n")  # job 1568: no full worker, so the unready one is named
        with self.subTest("a worker with a free slot takes the job: no gate"):
            self.sh.ready.return_value = READY
            root = self.project("mm", self.runall({"id": "043-a"}))
            self.assertIs(self.tick()[0], True)
            self.assertIsNone(gates("043-a"))

    def test_unready_workers_stamp_shop_unready_gate(self):
        """Job 1568: no worker free and none at its max (down, backed off): each pool job shop_tick passes over gets
        `shop_unready:<alias>` for every worker, in queue-gates.txt and current-gates.json; a job tagged Runs on main and
        a paused job get none."""
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        self.sh.ready.side_effect = lambda alias: dict(READY, ready=False)
        self.serve.SHOP_RETRY_AT["newmac"] = time.time() + 600
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "044-m", "runs_on": "main"},
                                              {"id": "045-p", "paused": True}) + [self.queued("050-q")])
        path = lambda j: root / "jobs" / j / "queue-gates.txt"
        gates = lambda j: path(j).read_text() if path(j).exists() else None
        self.assertEqual(self.tick(), (False, "", ""))
        for job_id in ("043-a", "050-q"):
            self.assertEqual(gates(job_id), "shop_unready:shopmac\nshop_unready:newmac\n", job_id)
        self.assertEqual(sorted(json.loads((root / "jobs" / "050-q" / "current-gates.json").read_text())),
                         ["shop_unready:newmac", "shop_unready:shopmac"])
        self.assertEqual((gates("044-m"), gates("045-p")), (None, None))
        self.assertEqual((self.job(root, "043-a")["stage"], self.job(root, "050-q")["stage"]), ("waiting", "spec"))

    def test_unready_gate_reason_names_the_failed_check(self):
        """Job 1611: shop_worker records each worker's first failed check and shop_tick's shop_unready gate carries it
        as current-gates.json's text, the gate token unchanged."""
        self.workers("shopmac 2 owa,main\nbackmac 1 main\ncoolmac 1 main\nnoacct 1 main\n")
        self.serve.SHOP_RETRY_AT["backmac"] = time.time() + 600
        self.sh.ready.side_effect = lambda alias: dict(READY, ready=False) if alias == "shopmac" else dict(
            READY, accounts={"main": False})
        root = self.project("mm", self.runall({"id": "043-a"}))
        with mock.patch.object(self.serve.board, "cooling_down", side_effect=lambda a: a == "coolmac"):
            self.assertEqual(self.tick(), (False, "", ""))
        cur = json.loads((root / "jobs" / "043-a" / "current-gates.json").read_text())
        text = lambda a: cur[f"shop_unready:{a}"]["text"]
        self.assertEqual(text("shopmac"), "shop_unready:shopmac (no account answering)")
        self.assertTrue(text("backmac").startswith("shop_unready:backmac (backoff "), text("backmac"))
        self.assertEqual(text("coolmac"), "shop_unready:coolmac (cooled down)")
        self.assertEqual((root / "jobs" / "043-a" / "queue-gates.txt").read_text().split(),
                         [f"shop_unready:{a}" for a in ("shopmac", "backmac", "coolmac", "noacct")])
        self.assertEqual(self.serve.SHOP_WHY["noacct"], "no ready account")
        with self.subTest("ready worker with no ready account"):
            self.sh.ready.side_effect = lambda alias: dict(READY, accounts={"main": False})
            self.assertEqual(list(self.serve.shop_worker()), [])
            self.assertEqual(self.serve.SHOP_WHY["shopmac"], "no ready account")

    def test_unready_reason_is_first_failed_part(self):
        """Job 1618: SHOP_WHY names the first failed part of shop.ready."""
        self.workers("shopmac 1 main\n")
        cases = [({"up": False, "gh": False}, "down"), ({"gh": False}, "gh not logged in"),
                 ({"node": False}, "node missing"), ({"claude": False}, "claude missing"),
                 ({"accounts": {"main": False}}, "no account answering")]
        for over, want in cases:
            with self.subTest(want):
                self.sh.ready.side_effect = lambda alias, o=over: dict(READY, ready=False, **o)
                self.assertEqual(list(self.serve.shop_worker()), [])
                self.assertEqual(self.serve.SHOP_WHY["shopmac"], want)

    def test_unready_over_an_hour_texts_once_until_ready(self):
        """Job 1618: one text naming worker and part after an hour not ready; again only after a ready in between."""
        s, sent = self.serve, []
        self.state_file().unlink(missing_ok=True)
        send = lambda argv: sent.append(argv[-1])
        with mock.patch.object(s, "alert_missing", return_value=None), \
                mock.patch.object(s, "alert_argv", side_effect=lambda t: ["x", t]):
            self.assertIsNone(s.shop_unready_tick("shopmac", "node missing", 1000.0, send, False))
            self.assertIsNone(s.shop_unready_tick("shopmac", "node missing", 4600.0, send, False))
            text = s.shop_unready_tick("shopmac", "node missing", 4601.0, send, False)
            self.assertEqual(sent, [text])
            self.assertIn("shopmac", text)
            self.assertIn("node missing", text)
            self.assertIsNone(s.shop_unready_tick("shopmac", "node missing", 9000.0, send, False))
            self.assertIsNone(s.shop_unready_tick("shopmac", None, 9100.0, send, False))
            self.assertIsNone(s.shop_unready_tick("shopmac", "down", 9200.0, send, False))
            self.assertIsNotNone(s.shop_unready_tick("shopmac", "down", 12801.0, send, False))
            self.assertEqual(len(sent), 2)

    def state_file(self):
        return self.board.pulse_path().with_name("shop-unready.json")

    def tick_unready(self, part, now, sent, ok=True, bg=False):
        def send(argv):
            sent.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0 if ok else 1, "", "")
        with mock.patch.object(self.serve, "alert_missing", return_value=None), \
                mock.patch.object(self.serve, "alert_argv", side_effect=lambda t: ["x", t]):
            return self.serve.shop_unready_tick("shopmac", part, now, send, bg)

    def test_unready_restart_mid_outage_keeps_first_seen_and_last_text(self):
        """Job 1629: the file, not memory, holds since and sent, so a restart neither restarts the hour nor re-texts."""
        f, sent = self.state_file(), []
        f.write_text(json.dumps({"shopmac": {"since": 1000, "part": "down"}}))
        self.assertIsNotNone(self.tick_unready("down", 4601.0, sent))
        self.assertEqual(len(sent), 1)
        self.assertEqual(json.loads(f.read_text())["shopmac"]["sent"], 4601.0)
        f.write_text(json.dumps({"shopmac": {"since": 1000, "part": "down", "sent": 4000}}))
        self.assertIsNone(self.tick_unready("down", 5000.0, sent))
        self.assertEqual(len(sent), 1)

    def test_unready_busy_send_thread_not_marked_sent(self):
        """Job 1629: alert_dispatch sends nothing while a STUCK_SEND thread lives; sent stays unwritten, next tick texts."""
        s, f, sent = self.serve, self.state_file(), []
        f.write_text(json.dumps({"shopmac": {"since": 1000, "part": "down"}}))
        busy = mock.Mock()
        busy.is_alive.return_value = True
        with mock.patch.object(s, "STUCK_SEND", busy):
            self.assertIsNone(self.tick_unready("down", 5000.0, sent, bg=True))
        self.assertEqual(sent, [])
        self.assertNotIn("sent", json.loads(f.read_text())["shopmac"])
        self.assertIsNotNone(self.tick_unready("down", 5060.0, sent))
        self.assertEqual(len(sent), 1)

    def test_unready_marks_sent_only_after_text_goes_out(self):
        """Job 1629: a non-zero exit leaves sent unwritten (retry); an exit 0 writes sent for that worker only."""
        f, sent = self.state_file(), []
        f.write_text(json.dumps({"shopmac": {"since": 1000, "part": "down"}, "other": {"since": 1, "part": "down"}}))
        self.tick_unready("down", 5000.0, sent, ok=False)
        self.assertNotIn("sent", json.loads(f.read_text())["shopmac"])
        self.assertNotIn("parts", json.loads(f.read_text())["shopmac"])
        self.tick_unready("down", 5060.0, sent)
        self.assertEqual(len(sent), 2)
        cur = json.loads(f.read_text())
        self.assertEqual(cur["shopmac"]["sent"], 5060.0)
        self.assertEqual(cur["shopmac"]["parts"], {"down": 5060.0})
        self.assertNotIn("sent", cur["other"])

    def test_unready_flap_within_repeat_window_texts_once(self):
        """Job 1629: ready keeps sent; a new outage inside STUCK_ALERT_REPEAT_S stays quiet, after SHOP_UNREADY_REPEAT_S it texts, a new part texts."""
        f, sent = self.state_file(), []
        f.unlink(missing_ok=True)
        self.tick_unready("down", 0.0, sent)
        self.assertIsNotNone(self.tick_unready("down", 3601.0, sent))
        self.tick_unready(None, 3700.0, sent)
        self.assertEqual(json.loads(f.read_text())["shopmac"], {"part": "down", "sent": 3601.0, "parts": {"down": 3601.0}})
        self.tick_unready("down", 3800.0, sent)
        self.assertIsNone(self.tick_unready("down", 7500.0, sent))
        self.assertEqual(len(sent), 1)
        self.tick_unready(None, 7600.0, sent)
        self.tick_unready("down", 14000.0, sent)
        self.assertIsNone(self.tick_unready("down", 17601.0, sent))
        self.assertIsNotNone(self.tick_unready("down", 90002.0, sent))
        self.assertEqual(len(sent), 2)
        self.tick_unready(None, 90100.0, sent)
        self.tick_unready("gh not logged in", 90200.0, sent)
        self.assertIsNotNone(self.tick_unready("gh not logged in", 93801.0, sent))
        self.assertEqual(len(sent), 3)

    def test_unready_flap_between_two_parts_texts_each_once(self):
        """Job 1700: a, b, a inside the repeat window texts twice; a texts again 24 h after its own text."""
        f, sent = self.state_file(), []
        f.unlink(missing_ok=True)
        a, b = "no account answering", "down"
        self.tick_unready(a, 0.0, sent)
        self.assertIsNotNone(self.tick_unready(a, 3601.0, sent))
        self.assertIsNotNone(self.tick_unready(b, 3700.0, sent))
        self.assertIsNone(self.tick_unready(a, 3800.0, sent))
        self.assertEqual(len(sent), 2)
        self.assertEqual(json.loads(f.read_text())["shopmac"]["parts"], {a: 3601.0, b: 3700.0})
        self.assertIsNone(self.tick_unready(a, 3601.0 + 24 * 3600 - 1, sent))
        self.assertIsNotNone(self.tick_unready(a, 3601.0 + 24 * 3600, sent))
        self.assertEqual(len(sent), 3)
        self.tick_unready(None, 3700.0 + 24 * 3600, sent)  # b is now a day old and goes, a stays
        self.assertEqual(json.loads(f.read_text())["shopmac"]["parts"], {a: 3601.0 + 24 * 3600})

    def test_unready_legacy_file_without_parts_keeps_sent_for_its_part(self):
        """Job 1700: an old file with only part/sent loads; sent silences its part, also after a flap away and back."""
        f, sent = self.state_file(), []
        f.write_text(json.dumps({"shopmac": {"since": 1000, "part": "down", "sent": 4000}}))
        self.assertIsNone(self.tick_unready("down", 5000.0, sent))
        self.assertIsNotNone(self.tick_unready("gh not logged in", 5100.0, sent))
        self.assertIsNone(self.tick_unready("down", 5200.0, sent))
        self.assertEqual(len(sent), 1)

    def test_unready_corrupt_parts_read_as_empty(self):
        f, sent = self.state_file(), []
        for parts in ("x", ["a"], {"down": "y"}):
            f.write_text(json.dumps({"shopmac": {"since": 1000, "part": "down", "parts": parts}}))
            self.assertIsNotNone(self.tick_unready("down", 5000.0, sent))

    def test_unready_repeat_is_once_a_day(self):
        """Job 1694: still down 3 h after the last text sends nothing, 24 h after sends once, a new part texts at once."""
        sent = []
        self.state_file().unlink(missing_ok=True)
        self.tick_unready("down", 0.0, sent)
        self.assertIsNotNone(self.tick_unready("down", 3601.0, sent))
        self.assertIsNone(self.tick_unready("down", 3601.0 + 3 * 3600, sent))
        self.assertIsNone(self.tick_unready("down", 3601.0 + 24 * 3600 - 1, sent))
        self.assertIsNotNone(self.tick_unready("down", 3601.0 + 24 * 3600, sent))
        self.assertEqual(len(sent), 2)
        self.assertIsNotNone(self.tick_unready("gh not logged in", 3601.0 + 24 * 3600 + 60, sent))
        self.assertEqual(len(sent), 3)

    def test_unready_state_file_corrupt_is_empty(self):
        """Job 1629: unreadable JSON, a non-dict, a non-dict entry and a non-number time read as empty, never raise."""
        f, sent = self.state_file(), []
        for body in ("{nope", "[1]", '{"shopmac": 5}', '{"shopmac": {"since": "x", "sent": "y", "part": "down"}}'):
            with self.subTest(body):
                f.write_text(body)
                self.assertIsNone(self.tick_unready("down", 5000.0, sent))
                self.assertEqual(sent, [])
                self.assertEqual(json.loads(f.read_text())["shopmac"], {"part": "down", "since": 5000.0})
        f.unlink()
        self.assertIsNone(self.tick_unready(None, 1.0, sent))

    def test_dispatch_stamps_shop_behind_gate(self):
        """Job 1568: when a worker takes one pool job, every other pool job shop_tick passed over gets
        `shop_behind:<sent id>`; the sent job, a job tagged Runs on main and a failed dispatch get none."""
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "044-b"}, {"id": "046-m", "runs_on": "main"})
                            + [self.queued("050-q")])
        path = lambda j: root / "jobs" / j / "queue-gates.txt"
        gates = lambda j: path(j).read_text() if path(j).exists() else None
        self.sh.clone.return_value = (False, "boom")
        self.assertIs(self.tick()[0], False)
        self.assertEqual([gates(j) for j in ("043-a", "044-b", "046-m", "050-q")], [None] * 4, "nothing was sent")
        self.clear_holds()
        self.sh.clone.return_value = (True, "")
        self.assertIs(self.tick()[0], True)
        self.assertEqual(self.job(root, "043-a")["shop"], "4242")
        self.assertEqual([gates(j) for j in ("043-a", "044-b", "046-m", "050-q")],
                         [None, "shop_behind:043-a\n", None, "shop_behind:043-a\n"])
        self.assertIn("shop_behind:043-a", json.loads((root / "jobs" / "044-b" / "current-gates.json").read_text()))

    def test_unready_worker_skipped_for_next(self):
        self.workers("shopmac 2 owa,main\nnewmac 2 owa,main\nthird 2 owa,main\n")
        self.sh.ready.side_effect = lambda alias: READY if alias == "newmac" else dict(READY, ready=False)
        root = self.project("mm", self.runall({"id": "043-a"}))
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 043-a: started on newmac (pid 4242, account owa)\n", ""))
        self.assertEqual(self.sh.ready.call_args_list, [mock.call(alias="shopmac"), mock.call(alias="newmac")],
                         "third is not probed")
        self.assertEqual(self.aliases(skip=("ready",)), ["newmac"] * 6)
        self.assertEqual(self.job(root, "043-a")["worker"], "newmac")

    def test_tunnel_project_goes_only_to_a_worker_with_a_fresh_tunnel(self):
        """Job 2278: a `- Shop database: tunnel <port>` project goes to the first ready worker whose own
        shop-tunnel-<port>-<alias>.json is fresh; one passed over says `no shop tunnel <port>` in its shop_unready gate."""
        self.workers("shopmac 2 owa,main\nmini2 2 owa,main\n")
        marker = lambda alias: (self.base / f"shop-tunnel-5434-{alias}.json").write_text(json.dumps({"at": time.time()}))
        profile = "# Project\n- Test: x\n- Notes: docker compose for Postgres\n- Shop database: tunnel 5434\n"
        root = self.project("mm", self.runall({"id": "043-a"}), profile=profile)
        marker("mini2")
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 043-a: started on mini2 (pid 4242, account owa)\n", ""))
        self.assertEqual(self.job(root, "043-a")["worker"], "mini2")
        self.assertNotIn("shopmac", self.aliases(skip=("ready",)), "nothing is sent to shopmac")
        with self.subTest("no ready worker has its own fresh marker: nothing sent, the gate says why"):
            self.sh.reset_mock()
            root = self.project("mm", self.runall({"id": "043-a"}), profile=profile)
            self.serve.SHOP_RETRY_AT["mini2"] = time.time() + 600  # mini2, the one with a tunnel, is backed off
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
            self.assertEqual(self.calls(), ["ready"])
            cur = json.loads((root / "jobs" / "043-a" / "current-gates.json").read_text())
            self.assertIn("no shop tunnel 5434", cur["shop_unready:shopmac"]["text"])
        for line in ("- Shop database: ready\n", ""):
            with self.subTest(line or "no Shop database line"):
                self.sh.reset_mock()
                self.serve.SHOP_RETRY_AT.clear()
                root = self.project("mm", self.runall({"id": "043-a"}), profile="# Project\n- Test: x\n" + line)
                self.assertIs(self.tick()[0], True)
                self.assertEqual(self.job(root, "043-a")["worker"], "shopmac", "the first shop_worker() worker, as before")

    def test_tunnel_marker_missing_notes_shop_full_gate(self):
        """Job 2924: a tunnel project with no fresh marker is refused by shop_project_excluded, yet its held job still
        gets `shop_full:<alias>` for each full worker (else `shop_no_tunnel:<port>`) and nothing is sent."""
        self.workers("shopmac 1 owa,main\n")
        profile = "# Project\n- Test: x\n- Notes: docker compose for Postgres\n- Shop database: tunnel 5434\n"
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "044-b", "runs_on": "main"}), profile=profile)
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main", "worker": "shopmac"}])
        gates = lambda j: (root / "jobs" / j / "queue-gates.txt").read_text() if (root / "jobs" / j / "queue-gates.txt").exists() else None
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [])
        self.assertEqual(gates("043-a"), "shop_full:shopmac\n")
        self.assertIsNone(gates("044-b"), "Runs on main: no shop wait")
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        with self.subTest("no full worker: shop_no_tunnel:<port>"):
            self.project("aa", [])
            root = self.project("mm", self.runall({"id": "043-a"}), profile=profile)
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(gates("043-a"), "shop_no_tunnel:5434\n")
            self.assertEqual(self.calls(), [])

    def test_live_board_ops_job_stays_home(self):
        """Job 3121, job 3276: every held ops job (naming the live board or not) is out of shop_held_pool, never sent, and
        fits() refuses a backlog item starting `Kind: ops`, so cmd_next(shop=) skips it."""
        terms = mock.patch.object(self.board, "main_only_terms", return_value=[])  # the real notes list `Kind: ops-data` as main-only
        terms.start()
        self.addCleanup(terms.stop)
        root = self.project("mm", self.runall(
            {"id": "043-a", "feature": "Kind: ops-data\nClear the needs-human list\n"},
            {"id": "044-b", "feature": "Kind: ops-data\nEdit board.json by hand\n"},
            {"id": "045-c", "feature": "Kind: ops-content\nAudit the jobs/ folder\n"},
            {"id": "046-d", "feature": "Kind: ops-data\nTidy the vendor sheet\n", "likely": ["src/a.py"]},
            {"id": "047-e", "feature": "Fix the board layout\n"}))
        (root / "jobs" / "046-d" / "spec.md").write_text("# Spec\nRead jobs/ for the counts.\n")
        self.assertEqual([j["id"] for j in self.serve.shop_held_pool("mm", root, self.board.read_board(root)["jobs"])], ["047-e"])
        self.assertEqual(self.tick(), self.started("047-e"))
        self.assertEqual({i: self.job(root, i)["stage"] for i in ("043-a", "044-b", "045-c", "046-d")}, {i: "waiting" for i in ("043-a", "044-b", "045-c", "046-d")})
        root = self.project("mm", [], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] Kind: ops-data Clear the needs-human list\n")
        seen = []
        with mock.patch.object(self.board, "cmd_next", side_effect=lambda r, shop=None, **kw: seen.append(shop) or {"id": None}):
            self.assertEqual(self.tick(), (False, "", ""))
        fits = seen[0]
        self.assertFalse(fits({"text": "Kind: ops-data Clear the needs-human list"}))
        for text in ("Kind: ops-data Tidy the vendor sheet", "Kind: ops. Tidy the vendor sheet",
                     "Kind: ops-content Write copy", "Critical: Kind: ops Tidy the sheet"):
            self.assertFalse(fits({"text": text}), text)
        self.assertTrue(fits({"text": "Kind: ops-movie Cut the reel"}))
        self.assertTrue(fits({"text": "Kind: ops-data Tidy the vendor sheet. Runs on: shop."}))
        self.assertTrue(fits({"text": "Fix the board layout"}))

    def test_ops_job_not_naming_board_still_goes_to_shop(self):
        """Job 3121, job 3276: an ops job naming none of the live-board words now stays home too; a code job naming `board` is still sent."""
        terms = mock.patch.object(self.board, "main_only_terms", return_value=[])  # the real notes list `Kind: ops-data` as main-only
        terms.start()
        self.addCleanup(terms.stop)
        root = self.project("mm", self.runall({"id": "043-a", "feature": "Kind: ops-data\nTidy the vendor sheet\n"}))
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        self.project("mm", self.runall({"id": "044-b", "feature": "Fix the board layout\n"}))
        self.assertEqual(self.tick(), self.started("044-b"))

    def test_stale_tunnel_gate_names_reason(self):
        """Job 3121: a stale tunnel marker sends nothing; each held job's gate text names each worker's reason."""
        self.workers("shopmac 2 owa,main\nmini2 2 owa,main\nmini3 2 owa,main\n")
        profile = "# Project\n- Test: x\n- Notes: docker compose for Postgres\n- Shop database: tunnel 5434\n"
        root = self.project("mm", self.runall({"id": "043-a"}), profile=profile)
        (self.base / "shop-tunnel-5434-shopmac.err").write_text("first\nssh: connect refused\n\n")
        (self.base / "shop-tunnel-5434-mini2.err").write_text("")
        with mock.patch.object(self.serve, "shop_tunnel_aliases", return_value=["shopmac", "mini2"]):
            self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [])
        cur = json.loads((root / "jobs" / "043-a" / "current-gates.json").read_text())
        self.assertEqual(cur["shop_no_tunnel:5434"]["text"], "shop_no_tunnel:5434 (shopmac: ssh: connect refused; "
                         "mini2: worker down; mini3: not wanted)")
        self.assertEqual((root / "jobs" / "043-a" / "queue-gates.txt").read_text(), "shop_no_tunnel:5434\n")

    def slow_tick(self, root_jobs, secs, **patches):
        """shop_tick over a pool, with shop_worker stubbed to cost `secs` of a fake clock; (result, Watchdog log calls)."""
        self.project("mm", root_jobs)
        clock = [1000.0]

        def slow_worker(quick=False):
            clock[0] += secs
            return iter([])
        with mock.patch.object(self.serve.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(self.serve, "shop_worker", side_effect=slow_worker), \
                mock.patch.object(self.board, "log_process") as log:
            got = self.tick()
        return got, log.call_args_list

    def test_slow_shop_worker_named_in_slow_step_log(self):
        got, logged = self.slow_tick(self.runall({"id": "043-a"}), 40)
        self.assertEqual(got[0], False)
        self.assertEqual(logged, [mock.call("Watchdog", "slow step", step="shop_tick", call="shop_worker", project="mm",
                                            secs=40, n=1, total=40)])
        self.assertNotIn("shop_tick", self.serve.TIMED_STEPS)

    def test_fast_pass_logs_no_slow_step(self):
        got, logged = self.slow_tick(self.runall({"id": "043-a"}), 1)
        self.assertEqual(logged, [])
        with self.subTest("early returns end through log_slowest too"):
            with mock.patch.object(self.serve, "log_slowest") as ls:
                self.project("mm", [])
                self.tick()
                self.project("mm", self.runall({"id": "043-a"}), profile="# Project\n- Test: x\n- Git: none\n")
                self.tick()
            self.assertEqual(ls.call_count, 2)

    def test_failed_step_still_logs_slowest_call(self):
        """Job 3121: an exception in a step still logs the slowest call; a failed dispatch step has its seconds in calls."""
        self.project("mm", self.runall({"id": "043-a"}))
        clock = [1000.0]

        def slow_md_sync(alias=None):
            clock[0] += 40
            return False
        self.sh.md_sync.side_effect = slow_md_sync
        with mock.patch.object(self.serve.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(self.board, "log_process") as log:
            self.assertEqual(self.tick()[0], False)
        self.assertEqual(log.call_args_list, [mock.call("Watchdog", "slow step", step="shop_tick", call="md_sync",
                                                        project="mm", secs=40, n=1, total=40)])
        self.sh.md_sync.side_effect = None
        clock[0] = 1000.0
        self.serve.SHOP_RETRY_AT.clear()
        self.serve.SHOP_JOB_HOLD.clear()
        self.project("mm", self.runall({"id": "043-a"}))

        def boom(quick=False):
            clock[0] += 40
            raise RuntimeError("boom")
        with mock.patch.object(self.serve.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(self.serve, "shop_worker", side_effect=boom), \
                mock.patch.object(self.board, "log_process") as log:
            with self.assertRaises(RuntimeError):
                self.tick()
        self.assertEqual(log.call_args_list, [mock.call("Watchdog", "slow step", step="shop_tick", call="shop_worker",
                                                        project="mm", secs=40, n=1, total=40)])

    def test_tunnel_aliases_cover_every_worker_while_the_project_has_held_work(self):
        """Job 2941: a held job and a full shopmac keep shopmac (and every shop.workers() alias) in shop_tunnel_aliases, so
        the marker stays fresh before room appears; with no held work the list is today's (held shop jobs, then room)."""
        self.workers("shopmac 1 owa,main\nmini2 2 owa,main\n")
        profile = "# Project\n- Test: x\n- Notes: docker compose for Postgres\n- Shop database: tunnel 5434\n"
        root = self.project("mm", self.runall({"id": "043-a"}), profile=profile)
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main", "worker": "shopmac"}])
        with mock.patch.object(self.serve.board, "shop_room_workers", return_value=["mini2"]):
            self.assertEqual(self.serve.shop_tunnel_aliases(root, "mm"), ["mini2", "shopmac"])
            self.assertEqual(self.serve.shop_tunnel_aliases(root), ["mini2"], "no project name: today's list")
            root = self.project("mm", [], profile=profile)
            self.assertEqual(self.serve.shop_tunnel_aliases(root, "mm"), ["mini2"], "no held work: today's list")

    def test_shop_tick_docstring_names_tunnel_branch(self):
        """Job 2936: shop_tick's docstring names the tunnel-marker branch and both gates it gives the held jobs."""
        doc = self.serve.shop_tick.__doc__
        self.assertIn("shop_no_tunnel", doc)
        self.assertIn("shop_full", doc)
        self.assertIn("stale or missing", doc)

    def test_shop_pool_filter_shared(self):
        """Job 2936: the tunnel-marker branch and the main pool both call shop_held_pool; neither repeats the filter."""
        import inspect
        src = inspect.getsource(self.serve.shop_pass)
        self.assertEqual(src.count("shop_held_pool("), 2)
        self.assertNotIn("board.shop_excluded(", src)

    def test_shop_held_pool_skips_paused_setup_excluded(self):
        """Job 2936: shop_held_pool keeps a waiting child and drops a paused, a setup-pending and a simple job."""
        root = self.project("mm", self.runall(
            {"id": "043-a"}, {"id": "044-b", "paused": True}, {"id": "045-c", "setup": "pending"},
            {"id": "046-d", "feature": "Lane: simple\nFix the widget\n"}))
        jobs = self.board.read_board(root)["jobs"]
        got = [j["id"] for j in self.serve.shop_held_pool("mm", root, jobs)]
        self.assertEqual(got, ["043-a"])

    def test_shop_has_held_stops_at_first_held_job(self):
        """Job 3369: shop_has_held skips paused, setup-pending and shop-excluded jobs ahead of a held one, stops at the
        first held job (shop_excluded is not asked about the second), and is False with none."""
        root = self.project("mm", self.runall(
            {"id": "044-b", "paused": True}, {"id": "045-c", "setup": "pending"},
            {"id": "046-d", "feature": "Lane: simple\nFix the widget\n"}, {"id": "047-e"}, {"id": "048-f"}))
        jobs = self.board.read_board(root)["jobs"]
        asked = []
        real = self.board.shop_excluded
        with mock.patch.object(self.board, "shop_excluded", side_effect=lambda r, j, js: asked.append(j["id"]) or real(r, j, js)):
            self.assertTrue(self.serve.shop_has_held("mm", root, jobs))
        self.assertEqual(asked, ["046-d", "047-e"])
        root = self.project("mm", self.runall({"id": "044-b", "paused": True}))
        self.assertFalse(self.serve.shop_has_held("mm", root, self.board.read_board(root)["jobs"]))

    def test_worker_account_list_limits_pick(self):
        (self.owa / "limit_until").write_text(f"{int(time.time()) + 3600}\n")  # pick_account names only main
        self.workers("solo 1 owa\nnewmac 2 main,owa\n")
        root = self.project("mm", self.runall({"id": "043-a"}))
        self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on newmac (pid 4242, account main)\n", ""))
        self.assertEqual(self.sh.ready.call_args_list, [mock.call(alias="solo"), mock.call(alias="newmac")])
        self.assertEqual((self.sh.start.call_args.args[3], self.job(root, "043-a")["account"]), ("main", "main"))
        with self.subTest("main resets first, but solo lists only owa"):
            (self.owa / "limit_until").unlink()
            self.week(self.main, 60)
            self.workers("solo 1 owa\n")
            self.sh.reset_mock()
            root = self.project("mm", self.runall({"id": "043-a"}))
            self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on solo (pid 4242, account owa)\n", ""))
            self.assertEqual(self.job(root, "043-a")["account"], "owa")
        with self.subTest("solo's ready() lacks owa"):
            self.sh.reset_mock()
            self.sh.ready.return_value = dict(READY, accounts={"owa": False})
            root = self.project("mm", self.runall({"id": "043-a"}))
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.calls(), ["ready"])

    def test_no_workers_no_shop_call(self):
        self.workers("# no worker yet\nzero 0 main\n")
        roots = [self.project("mm", self.runall({"id": "043-a"})),
                 self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main"}])]
        before = [(r / "board.json").read_bytes() for r in roots]
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [])
        self.assertEqual([(r / "board.json").read_bytes() for r in roots], before)

    def test_backoff_per_worker(self):
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        self.sh.setup.side_effect = lambda alias: dict(SETUP) if alias == "newmac" else dict(SETUP, gh="failed")  # setup fails on shopmac only
        root = self.project("mm", self.runall({"id": "043-a"}))
        t0 = time.time()
        self.assertEqual(self.tick(), (False, "", "shop: mm: 043-a: setup failed on shopmac\n"))
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        self.assertEqual(list(self.serve.SHOP_RETRY_AT), ["shopmac"])
        self.assertEqual(self.serve.SHOP_JOB_HOLD, {})
        self.assertGreaterEqual(self.serve.SHOP_RETRY_AT["shopmac"], t0 + 600)
        self.assertLessEqual(self.serve.SHOP_RETRY_AT["shopmac"], time.time() + 600)
        self.sh.reset_mock()
        self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on newmac (pid 4242, account main)\n", ""))
        self.assertEqual(self.aliases(), ["newmac"] * 7, "no shop call to the backed-off worker")
        self.assertEqual(self.job(root, "043-a")["worker"], "newmac")

    def test_clone_failure_holds_the_job_not_the_worker(self):
        """Job 2195: job A's clone fails on shopmac every pass; A waits there with a shop_step_failed gate, B goes to
        the worker the next tick, and A is tried again once SHOP_RETRY_EVERY has passed."""
        # a loaded run can take over SHOP_SLOW_TICK for a pass, and the slow pass's extra `steps` line is a shop: mm: line too
        slow = mock.patch.object(self.serve, "SHOP_SLOW_TICK", float("inf"))
        slow.start()
        self.addCleanup(slow.stop)
        root = self.project("mm", self.runall({"id": "043-a"}, {"id": "044-b"}))
        self.sh.clone.side_effect = lambda project, url, alias: (False, "not a fast-forward")

        def tick():  # redirected streams are process-wide: another thread's output can land in them, so compare only shop: mm: lines
            got, *streams = self.tick()
            return (got, *("".join(l for l in s.splitlines(True) if l.startswith("shop: mm:")) for s in streams))

        t0 = time.time()
        self.assertEqual(tick(), (False, "", "shop: mm: 043-a: clone failed on shopmac: not a fast-forward\n"))
        self.assertEqual(self.serve.SHOP_RETRY_AT, {}, "the worker is not backed off")
        self.backed_off(t0, job="043-a")
        self.sh.reset_mock()
        self.sh.clone.side_effect = None
        self.sh.clone.return_value = (True, "")
        self.assertEqual(tick(), (True, "shop: mm: 044-b: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual(self.job(root, "044-b")["worker"], "shopmac")
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        gates = (root / "jobs" / "043-a" / "queue-gates.txt").read_text()
        self.assertIn("shop_step_failed:shopmac:clone", gates)
        with self.subTest("after SHOP_RETRY_EVERY"):
            self.workers("shopmac 2 owa,main\n")  # room for a second job
            until, step = self.serve.SHOP_JOB_HOLD[("shopmac", "043-a")]
            self.serve.SHOP_JOB_HOLD[("shopmac", "043-a")] = (time.time() - 1, step)  # SHOP_RETRY_EVERY has passed
            self.sh.reset_mock()
            board = json.loads((root / "board.json").read_text())
            next(j for j in board["jobs"] if j["id"] == "044-b")["stage"] = "done"  # B finished: no overlap holds A
            (root / "board.json").write_text(json.dumps(board))
            self.assertEqual(tick(), (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n", ""))
            self.assertEqual(self.serve.SHOP_JOB_HOLD, {})

    def test_setup_failure_still_backs_off_the_worker(self):
        """Job 2195: a step about the worker itself holds every job off it until SHOP_RETRY_AT passes."""
        self.project("mm", self.runall({"id": "043-a"}, {"id": "044-b"}))
        self.sh.setup.return_value = dict(SETUP, gh="failed")
        t0 = time.time()
        self.assertEqual(self.tick(), (False, "", "shop: mm: 043-a: setup failed on shopmac\n"))
        self.backed_off(t0)
        self.assertEqual(self.serve.SHOP_JOB_HOLD, {})
        self.sh.reset_mock()
        self.sh.setup.return_value = dict(SETUP)
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), [], "backoff: no job dispatched, no shop call")
        with mock.patch.object(self.serve.time, "time", return_value=self.serve.SHOP_RETRY_AT["shopmac"] + 1):
            self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n", ""))

    def test_watchdog_runs_shop_tick_in_own_guard(self):
        for name in ("mm", "nn"):
            self.project(name, [])
        order = []
        real = self.board.subprocess.Popen

        def popen(argv, **kw):
            if argv[1:2] != ["-p"]:
                return real(argv, **kw)
            raise AssertionError(f"no claude session: {argv}")

        def shop_tick(project, repo, root):
            order.append(("shop", project, repo, root))
            raise RuntimeError("ssh fell over")

        err = io.StringIO()
        with mock.patch.object(self.serve, "cloud_tick", side_effect=lambda p, *a: order.append(("cloud", p))), \
                mock.patch.object(self.serve, "shop_tick", side_effect=shop_tick), \
                mock.patch.object(self.serve, "prune_worktrees", side_effect=lambda r, *a: order.append(("prune", r))), \
                mock.patch.object(self.serve, "actions_alert", return_value=None), \
                mock.patch.object(self.board.subprocess, "Popen", side_effect=popen), \
                contextlib.redirect_stderr(err):
            self.serve.watchdog_tick()
            for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
            self.join_shop_ticks()
            for t in list(self.serve.PRUNE_WORKTREES_THREADS): t.join(30)  # job 2115: prune_worktrees' thread
            for t in list(self.serve.CLOUD_TICK_THREADS): t.join(30)  # job 2307: cloud_tick's thread
        mm, nn = self.projects["mm"], self.projects["nn"]
        self.assertEqual([o for o in order if o[0] == "cloud"], [("cloud", "mm"), ("cloud", "nn")],
                         "job 2307: cloud_tick runs each project in turn on its own thread")
        self.assertEqual([o for o in order if o[0] == "shop"],
                         [("shop", "mm", mm, mm / "scrum"), ("shop", "nn", nn, nn / "scrum")],
                         "one shop thread runs every project's pass in turn, after the per-project loop")
        self.assertEqual([o for o in order if o[0] == "prune"], [("prune", mm), ("prune", nn)],
                         "job 2115: prune_worktrees runs each project in turn on its own thread")
        lines = err.getvalue().splitlines()
        self.assertEqual([l for l in lines if "ssh fell over" in l],
                         ["watchdog: mm: shop: ssh fell over", "watchdog: nn: shop: ssh fell over"])

    def join_shop_ticks(self):
        """Wait for every shop_tick thread watchdog_tick started (job 1794) until none is alive or 30 s pass (job 3542)."""
        deadline = time.monotonic() + 30
        alive = [t for t in list(self.serve.SHOP_TICK_THREADS) if t.is_alive()]
        while alive and time.monotonic() < deadline:
            alive[0].join(0.05)
            alive = [t for t in alive if t.is_alive()]
        self.assertEqual(alive, [], "shop_tick threads finished")

    def run_bg_with(self, ticks, names):
        """Job 3254: run shop_tick_bg over `names` with shop_tick replaced by `ticks[project]` (a callable), no other step."""
        shops = [(n, "r", Path("/nonexistent") / n) for n in names]
        quiet = lambda *a, **k: None
        with mock.patch.object(self.serve, "shop_tick", lambda p, r, root: ticks[p]()), \
                mock.patch.object(self.serve, "shop_cool_sync", quiet), mock.patch.object(self.serve, "shop_park_ended", quiet), \
                mock.patch.object(self.serve, "shop_hard_stop", quiet), mock.patch.object(self.serve, "shop_resume_parked", quiet), \
                mock.patch.object(self.serve, "write_shop_room", quiet), mock.patch.object(self.serve, "shop_quick_first", lambda p, r: 0), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(self.serve.shop_tick_bg(shops))
            self.join_shop_ticks()

    def test_shop_run_rechecks_the_worker_before_each_send(self):
        """Job 3254: a run ticks the projects again after a send, each tick re-reading its gates, until a round sends nothing."""
        left = {"a": 2, "b": 1}
        order = []

        def make(name):
            def tick():
                order.append(name)
                if left[name]:
                    left[name] -= 1
                    return True
                return False
            return tick
        self.run_bg_with({n: make(n) for n in left}, ["a", "b"])
        self.assertEqual(order, ["a", "b", "a", "b", "a", "b"])

    def test_failed_step_ends_that_projects_turn_in_the_run(self):
        """Job 3254: a project whose tick raises is not ticked again in that run; the others go on."""
        order = []
        left = {"b": 2}

        def bad():
            order.append("a")
            raise SystemExit("boom")

        def good():
            order.append("b")
            if left["b"]:
                left["b"] -= 1
                return True
            return False
        self.run_bg_with({"a": bad, "b": good}, ["a", "b"])
        self.assertEqual(order, ["a", "b", "b", "b"])

    def test_heavy_step_reads_backlog_once(self):
        """Job 3254: shop_tick reads backlog.md once for the pool, whatever its size."""
        self.limit(limit=4, why="x")
        self.project("mm", [self.fast(f"0{n}0-m") for n in range(1, 4)])
        root = self.projects["mm"] / "scrum"
        with mock.patch.object(self.board, "heavy_job", side_effect=self.board.heavy_job) as hj:
            self.serve.shop_tick("mm", self.projects["mm"], root)
        items = [c.kwargs["items"] for c in hj.mock_calls if c.args[1]["id"].endswith("-m")][:3]
        self.assertGreaterEqual(len(items), 2)
        self.assertIsNotNone(items[0])
        self.assertTrue(all(i is items[0] for i in items), "one parse shared by every pool job")

    def test_heavy_step_empty_pool_and_unreadable_backlog(self):
        """Job 3254: no held job: no backlog read; an unreadable backlog does not stop the pass."""
        self.limit(limit=4, why="x")
        self.project("mm", [])
        root = self.projects["mm"] / "scrum"
        with mock.patch.object(self.board, "read_backlog", side_effect=SystemExit("bad")) as rb:
            self.serve.shop_tick("mm", self.projects["mm"], root)
        self.assertEqual(rb.call_count, 0)
        self.project("mm", [self.fast("010-m")])
        with mock.patch.object(self.board, "read_backlog", side_effect=SystemExit("bad")), \
                mock.patch.object(self.board, "heavy_job", side_effect=self.board.heavy_job) as hj:
            self.serve.shop_tick("mm", self.projects["mm"], root)
        self.assertIsNone(hj.mock_calls[0].kwargs["items"])
        self.assertEqual(self.job(root, "010-m")["stage"], "cloud")

    def test_shop_tick_bg_runs_one_pass_at_a_time(self):
        """Job 1794: while a pass is blocked, a second call for the same project or another one starts nothing; once it
        ends the next call runs each project it names in turn."""
        release, started, runs = threading.Event(), threading.Event(), []
        self.addCleanup(release.set)

        def shop_tick(project, repo, root):
            runs.append(project)
            started.set()
            release.wait(30)
            return False

        with mock.patch.object(self.serve, "shop_tick", side_effect=shop_tick):
            self.assertTrue(self.serve.shop_tick_bg([("mm", "r", "root")]))
            self.assertTrue(started.wait(30))
            self.assertFalse(self.serve.shop_tick_bg([("mm", "r", "root")]), "first pass still in flight")
            self.assertFalse(self.serve.shop_tick_bg([("nn", "r", "root")]), "no other project's pass beside it")
            self.assertEqual(runs, ["mm"])
            release.set()
            self.join_shop_ticks()
            self.assertTrue(self.serve.shop_tick_bg([("mm", "r", "root"), ("nn", "r", "root")]), "lock released after the pass")
            self.join_shop_ticks()
        self.assertEqual(runs, ["mm", "mm", "nn"])

    def test_one_free_slot_takes_one_dispatch_across_projects(self):
        """Job 1794: two projects each hold a waiting child and the one worker has one free slot. The shop passes run
        one after another, so the second sees the slot taken: one dispatch, and the other child waits with shop_full."""
        self.workers("shopmac 1 owa,main\n")
        mm = self.project("mm", self.runall({"id": "043-a"}))
        nn = self.project("nn", self.runall({"id": "044-b"}))
        release, blocked = threading.Event(), []
        self.addCleanup(release.set)

        def md_sync(alias):  # ssh that hangs until the test lets it go
            blocked.append(alias)
            release.wait(30)
            return True

        self.sh.md_sync.side_effect = md_sync
        with mock.patch.object(self.serve, "cloud_tick"), mock.patch.object(self.serve, "prune_worktrees"), \
                mock.patch.object(self.serve, "actions_alert", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.serve.watchdog_tick()
            for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
            deadline = time.monotonic() + 30  # every shop pass still running has reached its blocked md_sync
            while len(blocked) < sum(t.is_alive() for t in self.serve.SHOP_TICK_THREADS) and time.monotonic() < deadline:
                time.sleep(0.01)
            release.set()
            self.join_shop_ticks()
        self.assertEqual(self.sh.start.call_count, 1, "one free slot, one dispatch")
        self.assertEqual((self.job(mm, "043-a")["stage"], self.job(nn, "044-b")["stage"]), ("cloud", "waiting"))
        self.assertIn("shop_full:shopmac", (nn / "jobs" / "044-b" / "queue-gates.txt").read_text().split())

    def test_shop_pass_names_its_project_while_it_runs(self):
        """Job 1794: shop_tick_bg's thread names the project whose pass runs (SHOP_SENDING) and clears it after each."""
        seen = []
        with mock.patch.object(self.serve, "shop_tick",
                               side_effect=lambda project, *a: seen.append((project, self.serve.SHOP_SENDING["project"]))):
            self.assertTrue(self.serve.shop_tick_bg([("mm", "r", "root"), ("nn", "r", "root")]))
            self.join_shop_ticks()
        self.assertEqual(seen, [("mm", "mm"), ("nn", "nn")])
        self.assertIsNone(self.serve.SHOP_SENDING["project"])

    def test_watchdog_leaves_what_the_running_shop_pass_may_send(self):
        """Job 1794: while shop_tick_bg's thread runs mm's pass, the watchdog thread leaves it what that pass may be
        sending: play_queue_tick and idle_claim start no queued `start` launch of mm, and respawn_orphans does not start
        mm's child at stage spec (a shop claim whose ssh steps outlast ORPHAN_MINUTES). Another project's go as before."""
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room (setUp's env patch restores it)
        self.serve.SHOP_SENDING["project"] = "mm"
        self.addCleanup(self.serve.SHOP_SENDING.update, project=None)
        self.addCleanup(self.serve.ORPHAN_RESPAWN.pop, "nn/043-a", None)
        par = {"id": PAR, "stage": "running", "lane": "runall", "children": ["043-a"]}
        kid = {"id": "043-a", "stage": "spec", "parent": PAR, "updatedAt": "2026-01-01T00:00:00+00:00"}
        for name, sending in (("mm", True), ("nn", False)):
            with self.subTest(name):
                self.serve.IDLE_SINCE.clear()
                root = self.project(name, [self.queued("051-r")])
                with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
                    self.assertIs(self.serve.play_queue_tick(name, root, self.board.read_board(root)["jobs"]), not sending)
                    self.assertIs(self.serve.idle_claim(name, root, self.board.read_board(root)["jobs"]), not sending)
                self.assertIn("queued_launch", self.job(root, "051-r"))
                root = self.project(name, [par, kid])
                with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as orphan, \
                        mock.patch.object(self.serve, "resume_refusal", return_value=None):
                    self.assertIs(self.serve.respawn_orphans(name, root, par, [kid], lambda: (lambda job: False)),
                                  not sending)
                self.assertEqual([c.args[2:4] for c in spawn.call_args_list + orphan.call_args_list],
                                 [] if sending else [("051-r", "start"), ("051-r", "start"), ("043-a", "start")])

    def test_watchdog_leaves_what_a_shop_pass_sent_after_its_snapshot(self):
        """Job 1794: the watchdog tick reads its board snapshot while the shop thread's pass runs, and the pass sends the
        job and ends before the tick reaches launch_queued, idle_claim or respawn_orphans. The snapshot still shows the
        job held (a queued `start` launch, a shop-claimed child at stage spec), yet none of them starts it on this Mac:
        the shop Mac's start is the only one."""
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room (setUp's env patch restores it)
        self.addCleanup(self.serve.ORPHAN_RESPAWN.pop, "nn/043-a", None)
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        release, blocked = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def md_sync(alias):  # ssh that hangs until the test lets it go
            blocked.set()
            release.wait(30)
            return True

        def snapshot_then_send(name):
            """The board as a tick read it while `name`'s pass was blocked; on return that pass has sent and ended."""
            blocked.clear()
            release.clear()
            root = self.projects[name] / "scrum"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertTrue(self.serve.shop_tick_bg([(name, self.projects[name], root)]))
                self.assertTrue(blocked.wait(30), "the pass reached its blocked md_sync")
                jobs = self.board.read_board(root)["jobs"]
                release.set()
                self.join_shop_ticks()
            return jobs

        self.sh.md_sync.side_effect = md_sync
        mm = self.project("mm", [self.queued("051-r", lane="fast")])  # light, so the one worker takes both jobs
        jobs = snapshot_then_send("mm")
        launch = next(j for j in jobs if j["id"] == "051-r")
        self.assertEqual((launch["stage"], self.job(mm, "051-r")["stage"]), ("spec", "cloud"))
        nn = self.project("nn", self.runall({"id": "043-a", "lane": "fast"}))
        kids = snapshot_then_send("nn")
        par = next(j for j in kids if j["id"] == PAR)
        kid = dict(next(j for j in kids if j["id"] == "043-a"), updatedAt="2026-01-01T00:00:00+00:00")  # its ssh outlasted ORPHAN_MINUTES
        self.assertEqual((kid["stage"], self.job(nn, "043-a")["stage"]), ("spec", "cloud"))
        with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn, \
                mock.patch.object(self.serve, "resume_refusal", return_value=None):
            self.assertEqual(self.serve.launch_queued("mm", mm, launch, jobs), "skip")
            self.assertIs(self.serve.idle_claim("mm", mm, jobs), False)
            self.assertIs(self.serve.respawn_orphans("nn", nn, par, [kid], lambda: (lambda job: False)), False)
        self.assertEqual([c.args[2:4] for c in spawn.call_args_list], [], "nothing starts on this Mac")
        self.assertEqual([c.args[1] for c in self.sh.start.call_args_list], ["051-r", "043-a"], "one start each, on the shop")

    def test_watchdog_tick_forgets_what_earlier_shop_passes_sent(self):
        """Job 1794: SHOP_SENT holds only what a pass took since this watchdog tick began, as the tick's board reads all
        come after that. A job an earlier tick's pass sent, queued again since (its shop session ended without a PR),
        starts here as before."""
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room (setUp's env patch restores it)
        self.project("mm", [self.queued("051-r")])
        self.serve.SHOP_SENT.add(("mm", "051-r"))  # an earlier tick's pass sent it
        with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn, \
                mock.patch.object(self.serve, "shop_tick", return_value=False), \
                mock.patch.object(self.serve, "cloud_tick"), mock.patch.object(self.serve, "prune_worktrees"), \
                mock.patch.object(self.serve, "actions_alert", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.serve.watchdog_tick()
            for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
            self.join_shop_ticks()
        self.assertEqual([c.args[2:4] for c in spawn.call_args_list][:1], [("051-r", "start")])

    # --- criterion 2: the pool ---
    def test_never_dispatches_excluded_jobs(self):
        plain = "# Project\n- Test: x\n"
        cases = {
            "paused child": (plain, self.runall({"id": "043-a", "paused": True})),
            "simple child": (plain, self.runall({"id": "043-a", "feature": "Lane: simple\n\nFix the widget\n"})),
            "inline lane, fit, run-all parent": (plain, self.runall({"id": "043-a", "fit": True,
                                                 "feature": "Fix it. Lane: simple (tiny)\n"})),
            "fit true under run-all": (plain, self.runall({"id": "043-a", "fit": True})),
            "setup pending launch": (plain, [self.queued(setup="pending")]),
            "digest proposals": (plain, self.runall({"id": "043-a", "feature": "Apply scrum/digests/012/proposals.json\n"})),
            "queued approve": (plain, [self.queued(action="approve")]),
            "docker": ("# Project\n- Dev command: DOCKER compose up\n", self.runall({"id": "043-a"})),
        }
        for why, (profile, jobs) in cases.items():
            with self.subTest(why):
                self.sh.reset_mock()
                root = self.project("mm", jobs, profile)
                before = (root / "board.json").read_bytes()
                self.assertEqual(self.tick(), (False, "", ""))
                self.assertEqual(self.calls(), [])
                self.assertEqual((root / "board.json").read_bytes(), before)
        with self.subTest("control: a plain child goes"):
            root = self.project("mm", self.runall({"id": "043-a"}))
            self.assertIs(self.tick()[0], True)

    def test_base_branch_project_dispatches_and_clones_its_base_branch(self):
        """Job 2949: a Base branch line no longer keeps a job home; its clone is asked for that branch, a plain project's for none."""
        self.project("mm", self.runall({"id": "043-a"}), "# Project\n- Base branch: dev\n- Test: x\n")
        self.assertIs(self.tick()[0], True)
        self.assertEqual([c.kwargs.get("branch") for c in self.sh.mock_calls if c[0] == "clone"], ["dev"])
        self.sh.reset_mock()
        self.project("mm", self.runall({"id": "043-a"}))
        self.assertIs(self.tick()[0], True)
        self.assertEqual([c.kwargs.get("branch") for c in self.sh.mock_calls if c[0] == "clone"], [None])

    def test_lowest_id_first(self):
        root = self.project("mm", [self.queued("1000-late")] + self.runall({"id": "999-b"}, {"id": "998-a"}))
        self.assertIs(self.tick()[0], True)
        self.assertEqual([j["id"] for j in self.board.read_board(root)["jobs"] if j["stage"] == "cloud"], ["998-a"])

    # --- criterion 3: the account ---
    def test_account_follows_pick_account_order_with_reserve_and_limit(self):
        ahead = int(time.time()) + 3600
        reserve = {"rate_limits": {"five_hour": {"used_percentage": 85, "resets_at": ahead},
                                   "seven_day": {"used_percentage": 10, "resets_at": ahead + 86400}}}
        sooner = lambda acct: {acct / "usage.json": json.dumps({"rate_limits": {"seven_day": {
            "used_percentage": 10, "resets_at": ahead - 60}}})}
        cases = [("owa resets first", sooner(self.owa), READY, "owa"),
                 ("main resets first", sooner(self.main), READY, "main"),
                 ("main resets first, shop lacks main", sooner(self.main),
                  dict(READY, accounts={"main": False, "owa": True}), "owa"),
                 ("no usage: account order", {}, READY, "main"),
                 ("owa limited", {self.owa / "limit_until": f"{ahead}\n", **sooner(self.owa)}, READY, "main"),
                 ("owa at reserve", {self.owa / "usage.json": json.dumps(reserve), **sooner(self.main)}, READY, "main"),
                 ("owa at reserve but resets first: primary", {self.owa / "usage.json": json.dumps({"rate_limits": {"seven_day": {"used_percentage": 95, "resets_at": ahead}}})}, READY, "owa"),
                 ("both limited", {self.owa / "limit_until": f"{ahead}\n", self.main / "limit_until": f"{ahead}\n"},
                  READY, None),
                 ("shop owa not ready", sooner(self.owa), dict(READY, accounts={"main": True, "owa": False}), "main")]
        for why, files, ready, account in cases:
            with self.subTest(why):
                for d in (self.main, self.owa):
                    for f in d.iterdir():
                        f.unlink()
                for path, text in files.items():
                    path.write_text(text)
                self.sh.reset_mock()
                self.sh.ready.return_value = ready
                root = self.project("mm", self.runall({"id": "043-a"}))
                before = (root / "board.json").read_bytes()
                got, out, err = self.tick()
                if account is None:
                    self.assertEqual((got, out, err), (False, "", ""))
                    self.assertEqual(self.calls(), ["ready"])
                    self.assertEqual((root / "board.json").read_bytes(), before, "the job is unchanged")
                else:
                    self.assertIs(got, True)
                    self.assertEqual(self.job(root, "043-a")["account"], account)
                    self.assertEqual(self.sh.start.call_args.args[3], account)

    def test_dispatch_passes_home_open_test_lines_to_start(self):
        root = self.project("mm", self.runall({"id": "043-a"}))
        (root / "backlog.md").write_text(
            "# Backlog\n- [ ] [2] MemAlertTest fails in tests/test_serve.py {#m9xs}\n- [x] done tests/test_old.py\n"
            "- [ ] Reword the widget label\n  - [ ] tests/test_sub.py sub\n- [ ] Fix tests/test_board.py clock\n")
        self.assertIs(self.tick()[0], True)
        self.assertEqual(self.sh.start.call_args.kwargs["backlog"],
                         ["- [ ] [2] MemAlertTest fails in tests/test_serve.py {#m9xs}",
                          "  - [ ] tests/test_sub.py sub", "- [ ] Fix tests/test_board.py clock"])

    def test_dispatch_passes_home_attachments_folder_to_start(self):
        """Job 2475: shop.start gets home's scrum/attachments folder, so the files feature.md names there go along."""
        self.project("mm", self.runall({"id": "043-a"}))
        self.assertIs(self.tick()[0], True)
        self.assertEqual(self.sh.start.call_args.kwargs["attachments"], f"{self.projects['mm']}/scrum/attachments")

    def test_dispatch_and_resume_give_the_artifact_tool_only_to_pick_page_jobs(self):
        """Job 3696: shop.start gets artifact=board.publishes_pick_page, on a dispatch and on a parked resume."""
        root = self.project("mm", self.runall({"id": "043-a"}))
        with mock.patch.object(self.board, "publishes_pick_page", return_value=True) as pick:
            self.assertIs(self.tick()[0], True)
            self.assertIs(self.sh.start.call_args.kwargs["artifact"], True)
            self.serve.SHOP_COOL_SYNCED.clear()
            self.addCleanup(self.serve.SHOP_COOL_SYNCED.clear)
            self.serve.SHOP_COOL_SYNCED["shopmac"] = False
            with self.board.locked_board(root) as b:
                self.board.find(b, "043-a")["reason"] = self.board.COOLDOWN_PARK
            self.sh.start.reset_mock()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.serve.shop_resume_parked("mm", self.projects["mm"], root), 1)
            self.assertIs(self.sh.start.call_args.kwargs["artifact"], True)
        self.assertEqual({c.args[2] for c in pick.call_args_list}, {"043-a"})

    # --- criterion 4: the steps and the mark ---
    def test_dispatch_marks_job_cloud_with_pid_and_account(self):
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        with self.subTest("waiting child"):
            root = self.project("mm", self.runall({"id": "043-a", "likely": ["src/a.py"]}, {"id": "044-b"}))
            got, out, err = self.tick()
            self.assertEqual((got, err), (True, ""))
            repo = self.projects["mm"]
            self.assertEqual(self.sh.mock_calls, [
                mock.call.ready(alias="shopmac"), mock.call.md_sync(alias="shopmac"), mock.call.setup(alias="shopmac"),
                mock.call.clone("mm", "https://github.com/trevorwhecht/mm.git", alias="shopmac"),
                mock.call.env_copy("mm", str(repo), alias="shopmac"),
                mock.call.profile_copy("mm", str(repo), alias="shopmac"),
                mock.call.start("mm", "043-a", "/trevskills-scrum cloud-job 043-a Fix the widget\n\n\n## Pre-written spec"
                                "\n\n# Spec\n## Likely files\n- `src/a.py`\n", "owa", model="sonnet", alias="shopmac", backlog=[],
                                attachments=str(root / "attachments"), artifact=False)])
            job = self.job(root, "043-a")
            self.assertEqual((job["stage"], job["shop"], job["account"], job["worker"]),
                         ("cloud", "4242", "owa", "shopmac"))
            self.assertTrue((root / "jobs" / "043-a" / "claimed-at.txt").is_file(), "claimed through cmd_ready")
            self.assertEqual((root / "jobs" / "043-a" / "feature.md").read_text(), FEATURE)
            self.assertEqual(self.job(root, "044-b")["stage"], "waiting", "one dispatch per call")
            self.assertEqual(self.job(root, PAR)["stage"], "running")
        with self.subTest("queued launch, no spec.md, no .env.local, no project.md"):
            self.board.cmd_set(root, "043-a", ["lane=fast"])  # job 1314: shopmac's one heavy slot is free again
            self.sh.reset_mock()
            self.sh.env_copy.return_value = "none"
            self.sh.profile_copy.return_value = "none"
            root = self.project("nn", [self.queued()])
            self.assertIs(self.tick("nn")[0], True)
            self.assertEqual(self.sh.start.call_args, mock.call(
                "nn", "050-q", "/trevskills-scrum cloud-job 050-q Fix the widget\n", "owa", model="sonnet",
                alias="shopmac", backlog=[], attachments=str(root / "attachments"), artifact=False))
            job = self.job(root, "050-q")
            self.assertEqual((job["stage"], job["shop"], job["account"], job["worker"]),
                         ("cloud", "4242", "owa", "shopmac"))
            for gone in ("queued_launch", "play_queued", "ram_hold"):
                self.assertNotIn(gone, job)

    def test_new_work_claim_writes_points_header(self):
        """job 1586: the shop's throwaway board has no backlog item for simple-fit, so feature.md carries Points:."""
        root = self.project("mm", [], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] [2] Reword the widget label\n- [ ] Unsized other thing\n")
        got, out, err = self.tick()
        self.assertEqual((got, err), (True, ""))
        job_id = self.board.read_board(root)["jobs"][0]["id"]
        self.assertEqual((root / "jobs" / job_id / "feature.md").read_text(),
                         "Reword the widget label\nLane: simple\nPoints: 2\n")  # job 2200: 2 points, fits simple

    def test_new_work_claim_pins_simple_on_home_fit(self):
        """job 2200: a fit-true claim with no Lane: line gets `Lane: simple` after feature.md's first line."""
        root = self.project("mm", [], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the widget label\n")
        got, out, err = self.tick()
        self.assertEqual((got, err), (True, ""))
        job_id = self.board.read_board(root)["jobs"][0]["id"]
        self.assertEqual((root / "jobs" / job_id / "feature.md").read_text(),
                         "Reword the widget label\nLane: simple\nPoints: 1\n")
        self.assertEqual(self.sh.start.call_args.args[1], job_id, "dispatch still runs")

    def test_new_work_claim_leaves_feature_on_home_not_fit(self):
        root = self.project("mm", [], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the billing widget label\n")  # a hard-stop word
        got, out, err = self.tick()
        self.assertEqual((got, err), (True, ""))
        job_id = self.board.read_board(root)["jobs"][0]["id"]
        self.assertEqual((root / "jobs" / job_id / "feature.md").read_text(),
                         "Reword the billing widget label\nPoints: 1\n")

    def test_runall_child_claim_pins_simple_only_when_fit(self):
        """job 2366: a Run-all child dispatched with no Lane: line gets Lane: simple when its home verdict is fit."""
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        for name, fit, want in (("mm", True, "Reword src/a.py label\nLane: simple\n"), ("nn", False, "Reword src/a.py label\n")):
            with self.subTest(fit=fit):
                root = self.project(name, self.runall({"id": "043-a", "feature": "Reword src/a.py label\n", "likely": ["src/a.py"]}))
                with mock.patch.object(self.board, "cmd_simple_fit", return_value={"fit": fit, "why": "x"}):
                    got, out, err = self.tick(name)
                self.assertEqual((got, err), (True, ""))
                self.assertEqual((root / "jobs" / "043-a" / "feature.md").read_text(), want)

    def test_queued_launch_pins_simple_only_when_fit_and_unlaned(self):
        """job 2695: a held queued `start` launch (not a child) gets Lane: simple when fit and it has no Lane line;
        a Lane line already there (heavy, so its own test: one heavy job per worker) stays."""
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        cases = (("mm", True, "Reword src/a.py label\n", "Reword src/a.py label\nLane: simple\n"),
                 ("nn", False, "Reword src/a.py label\n", "Reword src/a.py label\n"))
        self.queued_launch_feature(cases)

    def test_queued_launch_keeps_its_lane_line(self):
        feature = "Reword src/a.py label\nLane: standard\n"
        self.queued_launch_feature((("pp", True, feature, feature),))

    def queued_launch_feature(self, cases):
        for name, fit, feature, want in cases:
            with self.subTest(name=name, fit=fit):
                root = self.project(name, [self.queued("050-q", feature=feature)])
                with mock.patch.object(self.board, "cmd_simple_fit", return_value={"fit": fit, "why": "x"}):
                    got, out, err = self.tick(name)
                self.assertEqual((got, err), (True, ""))
                self.assertEqual((root / "jobs" / "050-q" / "feature.md").read_text(), want)

    def test_new_work_claim_fit_error_never_stops_dispatch(self):
        for exc in (RuntimeError("boom"), SystemExit("no such job")):
            with self.subTest(type(exc).__name__), mock.patch.object(self.board, "cmd_simple_fit", side_effect=exc):
                root = self.project("mm", [], profile=AUTO)
                (root / "backlog.md").write_text("# Backlog\n- [ ] [1] Reword the widget label\n")
                self.sh.reset_mock()
                got, out, err = self.tick()
                self.assertIs(got, True)
                self.assertIn("simple-fit failed", err)
                job_id = self.sh.start.call_args.args[1]
                self.assertEqual((root / "jobs" / job_id / "feature.md").read_text(),
                                 "Reword the widget label\nPoints: 1\n")

    def test_shop_field_digits_only(self):
        root = self.project("mm", [{"id": "050-x", "stage": "build"}])
        board_py = ROOT / "skills" / "trevskills-scrum" / "board.py"
        bad = subprocess.run([sys.executable, str(board_py), "--dir", str(root), "set", "050-x", "shop=12a"],
                             capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("shop must match ^[0-9]{1,10}$", bad.stdout + bad.stderr)
        self.assertNotIn("shop", self.job(root, "050-x"))
        for value in ("12345678901", "-1", " 12"):
            with self.subTest(value), self.assertRaises(SystemExit):
                self.board.cmd_set(root, "050-x", [f"shop={value}"])
        self.board.cmd_set(root, "050-x", ["shop=4242"])
        self.assertEqual(self.job(root, "050-x")["shop"], "4242")

    def test_worker_field_shape(self):
        root = self.project("mm", [{"id": "050-x", "stage": "build"}])
        board_py = ROOT / "skills" / "trevskills-scrum" / "board.py"
        bad = subprocess.run([sys.executable, str(board_py), "--dir", str(root), "set", "050-x", "worker=-x"],
                             capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("worker must match ^[A-Za-z0-9][A-Za-z0-9._-]*$", bad.stdout + bad.stderr)
        self.assertNotIn("worker", self.job(root, "050-x"))
        for value in ("user@host", "new mac", ".x", "-oProxyCommand=x"):
            with self.subTest(value), self.assertRaises(SystemExit):
                self.board.cmd_set(root, "050-x", [f"worker={value}"])
        self.assertNotIn("worker", self.job(root, "050-x"))
        self.board.cmd_set(root, "050-x", ["worker=newmac"])
        self.assertEqual(self.job(root, "050-x")["worker"], "newmac")
        self.board.cmd_set(root, "050-x", ["worker="])
        self.assertIsNone(self.job(root, "050-x")["worker"])
        self.assertIn("/shop/worker (empty = null)", board_py.read_text().splitlines()[4], "the set usage line")

    # --- criterion 6: failures ---
    JOB_STEPS = ("clone", "env copy", "profile copy", "feature.md")  # job 2195: held off the worker, which is not backed off
    def test_failed_step_leaves_job_held(self):
        cases = {"md-sync": ("md_sync", False), "setup": ("setup", dict(SETUP, gh="failed")),
                 "setup account": ("setup", dict(SETUP, **{"account owa": "not ready"})),
                 "clone": ("clone", (False, "")), "env copy": ("env_copy", "failed"),
                 "profile copy": ("profile_copy", "failed"), "feature.md": (None, None), "start": ("start", None)}
        for why, (fn, value) in cases.items():
            for kind in ("child", "launch"):
                with self.subTest(why, kind=kind):
                    self.clear_holds()
                    self.sh.reset_mock()
                    self.sh.configure_mock(**{"md_sync.return_value": True, "setup.return_value": dict(SETUP),
                                              "clone.return_value": (True, ""), "env_copy.return_value": "copied",
                                              "profile_copy.return_value": "copied",
                                              "start.return_value": 4242})
                    if fn:
                        getattr(self.sh, fn).return_value = value
                    feature = None if fn is None else FEATURE
                    job_id = "043-a" if kind == "child" else "050-q"
                    root = self.project("mm", self.runall({"id": "043-a", "feature": feature}) if kind == "child"
                                        else [self.queued(feature=feature)])
                    t0 = time.time()
                    got, out, err = self.tick()
                    self.assertEqual((got, out), (False, ""))
                    self.assertEqual(len(err.splitlines()), 1, err)
                    self.assertEqual(err, f"shop: mm: {job_id}: {why.removesuffix(' account')} failed on shopmac\n")
                    job = self.job(root, job_id)
                    if kind == "child":
                        self.assertEqual(job["stage"], "waiting")
                        self.assertFalse((root / "jobs" / job_id / "claimed-at.txt").exists())
                    else:
                        self.assertEqual(job["stage"], "spec")
                        self.assertEqual((job["queued_launch"]["action"], job["play_queued"], job["ram_hold"]),
                                         ("start", True, True))
                    self.assertNotIn("shop", job)
                    self.assertNotIn("start", self.calls()[:-1] if fn == "start" else self.calls())
                    self.sh.reset_mock()
                    self.assertEqual(self.tick(), (False, "", ""))
                    if why in self.JOB_STEPS:  # job 2195: only this job waits; the worker is still asked
                        self.assertEqual(self.calls(), ["ready"], "held job: no step on the worker")
                        self.backed_off(t0, job=job_id)
                        self.assertEqual(self.serve.SHOP_JOB_HOLD[("shopmac", job_id)][1], why)
                    else:
                        self.assertEqual(self.calls(), [], "backoff: no shop call")
                        self.backed_off(t0)

    # --- job 1415: a clone blocked by dirty tracked files ---
    GIT_ERR = ("error: Your local changes to the following files would be overwritten by merge: "
               "e2e/admin-dashboard-url-state.spec.ts Please commit your changes or stash them before you merge. Aborting")

    def clear_holds(self):  # the worker backoff and the per-job holds (job 2195)
        self.serve.SHOP_RETRY_AT.clear()
        self.serve.SHOP_JOB_HOLD.clear()

    def backed_off(self, t0, alias="shopmac", job=None):
        """The worker is out for 600 s; with `job` (a clone or copy step failed) that job is held off the worker instead."""
        if job:
            self.assertEqual(self.serve.SHOP_RETRY_AT, {}, "a job's own step never backs the worker off")
            until = self.serve.SHOP_JOB_HOLD[(alias, job)][0]
        else:
            until = self.serve.SHOP_RETRY_AT[alias]
        self.assertGreaterEqual(until, t0 + 600)
        self.assertLessEqual(until, time.time() + 600)

    def test_dirty_clone_stashed_and_retried_once(self):
        root = self.project("mm", self.runall({"id": "043-a"}))
        self.sh.clone.side_effect = [(False, self.GIT_ERR), (True, "")]
        self.sh.stash_dirty.return_value = ["e2e/admin-dashboard-url-state.spec.ts", "src/b.ts"]
        got, out, err = self.tick()
        self.assertEqual((got, out), (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n"))
        self.assertEqual(err, "shop: mm: 043-a: set aside e2e/admin-dashboard-url-state.spec.ts, src/b.ts on shopmac"
                              " (git stash)\n")
        self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone", "stash_dirty", "clone", "env_copy",
                                        "profile_copy", "start"])
        self.assertEqual(self.sh.stash_dirty.call_args, mock.call("mm", "043-a", alias="shopmac"))
        self.assertEqual(self.sh.clone.call_args_list,
                         [mock.call("mm", "https://github.com/trevorwhecht/mm.git", alias="shopmac")] * 2)
        self.assertEqual(self.job(root, "043-a")["stage"], "cloud")
        self.assertEqual(self.serve.SHOP_RETRY_AT, {}, "a retry that worked is no failure: no backoff")

    def test_dirty_clone_not_stashed_while_clone_busy(self):
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        for busy in ({"worker": "shopmac"}, {}):  # no worker field: shopmac
            with self.subTest(busy=busy):
                self.clear_holds()
                self.sh.reset_mock()
                self.sh.clone.side_effect = [(False, self.GIT_ERR), (True, "")]
                root = self.project("mm", self.runall({"id": "043-a", "lane": "fast"}) + [
                    {"id": "010-x", "stage": "cloud", "shop": "11", "account": "main", "lane": "fast", **busy}])
                t0 = time.time()
                self.assertEqual(self.tick(), (False, "", f"shop: mm: 043-a: clone failed on shopmac: {self.GIT_ERR}\n"))
                self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone"], "a session in this clone: never stashed")
                self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
                self.backed_off(t0, job="043-a")
        with self.subTest("a bad board hides its shop jobs: never stashed"):
            self.clear_holds()
            self.sh.reset_mock()
            self.sh.clone.side_effect = [(False, self.GIT_ERR), (True, "")]
            self.project("aa", [])
            root = self.project("mm", self.runall({"id": "043-a"}))
            with mock.patch.object(self.board, "shop_jobs_by_worker", side_effect=[collections.Counter(), SystemExit("bad")]):
                self.assertEqual(self.tick(), (False, "", f"shop: mm: 043-a: clone failed on shopmac: {self.GIT_ERR}\n"))
            self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone"])
            self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main", "worker": "newmac"}])
        for stashed in ([], None):
            with self.subTest(stashed=stashed):
                self.clear_holds()
                self.sh.reset_mock()
                self.sh.clone.side_effect = [(False, self.GIT_ERR), (True, "")]
                self.sh.stash_dirty.return_value = stashed
                root = self.project("mm", self.runall({"id": "043-a"}))
                t0 = time.time()
                self.assertEqual(self.tick(), (False, "", f"shop: mm: 043-a: clone failed on shopmac: {self.GIT_ERR}\n"))
                self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone", "stash_dirty"],
                                 "nothing set aside: no retry")
                self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
                self.backed_off(t0, job="043-a")

    def test_dirty_clone_stashed_while_another_project_runs_there(self):
        """Job 2252: a session in another project's clone never keeps this clone dirty."""
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        for busy in ({"worker": "shopmac"}, {}):  # no worker field: shopmac
            with self.subTest(busy=busy):
                self.clear_holds()
                self.serve.SHOP_SETUP_AT.clear()  # the first case's passed setup would skip the next one's
                self.sh.reset_mock()
                self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main", "lane": "fast",
                                     **busy}])
                root = self.project("mm", self.runall({"id": "043-a", "lane": "fast"}))
                self.sh.clone.side_effect = [(False, self.GIT_ERR), (True, "")]
                self.sh.stash_dirty.return_value = ["a.ts"]
                got, out, err = self.tick()
                self.assertEqual((got, err), (True, "shop: mm: 043-a: set aside a.ts on shopmac (git stash)\n"))
                self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone", "stash_dirty", "clone", "env_copy",
                                                "profile_copy", "start"], "stashed, then the clone retried")
                self.assertEqual(self.job(root, "043-a")["stage"], "cloud")

    def test_clone_retry_failure_is_final(self):
        for kind in ("child", "launch"):
            with self.subTest(kind=kind):
                self.clear_holds()
                self.sh.reset_mock()
                self.sh.clone.side_effect = [(False, self.GIT_ERR), (False, "fatal: not a fast-forward"), (True, "")]
                self.sh.stash_dirty.return_value = ["a.ts"]
                job_id = "043-a" if kind == "child" else "050-q"
                root = self.project("mm", self.runall({"id": "043-a"}) if kind == "child" else [self.queued()])
                t0 = time.time()
                self.assertEqual(self.tick(), (False, "", f"shop: mm: {job_id}: set aside a.ts on shopmac (git stash)\n"
                                               f"shop: mm: {job_id}: clone failed on shopmac: fatal: not a fast-forward\n"))
                self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone", "stash_dirty", "clone"])
                job = self.job(root, job_id)
                if kind == "child":
                    self.assertEqual(job["stage"], "waiting")
                    self.assertFalse((root / "jobs" / job_id / "claimed-at.txt").exists())
                else:
                    self.assertEqual((job["stage"], job["queued_launch"]["action"]), ("spec", "start"))
                self.assertNotIn("shop", job)
                self.backed_off(t0, job=job_id)
                self.assertEqual(self.serve.SHOP_NOTES["shopmac"]["kind"], "failed")

    def test_clone_failure_line_carries_git_error(self):
        for why, line in ((self.GIT_ERR, f"shop: mm: 043-a: clone failed on shopmac: {self.GIT_ERR}\n"),
                          ("fatal: repository not found", "shop: mm: 043-a: clone failed on shopmac: fatal: repository not found\n"),
                          ("", "shop: mm: 043-a: clone failed on shopmac\n")):
            with self.subTest(why=why):
                self.clear_holds()
                self.sh.clone.side_effect = None
                self.sh.clone.return_value = (False, why)
                self.project("mm", self.runall({"id": "043-a"}))
                self.assertEqual(self.tick(), (False, "", line))

    def test_shop_note_set_and_cleared(self):
        self.workers("shopmac 2 owa,main\nnewmac 1 main\n")
        self.sh.ready.side_effect = lambda alias: READY if alias == "shopmac" else dict(READY, ready=False)
        self.sh.md_sync.return_value = False
        self.project("mm", self.runall({"id": "043-a"}))
        t0 = time.time()
        self.tick()
        note = self.serve.SHOP_NOTES["shopmac"]
        self.assertEqual((note["text"], note["kind"]), ("mm: 043-a: md-sync failed on shopmac", "failed"))
        self.assertTrue(t0 <= note["at"] <= time.time())
        self.assertEqual(list(self.serve.SHOP_NOTES), ["shopmac"])
        stats = [{"name": "shopmac", "free_ram_pct": 40.0, "cpu_load_pct": 10.0, "cpu_cores": 4, "at": 1000.0},
                 {"name": "newmac", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": 1000.0}]
        with mock.patch.object(self.serve, "shop_stats", return_value=stats), \
                mock.patch.object(self.serve, "machine_history", return_value={}):
            status = self.serve.machine_status()
        self.assertEqual(status["shop"][0]["note"], {"text": "mm: 043-a: md-sync failed on shopmac", "kind": "failed",
                                                     "at": note["at"]})
        self.assertNotIn("note", status["shop"][1], "no note: the entry keeps its keys")
        self.clear_holds()
        self.sh.md_sync.return_value = True
        self.assertIs(self.tick()[0], True)
        self.assertEqual(self.serve.SHOP_NOTES, {}, "a dispatch that worked clears the worker's note")
        self.clear_holds()
        self.sh.clone.side_effect = [(False, self.GIT_ERR), (True, "")]
        self.sh.stash_dirty.return_value = ["a.ts"]
        self.project("aa", [])
        self.project("mm", self.runall({"id": "043-a"}))
        self.assertIs(self.tick()[0], True)
        note = self.serve.SHOP_NOTES["shopmac"]
        self.assertEqual((note["text"], note["kind"]), ("mm: 043-a: set aside a.ts on shopmac (git stash)", "stashed"),
                         "the same tick stashed: its note stays")

    def test_ruff_failure_does_not_block_dispatch(self):
        """Job 1160: ruff only feeds edit-check.py, which skips when ruff is missing, so `ruff: failed` never holds the
        shop; a failed required step or an unready account still stops the dispatch at setup."""
        cases = {"ruff only": (dict(SETUP, ruff="failed"), True),
                 "ruff and gh login": (dict(SETUP, ruff="failed", **{"gh login": "failed"}), False),
                 "ruff and account owa": (dict(SETUP, ruff="failed", **{"account owa": "not ready"}), False)}
        for why, (steps, sent) in cases.items():
            with self.subTest(why):
                self.clear_holds()
                self.serve.SHOP_SETUP_AT.clear()  # job 1464: the first case's passed setup would skip the next one's
                self.sh.reset_mock()
                self.sh.setup.return_value = steps
                root = self.project("mm", self.runall({"id": "043-a"}))
                got, out, err = self.tick()
                if sent:
                    self.assertEqual((got, err), (True, ""), "a failed ruff step held the dispatch")
                    self.assertEqual(out, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n")
                    self.assertEqual(self.calls(),
                                     ["ready", "md_sync", "setup", "clone", "env_copy", "profile_copy", "start"])
                    self.assertEqual(self.job(root, "043-a")["stage"], "cloud")
                else:
                    self.assertEqual((got, out, err), (False, "", "shop: mm: 043-a: setup failed on shopmac\n"))
                    self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
                    self.assertNotIn("clone", self.calls())

    # --- job 1464: per-step timing and the setup TTL ---
    def clock(self, costs, now):
        """Each shop function named in `costs` moves the fake clock `now` ([seconds]) on by its cost when called, then
        returns its configured value; the returned patch makes time.monotonic read `now`."""
        for name, secs in costs.items():
            fn = getattr(self.sh, name)
            fn.side_effect = None
            values = list(secs[1]) if isinstance(secs, tuple) else None

            def step(*a, _fn=fn, _secs=secs[0] if values is not None else secs, _values=values, **kw):
                now[0] += _secs
                return _values.pop(0) if _values else _fn.return_value
            fn.side_effect = step
        return mock.patch.object(self.serve.time, "monotonic", side_effect=lambda: now[0])

    def fresh(self, **costs):
        """A new board holding one waiting Run-all child 043-a, the backoff cleared, mocks reset; then tick it under a
        fake clock with these step costs. (result, stdout, stderr, the shop calls)."""
        self.clear_holds()
        self.sh.reset_mock(side_effect=True)  # an earlier tick's costs never carry over
        self.project("mm", self.runall({"id": "043-a"}))
        with self.clock(costs, self.now):
            got = self.tick()
        return (*got, self.calls())

    def test_steps_line_only_when_slow(self):
        self.now = [1000.0]
        ok = "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n"
        with self.subTest("slow dispatch: one line, a number per step"):
            got = self.fresh(md_sync=2, setup=3, clone=1, env_copy=0.5, profile_copy=0.5, start=0.5)
            self.assertEqual(got[:3], (True, ok, "shop: mm: 043-a: steps md_sync=2.0 setup=3.0 clone=1.0 env_copy=0.5 "
                                                 "profile_copy=0.5 start=0.5\n"))
        with self.subTest("4 s pass: no line"):
            self.serve.SHOP_SETUP_AT.clear()
            self.assertEqual(self.fresh(md_sync=1, setup=1, clone=1, start=1)[:3], (True, ok, ""))
        with self.subTest("5 s exactly: no line"):
            self.serve.SHOP_SETUP_AT.clear()
            self.assertEqual(self.fresh(md_sync=1, setup=1, clone=1, start=2)[:3], (True, ok, ""))
        with self.subTest("the whole pass counts: a slow ready probe before dispatch"):
            self.serve.SHOP_SETUP_AT.clear()
            got = self.fresh(ready=4.5, md_sync=1)
            self.assertEqual(got[:3], (True, ok, "shop: mm: 043-a: steps md_sync=1.0 setup=0.0 clone=0.0 env_copy=0.0 "
                                                 "profile_copy=0.0 start=0.0\n"))
        with self.subTest("a failed step: steps not reached are left out"):
            self.serve.SHOP_SETUP_AT.clear()
            self.sh.clone.return_value = (False, "")
            got = self.fresh(md_sync=3, setup=3, clone=0.5)
            self.assertEqual(got[:3], (False, "", "shop: mm: 043-a: clone failed on shopmac\n"
                                                  "shop: mm: 043-a: steps md_sync=3.0 setup=3.0 clone=0.5\n"))

    def test_setup_skipped_within_ttl(self):
        self.now = [1000.0]
        got = self.fresh()
        self.assertEqual(got[3], ["ready", "md_sync", "setup", "clone", "env_copy", "profile_copy", "start"])
        self.now[0] += 3590  # setup's check falls 3596 s after the first setup passed (md_sync costs 6): inside SHOP_SETUP_TTL
        got = self.fresh(md_sync=6)
        self.assertEqual(got[:3], (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n",
                                   "shop: mm: 043-a: steps md_sync=6.0 setup=0.0 clone=0.0 env_copy=0.0 "
                                   "profile_copy=0.0 start=0.0\n"))
        self.assertEqual(got[3], ["ready", "md_sync", "ready", "clone", "env_copy", "profile_copy", "start"],
                         "setup passed here 3596 s ago and ready() still says ready: no setup")
        self.assertEqual(self.sh.ready.call_args_list, [mock.call(alias="shopmac")] * 2)

    def test_setup_reruns_when_stale_or_failed(self):
        not_ready, owa_off = dict(READY, ready=False), dict(READY, accounts={"main": True, "owa": False})
        cases = {  # why: (what runs between the two dispatches, the second dispatch's ready() answers)
            "TTL passed": (lambda: self.now.__setitem__(0, self.now[0] + 3600), None),
            "ready() not ready": (None, [READY, not_ready]),
            "account false": (None, [READY, owa_off]),
            "fail() on that worker": (lambda: (self.sh.clone.configure_mock(return_value=(False, "")),
                                               self.assertIs(self.fresh()[0], False),
                                               self.assertNotIn("shopmac", self.serve.SHOP_SETUP_AT),
                                               self.sh.clone.configure_mock(return_value=(True, ""))), None),
            "failed setup": (lambda: (self.now.__setitem__(0, self.now[0] + 3600),
                                      self.sh.setup.configure_mock(return_value=dict(SETUP, gh="failed")),
                                      self.assertIs(self.fresh()[0], False),
                                      self.assertNotIn("shopmac", self.serve.SHOP_SETUP_AT),
                                      self.sh.setup.configure_mock(return_value=dict(SETUP))), None),
        }
        for why, (between, ready) in cases.items():
            with self.subTest(why):
                self.serve.SHOP_SETUP_AT.clear()
                self.sh.ready.side_effect, self.sh.ready.return_value = None, READY
                self.now = [1000.0]
                self.assertIs(self.fresh()[0], True)
                self.assertEqual(self.serve.SHOP_SETUP_AT, {"shopmac": 1000.0})
                if between:
                    between()
                costs = {"ready": (0, ready)} if ready else {}
                got = self.fresh(**costs)
                self.assertEqual(got[0], True, why)
                self.assertIn("setup", got[3], why)
                self.assertEqual(self.serve.SHOP_SETUP_AT, {"shopmac": self.now[0]}, "a setup that passed is remembered")

    def test_setup_failure_unchanged(self):
        self.now = [1000.0]
        self.sh.setup.return_value = dict(SETUP, **{"account owa": "not ready"})
        t0 = time.time()
        got = self.fresh()  # no SHOP_SETUP_AT entry, as right after a restart
        self.assertEqual(got, (False, "", "shop: mm: 043-a: setup failed on shopmac\n", ["ready", "md_sync", "setup"]))
        self.assertEqual(self.serve.SHOP_SETUP_AT, {})
        self.backed_off(t0)
        self.assertEqual(self.job(self.projects["mm"] / "scrum", "043-a")["stage"], "waiting")
        self.sh.setup.return_value = dict(SETUP)
        got = self.fresh()
        self.assertEqual(got[:2], (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n"))
        self.assertEqual(got[3], ["ready", "md_sync", "setup", "clone", "env_copy", "profile_copy", "start"],
                         "a setup that never passed runs in full")

    def test_refused_mark_kills_remote_session(self):
        def pause(*a, **kw):
            with self.board.locked_board(self.projects["mm"] / "scrum") as b:
                self.board.find(b, "043-a")["paused"] = True
            return 4242

        def run_here(*a, **kw):
            proc = mock.Mock()
            proc.poll.return_value = None
            self.serve.RUNS["mm/043-a"] = {"action": "start", "started": time.time(), "proc": proc, "log": "x"}
            return 4242

        for why, effect in (("paused meanwhile", pause), ("a local run started", run_here)):
            with self.subTest(why):
                self.serve.RUNS.clear()
                self.sh.reset_mock()
                self.sh.start.side_effect = effect
                root = self.project("mm", self.runall({"id": "043-a"}))
                got, out, err = self.tick()
                self.assertEqual((got, out), (False, ""))
                self.assertEqual(self.sh.run.call_args_list, [mock.call("kill 4242", 60, alias="shopmac")])
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertTrue(err.startswith("shop: mm: 043-a: "), err)
                job = self.job(root, "043-a")
                self.assertEqual(job["stage"], "spec")
                self.assertNotIn("shop", job)

    # --- criterion 7: a sleeping shop ---
    def test_unreachable_shop_skipped_silently(self):
        for name, state in (("asleep", {"ready": False, "up": False, "gh": False, "node": False, "claude": False,
                                        "accounts": {"main": False, "owa": False}}),
                            ("gh logged out", {"ready": False, "up": True, "gh": False, "node": True, "claude": True,
                                               "accounts": {"main": True, "owa": True}})):
            with self.subTest(name):
                self.sh.reset_mock()
                self.sh.ready.return_value = state
                root = self.project("mm", self.runall({"id": "043-a"}))
                before = (root / "board.json").read_bytes()
                self.assertEqual(self.tick(), (False, "", ""))
                self.assertEqual(self.calls(), ["ready"])
                self.assertEqual((root / "board.json").read_bytes(), before)
                self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
                self.assertEqual(self.serve.SHOP_RETRY_AT, {}, "not ready is no failure: no backoff")

    # --- criterion 8: dead shop sessions ---
    def test_dead_shop_session_requeued(self):
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"},
                                   {"id": PAR, "stage": "running", "lane": "bigboy", "children": ["051-k"]},
                                   {"id": "051-k", "stage": "cloud", "parent": PAR, "shop": "4343", "account": "main",
                                    "feature": "Kid work\n"}])
        self.sh.ended.side_effect = lambda project, job_id, pid, alias: "Working on it\nDone for now\n"
        with mock.patch.object(self.board, "gh_api", return_value=[]) as gh:
            self.assertEqual(self.cloud(project="Mm Shown"), "")
        # cmd_cloud_sync ran for real and found no PR; then one close lookup per aborted job, with nothing to close
        self.assertEqual([c.args[1:] for c in gh.call_args_list], [(self.board.CLOUD_PULLS,)] * 3)
        self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "050-x", 4242, alias="shopmac"),
                                                        mock.call("mm", "051-k", 4343, alias="shopmac")])
        for job_id in ("050-x", "051-k"):
            job = self.job(root, job_id)
            self.assertEqual((job["stage"], job["reason"]), ("aborted", "requeue: shop session ended without a PR"))
        backlog = (root / "backlog.md").read_text()
        self.assertIn("Fix the widget", backlog, "a parentless job's feature goes back on the backlog")
        self.assertNotIn("Kid work", backlog, "a BigBoy child is aborted without a requeue")
        self.assertFalse((self.owa / "limit_until").exists(), "no limit line: no account marked")

    def test_ended_asks_job_worker(self):
        self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa", "worker": "newmac"},
                            {"id": "051-y", "stage": "cloud", "shop": "4343", "account": "main"},
                            {"id": "052-z", "stage": "cloud"}])
        with mock.patch.object(self.board, "gh_api", return_value=[]):
            self.assertEqual(self.cloud(), "")
        self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "050-x", 4242, alias="newmac"),
                                                        mock.call("mm", "051-y", 4343, alias="shopmac")])

    def test_dead_session_usage_limit_noted(self):
        reset = int(time.time()) + 7200
        now = float(int(time.time()))
        cases = [("epoch reset, owa job", "owa", f"Working\nAPI Error: usage limit reached resets_at={reset}\n",
                  self.owa, reset),
                 ("no reset, job with no account", None, "Working\nYou've hit your limit\n", self.main, int(now) + 1800)]
        for why, account, tail, acct_dir, until in cases:
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                for d in (self.main, self.owa):
                    (d / "limit_until").unlink(missing_ok=True)
                job = {"id": "050-x", "stage": "cloud", "shop": "4242"}
                root = self.project("mm", [dict(job, account=account) if account else job])
                self.sh.ended.side_effect = lambda *a, **kw: tail
                with mock.patch.object(self.board, "gh_api", return_value=[]):
                    self.assertEqual(self.cloud(now=now), "")
                self.assertEqual((acct_dir / "limit_until").read_text(), f"{until}\n")
                got = self.job(root, "050-x")  # job 2135: a limit end is retried here once, not aborted
                self.assertEqual((got["stage"], got["reason"], got.get("runs_on"), got["queued_launch"]),
                                 ("spec", None, "main", {"action": "start", "prompt": "/trevskills-scrum start 050-x",
                                                         "stage": "spec"}))
                self.assertTrue(got.get("play_queued") and got.get("shopRetry"))
                self.assertFalse({"shop", "account", "worker"} & set(got), "no shop pid or account left")
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue")

    def test_shop_top_abort_cause_skips_parked(self):
        """Job 2135: a COOLDOWN_PARK job and a job on a cooled worker, each with a usage-limit tail, are never probed,
        so they are neither retried nor aborted; a job on a worker that is not cooled is retried in the same tick."""
        self.workers("shopmac 2 owa,main\nmac2 1 main\n")
        limit = "Working\nYou've hit your limit · resets 2am\n"
        root = self.project("mm", [
            {"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa", "worker": "shopmac",
             "reason": self.PARK},
            {"id": "051-y", "stage": "cloud", "shop": "4343", "account": "main", "worker": "mac2"},
            {"id": "052-z", "stage": "cloud", "shop": "4444", "account": "owa", "worker": "shopmac"}])
        self.sh.ended.side_effect = lambda *a, **kw: limit
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(self.base / "cooldown")):
            (self.base / "cooldown-mac2").write_text("")
            with mock.patch.object(self.board, "gh_api", return_value=[]):
                self.assertEqual(self.cloud(), "")
        self.assertEqual(self.sh.ended.call_args_list, [mock.call("mm", "052-z", 4444, alias="shopmac")])
        for job_id, pid, reason in (("050-x", "4242", self.PARK), ("051-y", "4343", None)):
            job = self.job(root, job_id)
            self.assertEqual((job["stage"], job["reason"], job["shop"], job.get("shopRetry"), job.get("runs_on")),
                             ("cloud", reason, pid, None, None), job_id)
        self.assertEqual(self.job(root, "052-z")["stage"], "spec", "the job that is not parked is retried")
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue")

    def test_shop_top_abort_cause_no_loop(self):
        """Job 2135: a Run-all child retried once after a usage-limit end that is sent to the shop again and ends on the
        limit again is aborted with SHOP_ENDED and requeued (no third dispatch); a BigBoy child's limit end keeps
        today's abort with no requeue."""
        limit = "Working\nYou've hit your limit · resets 2am\n"
        root = self.project("mm", self.runall({"id": "043-a"})[:1] + [
            {"id": "043-a", "stage": "cloud", "parent": PAR, "shop": "4242", "account": "owa", "worker": "shopmac"},
            {"id": "060-b", "stage": "running", "lane": "bigboy", "children": ["061-k"]},
            {"id": "061-k", "stage": "cloud", "parent": "060-b", "shop": "4343", "account": "main",
             "feature": "Kid work\n"}])
        self.sh.ended.side_effect = lambda *a, **kw: limit
        with mock.patch.object(self.board, "gh_api", return_value=[]):
            self.assertEqual(self.cloud(), "")
            kid = self.job(root, "043-a")
            self.assertEqual((kid["stage"], kid.get("runs_on")), ("waiting", "main"))
            self.assertTrue(kid.get("shopRetry"))
            big = self.job(root, "061-k")
            self.assertEqual((big["stage"], big["reason"]), ("aborted", "requeue: shop session ended without a PR"))
            self.assertNotIn("Kid work", (root / "backlog.md").read_text(), "a BigBoy child is never requeued")
            with self.board.locked_board(root) as b:  # sent to the shop again (a feature.md `Runs on: any` header)
                self.board.find(b, "043-a").update(stage="cloud", shop="4545", account="owa", worker="shopmac")
            self.serve.CLOUD_LAST.clear()
            self.serve.SHOP_PROBE_LAST.clear()
            self.assertEqual(self.cloud(), "")
        kid = self.job(root, "043-a")
        self.assertEqual((kid["stage"], kid["reason"]), ("aborted", "requeue: shop session ended without a PR"))
        self.assertIn("Fix the widget", (root / "backlog.md").read_text(), "the second limit end requeues it")

    def test_billing_refusal_retried_once(self):
        """Job 2144: a shop session that ended on Claude Code's subscription refusal (at a line start) is retried on this
        Mac once, like a usage limit; a second refusal, a BigBoy child, a prose quote or an on-purpose close aborts."""
        refusal = "Working\nClaude Code can't use your Claude subscription, usually because a payment is past due\n"

        def fresh(jobs, tail):
            self.serve.CLOUD_LAST.clear()
            self.serve.SHOP_PROBE_LAST.clear()
            for d in (self.main, self.owa):
                (d / "limit_until").unlink(missing_ok=True)
            self.sh.ended.side_effect = lambda *a, **kw: tail
            return self.project("mm", jobs)

        with mock.patch.object(self.board, "gh_api", return_value=[]):
            root = fresh([{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa", "worker": "shopmac"}],
                         refusal)
            self.assertEqual(self.cloud(), "")
            got = self.job(root, "050-x")
            self.assertEqual((got["stage"], got["reason"], got.get("runs_on"), got["queued_launch"]),
                             ("spec", None, "main", {"action": "start", "prompt": "/trevskills-scrum start 050-x",
                                                     "stage": "spec"}))
            self.assertTrue(got.get("play_queued") and got.get("shopRetry"))
            self.assertFalse({"shop", "account", "worker"} & set(got), "no shop pid, account or worker left")
            self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue")
            for d in (self.main, self.owa):
                self.assertFalse((d / "limit_until").exists(), "a refusal marks no account limited")

            with self.subTest("second refusal aborts"):
                root = fresh(self.runall({"id": "043-a"})[:1] + [
                    {"id": "043-a", "stage": "cloud", "parent": PAR, "shop": "4242", "account": "owa"}], refusal)
                self.assertEqual(self.cloud(), "")
                kid = self.job(root, "043-a")
                self.assertEqual((kid["stage"], kid.get("runs_on")), ("waiting", "main"))
                self.assertTrue(kid.get("shopRetry"))
                with self.board.locked_board(root) as b:  # sent to the shop again
                    self.board.find(b, "043-a").update(stage="cloud", shop="4545", account="owa", worker="shopmac")
                self.serve.CLOUD_LAST.clear()
                self.serve.SHOP_PROBE_LAST.clear()
                self.assertEqual(self.cloud(), "")
                kid = self.job(root, "043-a")
                self.assertEqual((kid["stage"], kid["reason"]), ("aborted", "requeue: shop session ended without a PR"))
                self.assertIn("Fix the widget", (root / "backlog.md").read_text(), "the second refusal requeues it")

            with self.subTest("bigboy child"):
                root = fresh([{"id": "060-b", "stage": "running", "lane": "bigboy", "children": ["061-k"]},
                              {"id": "061-k", "stage": "cloud", "parent": "060-b", "shop": "4343", "account": "main",
                               "feature": "Kid work\n"}], refusal)
                self.assertEqual(self.cloud(), "")
                big = self.job(root, "061-k")
                self.assertEqual((big["stage"], big["reason"], big.get("shopRetry")),
                                 ("aborted", "requeue: shop session ended without a PR", None))
                self.assertNotIn("Kid work", (root / "backlog.md").read_text(), "a BigBoy child is never requeued")

            with self.subTest("prose quote"):
                root = fresh([{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}],
                             "## Summary\nIt stopped because Claude Code can't use your Claude subscription.\n")
                self.assertEqual(self.cloud(), "")
                got = self.job(root, "050-x")
                self.assertEqual((got["stage"], got["reason"], got.get("shopRetry")),
                                 ("aborted", "requeue: shop session ended without a PR", None))
                self.assertIn("Fix the widget", (root / "backlog.md").read_text())

            with self.subTest("closed wins"):
                root = fresh([{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}],
                             refusal + "obsolete: the widget was removed\n")
                self.assertEqual(self.cloud(), "")
                got = self.job(root, "050-x")
                self.assertEqual((got["stage"], got["reason"], got.get("shopRetry")),
                                 ("aborted", "obsolete: the widget was removed", None))
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "an on-purpose close is no requeue")

    def test_usage_limit_skips_job_gone_after_sync(self):
        # job 1414 moved note_limit before the stage check; a job no longer on the board still names no account
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        self.sh.ended.side_effect = lambda *a, **kw: "Working\nYou've hit your limit\n"

        def sync(r, ended=()):
            with self.board.locked_board(r) as b:
                b["jobs"].clear()
            return {"moved": [], "arrived": [], "error": None}

        with mock.patch.object(self.board, "cmd_cloud_sync", side_effect=sync) as cs:
            self.assertEqual(self.cloud(), "")
        self.assertEqual(cs.call_args, mock.call(root, ended=["050-x"]))
        for d in (self.main, self.owa):
            self.assertFalse((d / "limit_until").exists(), d.name)

    def test_unreachable_shop_leaves_cloud_job(self):
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        self.sh.ended.return_value = None  # shop asleep, or the pid still runs claude
        with mock.patch.object(self.board, "gh_api", return_value=[]):
            self.assertEqual(self.cloud(), "")
        self.assertEqual(self.job(root, "050-x")["stage"], "cloud")
        self.serve.CLOUD_LAST.clear()
        self.sh.ended.return_value = "Session over\n"
        with mock.patch.object(self.board, "gh_api", side_effect=self.board.GhError("gh down")):
            self.assertEqual(self.cloud(), "cloud-sync: mm: gh down\n")
        self.assertEqual(self.job(root, "050-x")["stage"], "cloud", "a failed sync aborts nothing")

    def test_ended_session_syncs_before_the_poll_is_due(self):
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        self.sh.ended.return_value = None
        with mock.patch.object(self.board, "gh_api", return_value=[]):
            self.cloud(now=1000.0)  # first poll: due
            self.sh.ended.return_value = "Session over\n"
            self.cloud(now=1030.0)  # 30 s later: probe not yet due, nothing happens
            self.assertEqual(self.job(root, "050-x")["stage"], "cloud")
            self.cloud(now=1061.0)  # probe due, session ended: sync runs although CLOUD_EVERY has not passed
        self.assertEqual(self.job(root, "050-x")["stage"], "aborted")

    def test_merged_shop_job_not_aborted(self):
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        order = []

        def ended(*a, **kw):
            order.append("ended")
            return "Merged it\n"

        def sync(r, ended=()):
            order.append("sync")
            with self.board.locked_board(r) as b:
                self.board.find(b, "050-x").update(stage="done", pr="https://github.com/trevorwhecht/mm/pull/7")
            return {"moved": [{"id": "050-x", "state": "MERGED", "pr": "https://github.com/trevorwhecht/mm/pull/7",
                               "reason": None, "worktree": None, "artifacts": False}], "arrived": [], "error": None}

        self.sh.ended.side_effect = ended
        with mock.patch.object(self.board, "cmd_cloud_sync", side_effect=sync):
            self.assertEqual(self.cloud(), "")
        self.assertEqual(order, ["ended", "sync"])
        job = self.job(root, "050-x")
        self.assertEqual((job["stage"], job["reason"]), ("done", None))
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n")

    # --- job 990: an ended shop job's open unlabelled PR is closed, so the rerun opens no duplicate ---
    @staticmethod
    def pr(job_id, number, state="open", head_repo="trevorwhecht/mm", title=None, merged_at=None):
        """A REST PR for job_id on trevorwhecht/mm with no label."""
        return {"title": title or f"[scrum {job_id}] Fix the widget", "state": state, "number": number,
                "merged_at": merged_at, "labels": [], "html_url": f"https://github.com/trevorwhecht/mm/pull/{number}",
                "user": {"login": "bot"}, "body": "",
                "head": {"ref": f"scrum/{job_id}", "repo": {"full_name": head_repo}},
                "base": {"ref": "main", "repo": {"full_name": "trevorwhecht/mm"}}}

    @staticmethod
    def patches(gh):
        """The pulls/<n> PATCH endpoints gh_api was called with."""
        return [c.args[1] for c in gh.call_args_list if "-X" in c.args]

    def test_ended_shop_job_with_open_pr_brought_home(self):
        # job 1414: the ended session's own open PR is finished work: it comes home as a spec stall, never closed
        for why, tail in (("plain tail", "Opened the PR\n"), ("usage limit in the tail", "Working\nYou've hit your limit\n")):
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                (self.owa / "limit_until").unlink(missing_ok=True)
                root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"},
                                           {"id": PAR, "stage": "running", "lane": "bigboy", "children": ["051-k"]},
                                           {"id": "051-k", "stage": "cloud", "parent": PAR, "shop": "4343",
                                            "account": "owa", "feature": "Kid work\n"}])
                self.sh.ended.side_effect = lambda *a, **kw: tail
                prs = [self.pr("051-k", 12), self.pr("050-x", 11)]
                now = float(int(time.time()))
                with mock.patch.object(self.board, "gh_api", side_effect=lambda repo, ep, *f: {} if f else prs) as gh, \
                        mock.patch.object(self.board, "cloud_worktree", return_value="/wt") as wt, \
                        mock.patch.object(self.board, "artifacts_pushed", return_value=True) as ap:
                    self.assertEqual(self.cloud(now=now), "")  # cloud() asserts no cloud-home spawn
                repo = self.projects["mm"]
                self.assertEqual(wt.call_args_list, [mock.call(repo, "050-x", "scrum/050-x"),
                                                     mock.call(repo, "051-k", "scrum/051-k")])
                for job_id, n in (("050-x", 11), ("051-k", 12)):
                    job, url = self.job(root, job_id), f"https://github.com/trevorwhecht/mm/pull/{n}"
                    reason = f"stalled: shop session ended leaving PR {url} open; its branch scrum/{job_id} is home for the local pipeline"
                    self.assertEqual((job["stage"], job["stalled"], job["reason"], job["pr"], job["base"], job["worktree"],
                                      job["branch"]), ("spec", True, reason, url, "origin/main", "/wt", f"scrum/{job_id}"))
                    self.assertNotIn("shop", job)
                    self.assertNotIn("artifactsPending", job)
                    self.assertIsNone(job.get("lane"))
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue")
                self.assertEqual(self.patches(gh), [], "no PR closed")
                self.assertEqual(gh.call_count, 1, "only the sync's own read: no close lookup")
                ap.assert_not_called()
                if why == "plain tail":
                    self.assertFalse((self.owa / "limit_until").exists())
                else:  # the job left stage cloud, yet its session's limit line still marks the account
                    self.assertEqual((self.owa / "limit_until").read_text(),
                                     f"{int(now) + self.serve.AUTO_RESUME_EVERY}\n")

    def test_ended_shop_job_closes_only_own_open_pr(self):
        cases = [("closed", self.pr("050-x", 11, state="closed")),
                 ("merged", self.pr("050-x", 11, state="closed", merged_at="2026-11-18T00:00:00Z")),
                 ("another job id", self.pr("050-x", 11, title="[scrum 050-xy] Other")),
                 ("fork head", self.pr("050-x", 11, head_repo="someone/mm"))]
        for why, pr in cases:
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
                self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
                lists = iter([[], [pr]])  # the sync sees no PR; the close lookup sees this one
                with mock.patch.object(self.board, "gh_api",
                                       side_effect=lambda repo, ep, *f: {} if f else next(lists)) as gh:
                    self.assertEqual(self.cloud(), "")
                self.assertEqual(self.job(root, "050-x")["stage"], "aborted")
                self.assertEqual(gh.call_count, 2, "the sync's read and the close lookup")
                self.assertEqual(self.patches(gh), [])

    def test_merged_pr_any_head_spelling_is_done_not_aborted(self):
        merged = "2026-11-18T00:00:00Z"
        for why, ref, title in (("full head", "scrum/050-x", "[scrum 050-x] Fix"),
                                ("short head, short tag", "scrum/050", "[scrum 050] Fix"),
                                ("full head, no tag", "scrum/050-x", "Fix")):
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
                self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
                pr = self.pr("050-x", 11, state="closed", title=title, merged_at=merged)
                pr["head"]["ref"] = ref
                with mock.patch.object(self.board, "gh_api", side_effect=lambda repo, ep, *f: {} if f else [pr]), \
                        mock.patch.object(self.board, "merge_refusal", return_value=None), \
                        mock.patch.object(self.board, "artifacts_pushed", return_value=False):
                    self.assertEqual(self.cloud(), "")
                job = self.job(root, "050-x")
                self.assertEqual((job["stage"], job["pr"], job["reason"]),
                                 ("done", "https://github.com/trevorwhecht/mm/pull/11", None))

    def test_merged_fork_pr_still_shop_ended(self):
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
        pr = self.pr("050-x", 11, state="closed", head_repo="someone/mm", merged_at="2026-11-18T00:00:00Z")
        with mock.patch.object(self.board, "gh_api", side_effect=lambda repo, ep, *f: {} if f else [pr]), \
                mock.patch.object(self.board, "merge_refusal", return_value=None), \
                mock.patch.object(self.board, "artifacts_pushed", return_value=False):
            self.cloud()
        job = self.job(root, "050-x")
        self.assertEqual((job["stage"], job["reason"]), ("aborted", "requeue: shop session ended without a PR"))

    def test_pr_close_failure_keeps_abort(self):
        def list_fails(repo, ep, *f):  # the sync's read sees no PR (job 1414: an open one comes home); the lookup fails
            if list_fails.n:
                raise self.board.GhError("gh down")
            list_fails.n += 1
            return []

        def patch_fails(repo, ep, *f):  # the sync's read sees no PR; the lookup finds the open one, whose PATCH fails
            if f:
                raise self.board.GhError("HTTP 403")
            patch_fails.n += 1
            return [] if patch_fails.n == 1 else [self.pr("050-x", 11)]

        for why, fake, err in (("list", list_fails, "gh down"), ("patch", patch_fails, "HTTP 403")):
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                list_fails.n = patch_fails.n = 0
                root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
                self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
                with mock.patch.object(self.board, "gh_api", side_effect=fake):
                    self.assertEqual(self.cloud(), f"cloud-sync: mm: 050-x: PR close failed: {err}\n")
                job = self.job(root, "050-x")
                self.assertEqual((job["stage"], job["reason"]), ("aborted", "requeue: shop session ended without a PR"))

    # --- job 3137: a failed shop session or a timed-out dispatch step lowers the worker's limit ---
    def seed_limit(self, alias="shopmac", limit=3):
        """shop-limit.json (beside SCRUM_REGISTRY) holding `alias` at `limit`, last lowered long ago."""
        path = self.board.shop_limit_path()
        path.write_text(json.dumps({alias: {"limit": limit, "since": 1.0, "why": "seed", "at": 1.0, "peak": limit,
                                            "blocked": {}}}))
        return path

    def stored(self, alias="shopmac"):
        return json.loads(self.board.shop_limit_path().read_text()).get(alias, {})

    def cloud_out(self, **kw):
        """cloud(): (stderr, stdout)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            err = self.cloud(**kw)
        return err, out.getvalue()

    def test_unfinished_shop_session_lowers_the_limit(self):
        self.workers("shopmac 4 owa,main\nmac2 4 main\n")
        for why in ("abort", "brought home"):
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                self.seed_limit("mac2", 3)
                root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa",
                                           "worker": "mac2"}])
                self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
                prs = [self.pr("050-x", 11)] if why == "brought home" else []
                with mock.patch.object(self.board, "gh_api", side_effect=lambda repo, ep, *f: {} if f else prs), \
                        mock.patch.object(self.board, "cloud_worktree", return_value="/wt"), \
                        mock.patch.object(self.board, "artifacts_pushed", return_value=True):
                    err, out = self.cloud_out(project="mmproj")
                self.assertEqual(err, "")
                if why == "abort":
                    self.assertEqual(self.job(root, "050-x")["stage"], "aborted")
                else:
                    self.assertEqual(self.job(root, "050-x")["stage"], "spec")
                self.assertRegex(out, r"^shop limit: mac2 3 -> 2: lowered to 2: mmproj job 050-x ended unfinished\n$")
                state = self.stored("mac2")
                self.assertEqual((state["limit"], state["why"]), (2, "lowered to 2: mmproj job 050-x ended unfinished"))
                self.assertEqual(list(state["blocked"]), ["3"])
                with mock.patch.object(self.board, "gh_api", return_value=[]):
                    err, out = self.cloud_out(now=time.time() + 400)  # a later tick: the job is not stage cloud
                self.assertEqual((err, out, self.stored("mac2")["limit"]), ("", "", 2))

    def test_unfinished_job_without_a_worker_counts_against_the_default_alias(self):
        self.seed_limit("shopmac", 3)
        self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
        with mock.patch.object(self.board, "gh_api", return_value=[]):
            err, out = self.cloud_out()
        self.assertEqual(out, "shop limit: shopmac 3 -> 2: lowered to 2: mm job 050-x ended unfinished\n")

    # --- job 3264: a shop session that runs far past its usual stage times ---
    def crawl_job(self, hours, shop_at_hours=None, **extra):
        """A stage-cloud shop job on mac2 whose updatedAt and shop-at.txt are `hours` old; the crawl time is the 8 h cap
        (no past spans). Returns its root."""
        now = time.time()
        stamp = datetime.fromtimestamp(now - hours * 3600, timezone.utc).isoformat(timespec="seconds")
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "worker": "mac2",
                                    "updatedAt": stamp, **extra}])
        if shop_at_hours is not None:
            (root / "jobs" / "050-x" / "shop-at.txt").write_text(f"{now - shop_at_hours * 3600}\n")
        self.workers("shopmac 4 owa,main\nmac2 4 main\n")
        self.seed_limit("mac2", 3)
        self.sh.probe.return_value = {"up": True, "load": None, "tools": {}}
        self.serve.ETA_MEDIANS.clear()
        gh = mock.patch.object(self.board, "gh_api", return_value=[])  # the sync finds no PR
        gh.start()
        self.addCleanup(gh.stop)
        return root

    def test_crawling_shop_session_lowers_the_limit_once(self):
        root = self.crawl_job(9, 9)
        crawl = root / "jobs" / "050-x" / "shop-crawl.txt"
        err, out = self.cloud_out()
        self.assertEqual((err, out), ("", "shop limit: mac2 3 -> 2: lowered to 2: mm job 050-x crawling 9h\n"))
        self.assertEqual(crawl.read_text().strip(), "4242")
        self.assertEqual(self.stored("mac2")["limit"], 2)
        self.seed_limit("mac2", 3)
        self.serve.SHOP_PROBE_LAST.clear()
        err, out = self.cloud_out(now=time.time() + 400)  # a later probe, and a restarted serve.py reads the same file
        self.assertEqual((err, out, self.stored("mac2")["limit"]), ("", "", 3), "once per session")
        with self.board.locked_board(root) as b:  # resumed: a new pid, its own wait
            self.board.find(b, "050-x").update(shop="5555")
        self.serve.SHOP_PROBE_LAST.clear()
        err, out = self.cloud_out(now=time.time() + 800)
        self.assertEqual(out, "shop limit: mac2 3 -> 2: lowered to 2: mm job 050-x crawling 9h\n")
        self.assertEqual(crawl.read_text().strip(), "5555")

    def test_crawl_check_skips_and_never_breaks_the_tick(self):
        def run(label, **kw):
            with self.subTest(label):
                self.serve.CLOUD_LAST.clear()
                self.serve.SHOP_PROBE_LAST.clear()
                root = self.crawl_job(kw.pop("hours", 9), kw.pop("shop_at", 9), **kw.pop("extra", {}))
                setup = kw.pop("setup", None)
                if setup:
                    setup(root)
                err, out = self.cloud_out()
                self.assertNotIn("shop limit", out)
                self.assertEqual(self.stored("mac2")["limit"], 3)
                self.assertFalse((root / "jobs" / "050-x" / "shop-crawl.txt").exists())
                return err
        run("inside its crawl time", hours=7, shop_at=7)
        run("just resumed: old shop-at.txt, fresh updatedAt", hours=0, shop_at=20)
        run("no shop-at.txt", shop_at=None)
        run("unreadable shop-at.txt", setup=lambda r: (r / "jobs" / "050-x" / "shop-at.txt").write_text("soon\n"))
        run("parked", extra={"reason": self.board.COOLDOWN_PARK})
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(self.base / "cooldown")):  # a cooled worker is never probed
            (self.base / "cooldown-mac2").touch()
            run("cooled worker")
        (self.base / "cooldown-mac2").unlink()
        run("worker down", setup=lambda r: setattr(self.sh.probe, "return_value", {"up": False, "load": None, "tools": {}}))
        real = Path.write_text

        def refuse(path, *a, **kw):
            if path.name == "shop-crawl.txt":
                raise OSError("read-only")
            return real(path, *a, **kw)
        with mock.patch.object(Path, "write_text", refuse):
            run("shop-crawl.txt cannot be written")
        with self.subTest("an error in the check"):
            self.serve.CLOUD_LAST.clear()
            self.serve.SHOP_PROBE_LAST.clear()
            self.crawl_job(9, 9)
            self.sh.ended.side_effect = lambda *a, **kw: None
            with mock.patch.object(self.serve, "shop_crawl_check", side_effect=RuntimeError("boom")), \
                    mock.patch.object(self.board, "cmd_cloud_sync", wraps=self.board.cmd_cloud_sync) as sync:
                err, out = self.cloud_out()
            self.assertEqual(err.count("crawl check: boom"), 1)
            self.assertEqual(err.count("\n"), 1)
            sync.assert_called()  # the rest of cloud_tick ran

    def test_counted_crawl_is_not_counted_again_when_it_ends(self):
        for why in ("abort", "brought home"):
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                self.serve.SHOP_PROBE_LAST.clear()
                root = self.crawl_job(9, 9)
                self.sh.ended.side_effect = lambda *a, **kw: None
                self.cloud_out()
                self.assertEqual(self.stored("mac2")["limit"], 2)
                self.seed_limit("mac2", 3)
                self.serve.CLOUD_LAST.clear()
                self.serve.SHOP_PROBE_LAST.clear()
                self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
                prs = [self.pr("050-x", 11)] if why == "brought home" else []
                with mock.patch.object(self.board, "gh_api", side_effect=lambda repo, ep, *f: {} if f else prs), \
                        mock.patch.object(self.board, "cloud_worktree", return_value="/wt"), \
                        mock.patch.object(self.board, "artifacts_pushed", return_value=True):
                    err, out = self.cloud_out()
                self.assertEqual((err, out, self.stored("mac2")["limit"]), ("", "", 3))
                self.assertEqual(self.job(root, "050-x")["stage"], "aborted" if why == "abort" else "spec")
        with self.subTest("an uncounted session still lowers"):
            self.serve.CLOUD_LAST.clear()
            root = self.crawl_job(1, 1)
            self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
            with mock.patch.object(self.board, "gh_api", return_value=[]):
                err, out = self.cloud_out()
            self.assertIn("ended unfinished", out)

    def test_deliberate_and_account_ends_keep_the_limit(self):
        cases = [
            ("merged PR", "Done\n", [], {"sync": "done"}),
            ("needs-human PR", "Done\n", [], {"sync": "needs-human"}),
            ("usage limit", "Working\nYou've hit your limit\n", [], {}),
            ("subscription refusal", "Working\nClaude Code can't use your Claude subscription, usually because x\n", [], {}),
            ("brought home on a usage limit", "Working\nYou've hit your limit\n", [], {"sync": "spec"}),
            ("closed on purpose", "obsolete: nothing left to do\n", [], {}),
            ("requeue line", "Stopping\nrequeue: needs the main Mac\n\n", [], {}),
            ("still running", None, [], {}),
            ("parked", "Session over\n", [], {"reason": "parked for cool down; resumes when cool down ends"}),
        ]
        for why, tail, prs, extra in cases:
            with self.subTest(why):
                self.serve.CLOUD_LAST.clear()
                self.seed_limit("shopmac", 3)
                extra = dict(extra)
                stage = extra.pop("sync", None)
                self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa", **extra}])
                self.sh.ended.side_effect = lambda *a, **kw: tail

                def sync(r, ended=(), stage=stage):  # the sync moved it: a merged or needs-human PR
                    with self.board.locked_board(r) as b:
                        self.board.find(b, "050-x").update(stage=stage, pr="https://github.com/trevorwhecht/mm/pull/7",
                                                           **({"reason": "stalled: shop session ended leaving PR x open"}
                                                              if stage == "spec" else {}))
                    return {"moved": [], "arrived": [], "error": None}
                with mock.patch.object(self.board, "gh_api", side_effect=lambda repo, ep, *f: {} if f else prs), \
                        mock.patch.object(self.board, "cmd_cloud_sync", side_effect=sync if stage else self.board.cmd_cloud_sync):
                    err, out = self.cloud_out()
                self.assertNotIn("shop limit", out)
                self.assertEqual(self.stored()["limit"], 3)
        with self.subTest("abort raised SystemExit"):
            self.serve.CLOUD_LAST.clear()
            self.seed_limit("shopmac", 3)
            self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
            self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
            with mock.patch.object(self.board, "gh_api", return_value=[]), \
                    mock.patch.object(self.board, "_cloud_abort", side_effect=SystemExit("moved meanwhile")):
                err, out = self.cloud_out()
            self.assertIn("moved meanwhile", err)
            self.assertEqual((out, self.stored()["limit"]), ("", 3))

    def test_timed_out_dispatch_step_lowers_the_limit(self):
        self.workers("shopmac 4 owa,main\n")
        running = {"id": "049-r", "stage": "cloud", "shop": "1", "account": "owa", "worker": "shopmac",
                   "lane": "fast", "likely": ["src/a.py"]}
        shop = self.serve.shop
        old = dict(shop.TIMED_OUT)
        self.addCleanup(lambda: (shop.TIMED_OUT.clear(), shop.TIMED_OUT.update(old)))
        cases = [  # name, jobs, md_sync result, timeout stamped during the pass (None: none, "old": before it)
            ("timeout, job running", [running], "timeout", True),
            ("timeout, nothing running", [], "timeout", False),
            ("no timeout (refused)", [running], "plain", False),
            ("old timeout only", [running], "old", False),
        ]
        for why, jobs, how, lowered in cases:
            with self.subTest(why):
                self.clear_holds()
                self.seed_limit("shopmac", 3)
                root = self.project("mm", [*jobs, self.queued(likely=["src/b.py"])])
                shop.TIMED_OUT.clear()
                if how == "old":
                    shop.TIMED_OUT["shopmac"] = time.monotonic() - 50

                def md_sync(alias=None):
                    if how == "timeout":
                        shop.TIMED_OUT[alias] = time.monotonic()
                    return False
                self.sh.md_sync.side_effect = md_sync
                t0 = time.time()
                got, out, err = self.tick()
                self.assertFalse(got)
                self.assertEqual(err, "shop: mm: 050-q: md-sync failed on shopmac\n")
                self.backed_off(t0)  # the worker backoff is as before
                if lowered:
                    self.assertEqual(out, "shop limit: shopmac 3 -> 2: lowered to 2: mm job 050-q: md-sync timed out\n")
                    self.assertEqual(self.stored()["limit"], 2)
                else:
                    self.assertEqual((out, self.stored()["limit"]), ("", 3))
                self.assertEqual(self.job(root, "050-q")["stage"], "spec")
        self.sh.md_sync.side_effect = None

    def test_shop_over_limit_never_breaks_the_tick(self):
        self.workers("shopmac 4 owa,main\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.serve.shop_over_limit("ghost", "t")  # not in workers.txt
        self.assertIn("ghost", err.getvalue())
        self.assertFalse(self.board.shop_limit_path().exists())
        with mock.patch.dict(os.environ):  # unittest without SCRUM_REGISTRY: nothing written
            os.environ.pop("SCRUM_REGISTRY")
            with mock.patch.object(self.serve.shoplimit, "report") as rep:
                self.serve.shop_over_limit("shopmac", "t")
            rep.assert_not_called()
        # a failing write: cloud_tick still aborts and the pass goes on
        self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"},
                            {"id": "051-y", "stage": "cloud", "shop": "4243", "account": "owa"}])
        self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
        with mock.patch.object(self.board, "gh_api", return_value=[]), \
                mock.patch.object(self.serve.shoplimit, "report", side_effect=OSError("disk full")) as rep:
            cerr, out = self.cloud_out()
        self.assertEqual(rep.call_count, 2, "the second job is still handled")
        self.assertEqual(cerr.count("disk full"), 2)
        self.assertEqual(out, "")
        root = self.projects["mm"] / "scrum"
        self.assertEqual([self.job(root, i)["stage"] for i in ("050-x", "051-y")], ["aborted", "aborted"])
        # the same for a dispatch step
        self.clear_holds()
        self.project("mm", [{"id": "049-r", "stage": "cloud", "shop": "1", "account": "owa", "worker": "shopmac",
                             "lane": "fast", "likely": ["src/a.py"]}, self.queued(likely=["src/b.py"])])
        self.seed_limit("shopmac", 3)
        self.sh.md_sync.side_effect = lambda alias=None: (self.serve.shop.TIMED_OUT.__setitem__(alias, time.monotonic()), False)[1]
        self.addCleanup(self.serve.shop.TIMED_OUT.clear)
        with mock.patch.object(self.serve.shoplimit, "report", side_effect=OSError("disk full")):
            got, out, terr = self.tick()
        self.assertFalse(got)
        self.assertIn("md-sync failed on shopmac", terr)
        self.assertIn("disk full", terr)
        self.sh.md_sync.side_effect = None

    def test_no_close_when_abort_refused(self):
        root = self.project("mm", [{"id": "050-x", "stage": "cloud", "shop": "4242", "account": "owa"}])
        self.sh.ended.side_effect = lambda *a, **kw: "Session over\n"
        with mock.patch.object(self.board, "gh_api", return_value=[]) as gh, \
                mock.patch.object(self.board, "_cloud_abort",
                                  side_effect=SystemExit("job 050-x is done, not cloud; left alone")):
            self.assertEqual(self.cloud(), "cloud-sync: mm: 050-x: job 050-x is done, not cloud; left alone\n")
        self.assertEqual(gh.call_count, 1, "only the sync's own read")
        self.assertEqual(self.job(root, "050-x")["stage"], "cloud")

    # --- criterion 9: shop jobs hold their files ---
    def test_ready_shop_mode_claims_one_child(self):
        kids = ({"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                {"id": "044-b", "parallel": True, "likely": ["src/b.py"]})
        root = self.project("mm", self.runall(*kids))
        self.assertEqual(self.board.cmd_ready(root, PAR)["ready"], [], "free RAM 5%: a normal call claims nothing")
        self.assertEqual(self.board.cmd_ready(root, PAR, (), shop="044-b")["ready"], ["044-b"])
        self.assertEqual([self.job(root, k)["stage"] for k in ("043-a", "044-b")], ["waiting", "spec"])
        with self.subTest("nothing to claim leaves the parent"):
            root = self.project("mm", self.runall({"id": "043-a", "depends_on": ["044-b"]}, {"id": "044-b"}))
            parent = self.job(root, PAR)
            self.assertEqual(self.board.cmd_ready(root, PAR, (), shop="043-a")["ready"], [])
            self.assertEqual(self.job(root, PAR), parent)
        with self.subTest("the usage cap holds it"):
            ahead = int(time.time()) + 3600
            for d in (self.main, self.owa):
                (d / "limit_until").write_text(f"{ahead}\n")
            root = self.project("mm", self.runall({"id": "043-a"}))
            parent = self.job(root, PAR)
            self.assertEqual(self.board.cmd_ready(root, PAR, (), shop="043-a")["ready"], [])
            self.assertEqual(self.job(root, PAR), parent)
            self.assertEqual(self.job(root, "043-a")["stage"], "waiting")

    def test_ready_shop_mode_keeps_overlap(self):
        cases = {
            "sibling in build shares a file": (self.runall(
                {"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                {"id": "045-c", "stage": "build", "parallel": True, "likely": ["src/a.py"]}), []),
            "parallel: no runs alone": (self.runall(
                {"id": "043-a", "likely": ["src/a.py"]},
                {"id": "045-c", "stage": "build", "parallel": True, "likely": ["src/z.py"]}), []),
            "outside job in build shares a file": (self.runall(
                {"id": "043-a", "parallel": True, "likely": ["src/a.py"]})
                + [{"id": "060-o", "stage": "build", "likely": ["src/a.py"]}], []),
        }
        for why, (jobs, want) in cases.items():
            with self.subTest(why):
                root = self.project("mm", jobs)
                self.assertEqual(self.board.cmd_ready(root, PAR, (), shop="043-a")["ready"], want)
                self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
                # no live session holds it, so the idle claim's only= mode would take it: shop mode holds by stage
                with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"):
                    self.assertEqual(self.board.cmd_ready(root, PAR, (), only="043-a")["ready"], ["043-a"])

    def test_cloud_job_holds_files_in_idle_claim(self):
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room: the idle claim runs (setUp's env patch restores it)
        # 043-a has the fewest files, so it goes first unless a busy job holds src/a.py
        for stage, pick in (("cloud", "044-b"), ("done", "043-a")):
            with self.subTest(stage):
                self.serve.IDLE_SINCE.clear()
                root = self.project("mm", self.runall({"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                                                      {"id": "044-b", "parallel": True,
                                                       "likely": ["src/b.py", "src/c.py"]})
                                    + [{"id": "060-o", "stage": stage, "shop": "4242", "likely": ["src/a.py"]}])
                with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
                    self.assertIs(self.serve.idle_claim("mm", root, self.board.read_board(root)["jobs"]), True)
                self.assertEqual([c.args[2] for c in spawn.call_args_list], [pick])
                self.assertEqual(self.job(root, pick)["stage"], "spec")
        with self.subTest("only= mode: a stage-cloud sibling holds"):
            root = self.project("mm", self.runall({"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                                                  {"id": "045-c", "stage": "cloud", "parallel": True,
                                                   "likely": ["src/a.py"]}))
            self.assertEqual(self.board.cmd_ready(root, PAR, (), only="043-a")["ready"], [])
            self.assertEqual(self.job(root, "043-a")["stage"], "waiting")

    # --- job 989: a queued launch skips files a running or cloud job holds ---
    def holder(self, kind, likely=("src/a.py",)):
        """Job 060-o holding `likely`, busy as `kind` (live: a serve.py run; watched: review with a live session; cloud;
        done: not busy). Returns its board entry; a live holder is put in RUNS, a watched one in session_alive_fn."""
        stage = {"live": "build", "watched": "review", "cloud": "cloud", "done": "done"}[kind]
        if kind == "live":
            proc = mock.Mock()
            proc.poll.return_value = None
            self.serve.RUNS["mm/060-o"] = {"action": "start", "started": time.time(), "proc": proc, "log": "x"}
        if kind == "watched":
            alive = mock.patch.object(self.board, "session_alive_fn", return_value=lambda job: job["id"] == "060-o")
            alive.start()
            self.addCleanup(alive.stop)
        return {"id": "060-o", "stage": stage, **({"likely": list(likely)} if likely else {})}

    def assert_held(self, root, job_id="050-q"):
        job = self.job(root, job_id)
        self.assertEqual((job["stage"], job["queued_launch"]["action"]), ("spec", "start"))
        self.assertNotIn("shop", job)

    def test_queued_launch_overlapping_busy_job_not_sent(self):
        for kind in ("live", "watched", "cloud"):
            with self.subTest(kind):
                self.serve.RUNS.clear()
                self.sh.reset_mock()
                root = self.project("mm", [self.queued(likely=["src/a.py"]), self.holder(kind)])
                self.assertEqual(self.tick(), (False, "", ""))
                self.sh.start.assert_not_called()
                self.assert_held(root)
        with self.subTest("control: a done holder holds nothing"):
            self.serve.RUNS.clear()
            root = self.project("mm", [self.queued(likely=["src/a.py"]), self.holder("done")])
            self.assertIs(self.tick()[0], True)
            self.assertEqual(self.job(root, "050-q")["stage"], "cloud")

    def test_overlap_skips_to_next_pool_entry(self):
        root = self.project("mm", [self.queued("050-q", likely=["src/a.py"]), self.queued("051-r", likely=["src/b.py"]),
                                   self.holder("cloud")])
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 051-r: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual(self.job(root, "051-r")["stage"], "cloud")
        self.assert_held(root)

    def test_unreadable_files_wait_while_busy(self):
        cases = [("unreadable launch, busy holder", None, ["src/z.py"], "cloud", False),
                 ("unreadable launch, nothing busy", None, ["src/z.py"], "done", True),
                 ("busy holder with unreadable files", ["src/a.py"], None, "cloud", False)]
        for why, mine, theirs, kind, sent in cases:
            with self.subTest(why):
                self.sh.reset_mock()
                root = self.project("mm", [self.queued(**({"likely": mine} if mine else {})),
                                           self.holder(kind, theirs)])
                self.assertIs(self.tick()[0], sent)
                if sent:
                    self.assertEqual(self.job(root, "050-q")["stage"], "cloud")
                else:
                    self.sh.start.assert_not_called()
                    self.assert_held(root)

    def test_busy_files_and_heavy_skip_stamp_gates(self):
        """Job 1593: a launch the busy-files filter drops gets `shop_busy_files`, a heavy job a full-heavy worker skips
        gets `shop_heavy:<alias>`, each in queue-gates.txt and current-gates.json; a Runs-on-main job gets none, and
        a job the pool never held gets none."""
        gates = lambda root, j: (root / "jobs" / j / "queue-gates.txt").read_text() \
            if (root / "jobs" / j / "queue-gates.txt").exists() else None
        root = self.project("mm", [self.queued("050-q", likely=["src/a.py"]),
                                   self.queued("051-m", likely=["src/a.py"], runs_on="main"), self.holder("cloud")])
        self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual((gates(root, "050-q"), gates(root, "051-m")), ("shop_busy_files:060-o\n", None))
        self.assertEqual(sorted(json.loads((root / "jobs" / "050-q" / "current-gates.json").read_text())),
                         ["shop_busy_files:060-o"])
        with self.subTest("empty-file-set holder names itself"):
            root = self.project("mm", [self.queued("050-q", likely=["src/a.py"]), self.holder("cloud", None)])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(gates(root, "050-q"), "shop_busy_files:060-o\n")
        with self.subTest("two overlapping holders: the first is named"):
            second = {"id": "061-p", "stage": "cloud", "likely": ["src/a.py"]}
            root = self.project("mm", [self.queued("050-q", likely=["src/a.py"]), self.holder("cloud"), second])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(gates(root, "050-q"), "shop_busy_files:060-o\n")
        with self.subTest("empty pool: nothing is stamped"):
            root = self.project("mm", [self.holder("cloud")])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertFalse(list((root / "jobs").glob("*/queue-gates.txt")))
        with self.subTest("heavy skip"):
            self.two_live()
            self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
            running = {"id": "010-c", "stage": "cloud", "shop": "11", "worker": "shopmac", "account": "main",
                       "likely": ["src/z.py"]}
            root = self.project("mm", [*self.STARTED, running, self.queued("060-h", likely=["src/a.py"])])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(gates(root, "060-h"), "shop_heavy:shopmac\n")

    def test_no_launch_no_overlap_work(self):
        with mock.patch.object(self.serve, "busy_jobs", side_effect=AssertionError("overlap work")), \
                mock.patch.object(self.board, "machine_ok", side_effect=AssertionError("sensor read")):
            self.project("mm", [self.holder("cloud")])
            self.assertEqual(self.tick(), (False, "", ""), "no held job: no sensor read, no overlap work")
        with mock.patch.object(self.serve, "busy_jobs", side_effect=AssertionError("overlap work")):
            root = self.project("mm", self.runall({"id": "043-a", "parallel": True, "likely": ["src/b.py"]})
                                + [self.holder("cloud")])
            self.assertIs(self.tick()[0], True, "a child only: cmd_ready checks it, no busy list")
            self.assertEqual(self.job(root, "043-a")["stage"], "cloud")

    # --- job 1141: with nothing held, the shop claims new work the way auto-continue's `next` does ---
    def backlog(self, root, *lines, specs=None):
        """root's backlog.md with these open item lines; specs maps an item's text to its pre-written spec."""
        (root / "backlog.md").write_text("# Backlog\n" + "".join(f"- [ ] {line}\n" for line in lines))
        for text, spec in (specs or {}).items():
            path = self.board.spec_path(root, text)
            path.parent.mkdir(exist_ok=True)
            path.write_text(spec)

    def test_new_work_claimed_when_nothing_held(self):
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        flag = self.base / "cooldown"
        for why, env in (("this Mac's guard holds", {}), ("cool down", {"SCRUM_COOLDOWN": str(flag)})):
            with self.subTest(why):
                flag.write_text("")
                self.sh.reset_mock()
                self.serve.SHOP_SETUP_AT.clear()  # job 1464: each case dispatches first after a restart
                root = self.project("mm", [], AUTO)
                self.backlog(root, "Fix the gadget {p:3}", "Polish the knob {p:5}",
                             specs={"Polish the knob": SPEC, "Fix the gadget": SPEC.replace("a.py", "b.py").replace("# Spec", "# Spec\nLane: fast")})
                with mock.patch.dict(os.environ, env):
                    got, out, err = self.tick()
                self.assertEqual((got, out, err),
                                 (True, "shop: mm: 001-polish-the-knob: started on shopmac (pid 4242, account owa)\n", ""))
                self.assertEqual(self.calls(), ["ready", "md_sync", "setup", "clone", "env_copy", "profile_copy", "start"])
                self.assertEqual(self.sh.start.call_args.args[1:], (
                    "001-polish-the-knob", "/trevskills-scrum cloud-job 001-polish-the-knob Polish the knob\n\n\n"
                    "## Pre-written spec\n\n# Spec\n## Likely files\n- `src/a.py`\n", "owa"))
                job = self.job(root, "001-polish-the-knob")
                self.assertEqual((job["stage"], job["shop"], job["account"], job["worker"], job["started_by"]),
                                 ("cloud", "4242", "owa", "shopmac", "shop"))
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Fix the gadget {p:3}\n"
                                 "- [x] Polish the knob {p:5} → 001-polish-the-knob\n", "one claim per tick")
                self.assertEqual((root / "jobs" / "001-polish-the-knob" / "feature.md").read_text(), "Polish the knob\n")
        with self.subTest("the next tick claims the next item, then the worker is full"):
            self.assertEqual(self.tick(), (True, "shop: mm: 002-fix-the-gadget: started on shopmac (pid 4242, account owa)\n", ""))
            self.backlog(root, "Sand the lid")
            self.sh.reset_mock()
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.calls(), [], "two shop jobs run beside the quick slot: not even ready() is asked")
            self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Sand the lid\n")

    def test_held_work_goes_before_new_work(self):
        root = self.project("mm", self.runall({"id": "043-a"}), AUTO)
        self.backlog(root, "Polish the knob")
        self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Polish the knob\n")
        with self.subTest("a held child waiting on files still holds new work"):
            root = self.project("mm", self.runall({"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                                                  {"id": "045-c", "stage": "build", "parallel": True,
                                                   "likely": ["src/a.py"]}), AUTO)
            self.backlog(root, "Polish the knob")
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Polish the knob\n")
            self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        with self.subTest("held work the shop never takes does not hold new work"):
            root = self.project("mm", self.runall({"id": "043-a", "paused": True}), AUTO)
            self.backlog(root, "Polish the knob")
            self.assertEqual(self.tick(), (True, "shop: mm: 044-polish-the-knob: started on shopmac (pid 4242, account owa)\n", ""))
            self.assertEqual(self.job(root, "043-a")["stage"], "waiting")

    def test_new_work_follows_auto_continue_rules(self):
        def run_all():
            proc = mock.Mock()
            proc.poll.return_value = None
            self.serve.RUNS["mm/run-all"] = {"action": "run-all", "started": time.time(), "proc": proc, "log": "x"}

        cases = {  # why: (profile, backlog line, other board's jobs, setup)
            "no Auto continue line": ("# Project\n- Test: x\n", "Polish the knob", [], None),
            "its run-all session runs": (AUTO, "Polish the knob", [], run_all),
            "only a Human setup item": (AUTO, "Polish the knob {setup: buy a knob}", [], None),
        }
        for why, (profile, line, other, setup) in cases.items():
            with self.subTest(why):
                self.serve.RUNS.clear()
                self.sh.reset_mock()
                root = self.project("mm", [], profile)
                self.backlog(root, line)
                self.project("aa", other)
                if setup:
                    setup()
                before = [(root / f).read_bytes() for f in ("board.json", "backlog.md")]
                self.assertEqual(self.tick(), (False, "", ""))
                self.assertEqual(self.calls(), [])
                self.assertEqual([(root / f).read_bytes() for f in ("board.json", "backlog.md")], before)
        with self.subTest("control: the same board with none of them"):
            self.serve.RUNS.clear()
            root = self.project("mm", [], AUTO)
            self.backlog(root, "Polish the knob")
            self.project("aa", [])
            self.assertIs(self.tick()[0], True)

    def test_new_work_ignores_this_macs_queue_wait(self):
        """Job 1310: a job at `waiting: E2E queue` or Check queue on this Mac does not hold the shop's claim."""
        for reason in ("waiting: E2E queue (held)", "waiting: Check queue (held)"):
            with self.subTest(reason):
                self.serve.RUNS.clear()
                root = self.project("mm", [], AUTO)
                self.backlog(root, "Polish the knob")
                self.project("aa", [{"id": "010-x", "stage": "check", "reason": reason}])
                self.assertIs(self.tick()[0], True)
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [x] Polish the knob → 001-polish-the-knob\n")

    def test_new_work_skips_items_the_shop_never_takes(self):
        root = self.project("mm", [], AUTO)
        skipped = ["Lane: simple, fix the typo {p:5}", "Apply scrum/digests/012/proposals.json {p:5}",
                   "Tiny spec fix {p:5}", "Fix the mac thing. Runs on: main. {p:5}",
                   "Ask Trevor each gap one at a time {p:5}"]
        self.backlog(root, *skipped, "Fix the gadget {p:3}",
                     specs={"Tiny spec fix": "# Spec\nLane: simple\n\n## Likely files\n- `src/z.py`\n"})
        self.assertEqual(self.tick(), (True, "shop: mm: 001-fix-the-gadget: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n" + "".join(f"- [ ] {s}\n" for s in skipped)
                         + "- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n")
        self.sh.reset_mock()
        self.assertEqual(self.tick(), (False, "", ""), "only items the shop never takes are left")
        self.sh.start.assert_not_called()

    def pulse(self, guards, ago):
        """A pulse.log under self.base: one line a minute, `ago` seconds back to now, each with the guard text in `guards` (a str or None)."""
        path = self.base / "pulse.log"
        now = time.time()
        lines = [{"t": int(now - ago + 60 * i), "guard": g} for i, g in enumerate(guards)]
        path.write_text("".join(json.dumps(d) + "\n" for d in lines))
        env = mock.patch.dict(os.environ, SCRUM_PULSE=str(path))
        env.start()
        self.addCleanup(env.stop)

    def test_new_work_simple_item_waits_for_this_macs_hold(self):
        """Job 2691: a `Lane: simple` item is the shop's only once this Mac's guard has held its claim over SHOP_SIMPLE_HELD_SECS."""
        for name, ago, n, guard, taken in (("under", 300, 6, "CPU busy", False), ("over", 1200, 21, "CPU busy", True),
                                          ("cleared", 1200, 21, None, False)):
            with self.subTest(name):
                self.clear_holds()
                self.sh.reset_mock()
                self.sh.configure_mock(**{"clone.return_value": (True, ""), "start.return_value": 4242})
                self.pulse(["CPU busy"] * (n - 1) + [guard], ago)
                root = self.project("mm", [], AUTO)
                self.backlog(root, "Lane: simple, fix the typo {p:5}", "Fix the gadget {p:3}")
                got = self.tick()
                self.assertEqual(got[0], True)
                want = "- [x] Lane: simple, fix the typo {p:5} → 001-lane-simple-fix-the-typo\n- [ ] Fix the gadget {p:3}\n" if taken \
                    else "- [ ] Lane: simple, fix the typo {p:5}\n- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n"
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n" + want)

    def test_new_work_simple_item_goes_after_3_min_of_memory_hold(self):
        """Job 3276: a `Lane: simple` item is the shop's once the newest guard is a memory one and the unbroken run is over
        180 s; a CPU busy guard still needs over 900 s."""
        mem = "memory pressure warn (kernel level 2)"
        swap = "swap used 40.0% of RAM (> 25%)"
        for name, ago, n, guard, taken in (("memory pressure, 240 s", 240, 5, mem, True),
                                          ("swap, 240 s", 240, 5, swap, True),
                                          ("memory pressure, 120 s", 120, 3, mem, False),
                                          ("swap, 170 s", 170, 3, swap, False),
                                          ("CPU busy, 240 s", 240, 5, "CPU busy", False)):
            with self.subTest(name):
                self.clear_holds()
                self.sh.reset_mock()
                self.sh.configure_mock(**{"clone.return_value": (True, ""), "start.return_value": 4242})
                self.pulse([guard] * n, ago)
                root = self.project("mm", [], AUTO)
                self.backlog(root, "Lane: simple, fix the typo {p:5}", "Fix the gadget {p:3}")
                self.assertEqual(self.tick()[0], True)
                want = "- [x] Lane: simple, fix the typo {p:5} → 001-lane-simple-fix-the-typo\n- [ ] Fix the gadget {p:3}\n" if taken \
                    else "- [ ] Lane: simple, fix the typo {p:5}\n- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n"
                self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n" + want)

    def test_new_work_legacy_lilguy_item_waits_like_simple(self):
        """Job 2976: a `Lane: lilguy` item written before the rename waits on this Mac's hold as a `Lane: simple` one does."""
        self.pulse(["CPU busy"] * 5 + ["CPU busy"], 300)
        root = self.project("mm", [], AUTO)
        self.backlog(root, "Lane: lilguy, fix the typo {p:5}", "Fix the gadget {p:3}")
        self.assertEqual(self.tick()[0], True)
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Lane: lilguy, fix the typo {p:5}\n"
                         "- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n")

    def test_task_lane_stays_home(self):
        """Job 2976: a `Lane: task.` (Lilguy lane) item never goes to the shop, even once this Mac's hold lets simple items go."""
        self.pulse(["CPU busy"] * 21, 1200)
        root = self.project("mm", [], AUTO)
        self.backlog(root, "Lane: task. text Nick that the order is ready {p:5}", "Fix the gadget {p:3}")
        self.assertEqual(self.tick()[0], True)
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Lane: task. text Nick that the order is ready {p:5}\n"
                         "- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n")

    def test_task_lane_in_spec_only_stays_home(self):
        """Job 2976 round 1: an item whose pre-written spec alone pins `Lane: task` stays home too."""
        self.pulse(["CPU busy"] * 21, 1200)
        root = self.project("mm", [], AUTO)
        self.backlog(root, "Text Nick that the order is ready {p:5}", "Fix the gadget {p:3}",
                     specs={"Text Nick that the order is ready": "# Text Nick\nLane: task\n\n## Likely files\n- none\n"})
        self.assertEqual(self.tick()[0], True)
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [ ] Text Nick that the order is ready {p:5}\n"
                         "- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n")

    def test_new_work_non_simple_item_unchanged_by_long_hold(self):
        self.pulse(["CPU busy"] * 21, 1200)
        root = self.project("mm", [], AUTO)
        self.backlog(root, "Fix the gadget {p:3}")
        self.assertEqual(self.tick()[1], "shop: mm: 001-fix-the-gadget: started on shopmac (pid 4242, account owa)\n")

    def test_new_work_skips_items_overlapping_busy_jobs(self):
        root = self.project("mm", [self.holder("cloud")], AUTO)  # 060-o holds src/a.py
        held = ["Touch a {p:5}", "Touch `src/a.py` again {p:4}", "Vague fix {p:4}"]
        self.backlog(root, *held, "Touch b {p:3}", specs={"Touch a": SPEC, "Touch b": SPEC.replace("a.py", "b.py")})
        self.assertEqual(self.tick(), (True, "shop: mm: 061-touch-b: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n" + "".join(f"- [ ] {s}\n" for s in held)
                         + "- [x] Touch b {p:3} → 061-touch-b\n")
        with self.subTest("control: nothing busy, the top item goes"):
            root = self.project("mm", [self.holder("done")], AUTO)
            self.backlog(root, *held, specs={"Touch a": SPEC})
            self.assertEqual(self.tick()[1], "shop: mm: 061-touch-a: started on shopmac (pid 4242, account owa)\n")

    def test_failed_new_work_dispatch_becomes_held_launch(self):
        for fn, value, step in (("clone", (False, ""), "clone"), ("start", None, "start")):
            with self.subTest(step):
                self.clear_holds()
                self.sh.reset_mock()
                self.sh.configure_mock(**{"clone.return_value": (True, ""), "start.return_value": 4242})
                getattr(self.sh, fn).return_value = value
                root = self.project("mm", [], AUTO)
                self.backlog(root, "Polish the knob")
                self.assertEqual(self.tick(), (False, "", f"shop: mm: 001-polish-the-knob: {step} failed on shopmac\n"))
                job = self.job(root, "001-polish-the-knob")
                self.assertEqual((job["stage"], job["queued_launch"]),
                                 ("spec", {"action": "start", "prompt": "/trevskills-scrum start 001-polish-the-knob",
                                           "stage": "spec"}))
                self.assertTrue(job["play_queued"])
                self.assertNotIn("shop", job)
                self.assertEqual((root / "backlog.md").read_text(),
                                 "# Backlog\n- [x] Polish the knob → 001-polish-the-knob\n", "the claim is kept")
                self.assertEqual([j["id"] for j in self.serve.held_work("mm", self.board.read_board(root)["jobs"])],
                                 ["001-polish-the-knob"])
                self.clear_holds()  # the backoff is over: the shop sends it as held work
                self.sh.configure_mock(**{"clone.return_value": (True, ""), "start.return_value": 4242})
                self.assertEqual(self.tick(), (True, "shop: mm: 001-polish-the-knob: started on shopmac (pid 4242, account owa)\n", ""))
                job = self.job(root, "001-polish-the-knob")
                self.assertEqual(job["stage"], "cloud")
                self.assertNotIn("queued_launch", job)

    # --- job 1155: the Runs on tag and shop-room.json ---
    def room_file(self):
        return json.loads((self.base / "shop-room.json").read_text())

    def test_shop_room_file_lists_workers_with_room(self):
        self.workers("shopmac 2 owa,main\nnewmac 1 main\nthird 1 owa\n")
        self.sh.ready.side_effect = lambda alias: dict(READY, ready=False) if alias == "third" else READY
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main"}])  # shopmac: 1 of 2
        t0 = time.time()
        self.serve.write_shop_room()
        room = self.room_file()
        self.assertEqual(room["workers"], ["newmac"], "job 3106: shopmac's one free slot is a quick job's")
        self.assertTrue(t0 <= room["at"] <= time.time())
        self.assertEqual(self.sh.ready.call_args_list, [mock.call(alias=a) for a in ("newmac", "third")])
        self.assertEqual(self.calls(), ["ready"] * 2, "no ssh beyond shop.ready's cached answer")
        self.assertEqual(sorted(p.name for p in self.base.iterdir() if p.name.startswith("shop-room")), ["shop-room.json"])
        self.assertTrue(self.board.shop_room(self.project("mm", self.runall({"id": "043-a"}))))

    def test_shop_room_file_empty_when_down_full_or_backoff(self):
        self.workers("shopmac 2 owa,main\nnewmac 1 main\nthird 1 owa\nfourth 1 owa\n")
        self.project("aa", [{"id": "010-x", "stage": "cloud", "shop": "11", "account": "main"},  # shopmac full
                            {"id": "011-x", "stage": "cloud", "shop": "12", "account": "owa"}])
        self.serve.SHOP_RETRY_AT["newmac"] = time.time() + 600  # backed off
        self.sh.ready.side_effect = lambda alias: dict(READY, ready=False) if alias == "third" \
            else dict(READY, accounts={"main": True, "owa": False})  # third down; fourth lists only owa, not ready
        self.serve.write_shop_room()
        self.assertEqual(self.room_file()["workers"], [])
        self.assertEqual(self.sh.ready.call_args_list, [mock.call(alias="third"), mock.call(alias="fourth")],
                         "a full or backed-off worker is not probed")
        self.assertFalse(self.board.shop_room(self.project("mm", self.runall({"id": "043-a"}))))
        with self.subTest("under unittest with the registry not moved, nothing is written"):
            (self.base / "shop-room.json").unlink()
            with mock.patch.dict(os.environ), \
                    mock.patch.object(self.board, "registry_path", return_value=self.base / "projects.json"):
                del os.environ["SCRUM_REGISTRY"]
                self.serve.write_shop_room()
            self.assertFalse((self.base / "shop-room.json").exists())

    def test_shop_room_empty_and_silent_on_a_bad_board(self):
        """A bad board.json hides that board's shop jobs, so the file says no room (cmd_ready claims here) instead of
        raising; the watchdog's per-project loop reports that board."""
        self.workers("shopmac 2 owa,main\n")
        self.project("aa", [])
        (self.base / "shop-room.json").write_text('{"at": %d, "workers": ["shopmac"]}' % time.time())
        (self.project("bb", []) / "board.json").write_text("{not json")
        with mock.patch("sys.stderr", new=io.StringIO()) as err:
            self.serve.write_shop_room()
        self.assertEqual(self.room_file()["workers"], [])
        self.assertEqual(err.getvalue(), "")

    def test_shop_room_rewritten_after_dispatch(self):
        self.workers("shopmac 1 owa,main\n")
        root = self.project("mm", self.runall({"id": "043-a"}))
        seen, real = [], self.serve.write_shop_room

        def write():
            real()
            seen.append((self.room_file()["workers"], self.job(root, "043-a")["stage"]))

        with mock.patch.object(self.serve, "write_shop_room", side_effect=write), \
                mock.patch.object(self.serve, "cloud_tick"), mock.patch.object(self.serve, "prune_worktrees"), \
                mock.patch.object(self.serve, "actions_alert", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.serve.watchdog_tick()
            for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
            self.join_shop_ticks()
        self.assertEqual(seen, [(["shopmac"], "waiting"), ([], "cloud")],
                         "once before the project loop, again after the dispatch filled shopmac")
        self.assertEqual(self.job(root, "043-a")["worker"], "shopmac")

    def test_shop_room_writes_from_two_threads_never_collide(self):
        """Job 1794: write_shop_room runs on the watchdog thread and on shop_tick_bg's thread. One at a time, so no
        writer loses its temp file to another's os.replace and the file is always whole."""
        self.workers("shopmac 2 owa,main\n")
        self.project("mm", [])
        errors = []

        def writes():
            try:
                for _ in range(50):
                    self.serve.write_shop_room()
            except Exception as e:  # noqa: BLE001 - any error a collision raises fails the test below
                errors.append(e)

        threads = [threading.Thread(target=writes) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(self.room_file()["workers"], ["shopmac"])
        self.assertEqual(sorted(p.name for p in self.base.iterdir() if p.name.startswith("shop-room")), ["shop-room.json"])

    def test_only_the_room_file_write_holds_the_shop_worker_lock(self):
        """Job 1801: write_shop_room's file write runs under SHOP_WORKER_LOCK; no shop_worker reading does, so a shop
        thread probing ssh never makes the watchdog thread wait, and write_shop_room leaves SHOP_WHY alone."""
        self.workers("shopmac 1 owa,main\n")
        root = self.project("mm", self.runall({"id": "043-a"}))
        held, real = [], os.replace
        self.sh.ready.side_effect = lambda alias: (held.append(("ready", self.serve.SHOP_WORKER_LOCK.locked())), READY)[1]

        def replace(src, dst):
            if Path(dst).name == "shop-room.json":
                held.append(("replace", self.serve.SHOP_WORKER_LOCK.locked()))
            return real(src, dst)

        self.serve.SHOP_WHY.clear()
        with mock.patch.object(self.serve.os, "replace", side_effect=replace):
            self.serve.write_shop_room()
        self.assertEqual(held, [("ready", False), ("replace", True)])
        self.assertEqual(self.serve.SHOP_WHY, {})
        held.clear()
        self.assertEqual(self.tick()[0], True)
        self.assertEqual(held, [("ready", False)], "shop_tick's own shop_worker reading")
        self.assertEqual(self.job(root, "043-a")["stage"], "cloud")
        self.assertFalse(self.serve.SHOP_WORKER_LOCK.locked())

    def test_runall_any_child_goes_to_shop(self):
        root = self.project("mm", self.runall({"id": "043-a", "parallel": True, "likely": ["src/a.py"]},
                                              {"id": "044-b", "parallel": True, "likely": ["src/b.py"],
                                               "feature": "Separate the art in PhotoCraft\n"}))
        self.serve.write_shop_room()
        with mock.patch.object(self.board, "ram_room", return_value=5), \
                mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"):  # this Mac has room too
            self.assertEqual(self.board.cmd_ready(root, PAR)["ready"], ["044-b"], "the main child is claimed here")
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        self.assertIn("shop_first_since", self.job(root, "043-a"))
        self.assertEqual(self.tick(), (True, "shop: mm: 043-a: started on shopmac (pid 4242, account owa)\n", ""))
        job = self.job(root, "043-a")
        self.assertEqual((job["stage"], job["runs_on"], job["worker"]), ("cloud", "any", "shopmac"))
        self.assertIn("shop_first_since", job)

    def test_shop_failed_claim_not_started_here_during_cooldown(self):
        """Job 1994 bug 1b (messageManager job 222): shop_tick claims a backlog line for the shop, the clone there fails,
        and fail() leaves it a queued `start` launch (hold_start). While this Mac cools down launch_queued skips it and
        it stays queued; once the flag is gone it starts here. Trevor's own queued launch still starts while cooling."""
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room (setUp's env patch restores it)
        root = self.project("mm", [], profile=AUTO)
        (root / "backlog.md").write_text("# Backlog\n- [ ] Fix the quote picker\n")
        self.sh.clone.return_value = (False, "local edits")
        self.assertIs(self.tick()[0], False)
        job_id = next(j["id"] for j in self.board.read_board(root)["jobs"])
        job = self.job(root, job_id)
        self.assertEqual((job["stage"], job["started_by"], job["queued_launch"]["action"]), ("spec", "shop", "start"))
        flag = self.base / "cooldown"
        flag.write_text("")
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)), \
                mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
            jobs = self.board.read_board(root)["jobs"]
            self.assertEqual(self.serve.launch_queued("mm", root, self.job(root, job_id), jobs), "skip")
            self.assertIs(self.serve.play_queue_tick("mm", root, jobs), False)
            self.assertEqual(spawn.call_args_list, [], "no session starts on this Mac while it cools down")
            self.assertEqual(self.job(root, job_id)["queued_launch"]["action"], "start", "it stays queued")
            for extra in ({"play_queued_manual": True}, {"started_by": "hand"}):  # Trevor queued it: his bypass
                with self.subTest(extra=extra):
                    live = {**self.job(root, job_id), **extra}
                    self.assertEqual(self.serve.launch_queued("mm", root, live, jobs), "started")
            self.assertEqual([c.args[2] for c in spawn.call_args_list], [job_id, job_id])
            spawn.reset_mock()
            flag.unlink()
            self.assertIs(self.serve.play_queue_tick("mm", root, self.board.read_board(root)["jobs"]), True)
            self.assertEqual([c.args[2:4] for c in spawn.call_args_list], [(job_id, "start")], "flag gone: it starts")

    def test_queued_start_of_shop_job_stays_queued_locally(self):
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room (setUp's env patch restores it)
        shop_job = self.queued("050-q", feature="Runs on: shop\n\nFix the widget\n")
        root = self.project("mm", [shop_job, self.queued("051-r")])
        with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
            self.assertIs(self.serve.play_queue_tick("mm", root, self.board.read_board(root)["jobs"]), True)
        self.assertEqual([c.args[2] for c in spawn.call_args_list], ["051-r"], "only the untagged launch starts here")
        self.assert_held(root)
        self.assertTrue(self.job(root, "050-q")["play_queued"])
        root = self.project("mm", [shop_job] + self.runall({"id": "043-a", "feature": "Runs on: shop\n"}))
        with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
            self.assertIs(self.serve.idle_claim("mm", root, self.board.read_board(root)["jobs"]), False)
        spawn.assert_not_called()
        self.assert_held(root)
        self.assertEqual(self.job(root, "043-a")["stage"], "waiting")
        with self.subTest("control: an untagged queued start goes"):
            self.serve.IDLE_SINCE.clear()
            root = self.project("mm", [self.queued("051-r")])
            with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
                self.assertIs(self.serve.idle_claim("mm", root, self.board.read_board(root)["jobs"]), True)
            self.assertEqual([c.args[2] for c in spawn.call_args_list], ["051-r"])

    def test_start_now_on_queued_shop_job_stays_queued(self):
        os.environ["SCRUM_FREE_RAM"] = "100"  # this Mac has room (setUp's env patch restores it)

        def click(job):
            root = self.project("mm", [job])
            with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn:
                got = self.serve.Handler.route(None, "mm", root, "/jobs/050-q/resume", {"manual": True})
            return root, got, spawn

        root, got, spawn = click(self.queued("050-q", feature="Runs on: shop\n\nFix the widget\n"))
        spawn.assert_not_called()
        self.assertEqual(got, (202, {"id": "050-q", "action": "resume", "queued": True,
                                     "message": self.serve.PLAY_QUEUED}))
        job = self.job(root, "050-q")
        self.assertEqual((job["stage"], job["play_queued"], job["queued_launch"]),
                         ("spec", True, {"action": "start", "prompt": "/trevskills-scrum start 050-q", "stage": "spec"}))
        for feature in ("Runs on: any\n\nFix the widget\n", "Runs on: main\n\nFix the widget\n", FEATURE):
            with self.subTest(feature=feature):
                _, got, spawn = click(self.queued("050-q", feature=feature))
                self.assertEqual(got, (202, {"id": "050-q", "action": "resume"}))
                self.assertEqual([(c.args[2:4], c.kwargs) for c in spawn.call_args_list],
                                 [(("050-q", "start"), {"manual": True})])
        with self.subTest("a queued resume launch of a shop job is not blocked"):
            _, got, spawn = click(self.queued("050-q", action="resume", feature="Runs on: shop\n\nFix the widget\n"))
            self.assertEqual(got, (202, {"id": "050-q", "action": "resume"}))
            self.assertEqual([(c.args[2:4], c.kwargs) for c in spawn.call_args_list],
                             [(("050-q", "resume"), {"manual": True})])

    def test_shop_job_dispatched_when_room(self):
        root = self.project("mm", [self.queued("050-q", feature="Runs on: shop\n\nFix the widget\n")])
        self.assertEqual(self.tick(), (True, "shop: mm: 050-q: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual((self.job(root, "050-q")["stage"], self.job(root, "050-q")["runs_on"]), ("cloud", "shop"))

    def test_main_job_never_dispatched(self):
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the second slot is a quick job's
        root = self.project("mm", self.runall({"id": "043-a", "feature": "Runs on: main\n\nFix the widget\n"},
                                              {"id": "044-b", "feature": "Separate the art in PhotoCraft\n"},
                                              {"id": "045-c"})
                            + [self.queued("040-q", feature="Tell them by iMessage\n")])
        self.assertEqual(self.tick(), (True, "shop: mm: 045-c: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual(self.sh.start.call_count, 1)
        self.assertNotIn("PhotoCraft", self.sh.start.call_args.args[2])
        self.assertEqual({j: self.job(root, j).get("runs_on") for j in ("040-q", "043-a", "044-b", "045-c")},
                         {"040-q": "main", "043-a": "main", "044-b": "main", "045-c": "any"})
        self.assertEqual([self.job(root, j)["stage"] for j in ("043-a", "044-b")], ["waiting", "waiting"])
        self.assert_held(root, "040-q")
        with self.subTest("a pool of main jobs only sends nothing"):
            self.sh.reset_mock()
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.calls(), ["ready"])
            self.assertEqual(self.serve.SHOP_RETRY_AT, {})

    def test_new_work_skips_item_naming_main_only_term(self):
        root = self.project("mm", [], AUTO)
        skipped = ["Separate the art in PhotoCraft {p:5}", "Tidy the copy {p:5}"]
        self.backlog(root, *skipped, "Fix the gadget {p:3}",
                     specs={"Tidy the copy": "# Spec\nSend it by iMessage.\n\n## Likely files\n- `src/z.py`\n"})
        inside, asked, real = [], [], self.board.cmd_next

        def cmd_next(*a, **kw):
            inside.append(True)
            try:
                return real(*a, **kw)
            finally:
                inside.pop()

        with mock.patch.object(self.board, "cmd_next", side_effect=cmd_next), \
                mock.patch.object(self.board, "jev_main_only", side_effect=lambda *a: asked.append(bool(inside))):
            self.assertEqual(self.tick(), (True, "shop: mm: 001-fix-the-gadget: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual(asked, [False], "Jev asked once, after the claim, never under cmd_next's lock")
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n" + "".join(f"- [ ] {s}\n" for s in skipped)
                         + "- [x] Fix the gadget {p:3} → 001-fix-the-gadget\n")

    def test_fresh_claim_tagged_main_stays_local_without_backoff(self):
        root = self.project("mm", [], AUTO)
        self.backlog(root, "Polish the knob")
        with mock.patch.object(self.board, "jev_main_only", return_value=True):  # Jev: it needs this Mac
            self.assertEqual(self.tick(), (False, "", ""))
        self.assertEqual(self.calls(), ["ready"], "no shop step")
        self.assertEqual(self.serve.SHOP_RETRY_AT, {})
        job = self.job(root, "001-polish-the-knob")
        self.assertEqual((job["stage"], job["runs_on"], job["queued_launch"]),
                         ("spec", "main", {"action": "start", "prompt": "/trevskills-scrum start 001-polish-the-knob",
                                           "stage": "spec"}))
        self.assertTrue(job["play_queued"])
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n- [x] Polish the knob → 001-polish-the-knob\n")
        self.sh.reset_mock()
        self.assertEqual(self.tick(), (False, "", ""), "the held main job is never sent")
        self.sh.start.assert_not_called()

    def test_board_with_activity_runs_on_fields(self):
        root = self.project("mm", self.runall({"id": "043-a", "feature": "Runs on: shop\n\nFix the widget\n"},
                                              {"id": "044-b", "runs_on": "main"}, {"id": "045-c"},
                                              {"id": "046-d", "stage": "cloud", "shop": "11", "runs_on": "shop"})
                            + [self.queued("050-q", feature="Runs on: shop\n"),
                               self.queued("051-r", action="approve", runs_on="shop"),
                               {"id": "060-x", "stage": "done", "runs_on": "any"}])
        data = self.serve.board_with_activity(root, "mm")
        self.assertEqual({j["id"]: (j.get("runsOn"), j.get("shopWait")) for j in data["jobs"]},
                         {PAR: (None, None), "043-a": ("shop", True), "044-b": ("main", None), "045-c": (None, None),
                          "046-d": ("shop", None), "050-q": ("shop", True), "051-r": ("shop", None),
                          "060-x": ("any", None)})

    # --- job 1314: this Mac's heavy cap and the shop worker's heavy limit ---
    STARTED = [{"id": "001-a", "stage": "build", "likely": ["src/started-a.py"]},
               {"id": "002-b", "stage": "check", "likely": ["src/started-b.py"]}]  # two started heavy jobs: this Mac is at its cap
    # (job 2689: their session is alive, so their files are busy: known ones keep every other launch from being held)

    def two_live(self):
        """Jobs 1381, 2689: heavy_count counts heavy jobs with a live session; both STARTED jobs have one."""
        live = mock.patch.object(self.board, "session_alive_fn", return_value=lambda job: job["id"] in ("001-a", "002-b"))
        live.start()
        self.addCleanup(live.stop)

    def test_heavy_cap_shop_sends_heavy_before_fast(self):
        """At this Mac's cap shop_tick sends a heavy held job before a fast one; below it, fast goes first."""
        self.two_live()
        for name, started, want in (("at the cap", self.STARTED, "060-h"), ("below the cap", self.STARTED[:1], "070-f")):
            with self.subTest(name):
                self.sh.reset_mock()
                root = self.project("mm", [*started, self.queued("060-h", likely=["src/a.py"]),
                                           self.queued("070-f", lane="fast", likely=["src/b.py"])])
                got, out, err = self.tick()
                self.assertEqual((got, out, err), (True, f"shop: mm: {want}: started on shopmac (pid 4242, account owa)\n", ""))
                self.assertEqual(self.job(root, want)["stage"], "cloud")

    def test_held_simple_job_goes_before_older_fast_job(self):
        """A simple job shop_excluded let through (board lane simple, as a stand-in) is sent before an older fast one."""
        root = self.project("mm", [self.queued("050-f", lane="fast", likely=["src/b.py"]),
                                   self.queued("060-l", lane="simple", likely=["src/a.py"])])
        with mock.patch.object(self.board, "shop_excluded", return_value=False):
            got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 060-l: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual(self.job(root, "050-f")["stage"], "spec")

    def test_heavy_cap_worker_with_heavy_job_gets_light_one(self):
        """A worker running one heavy job skips the heavy job in the pool and takes the first light one."""
        self.two_live()
        running = {"id": "010-c", "stage": "cloud", "shop": "11", "worker": "shopmac", "account": "main",
                   "likely": ["src/z.py"]}  # files known: a cloud job with none would hold every launch
        self.limit(limit=3, why="raised to 3: 10 min with room")  # job 3106: at 2 the free slot is a quick job's
        root = self.project("mm", [*self.STARTED, running, self.queued("060-h", likely=["src/a.py"]),
                                   self.queued("070-f", lane="fast", likely=["src/b.py"])])
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 070-f: started on shopmac (pid 4242, account owa)\n", ""))
        self.assertEqual(self.job(root, "060-h")["stage"], "spec", "the heavy job waits")
        with self.subTest("a pool of heavy jobs only: nothing is sent"):
            self.sh.reset_mock()
            root = self.project("mm", [*self.STARTED, running, self.queued("060-h", likely=["src/a.py"])])
            self.assertEqual(self.tick(), (False, "", ""))
            self.assertEqual(self.job(root, "060-h")["stage"], "spec")
            self.assertNotIn("start", self.calls())

    def test_heavy_slots_follow_limit(self):
        """Job 3098: a worker runs max(1, limit // 2) heavy jobs (shoplimit.heavy_slots of its shop limit): limit 1 or 2
        keeps today's one, limit 4 allows two, and with two heavy jobs on it a third heavy one is held with
        `shop_heavy:<alias>` though the worker has room."""
        self.assertEqual([self.serve.shoplimit.heavy_slots(n) for n in (1, 2, 3, 4, 5, 8)], [1, 1, 1, 2, 2, 4])
        heavy_on = lambda n: [{"id": f"01{i}-c", "stage": "cloud", "shop": f"1{i}", "worker": "shopmac", "account": "main",
                               "likely": [f"src/z{i}.py"]} for i in range(n)]  # files known: a cloud job with none holds every launch
        gates = lambda root: (root / "jobs" / "060-h" / "queue-gates.txt").read_text().split()
        for limit, running, sent in ((4, 1, True), (4, 2, False), (2, 1, False), (None, 1, False), (8, 3, True)):
            with self.subTest(limit=limit, heavy_running=running):
                self.sh.reset_mock()
                (self.base / "shop-limit.json").unlink(missing_ok=True)
                if limit is not None:
                    self.limit(limit=limit, why=f"raised to {limit}: 10 min with room")
                root = self.project("mm", [*heavy_on(running), self.queued("060-h", likely=["src/a.py"])])
                self.assertEqual(self.board.shop_heavy_by_worker()["shopmac"], running)
                got, out, err = self.tick()
                if sent:
                    self.assertEqual((got, out, err), (True, "shop: mm: 060-h: started on shopmac (pid 4242, account owa)\n", ""))
                    self.assertEqual(self.job(root, "060-h")["stage"], "cloud")
                else:
                    self.assertEqual((got, out, err), (False, "", ""))
                    self.assertEqual(self.job(root, "060-h")["stage"], "spec")
                    self.assertIn("shop_heavy:shopmac" if (limit or 2) > 2 else "shop_full:shopmac", gates(root))
                    self.assertNotIn("start", self.calls())

    def test_heavy_cap_serve_launches_hold_heavy_and_start_light(self):
        self.two_live()
        os.environ["SCRUM_FREE_RAM"] = "100"
        serve, board = self.serve, self.board
        with self.subTest("idle_claim"):
            serve.IDLE_SINCE.clear()
            root = self.project("mm", [*self.STARTED, self.queued("050-q", likely=["src/q.py"]),
                                           self.queued("051-r", lane="fast", likely=["src/r.py"])])
            with mock.patch.object(serve, "spawn", return_value="runs/x.log") as spawn:
                self.assertIs(serve.idle_claim("mm", root, board.read_board(root)["jobs"]), True)
            self.assertEqual([c.args[2] for c in spawn.call_args_list], ["050-q"], "job 3172: the cap never holds a spec start")
            serve.IDLE_SINCE.clear()
            root = self.project("mm", [*self.STARTED, self.queued("050-q", likely=["src/q.py"])])
            with mock.patch.object(serve, "spawn", return_value="runs/x.log") as spawn:
                self.assertIs(serve.idle_claim("mm", root, board.read_board(root)["jobs"]), True)
            self.assertEqual([c.args[2] for c in spawn.call_args_list], ["050-q"])
        for lane, started in (("standard", True), ("fast", True)):  # job 3368: no heavy job waits ahead, so the heavy one starts its spec
            with self.subTest(f"wake_waiting {lane}"):
                root = self.project("mm", [*self.STARTED, {"id": "059-d", "stage": "done"},
                                           {"id": "060-w", "stage": "waiting", "lane": lane, "depends_on": ["059-d"]}])
                with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(board, "machine_ok", return_value=None), \
                        mock.patch.object(board, "ram_room", return_value=5), \
                        mock.patch.object(board, "pick_account", return_value=(None, None)):
                    serve.wake_waiting("mm", root)
                self.assertEqual([c.args[2] for c in spawn.call_args_list], ["060-w"] if started else [])
                self.assertEqual(self.job(root, "060-w")["stage"], "spec" if started else "waiting")
        for line, started in (("[5] Rebuild everything", True), ("[2] Polish the knob", True)):  # job 3368: a spec-ahead place is free
            with self.subTest(f"auto_continue_tick {line}"):
                root = self.project("mm", list(self.STARTED), AUTO)
                self.backlog(root, line)
                with mock.patch.object(serve, "spawn") as spawn, mock.patch.object(board, "machine_ok", return_value=None), \
                        mock.patch.object(board, "session_alive_fn", return_value=lambda job: job["id"] in ("001-a", "002-b")), mock.patch.object(serve, "running", return_value=False), \
                        mock.patch.object(board, "pick_account", return_value=(None, None)):
                    serve.auto_continue_tick({"mm": False})
                self.assertEqual(spawn.call_count, 1 if started else 0)

    # --- job 3368: the shop takes a job parked for a heavy slot (board.HEAVY_PARK) ---
    def parked(self, job_id="070-p", **extra):
        """A job parked at stage build for a heavy slot, with a spec.md naming src/p.py."""
        return {"id": job_id, "stage": "build", "lane": "standard", "stalled": True,
                "reason": self.board.STALL + self.board.HEAVY_PARK, "likely": ["src/p.py"], **extra}

    def home_worktree(self, repo, job_id="070-p"):
        """A real home worktree at repo/.claude/worktrees/scrum-<id> on branch scrum/<id>, its commit on origin; its path."""
        git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True)
        (repo / "README").write_text("x\n")
        git("add", "README")
        git("commit", "-qm", "init")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        wt = repo / ".claude" / "worktrees" / f"scrum-{job_id}"
        git("worktree", "add", "-q", "-b", f"scrum/{job_id}", str(wt))
        return wt

    def sent_parked(self, root, job_id="070-p"):
        """The checks every sent parked job passes: marked stage cloud on shopmac with the stall gone, sent with the
        cloud-job prompt and its spec.md as the pre-written spec."""
        job = self.job(root, job_id)
        self.assertEqual((job["stage"], job.get("shop"), job.get("worker"), job.get("stalled"), job.get("reason")),
                         ("cloud", "4242", "shopmac", None, None))
        prompt = self.sh.start.call_args.args[2]
        self.assertTrue(prompt.startswith(f"/trevskills-scrum cloud-job {job_id} Fix the widget"), prompt)
        self.assertIn("## Pre-written spec\n\n# Spec\n## Likely files\n- `src/p.py`\n", prompt)

    def test_shop_takes_heavy_parked_job(self):
        """Job 3368: a parked job (parentless, or the child of a running Run-all) with no worktree goes to the shop
        with no cmd_ready, cmd_simple_fit or pin_simple; held_work lists it only for shop_held_pool (parked=True)."""
        s, b = self.serve, self.board
        for name, jobs in (("parentless", [self.parked()]),
                           ("child", self.runall(self.parked(stage="build", parallel=True)))):
            with self.subTest(name):
                self.sh.reset_mock()
                root = self.project("mm", jobs)
                board_jobs = b.read_board(root)["jobs"]
                self.assertEqual([j["id"] for j in s.held_work("mm", board_jobs)], [])
                self.assertEqual([j["id"] for j in s.held_work("mm", board_jobs, parked=True)], ["070-p"])
                with mock.patch.object(b, "cmd_ready", side_effect=AssertionError("no cmd_ready")), \
                        mock.patch.object(b, "cmd_simple_fit", side_effect=AssertionError("no simple-fit")):
                    got, out, err = self.tick()
                self.assertEqual((got, out, err), (True, "shop: mm: 070-p: started on shopmac (pid 4242, account owa)\n", ""))
                self.sent_parked(root)
                self.assertNotIn("Lane: simple", (root / "jobs" / "070-p" / "feature.md").read_text())

    def test_shop_leaves_ineligible_parked_job(self):
        """Job 3368: one subcase per failed condition of criterion 4; each leaves the job at build and starts nothing."""
        s, b = self.serve, self.board
        cool = b.STALL + b.COOLDOWN_PARK
        wt_path = str(self.base / "mm" / ".claude" / "worktrees" / "scrum-070-p")
        heavy_shop = {"id": "010-c", "stage": "cloud", "shop": "11", "worker": "shopmac", "account": "main", "likely": ["src/z.py"]}
        rows = (  # name, jobs, worktree edit (None, "dirty", "ahead"), patches, gate expected in queue-gates.txt
            ("stalled on another reason", [self.parked(reason=cool)], None, {}, None),
            ("not stalled", [self.parked(stalled=None)], None, {}, None),
            ("stage check", [self.parked(stage="check")], None, {}, None),
            ("paused", [self.parked(paused=True)], None, {}, None),
            ("queued launch", [self.parked(queued_launch={"action": "resume", "prompt": "/p", "stage": "build"})], None, {}, None),
            ("live run", [self.parked()], None, {"running": True}, None),
            ("live session", [self.parked()], None, {"alive": True}, None),
            ("parent paused", self.runall(self.parked()), None, {"parent": {"paused": True}}, None),
            ("parent not running", self.runall(self.parked()), None, {"parent": {"stage": "needs-human"}}, None),
            ("dirty worktree", [self.parked(worktree=wt_path)], "dirty", {}, None),
            ("unpushed commit", [self.parked(worktree=wt_path)], "ahead", {}, None),
            ("git error: no such worktree", [self.parked(worktree=str(self.base / "gone"))], None, {}, None),
            ("shop_excluded", [self.parked(feature="Apply digests/003/proposals.json\n")], None, {}, None),
            ("Runs on main", [self.parked(runs_on="main")], None, {}, None),
            ("setup pending", [self.parked(setup="pending")], None, {}, None),
            ("busy files, parentless", [self.parked(), {"id": "080-c", "stage": "cloud", "likely": ["src/p.py"]}], None, {},
             "shop_busy_files:080-c"),
            ("busy files, child", self.runall(self.parked()) + [{"id": "080-c", "stage": "cloud", "likely": ["src/p.py"]}],
             None, {}, "shop_busy_files:080-c"),
            ("worker at its heavy limit", [heavy_shop, self.parked()], None, {"limit": 3}, "shop_heavy:shopmac"))
        for name, jobs, wt_edit, patches, gate in rows:
            with self.subTest(name):
                self.sh.reset_mock()
                (self.base / "shop-limit.json").unlink(missing_ok=True)
                if patches.get("limit"):
                    self.limit(limit=patches["limit"], why="raised: 10 min with room")
                jobs = [dict(j, **patches["parent"]) if j["id"] == PAR and "parent" in patches else j for j in jobs]
                root = self.project("mm", jobs)
                if wt_edit:
                    wt = self.home_worktree(self.base / "mm")
                    if wt_edit == "dirty":
                        (wt / "README").write_text("changed\n")
                    else:
                        subprocess.run(["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                        "--allow-empty", "-m", "local"], check=True)
                before = self.job(root, "070-p")
                with mock.patch.object(s, "running", side_effect=lambda p, j: patches.get("running", False) and j == "070-p"), \
                        mock.patch.object(b, "session_alive_fn",
                                          return_value=lambda job: patches.get("alive", False) and job["id"] == "070-p"):
                    got, out, _ = self.tick()
                self.assertEqual((got, out), (False, ""))
                self.assertNotIn("start", self.calls())
                after = self.job(root, "070-p")
                self.assertEqual({k: v for k, v in after.items() if k != "runs_on"}, {k: v for k, v in before.items() if k != "runs_on"})
                if gate:
                    self.assertIn(gate, (root / "jobs" / "070-p" / "queue-gates.txt").read_text().split())

    def test_parked_takeable_and_home_worktree_clean(self):
        """Job 3368: parked_takeable's own conditions, each alone, and home_worktree_clean on a real worktree (only an
        untracked .env* passes) and on a git failure whose stdout looks clean."""
        s, b = self.serve, self.board
        base = self.parked()
        par = {"id": PAR, "stage": "running", "lane": "runall"}
        rows = (("control", {}, {}, True), ("not stalled", {"stalled": None}, {}, False),
                ("another stall reason", {"reason": b.STALL + b.COOLDOWN_PARK}, {}, False),
                ("stage check", {"stage": "check"}, {}, False), ("paused", {"paused": True}, {}, False),
                ("queued launch", {"queued_launch": {"action": "resume", "prompt": "/p", "stage": "build"}}, {}, False),
                ("child of a running parent", {"parent": PAR}, {}, True),
                ("parent paused", {"parent": PAR}, {"paused": True}, False),
                ("parent not running", {"parent": PAR}, {"stage": "needs-human"}, False))
        for name, edit, parent_edit, want in rows:
            with self.subTest(name):
                self.assertIs(s.parked_takeable("mm", {**base, **edit}, {PAR: {**par, **parent_edit}}), want)
        for name, run, alive in (("live run", True, False), ("live session", False, True)):
            with self.subTest(name), mock.patch.object(s, "running", return_value=run), \
                    mock.patch.object(b, "session_alive_fn", return_value=lambda job: alive):
                self.assertIs(s.parked_takeable("mm", base, {}), False)
        repo = self.base / "mm"
        self.project("mm", [])
        wt = self.home_worktree(repo)
        job = {"worktree": str(wt)}
        (wt / ".env.local").write_text("X=1\n")
        self.assertIs(s.home_worktree_clean(job), True, "an untracked .env* only")
        (wt / "notes.txt").write_text("x\n")
        self.assertIs(s.home_worktree_clean(job), False, "an untracked file that is not .env*")
        (wt / "notes.txt").unlink()
        self.assertIs(s.home_worktree_clean({"worktree": str(self.base / "gone")}), False, "a git error")
        fake = lambda wt, *a: subprocess.CompletedProcess(a, 128 if a[0] == "status" else 0, "", "fatal") \
            if a[0] == "status" else subprocess.CompletedProcess(a, 0, "0\n", "")
        with mock.patch.object(s, "git_run", side_effect=fake):
            self.assertIs(s.home_worktree_clean(job), False, "a failed status with empty stdout")

    def resume_passes(self, root):
        """Run parked_resume_tick, then auto_resume, over mm with every resume gate open; the ids resume_job got from each."""
        s, b = self.serve, self.board
        s.AUTO_RESUME.clear()
        self.addCleanup(s.AUTO_RESUME.clear)
        got = []
        for name in ("parked_resume_tick", "auto_resume"):
            with mock.patch.object(s, "resume_job", return_value="runs/x.log") as resume, \
                    mock.patch.object(b, "heavy_counted", return_value=([], 0)), mock.patch.object(b, "resume_gate", return_value=None), \
                    mock.patch.object(s, "resume_refusal", return_value=None), mock.patch.object(s, "take_room", return_value=True), \
                    mock.patch.object(s, "queued_holds_claims", return_value=False):
                if name == "parked_resume_tick":
                    s.parked_resume_tick()
                else:
                    s.auto_resume("mm", root, b.read_board(root)["jobs"])
            got.append([c.args[2]["id"] for c in resume.call_args_list])
        return got

    def test_heavy_parked_not_resumed_while_sending(self):
        """Job 3368: while mm's shop pass runs (SHOP_SENDING) or after it sent the job this tick (SHOP_SENT),
        shop_may_send is True for a parked job and neither parked_resume_tick nor auto_resume resumes it or spends a try;
        with neither, both resume it (the control)."""
        s = self.serve
        root = self.project("mm", [self.parked()])
        job = self.job(root, "070-p")
        self.assertEqual(s.shop_may_send("mm", job), False)
        self.assertEqual(self.resume_passes(root), [["070-p"], ["070-p"]], "control: no pass sends it, so both resume it")
        for name, sending, sent in (("sending", "mm", set()), ("sent this tick", None, {("mm", "070-p")})):
            with self.subTest(name):
                s.SHOP_SENDING.update(project=sending, job=None)
                s.SHOP_SENT.clear()
                s.SHOP_SENT.update(sent)
                self.assertIs(s.shop_may_send("mm", job), True)
                holds = root / "jobs" / "070-p" / "stall-holds.txt"
                holds.unlink(missing_ok=True)
                self.assertEqual(self.resume_passes(root), [[], []])
                self.assertNotIn("mm/070-p", s.AUTO_RESUME, "no try spent")
                self.assertEqual(holds.read_text().split(), ["shop_sending"], "each pass names why it skipped the job")
        s.SHOP_SENDING.update(project="mm", job=None)
        s.SHOP_SENT.clear()
        self.assertIs(s.shop_may_send("mm", dict(job, stage="check")), False, "only a build-stage park can be sent")
        s.SHOP_SENDING.update(project="other", job=None)
        self.assertIs(s.shop_may_send("mm", job), False, "another project's pass sends nothing of mm's")

    def test_heavy_parked_resumed_mid_send_kills_shop_session(self):
        """Job 3368: the stage-cloud mark of a parked job is refused, and the shop session killed, when the job left its
        park while the pass ran its ssh steps (resumed here, paused, or given a queued launch); the board keeps that change."""
        changes = (("resumed here", {"stalled": None, "reason": None}), ("stall cleared, reason left", {"stalled": None}),
                   ("parked again for cool down", {"reason": self.board.STALL + self.board.COOLDOWN_PARK}), ("paused", {"paused": True}),
                   ("queued launch", {"queued_launch": {"action": "resume", "prompt": "/p", "stage": "build"}}),
                   ("moved on", {"stage": "check"}))
        for name, change in changes:
            with self.subTest(name):
                self.sh.reset_mock()
                root = self.project("mm", [self.parked()])

                def start(*a, change=change, root=root, **k):
                    with self.board.locked_board(root) as b:
                        live = self.board.find(b, "070-p")
                        live.update(change)
                        for key in [key for key, v in change.items() if v is None]:
                            live.pop(key)
                    return 4242
                self.sh.start.side_effect = start
                got, out, err = self.tick()
                self.assertEqual((got, out), (False, ""))
                self.assertIn("070-p: not marked", err)
                self.assertEqual(self.sh.run.call_args.args[0], "kill 4242")
                job = self.job(root, "070-p")
                self.assertEqual({k: job.get(k) for k in change}, change)
                self.assertNotIn("shop", job)

    def test_heavy_parked_failed_send_stays_parked(self):
        """Job 3368: a failed dispatch step leaves a parked job as it was (no board write), and a later pass sends it."""
        root = self.project("mm", [self.parked()])
        before = self.job(root, "070-p")
        self.sh.clone.return_value = (False, "fatal: boom")
        got, _, err = self.tick()
        self.assertEqual(got, False)
        self.assertIn("mm: 070-p: clone failed on shopmac: fatal: boom", err)
        self.assertEqual({k: v for k, v in self.job(root, "070-p").items() if k != "runs_on"}, before)  # tag_runs_on stores its tag
        self.serve.SHOP_RETRY_AT.clear()
        self.serve.SHOP_JOB_HOLD.clear()
        self.sh.clone.return_value = (True, "")
        got, out, _ = self.tick()
        self.assertEqual((got, out), (True, "shop: mm: 070-p: started on shopmac (pid 4242, account owa)\n"))
        self.sent_parked(root)

    def test_heavy_parked_home_worktree_removed(self):
        """Job 3368: after the mark, the parked job's clean home worktree (an untracked .env.local only) is removed with
        `git worktree remove --force`, branch scrum/<id> is deleted and worktree, branch and builder are cleared, so a
        later home run can `git worktree add` it again."""
        repo = self.base / "mm"
        wt = repo / ".claude" / "worktrees" / "scrum-070-p"
        root = self.project("mm", [self.parked(worktree=str(wt), branch="scrum/070-p", builder="scrum-builder")])
        self.home_worktree(repo)
        (wt / ".env.local").write_text("X=1\n")
        got, out, err = self.tick()
        self.assertEqual((got, out, err), (True, "shop: mm: 070-p: started on shopmac (pid 4242, account owa)\n", ""))
        self.sent_parked(root)
        job = self.job(root, "070-p")
        self.assertEqual([k for k in ("worktree", "branch", "builder") if k in job], [])
        self.assertFalse(wt.exists())
        branches = subprocess.run(["git", "-C", str(repo), "branch", "--list", "scrum/070-p"], capture_output=True, text=True)
        self.assertEqual(branches.stdout, "")
        again = subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "scrum/070-p", str(wt)],
                               capture_output=True, text=True)
        self.assertEqual(again.returncode, 0, again.stderr)

    def test_heavy_parked_worktree_removal_failure_keeps_dispatch(self):
        """Job 3368: a home worktree `git worktree remove --force` refuses (locked) prints one line; the job stays sent
        (stage cloud) and keeps its worktree fields."""
        repo = self.base / "mm"
        wt = repo / ".claude" / "worktrees" / "scrum-070-p"
        root = self.project("mm", [self.parked(worktree=str(wt), branch="scrum/070-p")])
        self.home_worktree(repo)
        subprocess.run(["git", "-C", str(repo), "worktree", "lock", str(wt)], check=True)
        got, out, err = self.tick()
        self.assertEqual((got, out), (True, "shop: mm: 070-p: started on shopmac (pid 4242, account owa)\n"))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("shop: mm: 070-p: home worktree not removed: "), err)
        self.sent_parked(root)
        job = self.job(root, "070-p")
        self.assertEqual((job.get("worktree"), job.get("branch")), (str(wt), "scrum/070-p"))
        self.assertTrue(wt.is_dir())


class ShopTunnelStampTest(unittest.TestCase):
    """Job 3264: shop_tunnel_stamp keeps a confirmed live tunnel's marker fresh between watchdog ticks."""

    class Proc:
        def __init__(self, pid, code=None):
            self.pid, self.code = pid, code

        def poll(self):
            return self.code

        def terminate(self):
            self.code = -15

        kill = terminate

        def wait(self, timeout=None):
            return self.code

    def setUp(self):
        import serve
        self.serve = serve
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.key = (5434, "shopmac")
        self.marker = self.base / "shop-tunnel-5434-shopmac.json"
        for p in (mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.base / "projects.json")),
                  mock.patch.dict(serve.SHOP_TUNNELS, clear=True),
                  mock.patch.dict(serve.SHOP_TUNNEL_CONFIRMED, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def confirm(self, proc, key=None, at=None):
        """The state shop_tunnel_tick leaves for a tunnel it confirmed: Popen held, marker written at `at`."""
        key = key or self.key
        self.serve.SHOP_TUNNELS[key] = proc
        self.serve.SHOP_TUNNEL_CONFIRMED[key] = proc
        self.serve.board._write_json(self.serve.board.shop_tunnel_path(*key), {"at": time.time() - 600 if at is None else at,
                                     "alias": key[1], "pid": proc.pid, "port": key[0]}, indent=None)

    def test_live_tunnel_stays_fresh_through_a_long_tick(self):
        proc = self.Proc(777)
        self.confirm(proc)
        self.assertFalse(self.serve.board.shop_tunnel_fresh(5434, "shopmac"), "a 600 s tick left it stale")
        self.serve.shop_tunnel_stamp()
        data = json.loads(self.marker.read_text())
        self.assertEqual((data["alias"], data["pid"], data["port"]), ("shopmac", 777, 5434))
        self.assertLess(abs(time.time() - data["at"]), 30)
        self.assertTrue(self.serve.board.shop_tunnel_fresh(5434, "shopmac"))

    def test_exited_stopped_or_new_tunnel_gets_no_stamp(self):
        old = 12345.0
        def untouched(label):
            self.assertEqual(json.loads(self.marker.read_text())["at"], old, label)
        self.confirm(self.Proc(1, code=255), at=old)
        self.serve.shop_tunnel_stamp()
        untouched("exited")
        self.confirm(self.Proc(2), at=old)
        self.serve.shop_tunnel_stop(*self.key, self.serve.SHOP_TUNNELS[self.key])
        self.assertFalse(self.marker.exists())
        self.serve.shop_tunnel_stamp()
        self.assertFalse(self.marker.exists(), "stopped: its marker stays absent")
        self.confirm(self.Proc(3), at=old)
        self.serve.SHOP_TUNNELS[self.key] = self.Proc(4)  # started by the last tick, not confirmed by a later one
        self.serve.shop_tunnel_stamp()
        untouched("new, unconfirmed")
        self.serve.SHOP_TUNNELS[self.key] = self.Proc(3)  # a replacement process under the same (port, alias)
        self.serve.shop_tunnel_stamp()
        untouched("replacement")
        with mock.patch.dict(os.environ):
            os.environ.pop("SCRUM_REGISTRY")
            self.serve.SHOP_TUNNELS[self.key] = self.serve.SHOP_TUNNEL_CONFIRMED[self.key]
            self.serve.shop_tunnel_stamp()
            untouched("unittest without SCRUM_REGISTRY")

    def test_stamp_never_recreates_a_removed_marker(self):
        """The stop removes the confirmation, under the lock, before it unlinks the file and without holding the lock
        while it waits for ssh; a stamp that was waiting for the lock then finds no confirmation."""
        proc = self.Proc(9)
        self.confirm(proc)
        waited = []
        real_wait = proc.wait

        def wait(timeout=None):
            waited.append(self.serve.SHOP_TUNNEL_LOCK.locked())
            self.assertNotIn(self.key, self.serve.SHOP_TUNNEL_CONFIRMED, "confirmation goes before ssh is waited for")
            self.assertTrue(self.marker.exists(), "the file goes after the confirmation")
            return real_wait(timeout)
        proc.wait = wait
        self.serve.SHOP_TUNNEL_LOCK.acquire()  # a stamp holds the lock: the stop's pop must wait for it
        t = threading.Thread(target=self.serve.shop_tunnel_stop, args=(*self.key, proc))
        t.start()
        t.join(0.2)
        self.assertTrue(t.is_alive(), "the stop waits for a stamp that holds the lock")
        self.serve.SHOP_TUNNEL_LOCK.release()
        t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(waited, [False], "the lock is not held while ssh is waited for")
        self.serve.shop_tunnel_stamp()
        self.assertFalse(self.marker.exists())
        # the tick's marker write holds the lock too
        seen = []
        real_write = self.serve.board._write_json
        with mock.patch.object(self.serve.board, "_write_json", side_effect=lambda *a, **k: (
                seen.append(self.serve.SHOP_TUNNEL_LOCK.locked()), real_write(*a, **k))):
            self.confirm(self.Proc(10))
            self.serve.shop_tunnel_stamp()
        self.assertEqual(seen, [False, True], "confirm() writes outside the lock; the stamp's write holds it")

    def test_stamp_loop_survives_a_failed_write(self):
        other = (5434, "mini2")
        self.confirm(self.Proc(1), at=1.0)
        self.confirm(self.Proc(2), key=other, at=1.0)
        real = self.serve.board._write_json

        def write(path, data, **kw):
            if "shopmac" in str(path):
                raise OSError("disk full")
            return real(path, data, **kw)

        class Stop(BaseException):
            pass
        sleeps = []

        def sleep(s):
            sleeps.append(s)
            if len(sleeps) == 3:
                raise Stop
        err = io.StringIO()
        with mock.patch.object(self.serve.board, "_write_json", side_effect=write), \
                mock.patch.object(self.serve.time, "sleep", side_effect=sleep), mock.patch("sys.stderr", new=err):
            with self.assertRaises(Stop):
                self.serve.shop_tunnel_stamp_loop()
        self.assertEqual(sleeps, [60, 60, 60])
        self.assertEqual(self.serve.SHOP_TUNNEL_STAMP_S, 60)
        self.assertEqual(err.getvalue().count("shop tunnel 5434 to shopmac: stamp failed: disk full"), 2, "one line per pass")
        self.assertGreater(json.loads((self.base / "shop-tunnel-5434-mini2.json").read_text())["at"], 1000, "the other tunnel is stamped")
        src = (Path(self.serve.__file__)).read_text()
        self.assertIn("threading.Thread(target=shop_tunnel_stamp_loop, daemon=True).start()", src)


class ShopTunnelStderrTest(unittest.TestCase):
    """Job 2990: a tunnel that exits 255 has its last stderr line printed; a stale sshd holder of the port is killed."""
    FAIL = "Error: remote port forwarding failed for listen port 5434"

    class Proc:
        def __init__(self, pid, text, code):
            self.pid, self.text, self.code = pid, text, code

        def poll(self):
            return self.code

        def terminate(self):
            self.code = -15 if self.code is None else self.code

        kill = terminate

        def wait(self, timeout=None):
            return self.code

    def setUp(self):
        import serve
        self.serve = serve
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "billmeez" / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "project.md").write_text("# Project\n- Test: x\n- Shop database: tunnel 5434\n")
        (self.root / "board.json").write_text(json.dumps({"jobs": []}))
        (self.base / "shop-room.json").write_text(json.dumps({"at": time.time(), "workers": ["shopmac"]}))
        self.stderr_text, self.codes, self.kwargs, self.runs, self.lsof = [self.FAIL + "\n"], [255], [], [], ""
        self.lsof_error = None

        def popen(argv, **kw):
            n = len(self.kwargs)
            self.kwargs.append(kw)
            text = self.stderr_text[min(n, len(self.stderr_text) - 1)]
            if text is not None:
                kw["stderr"].write(text)
                kw["stderr"].flush()
            return self.Proc(1000 + n, text, self.codes[min(n, len(self.codes) - 1)])

        def run(argv, **kw):
            self.runs.append(argv)
            if "lsof" in argv:
                if self.lsof_error:
                    raise self.lsof_error
                return subprocess.CompletedProcess(argv, 0, stdout=self.lsof, stderr="")
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        for p in (mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.base / "projects.json")),
                  mock.patch.object(serve.board, "projects", return_value={"billmeez": self.root.parent}),
                  mock.patch.dict(serve.SHOP_TUNNELS, clear=True),
                  mock.patch.dict(serve.SHOP_TUNNEL_BLAME, clear=True),
                  mock.patch.object(serve.subprocess, "Popen", side_effect=popen),
                  mock.patch.object(serve.subprocess, "run", side_effect=run)):
            p.start()
            self.addCleanup(p.stop)

    def tick(self, join=True):
        with mock.patch("sys.stderr", new=io.StringIO()) as err:
            self.serve.shop_tunnel_tick()
            for t in list(self.serve.SHOP_TUNNEL_BLAME.values()) if join else []:
                t.join(30)
                self.assertFalse(t.is_alive())
        return err.getvalue()

    def lsof_runs(self):
        return [a for a in self.runs if "lsof" in a]

    def kills(self):
        return [a for a in self.runs if "kill" in a]

    def test_tunnel_down_prints_hourly_while_work_waits(self):
        """Job 3121: one `watchdog: shop tunnel <port> down <N>h` line per elapsed hour while the marker is stale and the
        project holds work; none with no held work, none twice in an hour; the count restarts after a fresh marker."""
        (self.root / "project.md").write_text("# Project\n- Test: x\n- Notes: docker compose\n- Shop database: tunnel 5434\n")
        held = {"id": "050-q", "stage": "spec", "play_queued": True, "updatedAt": "2026-01-01T00:00:00Z", "reason": None,
                "queued_launch": {"action": "start", "prompt": "/trevskills-scrum start 050-q", "stage": "spec"}}
        (self.root / "jobs" / "050-q").mkdir()
        (self.root / "jobs" / "050-q" / "feature.md").write_text("Fix the widget\n")
        board_file = self.root / "board.json"
        now = [1000000.0]
        down = lambda: [l for l in self.tick().splitlines() if " down " in l]
        with mock.patch.object(self.serve.time, "time", side_effect=lambda: now[0]), \
                mock.patch.dict(self.serve.SHOP_TUNNEL_DOWN, clear=True):
            self.assertEqual(down(), [], "no held work")
            board_file.write_text(json.dumps({"jobs": [held]}))
            self.assertEqual(down(), [], "just went stale: no whole hour yet")
            now[0] += 3600
            self.assertEqual(down(), ["watchdog: shop tunnel 5434 down 1h"])
            now[0] += 600
            self.assertEqual(down(), [], "not twice in the same hour")
            now[0] += 3000
            self.assertEqual(down(), ["watchdog: shop tunnel 5434 down 2h"])
            now[0] += 3600
            (self.base / "shop-tunnel-5434-shopmac.json").write_text(json.dumps({"at": now[0]}))
            self.assertEqual(down(), [], "fresh marker: nothing, state reset")
            (self.base / "shop-tunnel-5434-shopmac.json").unlink(missing_ok=True)
            self.assertEqual(down(), [], "stale again: the count starts over")
            now[0] += 3600
            self.assertEqual(down(), ["watchdog: shop tunnel 5434 down 1h"])
            board_file.write_text(json.dumps({"jobs": []}))
            now[0] += 3600
            self.assertEqual(down(), [], "pool emptied")

    def test_tunnel_tick_scans_held_work_once_per_project(self):
        """Job 3369: a tick reads the board once and scans for held work once for the project, with a stale marker (down
        note active) and with a fresh one."""
        held = {"id": "050-q", "stage": "spec", "play_queued": True, "updatedAt": "2026-01-01T00:00:00Z", "reason": None,
                "queued_launch": {"action": "start", "prompt": "/trevskills-scrum start 050-q", "stage": "spec"}}
        (self.root / "jobs" / "050-q").mkdir()
        (self.root / "jobs" / "050-q" / "feature.md").write_text("Fix the widget\n")
        (self.root / "board.json").write_text(json.dumps({"jobs": [held]}))
        real_read = self.serve.board.read_board
        for fresh in (False, True):
            marker = self.base / "shop-tunnel-5434-shopmac.json"
            marker.unlink(missing_ok=True)
            if fresh:
                marker.write_text(json.dumps({"at": time.time()}))
            with self.subTest(fresh=fresh), \
                    mock.patch.object(self.serve.board, "read_board", side_effect=real_read) as read, \
                    mock.patch.object(self.serve, "shop_held_pool", side_effect=self.serve.shop_held_pool) as pool, \
                    mock.patch.object(self.serve, "shop_has_held", side_effect=self.serve.shop_has_held) as has:
                self.tick()
                self.assertEqual(read.call_count, 1)
                self.assertEqual(pool.call_count + has.call_count, 1)

    def test_tunnel_tick_keeps_tunnels_when_board_read_fails(self):
        """Job 3369: a project whose board read raises prints `watchdog: billmeez: shop tunnel: ...` and keeps its tunnel."""
        self.codes = [None]
        self.stderr_text = [None]
        self.tick()
        key = (5434, "shopmac")
        proc = self.serve.SHOP_TUNNELS[key]
        (self.root / "board.json").write_text("{not json")
        out = self.tick()
        self.assertIn("watchdog: billmeez: shop tunnel: ", out)
        self.assertIs(self.serve.SHOP_TUNNELS.get(key), proc)
        self.assertIsNone(proc.poll(), "not stopped")

    def test_exit_print_has_last_stderr_line(self):
        self.tick()
        out = self.tick()
        self.assertIn(f"exited 255: {self.FAIL}; restarting", out)

    def test_stale_sshd_holder_is_killed_and_next_tunnel_stays_up(self):
        self.lsof = "COMMAND   PID USER FD TYPE\nsshd    4321 me 9u IPv4 0t0 TCP 127.0.0.1:5434 (LISTEN)\n"
        self.codes, self.stderr_text = [255, None], [self.FAIL + "\n", None]
        self.tick()
        out = self.tick()
        self.assertIn("pid 4321 (sshd)", out)
        self.assertEqual(self.kills(), [["ssh", "shopmac", *self.serve.shop.SSH_OPTS, "kill", "4321"]])
        self.assertEqual(len(self.kwargs), 1, "the next tunnel starts only after the kill")
        self.tick()
        self.assertEqual(len(self.kwargs), 2)
        self.tick()
        self.assertEqual(len(self.kwargs), 2, "the second tunnel stays up")
        marker = json.loads((self.base / "shop-tunnel-5434-shopmac.json").read_text())
        self.assertEqual(marker["pid"], 1001)
        self.assertLess(abs(time.time() - marker["at"]), 60)

    def test_postgres_holder_is_printed_and_left_alone(self):
        self.lsof = "COMMAND PID USER\npostgres 777 me 5u IPv4 TCP *:5434 (LISTEN)\n"
        self.tick()
        out = self.tick()
        self.assertIn("pid 777 (postgres)", out)
        self.assertEqual(self.kills(), [])
        self.tick()
        self.assertEqual(len(self.kwargs), 2, "still restarts")

    def test_other_stderr_runs_no_lsof(self):
        for text in ("Permission denied (publickey).\n", "", None):
            with self.subTest(text=text):
                self.runs.clear()
                self.kwargs.clear()
                self.serve.SHOP_TUNNELS.clear()
                self.stderr_text = [text]
                self.tick()
                self.tick()
                self.assertEqual(self.lsof_runs() + self.kills(), [])
                self.assertEqual(len(self.kwargs), 2)

    def test_lsof_failure_still_restarts(self):
        for err in (subprocess.TimeoutExpired("ssh", 30), OSError("no ssh")):
            with self.subTest(err=err):
                self.kwargs.clear()
                self.serve.SHOP_TUNNELS.clear()
                self.lsof_error = err
                self.tick()
                out = self.tick()
                self.assertIn("holder lookup failed", out)
                self.tick()
                self.assertEqual(len(self.kwargs), 2)

    def test_hung_lookup_never_holds_the_tick(self):
        release, started, lookups = threading.Event(), threading.Event(), []
        plain = self.serve.subprocess.run.side_effect

        def hung(argv, **kw):
            if "lsof" in argv:
                lookups.append(argv)
                started.set()
                release.wait(60)
            return plain(argv, **kw)
        self.addCleanup(release.set)
        self.serve.subprocess.run.side_effect = hung
        self.tick()
        t0 = time.monotonic()
        self.tick(join=False)
        self.assertTrue(started.wait(30))
        self.tick(join=False)
        self.assertLess(time.monotonic() - t0, 10, "the ticks return while the lookup hangs")
        self.assertEqual(len(lookups), 1, "a second tick starts no second lookup")
        self.assertEqual(len(self.kwargs), 1, "the restart waits for the lookup")
        release.set()
        self.tick()
        self.tick()
        self.assertEqual(len(self.kwargs), 2)

    def test_tunnel_stderr_goes_to_file(self):
        self.codes = [None]
        self.tick()
        err = self.kwargs[0]["stderr"]
        self.assertNotEqual(err, subprocess.DEVNULL)
        self.assertEqual(Path(err.name), self.base / "shop-tunnel-5434-shopmac.err")
        self.assertTrue(err.closed, "the parent closes its copy after Popen")


if __name__ == "__main__":
    unittest.main()
