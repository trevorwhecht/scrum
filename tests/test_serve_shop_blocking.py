"""Job 1794: a blocked shop call (ssh to a worker waiting out its timeout) must not hold watchdog_tick's thread, so the
steps after shop_tick (idle_cleanup, stop_leftovers) still run on time."""
import contextlib, io, threading, time, unittest
from unittest import mock

import test_serve_shop as base

BLOCK_S = 3.0  # how long the fake ssh call blocks
LATE_S = 1.5  # idle_cleanup must be reached well before the block ends


class ShopBlockingTest(base.ShopTickTest):
    pass


for _name in [n for n in dir(base.ShopTickTest) if n.startswith("test_")]:
    setattr(ShopBlockingTest, _name, None)  # reuse only the fixtures: the loader skips non-callables


def _repro(self):
    self.workers("shopmac 1 owa,main\n")
    self.project("mm", self.runall({"id": "043-a"}))
    release = threading.Event()
    self.addCleanup(release.set)
    reached = []
    t0 = time.monotonic()
    self.sh.md_sync.side_effect = lambda *a, **kw: (release.wait(BLOCK_S), True)[1]  # ssh that hangs, then works
    with mock.patch.object(self.serve, "cloud_tick"), mock.patch.object(self.serve, "prune_worktrees"), \
            mock.patch.object(self.serve, "actions_alert", return_value=None), \
            mock.patch.object(self.serve, "write_shop_room"), \
            mock.patch.object(self.serve, "idle_cleanup", side_effect=lambda *a, **kw: reached.append(time.monotonic() - t0)), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        self.serve.watchdog_tick()
        for t in list(self.serve.WINDOW_TICK_THREADS): t.join(30)  # job 2100: window_tick's thread
    release.set()
    self.assertEqual(len(reached), 1, "idle_cleanup ran once")
    self.assertLess(reached[0], LATE_S, f"idle_cleanup waited {reached[0]:.1f}s: shop_tick held the watchdog thread "
                                        f"while its shop call blocked {BLOCK_S}s")


ShopBlockingTest.test_blocked_shop_call_does_not_delay_later_steps = _repro

if __name__ == "__main__":
    unittest.main()
