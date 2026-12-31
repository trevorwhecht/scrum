"""Job 3542 repro: a shop thread an earlier test started (watchdog_tick's shop_tick_bg) that is still running when
ShopTickTest.setUp starts its shop mocks calls them before setUp's join ends, so its clone lands in the mock_calls that
test_base_branch_project_dispatches_and_clones_its_base_branch reads (under load in the full run)."""
import sys, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_serve_shop  # noqa: E402  (sets the hermetic SCRUM_* env before serve is imported)

NAME = "test_base_branch_project_dispatches_and_clones_its_base_branch"


class LeftoverShopThreadTest(unittest.TestCase):
    def test_a_leftover_shop_thread_never_reaches_the_base_branch_clone_lists(self):
        import serve
        seen = []

        def leftover():  # an earlier test's shop pass, still running: it reaches clone once the next test's mocks are in
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if isinstance(serve.shop.clone, mock.Mock):
                    seen.append(True)
                    serve.shop.clone("old", "https://github.com/trevorwhecht/old.git", alias="shopmac")
                    return
                time.sleep(0.01)

        t = threading.Thread(target=leftover, name="shop-tick", daemon=True)
        serve.SHOP_TICK_THREADS.append(t)
        self.addCleanup(lambda: t in serve.SHOP_TICK_THREADS and serve.SHOP_TICK_THREADS.remove(t))
        t.start()
        result = unittest.TestResult()
        test_serve_shop.ShopTickTest(NAME).run(result)
        t.join(15)
        self.assertFalse(t.is_alive(), "the leftover shop thread ended")
        problems = "\n".join(text for _, text in result.failures + result.errors)
        self.assertEqual(problems, "", f"{NAME} with a leftover shop thread (it saw the mocks: {bool(seen)})")
        self.assertEqual(result.testsRun, 1)


if __name__ == "__main__":
    unittest.main()
