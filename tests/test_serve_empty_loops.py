"""Job 3516: an orphaned agent shell spinning an empty loop (`(while :; do :; done) &` cut off before its own kill) is
stopped by serve.py stop_empty_loops on this Mac and by SHOP_CLEANUP_SCRIPT on each shop worker, with one shared rule."""
import contextlib, inspect, io, json, os, shutil, signal, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  its import-time env pins (SCRUM_IDLE_CLEANUP=0, SCRUM_PS, ...) apply first
import serve
import shop

SNAP = ("/bin/zsh -c source /Users/t/.claude/shell-snapshots/snapshot-zsh-1766-abc.sh 2>/dev/null || true && "
        "setopt NO_EXTENDED_GLOB 2>/dev/null || true && eval ")
INC = SNAP + ("'for i in 1 2 3 4 5 6 7 8; do (while :; do :; done) & done; sleep 60; kill $(jobs -p)' \\< /dev/null && "
              "pwd -P >| /var/folders/x/T/claude-1a2b-cwd")
INC_EVAL = ("eval 'for i in 1 2 3 4 5 6 7 8; do (while :; do :; done) & done; sleep 60; kill $(jobs -p)' \\< /dev/null "
            "&& pwd -P >| /v")
BASH = "/bin/bash -c source /Users/t/.claude/shell-snapshots/snapshot-bash-9-x.sh && eval "
FORMS = [SNAP + "'while true; do true; done' < /dev/null",
         SNAP + "'until false\\012do\\012:\\012done' < /dev/null",
         SNAP + "'for ((;;)); do :; done &' < /dev/null",
         BASH + "'while :;do :;done'"]
EIGHT = [(301 + i, 1, INC) for i in range(8)]


class EmptyLoopsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pulse = Path(self.tmp) / "pulse.log"
        env = mock.patch.dict(os.environ, SCRUM_PULSE=str(self.pulse))
        env.start()
        self.addCleanup(env.stop)
        serve.SHOP_CLEANUP_AT.clear()

    def sweep(self, procs, times, kill=None):
        """stop_empty_loops(procs) with os.kill and proc_times mocked: (returned pids, kill calls, proc_times calls)."""
        kills, asked = [], []

        def fake_kill(p, s):
            if kill:
                kill(p)
            kills.append((p, s))

        def fake_times(pids):
            asked.append(list(pids))
            return {p: t for p, t in times.items() if p in pids}
        with mock.patch.object(serve.os, "kill", side_effect=fake_kill), \
                mock.patch.object(serve, "proc_times", side_effect=fake_times), \
                mock.patch.object(serve.time, "time", return_value=1700000000.5):
            got = serve.stop_empty_loops(procs)
        return got, kills, asked

    def lines(self, name):
        path = self.pulse.with_name(name)
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def test_pack_of_eight_is_stopped(self):
        forms = [(401 + i, 1, cmd) for i, cmd in enumerate(FORMS)]
        times = {**{p: (75.0, 30.0) for p, _, _ in EIGHT}, 401: (11.0, 1.1), 402: (600.0, 60.0), 403: (100.0, 10.0),
                 404: (20.0, 19.0)}
        got, kills, asked = self.sweep(EIGHT + forms, times)
        want = [301, 302, 303, 304, 305, 306, 307, 308, 401, 402, 403, 404]
        self.assertEqual(got, want)
        self.assertEqual(kills, [(p, signal.SIGTERM) for p in want])
        self.assertEqual(asked, [want], "one proc_times call for every candidate")
        with mock.patch.object(serve.os, "kill") as kill, mock.patch.object(serve, "proc_times", return_value=times):
            self.assertEqual(serve.stop_empty_loops(EIGHT[:2], skip={301}), [302], "a pid in skip is left alone")
        kill.assert_called_once_with(302, signal.SIGTERM)

    def test_live_loop_real_work_and_near_misses_are_spared(self):
        me = os.getpid()
        procs = [(4242, 1, "/usr/local/bin/claude -p x"),
                 (101, 4242, INC),  # its session is alive
                 (102, 1, INC), (103, 102, "npm run build"),  # a real child
                 (104, 1, "npm run build"), (105, 1, "node server.js"),
                 (112, 1, "/bin/bash -c while :; do :; done"),  # not an agent shell snapshot
                 (106, 1, SNAP + "'while :; do sleep 5; done'"),
                 (107, 1, SNAP + "'while ((SECONDS<300)); do :; done'"),
                 (108, 1, SNAP + "'grep -n \"while :; do :; done\" notes.md'"),  # only mentions it, no CPU
                 (109, 1, INC),  # exactly LEFTOVER_GRACE_MIN old
                 (110, 1, INC),  # proc_times does not list it
                 (111, 1, INC),  # CPU just under a tenth of its age
                 (me, 1, INC)]
        times = {p: (600.0, 300.0) for p in (101, 102, 103, 104, 105, 106, 107, 112, me)}
        times.update({108: (600.0, 0.0), 109: (10.0, 10.0), 111: (100.0, 9.9)})
        got, kills, asked = self.sweep(procs, times)
        self.assertEqual((got, kills), ([], []))
        self.assertEqual(asked, [[108, 109, 110, 111]])
        got, kills, asked = self.sweep(procs[:9], times)  # no candidate: no ps call
        self.assertEqual((got, kills, asked), ([], [], []))

    def test_stop_is_logged_as_waste(self):
        self.pulse = Path(self.tmp) / "new" / "pulse.log"  # its folder does not exist yet
        os.environ["SCRUM_PULSE"] = str(self.pulse)
        procs = [(201, 1, INC), (202, 1, INC), (203, 1, INC)]

        def kill(p):
            if p == 202:
                raise ProcessLookupError(p)
            if p == 203:
                raise PermissionError(p)
        got, _, _ = self.sweep(procs, {p: (75.0, 30.0) for p in (201, 202, 203)}, kill=kill)
        self.assertEqual(got, [201])
        self.assertEqual(self.lines("waste.log"), [
            {"t": 1700000000, "kind": "orphan", "project": None, "jobs": [], "pids": [201], "cpu_min": 30.0,
             "empty_loop": True, "age_min": 75.0, "command": INC_EVAL}])
        self.assertEqual(self.lines("pulse.log"), [
            {"t": 1700000000, "orphan_killed": 201, "job": None, "empty_loop": True, "cpu_min": 30.0, "age_min": 75.0}])

    def idle(self, busy, procs, loops, env="1", orphans=()):
        """idle_cleanup(busy) with one project and the sweeps mocked: (stop_empty_loops calls, log_process calls)."""
        repo = Path(self.tmp) / "p"
        (repo / "scrum").mkdir(parents=True, exist_ok=True)
        (repo / "scrum" / "board.json").write_text(json.dumps({"jobs": []}))
        calls, logged = [], []
        with mock.patch.dict(os.environ, SCRUM_IDLE_CLEANUP=env), \
                mock.patch.object(serve.board, "projects", return_value={"p": repo}), \
                mock.patch.object(serve, "live_ids", return_value=set()), \
                mock.patch.object(serve, "listeners", return_value=[]), \
                mock.patch.object(serve, "processes", return_value=procs), \
                mock.patch.object(serve, "stop_dev_servers", return_value=[]), \
                mock.patch.object(serve, "stop_orphans", return_value=list(orphans)), \
                mock.patch.object(serve, "stop_empty_loops",
                                  side_effect=lambda p, skip=(): calls.append((p, sorted(skip))) or list(loops)), \
                mock.patch.object(serve, "stop_headless_chrome", return_value=[]), \
                mock.patch.object(serve, "docker_tick", return_value=False), \
                mock.patch.object(serve, "shop_cleanup", return_value={}), \
                mock.patch.object(serve.board, "log_process", side_effect=lambda *a, **k: logged.append((a, k))):
            serve.idle_cleanup(busy)
        return calls, logged

    def test_idle_cleanup_runs_the_sweep(self):
        procs = EIGHT[:2]
        calls, logged = self.idle({"p": False}, procs, [301, 302], orphans=[5])
        self.assertEqual(calls, [(procs, [5])], "the whole list, minus what stop_orphans signalled")
        self.assertEqual(logged, [(("Idle cleanup", "cleaned"),
                                   {"dev_servers": 0, "orphans": 1, "docker": False, "empty_loops": 2})])
        calls, logged = self.idle({"p": True}, procs, [301])  # no idle project: still runs
        self.assertEqual(calls, [(procs, [])])
        self.assertEqual(logged[0][1]["empty_loops"], 1)
        calls, logged = self.idle({"p": False}, procs, [], orphans=[5])
        self.assertEqual(logged, [(("Idle cleanup", "cleaned"), {"dev_servers": 0, "orphans": 1, "docker": False})])
        calls, logged = self.idle({"p": False}, procs, [301], env="0")
        self.assertEqual((calls, logged), ([], []))

    def test_shop_script_stops_the_same_loops(self):
        self.assertIn(inspect.getsource(serve.empty_loop_candidates), serve.SHOP_CLEANUP_SCRIPT)
        ns = {"__name__": "scrum_cleanup_test", "NUMS": ["1894"], "IDS": []}
        exec(serve.SHOP_CLEANUP_SCRIPT, ns)
        procs = EIGHT + [(4242, 1, "/usr/local/bin/claude -p x"), (101, 4242, INC),
                         (102, 1, INC), (103, 102, "npm run build"), (109, 1, INC), (110, 1, INC), (111, 1, INC),
                         (108, 1, SNAP + "'grep -n \"while :; do :; done\" notes.md'"),
                         (10, 1, "node /private/tmp/scrum1894-explore/explore.mjs"), (os.getpid(), 1, INC)]
        times = {**{p: (75.0, 30.0) for p, _, _ in EIGHT}, 109: (10.0, 10.0), 111: (100.0, 9.9), 108: (600.0, 0.0),
                 os.getpid(): (600.0, 300.0)}  # the script itself
        killed, out = [], io.StringIO()
        with contextlib.redirect_stdout(out):
            got = ns["main"](["1894"], [], procs=procs, cwds={301: "/private/tmp/scrum1894-explore"}, tmp=self.tmp, times=times,
                             kill=lambda p, s: killed.append((p, s)))
        self.assertEqual(sorted(killed), [(10, 15)] + [(p, 15) for p in range(301, 309)])
        self.assertEqual(got, (9, 0))
        self.assertEqual(out.getvalue().splitlines(), ["loop %d 75.0 30.0" % p for p in range(301, 309)])

    def test_shop_cleanup_logs_worker_loops(self):
        jobs = {"p": [{"id": "1894-x", "stage": "done"}]}
        ok = subprocess.CompletedProcess([], 0, "loop 301 75.0 30.0\n\nnote from the shell\nloop 302 80.5 12.25\n2 0\n", "")
        with mock.patch.object(serve.shop, "workers", return_value=[shop.Worker("a", 2, ("owa",))]), \
                mock.patch.object(serve.board, "cooling_down", return_value=False), \
                mock.patch.object(serve.shop, "run", return_value=ok), \
                mock.patch.object(serve.time, "time", return_value=1700000000.5):
            self.assertEqual(serve.shop_cleanup(jobs), {"a": (2, 0)})
        base = {"t": 1700000000, "kind": "orphan", "project": None, "jobs": [], "empty_loop": True, "worker": "a"}
        self.assertEqual(self.lines("waste.log"), [{**base, "pids": [301], "cpu_min": 30.0, "age_min": 75.0},
                                                   {**base, "pids": [302], "cpu_min": 12.25, "age_min": 80.5}])


if __name__ == "__main__":
    unittest.main()
