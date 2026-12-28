"""Job 3168: an urgency Now add is sorted by task_size.sort_ask into direct (a registry command, no job), quick (a task
lane job) or build. Registry commands are local python one-liners; spawn is mocked, so no session starts."""
import json, os, shlex, shutil, sys, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

import test_serve  # module import only, for its env pins

serve, board = test_serve.serve, test_serve.serve.board
import task_size  # noqa: E402

OK_CODE = "import sys; open(sys.argv[1], 'a').write('x'); print('black label sent')"
FAIL_CODE = "import sys; open(sys.argv[1], 'a').write('x'); print('lamp not found'); sys.exit(1)"
SLOW_CODE = "import sys, time; open(sys.argv[1], 'a').write('x'); print('waking', flush=True); time.sleep(60)"


class NowAddSizeTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = self.base / "repo" / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "backlog.md").write_text("# Backlog\n")
        self.marker = self.base / "ran"
        entry = lambda name, pattern, code, timeout: {"name": name, "patterns": [pattern], "timeout": timeout,
                                                      "command": ["{python}", "-c", code, str(self.marker)]}
        reg = self.base / "direct.json"
        reg.write_text(json.dumps([
            entry("label", "(?:print ink label black|read my gmail)(?: \\{for-later\\})?", OK_CODE, 15),
            entry("lamp", "flash the lamp", FAIL_CODE, 15),
            entry("wake", "wake the printer", SLOW_CODE, 2)]))
        env = mock.patch.dict(os.environ, SCRUM_DIRECT_TASKS=str(reg), SCRUM_SIZE_JEV=os.devnull,
                              SCRUM_REGISTRY=str(self.base / "projects.json"))
        env.start()
        self.addCleanup(env.stop)
        board.cmd_register(self.base / "repo")
        for name in ("spawn", "shop_tick_bg", "estimate"):
            patch = mock.patch.object(serve, name, return_value="runs/x.log")
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        server = serve.make_server(0)
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def add(self, text, urgency="now", **extra):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/p/repo/backlog", method="POST",
                                   headers={"Content-Type": "application/json"},
                                   data=json.dumps({"op": "add", "text": text, "urgency": urgency, **extra}).encode())
        try:
            with urllib.request.urlopen(r, timeout=60) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"null")

    def runs(self):
        return len(self.marker.read_text()) if self.marker.exists() else 0

    def jobs(self):
        return sorted(p.name for p in (self.root / "jobs").iterdir())

    def feature(self, job_id):
        return (self.root / "jobs" / job_id / "feature.md").read_text()

    def records(self):
        log = self.root / "direct-runs.jsonl"
        return [(r["entry"], r["ok"]) for r in map(json.loads, log.read_text().splitlines())] if log.exists() else []

    def assert_nothing_started(self):
        self.assertEqual(self.jobs(), [])
        self.spawn.assert_not_called()
        self.assertEqual((self.root / "backlog.md").read_text(), "# Backlog\n")

    def test_refused_add_never_sorts(self):
        flag = self.base / "cooldown"
        flag.write_text("")
        self.assertEqual(self.add("Lane: task. read my gmail")[0], 400)  # chat only
        with mock.patch.dict(os.environ, SCRUM_COOLDOWN=str(flag)):
            self.assertEqual(self.add("flash the lamp")[0], 409)
        self.assertEqual(self.add("print ink label black" + " " * 3000 + "x" * 2100)[0], 400)
        self.assertEqual(self.add("   ")[0], 400)
        self.assertEqual(self.add("flash the lamp", approved_by_trevor={"draft_id": "nope"})[0], 400)
        self.assertEqual(self.runs(), 0)
        self.assert_nothing_started()
        for urgency in ("next", "later"):
            self.add("flash the lamp", urgency=urgency)
        self.assertEqual(self.runs(), 0)

    def test_direct_ask_runs_command_no_job(self):
        code, out = self.add("print ink label black")
        self.assertEqual(code, 200, out)
        self.assertEqual({k: out[k] for k in ("direct", "ok", "output", "say")},
                         {"direct": "label", "ok": True, "output": "black label sent\n", "say": "black label sent"})
        self.assertEqual(set(out), {"direct", "ok", "output", "seconds", "say"})
        self.assertLess(out["seconds"], 15)
        self.assertEqual(self.runs(), 1)
        self.assertEqual(self.records(), [("label", True)])
        self.assert_nothing_started()

    def test_phone_tagged_ask_runs_direct(self):
        for text in ("print ink label black (via phone chat)",
                     "print ink label black [FROM PHONE: no access to home rules/MD files] (via phone chat)"):
            code, out = self.add(text)
            self.assertEqual((code, out.get("direct")), (200, "label"), out)
        self.assertEqual(self.runs(), 2)
        self.assert_nothing_started()

    def test_never_direct_cases(self):
        approval = {"draft_id": "0123456789abcdef", "person": "Person A", "channel": "text", "message": "Hi."}
        with mock.patch.object(board, "approval_record", return_value={**approval, "approved_by": "trevor", "at": "x"}):
            code, out = self.add("print ink label black", approved_by_trevor=approval)
        self.assertEqual(code, 202, out)
        self.assertIn("Lane: task\nSize: quick\n", self.feature(out["id"]))
        for text in ("print ink label black\nand the white one", "print ink label black {for-later}"):
            code, out = self.add(text)
            self.assertEqual(code, 202, out)
        says_quick = shlex.join([sys.executable, "-c", "print('quick')"])
        with mock.patch.dict(os.environ, SCRUM_SIZE_JEV=says_quick):
            code, out = self.add("Kind: ops. print ink label black")
        self.assertEqual(code, 202, out)
        self.assertIn("\nSize: build\n", self.feature(out["id"]))
        self.assertNotIn("Lane: task", self.feature(out["id"]))
        self.assertEqual(self.runs(), 0)

    def test_sorter_error_is_build(self):
        with mock.patch.object(task_size, "sort_ask", side_effect=RuntimeError("boom")):
            code, out = self.add("print ink label black")
        self.assertEqual(code, 202, out)
        self.assertEqual(self.feature(out["id"]), "print ink label black\nSize: build\n")
        self.assertEqual(self.runs(), 0)

    def test_direct_failure_falls_back_to_quick_job(self):
        code, out = self.add("flash the lamp")
        self.assertEqual(code, 202, out)
        self.assertEqual(out["direct_failed"], "lamp not found\n")
        self.assertEqual(out["feature"], "flash the lamp")
        self.assertEqual(self.jobs(), [out["id"]])
        self.assertEqual(self.feature(out["id"]), "flash the lamp\nLane: task\nSize: quick\n")
        self.assertEqual(self.spawn.call_count, 1)
        self.assertEqual(self.runs(), 1)
        self.assertEqual(self.records(), [("lamp", False)])

    def test_direct_timeout_runs_once_no_job(self):
        code, out = self.add("wake the printer")
        self.assertEqual((code, out["direct"], out["ok"]), (200, "wake", False), out)
        self.assertTrue(out["output"].startswith("timed out after 2 s"), out)
        self.assertIn("timed out and may already have gone through", out["say"])
        self.assertTrue(out["say"].endswith(out["output"].strip()), out)
        self.assertEqual(self.runs(), 1)
        self.assertEqual(self.records(), [("wake", False)])
        self.assert_nothing_started()

    def test_direct_ask_logs_ask_and_result(self):
        """Job 3239: a direct run logs one ASK and one RESULT; a failed one that becomes a job is logged under it only."""
        def lines():
            path = self.root / "little-guy.log"
            return [l.partition(" ")[2] for l in path.read_text().splitlines()] if path.exists() else []
        self.add("print ink label black (via phone chat)")
        self.assertEqual(lines(), ["ASK direct print ink label black", "RESULT direct done: black label sent"])
        self.add("wake the printer")
        self.assertEqual(lines()[2], "ASK direct wake the printer")
        self.assertEqual(lines()[3], "RESULT direct failed: timed out after 2 s and may already have gone through waking")
        code, out = self.add("flash the lamp")
        self.assertEqual(lines()[4:], [f"ASK {out['id']} flash the lamp"])
        with mock.patch.object(board, "check_item_length", side_effect=SystemExit("too long")):
            self.assertEqual(self.add("print ink label black")[0], 400)
        self.assertEqual(len(lines()), 5)

    def test_record_error_keeps_reply(self):
        with mock.patch.object(task_size, "record_direct", side_effect=OSError("disk full")):
            code, out = self.add("print ink label black")
            self.assertEqual((code, out.get("ok")), (200, True), out)
            code, out = self.add("flash the lamp")
        self.assertEqual((code, out.get("direct_failed")), (202, "lamp not found\n"), out)

    def test_quick_ask_gets_task_lane_and_size(self):
        code, out = self.add("check the printer queue")
        self.assertEqual(code, 202, out)
        self.assertEqual(out["feature"], "check the printer queue")
        self.assertEqual(self.feature(out["id"]), "check the printer queue\nLane: task\nSize: quick\n")
        self.assertEqual(self.spawn.call_args.args[2:4], (out["id"], "start"))
        self.assertIs(self.spawn.call_args.kwargs["manual"], True)

    def test_build_ask_keeps_todays_path(self):
        code, out = self.add("add a column to the orders database")
        self.assertEqual(code, 202, out)
        self.assertEqual(self.feature(out["id"]), "add a column to the orders database\nSize: build\n")
        self.assertIs(self.spawn.call_args.kwargs["manual"], True)

    def test_own_lane_header_kept(self):
        for text, expected in (
                ("Lane: task. print ink label black", "Lane: task. print ink label black\nLane: task\nSize: quick\n"),
                ("Lane: fast. tidy the footer", "Lane: fast. tidy the footer\nLane: fast\nSize: build\n")):
            code, out = self.add(text)
            self.assertEqual(code, 202, out)
            self.assertEqual(self.feature(out["id"]), expected)
        self.assertEqual(self.runs(), 0)

    def test_quick_job_model_is_sonnet(self):
        def job(title, feature):
            job_id = board.cmd_new(self.root, title)
            (self.root / "jobs" / job_id / "feature.md").write_text(feature)
            return job_id
        quick = job("Quick", "Quick\nLane: task\nSize: quick\n")
        build = job("Build", "Build\nSize: build\n")
        fast = job("Fast", "Fast\nLane: fast\nSize: quick\n")
        for line, other in (("opus", "opus"), ("inherit", None)):
            (self.root / "project.md").write_text(f"- Orchestrator model: {line}\n- Big ticket model: opus\n")
            self.assertEqual(board.orchestrator_model(self.root, quick), "sonnet", line)
            self.assertEqual(board.orchestrator_model(self.root, build), other, line)
            self.assertEqual(board.orchestrator_model(self.root, fast), other, line)


if __name__ == "__main__":
    unittest.main()
