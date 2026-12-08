"""Repro for job 967: cool down overrides Trevor's own Play and Resume clicks.

BigBoy parents: a manual Resume on a running, unpaused parent held with reason `waiting: cooling down` is answered 409
and its next ready child is never claimed (BigBoy 960, child 963)."""
import os, sys, tempfile, unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real home
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))  # never the real pulse.log (job 903)
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))  # never Trevor's real usage.json
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ["SCRUM_PS"] = os.devnull  # no live sessions
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")  # each test turns its own flag on
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_NET_UP"] = "1"  # the network lookup passes unless a test says so; no test resolves api.anthropic.com
os.environ["SCRUM_FREE_DISK_GB"] = "1000"

class CooldownManualReproTest(unittest.TestCase):
    def setUp(self):
        import serve
        self.serve, self.board = serve, serve.board
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo" / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        flag = Path(tmp.name) / "cooldown"
        flag.write_text("")  # cool down is on
        for p in (mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)),
                  mock.patch.object(self.board, "ram_room", return_value=5),
                  mock.patch.object(self.board, "cpu_load_pct", return_value=0.0),
                  mock.patch.object(self.board, "caller_claude_pid", return_value=None),
                  mock.patch.object(self.serve, "run_terminal", side_effect=AssertionError("no Terminal in tests"))):
            p.start()
            self.addCleanup(p.stop)
        self.assertTrue(self.board.cooling_down())

    def job(self, stage, by="hand", **extra):
        job_id = self.board.cmd_new(self.root, f"job in {stage}", started_by=by)
        self.board.cmd_set(self.root, job_id, [f"stage={stage}"])
        if extra:
            with self.board.locked_board(self.root) as b:
                self.board.find(b, job_id).update(extra)
        self.addCleanup(lambda: self.serve.RUNS.pop(f"repo/{job_id}", None))
        return job_id

    def get(self, job_id):
        return self.board.find(self.board.read_board(self.root), job_id)

    # criteria 5 and 6: BigBoy 960 held by cool down; Trevor's Resume claims its next ready child, an automatic one does not
    def test_cooldown_play_on_held_parent_claims_next_child(self):
        b = self.board
        parent = b.cmd_new(self.root, "Big held", started_by="hand")
        (self.root / "jobs" / parent / "plan.md").write_text(
            "PLAN: READY\n# Big\n## Goal\nG.\n## Done when\n1. x\n## Tickets\n"
            "### T1: Probe\nDepends on: none\nParallel: yes — alone\nExposure: no\nHard stops: none\nHuman setup: none\nProbe it.\n"
            "### T2: Setup\nDepends on: none\nParallel: yes — alone\nExposure: no\nHard stops: none\nHuman setup: Log in\nSet up.\n"
            "### T3: Sync\nDepends on: T1\nParallel: yes — alone\nExposure: yes\nHard stops: none\nHuman setup: none\nSync it.\n")
        done, setup, ready = b.cmd_plan_apply(self.root, parent)["children"]
        (self.root / "jobs" / ready / "spec.md").write_text(f"## Likely files\n- `src/{ready}.py`\n")
        with b.locked_board(self.root) as board:
            b.find(board, done).update(stage="done")
            b.find(board, parent).update(stage="running", reason="waiting: cooling down")
            b.find(board, parent).pop("childSpecs", None)  # past BigBoy step 2, as `ready --specs-done` leaves it (job 1275)
        self.assertEqual((self.get(setup)["stage"], self.get(setup)["setup"]), ("waiting", "pending"))
        self.assertEqual((self.get(ready)["stage"], self.get(ready)["depends_on"]), ("waiting", [done]))
        self.assertNotIn("paused", self.get(parent))
        route = lambda body: self.serve.Handler.route(None, "repo", self.root, f"/jobs/{parent}/resume", body)

        with mock.patch.object(self.serve, "spawn") as spawn:
            code, out = route({})  # continue.py's automatic Resume
        self.assertEqual(code, 409, out)
        spawn.assert_not_called()
        self.assertEqual(self.get(ready)["stage"], "waiting", "an automatic Resume claims nothing")

        with mock.patch.object(self.serve, "spawn") as spawn:
            code, out = route({"manual": True, "cooldown_bypass": True})  # the dashboard's Play/Resume click (job 2021: with the bypass)
        self.assertEqual(code, 202, out)
        self.assertEqual(self.get(ready)["stage"], "spec")
        self.assertEqual(self.get(setup)["stage"], "waiting")
        self.assertEqual([(c.args[2:], c.kwargs.get("manual")) for c in spawn.call_args_list],
                         [((ready, "start", f"/trevskills-scrum start {ready}"), True)])


if __name__ == "__main__":
    unittest.main()
