"""Job 3254 repro: one shop dispatch run (shop_tick_bg) sends one job per project pass and so leaves slots empty, and a
shop session that shop.ended reports over keeps its slot until its project's cloud_tick reaches cmd_cloud_sync.
Every shop.py function is a mock (test_serve_shop's fixture): no test reaches ssh."""
import contextlib, io, threading, time, unittest
from unittest import mock

import test_serve_shop as tss


class ShopFillTest(unittest.TestCase):
    # test_serve_shop.ShopTickTest's fixture only, not its tests
    locals().update({n: getattr(tss.ShopTickTest, n)
                     for n in ("setUp", "join_shop_ticks", "week", "project", "queued", "job", "limit", "fast", "since")
                     if hasattr(tss.ShopTickTest, n)})

    def run_shop(self, names):
        shops = [(n, self.projects[n], self.projects[n] / "scrum") for n in names]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(self.serve.shop_tick_bg(shops))
            self.join_shop_ticks()
        return [c.args[1] for c in self.sh.start.call_args_list]

    def test_one_shop_run_fills_free_slots(self):
        self.limit(limit=4, why="raised to 4: 10 min with room")

        def slow_start(*a, **kw):
            time.sleep(0.05)  # a slow fake ssh
            return 4242
        self.sh.start.side_effect = slow_start
        with self.subTest("no quick job: 3 builds, the fourth slot stays reserved"):
            self.project("mm", [self.fast(f"0{n}0-m") for n in range(1, 5)])
            self.project("nn", [self.fast(f"0{n}5-n") for n in range(1, 4)])
            sent = self.run_shop(["mm", "nn"])
            self.assertEqual(len(sent), 3, sent)
            self.assertEqual(len(set(sent)), 3, "each job once")
            self.assertEqual({j[-1] for j in sent}, {"m", "n"}, "both projects served")
        with self.subTest("with a quick job held: 4 sent"):
            self.sh.reset_mock()
            self.sh.start.side_effect = slow_start
            self.project("mm", [self.fast(f"1{n}0-m") for n in range(1, 5)] + [self.fast("190-q", urgent=True)])
            self.project("nn", [self.fast(f"1{n}5-n") for n in range(1, 4)])
            self.project("aa", [])  # no jobs on the worker: the first subtest's sends are on other boards now gone
            sent = self.run_shop(["mm", "nn"])
            self.assertEqual(len(sent), 4, sent)
            self.assertEqual(len(set(sent)), 4)

    def test_ended_shop_session_frees_its_slot(self):
        kid = {"id": "011-x", "stage": "cloud", "shop": "4242", "account": "main", "worker": "shopmac", "lane": "fast"}
        other = dict(kid, id="012-y", shop="4343")
        self.project("aa", [kid])
        self.project("zz", [other])
        self.sh.ended.side_effect = lambda repo, job_id, pid, alias=None: "tail of the ended session\n" if repo == "aa" else None
        gate, entered = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def sync(root, *a, **kw):
            if root.parent.name == "zz":
                entered.set()
                gate.wait(20)
            return {"moved": [], "error": "boom"} if root.parent.name == "aa" else {"moved": []}
        with self.subTest("another project's cmd_cloud_sync is slow"), mock.patch.object(self.board, "cmd_cloud_sync", sync), \
                contextlib.redirect_stderr(io.StringIO()):
            clouds = [(n, self.projects[n] / "scrum", self.board.read_board(self.projects[n] / "scrum")["jobs"]) for n in ("zz", "aa")]
            self.assertTrue(self.serve.cloud_tick_bg(clouds))
            self.assertTrue(entered.wait(10))
            time.sleep(0.3)
            self.assertEqual(self.board.shop_jobs_by_worker()["shopmac"], 1, "only zz's job holds a slot")
            gate.set()
            for t in list(self.serve.CLOUD_TICK_THREADS):
                t.join(20)
        with self.subTest("this project's own sync fails"), mock.patch.object(self.board, "cmd_cloud_sync", sync), \
                contextlib.redirect_stderr(io.StringIO()):
            self.serve.SHOP_PROBE_LAST.clear()
            self.serve.CLOUD_LAST.clear()
            self.project("aa", [kid])
            root = self.projects["aa"] / "scrum"
            self.serve.cloud_tick("aa", root, self.board.read_board(root)["jobs"])
            self.assertEqual(self.board.shop_jobs_by_worker()["shopmac"], 0, "aa's ended session holds no slot")
            self.assertEqual(self.board.shop_quick_by_worker()["shopmac"], 0)


if __name__ == "__main__":
    unittest.main()
