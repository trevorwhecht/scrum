"""Job 3406: every job at stage needs-human, on every project, sits in the needs-human column, one with a queued
launch, a stuck pass or a legacy "stalled in " reason included."""
import json, re, unittest

from test_dashboard_play_queued import column_of, run

AT = "2026-12-27T10:00:00Z"


def job(project, job_id, **fields):
    return {"key": f"{project}/{job_id}", "project": project, "id": job_id, "title": job_id, "stage": "needs-human",
            "reason": "CHANGES after 3 rounds.", "updatedAt": AT, **fields}


ASKS = [job("p", "401-ask"),
        job("vid-img-editing", "067-queued", play_queued=AT, queued_launch={"action": "rework", "stage": "needs-human"}),
        job("p", "402-approve", play_queued=AT, queued_launch={"action": "approve", "stage": "needs-human"}),
        job("vid-img-editing", "403-stuck", stuck=True),
        job("p", "404-legacy", reason="stalled in plan: x. Fix: click Resume.")]
OTHERS = [(job("p", "405-stalled", stage="build", stalled=True), "stalled"),
          (job("p", "406-held", stage="review", limitResetAt=1800000000), "stalled"),
          (job("p", "407-paused", stage="build", paused=True), "build"),
          (job("p", "408-aborted", stage="aborted"), "done")]


class NeedsHumanColumn(unittest.TestCase):
    def test_every_needs_human_job_sits_in_needs_human_column(self):
        jobs = ASKS + [j for j, _ in OTHERS]
        html, pick = run(f"""jobs = {json.dumps(jobs)}; done.paged = new Set(jobs.map(j => j.key)); render();
            out(els.board.innerHTML); out(els.colPick.value);""")
        self.assertEqual({j["id"]: column_of(html, j["key"]) for j in ASKS},
                         {"401-ask": "needs-human", "067-queued": "needs-human", "402-approve": "needs-human",
                          "403-stuck": "needs-human", "404-legacy": "needs-human"})
        self.assertEqual({j["id"]: column_of(html, j["key"]) for j, _ in OTHERS}, {j["id"]: col for j, col in OTHERS})
        self.assertIn('data-col="needs-human"><h2><span>needs-human</span> <span>· 5</span></h2>', html)
        self.assertNotIn("stuck", re.findall(r'data-col="([^"]+)">', html))
        self.assertEqual(pick, "needs-human")


if __name__ == "__main__":
    unittest.main()
