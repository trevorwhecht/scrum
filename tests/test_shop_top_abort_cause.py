"""Job 2135 repro: a shop session that ends on a Claude usage limit before it pushed anything is aborted by
serve.py cloud_tick with SHOP_ENDED (`requeue: shop session ended without a PR`), although the limit is transient and
cloud_tick already reads it (LIMIT_RE, note_limit). The job should go back to this Mac's pool for one retry instead.
Every shop.py function is a mock (test_serve_shop's fixture): no test reaches ssh."""
import json, unittest
from unittest import mock

import test_serve_shop as tss


class ShopTopAbortCauseTest(unittest.TestCase):
    # test_serve_shop.ShopTickTest's fixture only, not its tests
    locals().update({n: getattr(tss.ShopTickTest, n)
                     for n in ("setUp", "join_shop_ticks", "week", "project", "runall", "job", "cloud")})

    def test_shop_top_abort_cause(self):
        kid = {"id": "043-a", "stage": "cloud", "shop": "4242", "account": "owa", "worker": "shopmac"}
        root = self.project("mm", self.runall({"id": "043-a"})[:1] + [dict(kid, parent=tss.PAR)])
        self.sh.ended.side_effect = lambda *a, **kw: "Working on the builder step\nYou've hit your limit · resets 2am\n"
        with mock.patch.object(self.board, "gh_api", return_value=[]):  # no PR; branch_pushed is False: no branch
            self.cloud()
        job = self.job(root, "043-a")
        self.assertNotEqual((job["stage"], job.get("reason")), ("aborted", "requeue: shop session ended without a PR"),
                            "a shop session that ended on a usage limit is aborted as SHOP_ENDED")
        self.assertEqual(job["stage"], "waiting", json.dumps(job))  # back in the pool for one retry
        self.assertNotIn("shop", job, "its shop pid is gone: cloud_tick never probes it again")
        self.assertEqual(job.get("runs_on"), "main", "the retry runs here, never on the shop clone that holds scrum/<id>")
        self.assertEqual((root / "backlog.md").read_text(), "# Backlog\n", "no requeue line")
        self.assertTrue((self.owa / "limit_until").exists(), "the limit still marks its account")


if __name__ == "__main__":
    unittest.main()
