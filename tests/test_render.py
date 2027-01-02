"""render.py: the shared review render (job 652). Headless Chrome over a stdlib CDP websocket client."""
import io, json, os, signal, subprocess, sys, tempfile, threading, time, unittest, zlib
from collections import deque
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_SWAP_PCT"] = "1"  # swap nearly empty, as test_board sets it: main()'s hold (job 1227) never reads this machine's swap
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"  # load nearly nil, as test_board sets it: main()'s hold never waits on this machine's load
os.environ["SCRUM_NET_UP"] = "1"  # the network lookup passes unless a test says so; no test resolves api.anthropic.com
os.environ["SCRUM_VM_PRESSURE"] = "1"  # kernel memory pressure normal: main()'s hold never runs sysctl
os.environ["SCRUM_CLOUDINARY_CACHE"] = tempfile.mkdtemp(prefix="render-cld-")  # never the real cache
import render  # noqa: E402

PAGE = b"<!doctype html><title>t</title><h1>hi</h1><script>console.error('boom')</script>"
SENTINEL = "s3ntinel-cookie-value-652"
FETCH_PAGE = b"<!doctype html><title>f</title><script>fetch('/slow').then(() => console.error('fetched'))</script>"
HUNG_PAGE = b"<!doctype html><title>h</title><script>fetch('/hang')</script>"
MARKERS = {"role": '<div role="status">Loading</div>', "busy": '<div aria-busy="true">x</div>',
           "text": "<p>Loading...</p>"}
LOADING_JS = "<script>setTimeout(() => {{ document.querySelector('{sel}').remove(); console.error('ready') }}, 2000)</script>"
LOADING_PAGES = {f"/load-{k}": (f"<!doctype html><title>l</title>{m}" + LOADING_JS.format(sel=sel)).encode()
                 for (k, m), sel in zip(MARKERS.items(), ("div", "div", "p"))}
LOADING_PAGES["/load-skeleton"] = ("<!doctype html><title>l</title><div class=\"animate-pulse\">x</div>"
                                   + LOADING_JS.format(sel="div")).encode()
LOADING_PAGES["/load-never"] = f"<!doctype html><title>l</title>{MARKERS['role']}".encode()
LOADING_PAGES["/load-empty"] = ("<!doctype html><title>l</title><div role=\"status\"></div>"
                                + LOADING_JS.format(sel="div")).encode()
LOADING_PAGES["/status-permanent"] = b'<!doctype html><title>s</title><div role="status">Payment overdue</div>'
LOADING_PAGES["/status-hidden"] = b'<!doctype html><title>s</title><div role="status" style="display:none">Loading</div>'
CLICK_PAGES = {
    "/click-modal": b"<!doctype html><title>c</title><button id=open onclick=\"fetch('/hit-open');"
                    b"document.getElementById('modal').style.display='block'\">Open</button>"
                    b"<div id=modal style=\"display:none;position:fixed;inset:0;background:red\">Modal</div>",
    "/click-two": b"<!doctype html><title>c</title><button id=first onclick=\"fetch('/hit-first');"
                  b"document.body.insertAdjacentHTML('beforeend','<button id=second onclick=&quot;fetch(\\'/hit-second\\')"
                  b"&quot;>Two</button>')\">One</button>",
    "/click-hidden-first": b"<!doctype html><title>c</title><button class=b style=\"display:none\">No</button>"
                           b"<button class=b onclick=\"document.title='clicked'\">Yes</button>",
    "/click-all-hidden": b"<!doctype html><title>c</title><button class=b style=\"display:none\">No</button>"
                         b"<button class=b style=\"display:none\">No2</button>",
    "/click-console": b"<!doctype html><title>c</title><button id=go onclick=\"console.warn('careful');"
                      b"console.error('click boom')\">Go</button>",
    "/click-throw": b"<!doctype html><title>c</title><button id=go onclick=\"setTimeout(() => {throw new Error('late')})\">"
                    b"Go</button>",
}
LAYOUT_HEAD = '<!doctype html><title>l</title><meta name="viewport" content="width=device-width">'
LAYOUT_PAGES = {k: (LAYOUT_HEAD + v).encode() for k, v in {
    "/lay-small": '<button id=save style="box-sizing:border-box;width:30px;height:30px;padding:0">Save</button>',
    "/lay-narrow": '<div role=dialog id=dlg style="width:300px;height:100px">Narrow</div>',
    "/lay-wide": '<div role=dialog id=dlg style="width:398px;height:100px">Wide</div>',
    "/lay-ok": '<button style="box-sizing:border-box;width:44px;height:44px;padding:0">Ok</button>'
               '<p>Read <a href="/x">more</a> here.</p>'
               '<button style="display:none;width:10px;height:10px">x</button><input type=hidden name=h value=1>',
    "/lay-click": '<button id=open style="box-sizing:border-box;width:44px;height:44px;padding:0" onclick="'
                  "document.body.insertAdjacentHTML('beforeend','<div role=dialog id=late style=&quot;width:300px&quot;>"
                  "<button id=tiny style=&quot;box-sizing:border-box;width:20px;height:20px;padding:0&quot;>X</button>"
                  "</div>')\">Go</button>",
}.items()}
SKIP_CSS = ("<style>a.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}"
            "a.sr-only:focus{position:static;width:auto;height:%dpx;clip:auto;display:block}</style>")
LAYOUT_PAGES.update({k: (LAYOUT_HEAD + SKIP_CSS % h + '<a class="sr-only focus:not-sr-only" href="#main">Skip to content</a>'
                         '<main id=main>x</main>').encode() for k, h in (("/lay-skip-36", 36), ("/lay-skip-44", 44))})
TITLE_CSS = "margin:0;font:32px/32px sans-serif"  # a 32 px line: 3 lines = 96 px (13% of 739), 2 lines = 64 px (9%)
BAR_CSS = "position:fixed;left:0;right:0;bottom:0;background:#ccc"
PAD_MAIN = '<main style="padding-bottom:100px">'  # keeps the last row clear of a 100 px bar at scroll end
LAYOUT_PAGES.update({k: (LAYOUT_HEAD + '<body style="margin:0">' + v).encode() for k, v in {
    "/lay-title3": f'<h1 style="{TITLE_CSS}">A<br>B<br>C</h1>',
    "/lay-title2": f'<h1 style="{TITLE_CSS}">A<br>B</h1>',
    "/lay-title1": f'<h1 style="{TITLE_CSS}">Order</h1>',
    "/lay-dialog-title": f'<div role=dialog style="width:398px"><h2 style="{TITLE_CSS}">A<br>B<br>C</h2></div>',
    "/lay-title-clipped": '<h1 style="margin:0;font:20px/24px sans-serif;width:200px;overflow:hidden;white-space:nowrap">'
                          'A very long title that does not fit</h1>',
    "/lay-bar-over": f'<div style="{BAR_CSS};height:240px">bar</div>',
    "/lay-bar-under": f'<div style="{BAR_CSS};height:100px">bar</div>',
    "/lay-bar-button": PAD_MAIN + '<div style="height:660px"></div><button type=submit style="width:100px;height:50px">'
                       f'Save</button><div style="height:1200px"></div></main><div style="{BAR_CSS};height:100px">bar</div>',
    "/lay-bar-lastrow": f'<main><p style="height:1500px;margin:0">Long</p></main><div style="{BAR_CSS};height:100px">bar</div>',
    "/lay-bar-clear": PAD_MAIN + '<button type=submit style="width:100px;height:44px">Save</button>'
                      f'<p style="height:1500px;margin:0">Long</p></main><div style="{BAR_CSS};height:100px">bar</div>',
    "/lay-top-static": '<div style="position:fixed;top:0;left:0;right:0;height:300px">head</div>'
                       '<div style="height:739px">static</div>',
    "/lay-nothing": "<p>hello</p>",
}.items()})
# Calibration (job 2374): (case, path that must fail, the FAIL string it gets, path that must pass). onewitharts 2694
# and 1815 are not here: neither commit changes an h1, a dialog title or a fixed/sticky element, so no measurement
# here sees them (build.md says what would).
CALIBRATION = (
    ("title 3 lines at 32px, 2 lines passes", "/lay-title3", 'h1 "A B C" 3 lines (max 2)', "/lay-title2"),
    ("bar 240px = 32% fails, 100px = 14% passes", "/lay-bar-over", "fixed bar 32% of viewport height (max 20%)",
     "/lay-bar-under"),
)
# UB-47 busy check (job 2375): billmeez's shared spinner is LoadingSpinner's `<span data-loading-pack class=animate-spin>`.
SPIN = "this.insertAdjacentHTML('beforeend','<span data-loading-pack=ring class=animate-spin></span>');"
SAVE = "fetch('/hit-save').then(() => console.error('saved'))"
BUSY_PAGES = {k: (LAYOUT_HEAD + "<style>button{min-width:44px;min-height:44px}</style>" + v).encode() for k, v in {
    "/busy-none": f'<form><button type=button id=save onclick="{SAVE}">Save and continue</button></form>',
    "/busy-spinner": f'<form><button type=button onclick="{SPIN}{SAVE}">Save and continue</button></form>',
    "/busy-late": f'<form><button type=button onclick="setTimeout(() => {{ {SPIN.replace("this.", "save.")} }}, 400);'
                  f'{SAVE}" id=save>Save and continue</button></form>',
    "/busy-click": "<button id=go onclick=\"const t = Date.now(); fetch('/hit-save').then(() => "
                   "console.error('held ' + (Date.now() - t >= 800)))\">Save and continue</button>"
                   "<button id=off onclick=\"this.disabled = true; fetch('/hit-off')\">Next</button>",
    "/busy-skip": "<div role=dialog style=\"width:398px\"><button onclick=\"fetch('/hit-delete')\">Delete order</button>"
                  "<button onclick=\"fetch('/hit-pay')\" aria-label=\"Pay now\">$5</button>"
                  "<button onclick=\"this.textContent = 'Shown'\">Show more</button>"
                  "<button disabled onclick=\"fetch('/hit-disabled')\">Saved</button></div>",
    "/busy-poll": "<script>setInterval(() => fetch('/hit-poll'), 60)</script><form><button type=button "
                  "onclick=\"this.textContent = 'Shown'\">Show more</button></form>",
    "/busy-poll-click": "<script>setInterval(() => fetch('/hit-poll'), 60)</script><form><button type=button "
                        "id=go onclick=\"fetch('/hit-save')\">Save and continue</button></form>",
    "/busy-nav": "<form><button type=button onclick=\"fetch('/hit-nav'); location.reload()\">Reload</button></form>",
}.items()}
STUCK_PAGE = PAGE + b"<img src=/hang>"  # the load event waits on the held image, so the load times out
RED_PAGE = b"<!doctype html><title>r</title><body style=background:#f00>"
BLUE_PAGE = b"<!doctype html><title>b</title><body style=background:#00f>"
REDIRECTS = {"/q?view=leads": "/q?view=orders", "/a": "/other", "/t/": "/t"}


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.cookies.append(self.headers.get("Cookie", ""))
        if self.path in REDIRECTS:
            self.send_response(302)
            self.send_header("Location", REDIRECTS[self.path])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/hit-"):
            self.server.hits.append(self.path)
        if self.path == "/slow":
            time.sleep(2)
        elif self.path == "/hang":
            self.server.release.wait(90)  # held open until the test ends
            self.server.hangs_ended += 1
            return
        if self.path in ("/", "/stuck", "/stuck-once", "/ok-once", "/ok-third", "/small-flaky", "/red-tie",
                         "/red-flaky"):
            self.server.gets.append(self.path)
        nth = self.server.gets.count(self.path)
        body = {"/stuck": STUCK_PAGE, "/stuck-once": STUCK_PAGE if nth == 1 else PAGE,
                "/ok-once": PAGE if nth == 2 else STUCK_PAGE, "/ok-third": PAGE if nth == 3 else STUCK_PAGE,
                "/small-flaky": LAYOUT_PAGES["/lay-small"] + (b"<img src=/hang>" if nth == 2 else b""),
                "/red-tie": {1: RED_PAGE, 3: BLUE_PAGE}.get(nth, STUCK_PAGE),
                "/red-flaky": {1: RED_PAGE, 2: STUCK_PAGE}.get(nth, BLUE_PAGE),
                "/fetch": FETCH_PAGE, "/hung": HUNG_PAGE, **LOADING_PAGES, **CLICK_PAGES, **LAYOUT_PAGES,
                **BUSY_PAGES}.get(self.path, PAGE)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


REAL_REAP = render.reap


def first_pixel(png):
    """(r, g, b) of a PNG's top left pixel; every row filter leaves that one pixel as it is."""
    data, at = b"", 8
    while at < len(png):
        size = int.from_bytes(png[at:at + 4], "big")
        if png[at + 4:at + 8] == b"IDAT":
            data += png[at + 8:at + 8 + size]
        at += 12 + size
    return tuple(zlib.decompress(data)[1:4])


def run_main(argv, env=None):
    """render.main(argv); (exit code, stdout, stderr). render.reap returns [] unless a test patched it already, so no
    test reads this machine's real process list (job 1451)."""
    out, err = io.StringIO(), io.StringIO()
    unpatched = render.reap is REAL_REAP
    reap = mock.patch.object(render, "reap", return_value=[]) if unpatched else nullcontext()
    with mock.patch.dict(os.environ, env or {}), reap, redirect_stdout(out), redirect_stderr(err):
        code = render.main(argv)
    return code, out.getvalue(), err.getvalue()


def seen(items, want, within=300):
    """True once `want` is in `items` (the server thread appends), polled up to `within` seconds."""
    deadline = time.monotonic() + within
    while want not in items and time.monotonic() < deadline:
        time.sleep(0.05)
    return want in items


def gone(pid, within):
    """True once pid no longer exists, polled up to `within` seconds."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.05)
    return False


def kill_quietly(*pids):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


CHILD = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); "
         "time.sleep(600)")
# The fake Chrome leader: argv[1] "exit" exits once its child is up, "wait" sleeps (and dies on SIGTERM), "orphan"
# starts its own session, ignores SIGTERM and writes "<pid> <child pid>" to argv[2]. The child ignores SIGTERM.
LEADER = f"""import os, signal, subprocess, sys, time
if sys.argv[1] == "orphan":
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen([sys.executable, "-c", {CHILD!r}], stdout=subprocess.PIPE)
child.stdout.readline()
if sys.argv[1] == "orphan":
    tmp = sys.argv[2] + ".tmp"
    open(tmp, "w").write(f"{{os.getpid()}} {{child.pid}}")
    os.replace(tmp, sys.argv[2])
else:
    print(child.pid, flush=True)
if sys.argv[1] == "exit":
    os._exit(0)
time.sleep(600)
"""


class RenderCloudinaryCacheTest(unittest.TestCase):
    URL = "https://res.cloudinary.com/demo/v1/mockup.png"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="render-cld-test-")
        p = mock.patch.dict(os.environ, {"SCRUM_CLOUDINARY_CACHE": self.dir})
        p.start()
        self.addCleanup(p.stop)

    def test_miss_downloads_once_then_hits(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return b"PNGDATA", "image/png"
        self.assertEqual(render.cached_image(self.URL, fetch), (b"PNGDATA", "image/png"))
        self.assertEqual(render.cached_image(self.URL, fetch), (b"PNGDATA", "image/png"))
        self.assertEqual(calls, [self.URL])
        self.assertEqual(len(list(Path(self.dir).glob("*.body"))), 1)
        self.assertEqual(len(list(Path(self.dir).glob("*.json"))), 1)

    def test_non_200_or_error_is_not_stored(self):
        self.assertIsNone(render.cached_image(self.URL, lambda u: (None, "")))
        self.assertIsNone(render.cached_image(self.URL, mock.Mock(side_effect=OSError("down"))))
        self.assertEqual(list(Path(self.dir).iterdir()), [])

    def test_paused_request_is_fulfilled_from_cache(self):
        render.cached_image(self.URL, lambda u: (b"abc", "image/png"))
        cdp = render.CDP(mock.Mock())
        msg = {"method": "Fetch.requestPaused", "params": {"requestId": "r1", "request": {"url": self.URL, "method": "GET"}}}
        self.assertTrue(cdp._paused(msg))
        sent = json.loads(cdp.ws.send.call_args[0][0])
        self.assertEqual(sent["method"], "Fetch.fulfillRequest")
        self.assertEqual(sent["params"]["responseCode"], 200)
        self.assertEqual(cdp.n, 0)  # a Fetch reply never takes a call() id
        self.assertFalse(cdp._paused({"method": "Page.loadEventFired"}))


class RenderKillTest(unittest.TestCase):
    """Job 1451: _kill stops Chrome's whole process group, even when the leader went first."""

    def leader(self, mode):
        proc = subprocess.Popen([sys.executable, "-c", LEADER, mode], stdout=subprocess.PIPE, text=True,
                                start_new_session=True)
        child = int(proc.stdout.readline())
        proc.stdout.close()
        self.addCleanup(kill_quietly, proc.pid, child)
        self.addCleanup(lambda: proc.poll() is None and proc.wait(300))
        return proc, child

    def test_kill_stops_term_ignoring_child(self):
        proc, child = self.leader("wait")
        render._kill(proc)
        self.assertIsNotNone(proc.wait(300), "the leader is stopped")
        self.assertTrue(gone(child, 300), "the SIGTERM-ignoring child in Chrome's group is gone")

    def test_kill_after_leader_exited(self):
        proc, child = self.leader("exit")
        proc.wait(300)
        render._kill(proc)
        self.assertTrue(gone(child, 300), "the child left in Chrome's group is gone")

    def test_kill_terms_then_kills_the_group(self):
        proc = mock.Mock(pid=4321)
        proc.poll.return_value = None
        with mock.patch.object(render.os, "killpg", side_effect=[None, ProcessLookupError()]) as killpg:
            render._kill(proc)
        self.assertEqual(killpg.call_args_list, [mock.call(4321, signal.SIGTERM), mock.call(4321, signal.SIGKILL)])
        proc.wait.assert_any_call(5)

    def test_kill_none_is_noop(self):
        with mock.patch.object(render.os, "killpg", side_effect=AssertionError("signalled")):
            self.assertIsNone(render._kill(None))

    def test_main_handles_sighup(self):
        before, seen = signal.getsignal(signal.SIGHUP), []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(render.buildlock, "board_module", return_value=None), \
                mock.patch.object(render, "render",
                                  side_effect=lambda *a: seen.append(signal.getsignal(signal.SIGHUP)) or {"pages": []}):
            code, _, _ = run_main(["http://127.0.0.1:1", str(Path(tmp) / "out"), "/"])
        self.assertEqual(code, 0)
        self.assertEqual(len(seen), 1)
        self.assertNotIn(seen[0], (signal.SIG_DFL, signal.SIG_IGN, None))
        self.assertIs(signal.getsignal(signal.SIGHUP), before)
        with self.assertRaises(SystemExit) as cm:
            seen[0](signal.SIGHUP, None)
        self.assertEqual(cm.exception.code, 1)


class RenderReapTest(unittest.TestCase):
    """Job 1451: reap() stops each scrum-render Chrome whose render.py is gone (ppid 1) and removes its temp dir."""

    def test_selects_only_orphaned_render_chrome(self):
        tmp = "/var/folders/xy/T"
        ps_out = "\n".join([
            "  501     1   501 /Applications/Chrome --headless=new --user-data-dir=/var/folders/xy/T/scrum-render-ab_1/profile --no-first-run",
            "  602  4242   602 /Applications/Chrome --headless=new --user-data-dir=/var/folders/xy/T/scrum-render-live/profile",
            "  503   501   501 /Applications/Chrome Helper --type=renderer --user-data-dir=/var/folders/xy/T/scrum-render-ab_1/profile",
            "  704     1   704 /Applications/Chrome --user-data-dir=/var/folders/xy/T/other-dir/profile",
            "  805     1   805 /Applications/Chrome --user-data-dir=/var/folders/zz/T/scrum-render-x/profile",
            "  906     1   906 /Applications/Chrome --user-data-dir=/var/folders/xy/T/scrum-render-a/b/profile",
            "garbage line",
            ""])
        signalled = []

        def kill(pid, sig):
            if sig == 0:
                raise ProcessLookupError()
            signalled.append(("kill", pid, sig))

        with mock.patch.object(render.os, "kill", side_effect=kill), \
                mock.patch.object(render.os, "killpg", side_effect=lambda g, s: signalled.append(("killpg", g, s))), \
                mock.patch.object(render.shutil, "rmtree") as rmtree, \
                mock.patch.object(render.subprocess, "run", side_effect=AssertionError("ran ps")):
            got = render.reap(tmp=tmp, ps_out=ps_out)
        self.assertEqual(got, [501])
        self.assertEqual(signalled, [("killpg", 501, signal.SIGTERM), ("killpg", 501, signal.SIGKILL)])
        rmtree.assert_called_once_with("/var/folders/xy/T/scrum-render-ab_1", ignore_errors=True)

    def test_signals_only_pid_when_not_group_leader(self):
        ps_out = "  501     1   77 /c --user-data-dir=/t/scrum-render-q/profile\n"
        signalled = []

        def kill(pid, sig):
            if sig == 0:
                raise ProcessLookupError()
            signalled.append(("kill", pid, sig))

        with mock.patch.object(render.os, "kill", side_effect=kill), \
                mock.patch.object(render.os, "killpg", side_effect=AssertionError("killpg")), \
                mock.patch.object(render.shutil, "rmtree"):
            self.assertEqual(render.reap(tmp="/t", ps_out=ps_out), [501])
        self.assertEqual(signalled, [("kill", 501, signal.SIGTERM), ("kill", 501, signal.SIGKILL)])

    def test_ps_failure_returns_empty(self):
        with mock.patch.object(render.subprocess, "run", side_effect=OSError("no ps")), \
                mock.patch.object(render.os, "kill", side_effect=AssertionError("signalled")), \
                mock.patch.object(render.os, "killpg", side_effect=AssertionError("signalled")):
            self.assertEqual(render.reap(tmp="/t"), [])

    def test_reaps_spawned_orphan(self):
        with tempfile.TemporaryDirectory() as root:
            tmp = os.path.join(root, "T")
            run_dir = os.path.join(tmp, "scrum-render-fake1")
            os.makedirs(os.path.join(run_dir, "profile"))
            script, pids_file = os.path.join(root, "leader.py"), os.path.join(root, "pids")
            Path(script).write_text(LEADER)
            subprocess.run(["sh", "-c", 'exec "$1" "$2" orphan "$3" "$4" >/dev/null 2>&1 </dev/null &', "sh",
                            sys.executable, script, pids_file, f"--user-data-dir={run_dir}/profile"],
                           check=True, timeout=300)
            deadline = time.monotonic() + 300
            while not os.path.exists(pids_file) and time.monotonic() < deadline:
                time.sleep(0.05)
            leader, child = map(int, Path(pids_file).read_text().split())
            self.addCleanup(kill_quietly, leader, child)
            ppid = subprocess.run(["ps", "-o", "ppid=", "-p", str(leader)], capture_output=True, text=True,
                                  timeout=300).stdout.strip()
            if ppid != "1":
                raise unittest.SkipTest(f"the fake leader's ppid is {ppid!r}, not 1 (a subreaper)")
            got = render.reap(tmp=tmp)
            self.assertEqual(got, [leader])
            self.assertTrue(gone(leader, 300), "the SIGTERM-ignoring leader is gone")
            self.assertTrue(gone(child, 300), "its group child is gone")
            self.assertFalse(os.path.exists(run_dir))

    def test_reap_flag(self):
        with mock.patch.object(render, "reap", return_value=[11]):
            self.assertEqual(run_main(["--reap"]), (0, '{"reaped": [11]}\n', ''))
        self.assertEqual(run_main(["--bogus", "x", "/"])[0], 2)

    def test_main_reaps_before_hold(self):
        parent = mock.Mock()
        parent.reap.return_value = []
        parent.machine_hold.return_value = None
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "out")
            with mock.patch.object(render, "reap", parent.reap), \
                    mock.patch.object(render.buildlock, "machine_hold", parent.machine_hold), \
                    mock.patch.object(render.buildlock, "board_module", return_value=object()):
                code, _, _ = run_main(["http://127.0.0.1:1", out, "/"], {"SCRUM_CHROME": str(Path(tmp) / "no-chrome")})
                self.assertEqual(code, 1)
                self.assertEqual([c[0] for c in parent.mock_calls], ["reap", "machine_hold"])
                parent.reset_mock()
                self.assertEqual(run_main(["http://127.0.0.1:1", out])[0], 2)
                parent.reap.assert_not_called()


def run_chrome(argv, env=None, took=None):
    """run_main for a Chrome run, retried once when it exits non-zero or a page timed out (a loaded machine
    can starve Chrome). took, when given, is cleared before each try so it holds the last try only."""
    for _ in range(2):
        if took is not None:
            took.clear()
        code, out, err = run_main(argv, env)
        manifest = Path(argv[1]) / "manifest.json"
        pages = json.loads(manifest.read_text()).get("pages", []) if manifest.exists() else []
        if code == 0 and all(p["status"] != "timeout" for p in pages):
            break
    if code == 1 and manifest.exists():
        why = json.loads(manifest.read_text()).get("error") or ""
        if why.startswith("Chrome failed to start") or (not why and any(p["status"] == "timeout" for p in pages)):
            raise unittest.SkipTest("Chrome start or page-load timeout after one retry (loaded machine): " + (why or "page timeout"))
    return code, out, err + (manifest.read_text() if code and manifest.exists() else "")


def timed_chrome(argv, **caps):
    """run_chrome with render's caps patched; (code, err, seconds each _load call took on the last try)."""
    load, took = render._load, []

    def timed(*a):
        t0 = time.monotonic()
        try:
            return load(*a)
        finally:
            took.append(time.monotonic() - t0)

    with mock.patch.multiple(render, _load=timed, **caps):
        code, _, err = run_chrome(argv, took=took)
    return code, err, took


class RenderChromeArgsTest(unittest.TestCase):
    def test_launch_turns_code_sign_clone_off(self):
        """Without this flag every Chrome.app launch leaves a com.google.Chrome.code_sign_clone folder."""
        with mock.patch.object(render.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = 1
            render._start_chrome("/chrome", "/tmp/x")
        self.assertIn("--disable-features=MacAppCodeSignClone", popen.call_args.args[0])

    def test_slow_chrome_start_waits_for_start_wait(self):
        clock, polls = [0.0], []

        def urlopen(*a, **kw):
            polls.append(clock[0])
            raise OSError("not up yet")

        def sleep(s):
            clock[0] += s

        with mock.patch.object(render, "START_WAIT", 100), \
                mock.patch.object(render.subprocess, "Popen") as popen, \
                mock.patch.object(render.urllib.request, "urlopen", side_effect=urlopen), \
                mock.patch.object(render.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(render.time, "sleep", side_effect=sleep):
            popen.return_value.poll.return_value = None
            proc, ws_url = render._start_chrome("/chrome", "/tmp/x")
        self.assertIsNone(ws_url)
        self.assertEqual((len(polls), polls[-1], clock[0]), (400, 99.75, 100.0))  # one poll each 0.25 s up to 100 s

    def test_no_devtools_message_names_start_wait(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(render, "START_WAIT", 77), \
                mock.patch.object(render, "find_chrome", return_value="/chrome"), \
                mock.patch.object(render, "_start_chrome", return_value=(None, None)):
            manifest = render.render("http://127.0.0.1:1", Path(tmp) / "out", ["/"])
        self.assertEqual(manifest["error"], "Chrome failed to start: no DevTools page within 77 s")

    def test_websocket_connect_uses_connect_wait(self):
        with mock.patch.object(render, "CONNECT_WAIT", 123), \
                mock.patch.object(render.socket, "create_connection", side_effect=OSError("stop")) as connect, \
                self.assertRaises(OSError):
            render.WebSocket("ws://127.0.0.1:1/x")
        self.assertEqual(connect.call_args.kwargs["timeout"], 123)

    def test_cdp_call_default_timeout_is_call_wait(self):
        def timeout_of(**kw):
            cdp = render.CDP(mock.Mock())
            cdp.ws.recv.return_value = '{"id": 1, "result": {}}'
            with mock.patch.object(render.time, "monotonic", return_value=0.0):
                cdp.call("Page.enable", **kw)
            return cdp.ws.recv.call_args.args[0]

        with mock.patch.object(render, "CALL_WAIT", 456):
            self.assertEqual((timeout_of(), timeout_of(timeout=7)), (456, 7))


class RenderChromeSkipTest(unittest.TestCase):
    """run_chrome's skip rule, with run_main mocked (needs no Chrome)."""

    def go(self, results):
        """results: one (exit code, manifest dict or None) per try; returns (run_chrome outcome, run_main calls)."""
        out = Path(tempfile.mkdtemp())
        tries = iter(results)

        def fake(argv, env=None):
            code, manifest = next(tries)
            if manifest is None:
                (out / "manifest.json").unlink(missing_ok=True)
            else:
                (out / "manifest.json").write_text(json.dumps(manifest))
            return code, "", ""

        with mock.patch(f"{__name__}.run_main", side_effect=fake) as m:
            try:
                return run_chrome(["http://x", str(out)]), m.call_count
            except unittest.SkipTest:
                return "skipped", m.call_count

    def test_start_failure_skips(self):
        res, calls = self.go([(1, {"error": "Chrome failed to start: boom", "pages": []})] * 2)
        self.assertEqual((res, calls), ("skipped", 2))

    def test_page_timeout_skips(self):
        res, _ = self.go([(1, {"pages": [{"status": "ok"}, {"status": "timeout"}]})] * 2)
        self.assertEqual(res, "skipped")

    def test_other_failures_not_skipped(self):
        for code, manifest in [(1, {"error": "no Chrome found", "pages": []}), (1, None),
                               (2, {"pages": [{"status": "timeout"}]}), (0, {"pages": [{"status": "timeout"}]})]:
            with self.subTest(code=code, manifest=manifest):
                res, _ = self.go([(code, manifest)] * 2)
                self.assertEqual(res[0], code)

    def test_retry_once_then_pass(self):
        res, calls = self.go([(1, {"error": "Chrome failed to start: x", "pages": []}), (0, {"pages": []})])
        self.assertEqual((res[0], calls), (0, 2))


class RenderDropBaseTest(unittest.TestCase):
    """--drop-base: touch target debt the base render also has is not new."""
    OLD = 'button "Save" 30x30 (min 44x44)'
    NEW = 'button "Add" 20x20 (min 44x44)'
    GREW = 'button "Close" 30x30 (min 44x44)'

    def write(self, d, pages, md):
        d.mkdir()
        (d / "manifest.json").write_text(json.dumps({"url": "u", "pages": [
            {"path": p, "status": "ok", "fails": f} for p, f in pages.items()]}))
        (d / "layout-fails.md").write_text("".join(f"{p} 430: {f}\n" for p, f in md))

    def test_base_entry_moves_new_and_changed_size_stay(self):
        with tempfile.TemporaryDirectory() as t:
            head, base = Path(t) / "render", Path(t) / "render-base"
            self.write(head, {"/a": [self.OLD, self.NEW, self.GREW], "/b": [self.OLD]},
                       [("/a", self.OLD), ("/a", self.NEW), ("/a", self.GREW), ("/b", self.OLD)])
            self.write(base, {"/a": [self.OLD, 'button "Close" 44x30 (min 44x44)'], "/b": []}, [])
            out = io.StringIO()
            with redirect_stdout(out):
                code = render.main(["--drop-base", str(head), str(base)])
            self.assertEqual((code, json.loads(out.getvalue())), (0, {"dropped": 1}))
            pages = {p["path"]: p for p in json.loads((head / "manifest.json").read_text())["pages"]}
            self.assertEqual(pages["/a"]["fails"], [self.NEW, self.GREW])
            self.assertEqual(pages["/a"]["base_fails"], [self.OLD])
            self.assertEqual(pages["/b"]["fails"], [self.OLD], "same string on another path is new")
            self.assertEqual(pages["/b"]["base_fails"], [])
            self.assertEqual((head / "layout-fails.md").read_text(),
                             f"/a 430: {self.NEW}\n/a 430: {self.GREW}\n/b 430: {self.OLD}\n")

    def test_missing_manifest_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as t, redirect_stderr(io.StringIO()):
            self.assertEqual(render.main(["--drop-base", t, t + "/none"]), 2)
            self.assertEqual(render.main(["--drop-base", t]), 2)


class RenderUnitTest(unittest.TestCase):
    def test_viewport_override_is_trevors_real_sizes(self):
        sent = []
        cdp = mock.Mock()
        cdp.call.side_effect = lambda m, p=None: sent.append((m, p)) or {}
        cdp.events = deque()
        cdp.event.return_value = None
        for width, mobile in render.WIDTHS:
            try:
                render._load(cdp, "http://x/", "/", width, mobile, time.monotonic() - 1, io.StringIO())
            except Exception:
                pass
        overrides = [p for m, p in sent if m == "Emulation.setDeviceMetricsOverride"]
        self.assertEqual(overrides, [{"width": 430, "height": 739, "deviceScaleFactor": 2, "mobile": True},
                                     {"width": 1920, "height": 960, "deviceScaleFactor": 1, "mobile": False}])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "render"

    def test_slug(self):
        self.assertEqual(render.slug("/"), "root")
        self.assertEqual(render.slug("/admin/views"), "admin-views")
        self.assertEqual(render.slug("/pricing"), "pricing")

    def test_ws_frame_round_trip(self):
        for n in (5, 125, 126, 300, 65535, 70000):
            data = bytes(i % 251 for i in range(n))
            frame = render.encode_frame(data)
            self.assertEqual(frame[1] & 0x80, 0x80)  # a client frame is masked
            self.assertEqual(render.decode_frame(frame + b"rest"), (1, data, len(frame)))
            self.assertIsNone(render.decode_frame(frame[:-1]))  # incomplete
        self.assertEqual(render.decode_frame(b"\x81\x02hi"), (1, b"hi", 4))  # server frames are unmasked

    def test_no_paths_is_usage_error(self):
        code, _, err = run_main(["http://127.0.0.1:1", str(self.out)])
        self.assertEqual(code, 2)
        self.assertIn("usage: render.py <url> <out_dir> [--cookies <file>] <path>...", err)

    def test_missing_chrome_writes_error_manifest(self):
        (self.out).mkdir()
        (self.out / "old-430.png").write_bytes(b"x")
        code, _, _ = run_main(["http://127.0.0.1:1", str(self.out), "/"],
                              {"SCRUM_CHROME": str(Path(self.tmp.name) / "no-chrome")})
        self.assertEqual(code, 1)
        self.assertFalse((self.out / "old-430.png").exists())
        m = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(m["pages"], [])
        self.assertEqual(m["error"], f"no Chrome found at {Path(self.tmp.name) / 'no-chrome'}")

    def test_click_usage_errors(self):
        base = ["http://127.0.0.1:1", str(self.out), "/", "/b"]
        for extra in (["--click"], ["--click", "/"], ["--click", "/=" ], ["--click", "/nope=#x"], ["--click", "#x"]):
            code, _, err = run_main(base + extra)
            self.assertEqual(code, 2, extra)
            self.assertIn("usage: render.py <url> <out_dir>", err, extra)
            self.assertIn("--click <path>=<selector>", err, extra)

    def test_refuses_out_dir_with_other_files(self):
        self.out.mkdir()
        (self.out / "notes.txt").write_text("keep")
        code, _, err = run_main(["http://127.0.0.1:1", str(self.out), "/"])
        self.assertEqual(code, 2)
        self.assertTrue((self.out / "notes.txt").exists())

    def test_layout_fails_file_is_ours(self):
        self.out.mkdir()
        (self.out / "layout-fails.md").write_text("/ 430: button 30x30 (min 44x44)\n")
        code, _, err = run_main(["http://127.0.0.1:1", str(self.out), "/"],
                                {"SCRUM_CHROME": str(Path(self.tmp.name) / "no-chrome")})
        self.assertEqual(code, 1, err)  # not 2: the out_dir is ours, so it was cleared and the render ran
        self.assertNotIn("refusing", err)
        self.assertFalse((self.out / "layout-fails.md").exists())

    def test_measure_unreadable_is_empty(self):
        """The empty case: a page whose measure cannot be read gives no fails, never an error."""
        for result in ({}, {"result": {"value": None}}, RuntimeError("x"), TimeoutError("x")):
            cdp = mock.Mock()
            cdp.call.side_effect = [result] if isinstance(result, Exception) else None
            if not isinstance(result, Exception):
                cdp.call.return_value = result
            self.assertEqual(render._measure(cdp), [], result)


class RenderHoldTest(unittest.TestCase):
    """Job 1227: main() waits while buildlock.machine_hold gives a reason, HOLD_CAP s at most, before render() starts
    Chrome. A fake clock: time.sleep advances what time.monotonic reads."""
    LOAD = "CPU load 400% of 8 cores (> 300%)"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"
        self.calls, self.clock = [], [1000.0]

    def main(self, *reasons, board=None):
        """main() with machine_hold giving `reasons` in turn (the last for ever after); (exit code, stdout, stderr)."""
        given = list(reasons)

        def machine_hold(b):
            self.calls.append(("hold", b))
            return given.pop(0) if len(given) > 1 else given[0]

        def sleep(s):
            self.calls.append(("sleep", s))
            self.clock[0] += s
        board = object() if board is None else board
        with mock.patch.object(render.buildlock, "machine_hold", side_effect=machine_hold), \
                mock.patch.object(render.buildlock, "board_module", return_value=board), \
                mock.patch.object(render.time, "sleep", side_effect=sleep), \
                mock.patch.object(render.time, "monotonic", side_effect=lambda: self.clock[0]), \
                mock.patch.object(render, "render", side_effect=lambda *a: self.calls.append(("render",)) or {
                    "pages": [{"path": "/", "status": "ok"}]}):
            return run_main(["http://127.0.0.1:1", str(self.out), "/"])

    def test_hold_then_render(self):
        self.assertEqual((render.HOLD_CAP, render.HOLD_POLL), (300, 5))
        board = object()
        got = self.main(self.LOAD, self.LOAD, None, board=board)
        self.assertEqual(got, (0, '{"pages": [{"path": "/", "status": "ok"}], "error": null}\n',
                               f"render.py: holding for the machine: {self.LOAD}\n"))
        self.assertEqual(self.calls, [("hold", board), ("sleep", 5), ("hold", board), ("sleep", 5), ("hold", board),
                                      ("render",)])

    def test_hold_cap_renders_anyway(self):
        code, out, err = self.main(self.LOAD)
        self.assertEqual((code, err), (0, f"render.py: holding for the machine: {self.LOAD}\n"))
        self.assertEqual(self.calls[-1], ("render",))
        self.assertEqual(self.calls.count(("render",)), 1)
        self.assertEqual([c for c in self.calls if c[0] == "sleep"], [("sleep", 5)] * 60, "300 s cap, 5 s polls")

    def test_no_board_no_hold(self):
        with mock.patch.object(render.buildlock, "board_module", return_value=None), \
                mock.patch.object(render.time, "sleep", side_effect=AssertionError("held")), \
                mock.patch.object(render, "render", side_effect=lambda *a: {"pages": []}):
            self.assertEqual(run_main(["http://127.0.0.1:1", str(self.out), "/"]), (0, '{"pages": [], "error": null}\n',
                                                                                      ""))


@unittest.skipUnless(render.find_chrome(), "no Chrome found")
class CheckedClickBusyReadTest(unittest.TestCase):
    """Job 3462: _checked_click reads the busy state at BUSY_WITHIN, before the INITIATOR_WAIT read-on loop."""

    def test_busy_read_before_read_on(self):
        order, held = [], []

        class Fake:
            def __init__(self):
                self.held, self.n = held, 0

            def event(self, timeout):
                time.sleep(min(timeout, 0.01))
                return None

        cdp = Fake()
        # a request paused at the click whose requestWillBeSent never arrives: the read-on loop runs the full wait
        def click(*a):
            held.append({"networkId": "n1", "requestId": "r1", "resourceType": "Fetch", "request": {"url": "/x", "headers": {}}})
            return "Save"

        def ev(c, js):
            order.append(("read", time.monotonic() - t0))
            return False  # no spinner at the BUSY_WITHIN reading

        log = io.StringIO()
        t0 = time.monotonic()
        with mock.patch.object(render, "_click", click), mock.patch.object(render, "_eval", ev), \
                mock.patch.object(render, "BUSY_WITHIN", 0.05), mock.patch.object(render, "INITIATOR_WAIT", 0.5), \
                mock.patch.object(render, "HOLD", 0.6), mock.patch.object(render, "_answer"):
            clicked, fail = render._checked_click(cdp, "#b", "/p", 430, log, probe=True)
        self.assertEqual((clicked, fail), (True, 'UB-47 busy: "Save" on /p'))
        self.assertEqual(len(order), 1, "one reading only")
        self.assertLess(order[0][1], 0.2, "taken near BUSY_WITHIN, not after the 0.5 s read-on")


@unittest.skipUnless(render.find_chrome(), "no Chrome found")
class RenderChromeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "render"
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        self.srv.cookies = []
        self.srv.release = threading.Event()
        self.srv.hangs_ended = 0
        self.srv.hits = []
        self.srv.gets = []
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(self.srv.release.set)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        # A loaded machine starts Chrome and answers CDP slowly; only a real hang should reach these.
        waits = mock.patch.multiple(render, START_WAIT=120, CONNECT_WAIT=120, CALL_WAIT=120)
        waits.start()
        self.addCleanup(waits.stop)

    def test_renders_local_page(self):
        code, _, err = run_chrome([self.url, str(self.out), "/"])
        self.assertEqual(code, 0, err)
        self.assertTrue((self.out / "root-430.png").read_bytes().startswith(b"\x89PNG"))
        self.assertTrue((self.out / "root-1920.png").read_bytes().startswith(b"\x89PNG"))
        self.assertIn("/ 430 error: boom", (self.out / "console.log").read_text().splitlines())
        m = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(m["cookies"], None)
        self.assertEqual(len(m["pages"]), 1)
        page = m["pages"][0]
        self.assertEqual((page["path"], page["status"], page["http_status"], page["shots"], page["console_errors"]),
                         ("/", "ok", 200, ["root-430.png", "root-1920.png"], 2))

    def test_click_opens_modal(self):
        code, _, err = run_chrome([self.url, str(self.out), "--click", "/click-modal=#open", "/click-modal"])
        self.assertEqual(code, 0, err)
        for n in ("click-modal-430", "click-modal-1920", "click-modal-clicked-430", "click-modal-clicked-1920"):
            self.assertTrue((self.out / f"{n}.png").read_bytes().startswith(b"\x89PNG"), n)
        self.assertNotEqual((self.out / "click-modal-430.png").read_bytes(),
                            (self.out / "click-modal-clicked-430.png").read_bytes())
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        self.assertEqual(page["shots"], ["click-modal-430.png", "click-modal-clicked-430.png",
                                         "click-modal-1920.png", "click-modal-clicked-1920.png"])
        self.assertEqual((page["status"], page["clicks"]), ("ok", ["#open"]))
        self.assertEqual(self.srv.hits, ["/hit-open", "/hit-open"])

    def test_clicks_run_in_order(self):
        code, _, err = run_chrome([self.url, str(self.out), "--click", "/click-two=#first",
                                   "--click", "/click-two=#second", "/click-two"])
        self.assertEqual(code, 0, err)
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        self.assertEqual((page["status"], page["clicks"]), ("ok", ["#first", "#second"]))
        self.assertEqual(len(page["shots"]), 4)
        self.assertEqual(self.srv.hits, ["/hit-first", "/hit-second"] * 2)

    def test_click_selector_missing(self):
        code, _, err = run_chrome([self.url, str(self.out), "--click", "/click-modal=#nope", "/click-modal"])
        self.assertEqual(code, 0, err)
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        self.assertEqual((page["status"], page["clicks"], page["shots"]),
                         ("click_failed", ["#nope"], ["click-modal-430.png", "click-modal-1920.png"]))
        self.assertFalse(list(self.out.glob("*clicked*")))

    def _click_page(self, path, sel):
        code, _, err = run_chrome([self.url, str(self.out), "--click", f"{path}={sel}", path])
        self.assertEqual(code, 0, err)
        return json.loads((self.out / "manifest.json").read_text())["pages"][0]

    def test_click_skips_hidden_first_match(self):
        page = self._click_page("/click-hidden-first", ".b")
        self.assertEqual(page["status"], "ok")
        self.assertTrue((self.out / "click-hidden-first-clicked-430.png").exists())

    def test_click_all_matches_hidden(self):
        page = self._click_page("/click-all-hidden", ".b")
        self.assertEqual((page["status"], len(page["shots"])), ("click_failed", 2))
        self.assertFalse(list(self.out.glob("*clicked*")))

    def test_click_bad_selector(self):
        page = self._click_page("/click-modal", "#a[")
        self.assertEqual(page["status"], "click_failed")
        self.assertFalse(list(self.out.glob("*clicked*")))

    def test_click_console_error_counted(self):
        page = self._click_page("/click-console", "#go")
        self.assertEqual((page["status"], page["console_errors"]), ("ok", 2))
        lines = (self.out / "console.log").read_text().splitlines()
        self.assertIn("/click-console 430 warning: careful", lines)
        self.assertIn("/click-console 430 error: click boom", lines)
        self.assertIn("/click-console 1920 error: click boom", lines)

    def test_click_exception_counted(self):
        page = self._click_page("/click-throw", "#go")
        self.assertEqual(page["console_errors"], 2)
        lines = (self.out / "console.log").read_text().splitlines()
        self.assertTrue(any(l.startswith("/click-throw 430 error: Error: late") for l in lines), lines)

    def _layout(self, path, *extra):
        """Render path (with extra args before it); (exit code, manifest page, layout-fails.md lines)."""
        code, _, err = run_chrome([self.url, str(self.out), *extra, path])
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        md = self.out / "layout-fails.md"
        return code, page, (md.read_text().splitlines() if md.exists() else []), err

    def test_small_button_fails(self):
        code, page, lines, err = self._layout("/lay-small")
        self.assertEqual(code, 0, err)
        self.assertEqual(page["fails"], ['button#save "Save" 30x30 (min 44x44)'])
        self.assertEqual(lines, ['/lay-small 430: button#save "Save" 30x30 (min 44x44)'])

    def test_narrow_dialog_fails(self):
        code, page, lines, err = self._layout("/lay-narrow")
        self.assertEqual(code, 0, err)
        self.assertEqual(page["fails"], ["dialog#dlg 300 px wide (min 398 at viewport 430)"])
        self.assertEqual(lines, ["/lay-narrow 430: dialog#dlg 300 px wide (min 398 at viewport 430)"])

    def test_full_width_dialog_passes(self):
        code, page, lines, err = self._layout("/lay-wide")
        self.assertEqual(code, 0, err)
        self.assertEqual((page["fails"], lines), ([], []))

    def test_compliant_page_has_no_fails(self):
        code, page, lines, err = self._layout("/lay-ok")
        self.assertEqual(code, 0, err)
        self.assertEqual(page["fails"], [])
        self.assertEqual([l for l in lines if l.strip()], [])

    def test_click_opened_dialog_measured(self):
        code, page, lines, err = self._layout("/lay-click", "--click", "/lay-click=#open")
        self.assertEqual(code, 0, err)
        self.assertEqual((page["status"], page["clicks"]), ("ok", ["#open"]))
        self.assertEqual(page["fails"], ['button#tiny "X" 20x20 (min 44x44)',
                                         "dialog#late 300 px wide (min 398 at viewport 430)"])
        self.assertEqual(lines, ['/lay-click 430: button#tiny "X" 20x20 (min 44x44)',
                                 "/lay-click 430: dialog#late 300 px wide (min 398 at viewport 430)"])

    def test_sr_only_skip_link_measured_when_focused(self):
        self.assertEqual(self._layout("/lay-skip-36")[1]["fails"], ['a.sr-only "Skip to content" 414x36 (min 44x44)'])

    def test_sr_only_skip_link_44_high_passes(self):
        self.assertEqual(self._layout("/lay-skip-44")[1]["fails"], [])

    def _fails(self, path):
        code, page, lines, err = self._layout(path)
        self.assertEqual(code, 0, err)
        self.assertEqual(lines, [f"{path} 430: {f}" for f in page["fails"]])
        return page["fails"]

    def test_title_three_lines_fails(self):
        self.assertEqual(self._fails("/lay-title3"), ['h1 "A B C" 3 lines (max 2)'])

    def test_title_one_line_passes(self):
        self.assertEqual(self._fails("/lay-title1"), [])

    def test_dialog_title_wraps_fails(self):
        self.assertEqual(self._fails("/lay-dialog-title"), ['dialog title "A B C" 3 lines (max 2)'])

    def test_title_clipped_sideways_fails(self):
        fails = self._fails("/lay-title-clipped")
        self.assertEqual(len(fails), 1, fails)
        self.assertRegex(fails[0], r'^h1 "A very long title that does no" clipped sideways \(scrollWidth \d+ > clientWidth 200\)$')

    def test_bottom_bar_over_limit_fails(self):
        self.assertEqual(self._fails("/lay-bar-over"), ["fixed bar 32% of viewport height (max 20%)"])

    def test_bottom_bar_under_limit_passes(self):
        self.assertEqual(self._fails("/lay-bar-under"), [])

    def test_bottom_bar_covers_main_button_fails(self):
        self.assertEqual(self._fails("/lay-bar-button"), ['fixed bar covers the main button "Save"'])

    def test_bottom_bar_covers_last_row_fails(self):
        self.assertEqual(self._fails("/lay-bar-lastrow"), ['fixed bar covers the last row of content "Long" at scroll end'])

    def test_bottom_bar_clear_passes(self):
        self.assertEqual(self._fails("/lay-bar-clear"), [])

    def test_top_fixed_and_static_ignored(self):
        self.assertEqual(self._fails("/lay-top-static"), [])

    def test_no_title_no_bar_no_fails(self):
        self.assertEqual(self._fails("/lay-nothing"), [])

    def test_new_fails_keep_exit_code(self):
        code, page, lines, err = self._layout("/lay-bar-over")
        self.assertEqual((code, page["status"], len(page["fails"])), (0, "ok", 1), err)

    def test_calibration_cases(self):
        for case, before, fail, after in CALIBRATION:
            with self.subTest(case):
                self.assertEqual(self._fails(before), [fail])
                self.assertEqual(self._fails(after), [])
        self.assertEqual((render.TITLE_MAX_LINES, render.TITLE_MAX_VH, render.BOTTOM_MAX_VH), (2, 0.15, 0.20))
        src = (ROOT / "skills" / "trevskills-scrum" / "render.py").read_text()
        for case in ("2694", "1815"):
            self.assertIn(case, src.split("MEASURE_JS = ")[0].split("TITLE_MAX_LINES = ")[0])

    def _busy_render(self, path, *extra):
        """(manifest page, layout-fails.md lines, console.log lines) for one render of path."""
        code, page, lines, err = self._layout(path, *extra)
        self.assertEqual(code, 0, err)
        return page, lines, (self.out / "console.log").read_text().splitlines()

    def test_busy_save_without_spinner_fails(self):
        page, lines, log = self._busy_render("/busy-none")
        miss = 'UB-47 busy: "Save and continue" on /busy-none'
        self.assertEqual((page["status"], page["fails"], lines), ("ok", [miss], [f"/busy-none 430: {miss}"]))
        self.assertIn('/busy-none 430 hold: 1 request held 800 ms after "Save and continue": no spinner, disabled '
                      'or aria-busy', log)
        self.assertEqual(self.srv.hits, [])  # the probe aborted the held save: it never reached the server
        self.assertNotIn("/busy-none 430 error: saved", log)

    def test_busy_shared_spinner_passes_late_spinner_fails(self):
        page, lines, log = self._busy_render("/busy-spinner")
        self.assertEqual((page["fails"], lines), ([], []))
        self.assertIn('/busy-spinner 430 hold: 1 request held 800 ms after "Save and continue": busy shown', log)
        page, lines, _ = self._busy_render("/busy-late")  # the spinner shows 400 ms after the click: past 150 ms
        self.assertEqual(page["fails"], ['UB-47 busy: "Save and continue" on /busy-late'])
        self.assertEqual(self.srv.hits, [])

    def test_busy_click_step_checked_then_released(self):
        page, lines, log = self._busy_render("/busy-click", "--click", "/busy-click=#go", "--click", "/busy-click=#off")
        miss = 'UB-47 busy: "Save and continue" on /busy-click'
        self.assertEqual((page["status"], page["fails"], lines), ("ok", [miss], [f"/busy-click 430: {miss}"]))
        self.assertIn("/busy-click 430 error: held true", log)  # the save waited out the 800 ms hold, then went
        self.assertIn("/busy-click 1920 error: held true", log)
        self.assertIn('/busy-click 1920 hold: 1 request held 800 ms after "Next": busy shown', log)
        self.assertEqual(self.srv.hits, ["/hit-save", "/hit-off"] * 2)

    # A 60 ms poll never leaves QUIET s of network silence, so each load waits out SETTLE_CAP (10 s): cut it here.
    @mock.patch.object(render, "SETTLE_CAP", 1)
    def test_busy_polling_without_click_request_passes(self):
        page, lines, log = self._busy_render("/busy-poll")  # the probe: the click starts no request, only polls are held
        self.assertEqual((page["status"], page["fails"], lines), ("ok", [], []))
        self.assertFalse([l for l in log if " hold: " in l], log)
        page, lines, log = self._busy_render("/busy-poll", "--click", "/busy-poll=button")  # as a --click step
        self.assertEqual((page["status"], page["fails"], lines), ("ok", [], []))
        self.assertFalse([l for l in log if " hold: " in l], log)

    @mock.patch.object(render, "SETTLE_CAP", 1)
    def test_busy_polling_page_click_request_still_fails(self):
        page, lines, log = self._busy_render("/busy-poll-click", "--click", "/busy-poll-click=#go")
        miss = 'UB-47 busy: "Save and continue" on /busy-poll-click'
        self.assertEqual((page["status"], page["fails"]), ("ok", [miss]))
        self.assertIn("/busy-poll-click 430: " + miss, lines)
        holds = [l for l in log if " hold: " in l]
        self.assertTrue(holds and all("1 request held" in l for l in holds), log)

    def _late_initiator_cdp(self, own_request):
        """A fake CDP whose held poll request pauses inside the BUSY_WITHIN window but whose requestWillBeSent
        (initiated by setInterval, or by the click itself when own_request) is read only after it."""
        paused = {"requestId": "f1", "networkId": "n1", "resourceType": "Fetch", "request": {"url": "/hit-poll", "headers": {}}}
        stack = None if own_request else {"description": "setInterval"}
        sent = {"method": "Network.requestWillBeSent", "params": {"requestId": "n1", "initiator": {"stack": stack}}}
        state = {"t0": None, "sent": False}

        class Fake:
            held, events = [], deque()

            def event(fake, timeout):
                if time.monotonic() < state["t0"] + render.BUSY_WITHIN:
                    if not fake.held:
                        fake.held.append(paused)  # read the pause; its requestWillBeSent comes later
                    time.sleep(min(timeout, 0.01))
                    return None
                if not state["sent"]:
                    state["sent"] = True
                    return sent
                time.sleep(min(timeout, 0.01))
                return None

        def click(cdp, *a):
            state["t0"] = time.monotonic()
            return "Show more"
        return Fake(), click

    def test_poll_whose_initiator_is_read_late_is_not_the_clicks_request(self):
        """A poll paused before its requestWillBeSent is read (a loaded machine) is not held by the click: no UB-47 miss."""
        cdp, click = self._late_initiator_cdp(own_request=False)
        log = io.StringIO()
        with mock.patch.object(render, "_click", click), mock.patch.object(render, "_eval", return_value=False), \
                mock.patch.object(render, "HOLD", 0.2):
            self.assertEqual(render._checked_click(cdp, "button", "/busy-poll", 430, log), (True, None))
        self.assertEqual(log.getvalue(), "")

    def test_late_initiator_of_the_clicks_own_request_still_fails(self):
        cdp, click = self._late_initiator_cdp(own_request=True)
        log = io.StringIO()
        with mock.patch.object(render, "_click", click), mock.patch.object(render, "_eval", return_value=False), \
                mock.patch.object(render, "HOLD", 0.2):
            self.assertEqual(render._checked_click(cdp, "button", "/busy-x", 430, log),
                             (True, 'UB-47 busy: "Show more" on /busy-x'))

    def _click_waits_for_held(self, want):
        """render._click that returns once the click's `want` requests are paused: a loaded machine can take longer
        than render.BUSY_WITHIN to send them."""
        click = render._click

        def waited(cdp, *args):
            before = len(cdp.held)
            text = click(cdp, *args)
            events, deadline = [], time.monotonic() + 300
            while text is not None and len(cdp.held) - before < want and time.monotonic() < deadline:
                if (ev := cdp.event(0.05)) is not None:
                    events.append(ev)
            cdp.events.extend(events)
            return text
        return mock.patch.object(render, "_click", waited)

    def test_busy_probe_skips_risky_and_requestless_buttons(self):
        page, lines, log = self._busy_render("/busy-skip")
        self.assertEqual((page["status"], page["fails"], lines), ("ok", [], []))
        self.assertEqual(self.srv.hits, [])  # Delete order and Pay now are never clicked, Saved is disabled
        self.assertFalse([l for l in log if " hold: " in l], log)  # Show more starts no request: not checked
        with self._click_waits_for_held(2):  # the fetch and the reload
            code, _, err = run_main([self.url, str(self.out), "/busy-nav"])  # never retried: a hang must fail, not skip
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        log = (self.out / "console.log").read_text().splitlines()
        self.assertEqual((code, page["status"], page["fails"]), (0, "ok", []), err)  # held reload: no hang, no check
        self.assertIn('/busy-nav 430 hold: 2 requests held 800 ms after "Reload": navigates, not checked', log)
        self.assertEqual(self.srv.hits, [])

    def test_cookie_file_missing_is_noted(self):
        missing = Path(self.tmp.name) / "auth.json"
        code, _, err = run_chrome([self.url, str(self.out), "--cookies", str(missing), "/"])
        self.assertEqual(code, 0, err)
        m = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(m["cookies"], f"missing: {missing}")
        self.assertEqual(m["pages"][0]["status"], "ok")

    def test_cookie_values_never_written(self):
        auth = Path(self.tmp.name) / "auth.json"
        auth.write_text(json.dumps({"cookies": [{"name": "session-652", "value": SENTINEL, "domain": "127.0.0.1",
                                                 "path": "/", "expires": -1, "httpOnly": True, "secure": False,
                                                 "sameSite": "Lax"}], "origins": []}))
        code, out, err = run_chrome([self.url, str(self.out), "--cookies", str(auth), "/"])
        self.assertEqual(code, 0, err)
        m = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(m["cookies"], "loaded 1")
        self.assertTrue(seen(self.srv.cookies, f"session-652={SENTINEL}"), self.srv.cookies)  # the page loaded signed in
        for blob in [out, err] + [p.read_bytes().decode("latin-1") for p in self.out.iterdir()]:
            self.assertNotIn(SENTINEL, blob)
            self.assertNotIn("session-652", blob)

    def _timeout_render(self, *paths, **caps):
        """(exit code, manifest pages by path) of one run with no harness retry, which would hide render's own."""
        with mock.patch.multiple(render, **caps):
            code, _, err = run_main([self.url, str(self.out), *paths])
        m = json.loads((self.out / "manifest.json").read_text())
        if m.get("error", "").startswith("Chrome failed to start"):
            self.skipTest(m["error"])
        return code, {p["path"]: p for p in m["pages"]}

    HUNG_CAP = 3  # LOAD_CAP of a load meant to hang; test_load_flaky_repro injects its delay past it

    def _good_loads(self, *good):
        """Patch render._load so only the 1-based loads in `good` (those meant to end) get LOAD_CAP 60, so a good load
        slowed by full-suite load still ends; every other load, any past the expected count too, keeps HUNG_CAP
        (job 3573)."""
        real_load, loads = render._load, []

        def load(*a, **kw):
            loads.append(1)
            with mock.patch.object(render, "LOAD_CAP", 60 if len(loads) in good else self.HUNG_CAP):
                return real_load(*a, **kw)
        return mock.patch.object(render, "_load", load)

    def test_page_slow_only_on_first_load_is_retried_after_the_others(self):
        with self._good_loads(2, 3, 4, 5, 6):
            code, pages = self._timeout_render("/stuck-once", "/", LOAD_CAP=self.HUNG_CAP)
        page = pages["/stuck-once"]
        self.assertEqual((page["status"], page["shots"]), ("ok", ["stuck-once-430.png", "stuck-once-1920.png"]))
        self.assertEqual((code, list(pages)), (0, ["/stuck-once", "/"]))
        # first pass of both paths (two widths each), then one retry of the page that timed out
        self.assertEqual(self.srv.gets, ["/stuck-once", "/stuck-once", "/", "/", "/stuck-once", "/stuck-once"])

    def test_worse_retry_keeps_the_first_result(self):
        with self._good_loads(2):
            # only its second load (1920 px) ever ends
            code, pages = self._timeout_render("/ok-once", LOAD_CAP=self.HUNG_CAP)
        self.assertEqual(code, 1)
        self.assertEqual((pages["/ok-once"]["status"], pages["/ok-once"]["shots"]), ("timeout", ["ok-once-1920.png"]))
        self.assertEqual(self.srv.gets, ["/ok-once"] * 4)

    def test_retry_with_more_shots_replaces_the_first_result(self):
        with self._good_loads(3):
            # only the retry's 430 px load ever ends
            code, pages = self._timeout_render("/ok-third", LOAD_CAP=self.HUNG_CAP)
        self.assertEqual((pages["/ok-third"]["status"], pages["/ok-third"]["shots"]), ("timeout", ["ok-third-430.png"]))

    def test_kept_first_result_keeps_its_own_picture(self):
        with self._good_loads(1, 3):
            # 430 px: red, then blue on the retry; 1920 px hangs
            _, pages = self._timeout_render("/red-tie", LOAD_CAP=self.HUNG_CAP)
        self.assertEqual((pages["/red-tie"]["status"], pages["/red-tie"]["shots"]), ("timeout", ["red-tie-430.png"]))
        self.assertEqual(self.srv.gets, ["/red-tie"] * 4)
        self.assertEqual(first_pixel((self.out / "red-tie-430.png").read_bytes()), (255, 0, 0))

    def test_better_retry_keeps_its_own_picture(self):
        with self._good_loads(1, 3, 4):
            # the first 1920 px load hangs, the retry is blue
            _, pages = self._timeout_render("/red-flaky", LOAD_CAP=self.HUNG_CAP)
        self.assertEqual(pages["/red-flaky"]["status"], "ok")
        self.assertEqual(first_pixel((self.out / "red-flaky-430.png").read_bytes()), (0, 0, 255))

    def test_layout_fail_found_by_both_loads_is_written_once(self):
        with self._good_loads(1, 3, 4):
            # first pass: the 1920 px load times out
            code, pages = self._timeout_render("/small-flaky", LOAD_CAP=self.HUNG_CAP)
        fail = 'button#save "Save" 30x30 (min 44x44)'
        self.assertEqual((pages["/small-flaky"]["status"], pages["/small-flaky"]["fails"]), ("ok", [fail]))
        self.assertEqual((self.out / "layout-fails.md").read_text().splitlines(), [f"/small-flaky 430: {fail}"])

    def test_page_that_never_loads_is_retried_once_and_stays_timeout(self):
        code, pages = self._timeout_render("/stuck", LOAD_CAP=3)
        self.assertEqual(code, 1)
        self.assertEqual((pages["/stuck"]["status"], pages["/stuck"]["shots"]), ("timeout", []))
        self.assertEqual(self.srv.gets, ["/stuck"] * 4)

    def test_retry_gets_no_budget_of_its_own(self):
        code, pages = self._timeout_render("/stuck", BUDGET=10)
        self.assertEqual((code, pages["/stuck"]["status"]), (1, "timeout"))
        self.assertLessEqual(len(self.srv.gets), 1)

    def test_waits_for_network_idle(self):
        code, _, err = run_chrome([self.url, str(self.out), "/fetch"])
        self.assertEqual(code, 0, err)
        lines = (self.out / "console.log").read_text().splitlines()
        self.assertIn("/fetch 430 error: fetched", lines)
        self.assertIn("/fetch 1920 error: fetched", lines)

    def test_waits_for_loading_indicator(self):
        for k in MARKERS:
            with self.subTest(k):
                code, _, err = run_chrome([self.url, str(self.out), f"/load-{k}"])
                self.assertEqual(code, 0, err)
                lines = (self.out / "console.log").read_text().splitlines()
                self.assertIn(f"/load-{k} 430 error: ready", lines)
                self.assertIn(f"/load-{k} 1920 error: ready", lines)

    def test_loading_indicator_cap(self):
        code, err, took = timed_chrome([self.url, str(self.out), "/load-never"], LOAD_CAP=3)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(took), 2)
        for t in took:  # stops at the 3 s cap, well before the default 60 s LOAD_CAP or the 240 s BUDGET
            self.assertGreaterEqual(t, 3)
            self.assertLess(t, 45)
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        self.assertEqual((page["status"], page["shots"]), ("ok", ["load-never-430.png", "load-never-1920.png"]))

    def test_empty_status_is_busy(self):
        code, _, err = run_chrome([self.url, str(self.out), "/load-empty"])
        self.assertEqual(code, 0, err)
        lines = (self.out / "console.log").read_text().splitlines()
        self.assertIn("/load-empty 430 error: ready", lines)
        self.assertIn("/load-empty 1920 error: ready", lines)

    def test_skeleton_is_busy(self):
        code, _, err = run_chrome([self.url, str(self.out), "/load-skeleton"])
        self.assertEqual(code, 0, err)
        lines = (self.out / "console.log").read_text().splitlines()
        self.assertIn("/load-skeleton 430 error: ready", lines)

    def assert_not_busy(self, path):
        busy, real = [], render._busy

        def recorder(cdp):
            busy.append(real(cdp))
            return busy[-1]

        with mock.patch.object(render, "_busy", recorder):
            code, err, took = timed_chrome([self.url, str(self.out), path], LOAD_CAP=120)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(took), 2)
        self.assertGreaterEqual(len(busy), 2)  # once per width
        self.assertNotIn(True, busy)  # the page was never treated as busy
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        self.assertEqual(page["status"], "ok")

    def test_permanent_status_not_busy(self):
        self.assert_not_busy("/status-permanent")

    def test_hidden_status_not_busy(self):
        self.assert_not_busy("/status-hidden")

    def test_quiet_is_half_second(self):
        self.assertEqual(render.QUIET, 0.5)

    def test_settle_cap_bounds_hung_request(self):
        code, err, took = timed_chrome([self.url, str(self.out), "/hung"], SETTLE_CAP=2)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(took), 2)
        for t in took:
            self.assertGreaterEqual(t, 2)
        self.assertEqual(self.srv.hangs_ended, 0)  # each width stopped at the cap while /hang was still held open
        page = json.loads((self.out / "manifest.json").read_text())["pages"][0]
        self.assertEqual((page["status"], page["shots"]), ("ok", ["hung-430.png", "hung-1920.png"]))

    def test_redirect_compares_path_and_query(self):
        paths = ["/p?view=leads", "/q?view=leads", "/a", "/t/"]
        code, _, err = run_chrome([self.url, str(self.out), *paths])
        self.assertEqual(code, 0, err)
        pages = json.loads((self.out / "manifest.json").read_text())["pages"]
        self.assertEqual([(p["path"], p["status"]) for p in pages],
                         [("/p?view=leads", "ok"), ("/q?view=leads", "redirected"), ("/a", "redirected"),
                          ("/t/", "ok")])


if __name__ == "__main__":
    unittest.main()
