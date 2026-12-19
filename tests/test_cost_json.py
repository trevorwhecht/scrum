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

    def _run(self):
        """A transcript of job 007-a on this Mac: turn 1 reads 1000, turn 2 reads 3000, one Bash and two Read calls."""
        wt = self.repo / ".claude" / "worktrees" / "scrum-007-a"
        wt.mkdir(parents=True)
        tx = Path(self.tmp.name) / "tx" / "p"
        tx.mkdir()
        def turn(i, ts, cache, blocks):
            usage = {"input_tokens": 5, "output_tokens": 7, "cache_read_input_tokens": cache,
                     "cache_creation_input_tokens": 0}
            return json.dumps({"type": "assistant", "timestamp": ts, "cwd": str(wt), "message": {
                "id": f"m{i}", "model": "claude-sonnet-5-5", "usage": usage, "content": blocks}})
        use = lambda i, name, inp: {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}
        lines = [json.dumps({"type": "user", "timestamp": "2020-01-15T08:00:00+00:00", "cwd": str(wt),
                             "message": {"content": "start job 007-a"}}),
                 turn(1, "2020-01-15T08:00:01+00:00", 1000, [use(1, "Bash", {"command": "ls"}), use(2, "Read", {"file_path": "/a.py"})]),
                 turn(2, "2020-01-15T08:00:02+00:00", 3000, [use(3, "Read", {"file_path": "/b.png"})])]
        (tx / "s.jsonl").write_text("\n".join(lines) + "\n")
        with mock.patch.dict(os.environ, {"SCRUM_SHOP": "1"}):
            board.write_cost_json(self.root, "007-a")
        return json.loads((self.root / "jobs" / "007-a" / "cost.json").read_text())

    def test_cost_json_has_tools_and_peak(self):
        data = self._run()
        self.assertEqual(data["tools"], {"Bash": 1, "Read": 2})
        self.assertEqual(data["image_reads"], 1)
        self.assertEqual(data["peak_context"], 3005)  # one turn, not 1005 + 3005

    def test_remote_detail_shows_tools_and_one_turn_peak(self):
        self._run()
        (Path(self.tmp.name) / "tx" / "p" / "s.jsonl").unlink()  # home has no transcript, only the cost.json
        os.environ.pop("SCRUM_SHOP", None)
        rows = board.transcript_tokens(0, 4000000000)
        self.assertEqual({r["agent"] for r in rows}, {"remote"})
        out = board._costliest_detail(rows)
        self.assertIn("  - tools: Read 2, Bash 1", out)
        self.assertIn("  - image reads: 1", out)
        self.assertIn("  - peak context: 3,005 tokens", out)

    def test_old_cost_json_keeps_none_and_summed_peak(self):
        (self.root / "jobs" / "007-a" / "cost.json").write_text(json.dumps({"host": "shop", "rows": [ROW]}))
        out = board._costliest_detail(board.transcript_tokens(0, 2000000000))
        self.assertIn("  - tools: none", out)
        self.assertIn("  - peak context: 40 tokens", out)


if __name__ == "__main__":
    unittest.main()
