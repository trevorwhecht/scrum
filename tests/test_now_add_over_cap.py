import json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
for k in ("SCRUM_SHOP", "CLAUDE_CODE_REMOTE", "SCRUM_API_WORKER"):
    os.environ.pop(k, None)
TMP = tempfile.mkdtemp()
os.environ["SCRUM_REGISTRY"] = os.path.join(TMP, "projects.json")
os.environ["SCRUM_PULSE"] = os.path.join(TMP, "pulse.log")
os.environ["SCRUM_COOLDOWN"] = os.path.join(os.devnull, "no-cooldown")
import serve  # noqa: E402


class NowAddOverCapRepro(unittest.TestCase):
    def test_now_add_over_cap_is_refused_not_cut(self):
        base = Path(TMP) / "repo"
        root = base / "scrum"
        (root / "jobs").mkdir(parents=True)
        (root / "backlog.md").write_text("# Backlog\n")
        serve.board.cmd_register(base)
        server = serve.make_server(0)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        jobs = lambda: sorted(p.name for p in (root / "jobs").iterdir())
        text = "word " * 500  # 2499 characters once collapsed
        r = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/p/repo/backlog", method="POST",
                                   headers={"Content-Type": "application/json"},
                                   data=json.dumps({"op": "add", "text": text, "urgency": "now"}).encode())
        with mock.patch.object(serve, "spawn") as spawn:
            try:
                with urllib.request.urlopen(r) as res:
                    code, out = res.status, json.loads(res.read())
            except urllib.error.HTTPError as e:
                with e:
                    code, out = e.code, json.loads(e.read() or b"null")
        self.assertEqual(code, 400, out)
        self.assertIn("2499 characters, over the 2000 cap", out["error"])
        self.assertEqual(jobs(), [])
        spawn.assert_not_called()


class HeldTaskNowAdd(unittest.TestCase):
    def test_held_task_now_add_logs_ask(self):
        """Job 3239: the now add writes the ASK line even when the start is held."""
        base = Path(tempfile.mkdtemp()) / "held"
        root = base / "scrum"
        (root / "jobs").mkdir(parents=True)
        (root / "backlog.md").write_text("# Backlog\n")
        serve.board.cmd_register(base)
        server = serve.make_server(0)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        r = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/p/held/backlog", method="POST",
                                   headers={"Content-Type": "application/json"},
                                   data=json.dumps({"op": "add", "urgency": "now",
                                                    "text": "check the printer queue (via phone chat)"}).encode())
        with mock.patch.dict(os.environ, SCRUM_SIZE_JEV=os.devnull), mock.patch.object(serve, "spawn", return_value=None), \
                mock.patch.object(serve, "shop_tick_bg"):
            with urllib.request.urlopen(r, timeout=60) as res:
                code, out = res.status, json.loads(res.read())
        self.assertEqual((code, out.get("held")), (202, "queued, not started"), out)
        lines = (root / "little-guy.log").read_text().splitlines()
        self.assertEqual([l.partition(" ")[2] for l in lines], [f"ASK {out['id']} check the printer queue"])


if __name__ == "__main__":
    unittest.main()
