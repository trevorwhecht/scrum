"""Repro for job 3438: a send-back Trevor clicks is queued on the CPU load gate (rework_job spawns without manual)."""
import os, sys, tempfile, unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_NET_UP"] = "1"
os.environ["SCRUM_FREE_DISK_GB"] = "1000"


class CustomerSendBackCpuReproTest(unittest.TestCase):
    def test_customer_send_back_is_not_held_on_cpu_load(self):
        import serve
        board = serve.board
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo" / "scrum"
        (root / "jobs").mkdir(parents=True)
        job_id = board.cmd_new(root, "customer job", started_by="hand")
        with board.locked_board(root) as b:
            board.find(b, job_id).update(stage="needs-human", reason="blocked: pick one. Fix: click an option.",
                                         customer_waiting=True)
        self.addCleanup(lambda: serve.RUNS.pop(f"repo/{job_id}", None))
        with mock.patch.object(board, "ram_room", return_value=5), \
                mock.patch.object(board, "cpu_load_pct", return_value=600.0), \
                mock.patch.object(board, "caller_claude_pid", return_value=None), \
                mock.patch.object(serve, "running", return_value=False), \
                mock.patch.object(board, "spawn", return_value=(mock.Mock(), "runs/x.log")) as launch:
            code, out = serve.Handler.route(None, "repo", root, f"/jobs/{job_id}/rework",
                                            {"feedback": "fix the crop", "manual": True})
        live = board.find(board.read_board(root), job_id)
        self.assertEqual(code, 202, out)
        self.assertNotEqual(out.get("queued"), True, f"queued on CPU load: {out} {live.get('queued_launch')}")
        launch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
