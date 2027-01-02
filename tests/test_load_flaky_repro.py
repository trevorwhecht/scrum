"""Job 3573: one repro per acceptance criterion for the load-flaky ServeTest and RenderChromeTest tests. Each one runs
the real test inside its own unittest suite with the fault a loaded machine brings (a slow second click, the machine's
own swap history, a test that leaves queued launches behind, a good page load answered past LOAD_CAP) and expects it
to pass. Modules are imported by name only: a class bound at module level would be collected and run again here."""
import contextlib, glob, io, json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills" / "trevskills-scrum"))
sys.path.insert(0, str(HERE))
import render  # noqa: E402

if render.find_chrome() is None and "SCRUM_CHROME" not in os.environ:
    # a cloud container's Playwright build sits in chrome-linux64, which render.find_chrome does not look in
    found = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux64/chrome"))
    if found:
        os.environ["SCRUM_CHROME"] = found[0]
import test_serve  # noqa: E402
import test_render  # noqa: E402

QUEUE_FIELDS = ("play_queued", "play_queued_manual", "queued_launch", "ram_hold", "machine_hold")


def run_inner(*tests):
    """The unittest result of running these test cases (class fixtures included) in a suite of their own."""
    result = unittest.TestResult()
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        unittest.TestSuite(tests).run(result)
    return result


def problems(result):
    """Each failure or error of an inner run as '<test id>: <last traceback line>'."""
    return [f"{t.id()}: {tb.strip().splitlines()[-1]}" for t, tb in result.failures + result.errors]


class LoadFlakyReproTest(unittest.TestCase):
    def test_resume_endpoint_survives_a_slow_second_click(self):
        """Criterion 1: a loaded machine takes longer than the fake claude's 1.5 s run between the first resume (202)
        and the second; the run must still be alive for the second to get 409."""
        real_req = test_serve.ServeTest.req

        def slow_req(case, method, path, body=None, headers=None):
            out = real_req(case, method, path, body, headers)
            if method == "POST" and path.endswith("/resume") and out[0] == 202:
                job_id = path.rstrip("/").split("/")[-2]
                deadline = time.monotonic() + 10  # the injected delay: up to 10 s, or until the run has ended
                while case.serve.running("repo", job_id) and time.monotonic() < deadline:
                    time.sleep(0.05)
            return out
        with mock.patch.object(test_serve.ServeTest, "req", slow_req):
            result = run_inner(test_serve.ServeTest("test_resume_endpoint_only_for_stalled_jobs"))
        self.assertEqual(problems(result), [])
        self.assertEqual(result.testsRun, 1)

    def test_customer_click_swap_hold_ignores_machine_swap_history(self):
        """Criterion 2: every subtest holds whatever the machine's swap log and idle-hold record say, and the test
        neither reads nor writes them (SCRUM_SWAP_LOG and SCRUM_IDLE_HOLD stand in for the machine's files)."""
        now = time.time()
        cases = {
            "no swap log": ([], None),
            "swap log already at 90 or more": ([[now - 120, 95], [now - 60, 92]], None),
            "swap hold recorded over 30 min ago": ([[now - 60, 1]], {"since": now - 3600}),
        }
        for name, (readings, hold) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                swap_log, idle_hold = Path(d) / "machine-swap-log.json", Path(d) / "machine-idle-hold.json"
                if readings:
                    swap_log.write_text(json.dumps(readings))
                if hold:
                    idle_hold.write_text(json.dumps(hold))
                before = {p: p.read_bytes() if p.exists() else None for p in (swap_log, idle_hold)}
                with mock.patch.dict(os.environ, SCRUM_SWAP_LOG=str(swap_log), SCRUM_IDLE_HOLD=str(idle_hold)):
                    result = run_inner(test_serve.ServeTest("test_customer_click_past_cpu_still_waits_on_other_gates"))
                after = {p: p.read_bytes() if p.exists() else None for p in (swap_log, idle_hold)}
                self.assertEqual(problems(result), [])
                self.assertEqual(after, before, "the test touched the machine's swap log or idle-hold file")

    def test_servetest_leaves_no_queued_launch_or_run(self):
        """Criterion 3: after a ServeTest test ends, passed or failed, no class-board job keeps a queued launch field
        and serve.RUNS keeps no entry the test added; stages stay as the test left them."""
        serve = test_serve.serve
        seen = []

        class Leaver(test_serve.ServeTest):
            def leave(self):
                b = self.serve.board
                job_id = b.cmd_new(self.root, f"Leaves a queued launch ({self._testMethodName})")
                with b.locked_board(self.root) as data:
                    b.find(data, job_id).update(
                        stage="needs-human", reason="approve: ready to merge", play_queued="2020-01-01T00:00:00+00:00",
                        play_queued_manual=True, queued_launch={"action": "approve", "prompt": "p", "stage": "needs-human"},
                        ram_hold="3 sessions running, RAM unknown", machine_hold="free RAM 5% (< 10%)")
                self.serve.RUNS[f"repo/{job_id}"] = {"action": "approve", "started": time.time(),
                                                     "proc": mock.Mock(**{"poll.return_value": 0}), "log": "runs/x.log"}

            def test_passes(self):
                self.leave()

            def test_fails(self):
                self.leave()
                self.fail("inner test fails on purpose")

            def run(self, result=None):
                runs_before = set(serve.RUNS)
                out = super().run(result)
                jobs = json.loads((self.root / "board.json").read_text())["jobs"]
                seen.append((self._testMethodName,
                             [(j["title"], j["stage"], sorted(k for k in QUEUE_FIELDS if k in j)) for j in jobs],
                             sorted(set(serve.RUNS) - runs_before)))
                return out
        serve.RUNS["other/keep"] = {"action": "start", "started": time.time(), "proc": mock.Mock(), "log": "runs/k.log"}
        self.addCleanup(serve.RUNS.pop, "other/keep", None)
        result = run_inner(Leaver("test_passes"), Leaver("test_fails"))
        self.assertEqual([t.id().rsplit(".", 1)[-1] for t, _ in result.failures], ["test_fails"])
        self.assertEqual(result.errors, [])
        self.assertEqual(seen, [
            ("test_passes", [("Leaves a queued launch (test_passes)", "needs-human", [])], []),
            ("test_fails", [("Leaves a queued launch (test_passes)", "needs-human", []),
                            ("Leaves a queued launch (test_fails)", "needs-human", [])], []),
        ])
        self.assertIn("other/keep", serve.RUNS, "a run the test did not add is left alone")

    def test_retry_survives_a_slow_good_load(self):
        """Criterion 4: the one load meant to succeed (the third GET of /ok-third) finishes 5 s late, past the
        HUNG_CAP of the loads meant to hang: its headers and the first bytes come at once (so Page.navigate returns and
        the cap starts), the rest of the page 5 s later. It must still be waited for and shot."""
        real_get = test_render.Page.do_GET
        delay = 5
        self.assertGreater(delay, test_render.RenderChromeTest.HUNG_CAP)
        self.assertLessEqual(delay, 5, "a longer delay only makes this test slower")

        class LateBody:
            """The handler's wfile: the first write (the headers) goes out at once; the body's second half later."""
            def __init__(self, raw):
                self.raw, self.writes = raw, 0

            def write(self, data):
                self.writes += 1
                if self.writes == 1:
                    return self.raw.write(data)
                half = len(data) // 2
                self.raw.write(data[:half])
                self.raw.flush()
                time.sleep(delay)  # the injected fault: the good load's page ends late
                return self.raw.write(data[half:])

            def __getattr__(self, name):
                return getattr(self.raw, name)

        def late_get(handler):
            if handler.path == "/ok-third" and handler.server.gets.count("/ok-third") == 2:
                handler.wfile = LateBody(handler.wfile)
            real_get(handler)
        with mock.patch.object(test_render.Page, "do_GET", late_get):
            result = run_inner(test_render.RenderChromeTest("test_retry_with_more_shots_replaces_the_first_result"))
        if result.skipped:
            self.skipTest(f"RenderChromeTest skipped: {result.skipped[0][1]}")
        self.assertEqual(problems(result), [])
        self.assertEqual(result.testsRun, 1)


if __name__ == "__main__":
    unittest.main()
