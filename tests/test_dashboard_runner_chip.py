"""Job 1917: a job the Managed Agents runner took (`runner: "api"`) shows a Cloud runner chip on its card in every
column, where a shop job shows its Shop chip, and reads "Running on the paid cloud runner" while in stage cloud. It gets
the shop card's blue border in every column (Trevor 2026-12-05). A cloud job without a runner and a shop job render as before."""
import json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # sibling import works from the repo root too

from test_dashboard_play_queued import run

JOB = {"key": "p/300-a", "project": "p", "id": "300-a", "title": "Cloud job", "stage": "cloud",
       "updatedAt": "2026-11-13T10:00:00Z", "cloud": "https://platform.claude.com/sessions/sesn_1"}
CHIP = '<span class="lanechip">Cloud runner</span>'


def card(**kw):
    return f"out(card({json.dumps({**JOB, **kw})}));"


class RunnerChip(unittest.TestCase):
    def test_api_job_shows_cloud_runner_chip(self):
        cloud, *later = run(card(runner="api", lane="standard") + "".join(
            card(runner="api", stage=s) for s in ("spec", "check", "needs-human", "done", "aborted")))
        self.assertIn(CHIP, cloud)
        self.assertIn("Running on the paid cloud runner, started ", cloud)
        self.assertNotIn("Running in cloud", cloud)
        self.assertIn('<span class="lanechip">paid cloud</span><span class="lanechip">Cloud runner</span>', cloud)
        self.assertNotIn('<span class="lanechip">cloud</span>', cloud)
        for html in (cloud, *later):
            self.assertIn(CHIP, html)
            self.assertRegex(html, r'class="card[^"]* shop[ "]')
            self.assertNotIn("Shop", html)
        for html in later:
            self.assertNotIn("cloud runner,", html)

    def test_cloud_and_shop_cards_unchanged(self):
        plain, shop, worker = run(card() + card(shop="4242") + card(shop="4242", worker="mac2", runner="api"))
        self.assertIn("Running in cloud, ", plain)
        self.assertNotRegex(plain, r'class="card[^"]* shop[ "]')  # a plain cloud card has no blue border
        self.assertIn('<span class="lanechip">cloud</span><span class="id">', plain)  # its stage chip, then the id
        self.assertIn('class="card shop"', shop)
        self.assertIn('<span class="lanechip">Shop</span>', shop)
        self.assertIn("Running on the shop Mac, ", shop)
        self.assertIn('<span class="lanechip">Shop · mac2</span>', worker)  # a shop pid wins over a runner
        for html in (plain, shop, worker):
            self.assertNotIn("Cloud runner", html)
            self.assertNotIn("cloud runner", html)


if __name__ == "__main__":
    unittest.main()
