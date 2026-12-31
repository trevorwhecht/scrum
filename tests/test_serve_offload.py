"""Job 1889: serve.py offload_tick sends one claimable backlog item to the cloud while this Mac's machine guard holds new
work: the owa API credit (a Managed Agents session, a fake client here) first, then main's cloud credit (`claude
--cloud`, an injected run here). No test reaches the network, `claude`, a real credit file or a Terminal window."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ["SCRUM_MUTE"] = "1"
os.environ.pop("SCRUM_SHOP", None)
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
os.environ.pop("SCRUM_CLOUD_RUNNER_ENV", None)

KEY, GH = "sk-ant-api03-SECRETKEYVALUE", "ghp_SECRETGITHUBTOKEN"
ENV_TEXT = (f"ANTHROPIC_API_KEY={KEY}\nGH_TOKEN={GH}\nMANAGED_AGENT_ID=agent_01ABC\n"
            "MANAGED_ENVIRONMENT_ID=env_01XYZ\nPROVEN=1\n")
AUTO = "# Project\n- Test: x\n- Auto continue: 1\n- Cloud environment: env_abc\n"
URL = "https://platform.claude.com/sessions/sesn_1"


class FakeClient:
    def __init__(self, fail=None):
        self.prompts, self.fail, self.envs, self.starts = [], fail, [], []

    def __call__(self, env):  # stands in for the HttpClient class
        self.envs.append(env)
        return self

    def start(self, prompt, on_session=None, *, resources=(), budget_cents=None, vault_ids=None):
        self.prompts.append(prompt)
        self.starts.append({"resources": resources, "budget_cents": budget_cents,
                            **({"vault_ids": list(vault_ids)} if vault_ids else {})})
        if self.fail:
            raise self.fail
        info = {"id": f"sesn_{len(self.prompts)}", "url": URL}
        if on_session:
            on_session(info)
        return info

    def session(self, session_id):
        return {"ended": False}


class OffloadBase(unittest.TestCase):
    def setUp(self):
        import serve
        self.serve, self.board, self.cr = serve, serve.board, serve.cloud_runner
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.envfile = self.base / "cloud-runner.env"
        self.envfile.write_text(ENV_TEXT)
        self.credits = self.base / "credits"
        self.credits.mkdir()
        self.api_credit(150)
        env = mock.patch.dict(os.environ, SCRUM_CLOUD_RUNNER_ENV=str(self.envfile), SCRUM_FREE_RAM="5",
                              SCRUM_REGISTRY=str(self.base / "projects.json"), SCRUM_PULSE=str(self.base / "pulse.log"),
                              SCRUM_COOLDOWN=str(self.base / "cooldown"),
                              GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        env.start()
        self.addCleanup(env.stop)
        self.projects = {}
        self.client = FakeClient()
        self.real_start_cloud = self.cr.start_cloud
        for p in (mock.patch.object(self.board, "projects", side_effect=lambda: dict(self.projects)),
                  mock.patch.object(self.board, "session_alive_fn", return_value=lambda job: False),
                  mock.patch.object(serve, "credit_dir", return_value=self.credits),
                  mock.patch.object(self.cr, "HttpClient", side_effect=lambda env: self.client(env)),
                  mock.patch.object(serve, "run_terminal", side_effect=AssertionError("no Terminal window")),
                  mock.patch.object(self.cr, "start_cloud", side_effect=AssertionError("no real claude --cloud in tests"))):
            p.start()
            self.addCleanup(p.stop)
        for d in (serve.OFFLOAD_RETRY_AT, serve.OFFLOAD_SETTLE_AT, serve.OFFLOAD_SKIP_LOGGED):
            d.clear()
            self.addCleanup(d.clear)

    # --- fixtures ---
    def api_credit(self, left, expires="2099-01-01T00:00:00Z"):
        (self.credits / "api-credit.json").write_text(
            json.dumps({"grant_usd": 200, "expires_at": expires, "spent_usd": 200 - left}))

    def cloud_credit(self, usd=100, dispatched=0):
        (self.credits / "cloud-credit.json").write_text(json.dumps(
            {"usd": usd, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "dispatched": dispatched}))

    def project(self, name="mm", items=("Fix the widget",), jobs=(), profile=AUTO):
        """A registered git repo `name` whose backlog holds `items` (each with a pre-written spec naming its own file)."""
        repo = self.base / name
        root = repo / "scrum"
        (root / "jobs").mkdir(parents=True)
        (root / "backlog-specs").mkdir()
        (root / "project.md").write_text(profile)
        (root / "backlog.md").write_text("# Backlog\n" + "".join(f"- [ ] {t}\n" for t in items))
        for i, text in enumerate(items):
            self.board.spec_path(root, text).write_text(f"# Spec\n\n## Likely files\n- `src/f{i}.py`\n")
        (root / "board.json").write_text(json.dumps({"jobs": [dict({"reason": None}, **j) for j in jobs]}))
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", f"https://github.com/trevorwhecht/{name}.git"],
                       check=True)
        self.projects[name] = repo
        return root

    def tick(self, name="mm", now=None):
        repo = self.projects[name]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.serve.offload_tick(name, repo, repo / "scrum", self.board.read_board(repo / "scrum")["jobs"], now=now)
        return err.getvalue()

    def jobs(self, name="mm"):
        return self.board.read_board(self.projects[name] / "scrum")["jobs"]

    def backlog(self, name="mm"):
        return (self.projects[name] / "scrum" / "backlog.md").read_text()

    def logs(self):
        path = self.board.processes_path()
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def assert_nothing(self, name="mm"):
        self.assertEqual(self.jobs(name), [])
        self.assertNotIn("- [x]", self.backlog(name))
        self.assertEqual(self.client.prompts, [])

    def assert_offloaded(self, name="mm"):
        job, = self.jobs(name)
        self.assertEqual((job["stage"], job["runner"], job["cloud"]), ("cloud", "api", URL))
        return job


class OffloadTriggerTest(OffloadBase):
    def test_ram_and_cpu_holds_offload(self):
        holds = ({"SCRUM_FREE_RAM": "5"}, {"SCRUM_VM_PRESSURE": "4"}, {"SCRUM_CPU_BUSY_PCT": "99"},
                 {"SCRUM_CPU_LOAD_PCT": "350"})
        for n, hold in enumerate(holds):
            with self.subTest(hold=hold), mock.patch.dict(os.environ, {"SCRUM_FREE_RAM": "100", **hold}):
                self.project(f"p{n}")
                self.tick(f"p{n}")
                self.assert_offloaded(f"p{n}")
                del self.projects[f"p{n}"]  # off the registry, so its cloud job leaves the cap
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), \
                mock.patch.object(self.serve, "cpu_hot", return_value=True):  # machine_ok passes, launch load too high
            self.project("hot")
            self.tick("hot")
            self.assert_offloaded("hot")
            del self.projects["hot"]
        with mock.patch.object(self.board, "machine_ok", return_value="swap used 40.0% of RAM (> 25%)"):
            self.project("swap")
            self.tick("swap")
            self.assert_offloaded("swap")

    def test_vault_attaches_only_when_set(self):  # job 1946
        self.project("a")
        self.tick("a")
        self.assertNotIn("vault_ids", self.client.starts[-1])
        self.envfile.write_text(ENV_TEXT + "MANAGED_VAULT_ID=vlt_9\n")
        self.project("b")
        self.tick("b")
        self.assertEqual(self.client.starts[-1]["vault_ids"], ["vlt_9"])

    def test_machine_room_offloads_too(self):  # job 1917 flipped test_machine_room_does_not_offload: a worker now
        self.project()
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), mock.patch.object(self.serve, "cpu_hot", return_value=False):
            self.tick()
        self.assert_offloaded()

    def test_cooldown_still_offloads(self):
        """Cool down cools only this Mac: the cloud runner still claims under it (Trevor 2026-12-05); a session-cap refusal holds it."""
        self.project()
        with mock.patch.object(self.board, "machine_ok", return_value="3 sessions running (ceiling 3)"):
            self.tick()
        self.assert_nothing()
        (self.base / "cooldown").write_text("")
        self.tick()
        self.assert_offloaded()

    def test_no_git_and_excluded_projects_skip(self):
        for n, profile in enumerate((AUTO + "- Git: none\n", AUTO + "- Base branch: dev\n", AUTO + "- Dev: docker compose up\n",
                                     AUTO + "- Runs on: main\n", AUTO.replace("- Auto continue: 1\n", ""))):
            with self.subTest(profile=profile):
                self.project(f"x{n}", profile=profile)
                self.tick(f"x{n}")
                self.assert_nothing(f"x{n}")

    def test_disk_hold_offloads(self):
        self.project()
        with mock.patch.object(self.board, "machine_ok", return_value="free disk 5 GB (< 10 GB)"):
            self.tick()
        self.assert_offloaded()

    def test_session_cap_does_not_offload(self):
        self.project()
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), \
                mock.patch.object(self.board, "live_sessions", return_value=self.board.MAX_SESSIONS):
            self.tick()
        self.assert_nothing()

    def test_noop_under_unittest_without_env(self):
        self.project()
        boom = AssertionError("offload_tick must return before any read")
        with mock.patch.dict(os.environ), mock.patch.object(self.board, "machine_ok", side_effect=boom), \
                mock.patch.object(self.serve, "credit_status", side_effect=boom), \
                mock.patch.object(self.cr, "read_env", side_effect=boom):
            os.environ.pop("SCRUM_CLOUD_RUNNER_ENV")
            self.tick()
        self.assert_nothing()


class OffloadClaimTest(OffloadBase):
    def cloud_jobs(self, n, **extra):
        return [{"id": f"{100 + i}-c{i}", "stage": "cloud", **extra} for i in range(n)]

    def test_cap_of_four_in_flight_holds(self):
        self.project("other", items=(), jobs=self.cloud_jobs(4))
        self.project()
        self.tick()
        self.assert_nothing()
        self.project("three", items=(), jobs=self.cloud_jobs(3))
        del self.projects["other"]
        self.tick()
        self.assert_offloaded()

    def test_shop_jobs_do_not_count_toward_cap(self):
        self.project("other", items=(), jobs=self.cloud_jobs(4, shop="4242"))
        self.project()
        self.tick()
        self.assert_offloaded()

    def test_skip_leaves_main_only_and_digest_items(self):
        items = ("Runs on: main. Fix the printer", "Apply digests/012/proposals.json p1", "Fix the widget")
        self.project(items=items)
        self.tick()
        job = self.assert_offloaded()
        self.assertEqual(job["title"], "Fix the widget")
        self.assertIn("- [ ] Runs on: main. Fix the printer\n- [ ] Apply digests/012/proposals.json p1\n", self.backlog())

    def simple_items(self, *items, name="mm", likely="src/f.py"):
        """project() with each item's spec written under its text without the `[n] ` points marker."""
        root = self.project(name, items=items)
        for text in items:
            self.board.spec_path(root, self.board.read_backlog(root)[1][items.index(text)]["text"]).write_text(
                f"# Spec\n\n## Likely files\n- `{likely}`\n")
        return root

    def assert_home(self, cases):
        """Each (item, likely file, offloaded?) in its own project: offloaded items are claimed, the rest stay open."""
        for n, (item, likely, offloaded) in enumerate(cases):
            with self.subTest(item=item, likely=likely):
                self.simple_items(item, name=f"h{n}", likely=likely)
                self.tick(f"h{n}")
                if offloaded:
                    self.assert_offloaded(f"h{n}")
                else:
                    self.assertEqual(self.jobs(f"h{n}"), [])  # client.prompts holds earlier subTests' offloads
                    self.assertIn(f"- [ ] {item}\n", self.backlog(f"h{n}"))
                del self.projects[f"h{n}"]  # off the registry, so its cloud job leaves the cap

    def test_skip_takes_items_naming_claude_path(self):  # job 1971: _simple_verdict refuses a repo .claude/ path
        self.assert_home((("[1] Fix .claude/skills/x/SKILL.md", "src/f.py", True),
                          ("[2] Fix the doohickey", ".claude/agents/a.md", True),
                          ("[1] Fix ~/.claude/scrum-map.md wording", "src/f.py", False),
                          ("[1] Fix $HOME/.claude/scrum-map.md wording", "src/f.py", False),
                          ("[1] Fix .claude/agents/a.md. Lane: simple.", "src/f.py", True)))

    def test_skip_honours_lane_pin(self):  # job 1971: a feature.md Lane: pin decides before points and estimate
        self.assert_home((("[1] Fix the gadget. Lane: fast.", "src/f.py", True),
                          ("[2] Fix the sprocket. Lane: bigboy.", "src/f.py", False),  # job 2486: cloud-claim leaves it home
                          ("[3] Fix the widget. Lane: simple.", "src/f.py", False),
                          ("Fix the gizmo. Lane: simple.", "src/f.py", False),
                          ("[1] Fix the gadget, quoting `Lane: fast`", "src/f.py", False),
                          ("[1] Fix the gadget. Lane: simple or fast", "src/f.py", False)))

    def test_skip_takes_five_point_items_naming_a_file(self):  # job 2225: board._simple_verdict refuses 5 points
        for name, item, home in (("v", "[5] Fix src/g.py wording", False), ("w", "[3] Fix src/g.py wording", True)):
            with self.subTest(item=item):
                root = self.simple_items(item, name=name)
                (root.parent / "src").mkdir()
                (root.parent / "src" / "g.py").write_text("x\n")
                self.tick(name)
                if home:
                    self.assertEqual(self.jobs(name), [])
                else:
                    self.assert_offloaded(name)

    def test_skip_leaves_simple_items_home(self):
        self.simple_items("[1] Fix the gadget", "[2] Fix the gizmo", "[3] Fix the widget")
        self.tick()
        job = self.assert_offloaded()
        self.assertEqual(job["title"], "Fix the widget")
        self.assertIn("- [ ] [1] Fix the gadget\n- [ ] [2] Fix the gizmo\n", self.backlog())
        root = self.simple_items("Fix src/g.py wording", name="u")  # job 1986: unpointed, names an existing file
        (root.parent / "src").mkdir()
        (root.parent / "src" / "g.py").write_text("x\n")
        self.tick("u")
        self.assertEqual(self.jobs("u"), [])
        self.assertIn("- [ ] Fix src/g.py wording\n", self.backlog("u"))

    def expires_in(self, days):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + days * 86400))

    def test_owa_behind_pace_sends_simple_items_to_the_cloud(self):
        self.api_credit(150, expires=self.expires_in(3))  # 90% of the window gone, 25% spent
        self.simple_items("[1] Fix the gadget. Lane: simple.")
        self.tick()
        job = self.assert_offloaded()
        self.assertEqual(job["title"], "Fix the gadget. Lane: simple.")
        self.assertEqual(job["apiCap"], 4)  # the simple cap, not $20

    def test_task_lane_stays_home(self):
        """Job 2976: a `Lane: task.` (Lilguy lane) item never goes to the cloud runner, even while owa is behind pace."""
        self.api_credit(150, expires=self.expires_in(3))
        self.simple_items("[1] Lane: task. text Nick that the order is ready", "[3] Fix the widget")
        self.tick()
        self.assertEqual(self.assert_offloaded()["title"], "Fix the widget")
        self.assertIn("- [ ] [1] Lane: task. text Nick that the order is ready\n", self.backlog())

    def test_task_lane_in_spec_only_stays_home(self):
        """Job 2976 round 1: an item whose pre-written spec alone pins `Lane: task` never goes to the cloud runner."""
        self.api_credit(150, expires=self.expires_in(3))
        root = self.simple_items("[1] Text Nick that the order is ready", "[3] Fix the widget")
        spec = self.board.spec_path(root, "Text Nick that the order is ready")
        spec.write_text("# Spec\nLane: task\n\n## Likely files\n- `src/f.py`\n")
        self.tick()
        self.assertEqual(self.assert_offloaded()["title"], "Fix the widget")
        self.assertIn("- [ ] [1] Text Nick that the order is ready\n", self.backlog())

    def test_owa_on_pace_keeps_simple_items_home(self):
        self.api_credit(15, expires=self.expires_in(3))  # 90% of the window gone, 92.5% spent
        self.simple_items("[1] Fix the gadget. Lane: simple.")
        self.tick()
        self.assert_nothing()

    def test_skip_takes_pointed_items_with_hard_stop_word(self):
        self.simple_items("[1] Fix the checkout total")
        self.tick()
        self.assertEqual(self.assert_offloaded()["title"], "Fix the checkout total")

    def test_skip_takes_items_over_simple_estimate(self):
        names = " ".join(f"src/m{i}.py" for i in range(11))
        root = self.simple_items(f"[2] Fix {names}")
        for i in range(11):
            (root.parent / "src").mkdir(exist_ok=True)
            (root.parent / "src" / f"m{i}.py").write_text("x\n")
        self.tick()
        self.assertEqual(len(self.jobs()), 1)


class OffloadSetupTest(OffloadBase):
    def asked(self, name="mm"):
        job, = [j for j in self.jobs(name) if j["stage"] == "needs-human"]
        return job

    def test_missing_env_asks_once(self):
        self.envfile.unlink()
        self.project(items=("Fix the widget", "Fix the gadget"))
        self.tick()
        job = self.asked()
        self.assertEqual(job["stopTitle"], "CLOUD_SETUP")
        for name in ("cloud-runner.env", "ANTHROPIC_API_KEY", "GH_TOKEN", "MANAGED_AGENT_ID", "MANAGED_ENVIRONMENT_ID",
                     "PROVEN"):
            self.assertIn(name, job["question"])
        self.assertEqual([o["command"] for o in job["options"]],
                         [f"abort {job['id']} --requeue", f"abort {job['id']} --cascade"])
        self.assertEqual(job["recommend"]["key"], "a")
        self.assertFalse(self.board.unreadable_question(job["question"]), job["question"])  # 40 words, no path
        stop = (self.projects["mm"] / "scrum" / "jobs" / job["id"] / "stop.md").read_text()
        self.assertIn(str(self.envfile).replace(str(Path.home()), "~", 1), stop)
        self.tick()
        self.tick()
        self.assertEqual(len(self.jobs()), 1)
        self.assertEqual(self.client.prompts, [])

    def test_unproven_env_asks(self):
        self.envfile.write_text(ENV_TEXT.replace("PROVEN=1\n", ""))
        self.project()
        self.tick()
        job = self.asked()
        self.assertIn("PROVEN", job["question"])
        self.assertNotIn("GH_TOKEN", job["question"])
        for value in (KEY, GH, "agent_01ABC", "env_01XYZ"):
            self.assertNotIn(value, json.dumps(self.jobs()))
        self.assertEqual(self.client.prompts, [])

    def test_open_setup_stop_holds_offload(self):
        """A CLOUD_SETUP stop holds only a claim that is not on an api account with complete, proven keys."""
        self.project("other", items=(), jobs=[{"id": "100-x", "stage": "needs-human", "stopTitle": "CLOUD_SETUP",
                                               "question": "q", "options": []}])
        self.project("overload")
        self.tick("overload")  # the RAM gate holds
        self.assert_offloaded("overload")
        self.project("worker")
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), mock.patch.object(self.serve, "cpu_hot", return_value=False):
            self.tick("worker")
        self.assert_offloaded("worker")

        def held(name, reason):
            self.project(name)
            self.tick(name)
            self.assertEqual(self.jobs(name), [])  # no job claimed, so no second setup stop either
            self.assertIn("- [ ] Fix the widget\n", self.backlog(name))
            self.assertEqual(len(self.client.prompts), 2)  # only the two offloads above
            self.assertEqual([l["reason"] for l in self.logs() if l.get("repo") == os.path.realpath(self.projects[name])], [reason])

        self.envfile.write_text(ENV_TEXT.replace("PROVEN=1\n", ""))
        held("unproven", "no route: a CLOUD_SETUP stop is open")
        self.envfile.write_text(ENV_TEXT)
        self.api_credit(0.5)  # the api credit out, the cloud credit usable
        self.cloud_credit()
        with mock.patch.object(self.cr, "start_cloud", side_effect=RuntimeError("no real claude --cloud")):
            held("cloudonly", "no route: a CLOUD_SETUP stop is open")
        self.api_credit(150)
        self.project("full", items=(), jobs=[{"id": f"{200 + i}-c", "stage": "cloud"} for i in range(2)])  # 2 + 2 above
        held("capped", "in-flight cap reached")

    def test_base_stubs_start_cloud(self):
        """Job 2217: with no test-local patch, the cloud-credit route reaches OffloadBase's stub, never `claude --cloud`."""
        self.api_credit(0.5)  # the api credit out, the cloud credit usable
        self.cloud_credit()
        self.project()
        clouds, real_run = [], subprocess.run

        def run(argv, *a, **k):  # cloud_runner.subprocess is the shared module: board's git calls pass through
            if "--cloud" in argv:
                clouds.append(argv)
                raise AssertionError("claude --cloud ran")
            return real_run(argv, *a, **k)
        with mock.patch.object(self.cr.subprocess, "run", side_effect=run):
            self.tick()
        self.assertEqual(clouds, [])
        self.assertEqual(self.cr.start_cloud.call_count, 1)
        with self.assertRaisesRegex(AssertionError, "no real claude --cloud in tests"):
            self.cr.start_cloud()
        self.assertEqual([j for j in self.jobs() if j["stage"] == "cloud"], [])
        self.assertTrue(callable(self.real_start_cloud))
        self.assertNotIsInstance(self.real_start_cloud, mock.Mock)


class OffloadCloudRouteTest(OffloadBase):
    def setUp(self):
        super().setUp()
        self.api_credit(0.5)
        self.runs = []
        real = self.real_start_cloud

        def run(argv, **kw):
            self.runs.append(argv)
            return subprocess.CompletedProcess(argv, 0, "https://claude.ai/code/session_ABC\n", None)
        p = mock.patch.object(self.cr, "start_cloud", side_effect=lambda *a, **k: real(*a, **dict(k, run=run)))
        p.start()
        self.addCleanup(p.stop)

    def skipped(self):
        return [l for l in self.logs() if l["result"] == "offload skipped"]

    def test_cloud_route_dispatches(self):
        self.cloud_credit(dispatched=1)
        self.project()
        self.tick()
        job, = self.jobs()
        self.assertEqual((job["stage"], job["cloud"]), ("cloud", "https://claude.ai/code/session_ABC"))
        self.assertEqual(len(self.runs), 1)
        self.assertEqual(json.loads((self.credits / "cloud-credit.json").read_text())["dispatched"], 2)
        self.assertEqual([(l["result"], l["credit"]) for l in self.logs()], [("offload", "cloud")])

    def test_failed_cloud_check_logs_once(self):
        self.project()
        self.tick()
        self.tick()
        self.assert_nothing()
        self.assertEqual(len(self.skipped()), 1)
        self.assertIn("cloud credit unknown", self.skipped()[0]["reason"])
        self.cloud_credit(usd=30, dispatched=1)  # a new reason: one more line
        self.tick()
        self.tick()
        self.assertEqual(len(self.skipped()), 2)
        self.assertEqual(self.runs, [])

    def test_skip_line_repeats_only_after_an_hour(self):
        self.cloud_credit(usd=30, dispatched=1)
        self.project()
        self.tick()
        self.tick()
        self.assertEqual(len(self.skipped()), 1)
        key, = self.serve.OFFLOAD_SKIP_LOGGED
        self.serve.OFFLOAD_SKIP_LOGGED[key] -= self.serve.OFFLOAD_SKIP_EVERY
        self.tick()
        self.assertEqual(len(self.skipped()), 2)

    def test_worker_claim_prefix_is_the_same_reason_once_an_hour(self):
        log = self.serve.offload_skip_log
        t = time.time()
        log("mm", self.base, "cloud credit unknown", t)
        log("mm", self.base, "no route: " + self.serve.OFFLOAD_WORKER_PREFIX + "cloud credit unknown", t + 1)
        self.assertEqual(len(self.skipped()), 1)

    def test_spent_expired_unknown_api_with_unknown_cloud_logs_once_a_day(self):
        log = self.serve.offload_skip_log
        t = time.time()
        r = "no route: owa api credit spent, main api credit expired; cloud credit unknown: type it on the dashboard"
        log("mm", self.base, r, t)
        log("mm", self.base, r, t + self.serve.OFFLOAD_SKIP_EVERY + 1)
        self.assertEqual(len(self.skipped()), 1)
        log("mm", self.base, r, t + self.serve.OFFLOAD_SKIP_DAY + 1)
        self.assertEqual(len(self.skipped()), 2)
        log("mm", self.base, "no route: owa api credit under $3.50 after $5.00 held, main api credit spent; cloud credit unknown",
            t + 5)
        log("mm", self.base, "no route: owa api credit under $3.50 after $5.00 held, main api credit spent; cloud credit unknown",
            t + 5 + self.serve.OFFLOAD_SKIP_EVERY + 1)
        self.assertEqual(len(self.skipped()), 4)  # a held clause or a known cloud credit keeps the hourly line
        log("mm", self.base, "no route: owa api credit spent; cloud credit at its $5 + $1 a job floor", t + 9)
        log("mm", self.base, "no route: owa api credit spent; cloud credit at its $5 + $1 a job floor",
            t + 9 + self.serve.OFFLOAD_SKIP_EVERY + 1)
        self.assertEqual(len(self.skipped()), 6)

    def test_held_list_is_not_part_of_the_dedupe_key(self):
        log = self.serve.offload_skip_log
        t = time.time()
        r = "no route: owa api credit spent, main api credit spent; cloud credit unknown"
        log("mm", self.base, r + "; held jobs left: 3001: files busy", t)
        log("mm", self.base, r + "; held jobs left: 3002: files busy", t + self.serve.OFFLOAD_SKIP_EVERY + 100)
        lines = self.skipped()
        self.assertEqual(len(lines), 1)
        self.assertIn("; held jobs left: 3001: files busy", lines[0]["reason"])

    def test_machine_hold_logs_once_while_its_reading_moves(self):
        self.project()
        for reading in ("3 sessions running (ceiling 3)", "4 sessions running (ceiling 4)"):
            with mock.patch.object(self.board, "machine_ok", return_value=reading):
                self.tick()
        self.assertEqual([l["reason"] for l in self.skipped()], ["machine hold: session_cap(3/3)", "machine hold: session_cap(4/4)"])

    def test_every_item_left_home_logs_nothing_claimable(self):
        self.cloud_credit()
        self.project(items=("Run it. Runs on: main",))
        with mock.patch.object(self.board, "cmd_cloud_claim", return_value={"claimed": []}):
            self.tick()
        self.assertEqual([l["reason"] for l in self.skipped()], ["nothing claimable"])

    def test_held_dollars_moving_is_the_same_reason(self):
        self.api_credit(0.5)
        self.project()
        for name, cap in (("other", 5), ("more", 1)):
            self.project(name, items=(), jobs=[{"id": "100-c", "stage": "cloud", "apiSession": "s", "apiCap": cap,
                                                "apiAccount": "owa"}])
            self.tick()
        line, = self.skipped()
        self.assertIn("after $5.00 held", line["reason"])

    def test_in_flight_cap_and_excluded_project_log_their_reason(self):
        self.project("busy", items=(), jobs=[{"id": f"{100 + i}-c", "stage": "cloud"} for i in range(4)])
        self.project()
        self.tick()
        self.project("plain", profile=AUTO.replace("- Auto continue: 1\n", ""))
        self.tick("plain")
        capped, excluded = [l["reason"] for l in self.skipped()]
        self.assertEqual(capped, "in-flight cap reached")
        self.assertTrue(excluded.startswith("no route: project is not offloadable"), excluded)

    def test_a_restart_does_not_repeat_a_skip_line(self):
        self.cloud_credit(usd=30, dispatched=1)
        self.project()
        t = time.time()
        self.tick(now=t)
        self.serve.OFFLOAD_SKIP_LOGGED.clear()  # a serve.py restart starts with an empty dict
        self.tick(now=t + 128)
        self.assertEqual(len(self.skipped()), 1)
        self.serve.OFFLOAD_SKIP_LOGGED.clear()
        self.tick(now=t + 3600)
        self.assertEqual(len(self.skipped()), 2)

    def test_not_offloadable_logs_once_a_day_across_restarts(self):
        self.project(profile=AUTO.replace("- Auto continue: 1\n", ""))
        t = time.time()
        self.tick(now=t)
        self.tick(now=t + 3600)
        self.serve.OFFLOAD_SKIP_LOGGED.clear()
        self.tick(now=t + 86399)
        self.assertEqual(len(self.skipped()), 1)
        self.tick(now=t + 86400)
        self.assertEqual(len(self.skipped()), 2)

    def test_a_bad_skip_file_still_logs_and_is_rewritten(self):
        self.project(profile=AUTO.replace("- Auto continue: 1\n", ""))
        saved = self.base / "offload-skips.json"
        for bad in ("not json", '{"a": 1}', '[["mm"]]', '[["mm", "r", "x"]]'):
            saved.write_text(bad)
            self.serve.OFFLOAD_SKIP_LOGGED.clear()
            self.tick()
            self.assertEqual([row[0] for row in json.loads(saved.read_text())], ["mm"], bad)
        self.assertEqual(len(self.skipped()), 4)

    def test_behind_pace(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 7, tzinfo=timezone.utc)
        e = lambda spent: {"grant_usd": 100, "spent_usd": spent, "expires_at": (now + timedelta(days=15)).isoformat()}
        self.assertTrue(self.cr.behind_pace(e(49), now))   # half elapsed, 49% spent
        self.assertFalse(self.cr.behind_pace(e(50), now))
        self.assertFalse(self.cr.behind_pace(None, now))
        self.assertFalse(self.cr.behind_pace(dict(e(0), expires_at=(now - timedelta(days=1)).isoformat()), now))

    def test_no_cloud_environment_skips(self):
        self.cloud_credit()
        self.project(profile=AUTO.replace("- Cloud environment: env_abc\n", ""))
        self.tick()
        self.tick()
        self.assert_nothing()
        self.assertEqual([l["reason"] for l in self.skipped()], ["no Cloud environment line in project.md"])
        self.assertEqual(self.runs, [])


class OffloadFailTest(OffloadBase):
    def test_failed_start_requeues_and_backs_off(self):
        self.client.fail = RuntimeError(f"HTTP 401 for key {KEY}")
        self.project()
        now = time.time()
        self.tick(now=now)
        job, = self.jobs()
        self.assertEqual(job["stage"], "aborted")
        self.assertEqual(job["reason"], "requeue: cloud offload did not start: HTTP 401 for key ***")
        self.assertEqual(self.backlog(), "# Backlog\n- [ ] Fix the widget\n")  # reopened in place, not a new line
        self.assertTrue(self.board.spec_path(self.projects["mm"] / "scrum", "Fix the widget").is_file())
        self.tick(now=now + self.cr.RETRY_EVERY - 1)
        self.assertEqual(len(self.client.prompts), 1)
        self.client.fail = None
        self.tick(now=now + self.cr.RETRY_EVERY + 1)
        self.assertEqual(len(self.client.prompts), 2)
        self.assertNotIn(KEY, (self.base / "pulse.log").with_name("processes.log").read_text()
                         if self.board.processes_path().exists() else "")

    def test_error_after_stage_cloud_never_requeues(self):
        real = self.cr.start_api

        def start_then_fail(*a, **k):
            real(*a, **k)  # the session started and the job is in stage cloud
            raise OSError("disk full")

        self.project()
        with mock.patch.object(self.cr, "start_api", side_effect=start_then_fail):
            err = self.tick()
        job = self.assert_offloaded()
        self.assertNotIn("requeue", str(job.get("reason")))
        self.assertIn("- [x] Fix the widget", self.backlog())
        self.assertIn("left in cloud", err)

    def test_offload_logged(self):
        self.project()
        self.tick()
        job = self.assert_offloaded()
        self.assertEqual(self.client.envs[0]["ANTHROPIC_API_KEY"], KEY)
        line, = self.logs()
        self.assertEqual((line["process"], line["result"], line["job"], line["credit"], line["repo"]),
                         ("Cloud jobs", "offload", job["id"], "api", os.path.realpath(self.projects["mm"])))
        prompt, = self.client.prompts
        self.assertIn("/workspace/scrum-tooling/skills/trevskills-scrum/lanes/cloud.md", prompt)  # job 1917's API prompt
        self.assertIn(f"API job deltas for job {job['id']}, from /workspace/mm.", prompt)
        self.assertTrue(prompt.endswith(
            "\n\n" + (self.projects["mm"] / "scrum" / "jobs" / job["id"] / "feature.md").read_text()))
        for value in (KEY, GH):
            self.assertNotIn(value, prompt)

    def test_settles_every_five_minutes(self):
        prices = mock.patch.dict(self.board.PRICES_USD_PER_MTOK, {"opus": (5, 25, 0.5, 6.25), "sonnet": (3, 15, 0.3, 3.75), "haiku": (1, 5, 0.1, 1.25)})  # a reprice must not move these literals
        prices.start()
        self.addCleanup(prices.stop)
        self.project()
        self.tick()
        job = self.assert_offloaded()
        ended = {"ended": True, "model": "claude-opus-4-6", "usage": {"output_tokens": 40_000}, "runtime_s": 0}
        asked = []
        self.client.session = lambda sid: asked.append(sid) or ended
        now = time.time()
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"):  # room again: settling still runs
            self.tick(now=now)
            self.tick(now=now + 10)
        self.assertEqual(asked, [job["apiSession"]])
        self.assertEqual(json.loads((self.credits / "api-credit.json").read_text())["owa"]["spent_usd"], 51)
        self.assertEqual([(l["result"], l.get("cost")) for l in self.logs() if l["result"] != "offload skipped"],
                         [("offload", None), ("spent", 1.0)])


MAIN_KEY = "sk-ant-api03-MAINSECRETVALUE"
MAIN_ENV = f"ANTHROPIC_API_KEY_MAIN={MAIN_KEY}\nMANAGED_AGENT_ID_MAIN=agent_main\nMANAGED_ENVIRONMENT_ID_MAIN=env_main\n"


class OffloadAccountSwapTest(OffloadBase):
    """Job 2132: main's Console API credit beside owa's. The one that expires first with balance runs, on that
    account's key and ids, and its cost is booked to that account."""

    def credits_file(self, owa_left, main_left, owa_expires="2099-01-01T00:00:00Z", main_expires="2099-02-01T00:00:00Z"):
        (self.credits / "api-credit.json").write_text(json.dumps({
            "owa": {"grant_usd": 200, "expires_at": owa_expires, "spent_usd": 200 - owa_left},
            "main": {"grant_usd": 200, "expires_at": main_expires, "spent_usd": 200 - main_left}}))

    def test_owa_out_runs_on_main_with_mains_key(self):
        self.envfile.write_text(ENV_TEXT + MAIN_ENV)
        self.credits_file(0.5, 200)
        self.project()
        self.tick()
        job = self.assert_offloaded()
        self.assertEqual(job["apiAccount"], "main")
        env, = self.client.envs
        self.assertEqual((env["ANTHROPIC_API_KEY"], env["MANAGED_AGENT_ID"], env["MANAGED_ENVIRONMENT_ID"]),
                         (MAIN_KEY, "agent_main", "env_main"))
        self.assertEqual(self.client.starts[0]["budget_cents"], 2000)
        self.assertEqual([(l["result"], l["credit"], l.get("account")) for l in self.logs()], [("offload", "api", "main")])
        for value in (KEY, MAIN_KEY, GH):
            self.assertNotIn(value, json.dumps(self.jobs()) + self.client.prompts[0])

    def test_soonest_expiry_goes_first(self):
        self.envfile.write_text(ENV_TEXT + MAIN_ENV)
        self.credits_file(150, 200, main_expires="2098-01-01T00:00:00Z")  # main's ends before owa's
        self.project()
        self.tick()
        self.assertEqual(self.assert_offloaded()["apiAccount"], "main")
        self.credits_file(150, 200, owa_expires="2097-01-01T00:00:00Z")
        self.project("b")
        self.tick("b")
        self.assertEqual(self.assert_offloaded("b")["apiAccount"], "owa")
        self.assertEqual(self.client.envs[1]["ANTHROPIC_API_KEY"], KEY)

    def test_held_dollars_count_per_account(self):
        self.envfile.write_text(ENV_TEXT + MAIN_ENV)
        self.credits_file(25, 200)  # owa: $25 - $1 floor leaves $24, $22 held by a running owa job: $2 is under $2.50
        self.project("other", items=(), jobs=[{"id": "100-held", "stage": "cloud", "runner": "api",
                                               "apiSession": "sesn_9", "apiCap": 22}])
        self.project()
        self.tick()
        self.assertEqual(self.assert_offloaded()["apiAccount"], "main")

    def test_main_without_keys_asks_for_mains_setup(self):
        self.credits_file(0.5, 200)  # only main's credit is left, and cloud-runner.env has no main key
        self.project()
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), mock.patch.object(self.serve, "cpu_hot", return_value=False):
            self.tick()  # a worker claim never asks
        self.assert_nothing()
        self.tick()  # the RAM gate holds: an overload claim asks for main's keys
        job, = self.jobs()
        self.assertEqual(job["stopTitle"], "CLOUD_SETUP")
        for name in ("ANTHROPIC_API_KEY_MAIN", "MANAGED_AGENT_ID_MAIN", "MANAGED_ENVIRONMENT_ID_MAIN"):
            self.assertIn(name, job["question"])
        self.assertNotIn("GH_TOKEN", job["question"])
        stop = (self.projects["mm"] / "scrum" / "jobs" / job["id"] / "stop.md").read_text()
        self.assertIn("cloud_runner.py setup main", stop)
        self.assertEqual(self.client.prompts, [])

    def test_settle_books_mains_session_to_main(self):
        self.envfile.write_text(ENV_TEXT + MAIN_ENV)
        self.credits_file(0.5, 200)
        self.project()
        self.tick()
        job = self.assert_offloaded()
        self.client.session = lambda sid: {"ended": True, "cost_usd": 2.5}
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"):
            self.tick(now=time.time())
        saved = json.loads((self.credits / "api-credit.json").read_text())
        self.assertEqual((saved["owa"]["spent_usd"], saved["main"]["spent_usd"]), (199.5, 2.5))
        self.assertEqual(self.jobs()[0]["apiCost"], 2.5)
        self.assertEqual([e["ANTHROPIC_API_KEY"] for e in self.client.envs], [MAIN_KEY, MAIN_KEY],
                         "the session is read with the key of the account that ran it")
        self.assertEqual(job["apiAccount"], "main")


class OffloadAutoSetupTest(OffloadBase):
    """Job 2264: an account whose key is saved but whose MANAGED_* ids are missing runs cloud_runner.setup itself, at
    most once per RETRY_EVERY, and its open CLOUD_SETUP stop is requeued once account_missing returns nothing."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(self.serve, "OFFLOAD_SETUP_AT", {})
        p.start()
        self.addCleanup(p.stop)
        (self.credits / "api-credit.json").write_text(json.dumps({  # only main's credit is left
            "owa": {"grant_usd": 200, "expires_at": "2099-01-01T00:00:00Z", "spent_usd": 199.5},
            "main": {"grant_usd": 200, "expires_at": "2099-02-01T00:00:00Z", "spent_usd": 0}}))
        self.envfile.write_text(ENV_TEXT + f"ANTHROPIC_API_KEY_MAIN={MAIN_KEY}\n")  # main's key saved, no ids
        self.calls = []

    def failing_setup(self, client=None, account="owa"):
        self.calls.append(account)
        return 1

    def working_setup(self, client=None, account="owa"):
        self.calls.append(account)
        self.cr.write_env({"MANAGED_AGENT_ID_MAIN": "agent_main", "MANAGED_ENVIRONMENT_ID_MAIN": "env_main"}, self.envfile)
        return 0

    def stop(self):
        job, = [j for j in self.jobs() if j["stage"] == "needs-human"]
        return job

    def test_setup_runs_once_per_retry_and_requeues_the_stop(self):
        self.project(items=("Fix the widget", "Fix the gadget"))
        t0 = time.time()
        with mock.patch.object(self.cr, "setup", side_effect=self.failing_setup):
            self.tick(now=t0)
            self.assertEqual(self.calls, ["main"])
            stop = self.stop()
            self.assertEqual(stop["stopTitle"], "CLOUD_SETUP")
            self.assertIn("use the main API credit", stop["question"])
            self.assertIn("MANAGED_AGENT_ID_MAIN", stop["question"])
            self.tick(now=t0 + 60)  # a failed setup is not retried within RETRY_EVERY
            self.assertEqual(self.calls, ["main"])
            self.assertEqual(self.stop()["id"], stop["id"])
        with mock.patch.object(self.cr, "setup", side_effect=self.working_setup):
            self.tick(now=t0 + self.cr.RETRY_EVERY)
        self.assertEqual(self.calls, ["main", "main"])
        old = [j for j in self.jobs() if j["id"] == stop["id"]][0]
        self.assertEqual((old["stage"], old["reason"]), ("aborted", "requeue: cloud setup finished"))
        new, = [j for j in self.jobs() if j["stage"] == "cloud"]
        self.assertEqual((new["title"], new["apiAccount"]), ("Fix the widget", "main"))
        env, = self.client.envs
        self.assertEqual((env["MANAGED_AGENT_ID"], env["MANAGED_ENVIRONMENT_ID"]), ("agent_main", "env_main"))
        self.assertIn("- [ ] Fix the gadget\n", self.backlog())

    def test_no_setup_without_the_saved_key(self):
        self.envfile.write_text(ENV_TEXT)  # main has no ANTHROPIC_API_KEY_MAIN
        self.project()
        with mock.patch.object(self.cr, "setup", side_effect=self.working_setup):
            self.tick()
        self.assertEqual(self.calls, [])
        self.assertIn("ANTHROPIC_API_KEY_MAIN", self.stop()["question"])
        self.assertEqual(self.client.prompts, [])

    def test_no_setup_while_proven_is_missing(self):
        self.envfile.write_text(ENV_TEXT.replace("PROVEN=1\n", "") + f"ANTHROPIC_API_KEY_MAIN={MAIN_KEY}\n")
        self.project()
        with mock.patch.object(self.cr, "setup", side_effect=self.working_setup):
            self.tick()
        self.assertEqual(self.calls, [])
        self.assertIn("PROVEN", self.stop()["question"])

    def test_completed_keys_requeue_the_stop_with_nothing_claimable(self):
        self.project()
        with mock.patch.object(self.cr, "setup", side_effect=self.failing_setup):
            self.tick()
        stop = self.stop()
        self.assertIn("- [x] Fix the widget", self.backlog())
        self.envfile.write_text(ENV_TEXT + MAIN_ENV)  # Trevor ran setup main himself
        with mock.patch.object(self.board, "machine_ok", return_value="3 sessions running (ceiling 3)"):
            self.tick()  # a session-cap hold returns before any claim; the stop is requeued anyway
        old, = self.jobs()
        self.assertEqual((old["id"], old["stage"]), (stop["id"], "aborted"))
        self.assertIn("- [ ] Fix the widget\n", self.backlog())
        self.assertEqual(self.calls, ["main"])
        self.assertEqual(self.client.prompts, [])


CLOUD_DB = (AUTO + "- Dev: docker compose up\n- Cloud database: none\n- Cloud test: npm test -- --ci\n"
            "- Home test: npm run test:leak\n- Cloud proof: passed\n")


class CloudDatabaseOffloadTest(OffloadBase):
    """Job 3535: a Cloud database project (project.md `- Cloud database: none`) on the API route."""

    def reasons(self):
        return [e["reason"] for e in self.logs() if e["result"] == "offload skipped"]

    def test_cloud_database_never_takes_cloud_route(self):
        self.api_credit(0)
        self.cloud_credit()
        for name, ram in (("over", "5"), ("room", "100")):  # an overload claim, then a worker claim
            with self.subTest(name=name), mock.patch.dict(os.environ, SCRUM_FREE_RAM=ram), \
                    mock.patch.object(self.serve, "cpu_hot", return_value=False):
                self.serve.OFFLOAD_SKIP_LOGGED.clear()
                self.project(name, profile=CLOUD_DB)
                self.tick(name)
                self.assert_nothing(name)
                self.assertEqual(self.reasons()[-1], "no route: a Cloud database project takes the API route only")
        self.project("other")
        started = []
        with mock.patch.object(self.cr, "start_cloud", side_effect=lambda *a, **k: started.append(a[2]) or URL):
            self.tick("other")
        self.assertEqual(started, ["001-fix-the-widget"], "any other project still takes the cloud route")

    def test_offload_leaves_database_and_page_items(self):
        items = ("Add a Prisma/ index", "Fix the gadget", "Restyle the card", "Reword the footer", "Fix the widget")
        root = self.project(items=items, profile=CLOUD_DB)
        specs = {"Fix the gadget": "# Spec\n\n## Likely files\n- `src/a.ts`\n\n## Notes\nNeeds a Migration.\n",
                 "Restyle the card": "# Spec\nUI surface: yes\n\n## Likely files\n- `src/b.ts`\n",
                 "Reword the footer": "# Spec\n\n## Likely files\n- `src/app/(shop)/page.tsx` (functions: Page)\n"}
        for text, spec in specs.items():
            self.board.spec_path(root, text).write_text(spec)
        self.tick()
        self.assertEqual(self.assert_offloaded()["title"], "Fix the widget")
        self.assertIn("\n- Test: npm test -- --ci\n- E2E: none\n", self.client.prompts[0], "the session gets its commands")
        for text in items[:4]:
            self.assertIn(f"- [ ] {text}\n", self.backlog())
        self.assertEqual(self.reasons(), [])
        (root / "board.json").write_text('{"jobs": []}')
        self.tick()
        self.assertEqual(self.reasons(), [
            "nothing claimable; items left home: Add a Prisma/ index: names prisma/, Fix the gadget: names migration, "
            "Restyle the card: UI surface: yes, Reword the footer: lists a .tsx file"])
        (root / "backlog.md").write_text("# Backlog\n- [ ] Add a Prisma/ index\n")
        self.tick()
        self.assertEqual(len(self.reasons()), 1, "a changed list is no new reason within the hour")
        self.project("plain", items=("Reword the prisma/ note",))
        self.tick("plain")
        self.assertIn("\n- [x] Reword the prisma/ note", self.backlog("plain"), "any other project is not screened")
        self.assertNotIn("E2E: none", self.client.prompts[-1])

    def test_offload_takes_no_held_launch_for_cloud_database(self):
        held = {"id": "007-held", "title": "Held", "stage": "spec"}
        with mock.patch.object(self.serve, "offload_held", return_value=held) as asked:
            self.project(profile=CLOUD_DB)
            self.tick()
            self.assertEqual(self.assert_offloaded()["title"], "Fix the widget")
            asked.assert_not_called()
            asked.return_value = None
            self.project("plain", items=())
            self.tick("plain")
            asked.assert_called_once()

    def proof_project(self, items=("Fix the widget", "Fix the gadget", "Fix the gizmo"), fast=("Fix the gadget", "Fix the gizmo")):
        root = self.project(items=items, profile=CLOUD_DB.replace("- Cloud proof: passed\n", ""))
        for text in fast:
            spec = self.board.spec_path(root, text)
            spec.write_text("Lane: fast\n\n" + spec.read_text())
        return root

    def test_cloud_proof_takes_one_fast_lane_job(self):
        root = self.proof_project()
        self.tick()
        job = self.assert_offloaded()
        self.assertEqual(job["title"], "Fix the gadget", "the first item whose spec says Lane: fast")
        self.assertEqual(json.loads((root / "cloud-proof.json").read_text())["job"], job["id"])
        self.tick()
        self.assertEqual([j["title"] for j in self.board.read_board(root)["jobs"]], ["Fix the gadget"])
        self.assertEqual(self.reasons(), [
            f"cloud proof: job {job['id']} is the one proof job until project.md says `- Cloud proof: passed`"])
        data = self.board.read_board(root)
        data["jobs"][0].update(stage="done", apiCost=1.25, apiCap=8.0)
        (root / "board.json").write_text(json.dumps(data))
        self.tick()
        self.assertIn(f"Cloud proof job {job['id']} merged; API cost $1.25 (cap $8).", (root / "manual-checks.md").read_text())
        (root / "project.md").write_text(CLOUD_DB)
        self.tick()
        self.assertEqual([j["title"] for j in self.board.read_board(root)["jobs"]], ["Fix the gadget", "Fix the widget"])

    def test_cloud_proof_takes_a_job_simple_scrum_would_keep(self):
        root = self.proof_project(items=("[1] Fix the gadget",), fast=())
        self.board.spec_path(root, "Fix the gadget").write_text("Lane: fast\n\n## Likely files\n- `src/a.py`\n")
        self.tick()
        self.assertEqual(len(self.board.read_board(root)["jobs"]), 1)

    def test_cloud_proof_without_a_fast_lane_spec_claims_nothing(self):
        self.proof_project(fast=())
        self.tick()
        self.assert_nothing()
        self.assertEqual(self.reasons(), ["nothing claimable; the cloud proof job needs a pre-written spec with `Lane: fast`"])

    def test_cloud_proof_failed_report_still_offloads(self):
        self.proof_project()
        with mock.patch.object(self.board, "cloud_proof_report", side_effect=OSError("disk full")):
            err = self.tick()
        self.assertIn("offload: mm: cloud proof: disk full\n", err)
        self.assert_offloaded()

    def test_cloud_proof_failed_start_allows_another(self):
        root = self.proof_project(items=("Fix the gadget",), fast=("Fix the gadget",))
        with mock.patch.object(self.cr, "start_api", side_effect=RuntimeError("no session")):
            self.tick()
        self.assertEqual([j["stage"] for j in self.board.read_board(root)["jobs"]], ["aborted"])
        self.serve.OFFLOAD_RETRY_AT.clear()
        self.tick()
        self.assertEqual([j["stage"] for j in self.board.read_board(root)["jobs"]], ["aborted", "cloud"])


class OffloadThreadTest(OffloadBase):
    def join(self):
        for t in list(self.serve.OFFLOAD_TICK_THREADS):
            t.join(30)
            self.assertFalse(t.is_alive(), "offload thread finished")

    def test_offload_tick_bg_one_pass_at_a_time(self):
        release, started, runs = threading.Event(), threading.Event(), []
        self.addCleanup(release.set)
        self.addCleanup(self.join)

        def tick(project, repo, root, jobs):
            runs.append(project)
            started.set()
            release.wait(30)

        with mock.patch.object(self.serve, "offload_tick", side_effect=tick):
            self.assertTrue(self.serve.offload_tick_bg([("mm", "r", "root", [])]))
            self.assertTrue(started.wait(30))
            self.assertFalse(self.serve.offload_tick_bg([("nn", "r", "root", [])]), "first pass still in flight")
            release.set()
            self.join()
            self.assertTrue(self.serve.offload_tick_bg([("mm", "r", "root", []), ("nn", "r", "root", [])]))
            self.join()
        self.assertEqual(runs, ["mm", "mm", "nn"])

    def pass_over(self, *names):
        """One offload_tick_bg pass over the named projects, waited for."""
        offloads = [(n, str(self.projects[n]), self.projects[n] / "scrum",
                     self.board.read_board(self.projects[n] / "scrum")["jobs"]) for n in names]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertTrue(self.serve.offload_tick_bg(offloads))
            self.join()
        return err.getvalue()

    def titles(self, name):
        return [j["title"] for j in sorted(self.board.read_board(self.projects[name] / "scrum")["jobs"], key=lambda j: j["id"])]

    def test_offload_tick_bg_drains_rank_order(self):
        self.addCleanup(self.join)
        self.project("mm", items=("Fix the first", "Fix the second", "Fix the third"))
        self.project("nn", items=("Mend the fourth", "Mend the fifth"))
        self.pass_over("mm", "nn")
        self.assertEqual(self.titles("mm"), ["Fix the first", "Fix the second", "Fix the third"])
        self.assertEqual(self.titles("nn"), ["Mend the fourth"], "the in-flight cap of 4 spans every project")

    def test_failed_start_ends_the_projects_turn(self):
        self.addCleanup(self.join)
        self.project("mm", items=("Fix the first", "Fix the second"))
        self.project("nn", items=("Mend the third",))
        real, calls = self.cr.start_api, []

        def start(client, root, job_id, *a, **k):
            calls.append(job_id)
            if len(calls) == 1:
                raise RuntimeError("no session")
            return real(client, root, job_id, *a, **k)

        tick, turns = self.serve.offload_tick, []

        def counted(project, *a):
            turns.append((project, tick(project, *a)))
            return turns[-1][1]

        with mock.patch.object(self.cr, "start_api", side_effect=start), \
                mock.patch.object(self.serve, "offload_tick", side_effect=counted):
            self.pass_over("mm", "nn")
        self.assertEqual(calls, ["001-fix-the-first", "001-mend-the-third"])
        self.assertEqual(turns, [("mm", None), ("nn", True), ("nn", None)])

    def test_offload_tick_bg_reruns_on_a_fresh_board_up_to_the_cap(self):
        self.addCleanup(self.join)
        self.project("mm")
        self.project("nn")
        seen = []

        def tick(project, repo, root, jobs):  # each start puts one more job on the board
            seen.append((project, len(jobs)))
            (root / "board.json").write_text(json.dumps({"jobs": [{"id": f"00{i}", "stage": "cloud"} for i in range(len(jobs) + 1)]}))
            return True

        with mock.patch.object(self.serve, "offload_tick", side_effect=tick):
            self.pass_over("mm", "nn")
        self.assertEqual(seen, [("mm", 0), ("mm", 1), ("mm", 2), ("mm", 3), ("nn", 0), ("nn", 1), ("nn", 2), ("nn", 3)])

    def test_no_thread_under_unittest_without_env(self):
        with mock.patch.dict(os.environ), mock.patch.object(self.serve, "offload_tick",
                                                            side_effect=AssertionError("no pass")):
            os.environ.pop("SCRUM_CLOUD_RUNNER_ENV")
            self.assertFalse(self.serve.offload_tick_bg([("mm", "r", "root", [])]))

    def test_watchdog_renews_an_expired_credit_with_no_offloadable_project(self):
        self.api_credit(10, expires="2020-01-05T00:00:00Z")
        with mock.patch.object(self.cr, "ping_key", lambda env: None), \
                mock.patch.object(self.serve, "actions_alert", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.serve.watchdog_tick()
            for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)
            for t in list(self.serve.API_RENEW_THREADS): t.join(30)
        entry = json.loads((self.credits / "api-credit.json").read_text())["owa"]
        self.assertEqual((entry["spent_usd"], entry["expires_at"][-12:]), (0, "05T00:00:00Z"))
        self.assertGreater(entry["expires_at"], "2026")

    def test_watchdog_returns_while_offload_start_hangs(self):
        """A Managed Agents start that hangs holds only the offload thread: watchdog_tick returns while it still waits."""
        release, started = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        self.addCleanup(self.join)
        real = self.client.start

        def slow_start(prompt, on_session=None, **kw):
            started.set()
            release.wait(60)
            return real(prompt, on_session, **kw)

        self.client.start = slow_start
        self.project()
        popen = subprocess.Popen

        def no_session(argv, **kw):  # git runs; a claude session never starts
            if "-p" in argv:
                raise AssertionError(f"no claude session: {argv}")
            return popen(argv, **kw)
        with mock.patch.object(self.serve, "cloud_tick"), mock.patch.object(self.serve, "prune_worktrees"), \
                mock.patch.object(self.serve, "shop_tick_bg"), mock.patch.object(self.serve, "actions_alert", return_value=None), \
                mock.patch.object(self.board.subprocess, "Popen", side_effect=no_session), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.serve.watchdog_tick()
            for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
            self.assertTrue(started.wait(30), "the offload pass reached its start")
            self.assertFalse(release.is_set())  # watchdog_tick returned with the start still hanging
            self.assertTrue(any(t.is_alive() for t in self.serve.OFFLOAD_TICK_THREADS))
            release.set()
            self.join()
        self.assert_offloaded()


class OffloadWorkerTest(OffloadBase):
    """Job 1917: with room on this Mac (machine_ok passes, CPU not hot) the API runner still takes work, as a worker,
    but only on the api route with cloud-runner.env complete and proven."""

    def tick_room(self, name="mm"):
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="100"), mock.patch.object(self.serve, "cpu_hot", return_value=False):
            return self.tick(name)

    def test_machine_room_offloads_on_api_route(self):
        self.api_credit(21)
        self.project("other", items=(), jobs=[{"id": "100-held", "stage": "cloud", "runner": "api",
                                               "apiSession": "sesn_9", "apiCap": 4.25}])
        root = self.project()
        spec = self.board.spec_path(root, "Fix the widget")
        spec.write_text("# Spec\nLane: standard\n\n## Likely files\n- `src/f0.py`\n")
        self.tick_room()
        job = self.assert_offloaded()
        start, = self.client.starts
        self.assertEqual(start["budget_cents"], 1575)  # min($20 standard cap, $21 - $4.25 held - $1 floor)
        self.assertEqual(job["apiCap"], 15.75)
        self.assertEqual([(r["url"], r["authorization_token"], r["mount_path"]) for r in start["resources"]],
                         [("https://github.com/trevorwhecht/scrum", GH, "/workspace/scrum-tooling"),
                          ("https://github.com/trevorwhecht/mm", GH, "/workspace/mm")])
        self.assertEqual([(l["result"], l["credit"]) for l in self.logs()], [("offload", "api")])
        self.assertNotIn(GH, json.dumps(self.jobs()) + self.client.prompts[0])

        self.api_credit(60)
        self.project("fast", items=("Fix the gadget",))
        self.board.spec_path(self.projects["fast"] / "scrum", "Fix the gadget").write_text(
            "# Spec\nLane: fast\n\n## Likely files\n- `src/g.py`\n")
        self.tick_room("fast")
        self.assertEqual(self.assert_offloaded("fast")["apiCap"], 8)  # the fast cap: $60 - $20 held - $1 leaves $39
        self.assertEqual(self.client.starts[1]["budget_cents"], 800)

    def test_machine_room_never_uses_cloud_credit(self):
        self.api_credit(0.5)  # under the $1 last-session minimum
        self.cloud_credit()
        self.project()
        with mock.patch.object(self.cr, "start_cloud", side_effect=AssertionError("no claude --cloud from room")):
            self.tick_room()
            self.assert_nothing()
            self.api_credit(150, expires="2020-01-01T00:00:00Z")  # expired
            self.tick_room()
            self.assert_nothing()
        self.assertEqual([l["result"] for l in self.logs()], ["offload skipped"] * 2)  # one line per reason, once an hour
        pre = "no route: a worker claim needs an api credit with its keys: "
        first, second = [l["reason"] for l in self.logs()]
        self.assertTrue(first.startswith(pre + "owa api credit spent"), first)
        self.assertTrue(second.startswith(pre + "owa api credit expired"), second)

    def test_machine_room_unready_env_claims_nothing_and_asks_nothing(self):
        self.project()
        for n, text in enumerate((None, ENV_TEXT.replace("PROVEN=1\n", ""), ENV_TEXT.replace(f"GH_TOKEN={GH}\n", ""))):
            with self.subTest(env=("missing", "unproven", "no GH_TOKEN")[n]):
                if text is None:
                    self.envfile.unlink()
                else:
                    self.envfile.write_text(text)
                self.tick_room()
                self.assert_nothing()
        self.assertEqual(self.client.envs, [])
        self.envfile.unlink()
        self.tick()  # the RAM gate holds: an overload claim still asks for the setup
        job, = self.jobs()
        self.assertEqual((job["stage"], job["stopTitle"]), ("needs-human", "CLOUD_SETUP"))

    def test_machine_room_offloads_under_cooldown(self):
        """Cool down cools only this Mac: with room here the API runner still takes work (Trevor 2026-12-05)."""
        self.project()
        (self.base / "cooldown").write_text("")
        self.tick_room()
        self.assert_offloaded()

    def test_machine_room_keeps_every_other_hold(self):
        self.project()
        with mock.patch.object(self.board, "machine_ok", return_value="3 sessions running (ceiling 3)"):
            self.tick_room()
        self.project("other", items=(), jobs=[{"id": f"10{i}-c", "stage": "cloud"} for i in range(4)])
        self.tick_room()
        self.assert_nothing()


class ApiEndedTest(OffloadBase):
    """Job 1917: an API job whose session ended (apiCost set) with no scrum-artifacts/<id> branch is brought home by
    cloud_tick: its pushed scrum/<id> as a spec stall, else aborted with API_ENDED."""

    def setUp(self):
        super().setUp()
        for d in (self.serve.CLOUD_LAST, self.serve.SHOP_PROBE_LAST):
            d.clear()
            self.addCleanup(d.clear)
        self.pushed, self.branches, self.pulls = set(), set(), []
        for p in (mock.patch.object(self.board, "artifacts_pushed", side_effect=lambda repo, i: i in self.pushed),
                  mock.patch.object(self.board, "branch_pushed", side_effect=lambda repo, i: i in self.branches),
                  mock.patch.object(self.board, "gh_api", side_effect=self.gh),
                  mock.patch.object(self.board, "cloud_worktree",
                                    side_effect=lambda repo, i, ref=None: f"/wt/scrum-{i}"),
                  mock.patch.object(self.serve, "spawn", side_effect=AssertionError("no cloud-home session"))):
            p.start()
            self.addCleanup(p.stop)

    def gh(self, repo, endpoint, *flags):
        if endpoint == self.board.CLOUD_PULLS:
            return list(self.pulls)
        raise AssertionError(f"unexpected gh api {endpoint} {flags}")

    def api_jobs(self, *jobs, items=("Fix the widget",)):
        """Board jobs (each claimed from one backlog line) with an API session."""
        root = self.project(items=())
        (root / "backlog.md").write_text("# Backlog\n" + "".join(
            f"- [x] {t} → {j['id']}\n" for t, j in zip(items, jobs)))
        for t, j in zip(items, jobs):  # start_api wrote feature.md
            (root / "jobs" / j["id"]).mkdir()
            (root / "jobs" / j["id"] / "feature.md").write_text(t + "\n")
        (root / "board.json").write_text(json.dumps({"jobs": [
            {"reason": None, "stage": "cloud", "runner": "api", "apiSession": f"sesn_{n}", "apiCap": 8,
             "title": t, "cloud": URL, **j} for n, (t, j) in enumerate(zip(items, jobs))]}))
        return root

    def cloud_tick(self, root):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.serve.cloud_tick("mm", root, self.board.read_board(root)["jobs"], now=time.time())
        return err.getvalue()

    def test_ended_without_result_requeues(self):
        root = self.api_jobs({"id": "101-a", "apiCost": 3.5}, {"id": "102-b", "apiCost": 1.0, "parent": "100-p"},
                             items=("Fix the widget", "Fix the gadget"))
        self.cloud_tick(root)
        a, b = self.jobs()
        self.assertEqual((a["stage"], a["reason"]), ("aborted", "requeue: API session ended without a result"))
        self.assertEqual((b["stage"], b["reason"]), ("aborted", "requeue: API session ended without a result"))
        backlog = self.backlog()
        self.assertIn("- [ ] Fix the widget\n", backlog)  # requeued
        self.assertNotIn("- [ ] Fix the gadget", backlog)  # a BigBoy child is not

    def test_ended_with_branch_comes_home(self):
        root = self.api_jobs({"id": "101-a", "apiCost": 3.5})
        self.branches.add("101-a")
        self.cloud_tick(root)
        job, = self.jobs()
        self.assertEqual((job["stage"], job.get("stalled"), job["worktree"], job["branch"]),
                         ("spec", True, "/wt/scrum-101-a", "scrum/101-a"))
        self.assertNotIn("- [ ] Fix the widget", self.backlog())

    def test_running_api_job_left_alone(self):
        root = self.api_jobs({"id": "101-a"}, {"id": "102-b", "apiCost": 2.0}, items=("Fix the widget", "Fix the gadget"))
        self.branches.update({"101-a", "102-b"})
        self.pushed.add("102-b")  # ended with a result: the sync's PR step takes it, not the ended path
        real = self.board.cmd_cloud_sync
        seen = []
        with mock.patch.object(self.board, "cmd_cloud_sync",
                               side_effect=lambda r, ended=(): seen.append(sorted(ended)) or real(r, ended)), \
                mock.patch.object(self.board, "_api_prs", return_value=False):
            self.cloud_tick(root)
        self.assertEqual(seen, [[]])
        self.assertEqual([j["stage"] for j in self.jobs()], ["cloud", "cloud"])


if __name__ == "__main__":
    unittest.main()


class OffloadHeldLaunchTest(OffloadBase):
    """Job 1928: a launch held on this Mac's RAM or CPU gate, or a full shop Mac, goes to the API runner before new work."""
    def held(self, root, jid, gate="swap", spec="- `src/held.py`", **extra):
        d = root / "jobs" / jid
        d.mkdir(parents=True, exist_ok=True)
        (d / "spec.md").write_text(f"# Spec\n\n## Likely files\n{spec}\n")
        (d / "feature.md").write_text("Held thing\n")
        (d / "current-gates.json").write_text(json.dumps({gate: {"at": time.time(), "text": gate}}))
        return dict({"id": jid, "title": "held", "stage": "spec", "play_queued": True,
                     "queued_launch": {"stage": "spec", "action": "start"}}, **extra)

    def setup_project(self, specs, items=()):
        root = self.project(items=items)
        board = json.loads((root / "board.json").read_text())
        board["jobs"] = [dict({"reason": None}, **self.held(root, jid, gate, **extra)) for jid, gate, extra in specs]
        (root / "board.json").write_text(json.dumps(board))
        return root

    def stages(self):
        return {j["id"]: j["stage"] for j in self.jobs()}

    def test_held_pinned_launch_is_not_offloaded(self):
        """Job 3235: a job a phone send pinned to a shop worker waits for it, never the cloud."""
        (self.base / "workers.txt").write_text("alpha 2 main\n")
        self.project("mm", items=())
        root = self.projects["mm"] / "scrum"
        (root / "board.json").write_text(json.dumps({"jobs": [dict(
            {"reason": None}, **self.held(root, "1903-held", "shop_full:alpha", runs_on="shop", runs_on_worker="alpha"))]}))
        self.tick("mm")
        self.assertEqual((self.jobs("mm")[0]["stage"], self.client.prompts), ("spec", []))

    def test_held_on_each_gate_goes_before_new_work(self):
        for n, gate in enumerate(("swap", "vm_pressure", "cpu_load", "cpu_busy", "shop_full:alpha", "shop_heavy:alpha")):
            self.client.prompts.clear()
            self.project(f"p{n}", items=("Fix the widget",))
            root = self.projects[f"p{n}"] / "scrum"
            (root / "board.json").write_text(json.dumps({"jobs": [dict({"reason": None}, **self.held(root, "1903-held", gate))]}))
            self.tick(f"p{n}")
            job, = self.jobs(f"p{n}")
            self.assertEqual((job["stage"], job["runner"], job["id"]), ("cloud", "api", "1903-held"), gate)
            self.assertNotIn("queued_launch", job)
            self.assertNotIn("- [x]", self.backlog(f"p{n}"))
            self.assertEqual(len(self.client.prompts), 1)
            del self.projects[f"p{n}"]  # four in flight would hold the next

    def test_usage_allowance_hold_goes_but_tick_budget_stays(self):
        for n, (gate, stage) in enumerate((("usage_allowance", "cloud"), ("tick_budget", "spec"))):
            self.project(f"u{n}", items=("Fix the widget",))
            root = self.projects[f"u{n}"] / "scrum"
            (root / "board.json").write_text(json.dumps({"jobs": [dict({"reason": None}, **self.held(root, "1-u", gate))]}))
            self.tick(f"u{n}")
            self.assertEqual(self.jobs(f"u{n}")[0]["stage"], stage, gate)
            del self.projects[f"u{n}"]

    def test_oldest_numeric_id_first_and_second_never_taken(self):
        self.setup_project([("1000-b", "swap", {}), ("999-a", "swap", {"queued_launch": {"stage": "spec", "action": "start"}})])
        root = self.projects["mm"] / "scrum"
        (root / "jobs" / "1000-b" / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/other.py`\n")
        self.tick()
        self.assertEqual(self.stages(), {"1000-b": "spec", "999-a": "cloud"})

    def test_other_gate_or_no_likely_files_or_paused_left_held(self):
        root = self.setup_project([("1-a", "sessions", {}), ("2-b", "swap", {}), ("3-c", "swap", {"paused": True}),
                                   ("4-d", "swap", {"setup": "pending"})])
        for jid, n in (("1-a", 1), ("3-c", 3), ("4-d", 4)):  # distinct files: only the gate or flag holds each
            (root / "jobs" / jid / "spec.md").write_text(f"# Spec\n\n## Likely files\n- `src/u{n}.py`\n")
        (root / "jobs" / "2-b" / "spec.md").write_text("# Spec\n\nno files here\n")
        self.tick()
        self.assertEqual(self.client.prompts, [])
        for jid in ("1-a", "2-b", "3-c", "4-d"):
            self.assertEqual(self.stages()[jid], "spec")

    def test_busy_likely_file_leaves_it_held(self):
        self.setup_project([("1-a", "swap", {}), ("2-run", "swap", {"stage": "cloud", "queued_launch": None})])
        root = self.projects["mm"] / "scrum"
        (root / "jobs" / "2-run" / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/held.py`\n")
        self.tick()
        self.assertEqual(self.stages()["1-a"], "spec")
        self.assertIn("queued_launch", [j for j in self.jobs() if j["id"] == "1-a"][0])

    def test_skip_reason_names_each_held_job_left_and_why(self):  # job 3086
        root = self.setup_project([("1-a", "swap", {}), ("2-run", "swap", {"stage": "cloud", "queued_launch": None}),
                                   ("3-b", "vm_pressure", {})], items=())
        (root / "jobs" / "2-run" / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/held.py`\n")
        (root / "jobs" / "3-b" / "spec.md").write_text("# Spec\n\nNothing named.\n")
        (root / "jobs" / "3-b" / "feature.md").write_text("Fix the thing\n")
        self.tick()
        line, = [l for l in self.logs() if l["result"] == "offload skipped"]
        self.assertEqual(line["reason"], "nothing claimable; held jobs left: 1-a: busy files, 3-b: names no file")

    def test_runs_on_main_and_credit_and_cap_checks_keep_it_held(self):
        root = self.setup_project([("1-a", "swap", {})])
        (root / "jobs" / "1-a" / "feature.md").write_text("Held thing\nRuns on: main\n")
        with mock.patch.object(self.board, "stored_runs_on", return_value="main"):
            self.tick()
        self.assertEqual(self.stages()["1-a"], "spec")
        self.assertEqual(self.client.prompts, [])
        self.api_credit(0)  # no api credit and no cloud credit file: the route waits
        self.tick()
        self.assertEqual(self.stages()["1-a"], "spec")
        self.assertEqual(self.client.prompts, [])

    def test_no_spec_md_uses_the_paths_feature_md_names(self):  # job 1989
        root = self.setup_project([("1-a", "shop_full:shopmac", {}), ("2-b", "swap", {})])
        (root / "jobs" / "1-a" / "spec.md").unlink()
        (root / "jobs" / "1-a" / "feature.md").write_text("Fix the thing in `src/held.py`\n")
        (root / "jobs" / "2-b" / "spec.md").unlink()
        (root / "jobs" / "2-b" / "feature.md").write_text("Held thing with no path named\n")
        self.tick()
        self.assertEqual(self.stages(), {"1-a": "cloud", "2-b": "spec"})  # 2-b names no path: it stays home

    def test_simple_launch_goes_only_once_held_long_enough(self):  # job 1989
        root = self.setup_project([("1-a", "swap", {})])
        d = root / "jobs" / "1-a"
        (d / "spec.md").unlink()
        (d / "feature.md").write_text("Lane: simple\nFix the thing in `src/held.py`\n")
        self.tick()
        self.assertEqual((self.stages()["1-a"], self.client.prompts), ("spec", []))
        (d / "queue-gates.txt").write_text("swap\n")
        (d / "current-gates.json").write_text(json.dumps(
            {"swap": {"at": time.time(), "text": "swap", "held": self.board.SHOP_SIMPLE_MEM_HELD_SECS + 60}}))
        self.tick()
        self.assertEqual(self.stages()["1-a"], "cloud")

    def waiting_child(self, files="- `src/held.py`", gate="swap", parent_extra=None, **extra):
        """A Run-all parent with one waiting child held on `gate` (no queued launch)."""
        shutil.rmtree(self.base / "mm", True)  # a fresh project each call
        root = self.setup_project([("1-a", gate, {})])
        board = json.loads((root / "board.json").read_text())
        child = dict(board["jobs"][0], stage="waiting", parent="100-p", **extra)
        for k in ("queued_launch", "play_queued"):
            child.pop(k)
        parent = dict({"id": "100-p", "title": "p", "stage": "running", "lane": "runall", "reason": None,
                       "children": ["1-a"]}, **(parent_extra or {}))
        board["jobs"] = [parent, child]
        (root / "board.json").write_text(json.dumps(board))
        (root / "jobs" / "1-a" / "spec.md").write_text(f"# Spec\n\n## Likely files\n{files}\n")
        return root

    def test_held_waiting_child_goes_to_the_api_runner(self):
        for gate in ("swap", "vm_pressure", "cpu_load", "shop_full:alpha"):
            self.client.prompts.clear()
            root = self.waiting_child(gate=gate)
            self.tick()
            kid = [j for j in self.jobs() if j["id"] == "1-a"][0]
            self.assertEqual((kid["stage"], kid["runner"], kid["parent"]), ("cloud", "api", "100-p"), gate)
            self.assertEqual(len(self.client.prompts), 1)
            self.assertTrue((root / "jobs" / "1-a" / "claimed-at.txt").is_file())

    def test_waiting_child_with_busy_files_or_open_parent_gate_stays_home(self):
        root = self.waiting_child()
        board = json.loads((root / "board.json").read_text())
        board["jobs"].append({"id": "2-run", "stage": "cloud", "reason": None})
        (root / "board.json").write_text(json.dumps(board))
        (root / "jobs" / "2-run").mkdir()
        (root / "jobs" / "2-run" / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/held.py`\n")
        self.tick()
        self.assertEqual(self.client.prompts, [])
        self.assertEqual(self.stages()["1-a"], "waiting")
        for extra in ({"paused": True}, {"stage": "needs-human"}):  # a paused or stopped parent holds its children
            root = self.waiting_child(parent_extra=extra)
            self.tick()
            self.assertEqual(self.client.prompts, [])
            self.assertEqual(self.stages()["1-a"], "waiting")

    def test_waiting_child_failed_start_goes_back_to_waiting(self):
        self.waiting_child()
        self.client.fail = RuntimeError("boom")
        self.tick()
        kid = [j for j in self.jobs() if j["id"] == "1-a"][0]
        self.assertEqual(kid["stage"], "waiting")
        self.assertNotIn("cloudClaim", kid)

    def test_take_refuses_a_child_that_moved_on(self):
        root = self.waiting_child(parent_extra={"paused": True})
        self.assertIsNone(self.serve.offload_take("mm", root, "1-a"))
        root = self.waiting_child(setup="pending")
        self.assertIsNone(self.serve.offload_take("mm", root, "1-a"))

    def test_failed_start_puts_the_launch_back_held(self):
        self.setup_project([("1-a", "swap", {})], items=("Fix the widget",))
        self.client.fail = RuntimeError("boom")
        self.tick()
        job, = [j for j in self.jobs() if j["id"] == "1-a"]
        self.assertEqual(job["stage"], "spec")
        self.assertEqual(job["queued_launch"], {"stage": "spec", "action": "start"})
        self.assertTrue(job["play_queued"])
        self.assertNotIn("cloudClaim", job)
        self.assertIn("- [ ] Fix the widget", self.backlog())

    def test_launch_a_running_shop_pass_may_send_stays_held(self):
        """Round 1: shop_tick_bg's thread may hold this launch in memory mid-ssh (SHOP_SENDING); offload never takes it."""
        root = self.setup_project([("1-a", "swap", {})], items=())
        self.serve.SHOP_SENDING.update(project="mm", job=None)
        self.addCleanup(self.serve.SHOP_SENDING.update, project=None, job=None)
        self.tick()
        self.assertEqual(self.stages(), {"1-a": "spec"})
        self.assertEqual(self.client.prompts, [])
        self.assertIsNone(self.serve.offload_take("mm", root, "1-a"), "a pass that began after the pick")
        job, = self.jobs()
        self.assertEqual(job["queued_launch"], {"stage": "spec", "action": "start"})
        self.assertNotIn("cloudClaim", job)

    def test_main_only_term_in_feature_md_only_stays_held(self):
        """Round 1: as shop_tick's fits, the main-only check reads feature.md as well as spec.md."""
        root = self.setup_project([("1-a", "swap", {})], items=())
        (root / "jobs" / "1-a" / "feature.md").write_text("Held thing that needs the Xcode simulator\n")
        with mock.patch.object(self.board, "main_only_terms", return_value=["xcode simulator"]):
            self.tick()
        self.assertEqual(self.stages(), {"1-a": "spec"})
        self.assertEqual(self.client.prompts, [])

    def test_stale_snapshot_never_spawns_a_taken_launch(self):
        """Round 2: a watchdog tick read its board before offload_take claimed the job; launch_queued and idle_claim with
        that stale dict never spawn it here (two paid sessions) nor put its queue fields back."""
        launch = {"stage": "spec", "action": "start", "prompt": "/trevskills-scrum start 1-a"}
        root = self.setup_project([("1-a", "swap", {"queued_launch": launch})], items=())
        stale = self.board.read_board(root)["jobs"]
        self.assertIsNotNone(self.serve.offload_take("mm", root, "1-a"))
        with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn, \
                mock.patch.object(self.serve, "running", return_value=False), \
                mock.patch.object(self.serve, "take_room", return_value=True), \
                mock.patch.object(self.serve, "cpu_hot", return_value=False), \
                mock.patch.object(self.board, "machine_ok", return_value=None), \
                mock.patch.object(self.board, "live_sessions", return_value=0), \
                mock.patch.object(self.board, "stored_runs_on", return_value=None):
            self.assertEqual(self.serve.launch_queued("mm", root, stale[0], stale), "dropped")
            self.assertIs(self.serve.idle_claim("mm", root, stale), False)
        spawn.assert_not_called()
        job, = self.jobs()
        self.assertTrue(job["cloudClaim"])
        self.assertNotIn("queued_launch", job)

    def test_homed_job_with_cloud_claim_still_launches_a_queued_rework(self):
        """A needs-human job that came home keeps cloudClaim: its queued rework launches, a taken start is still dropped."""
        launch = {"stage": "build", "action": "rework", "prompt": "/trevskills-scrum rework 1-a"}
        root = self.setup_project([("1-a", "swap", {"stage": "build", "cloudClaim": True, "queued_launch": launch})], items=())
        self.assertFalse(self.serve.launch_taken(root, "1-a"))
        jobs = self.board.read_board(root)["jobs"]
        with mock.patch.object(self.serve, "spawn", return_value="runs/x.log") as spawn, \
                mock.patch.object(self.serve, "running", return_value=False), \
                mock.patch.object(self.serve, "take_room", return_value=True), \
                mock.patch.object(self.serve, "cpu_hot", return_value=False), \
                mock.patch.object(self.board, "machine_ok", return_value=None), \
                mock.patch.object(self.board, "live_sessions", return_value=0), \
                mock.patch.object(self.board, "stored_runs_on", return_value=None):
            self.assertEqual(self.serve.launch_queued("mm", root, jobs[0], jobs), "started")
        spawn.assert_called_once()
        start = {"stage": "spec", "action": "start", "prompt": "/trevskills-scrum start 1-a"}
        board = json.loads((root / "board.json").read_text())
        board["jobs"][0].update(stage="spec", queued_launch=start)
        (root / "board.json").write_text(json.dumps(board))
        self.assertTrue(self.serve.launch_taken(root, "1-a"))

    def test_offload_take_waits_out_a_local_launch(self):
        """Job 1932: a launch reserved between launch_taken and spawn is never claimed by offload_take, and is again
        once released."""
        launch = {"stage": "spec", "action": "start", "prompt": "/trevskills-scrum start 1-a"}
        root = self.setup_project([("1-a", "swap", {"queued_launch": launch})], items=())
        self.assertTrue(self.serve.reserve_launch(root, "1-a"))
        try:
            self.assertIsNone(self.serve.offload_take("mm", root, "1-a"))
            job, = self.jobs()
            self.assertNotIn("cloudClaim", job)
        finally:
            self.serve.release_launch(root, "1-a")
        self.assertIsNotNone(self.serve.offload_take("mm", root, "1-a"))
        self.assertFalse(self.serve.reserve_launch(root, "1-a"), "taken by offload_take")
        self.assertEqual(self.serve.LAUNCHING, set())

    def test_launch_queued_holds_the_reservation_through_spawn(self):
        launch = {"stage": "spec", "action": "start", "prompt": "/trevskills-scrum start 1-a"}
        root = self.setup_project([("1-a", "swap", {"queued_launch": launch})], items=())
        jobs = self.board.read_board(root)["jobs"]
        seen = []

        def fake_spawn(*a, **k):
            seen.append(self.serve.offload_take("mm", root, "1-a"))
            return "runs/x.log"
        with mock.patch.object(self.serve, "spawn", side_effect=fake_spawn), \
                mock.patch.object(self.serve, "running", return_value=False), \
                mock.patch.object(self.serve, "take_room", return_value=True), \
                mock.patch.object(self.board, "machine_ok", return_value=None), \
                mock.patch.object(self.board, "stored_runs_on", return_value=None):
            self.assertEqual(self.serve.launch_queued("mm", root, jobs[0], jobs), "started")
        self.assertEqual(seen, [None])
        self.assertEqual(self.serve.LAUNCHING, set())

    def test_shop_tick_never_sees_a_taken_launch(self):
        self.setup_project([("1-a", "swap", {})])
        self.tick()
        jobs = self.board.read_board(self.projects["mm"] / "scrum")["jobs"]
        self.assertEqual(self.serve.held_work("mm", jobs), [])
        self.assertIsNone(self.serve.offload_take("mm", self.projects["mm"] / "scrum", "1-a"))


class OffloadPlainItemTest(OffloadBase):
    """Job 2131: offload_tick claims a backlog item with no pre-written spec; the cloud session writes its spec."""
    def plain_project(self, items=("Fix the widget",), jobs=()):
        root = self.project(items=items, jobs=jobs)
        for path in (root / "backlog-specs").iterdir():
            path.unlink()  # no pre-written spec for any item
        return root

    def test_plain_item_is_claimed_and_carries_the_held_files(self):
        root = self.plain_project(jobs=[{"id": "050-build", "title": "b", "stage": "build"}])
        (root / "jobs" / "050-build").mkdir()
        (root / "jobs" / "050-build" / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/busy.py`\n")
        self.tick()
        job = next(j for j in self.jobs() if j["id"] != "050-build")
        self.assertEqual((job["stage"], job["runner"], job.get("cloudSpec")), ("cloud", "api", True))
        self.assertIn("- [x] Fix the widget → 051-fix-the-widget\n", self.backlog())
        prompt, = self.client.prompts
        self.assertTrue(prompt.endswith("Fix the widget\n\n## Held files\n\nFiles other jobs held when this job was "
                                        "claimed (job 2131): not part of the request. `board.py held-clash` reads "
                                        "them once spec.md is written.\n\n- `src/busy.py` (job 050-build)\n"), prompt)
        self.assertNotIn("## Held files", (root / "jobs" / job["id"] / "feature.md").read_text())

    def test_spec_less_cloud_job_does_not_hold_a_held_launch(self):
        root = self.plain_project(items=())
        d = root / "jobs" / "1-a"
        d.mkdir()
        (d / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/held.py`\n")
        (d / "feature.md").write_text("Held thing\n")
        (d / "current-gates.json").write_text(json.dumps({"swap": {"at": time.time(), "text": "swap"}}))
        (root / "jobs" / "2-cloud").mkdir()
        (root / "jobs" / "3-shop").mkdir()
        (root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1-a", "title": "held", "stage": "spec", "reason": None, "play_queued": True,
             "queued_launch": {"stage": "spec", "action": "start"}},
            {"id": "2-cloud", "title": "c", "stage": "cloud", "reason": None, "cloudClaim": True, "cloudSpec": True},
            {"id": "3-shop", "title": "s", "stage": "cloud", "reason": None, "shop": "4242"}]}))
        self.tick()
        self.assertEqual({j["id"]: j["stage"] for j in self.jobs()}, {"1-a": "cloud", "2-cloud": "cloud", "3-shop": "cloud"})

    def test_spec_less_cloud_job_holds_no_local_launch(self):
        """busy_jobs (idle_claim, shop_tick): a cloudSpec job naming no file holds nothing; any other file-less cloud job still holds all."""
        root = self.plain_project(items=())
        for jid in ("2-cloud", "3-other"):
            (root / "jobs" / jid).mkdir()
        jobs = [{"id": "2-cloud", "stage": "cloud", "cloudSpec": True}, {"id": "3-other", "stage": "cloud"}]
        self.assertEqual(self.serve.busy_jobs("mm", root, jobs), [("3-other", set())])
