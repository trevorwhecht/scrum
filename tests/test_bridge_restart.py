"""bridge_restart.py: restart the phone connector only when a merge changed it, wait for calls in flight, report
whether tools/list matches. Everything outside is faked: git, launchctl, the bridge's JSON-RPC and the clock."""
import io, os, sys, tempfile, unittest, unittest.mock, contextlib  # noqa: E401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import bridge_restart  # noqa: E402
import mcp_bridge  # noqa: E402

BRIDGE = "skills/trevskills-scrum/mcp_bridge.py"
LABEL = "gui/501/com.trevskills.scrum-mcp"
SECRET = "s3cr3t-" * 6


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Runner:
    def __init__(self, diff="", diff_rc=0, kick_rc=0):
        self.diff, self.diff_rc, self.kick_rc, self.cmds = diff, diff_rc, kick_rc, []

    def __call__(self, cmd):
        self.cmds.append(cmd)
        if cmd[0] == "git":
            return self.diff_rc, self.diff, "fatal: bad revision" if self.diff_rc else ""
        return self.kick_rc, "", "Could not find service" if self.kick_rc else ""

    def kicks(self):
        return [c for c in self.cmds if c[0] == "launchctl"]


def bridge(inflight=(0,), names=None):
    """A fake bridge: scrum/inflight answers the given counts in turn (None = method missing); tools/list answers
    `names` (a list of lists, one per ask; an exception instance is raised; the last one repeats)."""
    inflight, names = list(inflight), list(names if names is not None else [sorted(mcp_bridge.TOOLS)])

    def call(method, params=None):
        if method == "scrum/inflight":
            n = inflight.pop(0) if len(inflight) > 1 else inflight[0]
            if n is None:
                return {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "no method"}}
            return {"jsonrpc": "2.0", "id": 1, "result": {"inflight": n}}
        n = names.pop(0) if len(names) > 1 else names[0]
        if isinstance(n, Exception):
            raise n
        return {"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": x} for x in n]}}
    return call


class RestartTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        d = self.repo / "skills" / "trevskills-scrum"
        d.mkdir(parents=True)
        (d / "mcp_bridge.py").write_text("import json\nimport helper\n\ndef f():\n    from notes import x\n")
        (d / "helper.py").write_text("from deep import y\n")
        (d / "deep.py").write_text("import os\n")
        (d / "notes.py").write_text("x = 1\n")
        (d / "board.py").write_text("z = 1\n")
        self.clock = Clock()

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, diff, call=None, wait=120, **kw):
        run = kw.pop("run", None) or Runner(diff=diff)
        line = bridge_restart.restart("abc123", wait=wait, repo=self.repo, call=call or bridge(), run=run,
                                      sleep=self.clock.sleep, now=self.clock.now, uid=501, **kw)
        return line, run

    def test_bridge_change_restarts(self):
        line, run = self.go(f"README.md\n{BRIDGE}\n")
        self.assertEqual(run.kicks(), [["launchctl", "kickstart", "-k", LABEL]])
        self.assertEqual(run.cmds[0], ["git", "-C", str(self.repo), "diff", "--name-only", "--end-of-options", "abc123", "HEAD"])
        self.assertEqual(line, f"bridge: restarted, {len(mcp_bridge.TOOLS)} tools match")

    def test_imported_module_change_restarts(self):
        for name in ("helper", "notes", "deep"):  # direct, inside a function, transitive
            line, run = self.go(f"skills/trevskills-scrum/{name}.py\n")
            self.assertEqual(len(run.kicks()), 1, name)

    def test_other_change_does_not_restart(self):
        out = io.StringIO()
        run = Runner(diff="skills/trevskills-scrum/board.py\ntests/x.py\nskills/other/helper.py\n")
        with contextlib.redirect_stdout(out):
            code = bridge_restart.main(["abc123", "--repo", str(self.repo)], run=run, call=bridge(),
                                       sleep=self.clock.sleep, now=self.clock.now)
        self.assertEqual((code, out.getvalue()), (0, "bridge: unchanged\n"))
        self.assertEqual(run.kicks(), [])

    def test_repo_without_scrum_skills_is_unchanged(self):
        with tempfile.TemporaryDirectory() as other:
            run = Runner(diff="src/app.py\nREADME.md\n")
            line = bridge_restart.restart("abc123", repo=other, call=bridge(), run=run, sleep=self.clock.sleep,
                                          now=self.clock.now, uid=501)
        self.assertEqual(line, "bridge: unchanged")
        self.assertEqual(run.kicks(), [])
        self.assertEqual(run.cmds[0][:3], ["git", "-C", other])

    def test_old_head_cannot_become_a_git_option(self):
        line, run = self.go(BRIDGE)
        git = run.cmds[0]
        self.assertEqual(git[-3:], ["--end-of-options", "abc123", "HEAD"])

    def test_waits_for_inflight_calls(self):
        seen = []
        inner = bridge(inflight=(2, 1, 0))

        def call(method, params=None):
            seen.append((method, len(run.kicks())))
            return inner(method, params)
        run = Runner(diff=BRIDGE)
        line, _ = self.go(BRIDGE, call=call, run=run)
        asks = [k for m, k in seen if m == "scrum/inflight"]
        self.assertEqual(asks, [0, 0, 0])  # three polls, no kick during any of them
        self.assertEqual(len(run.kicks()), 1)
        self.assertGreaterEqual(self.clock.t, 2)  # it slept between polls
        self.assertTrue(line.startswith("bridge: restarted"))

    def test_busy_past_deadline_is_pending(self):
        line, run = self.go(BRIDGE, call=bridge(inflight=(3,)), wait=5)
        self.assertEqual(line, "bridge: restart pending - calls still in flight")
        self.assertEqual(run.kicks(), [])

    def test_old_bridge_without_inflight_method_counts_idle(self):
        line, run = self.go(BRIDGE, call=bridge(inflight=(None,)))
        self.assertEqual(len(run.kicks()), 1)
        self.assertTrue(line.startswith("bridge: restarted"))

    def test_tools_match_reported(self):
        line, _ = self.go(BRIDGE, call=bridge(names=[OSError("down"), sorted(mcp_bridge.TOOLS)]))
        self.assertEqual(line, f"bridge: restarted, {len(mcp_bridge.TOOLS)} tools match")
        self.assertNotIn(SECRET, line)

    def test_tools_mismatch_reported(self):
        have = sorted(mcp_bridge.TOOLS)
        line, _ = self.go(BRIDGE, call=bridge(names=[have[1:] + ["old_tool"]]))
        self.assertEqual(line, f"bridge: restarted but tools/list differs: missing {have[0]}, extra old_tool")

    def test_unreachable_reported(self):
        line, run = self.go(BRIDGE, call=bridge(names=[OSError("refused")]))
        self.assertEqual(line, "bridge: restart pending - tools/list unreachable")
        self.assertGreaterEqual(self.clock.t, 30)
        self.assertEqual(len(run.kicks()), 1)

    def test_output_never_holds_secret_or_url(self):
        with tempfile.TemporaryDirectory() as t, unittest.mock.patch.dict(os.environ, {"SCRUM_MCP_SECRET_FILE": f"{t}/s"}):
            Path(f"{t}/s").write_text(SECRET + "\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                bridge_restart.main(["abc123", "--repo", str(self.repo)], run=Runner(diff=BRIDGE),
                                    call=bridge(names=[OSError("http://127.0.0.1:8766/mcp/" + SECRET)]),
                                    sleep=self.clock.sleep, now=self.clock.now)
        self.assertIn("bridge:", out.getvalue())
        self.assertNotIn(SECRET, out.getvalue())
        self.assertNotIn("127.0.0.1", out.getvalue())

    def test_git_failure_is_pending(self):
        line, run = self.go("", run=Runner(diff_rc=128))
        self.assertTrue(line.startswith("bridge: restart pending - "), line)
        self.assertEqual(run.kicks(), [])

    def test_launchctl_failure_is_pending(self):
        line, _ = self.go(BRIDGE, run=Runner(diff=BRIDGE, kick_rc=113))
        self.assertTrue(line.startswith("bridge: restart pending - "), line)
        self.assertNotIn("restarted", line)


if __name__ == "__main__":
    unittest.main()
