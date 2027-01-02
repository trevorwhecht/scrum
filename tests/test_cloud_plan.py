"""Job 3695: the overload offload's plan route, `claude --cloud` sessions inside the owa account's plan when no API or
cloud credit is usable. Accounts are temp folders (SCRUM_ACCOUNTS) and every run is injected: no test reads a real
usage.json or .claude.json, or reaches `claude`."""
import json, os, sys, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_cloud_runner as tcr  # noqa: E402
import test_serve_offload as tso  # noqa: E402

board, cloud_runner = tcr.board, tcr.cloud_runner
NOW, api, apis, cloud = tcr.NOW, tcr.api, tcr.apis, tcr.cloud
SPENT = {"api": apis(api(0), api(0)), "cloud": None}
OK = {"used": 12.4, "limited": False, "extra_off": True, "in_flight": 0}
OUT = "owa api credit spent, main api credit spent; cloud credit unknown: type it on the dashboard"
OWA_ENV = "- Cloud environment (owa): env_owa\n"


def accounts(base, usage=12.4, age=10, resets=3600, extra="org_level_disabled", trusted=(), now=None):
    """Temp main and owa account folders as SCRUM_ACCOUNTS reads them; owa's usage.json holds `usage` percent of its
    week written `age` s before `now`, and its .claude.json `extra` and the trusted folders. The env to patch in."""
    now = time.time() if now is None else now
    main, owa = Path(base) / "acc-main", Path(base) / "acc-owa"
    for d in (main, owa):
        d.mkdir(exist_ok=True)
    if usage is not None:
        (owa / "usage.json").write_text(json.dumps({"written_at": now - age, "rate_limits": {
            "seven_day": {"used_percentage": usage, "resets_at": now + resets}}}))
    config = {"projects": {str(Path(p).resolve()): {"hasTrustDialogAccepted": True} for p in trusted}}
    if extra is not None:
        config["cachedExtraUsageDisabledReason"] = extra
    (owa / ".claude.json").write_text(json.dumps(config))
    return {"SCRUM_ACCOUNTS": json.dumps([["main", str(main), None], ["owa", str(owa), None]])}


class PlanRouteTest(unittest.TestCase):
    def pick(self, credits=SPENT, plan=OK, **kw):
        return cloud_runner.pick_route(credits, NOW, {}, None, plan, **kw)

    def test_credit_left_takes_the_api_route(self):
        self.assertEqual(self.pick({"api": apis(api(150)), "cloud": cloud(100)})[::2], ("api", "owa"))

    def test_typed_cloud_credit_comes_before_the_plan(self):
        self.assertEqual(self.pick({"api": apis(api(0), api(0)), "cloud": cloud(100)})[::2], ("cloud", None))

    def test_credit_spent_and_owa_under_the_limit_takes_the_plan(self):
        self.assertEqual(self.pick(), ("plan", OUT + "; owa plan 12% weekly", "owa"))
        self.assertEqual(self.pick(plan=dict(OK, used=44.4, in_flight=1))[0], "plan")

    def test_at_or_over_the_limit_waits(self):
        for used in (45, 45.2, 80):
            with self.subTest(used=used):
                self.assertEqual(self.pick(plan=dict(OK, used=used)),
                                 (None, f"{OUT}; owa plan at {used:.0f}% weekly, limit 45%", None))

    def test_unknown_usage_waits(self):
        for plan in ({}, dict(OK, used=None), dict(OK, used="12"), dict(OK, used=True), "bad"):
            with self.subTest(plan=plan):
                self.assertEqual(self.pick(plan=plan), (None, OUT + "; owa plan usage unknown", None))

    def test_extra_usage_that_could_pay_waits(self):
        for extra in (False, None, "yes"):
            with self.subTest(extra=extra):
                self.assertEqual(self.pick(plan=dict(OK, extra_off=extra)),
                                 (None, OUT + "; owa plan: extra usage could pay", None))

    def test_a_used_up_window_waits(self):
        self.assertEqual(self.pick(plan=dict(OK, limited=True)), (None, OUT + "; owa plan at a usage limit", None))

    def test_two_sessions_running_waits(self):
        for n in (2, 3, None):
            with self.subTest(n=n):
                self.assertEqual(self.pick(plan=dict(OK, in_flight=n)), (None, OUT + "; owa plan has 2 sessions running", None))

    def test_no_plan_reading_offers_no_plan_route(self):
        self.assertEqual(cloud_runner.pick_route(SPENT, NOW, {}), (None, OUT, None))

    def test_the_limit_is_one_constant(self):
        self.assertEqual((cloud_runner.PLAN_ACCOUNT, cloud_runner.PLAN_MAX_PCT, cloud_runner.PLAN_MAX_IN_FLIGHT), ("owa", 45, 2))
        with mock.patch.object(cloud_runner, "PLAN_MAX_PCT", 10):
            self.assertIsNone(self.pick()[0])


class PlanReadingTest(tcr.Base):
    T = 1_800_000_000.0

    def read(self, boards=(), **kw):
        with mock.patch.dict(os.environ, accounts(self.base, now=self.T, **kw)):
            return cloud_runner.plan_reading(self.T, boards)

    def test_fresh_usage_reads(self):
        self.assertEqual(self.read(), OK)

    def test_stale_missing_or_reset_usage_is_unknown(self):
        for kw in ({"age": board.USAGE_STALE_SECS + 1}, {"usage": None}, {"resets": -1}, {"usage": "12"}):
            with self.subTest(kw=kw):
                for f in (self.base / "acc-owa").glob("usage.json"):
                    f.unlink()
                self.assertIsNone(self.read(**kw)["used"])

    def test_extra_usage_off_needs_its_reason(self):
        for extra in (None, "", 1):
            with self.subTest(extra=extra):
                self.assertIs(self.read(extra=extra)["extra_off"], False)
        with mock.patch.dict(os.environ, accounts(self.base, now=self.T)):
            (self.base / "acc-owa" / ".claude.json").write_text("not json")
            self.assertIs(cloud_runner.plan_reading(self.T)["extra_off"], False)

    def test_limit_marker_reads_limited(self):
        with mock.patch.dict(os.environ, accounts(self.base, now=self.T)):
            (self.base / "acc-owa" / "limit_until").write_text(str(int(self.T) + 600))
            self.assertIs(cloud_runner.plan_reading(self.T)["limited"], True)
            self.assertIs(cloud_runner.plan_reading(self.T + 601)["limited"], False)

    def test_in_flight_counts_only_owa_cloud_jobs(self):
        boards = [[{"stage": "cloud", "cloudAccount": "owa"}, {"stage": "cloud"}, {"stage": "cloud", "runner": "api"}],
                  [{"stage": "cloud", "cloudAccount": "owa"}, {"stage": "done", "cloudAccount": "owa"}]]
        self.assertEqual(self.read(boards)["in_flight"], 2)

    def test_no_owa_account_is_unknown(self):
        with mock.patch.dict(os.environ, SCRUM_ACCOUNTS=json.dumps([["main", str(self.base), None]])):
            self.assertEqual(cloud_runner.plan_reading(self.T), dict(OK, used=None, extra_off=False))

    def test_unittest_never_reads_a_real_account(self):
        with mock.patch.dict(os.environ), mock.patch.object(board, "read_usage", side_effect=AssertionError("real usage")):
            os.environ.pop("SCRUM_ACCOUNTS", None)
            self.assertIsNone(cloud_runner.plan_reading(self.T)["used"])


class PlanStartTest(tcr.CloudRouteTest):
    PROFILE = "# Project\n- Cloud environment: env_abc\n" + OWA_ENV

    def start(self, job_id, run, trusted=None, **kw):
        repo = self.base / "repo"
        with mock.patch.dict(os.environ, accounts(self.base, trusted=(repo,) if trusted is None else trusted)):
            return cloud_runner.start_cloud(repo, self.root, job_id, "Fix it", run=run, lock=tcr.HeldLock(),
                                            credit_path=self.base / "cloud-credit.json", **kw)

    def test_owa_line_is_read_only_for_owa(self):
        self.claimed(profile=self.PROFILE)
        self.assertEqual(cloud_runner.cloud_environment(self.root), "env_abc")
        self.assertEqual(cloud_runner.cloud_environment(self.root, "owa"), "env_owa")
        self.assertIsNone(cloud_runner.cloud_environment(self.root, "main"))
        (self.root / "project.md").write_text("# Project\n" + OWA_ENV)
        self.assertIsNone(cloud_runner.cloud_environment(self.root))
        (self.root / "project.md").write_text("# Project\n- Cloud environment (owa): bad id;rm\n")
        self.assertIsNone(cloud_runner.cloud_environment(self.root, "owa"))

    def test_owa_start_uses_its_config_folder_and_environment(self):
        job_id = self.claimed(profile=self.PROFILE)
        credit = self.base / "cloud-credit.json"
        credit.write_text(json.dumps({"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 2}))
        run, calls = self.run_ok()
        self.assertEqual(self.start(job_id, run, account="owa"), "https://claude.ai/code/session_ABC123")
        (argv, kw), = calls
        self.assertEqual(argv[4:7], ["--settings", '{"remote":{"defaultEnvironmentId":"env_owa"}}', "--cloud"])
        self.assertEqual(kw["env"]["CLAUDE_CONFIG_DIR"], str(self.base / "acc-owa"))
        job = self.job(job_id)
        self.assertEqual((job["stage"], job["cloud"], job["cloudAccount"]),
                         ("cloud", "https://claude.ai/code/session_ABC123", "owa"))
        self.assertNotIn("runner", job)
        self.assertEqual(json.loads(credit.read_text())["dispatched"], 2, "a plan session spends no cloud credit")

    def test_default_start_stays_on_the_first_account(self):
        job_id = self.claimed(profile=self.PROFILE)
        run, calls = self.run_ok()
        self.start(job_id, run)
        (argv, kw), = calls
        self.assertIn("env_abc", argv[5])
        self.assertNotIn("CLAUDE_CONFIG_DIR", kw["env"])
        self.assertNotIn("cloudAccount", self.job(job_id))

    def test_no_owa_line_runs_nothing(self):
        job_id = self.claimed()
        run, calls = self.run_ok()
        self.assertIsNone(self.start(job_id, run, account="owa"))
        self.assertEqual((calls, self.job(job_id)["stage"]), ([], "spec"))

    def test_unknown_account_runs_nothing(self):
        job_id = self.claimed(profile=self.PROFILE)
        run, calls = self.run_ok()
        self.assertIsNone(self.start(job_id, run, account="nobody"))
        self.assertEqual(calls, [])

    def test_untrusted_folder_raises_before_running(self):
        job_id = self.claimed(profile=self.PROFILE)
        run, calls = self.run_ok()
        with self.assertRaises(RuntimeError) as e:
            self.start(job_id, run, trusted=(self.base / "elsewhere",), account="owa")
        self.assertIn("owa has not trusted repo", str(e.exception))
        self.assertEqual((calls, self.job(job_id)["stage"]), ([], "spec"))
        self.assertFalse((self.root / "jobs" / job_id / "feature.md").exists())

    def test_folder_trusted(self):
        repo = self.base / "repo"
        repo.mkdir(exist_ok=True)
        for trusted, want in (((repo,), True), ((self.base,), True), ((repo / "scrum",), False), ((), False)):
            with self.subTest(trusted=trusted), mock.patch.dict(os.environ, accounts(self.base, trusted=trusted)):
                self.assertIs(cloud_runner.folder_trusted("owa", repo), want)
        with mock.patch.dict(os.environ, accounts(self.base)):
            config = self.base / "acc-owa" / ".claude.json"
            config.write_text(json.dumps({"projects": {str(repo.resolve()): {"hasTrustDialogAccepted": False}}}))
            self.assertIs(cloud_runner.folder_trusted("owa", repo), False)
            config.unlink()
            self.assertIs(cloud_runner.folder_trusted("owa", repo), True, "an unreadable file: the start finds out")
            self.assertIs(cloud_runner.folder_trusted("nobody", repo), True)


class PlanOffloadTest(tso.OffloadCloudRouteTest):
    """offload_tick on the plan route: both api credits spent and no cloud credit typed (OffloadBase holds the Mac)."""
    PROFILE = tso.AUTO + OWA_ENV

    def setUp(self):
        super().setUp()
        self.api_credit(0)
        self.envs = {}

    def plan(self, name="mm", **kw):
        """Point the accounts at temp folders in which owa may take the plan route for project `name`."""
        kw.setdefault("trusted", (self.projects[name],))
        env = mock.patch.dict(os.environ, accounts(self.base, **kw))
        env.start()
        self.addCleanup(env.stop)

    def test_overload_claim_goes_out_on_the_plan(self):
        self.project(profile=self.PROFILE)
        self.plan()
        self.tick()
        job, = self.jobs()
        self.assertEqual((job["stage"], job["cloud"], job["cloudAccount"]),
                         ("cloud", "https://claude.ai/code/session_ABC", "owa"))
        self.assertNotIn("runner", job)
        argv, = self.runs
        self.assertIn("env_owa", argv[5])
        self.assertEqual([(l["result"], l["credit"], l["account"]) for l in self.logs()], [("offload", "plan", "owa")])
        self.assertFalse((self.credits / "cloud-credit.json").exists())

    def test_project_without_an_owa_line_never_takes_the_plan(self):
        self.project()
        self.plan()
        self.tick()
        self.assert_nothing()
        self.assertEqual(self.runs, [])
        reason = self.skipped()[0]["reason"]
        self.assertIn("owa plan 12% weekly; no Cloud environment (owa) line in project.md", reason)

    def test_untrusted_repo_folder_claims_nothing(self):
        self.project(profile=self.PROFILE)
        self.plan(trusted=())
        self.tick()
        self.assert_nothing()
        self.assertIn("owa has not trusted this repo folder", self.skipped()[0]["reason"])

    def test_over_the_limit_or_unknown_usage_waits(self):
        self.project(profile=self.PROFILE)
        for kw, want in (({"usage": 45}, "owa plan at 45% weekly, limit 45%"), ({"age": 9999}, "owa plan usage unknown"),
                         ({"extra": None}, "owa plan: extra usage could pay")):
            with self.subTest(kw=kw), mock.patch.dict(os.environ, accounts(self.base, trusted=(self.projects["mm"],), **kw)):
                self.tick()
                self.assert_nothing()
                self.assertIn(want, self.skipped()[-1]["reason"])
        self.assertEqual(self.runs, [])

    def test_without_temp_accounts_the_reason_says_usage_unknown(self):
        self.project(profile=self.PROFILE)
        self.tick()
        self.assert_nothing()
        self.assertIn("owa plan usage unknown", self.skipped()[0]["reason"])

    def test_room_on_this_mac_never_uses_the_plan(self):
        self.project(profile=self.PROFILE)
        self.plan()
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), mock.patch.object(self.serve, "cpu_hot", return_value=False):
            self.tick()
        self.assert_nothing()
        self.assertEqual(self.runs, [])

    def test_two_plan_sessions_on_any_board_is_the_cap(self):
        running = [{"id": f"10{i}-out", "stage": "cloud", "cloud": "https://claude.ai/code/session_X", "cloudAccount": "owa"}
                   for i in range(2)]
        self.project("other", items=(), jobs=running[:1], profile=self.PROFILE)
        self.project(jobs=running[1:], profile=self.PROFILE)
        self.plan()
        self.tick()
        self.assertEqual(len(self.jobs()), 1)
        self.assertEqual(self.runs, [])
        self.assertIn("owa plan has 2 sessions running", self.skipped()[0]["reason"])

    def test_one_plan_session_leaves_room_for_one_more(self):
        self.project("other", items=(), profile=self.PROFILE, jobs=[
            {"id": "100-out", "stage": "cloud", "cloud": "https://claude.ai/code/session_X", "cloudAccount": "owa"}])
        self.project(profile=self.PROFILE)
        self.plan()
        self.tick()
        self.assertEqual(len(self.runs), 1)

    def test_main_only_item_stays_home(self):
        self.project(items=("Runs on: main. Fix the printer",), profile=self.PROFILE)
        self.plan()
        self.tick()
        self.assert_nothing()
        self.assertEqual(self.runs, [])

    def test_job_held_on_usage_alone_stays_off_the_plan(self):
        held = tso.OffloadHeldLaunchTest.held
        for gate, stage in (("usage_allowance", "spec"), ("shop_full:shopmac", "spec"), ("swap", "cloud")):
            with self.subTest(gate=gate):
                root = self.project(gate[:4], items=(), profile=self.PROFILE)
                (root / "board.json").write_text(json.dumps({"jobs": [dict({"reason": None}, **held(self, root, "1-u", gate))]}))
                self.plan(gate[:4])
                self.tick(gate[:4])
                job, = self.jobs(gate[:4])
                self.assertEqual((job["stage"], job.get("cloudAccount")), (stage, "owa" if stage == "cloud" else None))
                del self.projects[gate[:4]]
        self.assertEqual(len(self.runs), 1)
        self.assertEqual([l["reason"] for l in self.skipped()],
                         ["nothing claimable; held jobs left: 1-u: not held on RAM, disk or CPU"] * 2)

    def test_moving_weekly_percent_is_one_skip_line(self):
        log = self.serve.offload_skip_log
        t = time.time()
        for i, used in enumerate((12, 13, 14)):
            log("mm", self.base, f"{OUT}; owa plan {used}% weekly; no Cloud environment (owa) line in project.md", t + i)
        self.assertEqual(len(self.skipped()), 1)
        log("mm", self.base, f"{OUT}; owa plan usage unknown", t + 5)
        self.assertEqual(len(self.skipped()), 2, "a new reason is logged at once")


class OffloadQuietTest(tso.OffloadCloudRouteTest):
    """The 24 hour note: overload passes that start nothing, told once on the dashboard's held-work alert."""
    PROFILE = tso.AUTO + OWA_ENV

    def setUp(self):
        super().setUp()
        self.api_credit(0)
        self.quiet = self.serve.offload_quiet_path()
        self.assertEqual(self.quiet, self.base / "offload-quiet.json")
        self.serve.MACHINE_ALERTS.update(at=None, mem=None, hog=None)
        self.addCleanup(lambda: self.serve.MACHINE_ALERTS.update(at=None, mem=None, hog=None))

    def state(self):
        return json.loads(self.quiet.read_text())

    def test_stretch_keeps_its_start_and_last_reason(self):
        self.project(profile=self.PROFILE)
        self.tick(now=1000.0)
        self.assertEqual((self.state()["since"], self.state()["at"]), (1000.0, 1000.0))
        self.assertIn("owa plan usage unknown", self.state()["reason"])
        self.tick(now=1300.0)
        self.assertEqual(self.state()["at"], 1000.0, "rewritten at most every 10 minutes")
        self.tick(now=1000.0 + self.serve.OFFLOAD_QUIET_WRITE_S)
        self.assertEqual((self.state()["since"], self.state()["at"]), (1000.0, 1600.0))

    def test_a_started_offload_ends_the_stretch(self):
        root = self.project(profile=self.PROFILE)
        self.tick(now=1000.0)
        self.assertTrue(self.quiet.exists())
        env = mock.patch.dict(os.environ, accounts(self.base, trusted=(root.parent,), now=2000.0))
        env.start()
        self.addCleanup(env.stop)
        self.tick(now=2000.0)
        self.assertEqual(len(self.runs), 1)
        self.assertFalse(self.quiet.exists())

    def test_room_on_this_mac_or_an_empty_backlog_marks_nothing(self):
        self.project(profile=self.PROFILE)
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), mock.patch.object(self.serve, "cpu_hot", return_value=False):
            self.tick()
        self.assertFalse(self.quiet.exists())
        self.project("empty", items=(), profile=self.PROFILE)
        self.tick("empty")
        self.assertFalse(self.quiet.exists())

    def test_note_after_24_hours_of_a_held_mac(self):
        note, mark, day = self.serve.offload_quiet_note, self.serve.offload_quiet_mark, self.serve.OFFLOAD_QUIET_S
        self.assertIsNone(note(5.0))
        mark(0.0, "no route: " + OUT + "; owa plan usage unknown; held jobs left: 007-x (client data)")
        for at in range(3600, int(day), 3600):  # a pass at least every OFFLOAD_QUIET_FRESH_S keeps the stretch going
            mark(float(at), "later")
        self.assertIsNone(note(day - 1.0), "under 24 hours")
        mark(day + 700.0, OUT + "; owa plan at 50% weekly, limit 45%; items left home: a, b")
        self.assertEqual(note(day + 800.0), "Overflow to the cloud has started nothing in 24 hours: "
                         + OUT + "; owa plan at 50% weekly, limit 45%.")
        self.assertIsNone(note(day + 700.0 + self.serve.OFFLOAD_QUIET_FRESH_S), "the Mac is no longer held")
        mark(day + 900.0, None)
        self.assertIsNone(note(day + 901.0))
        self.quiet.write_text("not json")
        self.assertIsNone(note(day))

    def test_a_gap_in_the_hold_starts_a_new_stretch(self):
        mark, fresh = self.serve.offload_quiet_mark, self.serve.OFFLOAD_QUIET_FRESH_S
        mark(1000.0, "first")
        mark(1000.0 + fresh - 1, "still held")
        self.assertEqual(self.state()["since"], 1000.0)
        mark(1000.0 + 2 * fresh, "held again")
        self.assertEqual((self.state()["since"], self.state()["reason"]), (1000.0 + 2 * fresh, "held again"))

    def test_a_start_that_fails_counts_as_nothing_started(self):
        root = self.project(profile=self.PROFILE)
        with mock.patch.dict(os.environ, accounts(self.base, trusted=(root.parent,))), \
                mock.patch.object(self.cr, "start_cloud", side_effect=RuntimeError("boom")):
            self.tick(now=1000.0)
        self.assertEqual((self.state()["since"], self.state()["reason"]), (1000.0, "the plan route did not start: boom"))
        self.assertEqual([j["stage"] for j in self.jobs()], ["aborted"])

    def test_held_work_alert_carries_the_note_once(self):
        now = time.time()
        self.quiet.write_text(json.dumps({"since": now - self.serve.OFFLOAD_QUIET_S - 5, "at": now - 5, "reason": "owa plan usage unknown"}))
        note = " Overflow to the cloud has started nothing in 24 hours: owa plan usage unknown."
        for mem, hog, want in (("wait for memory", "wait for the CPU", ("wait for memory" + note, "wait for the CPU")),
                               (None, "wait for the CPU", (None, "wait for the CPU" + note)), (None, None, (None, None))):
            with self.subTest(mem=mem, hog=hog), mock.patch.object(self.serve, "mem_alert", return_value=mem), \
                    mock.patch.object(self.serve, "hog_alert", return_value=hog):
                self.serve.MACHINE_ALERTS.update(at=None)
                self.assertEqual(self.serve.machine_alerts(lambda name, fn: fn()), want)
                self.assertEqual(self.serve.machine_alerts(lambda name, fn: fn()), want, "the cached scan adds it no second time")


class PlanComesHomeTest(unittest.TestCase):
    """Sync reads a cloud job by its PR on GitHub, whichever account ran the session."""

    def test_owa_session_syncs_like_any_cloud_job(self):
        import test_board
        case = test_board.CloudSyncTest("test_shop_task_result_home")
        case.setUp()
        self.addCleanup(case.doCleanups)
        with board.locked_board(case.root) as b:
            board.find(b, case.job)["cloudAccount"] = "owa"
        with case.gh([case.pr(state="closed", merged_at="2027-01-02T00:00:00Z")]):
            got = board.cmd_cloud_sync(case.root)
        self.assertEqual([(m["id"], m["state"]) for m in got["moved"]], [(case.job, "MERGED")])


# The reused bases' own tests run in their home modules, not here a second time.
for _base in (tcr.CloudRouteTest, tso.OffloadCloudRouteTest):
    for _name in [n for n in dir(_base) if n.startswith("test_")]:
        for _case in (PlanStartTest, PlanOffloadTest, OffloadQuietTest):
            if issubclass(_case, _base) and _name not in vars(_case):
                setattr(_case, _name, None)
del _base, _case, _name  # a TestCase left in a module name would be loaded as one more class
