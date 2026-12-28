"""Repro for job 3365: the photo reader time-limit test must survive a stand-in worker that is slow to start.

It runs test_mcp_bridge's own time-limit test with the stand-in worker delayed past that test's short limit."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_mcp_bridge  # noqa: E402

NAME = "test_photo_reader_over_its_time_is_stopped_with_its_children"
SLOW_START_S = 13  # longer than that test's limit, shorter than the worker's own 60 s / 120 s sleeps


class PhotoReaderSlowStartTest(unittest.TestCase):
    def test_photo_reader_time_limit_survives_a_slow_worker_start(self):
        base = test_mcp_bridge.BridgeTest

        # built here, not at module level, so discovery does not collect BridgeTest's other tests under this module
        class Slow(base):
            def fake_photo_reader(self, body):
                return super().fake_photo_reader(f"time.sleep({SLOW_START_S})\n{body}")

        Slow.setUpClass()
        try:
            result = unittest.TestResult()
            Slow(NAME).run(result)
        finally:
            Slow.tearDownClass()
        problems = [text for _, text in result.failures + result.errors]
        self.assertEqual(problems, [], "the time-limit test failed with a slow worker start:\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
