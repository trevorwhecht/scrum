"""A job with a `shop` pid ran on the shop Mac: its card stays highlighted (class shop) with a Shop chip in every column,
and reads "Running on the shop Mac" only while it is in stage cloud. Cloud without `shop` looks as before."""
import json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # sibling import works from the repo root too

from test_dashboard_play_queued import run

JOB = {"key": "p/300-a", "project": "p", "id": "300-a", "title": "Cloud job", "stage": "cloud", "updatedAt": "2026-11-13T10:00:00Z"}


def card(**kw):
    return f"out(card({json.dumps({**JOB, **kw})}));"


class ShopChip(unittest.TestCase):
    def test_shop_card_highlight_chip_and_label(self):
        html, plain, left, none = run(card(shop="4242") + card() + card(shop="4242", stage="check") + card(shop=""))
        self.assertIn('class="card shop"', html)
        self.assertIn('<span class="lanechip">Shop</span>', html)
        self.assertIn("Running on the shop Mac, ", html)
        self.assertIn('<span class="lanechip">shop Mac</span>', html)  # the stage chip
        self.assertNotIn('<span class="lanechip">cloud</span>', html)
        self.assertIn('<span class="lanechip">Shop · mac2</span>', run(card(shop="4242", worker="mac2"))[0])
        for other in (plain, none):
            self.assertNotIn("shop", other.lower())
        self.assertIn("Running in cloud, ", plain)
        self.assertIn('class="card shop"', left, "a shop job past cloud keeps its blue border")
        self.assertIn("Checking, ", left)
        self.assertNotIn("Running on the shop Mac", left)

    def test_finished_shop_job_stays_blue(self):
        done, aborted = run(card(shop="4242", stage="done", worker="mac2") + card(shop="4242", stage="aborted"))
        self.assertIn('class="card shop"', done)
        self.assertIn('<span class="lanechip">Shop · mac2</span>', done)
        self.assertIn('class="card aborted shop"', aborted)
        for html in (done, aborted):
            self.assertNotIn("Running on the shop Mac", html)

    def test_runs_on_chip(self):
        """Job 1155: serve.py's runsOn shows as a Runs on chip right before the Shop chip; none untagged, and none for
        a shop tag whose Shop chip already shows."""
        main, any_, shop, untagged, sent, sent_any = run(
            card(stage="waiting", runsOn="main", fable=True) + card(stage="waiting", runsOn="any")
            + card(stage="waiting", runsOn="shop") + card(stage="waiting")
            + card(runsOn="shop", shop="4242") + card(runsOn="any", shop="4242"))
        self.assertIn('Fable</span><span class="lanechip" title="Runs on">Main</span><span class="id">', main)
        self.assertIn('<span class="lanechip" title="Runs on">Any</span>', any_)
        self.assertIn('<span class="lanechip" title="Runs on">Shop</span>', shop)
        for html in (untagged, sent):
            self.assertNotIn('title="Runs on"', html)
        self.assertEqual(sent.count('<span class="lanechip">Shop</span>'), 1)
        self.assertIn('<span class="lanechip" title="Runs on">Any</span><span class="lanechip">Shop</span>', sent_any)

    def test_shop_wait_line(self):
        """A shopWait job (tagged shop, waiting or a queued start) reads that it waits for a shop Mac slot."""
        child, start, blocked, plain = run(
            card(stage="waiting", runsOn="shop", shopWait=True)
            + card(stage="spec", runsOn="shop", shopWait=True, play_queued="2026-11-13T10:00:00Z",
                   queued_launch={"action": "start"})
            + card(stage="waiting", runsOn="shop", shopWait=True,
                   waitingOn={"ids": ["299-z"], "why": "not merged yet", "titles": ["Dep"]})
            + card(stage="waiting", runsOn="any"))
        for html in (child, start):
            self.assertIn("Waiting for a shop Mac slot", html)
        self.assertIn("Waiting on 299-z Dep (not merged yet)", blocked)
        self.assertNotIn("shop Mac slot", blocked + plain)
        self.assertIn("Queued, ", plain)


def family(*kids):
    """A BigBoy parent's card child rows and modal child buttons, with these children on the board."""
    rows = [{"key": f"p/{i}", "project": "p", "id": str(i), "ticket": f"T{i}", "title": "Kid", **kw}
            for i, kw in enumerate(kids, 1)]
    parent = {**JOB, "stage": "running", "lane": "bigboy", "children": [k["id"] for k in rows] + ["gone"]}
    return run(f"jobs = {json.dumps(rows)}; out(bigboyLines({json.dumps(parent)})); out(childLinks({json.dumps(parent)}));")


class ChildStageWord(unittest.TestCase):
    KIDS = ({"stage": "cloud", "shop": "4242"}, {"stage": "cloud", "runner": "api", "depends_on": ["1"]})

    def test_child_rows_name_shop_mac_and_paid_cloud(self):
        rows, _ = family(*self.KIDS)
        self.assertIn('<span class="meta kid">T1 shop Mac</span>', rows)
        self.assertIn('<span class="meta kid">T2 paid cloud ← T1</span>', rows)

    def test_child_buttons_name_shop_mac_and_paid_cloud(self):
        _, buttons = family(*self.KIDS)
        self.assertIn('data-key="p/1"><button class="btn tall kid" type="submit">T1 <span class="id">1</span> shop Mac<', buttons)
        self.assertIn('data-key="p/2"><button class="btn tall kid" type="submit">T2 <span class="id">2</span> paid cloud<', buttons)

    def test_other_children_keep_their_stage_word(self):
        rows, buttons = family({"stage": "cloud"}, {"stage": "check", "shop": "4242"}, {"stage": "check", "runner": "api"},
                               {"stage": "cloud", "shop": "4242", "runner": "api"})
        for i, word in enumerate(("cloud", "check", "check", "shop Mac"), 1):
            self.assertIn(f'<span class="meta kid">T{i} {word}</span>', rows)
            self.assertIn(f'<span class="id">{i}</span> {word}</button>', buttons)
        self.assertIn('<span class="meta kid">gone —</span>', rows)
        self.assertIn('<span class="id">gone</span> —</p>', buttons)


if __name__ == "__main__":
    unittest.main()
