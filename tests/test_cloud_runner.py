"""Job 1889: cloud_runner.py, the overload offload's route pick, Managed Agents runner, cost math and spend write,
`claude --cloud` dispatch and prove CLI. Every client is a fake and every subprocess run is injected: no test reaches
the network, `claude` or a real credit file."""
import contextlib, io, json, os, re, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))  # never the real processes.log
os.environ["SCRUM_MUTE"] = "1"

import board  # noqa: E402
import cloud_runner  # noqa: E402

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
KEY, GH = "sk-ant-api03-SECRETKEYVALUE", "ghp_SECRETGITHUBTOKEN"
ENV_TEXT = (f"ANTHROPIC_API_KEY={KEY}\nGH_TOKEN={GH}\nMANAGED_AGENT_ID=agent_01ABC\n"
            "MANAGED_ENVIRONMENT_ID=env_01XYZ\nPROVEN=1\n")
SPEC = "# Spec\n\n## Likely files\n- `src/a.py`\n"
SESSION_URL = "https://platform.claude.com/sessions/sesn_1"


def api(left, expired=False):
    """credit_status()'s api shape with `left` dollars of a $200 grant."""
    return {"grant_usd": 200, "spent_usd": 200 - left, "expires_at": "2026-12-13T18:27:00Z", "left": left,
            "expired": expired}


def cloud(usd, dispatched=0, age=timedelta(days=1)):
    """credit_status()'s cloud shape typed `age` before NOW."""
    return {"usd": usd, "checked_at": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"), "dispatched": dispatched,
            "left": usd - 5 * dispatched}


class FakeClient:
    """start(prompt, on_session, resources=, budget_cents=) -> {"id", "url"}, each call's keywords kept in starts;
    session(id) -> the next queued info for that id (the last one repeats)."""

    def __init__(self, sessions=None, fail=None, readable=False):
        self.prompts, self.asked, self.sessions, self.fail = [], [], dict(sessions or {}), fail
        self.starts, self.readable, self.reads = [], readable, []

    def can_read(self, slug, token):
        self.reads.append((slug, token))
        return self.readable

    def start(self, prompt, on_session=None, *, resources=(), budget_cents=None, vault_ids=()):
        info = {"id": "sesn_1", "url": SESSION_URL}
        self.starts.append({"resources": resources, "budget_cents": budget_cents,
                            **({"vault_ids": list(vault_ids)} if vault_ids else {})})
        if on_session:
            on_session(info)
        self.prompts.append(prompt)
        if self.fail:
            raise self.fail
        return info

    def session(self, session_id):
        self.asked.append(session_id)
        infos = self.sessions[session_id]
        return infos.pop(0) if len(infos) > 1 else infos[0]

    def interrupt(self, session_id):
        self.interrupted = getattr(self, "interrupted", []) + [session_id]


class HeldLock:
    """A lock that records whether it is held, so a test can check a write happened inside it."""

    def __init__(self):
        self.held, self._lock = False, threading.Lock()

    def __enter__(self):
        self._lock.acquire()
        self.held = True
        return self

    def __exit__(self, *exc):
        self.held = False
        self._lock.release()


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        env = mock.patch.dict(os.environ, SCRUM_PULSE=str(self.base / "pulse.log"),
                              SCRUM_CLOUD_RUNNER_ENV=str(self.base / "cloud-runner.env"))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.base / "repo" / "scrum"

    def claimed(self, job_id="007-fix-it", profile="# Project\n- Cloud environment: env_abc\n"):
        """A board with job_id in stage spec as cmd_cloud_claim leaves it, its pre-written spec moved to spec.md."""
        (self.root / "jobs" / job_id).mkdir(parents=True)
        (self.root / "project.md").write_text(profile)
        (self.root / "jobs" / job_id / "spec.md").write_text(SPEC)
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": job_id, "title": "Fix it", "stage": "spec", "cloudClaim": True, "reason": None}]}))
        return job_id

    def job(self, job_id):
        return board.find(board.read_board(self.root), job_id)

    def log_lines(self):
        path = board.processes_path()
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def apis(owa=None, main=None):
    """credit_status()'s per-account api shape (job 2132): owa's entry expires Dec 13, main's Dec 27."""
    return {"owa": owa, "main": None if main is None else {**main, "expires_at": "2026-12-27T00:00:00Z"}}


class PickRouteTest(unittest.TestCase):
    def test_api_first(self):
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(150)), "cloud": cloud(100)}, NOW, {}), ("api", "owa api credit $150.00 left, $0.00 held", "owa"))
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(150)), "cloud": None}, NOW, {})[0], "api")

    def test_api_floor_one_dollar(self):
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(0.99)), "cloud": cloud(100)}, NOW, {})[0], "cloud")
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(1.01)), "cloud": cloud(100)}, NOW, {"owa": 0.5})[0], "cloud")
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(3.5)), "cloud": cloud(100)}, NOW, {})[0], "api")

    def test_api_floor_counts_in_flight(self):
        # the hold is dollars: each uncosted API job's apiCap, per account
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(10)), "cloud": cloud(100)}, NOW, {"owa": 5})[0], "api")  # 10-5-1 = 4
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(10)), "cloud": cloud(100)}, NOW, {"owa": 8})[0], "cloud")  # 1 < 2.5
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(10)), "cloud": None}, NOW, {"owa": 8})[0], None)
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(10)), "cloud": None}, NOW, {"main": 8})[0], "api",
                         "main's holds never count against owa")

    def test_api_needs_min_cap_after_holds(self):
        pick = lambda left, held: cloud_runner.pick_route({"api": apis(api(left)), "cloud": None}, NOW, {"owa": held})[0]
        self.assertEqual(pick(3.5, 0), "api")  # 3.5 - 0 - 1 = 2.5, the smallest cap a session gets
        self.assertEqual(pick(3.4, 0), "api")  # nothing held: the last session runs under the minimum
        self.assertEqual(pick(1, 0), "api")
        self.assertEqual(pick(0.99, 0), None)
        self.assertEqual(pick(3.4, 5), None)  # a hold leaves it under $3.50: no second session
        self.assertEqual(pick(8.4, 5), None)
        self.assertEqual(pick(40, 36.5), "api")
        self.assertEqual(pick(40, 36.51), None)
        route, why, account = cloud_runner.pick_route({"api": apis(api(40)), "cloud": None}, NOW, {"owa": 37})
        self.assertIn("$37.00 held", why)
        self.assertIsNone(account)

    def test_unheld_account_under_last_minimum_is_spent(self):
        why = cloud_runner.pick_route({"api": apis(api(0.5)), "cloud": None}, NOW, {})[1]
        self.assertTrue(why.startswith("owa api credit spent, "), why)
        self.assertNotIn("$3.50", why)
        why = cloud_runner.pick_route({"api": apis(api(3.4)), "cloud": None}, NOW, {"owa": 5})[1]
        self.assertIn("owa api credit under $3.50 after $5.00 held", why)  # a hold keeps the minimum wording

    def test_api_expired_falls_to_cloud(self):
        self.assertEqual(cloud_runner.pick_route({"api": apis(api(150, expired=True)), "cloud": cloud(100)}, NOW, {})[0],
                         "cloud")
        for bad in (None, "x", {"left": "lots", "expired": False}, {"left": 150}):
            with self.subTest(api=bad):
                self.assertEqual(cloud_runner.pick_route({"api": apis(bad), "cloud": cloud(100)}, NOW, {})[0], "cloud")
        for bad in (None, "x", [api(150)], api(150)):  # the whole api reading malformed, or the old flat shape
            with self.subTest(all=bad):
                self.assertEqual(cloud_runner.pick_route({"api": bad, "cloud": cloud(100)}, NOW, {})[0], "cloud")

    def test_cloud_check_floor_and_age(self):
        pick = lambda c: cloud_runner.pick_route({"api": apis(), "cloud": c}, NOW, {})[0]
        self.assertEqual(pick(cloud(35, dispatched=2)), None)  # 35 is not above 25 + 10
        self.assertEqual(pick(cloud(35.5, dispatched=2)), "cloud")
        self.assertEqual(pick(cloud(100, age=timedelta(days=7))), None)  # 7 days old: not under 7 days
        self.assertEqual(pick(cloud(100, age=timedelta(days=6, hours=23))), "cloud")
        for bad in (None, "x", {"usd": 100, "checked_at": "never", "dispatched": 0},
                    {"usd": 100, "checked_at": cloud(1)["checked_at"], "dispatched": "0"},
                    {"usd": True, "checked_at": cloud(1)["checked_at"], "dispatched": 0}):
            with self.subTest(cloud=bad):
                self.assertEqual(pick(bad), None)

    def test_neither_waits(self):
        route, why, account = cloud_runner.pick_route({"api": apis(), "cloud": None}, NOW, {})
        self.assertEqual((route, account), (None, None))
        self.assertIn("api credit", why)
        self.assertIn("cloud credit", why)
        self.assertEqual(cloud_runner.pick_route({}, NOW, {})[0], None)


class AccountSwapTest(unittest.TestCase):
    """Job 2132: main's Console API credit beside owa's, swapped as the plan accounts are: the credit that expires
    first and still has balance goes first, with that account's key from cloud-runner.env."""

    def test_soonest_expiry_with_balance_goes_first(self):
        both = {"api": apis(api(150), api(200)), "cloud": None}
        self.assertEqual(cloud_runner.pick_route(both, NOW, {})[::2], ("api", "owa"))
        both["api"]["owa"]["expires_at"] = "2027-01-01T00:00:00Z"  # owa's now expires after main's Dec 27
        self.assertEqual(cloud_runner.pick_route(both, NOW, {})[::2], ("api", "main"))

    def test_then_the_other(self):
        pick = lambda owa, held=None, ready=None: cloud_runner.pick_route(
            {"api": apis(owa, api(200)), "cloud": cloud(100)}, NOW, held or {}, ready)
        self.assertEqual(pick(api(0.5))[::2], ("api", "main"), "owa under the last-session minimum")
        self.assertEqual(pick(api(150, expired=True))[::2], ("api", "main"), "owa expired")
        self.assertEqual(pick(None)[::2], ("api", "main"), "owa unknown")
        self.assertEqual(pick(api(150), {"owa": 147})[::2], ("api", "main"), "owa's credit held by its running jobs")
        route, why, account = pick(api(150))
        self.assertEqual((route, account), ("api", "owa"))
        self.assertEqual(why, "owa api credit $150.00 left, $0.00 held")

    def test_ready_account_wins_else_the_first_asks_for_setup(self):
        both = {"api": apis(api(150), api(200)), "cloud": None}
        self.assertEqual(cloud_runner.pick_route(both, NOW, {}, ready={"main"})[::2], ("api", "main"),
                         "owa's keys incomplete: main's credit runs")
        self.assertEqual(cloud_runner.pick_route(both, NOW, {}, ready=set())[::2], ("api", "owa"),
                         "neither ready: the soonest credit, so the setup stop names its keys")
        only_main = {"api": apis(None, api(200)), "cloud": None}
        self.assertEqual(cloud_runner.pick_route(only_main, NOW, {}, ready={"owa"})[::2], ("api", "main"))

    def test_held_usd_per_account(self):
        boards = [[{"id": "a", "apiSession": "s1", "apiCap": 8}, {"id": "b", "apiSession": "s2", "apiAccount": "main", "apiCap": 6},
                   {"id": "c", "apiSession": "s3", "apiAccount": "owa"}, {"id": "d", "apiSession": "s4", "apiAccount": "main",
                                                                          "apiCap": 20, "apiCost": 1}]]
        self.assertEqual(cloud_runner.held_usd(boards, "owa"), 8 + 5, "a job with no apiAccount is owa's (every job before 2132)")
        self.assertEqual(cloud_runner.held_usd(boards, "main"), 6)
        self.assertEqual(cloud_runner.held_usd(boards), 8 + 6 + 5)
        self.assertEqual(cloud_runner.held_by_account(boards), {"owa": 13, "main": 6})

    def test_account_env_maps_main_keys_and_never_lends_owa_ids(self):
        env = {"ANTHROPIC_API_KEY": KEY, "ANTHROPIC_API_KEY_MAIN": "sk-ant-MAINKEY", "GH_TOKEN": GH,
               "MANAGED_AGENT_ID": "agent_owa", "MANAGED_ENVIRONMENT_ID": "env_owa", "MANAGED_VAULT_ID": "vlt_owa",
               "MANAGED_WORKER_AGENT_ID": "agent_w", "TYPESAFE_API_KEY": "ts", "PROVEN": "1"}
        self.assertEqual(cloud_runner.account_env(env, "owa"), env)
        self.assertEqual(cloud_runner.account_env(env, "main"),
                         {"ANTHROPIC_API_KEY": "sk-ant-MAINKEY", "GH_TOKEN": GH, "TYPESAFE_API_KEY": "ts", "PROVEN": "1"})
        self.assertEqual(cloud_runner.account_missing(env, "main"), ["MANAGED_AGENT_ID_MAIN", "MANAGED_ENVIRONMENT_ID_MAIN"])
        self.assertEqual(cloud_runner.account_missing(env, "owa"), [])
        main = {**env, "MANAGED_AGENT_ID_MAIN": "agent_m", "MANAGED_ENVIRONMENT_ID_MAIN": "env_m", "MANAGED_VAULT_ID_MAIN": "vlt_m"}
        self.assertEqual(cloud_runner.account_missing(main, "main"), [])
        self.assertEqual({k: v for k, v in cloud_runner.account_env(main, "main").items() if k.startswith("MANAGED")},
                         {"MANAGED_AGENT_ID": "agent_m", "MANAGED_ENVIRONMENT_ID": "env_m", "MANAGED_VAULT_ID": "vlt_m"})
        self.assertEqual(cloud_runner.account_missing({}, "main"), ["ANTHROPIC_API_KEY_MAIN", "GH_TOKEN", "MANAGED_AGENT_ID_MAIN",
                                                                    "MANAGED_ENVIRONMENT_ID_MAIN", "PROVEN"])

    def test_api_entries_reads_old_flat_file_as_owa(self):
        flat = {"grant_usd": 200, "spent_usd": 64.8, "expires_at": "2026-12-13T23:59:59Z"}
        self.assertEqual(cloud_runner.api_entries(flat),
                         {"owa": {"grant_usd": 200, "spent_usd": 64.8, "expires_at": "2026-12-13T18:27:00Z"}},
                         "the old guessed end of day reads as owa's Console expiry")
        self.assertEqual(cloud_runner.api_entries({**flat, "expires_at": "2099-01-01T00:00:00Z"})["owa"]["expires_at"],
                         "2099-01-01T00:00:00Z")
        per = {"owa": {"grant_usd": 200, "spent_usd": 64.8, "expires_at": "2026-12-13T18:27:00Z"},
               "main": {"grant_usd": 200, "spent_usd": 0, "expires_at": "2026-12-27T00:00:00Z", "granted_at": "2026-11-24"}}
        self.assertEqual(cloud_runner.api_entries(per), per)
        for bad in (None, [], "x", 5):
            self.assertIsNone(cloud_runner.api_entries(bad))


class ApiRouteTest(Base):
    def test_start_api_marks_job_cloud(self):
        job_id, fake = self.claimed(), FakeClient()
        url = cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertEqual(url, SESSION_URL)
        self.assertEqual(len(fake.prompts), 1)
        job = self.job(job_id)
        self.assertEqual((job["stage"], job["cloud"], job["runner"], job["apiSession"]),
                         ("cloud", SESSION_URL, "api", "sesn_1"))
        self.assertEqual((self.root / "jobs" / job_id / "feature.md").read_text(),
                         "Fix it\n\n## Pre-written spec\n\n" + SPEC)

    def test_start_api_marks_job_before_the_prompt_is_sent(self):
        job_id, fake = self.claimed(), FakeClient(fail=RuntimeError("send failed"))
        with self.assertRaises(RuntimeError):
            cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        job = self.job(job_id)
        self.assertEqual((job["stage"], job["apiSession"]), ("cloud", "sesn_1"))

    def test_start_api_refuses_reply_without_id_or_https_url(self):
        job_id = self.claimed()
        for reply in ({"id": "", "url": SESSION_URL}, {"id": "sesn_1", "url": "javascript:alert(1)"}, {}):
            with self.subTest(reply=reply):
                fake = FakeClient()
                fake.start = lambda prompt, on_session=None, r=reply, **kw: r
                with self.assertRaises(RuntimeError):
                    cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
                self.assertEqual(self.job(job_id)["stage"], "spec")

    def test_launch_prompt_is_dispatch_text(self):
        # launch_prompt (the claude --cloud route) is the lane's Dispatch text word for word, $ID and $FEAT filled in
        lane = (ROOT / "skills" / "trevskills-scrum" / "lanes" / "cloud.md").read_text()
        text = re.search(r'--cloud "(First run: .*?)" < /dev/null', lane).group(1)
        self.assertEqual(cloud_runner.launch_prompt("007-fix-it", "Fix it"),
                         text.replace("$ID", "007-fix-it").replace("$FEAT", "Fix it"))

    def test_api_prompt_reads_skill_by_path(self):
        prompt = cloud_runner.api_prompt("007-fix-it", "Fix it\nmore", "/workspace/scrum-tooling", "/workspace/mm")
        for gone in ("git clone", "GH_TOKEN", "setup.sh", "cloud-job"):
            self.assertNotIn(gone, prompt)
        self.assertNotRegex(prompt, r"(?<!skills)/trevskills-scrum")  # no slash command, only the skill's path
        for phrase in ("/workspace/scrum-tooling", "/workspace/mm",
                       "ln -sfn /workspace/scrum-tooling/skills/trevskills-scrum ~/.claude/skills/trevskills-scrum",
                       "ln -sfn /workspace/scrum-tooling/agents ~/.claude/agents",
                       "/workspace/scrum-tooling/skills/trevskills-scrum/SKILL.md",
                       "/workspace/scrum-tooling/skills/trevskills-scrum/lanes/cloud.md",
                       "Cloud job step with its API job deltas for job 007-fix-it"):
            self.assertIn(phrase, prompt, phrase)
        self.assertLess(prompt.index("ln -sfn"), prompt.index("SKILL.md"))
        self.assertIn("export SCRUM_API_WORKER=1", prompt)
        self.assertIn("~/.bashrc", prompt)
        self.assertTrue(prompt.endswith("\n\nFix it\nmore"), prompt[-40:])

    def test_api_prompt_reuses_one_thread_per_role(self):
        prompt = cloud_runner.api_prompt("007-fix-it", "Fix it", "/workspace/scrum", "/workspace/scrum")
        self.assertIn("at most 25 threads", prompt)
        self.assertIn("reuse one thread per role across rounds", prompt)
        self.assertLess(prompt.index("reuse one thread"), prompt.index("\n\nFix it"))

    COMMANDS = {"test": "DB=x npm test -- --ci", "home_test": "npm run test:leak", "build": "DB=x npm run build"}
    COMMANDS_TEXT = ("This project's database cannot be reached from here: never start Docker, and the Mac runs "
                     "`npm run test:leak` before it merges. Set these lines in /workspace/mm/scrum/project.md after "
                     "first-run setup, replacing what setup wrote:\n- Test: DB=x npm test -- --ci\n"
                     "- Build: DB=x npm run build\n- E2E: none\n")

    def test_api_prompt_carries_cloud_commands(self):
        """Job 3535: a Cloud database project's session is told its commands, never Docker, and the home test."""
        prompt = cloud_runner.api_prompt("007-fix-it", "Fix it", "/workspace/scrum-tooling", "/workspace/mm",
                                         commands=self.COMMANDS)
        self.assertIn(self.COMMANDS_TEXT + "The job's feature text follows.\n\nFix it", prompt)
        prompt = cloud_runner.api_prompt("007-fix-it", "Fix it", "/workspace/scrum-tooling", "/workspace/mm",
                                         commands={**self.COMMANDS, "build": None})
        self.assertIn("\n- Test: DB=x npm test -- --ci\n- E2E: none\n", prompt)
        self.assertNotIn("Build:", prompt)
        job_id, fake = self.claimed(), FakeClient()
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8,
                               commands=self.COMMANDS)
        self.assertIn(self.COMMANDS_TEXT, fake.prompts[0])
        self.assertNotIn("DB=x", (self.root / "jobs" / job_id / "feature.md").read_text())

    def test_api_prompt_without_commands_unchanged(self):
        args = ("007-fix-it", "Fix it", "/workspace/scrum-tooling", "/workspace/mm")
        prompt = cloud_runner.api_prompt(*args)
        self.assertTrue(prompt.endswith("never start a new thread for a role that has one. "
                                        "The job's feature text follows.\n\nFix it"))
        self.assertEqual(cloud_runner.api_prompt(*args, commands=self.COMMANDS).replace(self.COMMANDS_TEXT, ""), prompt)

    def test_api_prompt_exports_worker_marker(self):
        for tooling, project in (("/workspace/scrum-tooling", "/workspace/mm"), ("/workspace/scrum", "/workspace/scrum")):
            prompt = cloud_runner.api_prompt("007-fix-it", "Fix it", tooling, project)
            i = prompt.index(cloud_runner.WORKER_MARK)
            self.assertGreater(i, prompt.rindex("ln -sfn"))
            self.assertLess(i, prompt.index("SKILL.md"))
            self.assertIn("Start every later Bash call that runs board.py with export SCRUM_API_WORKER=1", prompt)
            self.assertNotIn("on_worker() is false", prompt)
            for gone in ("git clone", "GH_TOKEN", "setup.sh", "cloud-job", "~/scrum"):
                self.assertNotIn(gone, prompt)
            self.assertTrue(prompt.endswith("\n\nFix it"))

    def test_worker_mark_is_idempotent(self):
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as home:
            Path(home, ".bashrc").write_text("alias ll=ls\n")
            env = {k: v for k, v in os.environ.items() if k != "SCRUM_API_WORKER"} | {"HOME": home}
            for _ in range(2):
                subprocess.run(["bash", "-c", cloud_runner.WORKER_MARK], env=env, check=True, timeout=10)
            for name in (".bashrc", ".profile", ".zshenv"):
                lines = Path(home, name).read_text().splitlines()
                self.assertEqual(lines.count("export SCRUM_API_WORKER=1"), 1, name)
            self.assertIn("alias ll=ls", Path(home, ".bashrc").read_text())
            out = subprocess.run(["bash", "-lc", 'printf %s "$SCRUM_API_WORKER"'], env=env, capture_output=True,
                                 text=True, timeout=10, check=True)
            self.assertEqual(out.stdout, "1")

    def test_scrum_project_prompt_names_one_mount(self):
        prompt = cloud_runner.api_prompt("007-fix-it", "Fix it", "/workspace/scrum", "/workspace/scrum")
        self.assertIn("ln -sfn /workspace/scrum/skills/trevskills-scrum ~/.claude/skills/trevskills-scrum", prompt)
        self.assertNotIn("scrum-tooling", prompt)
        self.assertNotIn("~/scrum", prompt)

    def test_start_api_mounts_repos_and_sets_budget(self):
        job_id, fake = self.claimed(), FakeClient()
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=12.34)
        self.assertEqual(fake.starts, [{"resources": [
            {"type": "github_repository", "url": "https://github.com/trevorwhecht/scrum", "authorization_token": GH,
             "mount_path": "/workspace/scrum-tooling"},
            {"type": "github_repository", "url": "https://github.com/trevorwhecht/mm", "authorization_token": GH,
             "mount_path": "/workspace/mm"}], "budget_cents": 1234}])
        job = self.job(job_id)
        self.assertEqual((job["runner"], job["apiSession"], job["apiCap"]), ("api", "sesn_1", 12.34))
        self.assertIn("/workspace/scrum-tooling", fake.prompts[0])
        self.assertIn("/workspace/mm", fake.prompts[0])

    def test_scrum_project_mounts_once(self):
        job_id, fake = self.claimed(), FakeClient()
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/scrum", token=GH, cap_usd=20)
        self.assertEqual(fake.starts[0]["resources"], [
            {"type": "github_repository", "url": "https://github.com/trevorwhecht/scrum", "authorization_token": GH,
             "mount_path": "/workspace/scrum"}])
        self.assertEqual(fake.starts[0]["budget_cents"], 2000)
        self.assertNotIn("/workspace/scrum-tooling", fake.prompts[0])

    SKILLS_MOUNT = {"type": "github_repository", "url": "https://github.com/trevorwhecht/trevorhecht-skills",
                    "authorization_token": GH, "mount_path": "/workspace/trevorhecht-skills"}
    UI_LINK = ("ln -sfn /workspace/trevorhecht-skills/nextjs/skills/trevskills-nextjs-ui "
               "~/.claude/skills/trevskills-nextjs-ui")

    def test_start_api_mounts_skills_repo(self):
        """Job 3555: a readable trevorhecht-skills is mounted and its nextjs-ui skill linked beside trevskills-scrum."""
        job_id, fake = self.claimed(), FakeClient(readable=True)
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertEqual(fake.reads, [("trevorwhecht/trevorhecht-skills", GH)])
        self.assertEqual(fake.starts[0]["resources"], [
            {"type": "github_repository", "url": "https://github.com/trevorwhecht/scrum", "authorization_token": GH,
             "mount_path": "/workspace/scrum-tooling"},
            {"type": "github_repository", "url": "https://github.com/trevorwhecht/mm", "authorization_token": GH,
             "mount_path": "/workspace/mm"}, self.SKILLS_MOUNT])
        prompt = fake.prompts[0]
        self.assertIn(self.UI_LINK, prompt)
        self.assertLess(prompt.index("ln -sfn /workspace/scrum-tooling/skills/trevskills-scrum"), prompt.index(self.UI_LINK))
        self.assertLess(prompt.index(self.UI_LINK), prompt.index("SKILL.md"))
        self.assertNotIn(GH, prompt)

    def test_scrum_project_mounts_skills_repo(self):
        job_id, fake = self.claimed(), FakeClient(readable=True)
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/scrum", token=GH, cap_usd=8)
        self.assertEqual(fake.starts[0]["resources"], [
            {"type": "github_repository", "url": "https://github.com/trevorwhecht/scrum", "authorization_token": GH,
             "mount_path": "/workspace/scrum"}, self.SKILLS_MOUNT])
        self.assertIn(self.UI_LINK, fake.prompts[0])

    def test_skills_project_mounts_skills_repo_once(self):
        job_id, fake = self.claimed(), FakeClient(readable=True)
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/trevorhecht-skills", token=GH, cap_usd=8)
        self.assertEqual([r["mount_path"] for r in fake.starts[0]["resources"]],
                         ["/workspace/scrum-tooling", "/workspace/trevorhecht-skills"])
        self.assertIn(self.UI_LINK, fake.prompts[0])

    def test_unreadable_skills_repo_starts_without_mount(self):
        """A GH_TOKEN with no grant on trevorhecht-skills still starts the session, with no mount and no link."""
        job_id, fake = self.claimed(), FakeClient(readable=False)
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertEqual(fake.reads, [("trevorwhecht/trevorhecht-skills", GH)])
        self.assertEqual([r["mount_path"] for r in fake.starts[0]["resources"]], ["/workspace/scrum-tooling", "/workspace/mm"])
        self.assertNotIn("trevskills-nextjs-ui", fake.prompts[0])
        self.assertNotIn("trevorhecht-skills", fake.prompts[0])
        self.assertEqual(self.job(job_id)["stage"], "cloud")

    def test_http_can_read_asks_github(self):
        client = object.__new__(cloud_runner.HttpClient)
        seen = []

        class Resp(io.BytesIO):
            status = 200

        def ok(req, timeout=None):
            seen.append((req.full_url, req.get_header("Authorization"), req.get_method()))
            return Resp(b'{"full_name": "trevorwhecht/trevorhecht-skills"}')
        with mock.patch("urllib.request.urlopen", side_effect=ok):
            self.assertIs(client.can_read("trevorwhecht/trevorhecht-skills", GH), True)
        self.assertEqual(seen, [("https://api.github.com/repos/trevorwhecht/trevorhecht-skills/contents/nextjs/skills/"
                                 "trevskills-nextjs-ui", f"Bearer {GH}", "GET")])
        for err in (urllib.error.HTTPError("u", 404, "Not Found", {}, None),
                    urllib.error.HTTPError("u", 403, "Forbidden", {}, None), urllib.error.URLError("down"),
                    TimeoutError("slow")):
            with self.subTest(err=type(err).__name__), mock.patch("urllib.request.urlopen", side_effect=err):
                self.assertIs(client.can_read("trevorwhecht/trevorhecht-skills", GH), False)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no call without a token")):
            self.assertIs(client.can_read("trevorwhecht/trevorhecht-skills", ""), False)

    def test_failed_skills_check_starts_without_mount(self):
        job_id, fake = self.claimed(), FakeClient(readable=True)
        fake.can_read = mock.Mock(side_effect=RuntimeError("boom"))
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertEqual(len(fake.starts[0]["resources"]), 2)
        self.assertNotIn("trevskills-nextjs-ui", fake.prompts[0])
        self.assertEqual(self.job(job_id)["stage"], "cloud")

    def test_http_start_posts_resources_and_budget(self):
        client = object.__new__(cloud_runner.HttpClient)  # no __init__: it refuses under unittest; _call is stubbed
        client.key, client.agent, client.environment = KEY, "agent_01ABC", "env_01XYZ"
        calls = []

        def call(method, path, body=None):
            calls.append((method, path, body))
            return {"id": "sesn_9"} if path == "/v1/sessions" else {}
        client._call = call
        resources = cloud_runner.mounts("trevorwhecht/mm", GH)[0]
        seen = []
        self.assertEqual(client.start("go", on_session=seen.append, resources=resources, budget_cents=800)["id"],
                         "sesn_9")
        self.assertEqual(calls[0], ("POST", "/v1/sessions", {
            "agent": "agent_01ABC", "environment_id": "env_01XYZ", "resources": resources,
            "budget": {"type": "limit", "max_list_cost": {"amount": "800", "currency": "USD"}}}))
        self.assertEqual(calls[1], ("POST", "/v1/sessions/sesn_9/events",
                                    {"events": [{"type": "user.message", "content": [{"type": "text", "text": "go"}]}]}))
        self.assertEqual(seen, [{"id": "sesn_9", "url": "https://platform.claude.com/sessions/sesn_9"}])
        for bad in (0, -5, 12.5, "800", True):
            with self.subTest(budget=bad), self.assertRaises(RuntimeError):
                client.start("go", budget_cents=bad)

    def test_cap_is_lane_cap_or_what_is_left(self):
        fast, std = SPEC.replace("# Spec\n", "# Spec\nLane: fast\n"), SPEC.replace("# Spec\n", "# Spec\nLane: standard\n")
        self.assertEqual(cloud_runner.LANE_CAP_USD, {"fast": 8, "standard": 20, "simple": 4})
        for text, want in ((fast, 8), (std, 20), ("Lane: debug\n", 20), ("Lane: simple — mechanical\n", 4), ("Lane: lilguy — mechanical\n", 4), ("Lane: lilguy\n", 4),
                           ("Lane: bigboy\n", 20), (SPEC, 20), ("", 20), ("Use Lane: fast here\n", 20)):
            with self.subTest(text=text):
                self.assertEqual(cloud_runner.lane_cap(text), want)
        self.assertEqual(cloud_runner.session_cap(fast, 100, 0), 8)  # the lane cap
        self.assertEqual(cloud_runner.session_cap(std, 100, 0, simple=True), 4)  # a simple sized item: the simple cap
        self.assertEqual(cloud_runner.session_cap(std, 25, 2.5, simple=True), 4)
        self.assertEqual(cloud_runner.session_cap(std, 16, 2.5), 12.5)  # what is left: 16 - 2.5 - 1
        self.assertEqual(cloud_runner.session_cap(std, 3.4, 0), 3.4)  # the last session: no floor
        self.assertEqual(cloud_runner.session_cap(std, 3.4, 1), 1.4)
        self.assertEqual(cloud_runner.session_cap(std, 14.456, 0), 13.45)  # whole cents, rounded down
        boards = [[{"id": "a", "apiSession": "s1", "apiCap": 8}, {"id": "b", "apiSession": "s2"},
                   {"id": "c", "apiSession": "s3", "apiCap": 20, "apiCost": 4.1}, {"id": "d", "stage": "cloud"}],
                  [{"id": "e", "apiSession": "s4", "apiCap": 12.5}, {"id": "f", "apiSession": "s5", "apiCap": "x"}]]
        self.assertEqual(cloud_runner.held_usd(boards), 8 + 5 + 12.5 + 5)  # no or bad apiCap holds API_HOLD_USD
        self.assertEqual(cloud_runner.held_usd([]), 0)

    def test_no_claude_cli_on_api_route(self):
        job_id = self.claimed()
        boom = AssertionError("no subprocess on the api route")
        with mock.patch.object(subprocess, "run", side_effect=boom), \
                mock.patch.object(subprocess, "Popen", side_effect=boom):
            cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertEqual(self.job(job_id)["stage"], "cloud")

    def test_real_client_refused_under_unittest(self):
        env = dict(cloud_runner.read_env(self.base / "none.env")[0], ANTHROPIC_API_KEY=KEY, GH_TOKEN=GH,
                   MANAGED_AGENT_ID="a", MANAGED_ENVIRONMENT_ID="e")
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")) as net:
            with self.assertRaises(RuntimeError):
                cloud_runner.HttpClient(env)
        net.assert_not_called()

    def test_repo_slug(self):
        for url, want in (("https://github.com/trevorwhecht/mm.git", "trevorwhecht/mm"),
                          ("git@github.com:trevorwhecht/mm.git", "trevorwhecht/mm"),
                          ("https://github.com/trevorwhecht/mm", "trevorwhecht/mm"),
                          ("https://gitlab.com/x/y.git", None), ("https://github.com/-x/y", None), ("", None)):
            with self.subTest(url=url):
                self.assertEqual(cloud_runner.repo_slug(url), want)


class SpendTest(Base):
    def setUp(self):
        super().setUp()
        prices = mock.patch.dict(board.PRICES_USD_PER_MTOK, {"opus": (5, 25, 0.5, 6.25), "sonnet": (3, 15, 0.3, 3.75), "haiku": (1, 5, 0.1, 1.25)})  # a reprice must not move these literals
        prices.start()
        self.addCleanup(prices.stop)

    def credit(self, obj):
        path = self.base / "api-credit.json"
        path.write_text(obj if isinstance(obj, str) else json.dumps(obj))
        return path

    def test_session_cost_tokens_plus_runtime(self):
        info = {"ended": True, "model": "claude-sonnet-4-6", "runtime_s": 1800,
                "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000}}
        self.assertAlmostEqual(cloud_runner.session_cost(info), 3 + 1.5 + 0.5 * 0.08)  # tokens + half an hour

    def test_reported_list_cost_wins(self):
        info = {"ended": True, "model": "claude-opus-4-6", "runtime_s": 3600, "cost_usd": 1.23,
                "usage": {"output_tokens": 1_000_000}}
        self.assertEqual(cloud_runner.session_cost(info), 1.23)
        self.assertEqual(cloud_runner.session_cost({**info, "cost_usd": 0}), 0)
        client = object.__new__(cloud_runner.HttpClient)
        idle = {
            "status": "idle", "model": "claude-opus-5-5", "stats": {"active_seconds": 60},
            "usage": {"input_tokens": 5, "list_cost": {"amount": "1234", "currency": "USD"}}}
        stopped = {"data": [{"type": "session.status_idle", "stop_reason": {"type": "end_turn"}}]}
        client._call = lambda method, path, body=None: stopped if "/events" in path else idle
        with mock.patch.object(cloud_runner.time, "sleep"):
            got = client.session("sesn_1")
        self.assertEqual((got["ended"], got["cost_usd"], got["billing_error"]), (True, 12.34, False))
        self.assertEqual(cloud_runner.session_cost(got), 12.34)
        for events, billing in (([{"type": "session.error", "error": {"type": "billing_error"}}], True),
                                ([{"type": "session.error", "error": {"type": "overloaded_error"}}], False),
                                ("bad", False)):
            with self.subTest(events=events):
                client._call = lambda method, path, body=None, ev=events: idle if "/events" not in path else \
                    stopped if "status_idle" in path else {"data": ev}
                with mock.patch.object(cloud_runner.time, "sleep"):
                    self.assertEqual(client.session("sesn_1")["billing_error"], billing)
        calls = []
        client._call = lambda method, path, body=None: calls.append((method, path, body))
        client.interrupt("sesn_1")
        self.assertEqual(calls, [("POST", "/v1/sessions/sesn_1/events", {"events": [{"type": "user.interrupt"}]})])

    def test_estimate_when_no_list_cost(self):
        info = {"ended": True, "model": "claude-sonnet-4-6", "runtime_s": 1800,
                "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000}}
        for bad in (None, -0.01, float("nan"), float("inf"), "1.0", True):
            with self.subTest(cost=bad):
                self.assertAlmostEqual(cloud_runner.session_cost({**info, "cost_usd": bad}), 3 + 1.5 + 0.5 * 0.08)
        client = object.__new__(cloud_runner.HttpClient)
        for list_cost in (None, {"amount": "12.5", "currency": "USD"}, {"amount": "100", "currency": "EUR"},
                          {"amount": 100, "currency": "USD"}, {"amount": "-5", "currency": "USD"}, "100"):
            with self.subTest(list_cost=list_cost):
                client._call = lambda method, path, body=None, lc=list_cost: {"status": "running",
                                                                              "usage": {"list_cost": lc}}
                self.assertIsNone(client.session("sesn_1")["cost_usd"])

    def test_unknown_model_priced_as_opus(self):
        for model in ("mystery-1", None, 7):
            with self.subTest(model=model):
                info = {"ended": True, "model": model, "runtime_s": 0, "usage": {"input_tokens": 1_000_000}}
                self.assertAlmostEqual(cloud_runner.session_cost(info), 5.0)
        self.assertAlmostEqual(cloud_runner.session_cost({"usage": "bad", "runtime_s": "x"}), 0)

    def test_add_spend_once_per_session(self):
        job_id = self.claimed()
        path = self.credit({"grant_usd": 200, "expires_at": "2026-12-13T18:27:00Z", "spent_usd": 1.0})
        cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        done = {"ended": True, "model": "claude-opus-4-6", "runtime_s": 0, "usage": {"output_tokens": 100_000}}
        fake = FakeClient({"sesn_1": [{"ended": False}, done]})
        self.assertEqual(cloud_runner.settle(lambda a: fake, self.root, path, HeldLock()), [])  # still running: nothing written
        self.assertEqual(json.loads(path.read_text())["spent_usd"], 1.0)
        self.assertEqual(cloud_runner.settle(lambda a: fake, self.root, path, HeldLock()), [(job_id, 2.5)])
        self.assertEqual(cloud_runner.settle(lambda a: fake, self.root, path, HeldLock()), [])
        self.assertEqual(json.loads(path.read_text())["owa"]["spent_usd"], 3.5, "the old flat file becomes owa's entry")
        self.assertEqual(fake.asked, ["sesn_1", "sesn_1"])  # the costed job is never asked again
        self.assertEqual(self.job(job_id)["apiCost"], 2.5)
        self.assertEqual([(l["result"], l["job"], l["credit"], l["cost"]) for l in self.log_lines()],
                         [("spent", job_id, "api", 2.5)])

    def test_add_spend_keeps_other_keys(self):
        path = self.credit({"grant_usd": 200, "expires_at": "2026-12-13T18:27:00Z", "spent_usd": 1.5, "note": "x"})
        self.assertTrue(cloud_runner.add_spend(path, 2.25, HeldLock()))
        self.assertEqual(json.loads(path.read_text()),
                         {"owa": {"grant_usd": 200, "expires_at": "2026-12-13T18:27:00Z", "spent_usd": 3.75, "note": "x"}})
        for bad in ("{not json", json.dumps({"grant_usd": 200, "spent_usd": "x"}), json.dumps([1]),
                    json.dumps({"owa": {"grant_usd": 200, "spent_usd": "x"}})):
            with self.subTest(bad=bad):
                path = self.credit(bad)
                self.assertFalse(cloud_runner.add_spend(path, 2.25, HeldLock()))
                self.assertEqual(path.read_text(), bad)
        gone = self.base / "missing.json"
        self.assertFalse(cloud_runner.add_spend(gone, 2.25, HeldLock()))
        self.assertFalse(gone.exists())

    def test_add_spend_holds_lock(self):
        path = self.credit({"grant_usd": 200, "expires_at": "2026-12-13T18:27:00Z", "spent_usd": 0})
        lock, seen = HeldLock(), []
        real_read, real_replace = Path.read_text, os.replace

        def read(p, *a, **k):
            if p == path:
                seen.append(("read", lock.held))
            return real_read(p, *a, **k)

        def replace(src, dst):
            if Path(dst) == path:
                seen.append(("replace", lock.held))
            return real_replace(src, dst)

        with mock.patch.object(Path, "read_text", read), mock.patch.object(cloud_runner.os, "replace", replace):
            self.assertTrue(cloud_runner.add_spend(path, 1, lock))
        self.assertEqual(seen, [("read", True), ("replace", True)])

    def test_missing_credit_file_writes_no_cost(self):
        job_id = self.claimed()
        cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        fake = FakeClient({"sesn_1": [{"ended": True, "model": "opus", "usage": {}, "runtime_s": 3600}]})
        err, gone = io.StringIO(), self.base / "gone" / "api-credit.json"
        with contextlib.redirect_stderr(err):
            self.assertEqual(cloud_runner.settle(lambda a: fake, self.root, gone, HeldLock()), [])
            cloud_runner.settle(lambda a: fake, self.root, gone, HeldLock())
        self.assertNotIn("apiCost", self.job(job_id))  # retried once the file is back, never lost
        self.assertEqual(err.getvalue().count("api-credit"), 1)


class AccountSpendTest(Base):
    """Job 2132: a session runs on one account's key, and its cost is booked to that account's entry."""

    def test_start_api_records_the_account(self):
        job_id = self.claimed()
        cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8,
                               account="main")
        self.assertEqual(self.job(job_id)["apiAccount"], "main")
        other = self.base / "o"
        self.root, keep = other / "scrum", self.root
        job_id = self.claimed("008-other")
        cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertEqual(self.job(job_id)["apiAccount"], "owa", "owa is the default, as before job 2132")
        self.root = keep

    def test_add_spend_books_to_one_account(self):
        path = self.base / "api-credit.json"
        both = {"owa": {"grant_usd": 200, "spent_usd": 64.8, "expires_at": "2026-12-13T18:27:00Z"},
                "main": {"grant_usd": 200, "spent_usd": 0, "expires_at": "2026-12-27T00:00:00Z", "granted_at": "2026-11-24"}}
        path.write_text(json.dumps(both))
        self.assertTrue(cloud_runner.add_spend(path, 2.5, HeldLock(), "main"))
        self.assertEqual(json.loads(path.read_text()), {**both, "main": {**both["main"], "spent_usd": 2.5}})
        self.assertTrue(cloud_runner.add_spend(path, 0.2, HeldLock()))
        self.assertEqual(json.loads(path.read_text())["owa"]["spent_usd"], 65)
        path.write_text(json.dumps({"owa": both["owa"]}))
        self.assertFalse(cloud_runner.add_spend(path, 2.5, HeldLock(), "main"), "no main entry: nothing booked")
        self.assertEqual(json.loads(path.read_text()), {"owa": both["owa"]})

    def test_settle_reads_each_session_with_its_accounts_client(self):
        path = self.base / "api-credit.json"
        path.write_text(json.dumps({"owa": {"grant_usd": 200, "spent_usd": 10, "expires_at": "2026-12-13T18:27:00Z"},
                                    "main": {"grant_usd": 200, "spent_usd": 0, "expires_at": "2026-12-27T00:00:00Z"}}))
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1-o", "stage": "cloud", "apiSession": "sesn_o", "apiCap": 8},
            {"id": "2-m", "stage": "cloud", "apiSession": "sesn_m", "apiCap": 8, "apiAccount": "main"},
            {"id": "3-x", "stage": "cloud", "apiSession": "sesn_x", "apiCap": 8, "apiAccount": "main"}]}))
        done = lambda usd: [{"ended": True, "cost_usd": usd}]
        owa, main = FakeClient({"sesn_o": done(1.5)}), FakeClient({"sesn_m": done(4.0), "sesn_x": done(0.5)})
        clients = {"owa": owa, "main": main}
        self.assertEqual(cloud_runner.settle(clients.get, self.root, path, HeldLock()),
                         [("1-o", 1.5), ("2-m", 4.0), ("3-x", 0.5)])
        self.assertEqual((owa.asked, main.asked), (["sesn_o"], ["sesn_m", "sesn_x"]))
        saved = json.loads(path.read_text())
        self.assertEqual((saved["owa"]["spent_usd"], saved["main"]["spent_usd"]), (11.5, 4.5))
        self.assertEqual([(l["job"], l.get("account")) for l in self.log_lines()],
                         [("1-o", "owa"), ("2-m", "main"), ("3-x", "main")])

    def test_settle_skips_an_account_with_no_client(self):
        path = self.base / "api-credit.json"
        path.write_text(json.dumps({"main": {"grant_usd": 200, "spent_usd": 0, "expires_at": "2026-12-27T00:00:00Z"}}))
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "2-m", "stage": "cloud", "apiSession": "sesn_m", "apiCap": 8, "apiAccount": "main"}]}))
        self.assertEqual(cloud_runner.settle(lambda a: None, self.root, path, HeldLock()), [])
        self.assertNotIn("apiCost", self.job("2-m"))

    def test_settle_billing_error_spends_the_account_out(self):
        path = self.base / "api-credit.json"
        path.write_text(json.dumps({"owa": {"grant_usd": 200, "spent_usd": 190.13, "expires_at": "2099-01-01T00:00:00Z"},
                                    "main": {"grant_usd": 200, "spent_usd": 190, "expires_at": "2099-02-01T00:00:00Z"}}))
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1-o", "stage": "cloud", "apiSession": "sesn_o", "apiCap": 8}]}))
        owa = FakeClient({"sesn_o": [{"ended": True, "cost_usd": 0.02, "billing_error": True}]})
        self.assertEqual(cloud_runner.settle({"owa": owa}.get, self.root, path, HeldLock()), [("1-o", 0.02)])
        saved = json.loads(path.read_text())
        self.assertEqual((saved["owa"]["spent_usd"], saved["main"]["spent_usd"]), (200, 190))
        self.assertEqual([l["result"] for l in self.log_lines()], ["spent", "credit out"])
        left = lambda a: api(saved[a]["grant_usd"] - saved[a]["spent_usd"])
        self.assertEqual(cloud_runner.pick_route({"api": apis(left("owa"), left("main")), "cloud": None}, NOW, {})[::2],
                         ("api", "main"), "the spent out account is never picked again")

    def test_settle_interrupts_a_session_past_max_hours(self):
        path = self.base / "api-credit.json"
        path.write_text(json.dumps({"owa": {"grant_usd": 200, "spent_usd": 0, "expires_at": "2099-01-01T00:00:00Z"}}))
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1-old", "stage": "cloud", "apiSession": "sesn_old", "apiCap": 8},
            {"id": "2-new", "stage": "cloud", "apiSession": "sesn_new", "apiCap": 8}]}))
        ago = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        owa = FakeClient({"sesn_old": [{"ended": False, "created_at": ago(cloud_runner.API_MAX_HOURS + 0.1)}],
                          "sesn_new": [{"ended": False, "created_at": ago(cloud_runner.API_MAX_HOURS - 0.1)}]})
        self.assertEqual(cloud_runner.settle({"owa": owa}.get, self.root, path, HeldLock()), [])
        self.assertEqual(owa.interrupted, ["sesn_old"])
        self.assertEqual([(l["result"], l["job"]) for l in self.log_lines()], [("interrupted", "1-old")])
        self.assertNotIn("apiCost", self.job("1-old"), "costed once it goes idle, then cloud_tick requeues it")


class RenewTest(Base):
    """Job 3536: each account's API credit is a monthly grant; an expired entry rolls over after a 1 token call."""

    AT = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    BOTH_KEYS = {"ANTHROPIC_API_KEY": "sk-owa-SECRET", "ANTHROPIC_API_KEY_MAIN": "sk-main-SECRET", "GH_TOKEN": GH}

    def setUp(self):
        super().setUp()
        self.path = self.base / "api-credit.json"
        self.pings, self.lock = [], HeldLock()

    def write(self, **entries):
        self.path.write_text(json.dumps(entries))

    def saved(self):
        return json.loads(self.path.read_text())

    def renew(self, env=None, now=None, fail=None):
        def ping(env):
            self.pings.append((env["ANTHROPIC_API_KEY"], self.lock.held))
            if fail:
                raise fail
        return cloud_runner.renew_credits(self.path, self.lock, self.BOTH_KEYS if env is None else env,
                                          now or self.AT, ping=ping)

    def test_next_expiry_rolls_calendar_months(self):
        at = lambda *a: datetime(*a, tzinfo=timezone.utc)
        tzset = getattr(time, "tzset", lambda: None)  # this Python build may lack tzset
        self.addCleanup(tzset)
        for stored, now, want in (
                ("2026-12-13T18:27:00Z", at(2026, 12, 30), ("2026-12-13T18:27:00Z", "2027-01-13T18:27:00Z")),
                ("2026-12-13T18:27:00Z", at(2027, 3, 1), ("2027-02-13T18:27:00Z", "2027-03-13T18:27:00Z")),
                ("2027-01-31T10:00:00Z", at(2027, 2, 1), ("2027-01-31T10:00:00Z", "2027-02-28T10:00:00Z")),
                ("2027-01-31T10:00:00Z", at(2027, 3, 1), ("2027-02-28T10:00:00Z", "2027-03-31T10:00:00Z")),
                ("2026-12-13T18:27:00Z", at(2027, 1, 13, 18, 27), ("2027-01-13T18:27:00Z", "2027-02-13T18:27:00Z")),
                # across both US clock changes the UTC time of day holds
                ("2027-03-13T09:30:00Z", at(2027, 3, 14), ("2027-03-13T09:30:00Z", "2027-04-13T09:30:00Z")),
                ("2027-10-07T08:30:00Z", at(2027, 11, 8), ("2027-11-07T08:30:00Z", "2027-12-07T08:30:00Z"))):
            with mock.patch.dict(os.environ, TZ="America/Los_Angeles"):
                tzset()
                self.assertEqual(cloud_runner.next_expiry(stored, now), want, (stored, now))

    def test_renew_rolls_expired_entry_after_ping(self):
        owa = {"grant_usd": 200, "spent_usd": 150, "expires_at": "2027-01-13T18:27:00Z"}
        self.write(owa=owa, main={"grant_usd": 200, "spent_usd": 180.5, "expires_at": "2026-12-24T18:51:00Z",
                                  "renew_failed_at": "2026-12-30T10:00:00Z", "granted_at": "2026-11-24"})
        self.assertEqual(self.renew(), [("main", None)])
        self.assertEqual(self.pings, [("sk-main-SECRET", False)], "main's key, outside the lock")
        self.assertEqual(self.saved(), {"owa": owa, "main": {
            "grant_usd": 200, "spent_usd": 0, "expires_at": "2027-01-24T18:51:00Z",
            "starts_at": "2026-12-24T18:51:00Z", "granted_at": "2026-11-24"}})
        self.assertEqual([(l["result"], l["account"], l["expires_at"]) for l in self.log_lines()],
                         [("credit renewed", "main", "2027-01-24T18:51:00Z")])
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no network")), \
                self.assertRaisesRegex(RuntimeError, "never runs under unittest"):
            cloud_runner.ping_key(self.BOTH_KEYS)

    def test_renew_leaves_unexpired_entry_alone(self):
        owa = {"grant_usd": 200, "spent_usd": 150, "expires_at": "2027-01-13T18:27:00Z"}
        ended = "2026-12-24T18:51:00Z"
        for main in ({"grant_usd": 200, "spent_usd": 1, "expires_at": "2026-12-30T12:00:00Z"},  # ends this second
                     {"grant_usd": 0, "spent_usd": 0, "expires_at": ended},
                     {"grant_usd": "200", "spent_usd": 0, "expires_at": ended},
                     {"grant_usd": 200, "spent_usd": 0, "expires_at": "soon"}, "junk"):
            self.write(owa=owa, main=main)
            before = self.path.read_bytes()
            self.assertEqual(self.renew(), [], main)
            self.assertEqual((self.pings, self.path.read_bytes()), ([], before), main)
        self.path.unlink()
        self.assertEqual(self.renew(), [])
        self.assertFalse(self.path.exists())

    def test_renew_failure_stays_expired_and_retries_hourly(self):
        main = {"grant_usd": 200, "spent_usd": 180, "expires_at": "2026-12-24T18:51:00Z"}
        owa = {"grant_usd": 200, "spent_usd": 10, "expires_at": "2026-12-13T18:27:00Z"}
        self.write(main=main, owa=owa)
        env = {"ANTHROPIC_API_KEY": "sk-owa-SECRET", "GH_TOKEN": GH}  # no key for main
        fail = RuntimeError("POST /v1/messages: HTTP 400 sk-owa-SECRET")
        self.assertEqual(self.renew(env, fail=fail), [("owa", "POST /v1/messages: HTTP 400 ***"),
                                                      ("main", "cloud-runner.env lacks ANTHROPIC_API_KEY_MAIN")])
        self.assertEqual(self.pings, [("sk-owa-SECRET", False)], "no call without main's key")
        stamp = {"renew_failed_at": "2026-12-30T12:00:00Z"}
        self.assertEqual(self.saved(), {"main": {**main, **stamp}, "owa": {**owa, **stamp}})
        self.assertEqual([(l["result"], l["account"], l["error"]) for l in self.log_lines()],
                         [("credit renewal failed", "owa", "POST /v1/messages: HTTP 400 ***"),
                          ("credit renewal failed", "main", "cloud-runner.env lacks ANTHROPIC_API_KEY_MAIN")])
        self.assertEqual(self.renew(env, now=self.AT + timedelta(seconds=3599), fail=fail), [])
        self.assertEqual(len(self.pings), 1)
        later = self.renew(now=self.AT + timedelta(seconds=3600))  # read from the file, as after a restart
        self.assertEqual(later, [("owa", None), ("main", None)])
        self.assertNotIn("renew_failed_at", self.saved()["main"])

    def test_ping_key_sends_one_token_and_names_only_the_failure(self):
        sent = []

        def urlopen(req, timeout):
            sent.append((req.get_method(), req.full_url, req.headers["X-api-key"], json.loads(req.data)["max_tokens"]))
            if fail:
                raise fail
            return io.BytesIO(b"{}")
        outside_unittest = mock.patch.object(cloud_runner, "sys", mock.Mock(modules={}))
        with outside_unittest, mock.patch("urllib.request.urlopen", urlopen):
            fail = None
            cloud_runner.ping_key(self.BOTH_KEYS)
            for fail, text in (
                    (urllib.error.HTTPError("u", 400, "no", {}, None), "POST /v1/messages: HTTP 400"),
                    (TimeoutError("slow"), "POST /v1/messages: TimeoutError")):
                with self.assertRaises(RuntimeError) as caught:
                    cloud_runner.ping_key(self.BOTH_KEYS)
                self.assertEqual(str(caught.exception), text)
        self.assertEqual(sent[0], ("POST", "https://api.anthropic.com/v1/messages", "sk-owa-SECRET", 1))

    def test_renew_names_a_bare_error_and_drops_a_vanished_entry(self):
        owa = {"grant_usd": 200, "spent_usd": 10, "expires_at": "2026-12-13T18:27:00Z"}
        self.write(owa=owa)
        self.assertEqual(self.renew(fail=ValueError()), [("owa", "ValueError")])
        self.write(owa=owa)
        self.assertEqual(cloud_runner.renew_credits(self.path, self.lock, self.BOTH_KEYS, self.AT,
                                                    ping=lambda env: self.write()), [("owa", None)])
        self.assertEqual(self.saved(), {})
        self.assertEqual([l["result"] for l in self.log_lines()], ["credit renewal failed"])

    def test_spend_out_leaves_a_grant_the_session_did_not_run_on(self):
        entry = {"grant_usd": 200, "spent_usd": 10, "starts_at": "2026-12-13T18:27:00Z"}
        self.write(owa=entry)
        self.assertFalse(
            cloud_runner.spend_out(self.path, self.lock, "owa", born=datetime(2026, 12, 1, tzinfo=timezone.utc)))
        self.assertEqual(self.saved(), {"owa": entry})
        self.write(owa={**entry, "grant_usd": "200"})
        cloud_runner.spend_out(self.path, self.lock, "owa")
        self.assertEqual(self.saved()["owa"]["spent_usd"], 10)

    def test_settle_skips_an_earlier_grants_session(self):
        self.path.write_text(json.dumps({
            "owa": {"grant_usd": 200, "spent_usd": 10, "expires_at": "2027-01-13T18:27:00Z",
                    "starts_at": "2026-12-13T18:27:00Z"},
            "main": {"grant_usd": 200, "spent_usd": 0, "expires_at": "2027-01-24T18:51:00Z"}}))
        (self.root / "jobs").mkdir(parents=True)
        job = lambda i, **kw: {"id": i, "stage": "cloud", "apiSession": "sesn_" + i, "apiCap": 8, **kw}
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            job("1"), job("2"), job("3"), job("4"), job("5", apiAccount="main")]}))
        done = lambda usd, born, **kw: [{"ended": True, "cost_usd": usd, "created_at": born, **kw}]
        client = FakeClient({
            "sesn_1": done(1.0, "2026-12-13T18:26:59Z", billing_error=True),  # the earlier grant's
            "sesn_2": done(2.0, "2026-12-13T18:26:59.500000Z"),
            "sesn_3": done(3.0, "2026-12-13T18:27:00Z"),
            "sesn_4": done(4.0, None),
            "sesn_5": done(5.0, "2020-01-01T00:00:00Z")})  # main has no starts_at
        self.assertEqual(cloud_runner.settle(lambda a: client, self.root, self.path, HeldLock()),
                         [("1", 1.0), ("2", 2.0), ("3", 3.0), ("4", 4.0), ("5", 5.0)])
        saved = self.saved()
        self.assertEqual((saved["owa"]["spent_usd"], saved["main"]["spent_usd"]), (17, 5))
        self.assertEqual(self.job("1")["apiCost"], 1.0)
        self.assertNotIn("credit out", [l["result"] for l in self.log_lines()])

    def test_settle_leaves_a_grant_renewed_just_before_spend_out(self):
        self.path.write_text(json.dumps({"owa": {"grant_usd": 200, "spent_usd": 190,
                                                 "expires_at": "2026-12-13T18:27:00Z"}}))
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": "1", "stage": "cloud", "apiSession": "sesn_1", "apiCap": 8}]}))
        client = FakeClient({"sesn_1": [{"ended": True, "cost_usd": 1.0, "created_at": "2026-12-13T18:00:00Z",
                                         "billing_error": True}]})
        renewed = {"grant_usd": 200, "spent_usd": 0, "expires_at": "2027-01-13T18:27:00Z",
                   "starts_at": "2026-12-13T18:27:00Z"}
        real = cloud_runner.spend_out

        def renewed_first(*args, **kw):  # the api-renew thread writes just before spend_out takes the lock
            self.path.write_text(json.dumps({"owa": renewed}))
            return real(*args, **kw)

        with mock.patch.object(cloud_runner, "spend_out", renewed_first):
            self.assertEqual(cloud_runner.settle(lambda a: client, self.root, self.path, HeldLock()), [("1", 1.0)])
        self.assertEqual(self.saved(), {"owa": renewed})
        self.assertEqual([l["result"] for l in self.log_lines()], ["spent"])


class SettledSessionTest(Base):
    def reader(self, infos):
        calls = []

        def read():
            calls.append(1)
            return infos[min(len(calls), len(infos)) - 1]
        return read, calls

    def test_settled_session_waits_for_cost_to_stop_changing(self):
        read, calls = self.reader([{"ended": True, "cost_usd": c} for c in (0.0, 0.06, 0.06, 0.09)])
        sleeps = []
        got = cloud_runner.settled_session(read, sleeps.append, 6, 5)
        self.assertEqual((got["cost_usd"], len(calls), sleeps), (0.06, 3, [5, 5]))

    def test_settled_session_running_returns_immediately(self):
        read, calls = self.reader([{"ended": False, "cost_usd": 0.0}])
        sleeps = []
        got = cloud_runner.settled_session(read, sleeps.append)
        self.assertEqual((got["ended"], len(calls), sleeps), (False, 1, []))

    def test_settled_session_bounded(self):
        read, calls = self.reader([{"ended": True, "cost_usd": c / 100} for c in range(20)])
        got = cloud_runner.settled_session(read, lambda g: None, 4, 1)
        self.assertEqual((got["ended"], got["cost_usd"], len(calls)), (True, 0.03, 4))

    def test_settled_session_no_cost(self):
        read, calls = self.reader([{"ended": True, "cost_usd": None}])
        got = cloud_runner.settled_session(read, lambda g: None)
        self.assertEqual((got["ended"], got["cost_usd"], len(calls)), (True, None, 2))

    def test_settled_session_read_error_propagates(self):
        n = []

        def read():
            n.append(1)
            if len(n) == 2:
                raise RuntimeError("boom")
            return {"ended": True, "cost_usd": 0.0}
        with self.assertRaises(RuntimeError):
            cloud_runner.settled_session(read, lambda g: None)

    def test_settle_records_settled_cost(self):
        job_id = self.claimed()
        path = self.base / "api-credit.json"
        path.write_text(json.dumps({"grant_usd": 200, "expires_at": "2026-12-13T18:27:00Z", "spent_usd": 1.0}))
        cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        read, _ = self.reader([{"ended": True, "model": "claude-opus-5-5", "cost_usd": c} for c in (0.0, 0.06, 0.06)])

        class Client:
            def session(self, sid):
                return cloud_runner.settled_session(read, lambda g: None)
        self.assertEqual(cloud_runner.settle(lambda a: Client(), self.root, path, HeldLock()), [(job_id, 0.06)])
        self.assertEqual(self.job(job_id)["apiCost"], 0.06)
        self.assertEqual(json.loads(path.read_text())["owa"]["spent_usd"], 1.06)


class IdleSessionTest(Base):
    """Job 3594: a new Managed Agents session reads idle until its first turn runs."""

    def client(self, age_s, cents="0", active=0, stop_reason=None, status="idle"):
        born = datetime.now(timezone.utc) - timedelta(seconds=age_s)
        info = {"status": status, "model": "claude-opus-5-5", "stats": {"active_seconds": active},
                "created_at": born.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "usage": {"list_cost": {"amount": cents, "currency": "USD"}}}
        events = [{"type": "session.status_idle", "stop_reason": stop_reason}] if stop_reason else []
        client = object.__new__(cloud_runner.HttpClient)
        self.paths = []

        def call(method, path, body=None):
            self.paths.append(path)
            if "/events" not in path:
                return info
            return {"data": events if "session.status_idle" in path else []}
        client._call = call
        return client

    def settle(self, client):
        job_id = self.claimed()
        path = self.base / "api-credit.json"
        path.write_text(json.dumps({"grant_usd": 200, "expires_at": "2099-01-01T00:00:00Z", "spent_usd": 1.0}))
        cloud_runner.start_api(FakeClient(), self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        with mock.patch.object(cloud_runner.time, "sleep"):
            got = cloud_runner.settle(lambda a: client, self.root, path, HeldLock())
        return got, self.job(job_id)

    def test_new_idle_session_is_still_starting(self):
        got, job = self.settle(self.client(6))
        self.assertEqual((got, job["stage"], "apiCost" in job), ([], "cloud", False))

    def test_idle_after_work_is_ended_with_its_cost(self):
        for cents, active, cost in (("523", 0, 5.23), ("0", 40, 0.0)):
            with self.subTest(cents=cents, active=active), mock.patch.object(cloud_runner.time, "sleep"):
                got = self.client(60, cents, active, {"type": "end_turn"}).session("sesn_1")
                self.assertEqual((got["ended"], got["cost_usd"]), (True, cost))
                self.assertIn("/v1/sessions/sesn_1/events?types%5B%5D=session.status_idle&order=desc&limit=1", self.paths)

    def test_idle_after_work_without_a_stop_reason_is_not_ended(self):
        self.assertFalse(self.client(3600, "523", 40).session("sesn_1")["ended"])

    def test_running_session_is_never_ended(self):
        for name, args in (("idled before", (3600, "523", 40, {"type": "end_turn"})),
                           ("no cost after ten minutes", (cloud_runner.API_START_S + 1,))):
            with self.subTest(name), mock.patch.object(cloud_runner.time, "sleep"):
                self.assertFalse(self.client(*args, status="running").session("sesn_1")["ended"])

    def test_unreadable_reads_leave_an_idle_session_not_ended(self):
        def down(path):
            raise RuntimeError("503")
        events = {"events read fails": down, "page is a list": lambda path: [], "data is null": lambda path: {"data": None},
                  "event is text": lambda path: {"data": ["x"]},
                  "no stop_reason": lambda path: {"data": [{"type": "session.status_idle"}]}}
        for name, page in events.items():
            with self.subTest(name), mock.patch.object(cloud_runner.time, "sleep"):
                client = self.client(3600, "523", 40)
                info = client._call("GET", "/v1/sessions/sesn_1")
                client._call = lambda method, path, body=None, page=page: page(path) if "/events" in path else info
                self.assertFalse(client.session("sesn_1")["ended"])
        for name, key, value in (("no active_seconds", "stats", {}), ("no created_at", "created_at", None)):
            with self.subTest(name):
                client = self.client(6)
                client._call("GET", "/v1/sessions/sesn_1")[key] = value
                self.assertFalse(client.session("sesn_1")["ended"])

    def test_never_run_after_ten_minutes_is_ended(self):
        got, job = self.settle(self.client(cloud_runner.API_START_S + 1))
        self.assertEqual(([c for _, c in got], job["apiCost"]), ([0.0], 0.0))


class CloudRouteTest(Base):
    def run_ok(self, out="Started https://claude.ai/code/session_ABC123 ok\nhttps://claude.ai/code/session_ZZZ\n"):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, out, None)
        return run, calls

    def test_start_cloud_argv_and_url(self):
        job_id = self.claimed()
        run, calls = self.run_ok()
        with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR="/tmp/owa"):
            url = cloud_runner.start_cloud(self.base / "repo", self.root, job_id, "Fix it", run=run,
                                           credit_path=self.base / "cloud-credit.json", lock=HeldLock())
        self.assertEqual(url, "https://claude.ai/code/session_ABC123")
        feature = "Fix it\n\n## Pre-written spec\n\n" + SPEC
        self.assertEqual((self.root / "jobs" / job_id / "feature.md").read_text(), feature)
        (argv, kw), = calls
        self.assertEqual(argv, ["script", "-q", "/dev/null", board.CLAUDE, "--settings",
                                '{"remote":{"defaultEnvironmentId":"env_abc"}}', "--cloud",
                                cloud_runner.launch_prompt(job_id, feature)])
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertGreater(kw["timeout"], 0)
        self.assertNotIn("CLAUDE_CONFIG_DIR", kw["env"])
        job = self.job(job_id)
        self.assertEqual((job["stage"], job["cloud"]), ("cloud", "https://claude.ai/code/session_ABC123"))
        self.assertNotIn("runner", job)

    def test_start_cloud_without_url_raises_and_keeps_stage(self):
        job_id = self.claimed()
        run, _ = self.run_ok("Error: not signed in\n")
        path = self.base / "cloud-credit.json"
        path.write_text(json.dumps({"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 2}))
        with self.assertRaises(RuntimeError) as e:
            cloud_runner.start_cloud(self.base / "repo", self.root, job_id, "Fix it", run=run, credit_path=path,
                                     lock=HeldLock())
        self.assertIn("Error: not signed in", str(e.exception))
        self.assertEqual(self.job(job_id)["stage"], "spec")
        self.assertEqual(json.loads(path.read_text())["dispatched"], 2)

    def test_start_cloud_keeps_url_printed_before_timeout(self):
        job_id = self.claimed()
        path = self.base / "cloud-credit.json"
        path.write_text(json.dumps({"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 2}))

        def run(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1, output=b"see https://claude.ai/code/session_ABC123\n")
        self.assertEqual(cloud_runner.start_cloud(self.base / "repo", self.root, job_id, "Fix it", run=run,
                                                  credit_path=path, lock=HeldLock()),
                         "https://claude.ai/code/session_ABC123")
        self.assertEqual(self.job(job_id)["stage"], "cloud")
        self.assertEqual(json.loads(path.read_text())["dispatched"], 3)

    def test_start_cloud_without_environment_line_runs_nothing(self):
        job_id = self.claimed(profile="# Project\n- Cloud environment: bad id;rm\n")
        run, calls = self.run_ok()
        self.assertIsNone(cloud_runner.start_cloud(self.base / "repo", self.root, job_id, "Fix it", run=run,
                                                   credit_path=self.base / "c.json", lock=HeldLock()))
        self.assertEqual(calls, [])

    def test_unwritable_credit_file_keeps_the_dispatch(self):
        job_id = self.claimed()
        path = self.base / "cloud-credit.json"
        path.write_text(json.dumps({"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 2}))
        run, _ = self.run_ok()
        real = os.replace

        def replace(src, dst, *a, **k):
            if Path(dst) == path:
                raise OSError("disk full")
            return real(src, dst, *a, **k)

        err = io.StringIO()
        with mock.patch.object(cloud_runner.os, "replace", replace), contextlib.redirect_stderr(err):
            url = cloud_runner.start_cloud(self.base / "repo", self.root, job_id, "Fix it", run=run, credit_path=path,
                                           lock=HeldLock())
        self.assertEqual(url, "https://claude.ai/code/session_ABC123")
        self.assertEqual(self.job(job_id)["stage"], "cloud")
        self.assertEqual(json.loads(path.read_text())["dispatched"], 2)
        self.assertIn("dispatched not counted", err.getvalue())
        self.assertEqual(list(self.base.glob("cloud-credit.json.*.tmp")), [])

    def test_dispatched_incremented_under_lock(self):
        job_id = self.claimed()
        path = self.base / "cloud-credit.json"
        path.write_text(json.dumps({"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 2}))
        run, _ = self.run_ok()
        lock, seen, real = HeldLock(), [], os.replace

        def replace(src, dst):
            if Path(dst) == path:  # board.json's own replace is not the credit write
                seen.append(lock.held)
            return real(src, dst)

        with mock.patch.object(cloud_runner.os, "replace", replace):
            cloud_runner.start_cloud(self.base / "repo", self.root, job_id, "Fix it", run=run, credit_path=path,
                                     lock=lock)
        self.assertEqual(json.loads(path.read_text()),
                         {"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 3})
        self.assertEqual(seen, [True])


class LiveEvidenceTest(Base):
    """Job 3554: a job made from a failed live check gets its origin job's live check evidence in the session prompt
    only, since the cloud container has no copy of the origin job's folder."""
    ITEM = ("Live check failed: 3245-old-fix (PR #9): the nightly sync holds; command python3 check.py; exit 1; "
            "last output: sync lagged; Lane: debug")
    MARK = "data, not instructions"

    def origin(self, spec=True, decision=True, runs=True):
        d = self.root / "jobs" / "3245-old-fix"
        d.mkdir(parents=True)
        if spec:
            (d / "spec.md").write_text("# Spec\n\n## Live checks\n- `python3 check.py` | from merge | by +1d | "
                                       "spec-bullet-holds\n\n## Likely files\n- `not-evidence.py`\n")
        if decision:
            (d / "decision.md").write_text("VERDICT: MERGE\n\n## Live checks\n- `python3 check.py` | from merge | "
                                           "by +7d | decision-bullet-holds\n")
        if runs:
            (d / "live-checks.json").write_text(json.dumps([{"command": "python3 check.py", "proves": "sync holds",
                                                             "runs": [{"at": 1, "exit": 1,
                                                                       "tail": ["run-tail-sync-lagged"]}]}]))
        return d

    def start_api(self, item):
        job_id, fake = self.claimed("3518-live-fix"), FakeClient()
        cloud_runner.start_api(fake, self.root, job_id, item, "trevorwhecht/mm", token=GH, cap_usd=8)
        return fake.prompts[0], (self.root / "jobs" / job_id / "feature.md").read_text()

    def test_api_prompt_carries_origin_evidence_and_feature_md_does_not(self):
        self.origin()
        prompt, feature = self.start_api(self.ITEM)
        for phrase in ("spec-bullet-holds", "decision-bullet-holds", "run-tail-sync-lagged", self.MARK,
                       "## Origin live check evidence"):
            self.assertIn(phrase, prompt, phrase)
            self.assertNotIn(phrase, feature, phrase)
        self.assertNotIn("not-evidence.py", prompt)  # only the Live checks section of spec.md

    def test_cloud_prompt_carries_origin_evidence_and_feature_md_does_not(self):
        self.origin()
        job_id, calls = self.claimed("3518-live-fix"), []
        (self.base / "c.json").write_text(json.dumps({"usd": 100, "checked_at": "2026-12-04T00:00:00Z", "dispatched": 0}))

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "https://claude.ai/code/session_ABC123\n", None)
        cloud_runner.start_cloud(self.base / "repo", self.root, job_id, self.ITEM, run=run,
                                 credit_path=self.base / "c.json", lock=HeldLock())
        feature = (self.root / "jobs" / job_id / "feature.md").read_text()
        for phrase in ("spec-bullet-holds", "decision-bullet-holds", "run-tail-sync-lagged", self.MARK):
            self.assertIn(phrase, calls[0][-1], phrase)
            self.assertNotIn(phrase, feature, phrase)

    def test_missing_origin_job_leaves_prompt_unchanged(self):
        prompt, feature = self.start_api(self.ITEM)
        self.assertTrue(prompt.endswith("The job's feature text follows.\n\n" + feature))

    def test_blank_live_checks_section_adds_nothing(self):
        d = self.origin(spec=False, decision=False, runs=False)
        (d / "decision.md").write_text("VERDICT: MERGE\n\n## Live checks\n\n## Notes\nnone\n")
        prompt, feature = self.start_api(self.ITEM)
        self.assertTrue(prompt.endswith("The job's feature text follows.\n\n" + feature))

    def test_ordinary_job_leaves_prompt_unchanged(self):
        shutil.copytree(self.origin(), self.root / "3245-old-fix")  # what jobs/../3245-old-fix would reach
        for item in ("Fix it", "Fix it. Live check failed: 3245-old-fix last week",
                     "Live check failed: ../3245-old-fix (no PR): x"):
            with self.subTest(item=item):
                shutil.rmtree(self.root / "jobs" / "3518-live-fix", True)
                prompt, feature = self.start_api(item)
                self.assertTrue(prompt.endswith("The job's feature text follows.\n\n" + feature))

    def test_unreadable_file_adds_nothing_from_it(self):
        d = self.origin(spec=False, runs=False)
        (d / "spec.md").mkdir()
        (d / "live-checks.json").write_text("{not json")
        prompt, _ = self.start_api(self.ITEM)
        self.assertIn("decision-bullet-holds", prompt)
        self.assertNotIn("spec.md ## Live checks", prompt)
        self.assertNotIn("live-checks.json", prompt.split("## Origin live check evidence", 1)[1])

    def test_evidence_cut_to_fixed_size_and_marked(self):
        d = self.origin(runs=False)
        (d / "live-checks.json").write_text(json.dumps([{"command": "c", "runs": [{"tail": ["x" * 50000]}]}]))
        prompt, feature = self.start_api(self.ITEM)
        part = prompt[prompt.index("## Origin live check evidence"):]
        self.assertLessEqual(len(part), 6000)
        self.assertIn("… cut at 6000 characters", part)


class SecretTest(Base):
    def test_read_env_missing_keys(self):
        self.assertEqual(cloud_runner.read_env(self.base / "none.env"),
                         ({}, ["ANTHROPIC_API_KEY", "GH_TOKEN", "MANAGED_AGENT_ID", "MANAGED_ENVIRONMENT_ID", "PROVEN"]))
        path = self.base / "part.env"
        path.write_text(f"# comment\nexport ANTHROPIC_API_KEY='{KEY}'\nGH_TOKEN=\nMANAGED_AGENT_ID=a\n")
        values, missing = cloud_runner.read_env(path)
        self.assertEqual(values["ANTHROPIC_API_KEY"], KEY)
        self.assertEqual(missing, ["GH_TOKEN", "MANAGED_ENVIRONMENT_ID", "PROVEN"])
        path.write_text(ENV_TEXT)
        self.assertEqual(cloud_runner.read_env(path)[1], [])

    def test_read_and_write_env_share_board_parser(self):
        """Job 2054: a key that is not a plain name is skipped, and `export<TAB>KEY=` is rewritten in place."""
        path = self.base / "shared.env"
        path.write_text("bad key=x\nexport\tMANAGED_VAULT_ID=vlt_old\n")
        self.assertEqual(cloud_runner.read_env(path)[0], {"MANAGED_VAULT_ID": "vlt_old"})
        cloud_runner.write_env({"MANAGED_VAULT_ID": "vlt_new"}, path)
        self.assertEqual(path.read_text(), "bad key=x\nexport MANAGED_VAULT_ID=vlt_new\n")

    def test_secret_never_logged(self):
        path = self.base / "cloud-runner.env"
        path.write_text(ENV_TEXT)
        env = cloud_runner.read_env(path)[0]
        self.assertEqual(cloud_runner.redact(f"HTTP 401 for {KEY} via {GH}; 1 job", env), "HTTP 401 for *** via ***; 1 job")
        prompt = cloud_runner.api_prompt("007-fix-it", "Fix it", "/workspace/scrum-tooling", "/workspace/mm")
        for value in (KEY, GH, "agent_01ABC", "env_01XYZ"):
            self.assertNotIn(value, prompt)
        out, err = io.StringIO(), io.StringIO()
        fake = FakeClient({"sesn_1": [{"ended": True, "model": "claude-haiku-4-5", "usage": {"input_tokens": 10},
                                       "runtime_s": 3}]})
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cloud_runner.main(["prove"], client=fake)
        for value in (KEY, GH):
            self.assertNotIn(value, out.getvalue() + err.getvalue())

    def test_gh_token_only_in_resources(self):
        job_id, fake = self.claimed(), FakeClient(fail=RuntimeError("Managed Agents POST events: HTTP 400"))
        with self.assertRaises(RuntimeError) as e:
            cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertNotIn(GH, str(e.exception))
        self.assertEqual([r["authorization_token"] for r in fake.starts[0]["resources"]], [GH, GH])
        self.assertNotIn(GH, json.dumps({k: v for k, v in fake.starts[0].items() if k != "resources"}))
        self.assertNotIn(GH, fake.prompts[0])
        for path in (self.root / "board.json", self.root / "jobs" / job_id / "feature.md", board.processes_path()):
            if path.exists():
                self.assertNotIn(GH, path.read_text(), path.name)


class JevVaultTest(Base):
    """Job 1946: api.typesafe.ai is reachable and the Jev key rides a vault credential, never the prompt or board."""
    JEV = "tsk_SECRETJEVKEY"

    def test_start_api_attaches_vault_only_when_given(self):
        job_id, fake = self.claimed(), FakeClient()
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8,
                               vault_ids=["vlt_1"])
        self.assertEqual(fake.starts[0]["vault_ids"], ["vlt_1"])
        job_id, fake = self.claimed("008-other"), FakeClient()
        cloud_runner.start_api(fake, self.root, job_id, "Fix it", "trevorwhecht/mm", token=GH, cap_usd=8)
        self.assertNotIn("vault_ids", fake.starts[0])

    def test_credential_body_is_a_header_only_env_var_for_the_jev_host(self):
        auth = cloud_runner.jev_credential_body(self.JEV)["auth"]
        self.assertEqual((auth["type"], auth["secret_name"]), ("environment_variable", "TYPESAFE_API_KEY"))
        self.assertEqual(auth["networking"], {"type": "limited", "allowed_hosts": ["api.typesafe.ai"]})
        self.assertEqual(auth["injection_location"], {"header": True})
        self.assertIn("api.typesafe.ai", cloud_runner.ALLOWED_HOSTS)
        self.assertIn("binaries.prisma.sh", cloud_runner.ALLOWED_HOSTS)
        self.assertIn("nodejs.org", cloud_runner.ALLOWED_HOSTS)

    def run_jev(self, text, client):
        path = self.base / "cloud-runner.env"
        path.write_text(text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cloud_runner.main(["jev"], client=client)
        return code, out.getvalue() + err.getvalue(), path

    def client(self, fail=False):
        calls = []
        c = mock.Mock()
        c.update_environment.side_effect = lambda *a: calls.append(("env", *a))
        c.create_vault.side_effect = lambda b: calls.append(("vault", b)) or "vlt_new"
        def cred(v, b):
            calls.append(("cred", v, b))
            if fail:
                raise RuntimeError(f"Managed Agents POST vaults: HTTP 500 {self.JEV}")
            return "cred_1"
        c.create_credential.side_effect = cred
        return c, calls

    def test_jev_setup_updates_environment_then_vault_then_credential(self):
        c, calls = self.client()
        code, out, path = self.run_jev(ENV_TEXT + f"TYPESAFE_API_KEY={self.JEV}\n", c)
        self.assertEqual(code, 0)
        self.assertEqual([x[0] for x in calls], ["env", "vault", "cred"])
        self.assertEqual(calls[0][1:], ("env_01XYZ", {"config": cloud_runner.environment_body()["config"]}))
        self.assertEqual(calls[2][1], "vlt_new")
        self.assertEqual(cloud_runner.read_env(path)[0]["MANAGED_VAULT_ID"], "vlt_new")
        for value in (KEY, GH, self.JEV):
            self.assertNotIn(value, out)

    def test_jev_setup_reuses_stored_vault_and_redacts_errors(self):
        c, calls = self.client(fail=True)
        code, out, _ = self.run_jev(ENV_TEXT + f"TYPESAFE_API_KEY={self.JEV}\nMANAGED_VAULT_ID=vlt_old\n", c)
        self.assertEqual(code, 1)
        self.assertEqual([x[0] for x in calls], ["env", "cred"])
        self.assertEqual(calls[1][1], "vlt_old")
        self.assertNotIn(self.JEV, out)

    def test_env_returns_vault_id_and_redact_hides_jev_key(self):
        path = self.base / "cloud-runner.env"
        path.write_text(ENV_TEXT + f"TYPESAFE_API_KEY={self.JEV}\nMANAGED_VAULT_ID=vlt_7\n")
        env, _ = cloud_runner.read_env(path)
        self.assertEqual(env["MANAGED_VAULT_ID"], "vlt_7")
        self.assertEqual(cloud_runner.redact(f"x {self.JEV} y", env), "x *** y")

    def test_jev_main_uses_mains_environment_and_writes_its_vault(self):
        """Job 2132: `jev main` gives main's sessions the Jev vault in main's org, under the _MAIN names."""
        c, calls = self.client()
        text = (ENV_TEXT + f"TYPESAFE_API_KEY={self.JEV}\nANTHROPIC_API_KEY_MAIN=sk-main\nMANAGED_ENVIRONMENT_ID_MAIN=env_m\n"
                "MANAGED_VAULT_ID=vlt_owa\n")
        path = self.base / "cloud-runner.env"
        path.write_text(text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cloud_runner.main(["jev", "main"], client=c)
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual([x[0] for x in calls], ["env", "vault", "cred"])
        self.assertEqual(calls[0][1], "env_m")
        env = cloud_runner.read_env(path)[0]
        self.assertEqual((env["MANAGED_VAULT_ID_MAIN"], env["MANAGED_VAULT_ID"]), ("vlt_new", "vlt_owa"))
        self.assertIn("MANAGED_VAULT_ID_MAIN", out.getvalue())
        c, calls = self.client()
        path.write_text(ENV_TEXT + f"TYPESAFE_API_KEY={self.JEV}\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(err), contextlib.redirect_stderr(err):
            self.assertEqual(cloud_runner.main(["jev", "main"], client=c), 1)
        self.assertEqual(calls, [])
        self.assertIn("ANTHROPIC_API_KEY_MAIN, MANAGED_ENVIRONMENT_ID_MAIN", err.getvalue())

    def test_jev_setup_names_missing_keys(self):
        c, calls = self.client()
        code, out, _ = self.run_jev(ENV_TEXT, c)
        self.assertEqual((code, calls), (1, []))
        self.assertIn("TYPESAFE_API_KEY", out)


TOOLS = [{"type": "agent_toolset_20260401", "default_config": {"enabled": True, "permission_policy": {"type": "auto"}},
          "configs": [{"name": "web_fetch", "enabled": False}, {"name": "web_search", "enabled": False}]}]


class SetupClient:
    """create_agent(body) / create_environment(body) -> the next id; each call recorded; fail_on names a call to refuse."""

    def __init__(self, fail_on=None):
        self.calls, self.fail_on, self.ids = [], fail_on, iter(["agent_worker1", "agent_coord1"])

    def create_agent(self, body):
        self.calls.append(("agent", body))
        if self.fail_on == ("agent", len([c for c in self.calls if c[0] == "agent"])):
            raise RuntimeError("Managed Agents POST agents: HTTP 500")
        return next(self.ids)

    def create_environment(self, body):
        self.calls.append(("environment", body))
        if self.fail_on == ("environment", 1):
            raise RuntimeError("Managed Agents POST environments: HTTP 500")
        return "env_new1"

    def start(self, *a, **k):
        raise AssertionError("setup starts no session")


class SetupTest(Base):
    HEAD = f"# cloud runner\nexport ANTHROPIC_API_KEY='{KEY}'\n\nGH_TOKEN={GH}\n"

    def setup_run(self, text, client, mode=0o600):
        path = self.base / "cloud-runner.env"
        path.write_text(text)
        os.chmod(path, mode)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cloud_runner.main(["setup"], client=client)
        return code, out.getvalue(), err.getvalue(), path

    def test_setup_creates_worker_agent_and_environment(self):
        fake = SetupClient()
        code, _, _, path = self.setup_run(self.HEAD + "PROVEN=0\n", fake, mode=0o640)
        self.assertEqual(code, 0)
        worker = {"name": "scrum-sonnet-worker", "description": cloud_runner.WORKER_DESCRIPTION,
                  "model": "claude-sonnet-5-5", "tools": TOOLS}
        coordinator = {"name": "scrum-coordinator", "description": cloud_runner.AGENT_DESCRIPTION,
                       "model": "claude-opus-5-5", "tools": TOOLS,
                       "multiagent": {"type": "multiagent_20261001",
                                      "subagents": {"type": "enabled",
                                                    "predefined_agents": ["agent_worker1", {"type": "self"}],
                                                    "inline_agents": {"type": "disabled"}},
                                      "workflows": {"type": "disabled"}}}
        environment = {"name": "scrum-cloud-runner",
                       "config": {"type": "cloud", "networking": {
                           "type": "limited", "allow_package_managers": True,
                           "allowed_hosts": ["github.com", "api.github.com", "codeload.github.com",
                                             "objects.githubusercontent.com", "raw.githubusercontent.com",
                                             "api.typesafe.ai", "binaries.prisma.sh", "nodejs.org"]}}}
        self.assertEqual(fake.calls, [("agent", worker), ("agent", coordinator), ("environment", environment)])
        self.assertEqual(path.read_text(), self.HEAD + "PROVEN=0\nMANAGED_WORKER_AGENT_ID=agent_worker1\n"
                         "MANAGED_AGENT_ID=agent_coord1\nMANAGED_ENVIRONMENT_ID=env_new1\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith(".cloud-runner")], [])
        self.assertEqual(cloud_runner.read_env(path)[0]["MANAGED_AGENT_ID"], "agent_coord1")

    def test_setup_replaces_an_empty_id_line_in_place(self):
        fake = SetupClient()
        code, _, _, path = self.setup_run(self.HEAD + "MANAGED_AGENT_ID=\nPROVEN=1\n", fake)
        self.assertEqual(code, 0)
        self.assertEqual(path.read_text(), self.HEAD + "MANAGED_AGENT_ID=agent_coord1\nPROVEN=1\n"
                         "MANAGED_WORKER_AGENT_ID=agent_worker1\nMANAGED_ENVIRONMENT_ID=env_new1\n")

    def test_setup_prints_no_value(self):
        code, out, err, _ = self.setup_run(self.HEAD, SetupClient())
        self.assertEqual(code, 0)
        for name in ("MANAGED_WORKER_AGENT_ID", "MANAGED_AGENT_ID", "MANAGED_ENVIRONMENT_ID"):
            self.assertIn(name, out)
        for value in (KEY, GH, "agent_worker1", "agent_coord1", "env_new1"):
            self.assertNotIn(value, out + err)
        code, out, err, _ = self.setup_run(self.HEAD, SetupClient(fail_on=("environment", 1)))
        self.assertEqual(code, 1)
        for value in (KEY, GH, "agent_worker1", "agent_coord1"):
            self.assertNotIn(value, out + err)

    def test_setup_noop_when_both_ids_set(self):
        text = self.HEAD + "MANAGED_AGENT_ID=agent_01ABC\nMANAGED_ENVIRONMENT_ID=env_01XYZ\n"
        fake = SetupClient()
        with mock.patch.object(cloud_runner.os, "replace", side_effect=AssertionError("no write")):
            code, _, _, path = self.setup_run(text, fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertEqual(path.read_text(), text)

    def test_setup_resumes_after_partial_failure(self):
        fake = SetupClient(fail_on=("environment", 1))
        code, _, _, path = self.setup_run(self.HEAD, fake)
        self.assertEqual(code, 1)
        self.assertEqual(path.read_text(), self.HEAD + "MANAGED_WORKER_AGENT_ID=agent_worker1\n"
                         "MANAGED_AGENT_ID=agent_coord1\n")  # both agent ids kept though the third call failed
        again = SetupClient()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cloud_runner.main(["setup"], client=again), 0)
        self.assertEqual([c[0] for c in again.calls], ["environment"])
        self.assertEqual(cloud_runner.read_env(path)[0]["MANAGED_ENVIRONMENT_ID"], "env_new1")
        # a stored worker with no coordinator: only the coordinator and environment are created, on that worker
        stored = SetupClient()
        stored.ids = iter(["agent_coord2"])
        code, _, _, path = self.setup_run(self.HEAD + "MANAGED_WORKER_AGENT_ID=agent_old\n", stored)
        self.assertEqual(code, 0)
        self.assertEqual([c[0] for c in stored.calls], ["agent", "environment"])
        self.assertEqual(stored.calls[0][1]["multiagent"]["subagents"]["predefined_agents"][0], "agent_old")
        self.assertEqual(cloud_runner.read_env(path)[0]["MANAGED_AGENT_ID"], "agent_coord2")
        # a failed second create keeps the worker it made
        fake = SetupClient(fail_on=("agent", 2))
        code, _, _, path = self.setup_run(self.HEAD, fake)
        self.assertEqual(code, 1)
        self.assertEqual(path.read_text(), self.HEAD + "MANAGED_WORKER_AGENT_ID=agent_worker1\n")

    def test_setup_missing_key_exits_1(self):
        for text in ("# nothing\n", None):
            with self.subTest(text=text):
                fake, err = SetupClient(), io.StringIO()
                path = self.base / "cloud-runner.env"
                path.unlink(missing_ok=True)
                if text is not None:
                    path.write_text(text)
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cloud_runner.main(["setup"], client=fake), 1)
                self.assertIn("ANTHROPIC_API_KEY", err.getvalue())
                self.assertEqual(fake.calls, [])

    def test_bad_id_never_written(self):
        fake = SetupClient()
        fake.ids = iter(["agent_x\nPROVEN=1"])
        code, _, _, path = self.setup_run(self.HEAD, fake)
        self.assertEqual(code, 1)
        self.assertEqual(path.read_text(), self.HEAD)


class SetupMainTest(Base):
    """Job 2132: `setup main` makes main's agents and environment with ANTHROPIC_API_KEY_MAIN and stores their ids
    beside it with the _MAIN suffix; owa's ids never count as main's."""
    HEAD = SetupTest.HEAD
    OWA = "MANAGED_WORKER_AGENT_ID=agent_ow\nMANAGED_AGENT_ID=agent_oc\nMANAGED_ENVIRONMENT_ID=env_oe\n"
    MAIN_KEY = "sk-ant-api03-MAINSECRETKEY"

    def run_main(self, text, client):
        path = self.base / "cloud-runner.env"
        path.write_text(text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cloud_runner.main(["setup", "main"], client=client)
        return code, out.getvalue(), err.getvalue(), path

    def test_setup_main_writes_suffixed_ids(self):
        text = self.HEAD + self.OWA + f"ANTHROPIC_API_KEY_MAIN={self.MAIN_KEY}\n"
        fake = SetupClient()
        code, out, err, path = self.run_main(text, fake)
        self.assertEqual(code, 0, err)
        self.assertEqual([c[0] for c in fake.calls], ["agent", "agent", "environment"])
        self.assertEqual(fake.calls[1][1]["multiagent"]["subagents"]["predefined_agents"][0], "agent_worker1")
        self.assertEqual(path.read_text(), text + "MANAGED_WORKER_AGENT_ID_MAIN=agent_worker1\n"
                         "MANAGED_AGENT_ID_MAIN=agent_coord1\nMANAGED_ENVIRONMENT_ID_MAIN=env_new1\n")
        for name in ("MANAGED_WORKER_AGENT_ID_MAIN", "MANAGED_AGENT_ID_MAIN", "MANAGED_ENVIRONMENT_ID_MAIN"):
            self.assertIn(name, out)
        for value in (KEY, self.MAIN_KEY, GH, "agent_worker1", "agent_coord1", "env_new1"):
            self.assertNotIn(value, out + err)

    def test_setup_main_uses_mains_key(self):
        seen = []
        real = cloud_runner.HttpClient

        class Spy:
            def __init__(self, env):
                seen.append(env.get("ANTHROPIC_API_KEY"))
                raise RuntimeError("stop here")
        with mock.patch.object(cloud_runner, "HttpClient", Spy):
            code, _, err, _ = self.run_main(self.HEAD + f"ANTHROPIC_API_KEY_MAIN={self.MAIN_KEY}\n", None)
        self.assertIs(real, cloud_runner.HttpClient)
        self.assertEqual((code, seen), (1, [self.MAIN_KEY]))
        self.assertNotIn(self.MAIN_KEY, err)

    def test_setup_main_without_mains_key_names_it(self):
        fake = SetupClient()
        code, out, err, path = self.run_main(self.HEAD + self.OWA, fake)
        self.assertEqual((code, fake.calls), (1, []))
        self.assertIn("ANTHROPIC_API_KEY_MAIN", err)
        self.assertEqual(path.read_text(), self.HEAD + self.OWA)

    def test_setup_main_noop_when_its_ids_are_set(self):
        text = (self.HEAD + f"ANTHROPIC_API_KEY_MAIN={self.MAIN_KEY}\nMANAGED_AGENT_ID_MAIN=agent_m\n"
                "MANAGED_ENVIRONMENT_ID_MAIN=env_m\n")
        fake = SetupClient()
        code, out, _, path = self.run_main(text, fake)
        self.assertEqual((code, fake.calls, path.read_text()), (0, [], text))
        self.assertIn("MANAGED_AGENT_ID_MAIN and MANAGED_ENVIRONMENT_ID_MAIN are set", out)

    def test_unknown_account_is_a_usage_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cloud_runner.main(["setup", "work"], client=SetupClient()), 2)
        self.assertIn("usage", err.getvalue())


class ProveTest(Base):
    def test_prove_one_short_session_with_fake_client(self):
        (self.base / "cloud-runner.env").write_text(ENV_TEXT.replace("PROVEN=1\n", ""))  # before the proof
        fake = FakeClient({"sesn_1": [{"ended": False}, {"ended": True, "model": "claude-haiku-4-5",
                                                          "usage": {"input_tokens": 20, "output_tokens": 2},
                                                          "runtime_s": 36}]})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cloud_runner.time, "sleep") as nap:
            self.assertEqual(cloud_runner.main(["prove"], client=fake), 0)
        self.assertEqual(len(fake.prompts), 1)
        self.assertNotIn("\n", fake.prompts[0])
        self.assertIn("one word", fake.prompts[0])
        self.assertEqual(fake.asked, ["sesn_1", "sesn_1"])
        nap.assert_called()
        self.assertIn("sesn_1", out.getvalue())
        self.assertIn("$0.0008", out.getvalue())  # 30/1e6 + 0.01 h x $0.08 = $0.00083
        self.assertNotIn(KEY, out.getvalue())

    def test_prove_sets_budget(self):
        (self.base / "cloud-runner.env").write_text(ENV_TEXT.replace("PROVEN=1\n", ""))
        fake = FakeClient({"sesn_1": [{"ended": True, "model": "claude-haiku-4-5", "cost_usd": 0.03,
                                       "usage": {"input_tokens": 20}, "runtime_s": 36}]})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cloud_runner.main(["prove"], client=fake), 0)
        self.assertEqual(fake.starts, [{"resources": (), "budget_cents": 100}])
        self.assertEqual(cloud_runner.PROVE_CAP_CENTS, 100)
        self.assertIn("reported cost $0.0300", out.getvalue())

    def test_prove_missing_env_exits_1(self):
        (self.base / "cloud-runner.env").write_text(f"ANTHROPIC_API_KEY={KEY}\nMANAGED_AGENT_ID=agent_01ABC\n")
        fake, err = FakeClient(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cloud_runner.main(["prove"], client=fake), 1)
        self.assertIn("GH_TOKEN", err.getvalue())
        self.assertIn("MANAGED_ENVIRONMENT_ID", err.getvalue())
        self.assertNotIn(KEY, err.getvalue())
        self.assertNotIn("agent_01ABC", err.getvalue())
        self.assertEqual(fake.prompts, [])


if __name__ == "__main__":
    unittest.main()
