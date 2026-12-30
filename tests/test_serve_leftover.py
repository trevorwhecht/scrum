"""Job 3517: four ServeTest tests failed in the full parallel run because an earlier test in their shard left state on
the shared ServeTest server: test_automatic_customer_work_still_waits_on_cpu_load's `asked` picks stay on the board
(one with a CPU-held queued launch) and in serve.RUNS (one with a Mock proc) after it ends."""
import unittest

import test_serve

LEAVES_STATE = "test_automatic_customer_work_still_waits_on_cpu_load"
FOUR = ("test_light_start_passes_six_live_sessions", "test_spawn_cpu_exempt_small_fast_job",
        "test_start_failed_other_error_queues_with_its_text", "test_board_json_refusal_only_for_resumable_jobs")


class LeftoverStateTest(unittest.TestCase):
    maxDiff = None

    def test_repro_tests_pass_with_leftover_state(self):
        """The test that leaves the state runs first on a fresh ServeTest server, then the four, in one suite."""
        runs = test_serve.serve.RUNS
        before = set(runs)
        self.addCleanup(lambda: [runs.pop(k, None) for k in set(runs) - before])  # the suite's board goes with its tmp dir
        suite = unittest.TestSuite([test_serve.ServeTest(LEAVES_STATE)] + [test_serve.ServeTest(n) for n in FOUR])
        result = unittest.TestResult()
        suite.run(result)
        bad = [(t.id().rsplit(".", 1)[-1], err.strip().rsplit("\n", 1)[-1]) for t, err in result.failures + result.errors]
        self.assertEqual(bad, [], "these failed after " + LEAVES_STATE)
        self.assertEqual(result.testsRun, 5)


if __name__ == "__main__":
    unittest.main()
