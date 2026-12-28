"""Job 3406: every needs-human job's card is green, and a queued one keeps its question and answer buttons."""
import json, re, unittest

from test_dashboard_play_queued import run

BASE = {"project": "p", "stage": "needs-human", "reason": "CHANGES after 3 rounds.", "updatedAt": "2026-12-27T10:00:00Z"}
QUEUED_AT = "2026-12-27T10:05:00Z"


def job(job_id, **fields):
    return {**BASE, "key": f"p/{job_id}", "id": job_id, "title": job_id, **fields}


def classes(card):
    return re.match(r'<button class="([^"]*)"', card).group(1).split()


class NeedsHuman(unittest.TestCase):
    def test_needs_human_cards_are_green(self):
        green = [job("501-ask"), job("502-titled", stopTitle="MERGE_CONFLICT"), job("503-answering"), job("504-rework"),
                 job("505-shop", shop=4321), job("506-runner", runner="api"), job("507-queued", play_queued=QUEUED_AT),
                 job("508-stuck", stuck=True, question="Dev database drifted."),
                 job("509-legacy", reason="stalled in plan: x. Fix: click Resume.")]
        prompt = job("510-prompt", stage="build", waiting="permission: Bash", reason=None)
        cards, statuses = run(f"""runs = {{"p/503-answering": {{alive: true, action: "answer"}}, "p/504-rework": {{alive: true, action: "rework"}}}};
            const all = {json.dumps(green + [prompt])}; out(all.map(card)); out(all.map(statusLine));""")
        for j, card in zip(green, cards):
            with self.subTest(job=j["id"]):
                self.assertLessEqual({"card", "human", "approve"}, set(classes(card)))
        self.assertIn("human", classes(cards[-1]))
        self.assertNotIn("approve", classes(cards[-1]))
        self.assertEqual(statuses[7], "Stuck, Claude clears it: Dev database drifted.")
        self.assertIn('<span class="status">Stuck, Claude clears it: Dev database drifted.</span>', cards[7])
        self.assertIn('<span class="badge">MERGE CONFLICT</span>', cards[1])


if __name__ == "__main__":
    unittest.main()
