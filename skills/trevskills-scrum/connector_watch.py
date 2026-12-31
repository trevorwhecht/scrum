#!/usr/bin/env python3
"""Job 3475: keeps the phone connector (mcp_bridge.py) and the dashboard (serve.py) answering on the main Mac.

A LaunchAgent (com.trevskills.scrum-watch) that mcp_bridge.py installs when it starts on its default port
(ensure_installed). Every EVERY_S it probes both on 127.0.0.1, and once a minute the public connector address. After
FAILS failed probes in a row it restarts the one that is down, at most once in RESTART_GAP_S. A serve.py at priority
LOW_PRI or lower, where the job sessions run, is replaced once by one this process starts, which runs above them. An
outage past DOWN_S texts Trevor once. It cannot answer or text while the Mac sleeps, so that time is never counted.
Events go to connector-watch.log beside projects.json, one JSON line each, never the secret or the connector URL.
connector-watch.json there names the serve.py it started. It exits when this file changes, and launchd starts the new code.

`--check` (read-only) exits 0 when the agent is loaded, both answer, serve.py outranks every headless job session and
the log shows no local outage over OUTAGE_S since LIVE_CHECK_SINCE (epoch seconds; default the last 24 h), 75 when that
holds but no job session runs to compare against, and 1 otherwise, naming what failed."""
import argparse, json, os, plistlib, subprocess, sys, threading, time, urllib.error, urllib.request  # noqa: E401
from pathlib import Path

FILE = Path(__file__).resolve()
HERE = FILE.parent
LABEL = "com.trevskills.scrum-watch"
BRIDGE_LABEL = "com.trevskills.scrum-mcp"
BRIDGE_PORT, SERVE_PORT = 8766, 8765
EVERY_S = 15  # one pass
PROBE_S = 20  # one probe's limit
FAILS = 2  # failed probes in a row before a restart, so a serve.py code reload is left alone
RESTART_GAP_S = 120
TERM_S = 10  # a listener still there this long after TERM gets KILL
DOWN_S = 180  # an outage longer than this is texted
SLEEP_GAP_S = 60  # no step here takes this long, so a longer gap means the Mac slept
PUBLIC_EVERY_S = 60  # also how often serve.py's priority is read
LOW_PRI = 20  # the priority job sessions run at
LOW_EVERY_S = 3600  # when something else keeps starting serve.py low, replace it no more often than this
OUTAGE_S = 60  # --check
CMD_S = 20  # launchctl, lsof and ps
LOCAL = ("bridge", "serve")
WHAT = {"bridge": "the connector is not answering", "serve": "the dashboard is not answering",
        "public": "the public address is not answering"}
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1 never goes through a proxy
PATH = ":".join((str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                 "/usr/sbin", "/sbin"))  # launchd's own has no Homebrew, and serve.py inherits this one


def state_dir() -> Path:
    return Path(os.environ.get("SCRUM_REGISTRY") or Path.home() / ".claude" / "trevskills-scrum" / "projects.json").parent


def log_path() -> Path:
    return state_dir() / "connector-watch.log"


def run(*argv) -> subprocess.CompletedProcess:
    return subprocess.run(list(argv), capture_output=True, text=True, errors="replace", timeout=CMD_S)


def ping(url: str, headers: dict, opener) -> dict:
    """The reply to a JSON-RPC `ping`; an HTTP error or a reply that is not JSON raises."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "connector-watch", **headers})
    with opener.open(req, timeout=PROBE_S) as r:
        return json.loads(r.read())


class Watch:
    def __init__(self):
        self.code = FILE
        self.fails: dict = {}  # name -> failed probes in a row
        self.down: dict = {}  # name -> when its first failure since a success was
        self.last: dict = {}  # name -> True when its last probe answered
        self.restarted: dict = {}  # name -> when it was last restarted
        self.slow_at = None  # when the public address and serve.py's priority were last read
        self.beat = None  # when the last step ended
        self.texted = self.sending = False
        self.outage = 0  # goes up on each pass where everything answers
        self.said: dict = {}  # event -> the last line logged for it, so a repeat is not logged every pass
        self.child = None

    # What touches the Mac; tests replace these.
    def now(self) -> float:
        return time.time()  # wall time: the monotonic clock stops while the Mac sleeps

    def sleep(self, s) -> None:
        time.sleep(s)

    def background(self, job) -> None:
        threading.Thread(target=job).start()  # not a daemon: a code-change exit waits for the text to go

    def probe(self, name) -> str | None:
        """None when it answers, else why not: `HTTP <code>` or an error's class name, since its message may hold the URL."""
        try:
            if name == "serve":
                with NO_PROXY.open(f"http://127.0.0.1:{SERVE_PORT}/api/projects", timeout=PROBE_S) as r:
                    r.read()
                return None
            import mcp_bridge
            secret = mcp_bridge.secret_path().read_text().strip()  # never load_secret first: it would make one
            if name == "bridge":
                ping(f"http://127.0.0.1:{BRIDGE_PORT}/mcp", {"Authorization": f"Bearer {secret}"}, NO_PROXY)
                return None
            url = mcp_bridge.connector_url()
            if "<" in url:
                return None  # no public address is set up and Tailscale names none: nothing to watch
            return None if "result" in ping(url, {}, urllib.request.build_opener()) else "bad reply"
        except urllib.error.HTTPError as e:
            e.close()
            return f"HTTP {e.code}" if name == "public" or e.code >= 500 else None
        except (Exception, SystemExit) as e:  # noqa: BLE001 - any other failure is a probe that did not answer
            why = getattr(e, "reason", None)
            return (why if isinstance(why, Exception) else e).__class__.__name__

    def restart_bridge(self) -> None:
        out = run("launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{BRIDGE_LABEL}")
        if out.returncode:
            raise OSError(f"launchctl kickstart exit {out.returncode}: {out.stderr.strip()[:200]}")

    def listeners(self) -> list[int]:
        """The pids listening on serve.py's port. lsof exits 1 with no output when there are none."""
        out = run("lsof", "-nP", f"-iTCP:{SERVE_PORT}", "-sTCP:LISTEN", "-t")
        if out.stderr.strip():
            raise OSError(f"lsof: {out.stderr.strip()[:200]}")
        return [int(p) for p in out.stdout.split()]

    def serve_pid(self) -> int | None:
        return next(iter(self.listeners()), None)

    def stop_serve(self) -> None:
        """TERM the serve.py listening on the port, KILL it after TERM_S, and wait for it to go."""
        import board
        pids = self.listeners()  # read now: another starter may have replaced it since the probe
        for pid in pids:
            if "serve.py" not in run("ps", "-o", "command=", "-p", str(pid)).stdout:
                raise OSError(f"pid {pid} on port {SERVE_PORT} is not serve.py")
        board.term_kill(pids, TERM_S)
        for _ in range(20):
            if all(board.pid_gone(p) for p in pids):
                break
            time.sleep(0.25)

    def start_serve(self) -> int:
        log = Path(os.environ.get("SCRUM_SERVE_LOG") or Path.home() / ".claude" / "trevskills-scrum" / "serve.log")
        with open(log, "a") as fh:
            self.child = subprocess.Popen([sys.executable, str(HERE / "serve.py")], stdin=subprocess.DEVNULL, stdout=fh,
                                          stderr=fh, start_new_session=True, cwd=Path.home())
        threading.Thread(target=self.child.wait, daemon=True).start()  # reaps it, so a dead one never reads alive
        return self.child.pid

    def priority(self, pid) -> int | None:
        out = run("ps", "-o", "pri=", "-p", str(pid)).stdout.split()
        return int(out[0]) if out else None

    def ident(self, pid) -> str:
        """The pid and its start time, so a pid used again is another process."""
        return f"{pid} {run('ps', '-o', 'lstart=', '-p', str(pid)).stdout.strip()}"

    def send(self, text) -> bool:
        import serve
        argv = serve.alert_argv(text)
        if argv is None:
            self.log("text failed", once=True, why=f"no {serve.alert_missing()}")
            return False
        code = subprocess.run(argv, capture_output=True, timeout=serve.STUCK_ALERT_SEND_S).returncode
        if code:
            self.log("text failed", once=True, why=f"exit {code}")
        return code == 0

    def loaded(self) -> bool:
        return run("launchctl", "print", f"gui/{os.getuid()}/{LABEL}").returncode == 0

    def sessions(self) -> list[int]:
        """The priority of each headless job session."""
        import board
        rows = [line.split(None, 1) for line in run("ps", "-axo", "pri=,command=").stdout.splitlines()]
        return [int(r[0]) for r in rows if len(r) == 2 and board.SESSION_RE.match(r[1])]

    # The watch.
    def log(self, event, once=False, **fields) -> None:
        if once and self.said.get(event) == fields:
            return
        self.said[event] = fields
        t = self.now()
        try:
            with open(log_path(), "a") as fh:
                fh.write(json.dumps({"t": t, "at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)),
                                     "event": event, **fields}) + "\n")
        except OSError:
            pass  # a full disk never stops the restarts

    def slept(self) -> bool:
        """True, and every count starts over, when more than SLEEP_GAP_S passed since the last step."""
        now, before = self.now(), self.beat
        self.beat = now
        if before is None or now - before <= SLEEP_GAP_S:
            return False
        self.log("slept", s=round(now - before))
        self.fails, self.down, self.last, self.slow_at = {}, {}, {}, None
        return True

    def probe_all(self, names) -> dict:
        """name -> probe(name), all at once, so one that hangs never delays the others past PROBE_S."""
        out = dict.fromkeys(names, "timed out")

        def one(name):
            out[name] = self.probe(name)
        threads = [threading.Thread(target=one, args=(n,), daemon=True) for n in names]
        for t in threads:
            t.start()
        end = time.monotonic() + PROBE_S + 1
        for t in threads:
            t.join(max(0, end - time.monotonic()))
        return dict(out)

    def one_pass(self) -> None:
        self.slept()
        now = self.now()
        slow = self.slow_at is None or now - self.slow_at >= PUBLIC_EVERY_S
        if slow:
            self.slow_at = now
        found = self.probe_all([*LOCAL, *(["public"] if slow else [])])
        if self.slept():
            return  # what they found says nothing about the Mac now
        for name, why in found.items():
            if why is None:
                if name in self.down or name not in self.last:  # a first answer closes an outage a stopped watch left open
                    self.log("up", name=name, **({"s": round(now - self.down[name])} if name in self.down else {}))
                self.fails[name] = 0
                self.down.pop(name, None)
            else:
                self.fails[name] = self.fails.get(name, 0) + 1
                if name not in self.down:
                    self.down[name] = now
                    self.log("down", name=name, why=why)
            self.last[name] = why is None
        for name in LOCAL:
            if self.fails.get(name, 0) >= FAILS and now - self.restarted.get(name, 0) >= RESTART_GAP_S:
                self.restart(name, now)
                self.slept()
        if slow and self.last.get("serve"):
            self.check_priority(now)
            self.slept()
        if all(self.last.get(n) for n in WHAT):
            self.outage += 1
            self.texted = False
        self.text(now)

    def restart(self, name, now) -> None:
        self.restarted[name] = now  # a restart that failed waits its RESTART_GAP_S too
        try:
            if name == "bridge":
                self.restart_bridge()
            else:
                self.stop_serve()
                self.remember(started=self.ident(self.start_serve()))
        except (Exception, SystemExit) as e:  # noqa: BLE001 - the next pass tries again
            return self.log("restart failed", name=name, why=f"{e.__class__.__name__}: {e}")
        self.log("restarted", name=name)

    def check_priority(self, now) -> None:
        """Replace a serve.py running as low as the job sessions, but never the one started here: that would not help."""
        try:
            pid = self.serve_pid()
            pri = self.priority(pid) if pid else None
            if pri is None or pri > LOW_PRI:
                return
            state = self.remember()
            if self.ident(pid) == state.get("started"):
                return self.log("still low", once=True, pid=pid, pri=pri)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            return self.log("priority unread", once=True, why=e.__class__.__name__)
        if now - self.restarted.get("serve", 0) < RESTART_GAP_S or now - state.get("low_at", 0) < LOW_EVERY_S:
            return
        self.log("low", pid=pid, pri=pri)
        self.remember(low_at=now)
        self.restart("serve", now)

    def remember(self, **new) -> dict:
        """connector-watch.json with `new` added; {} when it cannot be read."""
        path = state_dir() / "connector-watch.json"
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError):
            state = {}
        state = {**(state if isinstance(state, dict) else {}), **new}
        if new:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state))
            os.replace(tmp, path)
        return state

    def text(self, now) -> None:
        down = [n for n in WHAT if n in self.down and now - self.down[n] > DOWN_S]
        if not down or self.texted or self.sending:
            return
        tail = "Restarting it has not fixed it yet." if set(down) & set(LOCAL) else \
            "The Mac itself is answering, so check Tailscale and Vercel."
        words = f"Scrum phone connector has been down for over 3 minutes: {', '.join(WHAT[n] for n in down)}. {tail}"
        outage, self.sending = self.outage, True

        def job():
            try:
                if self.send(words):
                    self.log("texted", down=down)
                    if outage == self.outage:
                        self.texted = True
            except (Exception, SystemExit) as e:  # noqa: BLE001 - a later pass sends it again
                self.log("text failed", once=True, why=e.__class__.__name__)
            finally:
                self.sending = False
        self.background(job)

    def stamp(self) -> bytes | None:
        try:
            return self.code.read_bytes()
        except OSError:
            return None  # a checkout is writing it

    def run(self) -> int:
        code = self.stamp()
        self.log("start", pid=os.getpid())
        while True:
            began = self.now()
            try:
                self.one_pass()
            except (Exception, SystemExit) as e:  # noqa: BLE001 - one bad pass never stops the watch
                self.log("error", why=e.__class__.__name__)
            self.sleep(max(1, EVERY_S - max(0, self.now() - began)))
            if (new := self.stamp()) is not None and new != code:
                self.log("exit", why="connector_watch.py changed")
                return 0

    def outages(self, since) -> list | None:
        """(name, start, seconds) of each local outage over OUTAGE_S at or after `since`; None when the log is unreadable.
        An outage ends when the Mac slept (`slept` is logged on waking, `s` after the last step), and at the last line
        before a `start` unless the watch had just exited for new code: until then the Mac was off or nothing watched."""
        try:
            lines = log_path().read_text(errors="replace").splitlines()
        except OSError:
            return None
        spans, start, last = [], {}, (0.0, "")  # last: the line before
        for line in lines:
            try:
                e = json.loads(line)
                t, event, name, s = float(e["t"]), e["event"], e.get("name"), float(e.get("s", 0))
            except (ValueError, KeyError, TypeError):
                continue  # launchd puts this process's stderr here too
            if event == "down" and name in LOCAL:
                start.setdefault(name, t)
            ended, end = [], t
            if event == "slept":
                ended, end = list(start), t - s
            elif event == "start" and (last[1] != "exit" or t - last[0] > SLEEP_GAP_S):
                ended, end = list(start), last[0]
            elif event == "up" and name in start:
                ended = [name]
            spans += [(n, start.pop(n), end) for n in ended]
            last = (t, event)
        spans += [(n, t, self.now()) for n, t in start.items()]
        return [(n, max(a, since), b - max(a, since)) for n, a, b in spans if b - max(a, since) > OUTAGE_S]

    def check(self, since) -> int:
        import board
        bad = [] if self.loaded() else ["the watch agent is not loaded"]
        bad += [f"{WHAT[n]} ({why})" for n, why in self.probe_all(LOCAL).items() if why]
        found = self.outages(since)
        if found is None:
            bad.append("connector-watch.log could not be read")
        bad += [f"{WHAT[n]} for {round(s)} s from {board.pacific_time(t)}" for n, t, s in found or []]
        pid, sessions = self.serve_pid(), self.sessions()
        pri = self.priority(pid) if pid else None
        if pri is None:
            bad.append("serve.py's priority could not be read")
        elif sessions and pri <= max(sessions):
            bad.append(f"serve.py priority {pri} is not above a job session at {max(sessions)}")
        for line in bad:
            print(line)
        if bad:
            return 1
        if not sessions:
            print("no job session is running to compare against")
            return 75
        print(f"ok: serve.py priority {pri}, job sessions at {max(sessions)} or lower")
        return 0


def under_test() -> bool:
    return "unittest" in sys.modules


def ensure_installed(port: int) -> None:
    """Write and load the LaunchAgent when its plist is missing or differs. Nothing on another port, off the Mac, under
    unittest or from a linked git worktree (its .git is a file). Raises when launchd did not take it."""
    if port != BRIDGE_PORT or sys.platform != "darwin" or under_test():
        return
    if any((d / ".git").is_file() for d in FILE.parents):
        return
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    want = plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [sys.executable, str(FILE)], "EnvironmentVariables": {"PATH": PATH},
        "RunAtLoad": True, "KeepAlive": True,
        "AbandonProcessGroup": True,  # the serve.py it started outlives it
        "ProcessType": "Interactive",  # above the job sessions, and so is that serve.py
        "StandardOutPath": str(log_path()), "StandardErrorPath": str(log_path())})
    if plist.exists() and plist.read_bytes() == want:
        return
    log_path().parent.mkdir(parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(want)
    try:
        run("launchctl", "unload", str(plist))
        out = run("launchctl", "load", str(plist))
        if out.returncode or run("launchctl", "print", f"gui/{os.getuid()}/{LABEL}").returncode:  # load can fail and exit 0
            raise OSError(f"launchctl load: {out.stderr.strip()[:200] or 'not loaded'}")
    except (OSError, subprocess.SubprocessError):
        plist.unlink(missing_ok=True)  # so the bridge's next start tries again
        raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="read-only: exit 0 when all is well, 75 with no job session to compare, else 1")
    if not ap.parse_args(argv).check:
        return Watch().run()
    try:
        since = float(os.environ.get("LIVE_CHECK_SINCE") or time.time() - 86400)
    except ValueError:
        print("LIVE_CHECK_SINCE is not epoch seconds")
        return 1
    return Watch().check(since)


if __name__ == "__main__":
    sys.exit(main())
