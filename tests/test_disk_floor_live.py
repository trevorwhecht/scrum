"""Job 3255: live/disk_floor.py exits 1 on free disk under 10 GB or a `held:disk` pulse line since LIVE_CHECK_SINCE, 75
while less than 24 h have passed, else 0; it only reads."""
import importlib.util, json, os, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
spec = importlib.util.spec_from_file_location("disk_floor", ROOT / "skills" / "trevskills-scrum" / "live" / "disk_floor.py")
disk_floor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(disk_floor)

NOW = 2_000_000_000
DAY = 24 * 3600


class DiskFloorLiveTest(unittest.TestCase):
    def setUp(self):
        self.pulse = Path(tempfile.mkdtemp()) / "pulse.log"
        patches = [mock.patch.dict(os.environ, SCRUM_PULSE=str(self.pulse)),
                   mock.patch.object(disk_floor.board, "free_disk_gb", return_value=50.0)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: os.environ.pop("LIVE_CHECK_SINCE", None))

    def lines(self, *rows):
        self.pulse.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def run_check(self, since):
        os.environ["LIVE_CHECK_SINCE"] = str(since)
        return disk_floor.main(now=NOW)

    def test_disk_floor_live_check_exit_codes(self):
        old, recent = NOW - 3 * DAY, NOW - 100
        self.lines({"t": recent, "projects": {"p": {"gates": ["held:ram"]}}})
        self.assertEqual(self.run_check(NOW - 2 * DAY), 0, "a day passed, 50 GB free, no disk hold")
        self.assertEqual(self.run_check(NOW - 100), 75, "less than a day since the start")
        self.lines({"t": old, "projects": {"p": {"gates": ["held:disk"]}}}, {"t": recent, "projects": {"p": {"gates": []}}})
        self.assertEqual(self.run_check(NOW - 2 * DAY), 0, "a held:disk line before the window does not count")
        self.lines({"t": recent, "projects": {"p": {"gates": None}, "q": {"gates": ["runs_alone", "held:disk"]}}})
        self.assertEqual(self.run_check(NOW - 2 * DAY), 1, "held:disk in the window")
        self.assertEqual(self.run_check(NOW - 100), 1, "held:disk fails even before the day has passed")
        self.lines()
        with mock.patch.object(disk_floor.board, "free_disk_gb", return_value=9.9):
            self.assertEqual(self.run_check(NOW - 2 * DAY), 1, "free disk under 10 GB")
            self.assertEqual(self.run_check(NOW - 100), 1)
        with mock.patch.object(disk_floor.board, "free_disk_gb", return_value=10.0):
            self.assertEqual(self.run_check(NOW - 2 * DAY), 0, "10 GB is the floor, not under it")
        self.pulse.unlink()
        self.assertEqual(self.run_check(NOW - 2 * DAY), 0, "no pulse.log: nothing held")
        self.assertFalse(self.pulse.exists(), "read-only")


if __name__ == "__main__":
    unittest.main()
