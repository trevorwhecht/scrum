"""Job 2622: a job records the machine it started on (`host`), and a run on another Mac leaves its token totals in
jobs/<id>/cost.json, which board.transcript_tokens adds at home."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import board

ROW = {"ts": 1800000000.0, "model": "claude-sonnet-5-5", "input_tokens": 10, "output_tokens": 20,
       "cache_read_input_tokens": 30, "cache_creation_input_tokens": 40}


class CostJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / "proj"
        self.root = self.repo / "scrum"
        (self.root / "jobs" / "007-a").mkdir(parents=True)
        (base / "tx").mkdir()
        self.reg = base / "projects.json"
        self.reg.write_text(json.dumps([str(self.repo)]))
        env = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(self.reg), "SCRUM_TRANSCRIPTS": str(base / "tx")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SCRUM_SHOP", None)

    def test_host_on_new_job(self):
        with board.locked_board(self.root) as b:
            board.add_job(self.root, b, "t", "008-b")
            job = b["jobs"][-1]
        self.assertRegex(job["host"], board.SHAPES["host"].pattern)

    def test_cost_json_rows_come_home(self):
        (self.root / "jobs" / "007-a" / "cost.json").write_text(json.dumps({"host": "shop", "rows": [ROW]}))
        rows = board.transcript_tokens(0, 2000000000)
        self.assertEqual([(r["job"], r["agent"], r["output_tokens"]) for r in rows], [("007-a", "remote", 20)])
        self.assertEqual(board.transcript_tokens(1800000001, 2000000000), [])
        self.assertGreater(board.cost_by_job(rows)[rows[0]["project"]]["007-a"][1], 0)

    def test_bad_cost_json_is_skipped(self):
        (self.root / "jobs" / "007-a" / "cost.json").write_text("{nope")
        self.assertEqual(board.transcript_tokens(0, 2000000000), [])

    def test_worker_never_reads_its_own_cost_json(self):
        (self.root / "jobs" / "007-a" / "cost.json").write_text(json.dumps({"host": "shop", "rows": [ROW]}))
        with mock.patch.dict(os.environ, {"SCRUM_SHOP": "1"}):
            self.assertEqual(board.transcript_tokens(0, 2000000000), [])


if __name__ == "__main__":
    unittest.main()
