"""Job 1794: a blocked shop call (ssh to a worker waiting out its timeout) must not hold watchdog_tick's thread, so the
steps after shop_tick (idle_cleanup, stop_leftovers) still run on time."""
import contextlib, io, threading, unittest
from unittest import mock

import test_serve_shop as base

WAIT_S = 30  # the deadline for each wait; the fake ssh call gives up after this too, so a held watchdog ends the test


class ShopBlockingTest(base.ShopTickTest):
    pass


for _name in [n for n in dir(base.ShopTickTest) if n.startswith("test_")]:
    setattr(ShopBlockingTest, _name, None)  # reuse only the fixtures: the loader skips non-callables


def _repro(self):
    self.workers("shopmac 1 owa,main\n")
    self.project("mm", self.runall({"id": "043-a"}))
    release, entered, returned, reached = (threading.Event() for _ in range(4))
    self.addCleanup(release.set)
    blocked = []  # per idle_cleanup call: was the shop call entered and still blocked then

    def md_sync(*a, **kw):  # ssh that hangs until the test releases it, then works
        entered.set()
        release.wait(WAIT_S)
        returned.set()
        return True

    def idle_cleanup(*a, **kw):
        blocked.append(entered.wait(WAIT_S) and not returned.is_set())
        reached.set()
    self.sh.md_sync.side_effect = md_sync
    with mock.patch.object(self.serve, "cloud_tick"), mock.patch.object(self.serve, "prune_worktrees"), \
            mock.patch.object(self.serve, "actions_alert", return_value=None), \
            mock.patch.object(self.serve, "write_shop_room"), \
            mock.patch.object(self.serve, "idle_cleanup", side_effect=idle_cleanup), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            self.serve.watchdog_tick()
            self.assertTrue(reached.wait(WAIT_S), "idle_cleanup never ran")
        finally:
            release.set()
            for t in [*self.serve.SHOP_TICK_THREADS, *self.serve.WINDOW_TICK_THREADS]:  # job 2100: window_tick's thread
                t.join(WAIT_S)
    self.assertEqual(blocked, [True], "shop_tick held the watchdog thread: the shop call was over before idle_cleanup")


ShopBlockingTest.test_blocked_shop_call_does_not_delay_later_steps = _repro

if __name__ == "__main__":
    unittest.main()
