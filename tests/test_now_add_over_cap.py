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


if __name__ == "__main__":
    unittest.main()
