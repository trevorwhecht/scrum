"""Job 3475: connector_watch.py keeps the phone connector and serve.py answering. Every outside command is faked: no test
reads or touches the real LaunchAgents, ports 8765 and 8766, or Messages."""
import contextlib
import http.server
import io
import json
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import connector_watch  # noqa: E402
import mcp_bridge  # noqa: E402

SECRET = "s3cret-" + "x" * 32
WAIT_S = 30


class FakeWatch(connector_watch.Watch):
    """A Watch on a fake clock whose probes, commands and texts are lists the test reads."""

    def __init__(self):
        super().__init__()
        self.clock = 1_000_000.0
        self.failing = {}  # name -> the reason its probe gives
        self.did = []  # restarts, in order
        self.probed = []
        self.texts = []
        self.send_works = True
        self.pid, self.pri, self.new_pri = 50, 31, 31
        self.broken = set()  # restarts that raise

    def now(self):
        return self.clock

    def probe(self, name):
        self.probed.append(name)
        return self.failing.get(name)

    def restart_bridge(self):
        self.did.append("bridge")
        if "bridge" in self.broken:
            raise OSError("launchctl failed")

    def stop_serve(self):
        self.did.append("stop serve")
        if "serve" in self.broken:
            raise OSError("lsof failed")

    def start_serve(self):
        self.did.append("start serve")
        self.pid, self.pri = self.pid + 1, self.new_pri
        return self.pid

    def serve_pid(self):
        return self.pid

    def priority(self, pid):
        return self.pri

    def ident(self, pid):
        return f"{pid} Mon"

    def send(self, text):
        self.texts.append(text)
        return self.send_works

    def background(self, job):
        job()

    def passes(self, n, every=15):
        for _ in range(n):
            self.one_pass()
            self.clock += every


class WatchBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "mcp-secret").write_text(SECRET + "\n")
        (self.dir / "public").write_text("https://phone.example\n")
        env = mock.patch.dict(os.environ, {
            "HOME": str(self.dir), "SCRUM_REGISTRY": str(self.dir / "projects.json"),
            "SCRUM_MCP_SECRET_FILE": str(self.dir / "mcp-secret"), "SCRUM_MCP_PUBLIC_URL_FILE": str(self.dir / "public")})
        env.start()
        self.addCleanup(env.stop)

    def log(self):
        path = self.dir / "connector-watch.log"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def events(self, name):
        return [e for e in self.log() if e["event"] == name]


class RestartTest(WatchBase):
    def test_unwritable_log_never_stops_a_restart(self):
        w = FakeWatch()
        (self.dir / "connector-watch.log").mkdir()
        w.failing = {"bridge": "TimeoutError"}
        w.passes(2)
        self.assertEqual(w.did, ["bridge"])

    def test_a_slow_restart_is_not_a_sleep(self):
        """A restart or a priority replace that takes 50 s must not start the 3 minute count over."""
        for low in (False, True):
            w = FakeWatch()

            def slow(w=w):
                w.did.append("stop serve")
                w.clock += 50
            w.stop_serve = slow
            if low:
                w.pri = 20
            else:
                w.failing = {"serve": "TimeoutError"}
            w.passes(4)
            self.assertEqual((low, w.did[0], self.events("slept")), (low, "stop serve", []))

    def test_restarts_are_logged(self):
        w = FakeWatch()
        w.failing = {"bridge": "TimeoutError"}
        w.passes(2)
        self.assertEqual([e["name"] for e in self.events("restarted")], ["bridge"])

    def test_two_failures_restart_only_the_down_one(self):
        w = FakeWatch()
        w.failing = {"bridge": "ConnectionRefusedError"}
        w.passes(2)
        self.assertEqual(w.did, ["bridge"])
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError"}
        w.passes(2)
        self.assertEqual(w.did, ["stop serve", "start serve"])

    def test_one_failure_restarts_nothing(self):
        w = FakeWatch()
        for _ in range(4):  # never two in a row
            w.failing = {"serve": "ConnectionRefusedError", "bridge": "TimeoutError"}
            w.passes(1)
            w.failing = {}
            w.passes(1)
        self.assertEqual(w.did, [])

    def test_no_second_restart_within_120s(self):
        w = FakeWatch()
        w.failing = {"bridge": "TimeoutError"}
        w.passes(9)  # failures at 0, 15 (restart) ... 120
        self.assertEqual(w.did, ["bridge"])
        w.passes(1)  # 135: 120 s after the restart
        self.assertEqual(w.did, ["bridge", "bridge"])

    def test_failed_restart_keeps_looping(self):
        w = FakeWatch()
        w.broken = {"bridge", "serve"}
        w.failing = {"bridge": "TimeoutError", "serve": "TimeoutError"}
        w.passes(3)
        self.assertEqual(w.did, ["bridge", "stop serve"])
        self.assertEqual([(e["name"], e["why"]) for e in self.events("restart failed")],
                         [("bridge", "OSError: launchctl failed"), ("serve", "OSError: lsof failed")])
        self.assertEqual(w.probed.count("bridge"), 3)

    def test_a_pass_that_raises_keeps_looping(self):
        w = FakeWatch()
        ran = []

        def boom():
            ran.append(1)
            if len(ran) == 3:
                w.code.write_text("new")
            raise ValueError(SECRET)
        w.one_pass, w.code = boom, self.dir / "code.py"
        w.code.write_text("old")
        w.sleep = lambda s: None
        self.assertEqual(w.run(), 0)
        self.assertEqual(len(ran), 3)
        self.assertEqual([e["why"] for e in self.events("error")], ["ValueError"] * 3)
        self.assertEqual([len(self.events(e)) for e in ("start", "exit")], [1, 1])

    def test_hung_listener_killed_after_term(self):
        """A listener that ignores TERM is killed; one that is not serve.py is never touched."""
        code = self.dir / "serve.py"
        code.write_text("import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                        "print('up', flush=True)\ntime.sleep(600)\n")
        other = self.dir / "other.py"
        other.write_text(code.read_text())
        for path, killed in ((code, True), (other, False)):
            proc = subprocess.Popen([sys.executable, str(path)], stdout=subprocess.PIPE, text=True)
            self.addCleanup(proc.stdout.close)
            self.addCleanup(proc.wait)
            self.addCleanup(proc.kill)
            self.assertEqual(proc.stdout.readline(), "up\n")
            w = connector_watch.Watch()
            w.listeners = lambda pid=proc.pid: [pid]
            with mock.patch.object(connector_watch, "TERM_S", 1):
                if killed:
                    w.stop_serve()
                    self.assertEqual(proc.wait(timeout=WAIT_S), -signal.SIGKILL)
                else:
                    with self.assertRaisesRegex(OSError, "not serve.py"):
                        w.stop_serve()
                    self.assertIsNone(proc.poll())
        self.assertEqual(connector_watch.TERM_S, 10)

    def test_start_serve_own_session_appending_to_serve_log(self):
        code = self.dir / "serve.py"
        code.write_text("import os\nprint(os.getsid(0) == os.getpid(), flush=True)\n")
        log = self.dir / "serve.log"
        log.write_text("old\n")
        w = connector_watch.Watch()
        with mock.patch.object(connector_watch, "HERE", self.dir), mock.patch.dict(os.environ, {"SCRUM_SERVE_LOG": str(log)}):
            pid = w.start_serve()
        self.assertEqual(w.child.pid, pid)
        end = time.monotonic() + WAIT_S
        while w.child.returncode is None and time.monotonic() < end:  # never w.child.wait here: the watch reaps it
            time.sleep(0.05)
        self.assertEqual(w.child.returncode, 0)
        self.assertEqual(log.read_text(), "old\nTrue\n")
        folder = self.dir / ".claude" / "trevskills-scrum"  # HOME's own, with no SCRUM_SERVE_LOG or SCRUM_REGISTRY
        folder.mkdir(parents=True)
        with mock.patch.object(connector_watch, "HERE", self.dir), mock.patch.dict(os.environ):
            os.environ.pop("SCRUM_SERVE_LOG", None)
            os.environ.pop("SCRUM_REGISTRY")
            w.start_serve()
            self.assertEqual(connector_watch.log_path(), folder / "connector-watch.log")
        w.child.wait(timeout=WAIT_S)
        self.assertEqual((folder / "serve.log").read_text(), "True\n")

    def test_bridge_restart_command(self):
        ran = []

        def run(argv, **kw):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 3, "", "Could not find service")
        with mock.patch.object(connector_watch.subprocess, "run", run), self.assertRaisesRegex(OSError, "exit 3"):
            connector_watch.Watch().restart_bridge()
        self.assertEqual(ran, [["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/com.trevskills.scrum-mcp"]])

    def test_low_priority_serve_replaced_once(self):
        w = FakeWatch()
        w.pri, w.new_pri = 20, 20
        w.passes(60)
        self.assertEqual(w.did, ["stop serve", "start serve"])
        self.assertEqual([(e["pid"], e["pri"]) for e in self.events("low")], [(50, 20)])
        self.assertEqual([(e["pid"], e["pri"]) for e in self.events("still low")], [(51, 20)])
        again = FakeWatch()  # the watch itself restarted: it still knows the one it started
        again.pid, again.pri = 51, 20
        again.passes(60)
        self.assertEqual(again.did, [])

    def test_serve_above_low_priority_left_alone(self):
        w = FakeWatch()
        w.pri = 21
        w.passes(10)
        w.pri = None  # ps gave nothing
        w.passes(10)
        self.assertEqual(w.did, [])

    def test_priority_read_once_a_minute_while_serve_answers(self):
        w = FakeWatch()
        read = []
        w.serve_pid = lambda: read.append(w.clock) or 50
        w.passes(9)  # 0 .. 120 s
        self.assertEqual(read, [1_000_000.0, 1_000_060.0, 1_000_120.0])
        w.failing = {"serve": "TimeoutError"}
        w.passes(9)
        self.assertEqual(len(read), 3)

    def test_priority_unread_never_stops_the_text(self):
        w = FakeWatch()

        def no_lsof():
            raise OSError("lsof")
        w.serve_pid = no_lsof
        w.failing = {"public": "HTTP 502"}
        w.passes(20)
        self.assertEqual(len(w.texts), 1)
        self.assertEqual([e["why"] for e in self.events("priority unread")], ["OSError"])

    def test_no_priority_replace_within_120s_of_a_restart(self):
        w = FakeWatch()
        w.new_pri = 20
        w.ident = lambda pid: f"someone else's {w.clock}"
        w.failing = {"serve": "TimeoutError"}
        w.passes(2)  # restarted at 15 s
        w.failing = {}
        w.passes(7)  # the priority reads at 60 and 120 s see it low
        self.assertEqual(w.did, ["stop serve", "start serve"])
        w.passes(4)  # 180 s
        self.assertEqual(w.did, ["stop serve", "start serve"] * 2)

    def test_foreign_low_serve_replaced_at_most_hourly(self):
        """Another starter that wins the port each time never gets serve.py killed over and over."""
        w = FakeWatch()
        w.pri, w.new_pri = 20, 20
        w.ident = lambda pid: f"someone else's {w.clock}"
        w.passes(240)  # 3600 s
        self.assertEqual(w.did, ["stop serve", "start serve"])
        w.passes(5)
        self.assertEqual(w.did, ["stop serve", "start serve"] * 2)


class TextTest(WatchBase):
    LOCAL = "Restarting it has not fixed it yet."
    MAC = "The Mac itself is answering, so check Tailscale and Vercel."
    LEAD = "Scrum phone connector has been down for over 3 minutes: "

    def test_one_text_after_three_minutes(self):
        w = FakeWatch()
        w.failing = {"bridge": "TimeoutError", "serve": "HTTP 500", "public": "HTTP 502"}
        w.passes(13)  # 0 .. 180 s
        self.assertEqual(w.texts, [])
        w.passes(20)
        self.assertEqual(w.texts, [self.LEAD + "the connector is not answering, the dashboard is not answering, "
                                   "the public address is not answering. " + self.LOCAL])

    def test_text_names_only_what_is_down(self):
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError"}
        w.passes(20)
        self.assertEqual(w.texts, [self.LEAD + "the dashboard is not answering. " + self.LOCAL])
        self.assertEqual([e["down"] for e in self.events("texted")], [["serve"]])

    def test_send_that_raises_is_retried(self):
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError"}
        tried = []

        def send(text):
            tried.append(text)
            if len(tried) == 1:
                raise subprocess.TimeoutExpired("send", 1)
            return True
        w.send = send
        w.passes(20)
        self.assertEqual(len(tried), 2)
        self.assertEqual([e["why"] for e in self.events("text failed")], ["TimeoutExpired"])

    def test_no_second_text_while_one_is_going(self):
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError"}
        jobs = []
        w.background = jobs.append  # a send that takes many passes
        w.passes(20)
        self.assertEqual(len(jobs), 1)

    def test_background_does_not_hold_the_pass(self):
        go, ran = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        connector_watch.Watch().background(lambda: go.wait(WAIT_S) and ran.set())  # in line, ran would be set by now
        self.assertFalse(ran.is_set())
        go.set()
        self.assertTrue(ran.wait(WAIT_S))

    def test_sleep_waits(self):
        began = time.monotonic()
        connector_watch.Watch().sleep(0.2)
        self.assertGreaterEqual(time.monotonic() - began, 0.19)

    def test_failed_text_retried(self):
        w = FakeWatch()
        w.failing, w.send_works = {"serve": "TimeoutError"}, False
        w.passes(16)  # 195, 210 and 225 s are past the limit
        self.assertEqual(len(w.texts), 3)
        w.send_works = True
        w.passes(10)
        self.assertEqual(len(w.texts), 4)

    def test_new_outage_texts_again(self):
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError", "public": "HTTP 502"}
        w.passes(20)
        w.failing = {"public": "HTTP 502"}  # not all recovered: the same outage
        w.passes(5)
        w.failing = {"serve": "TimeoutError", "public": "HTTP 502"}
        w.passes(20)
        self.assertEqual(len(w.texts), 1)
        w.failing = {}
        w.passes(5)
        w.failing = {"serve": "TimeoutError"}
        w.passes(20)
        self.assertEqual(len(w.texts), 2)

    def test_sleep_gap_resets_count(self):
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError"}
        w.passes(10)
        w.clock += 600  # asleep
        w.passes(13)
        self.assertEqual(w.texts, [])
        w.passes(1)  # 195 s after the first failure since it woke
        self.assertEqual(len(w.texts), 1)
        self.assertEqual([e["s"] for e in self.events("slept")], [615])

    def test_sleep_during_a_probe_resets_count(self):
        w = FakeWatch()
        w.failing = {"serve": "TimeoutError"}
        w.passes(10)
        probe = w.probe_all

        def slept(names):
            w.clock += 600
            return probe(names)
        w.probe_all = slept
        w.passes(1)
        w.probe_all = probe
        w.passes(12)
        self.assertEqual(w.texts, [])

    def test_public_only_outage_restarts_nothing(self):
        w = FakeWatch()
        w.failing = {"public": "HTTP 502"}
        w.passes(40)
        self.assertEqual(w.did, [])
        self.assertEqual(w.texts, [self.LEAD + "the public address is not answering. " + self.MAC])

    def test_public_probed_once_a_minute(self):
        w = FakeWatch()
        w.passes(9)  # 0 .. 120 s
        self.assertEqual((w.probed.count("public"), w.probed.count("bridge")), (3, 9))

    def test_send_runs_alert_argv(self):
        import serve
        ran = []

        def run(argv, **kw):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, len(ran) - 1)
        with mock.patch.object(serve, "alert_argv", lambda text: ["send", text]), \
                mock.patch.object(connector_watch.subprocess, "run", run):
            self.assertEqual([connector_watch.Watch().send("a"), connector_watch.Watch().send("b")], [True, False])
        self.assertEqual(ran, [["send", "a"], ["send", "b"]])
        with mock.patch.object(serve, "alert_argv", lambda text: None), mock.patch.object(serve, "alert_missing", lambda: "alert-to.txt"):
            self.assertFalse(connector_watch.Watch().send("a"))
        self.assertEqual([e["why"] for e in self.events("text failed")], ["exit 1", "no alert-to.txt"])

    def test_secret_never_logged(self):
        """The real probes against addresses that refuse, with a connector URL whose errors would name it."""
        w = FakeWatch()
        w.probe = lambda name: connector_watch.Watch.probe(w, name)
        with mock.patch.object(connector_watch, "BRIDGE_PORT", 1), mock.patch.object(connector_watch, "SERVE_PORT", 1), \
                mock.patch.dict(os.environ, {"SCRUM_MCP_PUBLIC_URL_FILE": str(self.dir / "bad")}):
            (self.dir / "bad").write_text("http://127.0.0.1:1/ phone.example")  # a space: urllib's error quotes the URL
            w.passes(20)
        self.assertEqual(sorted({e["name"] for e in self.events("down")}), ["bridge", "public", "serve"])
        said = (self.dir / "connector-watch.log").read_text() + " ".join(w.texts)
        self.assertEqual(len(w.texts), 1)
        self.assertNotIn(SECRET, said)
        self.assertNotIn("phone.example", said)


class ProbeTest(WatchBase):
    def serve(self, status, body=b"{}", hang=None, cut=False):
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def reply(self):
                n = int(self.headers.get("Content-Length") or 0)
                seen.append((self.command, self.path, self.headers.get("Authorization"), self.rfile.read(n)))
                if hang:
                    hang.wait(WAIT_S)
                self.send_response(status)
                self.send_header("Content-Length", str(len(body) + cut))
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(body)
            do_GET = do_POST = reply

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        if hang:
            self.addCleanup(hang.set)
        return srv.server_address[1], seen

    def test_probe_requests_and_verdicts(self):
        w = connector_watch.Watch()
        good = b'{"jsonrpc": "2.0", "id": 1, "result": {}}'
        port, seen = self.serve(200, good)
        with mock.patch.object(connector_watch, "BRIDGE_PORT", port), mock.patch.object(connector_watch, "SERVE_PORT", port):
            (self.dir / "public").write_text(f"http://127.0.0.1:{port}")
            self.assertEqual([w.probe("bridge"), w.probe("serve"), w.probe("public")], [None, None, None])
        self.assertEqual([s[:3] for s in seen], [("POST", "/mcp", f"Bearer {SECRET}"), ("GET", "/api/projects", None),
                                                 ("POST", f"/mcp/{SECRET}", None)])
        self.assertEqual([json.loads(seen[i][3])["method"] for i in (0, 2)], ["ping", "ping"])
        for status, local in ((500, "HTTP 500"), (503, "HTTP 503"), (404, None)):
            port, _ = self.serve(status)
            (self.dir / "public").write_text(f"http://127.0.0.1:{port}")
            with mock.patch.object(connector_watch, "SERVE_PORT", port):
                self.assertEqual((w.probe("serve"), w.probe("public")), (local, f"HTTP {status}"))
        port, _ = self.serve(200, cut=True)  # a reply that stops part way
        with mock.patch.object(connector_watch, "SERVE_PORT", port):
            self.assertEqual(w.probe("serve"), "IncompleteRead")
        port, _ = self.serve(200, b"<html>")  # a page that is not the connector
        (self.dir / "public").write_text(f"http://127.0.0.1:{port}")
        self.assertEqual(w.probe("public"), "JSONDecodeError")

    def test_hung_probe_times_out_and_the_others_still_answer(self):
        hang = threading.Event()
        slow, _ = self.serve(200, hang=hang)
        fast, _ = self.serve(200)
        w = connector_watch.Watch()
        with mock.patch.object(connector_watch, "BRIDGE_PORT", slow), mock.patch.object(connector_watch, "SERVE_PORT", fast), \
                mock.patch.object(connector_watch, "PROBE_S", 2):
            out = w.probe_all(["bridge", "serve"])
        self.assertIsNone(out["serve"])
        self.assertIn(out["bridge"], ("TimeoutError", "timed out"))
        self.assertEqual((connector_watch.PROBE_S, connector_watch.EVERY_S), (20, 15))


class InstallTest(WatchBase):
    def setUp(self):
        super().setUp()
        self.ran = []
        self.code = 0
        self.tree = self.dir / "repo"
        (self.tree / ".git").mkdir(parents=True)
        self.file = self.tree / "skills" / "connector_watch.py"
        self.file.parent.mkdir()
        self.file.write_text("x")
        self.plist = self.dir / "Library" / "LaunchAgents" / "com.trevskills.scrum-watch.plist"

        def run(argv, **kw):
            self.ran.append(argv)
            return subprocess.CompletedProcess(argv, self.code, "", "")
        for p in (mock.patch.object(connector_watch.subprocess, "run", run),
                  mock.patch.object(connector_watch, "FILE", self.file),
                  mock.patch.object(connector_watch, "under_test", lambda: False),
                  mock.patch.object(connector_watch.sys, "platform", "darwin")):
            p.start()
            self.addCleanup(p.stop)

    def test_bridge_installs_watch_agent(self):
        connector_watch.ensure_installed(8766)
        d = plistlib.loads(self.plist.read_bytes())
        self.assertEqual({k: d[k] for k in ("Label", "RunAtLoad", "KeepAlive", "AbandonProcessGroup", "ProcessType")},
                         {"Label": "com.trevskills.scrum-watch", "RunAtLoad": True, "KeepAlive": True,
                          "AbandonProcessGroup": True, "ProcessType": "Interactive"})
        self.assertEqual(d["ProgramArguments"], [sys.executable, str(self.file)])
        self.assertIn("/opt/homebrew/bin:", d["EnvironmentVariables"]["PATH"])
        self.assertEqual([a[:2] for a in self.ran], [["launchctl", "unload"], ["launchctl", "load"], ["launchctl", "print"]])
        connector_watch.ensure_installed(8766)  # the same plist: nothing to do
        self.assertEqual(len(self.ran), 3)
        self.plist.write_bytes(plistlib.dumps({"Label": "old"}))
        connector_watch.ensure_installed(8766)
        self.assertEqual(len(self.ran), 6)
        self.assertEqual(plistlib.loads(self.plist.read_bytes())["KeepAlive"], True)

    def test_bridge_main_calls_the_install(self):
        """main() on the default port asks for the install, with the port it serves."""
        got, done = [], threading.Event()

        def install(port):
            got.append(port)
            done.set()
        srv = mock.Mock(serve_forever=lambda: done.wait(WAIT_S))
        with mock.patch.object(mcp_bridge, "make_server", lambda *a: srv), mock.patch.object(connector_watch, "ensure_installed", install), \
                mock.patch.object(mcp_bridge, "session_send_mod", lambda: mock.Mock(watch_loop=lambda: None)), \
                mock.patch.object(mcp_bridge, "messages_refresh_loop", lambda: None), \
                mock.patch.dict(sys.modules, {"notes_index": None}), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            mcp_bridge.main([])
        self.assertEqual(got, [8766])

    def test_no_install_from_worktree_or_other_port(self):
        connector_watch.ensure_installed(8767)
        with mock.patch.object(connector_watch, "under_test", lambda: True):
            connector_watch.ensure_installed(8766)
        with mock.patch.object(connector_watch.sys, "platform", "linux"):
            connector_watch.ensure_installed(8766)
        (self.tree / ".git").rmdir()
        (self.tree / ".git").write_text("gitdir: /somewhere/.git/worktrees/x\n")
        connector_watch.ensure_installed(8766)
        self.assertEqual((self.ran, self.plist.exists()), ([], False))

    def test_under_test_is_true_here(self):
        mock.patch.stopall()
        self.assertTrue(connector_watch.under_test())

    def test_failed_load_is_tried_again_next_start(self):
        for bad, err, says in (("load", "no such agent", "launchctl load: no such agent"),
                               ("print", "", "launchctl load: not loaded")):  # a load that failed and still exited 0
            def run(argv, **kw):
                return subprocess.CompletedProcess(argv, int(argv[1] == bad), "", err)
            with mock.patch.object(connector_watch.subprocess, "run", run), self.assertRaises(OSError) as e:
                connector_watch.ensure_installed(8766)
            self.assertEqual((str(e.exception), self.plist.exists()), (says, False))

    def test_install_makes_the_log_folder(self):
        with mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(self.dir / "new" / "projects.txt")}):
            connector_watch.ensure_installed(8766)
        self.assertTrue((self.dir / "new").is_dir())  # launchd opens the log there before the watch runs

    def test_install_failure_bridge_still_serves(self):
        tried, served = threading.Event(), []

        def install(port):
            tried.set()
            raise SystemExit("no launchd")
        srv = mock.Mock(serve_forever=lambda: served.append(tried.wait(WAIT_S)))
        err = io.StringIO()
        with mock.patch.object(mcp_bridge, "make_server", lambda *a: srv), mock.patch.object(connector_watch, "ensure_installed", install), \
                mock.patch.object(mcp_bridge, "session_send_mod", lambda: mock.Mock(watch_loop=lambda: None)), \
                mock.patch.object(mcp_bridge, "messages_refresh_loop", lambda: None), \
                mock.patch.dict(sys.modules, {"notes_index": None}), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            mcp_bridge.main([])
        self.assertEqual(served, [True])

    def test_install_error_is_said_not_raised(self):
        err = io.StringIO()
        with mock.patch.object(connector_watch, "ensure_installed", side_effect=SystemExit("no launchd")), \
                contextlib.redirect_stderr(err):
            mcp_bridge.install_watch(8766)
        self.assertEqual(err.getvalue(), "the connector watch was not installed: SystemExit: no launchd\n")


class CodeChangeTest(WatchBase):
    def test_watch_exits_on_code_change(self):
        w = FakeWatch()
        w.code = self.dir / "code.py"
        w.code.write_text("one")
        naps = []

        def nap(s):
            naps.append(s)
            w.clock += s
            if len(naps) == 2:
                w.code.unlink()  # mid-checkout: unreadable is not a change
            if len(naps) == 3:
                w.code.write_text("two")
        w.sleep = nap
        self.assertEqual(w.run(), 0)
        self.assertEqual(naps, [15, 15, 15])


class CheckTest(WatchBase):
    def setUp(self):
        super().setUp()
        self.w = FakeWatch()
        self.w.loaded = lambda: True
        self.w.sessions = lambda: [20, 4]
        self.w.log("start")

    def check(self, since=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.w.check(self.w.clock - 3600 if since is None else since)
        return code, out.getvalue()

    def line(self, event, ago, name="serve", **fields):
        with open(self.dir / "connector-watch.log", "a") as fh:
            fh.write(json.dumps({"t": self.w.clock - ago, "event": event, "name": name, **fields}) + "\n")

    def test_check_exit_codes(self):
        self.assertEqual(self.check()[0], 0)
        self.w.sessions = lambda: []
        self.assertEqual(self.check(), (75, "no job session is running to compare against\n"))
        self.w.sessions = lambda: [20, 31]
        self.assertEqual(self.check(), (1, "serve.py priority 31 is not above a job session at 31\n"))
        self.w.sessions = lambda: [20]
        self.w.loaded = lambda: False
        self.assertEqual(self.check(), (1, "the watch agent is not loaded\n"))
        self.w.loaded = lambda: True
        self.w.failing = {"bridge": "TimeoutError", "serve": "HTTP 500"}
        self.assertEqual(self.check(), (1, "the connector is not answering (TimeoutError)\nthe dashboard is not answering (HTTP 500)\n"))
        self.w.failing = {}
        self.w.pri = None
        self.assertEqual(self.check(), (1, "serve.py's priority could not be read\n"))
        self.assertEqual((self.w.did, self.w.texts), ([], []))

    def test_check_outages(self):
        self.line("down", 1000)
        self.line("up", 941)  # 59 s
        self.line("down", 900, "public")
        self.line("up", 100, "public")
        self.line("down", 800)
        self.line("slept", 760)  # the Mac slept: not an outage it could answer
        with open(self.dir / "connector-watch.log", "a") as fh:
            fh.write("Traceback (most recent call last):\n[1]\n")
        self.line("restarted", 700)  # a priority replace while it answered
        self.assertEqual(self.check()[0], 0)
        self.line("down", 600)
        self.line("up", 530)
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^the dashboard is not answering for 70 s from [0-9]{4}-")
        self.assertEqual(self.check(self.w.clock - 500)[0], 0)  # before LIVE_CHECK_SINCE
        self.line("down", 61, "bridge")  # still open
        self.assertEqual(self.check(self.w.clock - 500)[0], 1)

    def test_check_never_counts_sleep(self):
        self.line("down", 3400)  # a probe failed just before the Mac slept for almost an hour
        self.line("slept", 100, s=3295)
        self.assertEqual(self.check()[0], 0)

    def test_check_counts_an_outage_up_to_the_sleep(self):
        self.line("down", 3400)
        self.line("slept", 100, s=3200)
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^the dashboard is not answering for 100 s from ")

    def test_check_never_counts_a_powered_off_mac(self):
        self.line("down", 3400)
        self.line("restart failed", 3390)
        self.line("start", 100)  # no `exit` before it: the Mac went off
        self.line("up", 90)
        self.assertEqual(self.check()[0], 0)

    def test_check_never_counts_a_quick_reboot(self):
        self.line("down", 200)
        self.line("restart failed", 150)
        self.line("start", 100)
        self.line("up", 90)  # 110 s after the down, 50 s of them watched
        self.assertEqual(self.check()[0], 0)

    def test_check_never_counts_time_off_after_a_code_change_exit(self):
        self.line("down", 3400)
        self.line("exit", 3390)
        self.line("start", 100)
        self.line("up", 90)
        self.assertEqual(self.check()[0], 0)

    def test_check_counts_an_outage_across_a_code_change_restart(self):
        self.line("down", 200)
        self.line("exit", 150)
        self.line("start", 140)
        self.line("up", 100)
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^the dashboard is not answering for 100 s from ")

    def test_a_first_answer_closes_an_outage_a_stopped_watch_left_open(self):
        self.line("down", 50)
        self.w.passes(1)
        self.w.clock += 3000
        self.assertEqual(self.check(), (0, "ok: serve.py priority 31, job sessions at 20 or lower\n"))

    def test_check_without_a_log_fails(self):
        (self.dir / "connector-watch.log").unlink()
        self.assertEqual(self.check(), (1, "connector-watch.log could not be read\n"))

    def test_a_real_outage_is_logged_for_the_check(self):
        self.w.failing = {"serve": "TimeoutError"}
        self.w.passes(5)
        self.w.failing = {}
        self.w.passes(1)
        self.assertEqual(self.check()[0], 1)
        self.assertEqual([(e["name"], e["t"]) for e in self.events("up") if e.get("s")], [("serve", 1_000_075.0)])

    def test_check_flag(self):
        for since, want in (("1700000000", 1_700_000_000.0), ("nope", None)):
            got = []
            with mock.patch.object(connector_watch.Watch, "check", lambda self, s: got.append(s) or 75), \
                    mock.patch.object(connector_watch.Watch, "run", lambda self: self.fail("ran")), \
                    mock.patch.dict(os.environ, {"LIVE_CHECK_SINCE": since}), contextlib.redirect_stdout(io.StringIO()):
                code = connector_watch.main(["--check"])
            self.assertEqual((code, got), (75, [want]) if want else (1, []))

    def test_check_exit_code_reaches_the_shell(self):
        """A bad LIVE_CHECK_SINCE stops the real command before it reads anything."""
        out = subprocess.run([sys.executable, str(SKILL / "connector_watch.py"), "--check"], capture_output=True, text=True,
                             env={**os.environ, "LIVE_CHECK_SINCE": "nope"}, timeout=WAIT_S * 4)
        self.assertEqual((out.returncode, out.stdout), (1, "LIVE_CHECK_SINCE is not epoch seconds\n"))

    def test_check_reads_the_last_day_by_default(self):
        got = []
        with mock.patch.object(connector_watch.Watch, "check", lambda self, s: got.append(s) or 0), mock.patch.dict(os.environ):
            os.environ.pop("LIVE_CHECK_SINCE", None)
            connector_watch.main(["--check"])
        self.assertAlmostEqual(time.time() - got[0], 86400, delta=WAIT_S)

    def test_sessions_are_the_headless_job_sessions(self):
        ps = ("   20 /opt/x/claude -p /trevskills-scrum start 12-a --model sonnet\n"
              "    4 claude -p Slim simple session for /trevskills-scrum resume 13-b\n"
              "   31 claude\n   31 python3 serve.py\n   31\n")
        with mock.patch.object(connector_watch.subprocess, "run",
                               lambda argv, **kw: subprocess.CompletedProcess(argv, 0, ps, "")):
            self.assertEqual(connector_watch.Watch().sessions(), [20, 4])


if __name__ == "__main__":
    unittest.main()
