import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"  # no test run makes a sound
import board  # noqa: E402

FAKE = """import os, sys, time
from pathlib import Path
time.sleep(1)
print("swept", *sys.argv[1:])
print("sid", os.getsid(0))
Path(__file__).with_name("ran").write_text("x")
sys.exit(1)
"""


class FreeDiskTriggerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.root = self.repo / "scrum"
        self.root.mkdir()
        video = self.repo / "motion" / "video"
        video.mkdir(parents=True)
        (video / "free_disk.py").write_text(FAKE)
        self.ran = video / "ran"
        guard = mock.patch.object(board, "merge_refusal", return_value=None)
        guard.start()
        self.addCleanup(guard.stop)

    def finish(self, lane):
        (self.root / "board.json").write_text(json.dumps({"jobs": [{"id": "001-a", "stage": "build", "lane": lane}]}))
        start = time.monotonic()
        board.cmd_set(self.root, "001-a", ["stage=done"])
        return time.monotonic() - start

    def test_done_edit_job_sweeps_detached_and_logs(self):
        self.assertLess(self.finish("edit"), 1)  # the script sleeps 1 s: the done write did not wait for it
        log = self.root / "jobs" / "001-a" / "free-disk.log"
        deadline = time.monotonic() + 30
        while not (self.ran.exists() and "swept sweep" in log.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIn("swept sweep", log.read_text())
        self.assertNotIn(f"sid {os.getsid(0)}\n", log.read_text())  # its own session: it outlives the caller's
        self.assertEqual(json.loads((self.root / "board.json").read_text())["jobs"][0]["stage"], "done")

    def test_other_lane_and_missing_script_do_not_sweep(self):
        with mock.patch.object(board.subprocess, "Popen") as popen:
            self.finish("simple")
            (self.repo / "motion" / "video" / "free_disk.py").unlink()
            self.finish("edit")
        popen.assert_not_called()

    def test_only_the_change_to_done_sweeps(self):
        with mock.patch.object(board.subprocess, "Popen") as popen:
            (self.root / "board.json").write_text(json.dumps({"jobs": [{"id": "001-a", "stage": "build",
                                                                        "lane": "edit"}]}))
            board.cmd_set(self.root, "001-a", ["stage=review"])
            self.assertEqual(popen.call_count, 0)
            board.cmd_set(self.root, "001-a", ["stage=done"])
            board.cmd_set(self.root, "001-a", ["stage=done"])
            self.assertEqual(popen.call_count, 1)

    def test_start_failure_does_not_fail_the_done_write(self):
        with mock.patch.object(board.subprocess, "Popen", side_effect=OSError("no python3")):
            self.finish("edit")
        self.assertEqual(json.loads((self.root / "board.json").read_text())["jobs"][0]["stage"], "done")


if __name__ == "__main__":
    unittest.main()
