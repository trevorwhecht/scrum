import json, os, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"  # no test run makes a sound
os.environ.pop("SCRUM_SHOP", None)  # a shop Mac sets it; cmd_set refuses lane=fast before B simple-fit (job 1400)
os.environ["SCRUM_FREE_RAM"] = "100"  # machine_ok passes unless a test says so; no test runs memory_pressure
os.environ["SCRUM_VM_PRESSURE"] = "1"  # kernel memory pressure normal unless a test says so; no test runs sysctl
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")  # never Trevor's real cool-down flag
os.environ["SCRUM_SWAP_PCT"] = "1"  # swap nearly empty unless a test says so; no test runs sysctl
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"  # CPU nearly idle unless a test says so; no test runs top or reads the real CPU log
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"  # load nearly nil unless a test says so; no test reads the real load average
os.environ["SCRUM_NET_UP"] = "1"  # the network lookup passes unless a test says so; no test resolves api.anthropic.com
os.environ.setdefault("SCRUM_PS", os.devnull)  # no live sessions unless a test says so, whatever this machine runs
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # job 971: finish_first reads every registered board; never the real ones
import board  # noqa: E402

BOARD_PY = ROOT / "skills" / "trevskills-scrum" / "board.py"
NOW = 1_000_000


def usage(five=None, seven=None, written_at=NOW):
    """A usage.json dict. five/seven = (used_percentage, seconds until resets_at)."""
    limits = {}
    for key, w, base in (("five_hour", five, written_at), ("seven_day", seven, written_at)):
        if w is not None:
            limits[key] = {"used_percentage": w[0], "resets_at": base + w[1]}
    return {"rate_limits": limits, "written_at": written_at}


class PaceCapTest(unittest.TestCase):
    def test_pace_cap_always_none(self):
        """Usage pacing gates nothing (job 282); continue.py reads pace_cap, so it must stay importable and say None."""
        for u in (usage(five=(62.5, 9000)), usage(five=(100, 9000), seven=(100, 302400)), usage(five=(20, 9000)),
                  None, {}, "x"):
            for base in (None, 1, 3, 5):
                self.assertIsNone(board.pace_cap(u, NOW, base), (u, base))

    def test_no_fixed_session_caps(self):
        self.assertFalse(hasattr(board, "slot_cap"))
        self.assertFalse(hasattr(board, "RUNALL_MAX_IN_PROGRESS"))


class StatuslineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "sub" / "usage.json"
        env = mock.patch.dict(os.environ, {"SCRUM_USAGE": str(self.path)})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, stdin):
        return subprocess.run([sys.executable, str(BOARD_PY), "statusline"], input=stdin, capture_output=True,
                              text=True, env={**os.environ, "SCRUM_USAGE": str(self.path)})

    def test_statusline_writes_usage_and_prints_summary(self):
        limits = {"five_hour": {"used_percentage": 42, "resets_at": 1760000000},
                  "seven_day": {"used_percentage": 18.4, "resets_at": 1760500000}}
        before = int(time.time())
        with mock.patch.object(board.os, "replace", wraps=os.replace) as rep:
            self.assertEqual(board.cmd_statusline(json.dumps({"model": {"id": "x"}, "rate_limits": limits})),
                             "5h 42% · 7d 18%")
        (src, dst), _ = rep.call_args
        self.assertEqual((Path(src).parent, Path(dst)), (self.path.parent, self.path))
        data = json.loads(self.path.read_text())
        self.assertEqual(data["rate_limits"], limits)
        self.assertEqual(sorted(data), ["rate_limits", "written_at"])
        self.assertIsInstance(data["written_at"], int)
        self.assertTrue(before <= data["written_at"] <= int(time.time()))
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["usage.json"])  # no temp left behind
        out = self.run_cli(json.dumps({"rate_limits": limits}))
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "5h 42% · 7d 18%\n", ""))

    def test_statusline_without_rate_limits_writes_nothing(self):
        for stdin in ('{"model": {"id": "x"}}', "not json", "", "[1, 2]", '{"rate_limits": null}'):
            out = self.run_cli(stdin)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "\n", ""), stdin)
            self.assertFalse(self.path.exists(), stdin)
        self.path.parent.mkdir(parents=True)
        self.path.write_text("old")
        self.assertEqual(self.run_cli("{}").stdout, "\n")
        self.assertEqual(self.path.read_text(), "old")
        # only one window present: only that one is printed
        self.assertEqual(board.cmd_statusline('{"rate_limits": {"seven_day": {"used_percentage": 7.6, "resets_at": 1}}}'),
                         "7d 8%")
        self.assertEqual(board.cmd_statusline('{"rate_limits": {"five_hour": {"used_percentage": 99, "resets_at": 1}}}'),
                         "5h 99%")

    def merge(self, old, new):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if old is not None:
            self.path.write_text(old if isinstance(old, str) else json.dumps({"rate_limits": old, "written_at": 1}))
        board.cmd_statusline(json.dumps({"rate_limits": new}))
        return json.loads(self.path.read_text())

    def test_statusline_stale_partial_payload_keeps_higher(self):
        t = int(time.time()) + 5000
        got = self.merge({"five_hour": {"used_percentage": 80, "resets_at": t},
                          "seven_day": {"used_percentage": 50, "resets_at": t + 9}},
                         {"seven_day": {"used_percentage": 29, "resets_at": t + 9}})
        self.assertEqual(got["rate_limits"], {"five_hour": {"used_percentage": 80, "resets_at": t},
                                              "seven_day": {"used_percentage": 50, "resets_at": t + 9}})

    def test_statusline_merge_drops_expired_keeps_unexpired(self):
        t = int(time.time())
        got = self.merge({"five_hour": {"used_percentage": 80, "resets_at": t - 5},
                          "seven_day": {"used_percentage": 50, "resets_at": t + 500}}, {"extra": 1})
        self.assertEqual(got["rate_limits"], {"extra": 1, "seven_day": {"used_percentage": 50, "resets_at": t + 500}})

    def test_statusline_merge_later_resets_at_wins(self):
        t = int(time.time()) + 500
        old = {"five_hour": {"used_percentage": 80, "resets_at": t}}
        new = {"five_hour": {"used_percentage": 3, "resets_at": t + 100}}
        self.assertEqual(self.merge(old, new)["rate_limits"], new)
        older = {"five_hour": {"used_percentage": 1, "resets_at": t - 100}}
        self.assertEqual(self.merge(old, older)["rate_limits"], old)

    def test_statusline_merge_equal_resets_higher_used(self):
        t = int(time.time()) + 500
        lo, hi = {"five_hour": {"used_percentage": 10, "resets_at": t}}, {"five_hour": {"used_percentage": 60, "resets_at": t}}
        self.assertEqual(self.merge(lo, hi)["rate_limits"], hi)
        self.assertEqual(self.merge(hi, lo)["rate_limits"], hi)

    def test_statusline_writes_the_config_dir_usage_file(self):
        """An OWA session (CLAUDE_CONFIG_DIR set, no SCRUM_USAGE) writes its own usage.json, never main's."""
        owa, main = Path(self.tmp.name) / "owa", Path(self.tmp.name) / "main"
        owa.mkdir()
        main.mkdir()
        accounts = json.dumps([["main", str(main), None], ["owa", str(owa), [80, 90]]])
        env = {k: v for k, v in os.environ.items() if k != "SCRUM_USAGE"}
        with mock.patch.dict(os.environ, {**env, "CLAUDE_CONFIG_DIR": str(owa), "SCRUM_ACCOUNTS": accounts}, clear=True):
            board.cmd_statusline(json.dumps({"rate_limits": {"five_hour": {"used_percentage": 33, "resets_at": 9}}}))
        self.assertEqual(json.loads((owa / "usage.json").read_text())["rate_limits"]["five_hour"]["used_percentage"], 33)
        self.assertFalse((main / "usage.json").exists())

    def test_scrum_usage_wins_over_config_dir(self):
        owa = Path(self.tmp.name) / "owa"
        owa.mkdir()
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(owa)}):
            board.cmd_statusline(json.dumps({"rate_limits": {"five_hour": {"used_percentage": 44, "resets_at": 9}}}))
        self.assertEqual(json.loads(self.path.read_text())["rate_limits"]["five_hour"]["used_percentage"], 44)
        self.assertFalse((owa / "usage.json").exists())

    def test_statusline_merge_bad_or_missing_old_file(self):
        new = {"five_hour": {"used_percentage": 5, "resets_at": 1}}
        for old in (None, "not json", "[1]", '{"rate_limits": 3}'):
            self.path.unlink(missing_ok=True)
            got = self.merge(old, new)
            self.assertEqual(got["rate_limits"], new, old)
            self.assertTrue(abs(got["written_at"] - time.time()) < 60, old)


class ReadyPacingTest(unittest.TestCase):
    def setUp(self):
        hc = mock.patch.object(board, "HEAVY_PER_MAC", 99)  # job 1314: these fixtures start many default-lane jobs; HeavyCap tests keep the real cap
        hc.start()
        self.addCleanup(hc.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "scrum"
        self.usage = Path(self.tmp.name) / "usage.json"
        env = mock.patch.dict(os.environ, {"SCRUM_USAGE": str(self.usage)})
        env.start()
        self.addCleanup(env.stop)
        pace = mock.patch.object(board, "PACE_LEAD_PCT", 1000)  # these fixtures sit at 50 % elapsed: test the ladder alone
        pace.start()
        self.addCleanup(pace.stop)
        hold = mock.patch.object(board, "USAGE_HOLD_PCT", 101)  # the 90 % hold has its own tests: here the ladder alone
        hold.start()
        self.addCleanup(hold.stop)

    def write_usage(self, p5):
        """A fresh usage file whose five_hour window projects to p5 % (half the window elapsed)."""
        now = int(time.time())
        self.usage.write_text(json.dumps(usage(five=(p5 / 2, 9000), written_at=now)))

    def jobs(self):
        return {j["id"]: j for j in json.loads((self.root / "board.json").read_text())["jobs"]}

    def spec(self, job_id, path):
        p = self.root / "jobs" / job_id / "spec.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# x\n## Likely files\n- `{path}`: why\n")

    def runall(self, n):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "backlog.md").write_text("".join(f"- [ ] item {i}\n" for i in range(n)))
        out = board.cmd_runall_start(self.root)
        with board.locked_board(self.root) as b:  # past BigBoy step 2, as `ready --specs-done` leaves it (job 1275)
            board.find(b, out["id"]).pop("childSpecs", None)
        for i, k in enumerate(out["children"]):
            self.spec(k, f"src/{i}.py")
        return out["id"], out["children"]

    def bigboy(self, n):
        parent = board.cmd_new(self.root, "Big")
        board.cmd_set(self.root, parent, ["lane=bigboy", "stage=plan"])
        tickets = "".join(f"### T{i}: Part {i}\nDepends on: {'none' if i < n else ', '.join(f'T{j}' for j in range(1, n))}\n"
                          f"Parallel: yes — disjoint\nExposure: {'yes' if i == n else 'no'}\nHard stops: none\n"
                          f"Human setup: none\nBuild part {i}.\n" for i in range(1, n + 1))
        (self.root / "jobs" / parent / "plan.md").write_text(
            "PLAN: READY\n# Big\n## Goal\nShip it.\n## Done when\n1. Works.\n## Tickets\n" + tickets + "## Assumptions\n- none\n")
        kids = board.cmd_plan_apply(self.root, parent)["children"]
        with board.locked_board(self.root) as b:  # past BigBoy step 2, as `ready --specs-done` leaves it (job 1275)
            board.find(b, parent).pop("childSpecs", None)
        for i, k in enumerate(kids):
            self.spec(k, f"src/{i}.py")
        return parent, kids[:-1]  # the last (exposure) child depends on all the others

    def test_ready_ignores_usage_pacing_and_runall_cap(self):
        """8 waiting non-overlapping children beside 6 in progress: only free RAM and, at 40% free or less, the young-session ramp (ram_room)
        and machine_ok limit the batch, never usage.json or a Run-all count cap."""
        for ram, claims, reason in (("40", 1, None), ("14", 0, "waiting: free RAM 14% (< 20%)")):
            self.tmp.cleanup()
            self.root.parent.mkdir(parents=True, exist_ok=True)
            self.write_usage(130)  # projected 130 %: the old pace cap was 1
            parent, kids = self.runall(14)
            for k in kids[:6]:
                board.cmd_set(self.root, k, ["stage=build", "round=1", "builder=claude"])
            with mock.patch.dict(os.environ, SCRUM_FREE_RAM=ram, SCRUM_SWAP_PCT="0"):
                out = board.cmd_ready(self.root, parent)
            self.assertEqual((out["ready"], out["in_progress"]), (kids[6:6 + claims], 6 + claims), ram)
            self.assertEqual(self.jobs()[parent].get("reason"), reason, ram)

    def test_ram_room_ramps_young_sessions(self):
        """Free RAM at 2x the minimum still starts at most MAX_YOUNG_SESSIONS at once: the 2026-11-04 wake burst started 10."""
        for young, room, light_room in ((0, 1, 2), (1, 0, 1), (2, 0, 0)):
            ages = [5] * young + [600] * 3
            with mock.patch.dict(os.environ, SCRUM_FREE_RAM="40", SCRUM_SWAP_PCT="0"), \
                    mock.patch.object(board, "session_ages", return_value=ages):
                self.assertEqual(board.ram_room(floor=0), room, young)
                self.assertEqual(board.ram_room(floor=0, light=True), light_room, young)

    def held_board(self, held, pct):
        """Run-all parent with 3 children sharing Likely file x: `held` of A, C limit-held in build, B waiting."""
        self.usage.write_text(json.dumps(usage(five=(pct, 9000), written_at=int(time.time()))))
        parent, (a, b, c) = self.runall(3)
        for k in (a, b, c):
            self.spec(k, "x")
        board.cmd_set(self.root, b, ["lane=fast"])
        for k in held:
            job = {"A": a, "C": c}[k]
            board.cmd_set(self.root, job, ["stage=build", "round=1", "builder=claude"])
            self.set_hold(job)
        return parent, b

    def set_hold(self, job_id):
        path = self.root / "board.json"
        data = json.loads(path.read_text())
        for j in data["jobs"]:
            if j["id"] == job_id:
                j["limitResetAt"] = int(time.time()) + 3600
        path.write_text(json.dumps(data))

    def claimed(self, held, pct):
        parent, b = self.held_board(held, pct)
        board.cmd_ready(self.root, parent)
        return self.jobs()[b]["stage"] == "spec"

    def test_ready_held_kids_yield_when_cap_below_held(self):
        self.assertTrue(self.claimed("AC", 96))  # allowance 1 < 2 held

    def test_ready_held_kids_keep_slot_when_cap_covers_them(self):
        self.assertFalse(self.claimed("A", 96))  # allowance 1 >= 1 held

    def test_ready_held_kids_keep_slot_without_taper(self):
        self.assertFalse(self.claimed("A", 0))  # 0 % used: no taper

    def test_ready_held_kids_yield_still_respects_zero_cap(self):
        self.assertFalse(self.claimed("AC", 99))  # allowance 0: nothing is claimed

    def two_accounts(self, main_pct, owa_pct):
        """SCRUM_ACCOUNTS main (SCRUM_USAGE) + owa, each with a fresh five_hour reading at that used %."""
        owa = Path(self.tmp.name) / "owa"
        owa.mkdir(exist_ok=True)
        now = int(time.time())
        self.usage.write_text(json.dumps(usage(five=(main_pct, 9000), written_at=now)))
        (owa / "usage.json").write_text(json.dumps(usage(five=(owa_pct, 9000), written_at=now)))
        env = mock.patch.dict(os.environ, SCRUM_ACCOUNTS=json.dumps([["main", "/unused", None], ["owa", str(owa), [80, 90]]]))
        env.start()
        self.addCleanup(env.stop)

    def test_ready_claims_when_only_main_is_full(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.two_accounts(99, 10)
        parent, kids = self.runall(1)
        self.assertEqual(board.cmd_ready(self.root, parent)["ready"], kids)

    def test_ready_holds_when_every_account_is_full(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.two_accounts(99, 85)
        board.note_limit("main", int(time.time()) + 3600)  # the primary stops only on its limit (job 1182)
        parent, kids = self.runall(1)
        self.assertEqual(board.cmd_ready(self.root, parent)["ready"], [])
        job = self.jobs()[parent]
        self.assertEqual(job["stage"], "running")
        self.assertTrue(job["reason"].startswith("waiting: no account has room: main limited until"), job["reason"])
        self.assertIn("; owa reserve 5h 85% used", job["reason"])

    def test_ready_only_held_kids_left_keeps_parent_running(self):
        parent, b = self.held_board("AC", 96)  # allowance 1 < 2 held, and no waiting sibling to claim
        path = self.root / "board.json"
        data = json.loads(path.read_text())
        next(j for j in data["jobs"] if j["id"] == b)["stage"] = "done"
        path.write_text(json.dumps(data))
        out = board.cmd_ready(self.root, parent)
        self.assertEqual((out["ready"], out["in_progress"]), ([], 2))
        self.assertEqual(self.jobs()[parent]["stage"], "running")

class UsageHoldTest(unittest.TestCase):
    def test_usage_hold_90(self):
        for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
            kw = lambda pct: {"five" if key == "five_hour" else "seven": (pct, 7200)}
            with mock.patch.object(board, "PACE_LEAD_PCT", 1000):
                held = board.usage_allowance(usage(**kw(90)), NOW, 0)
                self.assertEqual(held, 0)
                self.assertTrue(held.reason.startswith(f"hold {label} 90% used (90% cap), resets "), held.reason)
                self.assertIsNone(board.usage_allowance(usage(**kw(89)), NOW, 0))

    def test_usage_hold_near_reset(self):
        held = board.usage_allowance(usage(five=(95, 600)), NOW, 0)
        self.assertEqual(held, 0)
        self.assertTrue(held.reason.startswith("hold 5h 95%"), held.reason)

    def test_usage_hold_expired_or_stale(self):
        self.assertIsNone(board.usage_allowance(usage(five=(95, 0)), NOW, 0))
        self.assertIsNone(board.usage_allowance(usage(five=(95, -5)), NOW, 0))
        self.assertIsNone(board.usage_allowance(usage(five=(95, 600), written_at=NOW - 301), NOW, 0))


class AccountEnv(unittest.TestCase):
    """A main and an owa config dir under a temp folder, listed through SCRUM_ACCOUNTS; SCRUM_USAGE unset."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.main, self.owa = base / "main", base / "owa"
        self.main.mkdir()
        self.owa.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("SCRUM_USAGE", "CLAUDE_CONFIG_DIR")}
        env["SCRUM_ACCOUNTS"] = json.dumps([["main", str(self.main), None], ["owa", str(self.owa), [80, 90]]])
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        pace = mock.patch.object(board, "PACE_LEAD_PCT", 1000)  # 9000 s fixtures are 50 % elapsed: the ladder and reserves alone
        pace.start()
        self.addCleanup(pace.stop)
        hold = mock.patch.object(board, "USAGE_HOLD_PCT", 101)  # the 90 % hold has its own tests: here the ladder alone
        hold.start()
        self.addCleanup(hold.stop)

    def write(self, folder, five=None, seven=None, written_at=NOW):
        (folder / "usage.json").write_text(json.dumps(usage(five, seven, written_at)))


class AccountsTest(AccountEnv):
    def test_accounts_order_env_override_and_missing_dir(self):
        self.assertEqual(board.ACCOUNTS, (("main", "~/.claude", (None, 97)), ("owa", "~/.claude-owa", (None, 97))))
        self.assertEqual(board.accounts(), [("main", self.main, None), ("owa", self.owa, (80, 90))])
        self.assertEqual(board.accounts()[1].reserve, (80, 90))
        gone = Path(self.tmp.name) / "gone"
        with mock.patch.dict(os.environ, SCRUM_ACCOUNTS=json.dumps([["main", str(gone), None], ["owa", str(gone), None]])):
            self.assertEqual(board.accounts(), [("main", gone, None)])  # the first stays, a later missing dir drops
        del os.environ["SCRUM_ACCOUNTS"]
        home = Path(self.tmp.name)
        (home / ".claude-owa").mkdir()
        with mock.patch.dict(os.environ, HOME=str(home)):
            self.assertEqual(board.accounts(), [("main", home / ".claude", (None, 97)), ("owa", home / ".claude-owa", (None, 97))])
            with mock.patch.dict(os.environ, SCRUM_USAGE="/x/usage.json"):
                self.assertEqual(board.accounts(), [("main", home / ".claude", (None, 97))])

    def test_usage_path_per_account(self):
        self.assertEqual(board.usage_path(), self.main / "usage.json")
        self.assertEqual(board.usage_path("owa"), self.owa / "usage.json")
        with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.owa)):
            self.assertEqual(board.usage_path(), self.owa / "usage.json")
            self.assertEqual(board.usage_path("main"), self.main / "usage.json")
        with mock.patch.dict(os.environ, SCRUM_USAGE="/x/u.json"):
            self.assertEqual(board.usage_path(), Path("/x/u.json"))
            self.assertEqual(board.usage_path("main"), Path("/x/u.json"))
            self.assertEqual(board.usage_path("owa"), self.owa / "usage.json")
        self.write(self.owa, five=(12, 9000))
        self.assertEqual(board.read_usage("owa")["rate_limits"]["five_hour"]["used_percentage"], 12)
        self.assertIsNone(board.read_usage("main"))


class PickAccountTest(AccountEnv):
    FULL = (99, 9000)  # 1 % left, resetting in 2.5 h: usage_allowance 0

    def test_tapered_main_with_owa_clear_gives_no_taper(self):
        """Job 1130: one account near its limit never caps claims while another has room with no taper."""
        self.write(self.main, five=(91, 9000))  # fresh, 9 % left: allowance 3
        self.assertEqual(int(board.usage_allowance(board.read_usage("main"), NOW, 0)), 3)
        self.assertEqual(board.pick_account(NOW), ("main", None))
        self.assertEqual(board.pick_account(NOW, 2), ("main", None))

    def test_owa_at_reserve_with_main_full_gives_none(self):
        self.write(self.main, seven=(10, 50000))  # main resets first: order stays main, owa
        board.note_limit("main", NOW + 60)  # the primary stops only on its limit (job 1182)
        for five, seven in (((80, 9000), (10, 90000)), ((10, 9000), (90, 90000))):
            self.write(self.owa, five=five, seven=seven, written_at=NOW)  # fresh: a stale reading holds nothing (job 1592)
            name, allow = board.pick_account(NOW)
            self.assertEqual((name, allow), (None, 0), (five, seven))
            self.assertTrue(allow.reason.startswith("no account has room: main limited until"), allow.reason)
            self.assertIn("owa reserve", allow.reason)

    def test_primary_is_never_held_and_the_roles_flip(self):
        """Job 1139: the account whose 7d resets soonest has no reserve; the other is held at 90 %."""
        os.environ["SCRUM_ACCOUNTS"] = json.dumps([["main", str(self.main), [80, 90]], ["owa", str(self.owa), [80, 90]]])
        self.write(self.main, seven=(95, 90000))
        self.write(self.owa, seven=(95, 50000))  # owa resets first: primary, not held
        self.assertEqual(board.primary_account(NOW), "owa")
        self.assertIsNone(board.reserve_hit(board.accounts()[1], board.read_usage("owa"), NOW))
        self.assertIn("reserve 7d 95%", board.reserve_hit(board.accounts()[0], board.read_usage("main"), NOW))
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.write(self.owa, seven=(95, 100000))  # owa now resets last: it flips to backup
        self.assertEqual(board.primary_account(NOW), "main")
        self.assertIn("reserve 7d", board.reserve_hit(board.accounts()[1], board.read_usage("owa"), NOW))

    def test_primary_never_held_by_pace_hold_or_taper(self):
        """Job 1182: the primary has no cap: pace, the 90 % hold and the taper never skip it; only its limit marker fails over."""
        with mock.patch.object(board, "PACE_LEAD_PCT", 15), mock.patch.object(board, "USAGE_HOLD_PCT", 90):
            self.write(self.main, seven=(72, 300000))  # 72 % used at 50 % elapsed: 22 points ahead of pace
            self.write(self.owa, seven=(4, 600000))
            self.assertEqual(board.pick_account(NOW), ("main", None))
            self.write(self.main, seven=(97, 300000))  # past the hold and the taper
            self.assertEqual(board.pick_account(NOW, 5), ("main", None))
            board.note_limit("main", NOW + 60)
            self.assertEqual(board.pick_account(NOW)[0], "owa")
            self.write(self.owa, seven=(90, 600000))  # the backup still stops at its 90 % reserve
            self.assertIsNone(board.pick_account(NOW)[0])

    def test_backup_skips_7d_pace_when_primary_resets_first(self):
        """Job 1242: the primary's fresh week arrives before the backup's reset, so the backup's 7d pace never holds it."""
        with mock.patch.object(board, "PACE_LEAD_PCT", 15):
            self.write(self.main, seven=(100, 172800))  # used up, resets first: primary
            self.write(self.owa, seven=(35, 500000))  # 35 % used at 17 % elapsed: 18 points ahead of pace
            self.assertEqual(board.pick_account(NOW)[0], "owa")
            self.write(self.owa, five=(60, 4 * 3600), seven=(35, 500000))  # its 5h pace still holds it
            self.assertIn("owa pace 5h", board.pick_account(NOW)[1].reason)
            os.environ["SCRUM_ACCOUNTS"] = json.dumps([["owa", str(self.owa), [80, 90]]])
            self.write(self.owa, seven=(35, 500000))  # a lone account keeps its 7d pace
            self.assertIn("owa pace 7d", board.pick_account(NOW)[1].reason)

    def test_full_primary_fails_over_without_a_marker(self):
        """Job 1216: a primary at 100 % of a window that has not reset has no room, limit marker or not."""
        self.write(self.main, seven=(100, 50000))  # resets first: primary
        self.write(self.owa, seven=(11, 600000))
        self.assertEqual(board.primary_account(NOW), "main")
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.write(self.main, five=(100, 9000), seven=(40, 50000))  # a full five-hour window refuses too
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.write(self.main, five=(100, -10), seven=(40, 50000))  # that window reset: main has room again
        self.assertEqual(board.pick_account(NOW), ("main", None))

    def test_owa_as_primary_hands_work_to_main_at_97(self):
        """Job 1208: OWA as primary is held at 97 % 7d (PRIMARY_RESERVE); main as primary is held at 98 (job 1228, then
        the HARD_STOP_PCT line, Trevor 2026-11-20)."""
        self.write(self.main, seven=(10, 600000))
        self.write(self.owa, seven=(96, 300000))  # owa resets first: primary
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.write(self.owa, seven=(97, 300000))
        self.assertEqual(board.pick_account(NOW)[0], "main")
        self.assertEqual(board.reserve_hit(board.accounts()[1], board.read_usage("owa"), NOW), "reserve 7d 97% used (keeps 97%)")
        self.write(self.main, seven=(97, 200000))  # main resets first now: primary, held only at 98
        self.assertEqual(board.pick_account(NOW)[0], "main")
        self.write(self.main, seven=(98, 200000))
        self.write(self.owa, seven=(50, 300000))
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.assertEqual(board.reserve_hit(board.accounts()[0], board.read_usage("main"), NOW), "reserve 7d 98% used (keeps 98%)")

    def test_non_dict_rate_limits_never_crash_primary_or_reset(self):
        """Job 1146: a usage.json whose rate_limits is a list or string must not crash primary_account or seven_day_reset."""
        self.write(self.main, seven=(95, 90000))
        for bad in (["x"], "x", 5):
            (self.owa / "usage.json").write_text(json.dumps({"rate_limits": bad, "written_at": NOW}))
            self.assertEqual(board.primary_account(NOW), "main")
            self.assertEqual(board.seven_day_reset("owa"), "")
            self.assertEqual(board.pick_account(NOW)[0], "main")

    def test_default_reserve_holds_the_backup_seven_day_only(self):
        """Job 1139: a backup's 5h never holds it; main and owa as backup keep 97 % 7d (Trevor 2026-12-19, 2026-12-21)."""
        os.environ["SCRUM_ACCOUNTS"] = json.dumps([[n, str(d), r] for (n, _, r), d in zip(board.ACCOUNTS, (self.main, self.owa))])
        main, owa = board.accounts()
        self.write(self.main, seven=(10, 50000))  # main resets first: owa is the backup
        self.write(self.owa, five=(99, 9000), seven=(96, 90000))
        self.assertIsNone(board.reserve_hit(owa, board.read_usage("owa"), NOW))
        self.write(self.owa, seven=(97, 90000))
        self.assertEqual(board.reserve_hit(owa, board.read_usage("owa"), NOW), "reserve 7d 97% used (keeps 97%)")
        self.write(self.owa, seven=(99, board.FINAL_HOUR_SECS))  # Trevor 2026-11-21: the final hour runs to 100 %
        self.assertIsNone(board.reserve_hit(owa, board.read_usage("owa"), NOW))
        self.write(self.owa, seven=(100, board.FINAL_HOUR_SECS))
        self.assertEqual(board.reserve_hit(owa, board.read_usage("owa"), NOW), "7d used up")
        self.write(self.owa, seven=(90, 90000))
        self.write(self.main, seven=(92, 95000))  # owa now resets first: primary, so main is the one held
        self.assertIsNone(board.reserve_hit(owa, board.read_usage("owa"), NOW))
        self.assertIsNone(board.reserve_hit(main, board.read_usage("main"), NOW))  # Trevor 2026-12-21: 92% limps on
        self.write(self.main, seven=(97, 95000))
        self.assertEqual(board.reserve_hit(main, board.read_usage("main"), NOW), "reserve 7d 97% used (keeps 97%)")

    def test_owa_below_reserve_with_main_full_gives_owa(self):
        self.write(self.main, five=self.FULL)
        self.write(self.owa, five=(79, 9000), seven=(89, 90000))
        self.assertEqual(board.pick_account(NOW)[0], "owa")

    def test_both_free_gives_main(self):
        self.write(self.main, five=(10, 9000))
        self.write(self.owa, five=(10, 9000))
        self.assertEqual(board.pick_account(NOW)[0], "main")

    def test_prefer_owa_with_both_free_gives_owa(self):
        self.assertEqual(board.pick_account(NOW, prefer="owa")[0], "owa")

    def test_prefer_owa_with_owa_full_gives_main(self):
        self.write(self.owa, five=self.FULL)
        self.assertEqual(board.pick_account(NOW, prefer="owa")[0], "main")

    def test_soonest_weekly_reset_first(self):
        self.write(self.main, seven=(10, 90000))
        self.write(self.owa, seven=(10, 80000))
        self.assertEqual(board.pick_account(NOW)[0], "owa")

    def test_soonest_reset_account_has_no_reserve(self):
        self.write(self.main, seven=(10, 90000))
        self.write(self.owa, seven=(95, 80000))  # job 1139: primary, so 95 % does not hold it
        self.assertEqual(board.pick_account(NOW)[0], "owa")

    def test_soonest_reset_prefer_wins(self):
        self.write(self.main, seven=(10, 90000))
        self.write(self.owa, seven=(10, 80000))
        self.assertEqual(board.pick_account(NOW, prefer="main")[0], "main")

    def test_no_weekly_window_keeps_accounts_order(self):
        read = board.read_usage
        with mock.patch.object(board, "read_usage", wraps=read) as spy:
            self.assertEqual(board.pick_account(NOW)[0], "main")
            self.assertEqual(spy.call_count, 2)
        self.write(self.main, seven=(10, -5))
        self.write(self.owa, seven=(10, -9))  # both expired
        self.assertEqual(board.pick_account(NOW)[0], "main")
        self.write(self.owa, seven=(10, 80000))  # only owa has one
        self.assertEqual(board.pick_account(NOW)[0], "owa")

    def test_limit_marker_and_reset_window(self):
        board.note_limit("main", NOW + 60)
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.assertEqual(board.pick_account(NOW + 61)[0], "main")
        self.write(self.owa, five=(95, -10))  # the reserve window already reset: no hold
        board.note_limit("main", NOW + 60)
        self.assertEqual(board.pick_account(NOW)[0], "owa")


class LimitBoundsTest(AccountEnv):
    def test_note_limit_bounds_reset_to_8_days(self):
        now = 1_800_000_000
        with mock.patch.object(board.time, "time", return_value=now):
            board.note_limit("owa", now + 8 * 86400 + 1)
            self.assertFalse((self.owa / "limit_until").exists())
            board.note_limit("owa", now + 8 * 86400 - 1)
            self.assertEqual((self.owa / "limit_until").read_text().strip(), str(now + 8 * 86400 - 1))

    def test_pick_account_switches_back_to_main(self):
        self.assertEqual(board.pick_account(NOW)[0], "main")  # both free
        board.note_limit("main", NOW + 60)
        with mock.patch.object(board.time, "time", return_value=NOW):
            board.note_limit("main", NOW + 60)
        self.assertEqual(board.pick_account(NOW)[0], "owa")
        self.assertEqual(board.pick_account(NOW + 61)[0], "main")

    def test_unittest_refuses_real_account_dirs(self):
        home = Path(self.tmp.name) / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude-owa").mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("SCRUM_ACCOUNTS", "SCRUM_USAGE")}
        with mock.patch.dict(os.environ, {**env, "HOME": str(home)}, clear=True):
            board.note_limit("main", time.time() + 60)
            board.note_limit("owa", time.time() + 60)
            self.assertIsNone(board.limited_until("owa", 0))
        self.assertEqual([p.name for p in home.rglob("limit_until")], [])


class FallbackAccountTest(AccountEnv):
    def test_all_limited_takes_the_soonest_reset(self):
        board.note_limit("main", NOW + 100000)
        board.note_limit("owa", NOW + 1800)
        self.assertEqual(board.fallback_account(NOW, "main"), "owa")

    def test_hard_stopped_account_goes_last(self):
        """Trevor 2026-11-20: a recorded account at HARD_STOP_PCT 7d loses to one that is only limited."""
        self.write(self.main, seven=(98, 50000))
        board.note_limit("owa", NOW + 1800)
        self.assertEqual(board.fallback_account(NOW, "main"), "owa")
        self.write(self.main, seven=(97, 50000))
        self.assertEqual(board.fallback_account(NOW, "main"), "main")

    def test_recorded_kept_when_tied_or_not_limited(self):
        self.assertEqual(board.fallback_account(NOW, "main"), "main")  # no marker: counts as now
        board.note_limit("main", NOW + 600)
        board.note_limit("owa", NOW + 600)
        self.assertEqual(board.fallback_account(NOW, "main"), "main")
        self.assertEqual(board.fallback_account(NOW, "owa"), "owa")


class LimitMarkerTest(AccountEnv):
    def test_limit_marker(self):
        self.assertEqual(board.limit_path("owa"), self.owa / "limit_until")
        self.assertIsNone(board.limited_until("owa", NOW))  # missing
        with mock.patch.object(board.os, "replace", wraps=os.replace) as rep:
            board.note_limit("owa", NOW + 100)
        self.assertEqual(Path(rep.call_args[0][1]), self.owa / "limit_until")
        self.assertEqual(board.limited_until("owa", NOW), NOW + 100)
        self.assertIsNone(board.limited_until("owa", NOW + 100))  # past
        self.assertIsNone(board.limited_until("main", NOW))  # per account
        (self.owa / "limit_until").write_text("soon")
        self.assertIsNone(board.limited_until("owa", NOW))  # malformed
        self.assertEqual(sorted(p.name for p in self.owa.iterdir()), ["limit_until"])  # no temp left behind


class SpawnAccountTest(AccountEnv):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name) / "scrum"
        self.root.mkdir()
        self.job = board.cmd_new(self.root, "x")
        # job 1275: spawn's live-session scan runs ps through subprocess.run, which a mocked Popen breaks
        alive = mock.patch.object(board, "session_alive_fn", return_value=lambda job: False)
        alive.start()
        self.addCleanup(alive.stop)

    def spawn(self, job_id=None, environ=None):
        with mock.patch.object(board.subprocess, "Popen") as popen, mock.patch.dict(os.environ, environ or {}):
            board.spawn(self.root, job_id or self.job, "resume")
        return popen.call_args.kwargs["env"]

    def account(self):
        return json.loads((self.root / "board.json").read_text())["jobs"][0].get("account")

    def test_spawn_sets_config_dir_and_records_account(self):
        board.note_limit("main", int(time.time()) + 3600)
        env = self.spawn()
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(self.owa))
        self.assertEqual(self.account(), "owa")
        self.assertIn("runlog", json.loads((self.root / "board.json").read_text())["jobs"][0])
        env = self.spawn("run-all")  # not on the board: still starts
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(self.owa))

    def test_spawn_accepts_str_root(self):
        (self.root / "project.md").write_text("- Orchestrator model: sonnet\n")
        with mock.patch.object(board.subprocess, "Popen") as popen:
            _, log = board.spawn(str(self.root), self.job, "resume")
        argv = popen.call_args.args[0]
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertRegex(log, r"^runs/[0-9]{8}-[0-9]{6}-resume-" + self.job + r"\.log$")
        self.assertTrue((self.root / log).exists())

    def test_main_spawn_drops_inherited_config_dir(self):
        env = self.spawn(environ={"CLAUDE_CONFIG_DIR": str(self.owa)})
        self.assertIsNone(env.get("CLAUDE_CONFIG_DIR"))  # never assertNotIn: it would print the whole env
        self.assertEqual(self.account(), "main")

    def test_restart_takes_the_primary_not_the_recorded_backup(self):
        """Job 1184: a job recorded on the backup restarts on the primary while it has room; only main's limit marker sends it to owa."""
        now = time.time()
        with mock.patch.object(board, "PACE_LEAD_PCT", 15), mock.patch.object(board, "USAGE_HOLD_PCT", 90):
            self.write(self.main, seven=(72, 3 * 86400), written_at=now)  # the primary, ahead of pace
            self.write(self.owa, seven=(4, 7 * 86400 - 60), written_at=now)
            board.cmd_set(self.root, self.job, ["account=owa", f"reset={int(now) + 7 * 86400}"])
            self.assertIsNone(self.spawn().get("CLAUDE_CONFIG_DIR"))
            self.assertEqual(self.account(), "main")
            board.note_limit("main", int(now) + 3600)
            self.assertEqual(self.spawn()["CLAUDE_CONFIG_DIR"], str(self.owa))
            self.assertEqual(self.account(), "owa")

    def test_fallback_drops_recorded_account_once_its_seven_day_reset_passed(self):
        later = int(time.time()) + 3600
        board.note_limit("main", later)
        board.note_limit("owa", later)
        board.cmd_set(self.root, self.job, ["account=owa", f"reset={later}"])
        self.assertEqual(self.spawn()["CLAUDE_CONFIG_DIR"], str(self.owa))  # window still ahead: the fallback keeps it
        board.cmd_set(self.root, self.job, ["account=owa", f"reset={int(time.time()) - 1}"])
        self.assertIsNone(self.spawn().get("CLAUDE_CONFIG_DIR"))  # reset passed: the first account (main)
        self.assertEqual(self.account(), "main")

    def test_spawn_falls_back_when_every_account_is_full(self):
        later = int(time.time()) + 3600
        board.note_limit("main", later)
        board.note_limit("owa", later)
        self.assertIsNone(self.spawn().get("CLAUDE_CONFIG_DIR"))  # no recorded account: the first
        self.assertEqual(self.account(), "main")
        board.cmd_set(self.root, self.job, ["account=owa"])
        self.assertEqual(self.spawn()["CLAUDE_CONFIG_DIR"], str(self.owa))  # the recorded one
        self.assertEqual(self.account(), "owa")

    def test_account_field_shape(self):
        with self.assertRaises(SystemExit):
            board.cmd_set(self.root, self.job, ["account=OWA main"])


class HeavyHoldTest(unittest.TestCase):
    """board.heavy_hold (job 1227): machine_ok's CPU-load and swap reasons only, for running jobs' heavy steps."""
    LOAD = "CPU load 400% of 8 cores (> 300%)"
    SWAP = "swap used 40.0% of RAM (> 25%)"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        for p in (mock.patch.dict(os.environ, SCRUM_SWAP_LOG=os.path.join(tmp.name, "swap.json"),
                                  SCRUM_FREE_RAM="100", SCRUM_SWAP_PCT="0", SCRUM_CPU_LOAD_PCT="0"),
                  mock.patch.object(board.os, "cpu_count", return_value=8)):
            p.start()
            self.addCleanup(p.stop)

    def test_load_and_swap_reasons_match_machine_ok(self):
        with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="400"):
            self.assertEqual((board.heavy_hold(), board.machine_ok(self.tmp)), (self.LOAD, self.LOAD))
        with mock.patch.dict(os.environ, SCRUM_SWAP_PCT="40", SCRUM_FREE_RAM="30"):
            self.assertEqual((board.heavy_hold(), board.machine_ok(self.tmp)), (self.SWAP, self.SWAP))
            with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="400"):
                self.assertEqual(board.heavy_hold(), self.LOAD, "load is read before swap")

    def test_now_task_heavy_hold_skips_load_only(self):
        with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="600", SCRUM_VM_PRESSURE="1", SCRUM_FREE_DISK_GB="1000",
                             SCRUM_PS=os.devnull, SCRUM_CPU_BUSY_PCT="95"):
            self.assertEqual(board.heavy_hold(), "CPU load 600% of 8 cores (> 300%)")
            self.assertIsNone(board.heavy_hold(cpu=False))
            self.assertIsNone(board.hand_hold(self.tmp, now_task=True))
            self.assertEqual(board.hand_hold(self.tmp), "CPU load 600% of 8 cores (> 300%)")
            with mock.patch.dict(os.environ, SCRUM_VM_PRESSURE="4"):
                self.assertEqual(board.heavy_hold(cpu=False), "memory pressure critical (kernel level 4)")
            with mock.patch.dict(os.environ, SCRUM_SWAP_PCT="40", SCRUM_FREE_RAM="30"):
                self.assertEqual(board.hand_hold(self.tmp, now_task=True), "swap used 40.0% of RAM (> 25%)")

    def test_memory_pressure_reason_matches_machine_ok(self):
        for level, text in (("2", "memory pressure warn (kernel level 2)"), ("3", "memory pressure warn (kernel level 3)"),
                            ("4", "memory pressure critical (kernel level 4)")):
            with mock.patch.dict(os.environ, SCRUM_VM_PRESSURE=level, SCRUM_FREE_RAM="34"):
                self.assertEqual((board.heavy_hold(), board.machine_ok(self.tmp), board.vm_pressure_reason()),
                                 (text, text, text), level)
        with mock.patch.dict(os.environ, SCRUM_VM_PRESSURE="1"):
            self.assertIsNone(board.heavy_hold())
        with mock.patch.object(board, "vm_pressure_level", return_value=None):
            self.assertIsNone(board.heavy_hold(), "an unknown level passes")
        with mock.patch.dict(os.environ, SCRUM_VM_PRESSURE="4", SCRUM_CPU_LOAD_PCT="400"):
            self.assertEqual(board.heavy_hold(), self.LOAD, "load is read before memory pressure")
        with mock.patch.dict(os.environ, SCRUM_VM_PRESSURE="2", SCRUM_SWAP_PCT="40", SCRUM_FREE_RAM="30"):
            self.assertEqual(board.heavy_hold(), "memory pressure warn (kernel level 2)", "memory before swap")

    def test_unknown_and_edge_readings_pass(self):
        no_ram = mock.patch.object(board, "free_ram_pct", side_effect=AssertionError("free RAM read at swap 25"))
        with mock.patch.dict(os.environ, SCRUM_SWAP_PCT="25", SCRUM_FREE_RAM="10"), no_ram:
            self.assertIsNone(board.heavy_hold(), "free RAM is read only when swap is over 25%")
        with mock.patch.dict(os.environ, SCRUM_CPU_LOAD_PCT="300"):
            self.assertIsNone(board.heavy_hold(), "load exactly 300 is not over")
        with mock.patch.object(board, "cpu_load_pct", return_value=None), \
                mock.patch.object(board, "swap_used_pct", return_value=None), no_ram:
            self.assertIsNone(board.heavy_hold(), "unknown readings pass")
        with mock.patch.dict(os.environ, SCRUM_SWAP_PCT="30", SCRUM_FREE_RAM="50"):
            self.assertEqual([board.heavy_hold(), board.heavy_hold()], [None, None], "stale swap with RAM free")
        flag = Path(self.tmp) / "cooldown"
        flag.write_text("")
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            self.assertEqual(board.machine_ok(self.tmp, claim=True), "cooling down")
            self.assertIsNone(board.heavy_hold(), "cool-down never holds")
        with mock.patch.dict(os.environ, SCRUM_FREE_RAM="10"):
            self.assertEqual(board.machine_ok(self.tmp), "free RAM 10% (< 20%)")
            self.assertIsNone(board.heavy_hold(), "low free RAM with swap 0 never holds")


EVENT = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1796238000,
    "rateLimitType": "seven_day", "unifiedWindows": {"seven_day": {"utilization": 0.21, "resetsAt": 1796238000, "status": "allowed"}}}})
STREAM = '{"type":"system"}\n' + EVENT + '\n{"type":"result"}\n'


class UsageFromStreamTest(unittest.TestCase):
    def test_spike_event(self):
        self.assertEqual(board.usage_from_stream(STREAM), {"seven_day": {"used_percentage": 21.0, "resets_at": 1796238000}})

    def test_five_hour_merged_and_later_wins(self):
        ev = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
            "five_hour": {"utilization": 0.5, "resetsAt": 1796000000}, "seven_day": {"utilization": 0.25, "resetsAt": 1796238000}}}})
        self.assertEqual(board.usage_from_stream(EVENT + "\n" + ev), {
            "seven_day": {"used_percentage": 25.0, "resets_at": 1796238000},
            "five_hour": {"used_percentage": 50.0, "resets_at": 1796000000}})

    def test_nothing_usable(self):
        bad = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
            "seven_day": {"utilization": "x", "resetsAt": None}}}})
        for text in ("", "not json\n{", '{"type":"system"}', bad, "[1]", '{"type":"rate_limit_event"}'):
            self.assertEqual(board.usage_from_stream(text), {}, text)


class RefreshUsageTest(AccountEnv):
    def acc(self):
        return board.accounts()[1]

    def path(self):
        return self.owa / "usage.json"

    def fake(self, out="", code=0):
        return mock.Mock(return_value=subprocess.CompletedProcess([], code, out, ""))

    def test_writes_and_merges(self):
        now = int(time.time())
        self.path().write_text(json.dumps({"rate_limits": {"five_hour": {"used_percentage": 7, "resets_at": now + 5000}}, "written_at": 1}))
        run = self.fake(STREAM)
        self.assertTrue(board.refresh_usage(self.acc(), run=run))
        got = json.loads(self.path().read_text())
        self.assertEqual(got["rate_limits"]["seven_day"], {"used_percentage": 21.0, "resets_at": 1796238000})
        self.assertEqual(got["rate_limits"]["five_hour"]["used_percentage"], 7, "a still-open old window is kept")
        self.assertGreaterEqual(got["written_at"], now)
        self.assertEqual(run.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(self.owa))
        self.assertEqual(run.call_args.args[0][:2], ["claude", "-p"])
        self.assertEqual(run.call_args.args[0][-3:], list(board.SLIM_FLAGS), "the probe loads no MCP tools and runs no hooks")
        self.assertEqual(run.call_args.kwargs["timeout"], 90)

    def test_main_account_runs_without_config_dir(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.main)}):
            run = self.fake(STREAM)
            self.assertTrue(board.refresh_usage(board.accounts()[0], run=run))
        self.assertNotIn("CLAUDE_CONFIG_DIR", run.call_args.kwargs["env"])

    def test_nonzero_exit_still_saves_the_stream(self):
        run = self.fake(STREAM, 1)
        self.assertTrue(board.refresh_usage(self.acc(), run=run))
        self.assertEqual(json.loads(self.path().read_text())["rate_limits"]["seven_day"]["used_percentage"], 21.0)

    def test_failures_leave_file_alone(self):
        self.path().write_text("old")
        for run in (mock.Mock(side_effect=OSError("x")), mock.Mock(side_effect=subprocess.TimeoutExpired("claude", 90)),
                    self.fake('{"type":"result"}', 1), self.fake('{"type":"result"}')):
            self.assertFalse(board.refresh_usage(self.acc(), run=run))
            self.assertEqual(self.path().read_text(), "old")


class RefreshUsageNoRealClaudeTest(AccountEnv):
    def test_real_run_refused_under_unittest(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            self.assertFalse(board.refresh_usage(board.accounts()[1]))
        popen.assert_not_called()


class ProbeReplacesTest(AccountEnv):
    """Job 2376: a live probe's lower % on the same resets_at lands (a free reset); the status line never lowers it."""

    def setUp(self):
        super().setUp()
        self.path = self.main / "usage.json"
        self.win = int(time.time()) + 90000

    def seven(self, pct):
        return {"seven_day": {"used_percentage": pct, "resets_at": self.win}}

    def stored(self, pct, **extra):
        self.path.write_text(json.dumps({"rate_limits": self.seven(pct), "written_at": 1, **extra}))

    def test_probe_write_replaces_a_lower_same_window_reading(self):
        self.stored(99)
        board.save_limits(self.path, self.seven(88), probe=True)
        got = json.loads(self.path.read_text())
        self.assertEqual(got["rate_limits"], self.seven(88))
        self.assertAlmostEqual(got["probed_at"], time.time(), delta=60)

    def test_probe_keeps_a_window_it_lacks(self):
        five = {"five_hour": {"used_percentage": 40, "resets_at": self.win}}
        self.path.write_text(json.dumps({"rate_limits": {**five, **self.seven(99)}, "written_at": 1}))
        board.save_limits(self.path, self.seven(88), probe=True)
        self.assertEqual(json.loads(self.path.read_text())["rate_limits"], {**five, **self.seven(88)})

    def test_statusline_write_keeps_the_higher_and_probed_at(self):
        self.stored(99, probed_at=12345)
        with mock.patch.dict(os.environ, {"SCRUM_USAGE": str(self.path)}):
            board.cmd_statusline(json.dumps({"rate_limits": self.seven(88)}))
        got = json.loads(self.path.read_text())
        self.assertEqual((got["rate_limits"], got["probed_at"]), (self.seven(99), 12345))

    def test_refresh_due_when_probe_is_old(self):
        acc = board.accounts()[0]
        now = int(time.time())
        self.path.write_text(json.dumps({"rate_limits": {}, "written_at": now, "probed_at": now - board.USAGE_PROBE_SECS - 1}))
        self.assertTrue(board.usage_refresh_due(acc, now))
        self.path.write_text(json.dumps({"rate_limits": {}, "written_at": now}))
        self.assertTrue(board.usage_refresh_due(acc, now), "no probed_at")
        self.path.write_text(json.dumps({"rate_limits": {}, "written_at": now, "probed_at": now - 60}))
        self.assertFalse(board.usage_refresh_due(acc, now))

    def test_probe_drop_clears_the_free_reset_entry(self):
        now = int(time.time())
        file = Path(self.tmp.name) / "free-resets.json"
        exp = datetime.fromtimestamp(now + 200000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        file.write_text(json.dumps({"main": {"expires_at": exp}}))
        with mock.patch.dict(os.environ, SCRUM_FREE_RESETS=str(file)):
            self.stored(99)
            self.assertIsNotNone(board.free_reset_at("main", now))
            board.save_limits(self.path, self.seven(40), probe=True)
            self.assertIsNone(board.free_reset_at("main", now))
        self.assertEqual(json.loads(file.read_text()), {})


class ReserveHitStaleTest(AccountEnv):
    def test_stale_holds_nothing_fresh_holds(self):
        os.environ["SCRUM_ACCOUNTS"] = json.dumps([["main", str(self.main), None], ["owa", str(self.owa), [80, 90]]])
        owa = board.accounts()[1]
        fresh = usage(seven=(99, 90000), written_at=NOW)
        stale = usage(seven=(99, 90000), written_at=NOW)
        stale["written_at"] = NOW - board.USAGE_STALE_SECS - 1
        gone = dict(stale)
        del gone["written_at"]
        self.assertIn("reserve 7d 99%", board.reserve_hit(owa, fresh, NOW))
        self.assertIsNone(board.reserve_hit(owa, stale, NOW))
        self.assertIsNone(board.reserve_hit(owa, gone, NOW))


class FreeResetTest(AccountEnv):
    """Job 2130: free-resets.json {account: {"expires_at": ISO}} ends that account's week early for ordering and holds."""

    def setUp(self):
        super().setUp()
        self.file = Path(self.tmp.name) / "free-resets.json"
        patch = mock.patch.dict(os.environ, SCRUM_FREE_RESETS=str(self.file))
        patch.start()
        self.addCleanup(patch.stop)

    def entry(self, account, secs, **extra):
        """main's (or owa's) entry expiring `secs` after NOW, written as the ISO text a person types."""
        data = json.loads(self.file.read_text()) if self.file.exists() else {}
        data[account] = {"expires_at": datetime.fromtimestamp(NOW + secs, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **extra}
        self.file.write_text(json.dumps(data))

    def test_effective_reset_no_entry_later_and_earlier(self):
        self.write(self.main, seven=(6, 500000))
        self.assertEqual(board.effective_reset("main", NOW + 500000, NOW), NOW + 500000, "no entry")
        self.entry("main", 900000)
        self.assertEqual(board.effective_reset("main", NOW + 500000, NOW), NOW + 500000, "an entry later than resets_at")
        self.entry("main", 200000)
        self.assertEqual(board.effective_reset("main", NOW + 500000, NOW), NOW + 200000, "an entry earlier than resets_at")
        self.assertEqual(board.effective_reset("owa", NOW + 500000, NOW), NOW + 500000, "owa has no entry")
        self.assertIsNone(board.effective_reset("main", None, NOW), "no resets_at stays none")

    def test_primary_flips_to_main_once_owa_resets(self):
        self.write(self.main, seven=(6, 600000))
        self.write(self.owa, seven=(98, 50000))  # owa resets first: primary
        self.entry("main", 100000)
        self.assertEqual(board.primary_account(NOW), "owa")
        self.write(self.owa, seven=(1, 700000))  # owa's window rolled over: its next reset is after main's entry
        self.assertEqual(board.primary_account(NOW), "main", "main's free reset expiry is the soonest end")
        self.assertEqual(board.pick_account(NOW)[0], "main")
        self.file.unlink()
        self.assertEqual(board.primary_account(NOW), "main", "without the entry main still resets first here")
        self.write(self.owa, seven=(1, 300000))
        self.assertEqual(board.primary_account(NOW), "owa", "without the entry owa resets first")
        self.entry("main", 100000)
        self.assertEqual(board.primary_account(NOW), "main", "with it main is primary")
        self.assertEqual(board.pick_account(NOW)[0], "main", "pick_account orders by the same effective reset")

    def test_free_reset_burns_to_100_before_the_expiry(self):
        self.write(self.main, seven=(99, 500000))
        self.write(self.owa, seven=(1, 900000))
        accs = board.accounts()
        self.assertIn("hard stop: main 99% weekly", board.hard_stop("main", NOW))
        self.entry("main", 900000)  # expires after the week ends: no burn
        self.assertIn("hard stop: main 99% weekly", board.hard_stop("main", NOW))
        self.entry("main", 200000)  # ends the week early, days ahead: burn it first (Trevor 2026-12-07)
        self.assertIsNone(board.hard_stop("main", NOW))
        self.assertIsNone(board.reserve_hit(accs[0], board.read_usage("main"), NOW), "primary at 99% runs on")
        self.write(self.main, seven=(100, 500000))
        self.assertEqual(board.reserve_hit(accs[0], board.read_usage("main"), NOW), "7d used up")

    def test_free_reset_lifts_the_backups_reserve(self):
        self.write(self.main, seven=(10, 100000))  # main resets first: primary
        self.write(self.owa, seven=(95, 500000))  # owa is the backup held at 90
        owa = board.accounts()[1]
        self.assertIn("reserve 7d 95%", board.reserve_hit(owa, board.read_usage("owa"), NOW))
        self.entry("owa", 900000)
        self.assertIn("reserve 7d 95%", board.reserve_hit(owa, board.read_usage("owa"), NOW), "expires after owa's week ends")
        self.entry("owa", 200000)
        self.assertIsNone(board.reserve_hit(owa, board.read_usage("owa"), NOW), "days before owa's free reset expires")
        self.entry("owa", 1800)
        self.assertIsNone(board.reserve_hit(owa, board.read_usage("owa"), NOW), "the last hour before owa's free reset expires")

    def test_entry_clears_on_expiry(self):
        self.write(self.main, seven=(6, 500000))
        self.entry("main", 100)
        self.assertEqual(board.free_reset_at("main", NOW), NOW + 100)
        self.assertEqual(board.free_reset_at("main", NOW + 100), None, "expires_at has passed")
        self.assertEqual(json.loads(self.file.read_text()), {}, "the entry is deleted from the file")

    def test_entry_clears_on_a_50_point_drop_not_a_smaller_one(self):
        self.write(self.main, seven=(80, 500000))
        self.entry("main", 200000)
        self.assertEqual(board.free_reset_at("main", NOW), NOW + 200000)
        self.assertEqual(json.loads(self.file.read_text())["main"]["high_pct"], 80)
        self.write(self.main, seven=(31, 500000))  # 49 points down: still there
        self.assertEqual(board.free_reset_at("main", NOW), NOW + 200000)
        self.write(self.main, seven=(30, 500000))  # 50 points down: Trevor clicked it
        self.assertIsNone(board.free_reset_at("main", NOW))
        self.assertNotIn("main", json.loads(self.file.read_text()))
        self.write(self.main, seven=(90, 500000))
        self.assertEqual(board.effective_reset("main", NOW + 500000, NOW), NOW + 500000, "the order is back to the real reset")

    def test_natural_reset_is_not_a_click(self):
        """The weekly window rolling over after the old one passed drops the % too: the high starts over, the entry stays."""
        self.write(self.main, seven=(80, 100000))
        self.entry("main", 900000)
        self.assertEqual(board.free_reset_at("main", NOW), NOW + 900000)
        later = NOW + 100001  # the old window (NOW + 100000) has passed
        self.write(self.main, seven=(2, 700000), written_at=later)
        self.assertEqual(board.free_reset_at("main", later), NOW + 900000)
        self.assertEqual(json.loads(self.file.read_text())["main"]["high_pct"], 2)
        self.assertEqual(json.loads(self.file.read_text())["main"]["window_at"], later + 700000)

    def test_click_that_moves_the_window_early_clears_the_entry(self):
        """Clicking Reset for free moves resets_at while the old window is still ahead: the 80% high carries over."""
        self.write(self.main, seven=(80, 300000))
        self.entry("main", 200000)
        self.assertEqual(board.free_reset_at("main", NOW), NOW + 200000)
        self.write(self.main, seven=(1, 900000))
        self.assertIsNone(board.free_reset_at("main", NOW + 10))
        self.assertNotIn("main", json.loads(self.file.read_text()))

    def test_early_window_move_with_a_small_drop_keeps_the_entry_and_high(self):
        self.write(self.main, seven=(80, 300000))
        self.entry("main", 200000)
        board.free_reset_at("main", NOW)
        self.write(self.main, seven=(40, 900000))  # 40 points down, old window still ahead
        self.assertEqual(board.free_reset_at("main", NOW + 10), NOW + 200000)
        self.assertEqual(json.loads(self.file.read_text())["main"], {
            "expires_at": json.loads(self.file.read_text())["main"]["expires_at"], "high_pct": 80, "window_at": NOW + 900000})

    def test_bad_entries_and_no_file_read_as_none(self):
        for text in ("{not json", "[]", '{"main": 5}', '{"main": {"expires_at": "soon"}}', '{"main": {"expires_at": 7}}'):
            with self.subTest(text=text):
                self.file.write_text(text)
                self.assertIsNone(board.free_reset_at("main", NOW))
        self.file.unlink()
        self.assertIsNone(board.free_reset_at("main", NOW))


class HardStopStaleTest(AccountEnv):
    def test_stale_holds_nothing_fresh_holds(self):
        now = int(time.time())
        w = {"seven_day": {"used_percentage": 98, "resets_at": now + 86400}}
        (self.main / "usage.json").write_text(json.dumps({"rate_limits": w, "written_at": now}))
        self.assertIn("hard stop: main 98% weekly", board.hard_stop("main", now))
        (self.main / "usage.json").write_text(json.dumps({"rate_limits": w, "written_at": now - board.USAGE_STALE_SECS - 1}))
        self.assertIsNone(board.hard_stop("main", now))
        (self.main / "usage.json").write_text(json.dumps({"rate_limits": w}))
        self.assertIsNone(board.hard_stop("main", now), "a missing written_at is stale")


class BandEffortTest(AccountEnv):
    """Trevor 2026-12-19: a spawn on an account at 90%+ weekly runs at medium effort; below, stale or unknown, nothing changes."""
    def spawn_argv(self, seven, written_at=None):
        now = time.time()
        self.write(self.main, seven=seven, written_at=now if written_at is None else written_at)
        root = Path(self.tmp.name) / "repo" / "scrum"
        (root / "jobs" / "999-band-job").mkdir(parents=True, exist_ok=True)
        (root / "board.json").write_text(json.dumps({"jobs": [{"id": "999-band-job", "stage": "build", "lane": "standard", "band": True}]}))
        with mock.patch.object(board.subprocess, "Popen") as popen, \
                mock.patch.object(board, "session_alive_fn", return_value=lambda job: False), \
                mock.patch.object(board, "pick_account", return_value=("main", None)), \
                mock.patch.object(board, "hard_stop", return_value=None):
            popen.return_value.pid = 4242424
            board.spawn(root, "999-band-job", "resume", "/p", model="sonnet")
        argv = popen.call_args.args[0]
        return json.loads(argv[argv.index("--settings") + 1]), board.find(board.read_board(root), "999-band-job")

    def test_89_percent_has_no_effort_key(self):
        settings, job = self.spawn_argv((89, 5000))
        self.assertNotIn("effortLevel", settings)
        self.assertFalse(job.get("band"))  # a stale band: true is cleared

    def test_90_percent_runs_medium_and_records_band(self):
        settings, job = self.spawn_argv((90, 5000))
        self.assertEqual(settings["effortLevel"], "medium")
        self.assertIs(job["band"], True)

    def test_stale_usage_has_no_effort_key(self):
        settings, _ = self.spawn_argv((95, 5000), written_at=time.time() - board.USAGE_STALE_SECS - 60)
        self.assertNotIn("effortLevel", settings)

    def test_reset_window_has_no_effort_key(self):
        settings, _ = self.spawn_argv((95, -5000))
        self.assertNotIn("effortLevel", settings)


if __name__ == "__main__":
    unittest.main()
