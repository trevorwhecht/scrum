#!/usr/bin/env python3
"""The shared review render (lanes/review.md step 2): load each changed page once in headless Chrome and save what
scrum-review-ui and scrum-review-ux read instead of loading it themselves.

  python3 render.py <url> <out_dir> [--cookies <file>] <path>... [--click <path>=<selector>]...
  python3 render.py --reap
  python3 render.py --drop-base <render_dir> <render_base_dir>

For each path: <slug>-430.png (430x739 CSS px, device scale 2, so 860 px wide) and <slug>-1920.png (1920x960, scale 1): Trevor's iPhone 15 Pro Max and desktop, console errors and warnings appended
to out_dir/console.log as `<path> <width> <level>: <text>`, and out_dir/manifest.json
{"url", "cookies", "pages": [{"path", "final_url", "http_status", "status", "shots", "console_errors", "fails"}]}.
At 430 px, after the load settles and again after a --click sequence, every visible button, a[href], input (not
hidden), select and [role=dialog] is measured: a control under 44 px wide or tall (an inline a excepted) or a dialog
narrower than innerWidth - 32 is a FAIL string like `button "Save" 30x30 (min 44x44)`. Two more measurements (job 2374): a
page h1 or dialog title that wraps past TITLE_MAX_LINES, takes over TITLE_MAX_VH of the viewport height or is clipped
sideways (`h1 "Order" 4 lines (max 2)`), and the fixed/sticky bar(s) at the bottom of the viewport taking over
BOTTOM_MAX_VH of its height or covering the main button or the last row of content (`fixed bar 31% of viewport height
(max 20%)`). Each FAIL string is kept once in the page's
"fails" and written to out_dir/layout-fails.md as `<path> <width>: <string>`; a FAIL never changes the exit code.
Busy check (UB-47, job 2375): each --click step, and at 430 px each enabled button in a dialog or form (a probe, last
at that width), is clicked with its fetch/XHR requests held HOLD s; a click that started a request (not one started
before it or by a timer) and did not navigate
must show, BUSY_WITHIN s after it, a spinner in the button, disabled or aria-busy, else it FAILs as
`UB-47 busy: "<button text>" on <path>`, and a `<path> <width> hold:` line goes to console.log. A probe never clicks a
button reading as delete, remove, send, pay or charge, also holds navigations, and aborts what it held (never submits).
--click <path>=<selector> (repeatable, CSS only, the path is one of the paths): after that page has loaded and settled
at a width, click each selector given for it in order (the first visible match), let the page settle again and save
<slug>-clicked-<width>.png as well; the manifest page gets "clicks": [<selector>...]. A selector that matches no visible
element sets the page status to click_failed and saves no clicked shot there (exit code unchanged).
--cookies loads a Playwright storageState file's cookies first; no cookie name or value is ever written out.
A page with status timeout is loaded once more after the other pages, inside the same BUDGET, and the better of the
two results is kept (status first, then more shots); console.log keeps the lines of both loads.
Exit 0 when every page is ok, redirected or http_error; 1 on a timeout or when Chrome cannot run (manifest "error");
2 on a usage error. Every render first reaps (reap()) each scrum-render Chrome whose render.py is gone (ppid 1) and
its temp dir; --reap does only that, prints {"reaped": [<pids>]} and exits 0.
--drop-base (the review's Shared base render): in render_dir/manifest.json each page's "fails" entry that the base
manifest lists for the same path (same string, so a changed size stays) moves to the page's "base_fails", and
layout-fails.md is rewritten without those lines. Prints {"dropped": <count>}; exit 0, or 2 on a missing manifest.
Images from https://res.cloudinary.com/ are kept on disk (cache_dir(): SCRUM_CLOUDINARY_CACHE, else
~/.claude/trevskills-scrum/cloudinary-cache), keyed by the sha1 of the URL like the app's e2e/helpers/cloudinaryCache.ts, so a
sweep downloads each mockup once; only a 200 is stored, never expired (a re-upload has a new /v<n>/ URL).
Stdlib only: Chrome DevTools Protocol over a small websocket client."""
import base64, glob, hashlib, json, os, re, select, shutil, signal, socket, struct, subprocess, sys, tempfile, time
import urllib.request
from collections import deque
from pathlib import Path
from urllib.parse import urlparse

import buildlock  # a sibling: machine_hold and board_module for main()'s hold before Chrome starts (job 1227)

USAGE = ("usage: render.py <url> <out_dir> [--cookies <file>] <path>... [--click <path>=<selector>]...\n"
         "       render.py --reap\n       render.py --drop-base <render_dir> <render_base_dir>")
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTHS = ((430, True), (1920, False))
HEIGHT = {430: 739, 1920: 960}  # CSS px viewport height per width
SCALE = {430: 2, 1920: 1}  # deviceScaleFactor per width; a CSS px rect times this is the screenshot's pixels
START_WAIT = 20  # seconds for a launched Chrome to list its DevTools page
CONNECT_WAIT = 10  # seconds to connect the CDP websocket
CALL_WAIT = 30  # seconds for a CDP call that passes no timeout
LOAD_CAP = 60  # seconds per page load
BUDGET = 240  # seconds for the whole run, counted after main()'s hold (HOLD_CAP): both fit the 600 s Bash timeout
#              of lanes/review.md's and lanes/uisweep.md's render steps
HOLD_CAP = 300  # seconds main() waits at most while buildlock.machine_hold gives a reason, then renders anyway
HOLD_POLL = 5  # seconds between machine_hold reads while holding
QUIET = 0.5  # seconds with no request in flight, started or finished, before a loaded page is shot
SETTLE_CAP = 10  # seconds after the load event at most, so a request that never ends cannot stall the run
OUR_FILES = ("manifest.json", "console.log", "layout-fails.md")
CLOUDINARY = "https://res.cloudinary.com/"
CACHE_PATTERNS = [{"urlPattern": CLOUDINARY + "*", "requestStage": "Request"}]
# UB-47 busy check (job 2375): a click's fetch/XHR requests are held HOLD s; by BUSY_WITHIN s after the click the
# clicked button must show a spinner, be disabled or be aria-busy. PROBE_MAX dialog/form buttons are probed per page.
HOLD, BUSY_WITHIN, PROBE_MAX = 0.8, 0.15, 8
INITIATOR_WAIT = 2.0  # s after a click that _checked_click reads on for a held request's requestWillBeSent
HOLD_KINDS = ("Fetch", "XHR", "Document")  # Document only while probing (_hold(nav=True)): a probe never navigates
COOKIE_KEYS = ("name", "value", "url", "domain", "path", "secure", "httpOnly", "sameSite", "expires")


def find_chrome() -> str | None:
    """SCRUM_CHROME when set (None when it is not an executable), else Chrome.app, else the first Playwright chromium."""
    if (env := os.environ.get("SCRUM_CHROME")) is not None:
        return env if os.access(env, os.X_OK) else None
    if os.access(MAC_CHROME, os.X_OK):
        return MAC_CHROME
    root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "/opt/pw-browsers"
    return next(iter(sorted(glob.glob(f"{root}/chromium-*/chrome-linux/chrome"))), None)


def slug(path: str) -> str:
    """`root` for /, else the path with / turned into - and the leading - dropped."""
    return "root" if path == "/" else path.replace("/", "-").removeprefix("-")


# --- websocket client (RFC 6455): masked client frames, enough for one CDP connection.
def encode_frame(data: bytes, opcode: int = 1, mask: bool = True) -> bytes:
    n = len(data)
    head = bytes([0x80 | opcode])
    bit = 0x80 if mask else 0
    head += bytes([bit | n]) if n < 126 else bytes([bit | 126]) + struct.pack(">H", n) if n < 65536 else \
        bytes([bit | 127]) + struct.pack(">Q", n)
    if not mask:
        return head + data
    key = os.urandom(4)
    return head + key + bytes(b ^ key[i % 4] for i, b in enumerate(data))


def decode_frame(buf: bytes):
    """(opcode, payload, bytes used) for the first whole frame in buf, else None."""
    if len(buf) < 2:
        return None
    opcode, n, pos = buf[0] & 0x0F, buf[1] & 0x7F, 2
    if n == 126:
        if len(buf) < 4:
            return None
        n, pos = struct.unpack(">H", buf[2:4])[0], 4
    elif n == 127:
        if len(buf) < 10:
            return None
        n, pos = struct.unpack(">Q", buf[2:10])[0], 10
    key = None
    if buf[1] & 0x80:
        if len(buf) < pos + 4:
            return None
        key, pos = buf[pos:pos + 4], pos + 4
    if len(buf) < pos + n:
        return None
    data = buf[pos:pos + n]
    if key:
        data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
    return opcode, data, pos + n


class WebSocket:
    def __init__(self, url: str):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=CONNECT_WAIT)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {u.path or '/'} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            if not (chunk := self.sock.recv(4096)):
                raise OSError("websocket handshake closed")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise OSError("websocket handshake refused")

    def send(self, text: str):
        self.sock.sendall(encode_frame(text.encode()))

    def recv(self, timeout: float) -> str | None:
        """The next text message, or None when none arrives within timeout."""
        deadline, parts = time.monotonic() + timeout, []
        while True:
            if (f := decode_frame(self.buf)) is None:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([self.sock], [], [], left)[0]:
                    return None
                if not (chunk := self.sock.recv(1 << 16)):
                    raise OSError("websocket closed")
                self.buf += chunk
                continue
            opcode, data, used = f
            fin = self.buf[0] & 0x80
            self.buf = self.buf[used:]
            if opcode == 9:
                self.sock.sendall(encode_frame(data, 10))
            elif opcode == 8:
                raise OSError("websocket closed")
            elif opcode in (0, 1):
                parts.append(data)
                if fin:
                    return b"".join(parts).decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def cache_dir() -> Path:
    return Path(os.environ.get("SCRUM_CLOUDINARY_CACHE") or Path.home() / ".claude" / "trevskills-scrum" / "cloudinary-cache")


def _write_atomic(file: Path, data: bytes):
    tmp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, file)


def cached_image(url: str, fetch=None) -> tuple[bytes, str] | None:
    """(body, content-type) for a res.cloudinary.com url from the disk cache, downloading and storing it on a miss.
    None when the download fails or is not a 200 (nothing stored; the browser then fetches it itself)."""
    base = cache_dir() / hashlib.sha1(url.encode()).hexdigest()
    try:
        return base.with_suffix(".body").read_bytes(), json.loads(base.with_suffix(".json").read_text())["contentType"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        if fetch:
            body, ctype = fetch(url)
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "scrum-render"})
            with urllib.request.urlopen(req, timeout=20) as r:
                body, ctype = (r.read(), r.headers.get("content-type", "")) if r.status == 200 else (None, "")
    except (OSError, ValueError):
        return None
    if body is None:
        return None
    try:  # body first, meta last: a reader that sees the meta sees a whole body
        base.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(base.with_suffix(".body"), body)
        _write_atomic(base.with_suffix(".json"), json.dumps({"url": url, "status": 200, "contentType": ctype}).encode())
    except OSError:
        pass  # a full disk costs a re-download, never a failed render
    return body, ctype


class CDP:
    """One page target: call() waits for its reply and queues the events that arrive meanwhile."""

    def __init__(self, ws: WebSocket):
        self.ws, self.n, self.events = ws, 0, deque()
        self.fetch_n = 1_000_000  # ids for Fetch replies, apart from call()'s so a reply never matches a waiting call
        self.held = None  # during a busy check (_hold): the paused fetch/XHR/document requests, answered by _unhold

    def reply(self, method: str, params: dict):
        self.fetch_n += 1  # fire and forget: the reply has an id no call() waits for
        self.ws.send(json.dumps({"id": self.fetch_n, "method": method, "params": params}))

    def _paused(self, msg: dict) -> bool:
        """Hold a fetch/XHR/document request during a busy check, else answer a Fetch.requestPaused for a Cloudinary
        image from the disk cache; True when msg was one."""
        if msg.get("method") != "Fetch.requestPaused":
            return False
        p = msg.get("params", {})
        if self.held is not None and p.get("resourceType") in HOLD_KINDS:
            self.held.append(p)
            return True
        got = cached_image(p.get("request", {}).get("url", "")) if p.get("request", {}).get("method") == "GET" else None
        if got:
            body, ctype = got
            self.reply("Fetch.fulfillRequest", {"requestId": p["requestId"], "responseCode": 200,
                                                "responseHeaders": [{"name": "Content-Type", "value": ctype}],
                                                "body": base64.b64encode(body).decode()})
        else:
            self.reply("Fetch.continueRequest", {"requestId": p["requestId"]})
        return True

    def call(self, method: str, params: dict | None = None, timeout: float | None = None):
        timeout = CALL_WAIT if timeout is None else timeout
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            if (raw := self.ws.recv(left)) is None:
                break
            msg = json.loads(raw)
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method} failed")  # never the message: it can echo params (cookies)
                return msg.get("result", {})
            if "method" in msg and not self._paused(msg):
                self.events.append(msg)
        raise TimeoutError(f"{method} timed out")

    def event(self, timeout: float):
        if self.events:
            return self.events.popleft()
        raw = self.ws.recv(max(timeout, 0))
        msg = json.loads(raw) if raw else None
        return None if msg and self._paused(msg) else msg


def _free_port() -> int:
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            if (port := s.getsockname()[1]) != 9222:
                return port


def _start_chrome(chrome: str, tmp: str):
    """(process, page websocket URL); raises OSError when Chrome does not come up within START_WAIT s."""
    port = _free_port()
    # Without MacAppCodeSignClone off, every Chrome.app launch leaves a com.google.Chrome.code_sign_clone folder.
    proc = subprocess.Popen([chrome, "--headless=new", f"--remote-debugging-port={port}",
                             "--disable-features=MacAppCodeSignClone",
                             f"--user-data-dir={tmp}/profile", "--no-first-run", "--no-default-browser-check",
                             "--disable-gpu", "--hide-scrollbars", "--disable-extensions", "--mute-audio",
                             "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    deadline = time.monotonic() + START_WAIT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return proc, None
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
                pages = [t for t in json.load(r) if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if pages:
                return proc, pages[0]["webSocketDebuggerUrl"]
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    return proc, None


def _kill(proc):
    """Stop Chrome's whole process group: SIGTERM, up to 5 s on the leader, then always SIGKILL, so a helper that
    ignores SIGTERM or outlives the leader never lives on (job 1451)."""
    if proc is None:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            pass


def _signal(pid: int, pgid: int, sig: int):
    """Send sig to pid's group when pid leads it, else to pid alone; a process already gone is ignored."""
    try:
        if pgid == pid:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _gone(pid: int, within: float) -> bool:
    deadline = time.monotonic() + within
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def reap(tmp: str | None = None, ps_out: str | None = None) -> list[int]:
    """Stop every scrum-render Chrome whose render.py is gone (ppid 1, its --user-data-dir under tmp) and remove that
    render's temp dir; return the pids reaped. A Chrome with a live parent, and its helpers, are never signalled."""
    tmp = tempfile.gettempdir() if tmp is None else tmp
    if ps_out is None:
        try:
            ps_out = subprocess.run(["ps", "-axo", "pid=,ppid=,pgid=,command="], capture_output=True, text=True,
                                    timeout=5, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return []
    flag = re.compile(r"(?:^|\s)--user-data-dir=" + re.escape(tmp.rstrip("/"))
                      + r"/(scrum-render-[^/\s]+)/profile(?:\s|$)")
    found = []
    for line in ps_out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or not all(p.isdigit() for p in parts[:3]):
            continue
        pid, ppid, pgid = map(int, parts[:3])
        if ppid == 1 and pid > 1 and (m := flag.search(parts[3])):
            found.append((pid, pgid, os.path.join(tmp, m.group(1))))
    for pid, pgid, _ in found:
        _signal(pid, pgid, signal.SIGTERM)
    for pid, pgid, run_dir in found:
        _gone(pid, 5)
        _signal(pid, pgid, signal.SIGKILL)
        shutil.rmtree(run_dir, ignore_errors=True)
    return [pid for pid, _, _ in found]


def _load_cookies(cdp: CDP, file: Path) -> str:
    """Set the storageState file's cookies; return the manifest note (never a cookie name or value)."""
    try:
        cookies = json.loads(file.read_text(encoding="utf-8"))["cookies"]
        cookies = [{k: c[k] for k in COOKIE_KEYS if k in c and not (k == "expires" and c[k] == -1)} for c in cookies]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return f"missing: {file}"
    try:
        cdp.call("Network.setCookies", {"cookies": cookies})
    except (RuntimeError, TimeoutError):
        return f"rejected: {file}"
    return f"loaded {len(cookies)}"


def _text(params: dict) -> str:
    out = []
    for a in params.get("args", []):
        v = a.get("value", a.get("description", a.get("type", "")))
        out.append(v if isinstance(v, str) else json.dumps(v))
    return " ".join(out)


BUSY_JS = """[...document.querySelectorAll('[class*=skeleton i],.animate-pulse')].some(e => e.getClientRects().length > 0)
|| !!document.querySelector('[aria-busy=true]') || [...document.querySelectorAll('[role=status]')].some(
  e => /^(loading(\\.\\.\\.)?)?$/i.test(e.textContent.trim()) && e.getClientRects().length > 0
) || [...document.querySelectorAll('body *')].some(
  e => /^loading(\\.\\.\\.)?$/i.test([...e.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join('').trim())
       && e.getClientRects().length > 0)"""


def _busy(cdp: CDP) -> bool:
    """True while the page shows a loading indicator; False when it cannot be read."""
    try:
        r = cdp.call("Runtime.evaluate", {"expression": BUSY_JS, "returnByValue": True}, timeout=5)
    except (RuntimeError, TimeoutError):
        return False
    return r.get("result", {}).get("value") is True


def _log_console(ev: dict, path: str, width: int, log) -> int:
    """Write a console error/warning or uncaught exception event to log as `<path> <width> <level>: <text>`;
    1 for an error line, else 0 (other events are ignored)."""
    m, p, line = ev.get("method"), ev.get("params", {}), None
    if m == "Runtime.consoleAPICalled" and p.get("type") in ("error", "warning"):
        line = (p["type"], _text(p))
    elif m == "Runtime.exceptionThrown":
        d = p.get("exceptionDetails", {})
        line = ("error", d.get("exception", {}).get("description") or d.get("text", ""))
    elif m == "Log.entryAdded" and p.get("entry", {}).get("level") == "error":
        line = ("error", p["entry"].get("text", ""))
    if not line:
        return 0
    log.write(f"{path} {width} {line[0]}: {' '.join(line[1].split())}\n")
    return int(line[0] == "error")


def _load(cdp: CDP, url: str, path: str, width: int, mobile: bool, deadline: float, log) -> dict:
    """Load url at width; {"status", "http_status", "final_url", "errors"}. Console lines go to log."""
    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": HEIGHT[width],
                                                   "deviceScaleFactor": SCALE[width],
                                                   "mobile": mobile})
    cdp.call("Emulation.setFocusEmulationEnabled", {"enabled": True})  # so MEASURE_JS's focus() applies :focus styles
    cdp.events.clear()
    nav = cdp.call("Page.navigate", {"url": url})
    frame, res = nav.get("frameId"), {"status": "ok", "http_status": None, "final_url": None, "errors": 0}
    end, loaded = min(time.monotonic() + LOAD_CAP, deadline), None
    inflight, last = set(), time.monotonic()  # requestIds in flight; time of the last network change

    def handle(ev):
        nonlocal loaded, last
        m, p = ev.get("method"), ev.get("params", {})
        if m == "Page.loadEventFired" and loaded is None:
            loaded = last = time.monotonic()
        elif m == "Network.requestWillBeSent":
            inflight.add(p.get("requestId"))
            last = time.monotonic()
        elif m in ("Network.loadingFinished", "Network.loadingFailed"):
            inflight.discard(p.get("requestId"))
            last = time.monotonic()
        elif m == "Network.responseReceived" and p.get("type") == "Document" and p.get("frameId") == frame:
            res["http_status"] = p.get("response", {}).get("status")
        else:
            res["errors"] += _log_console(ev, path, width, log)

    while True:
        now = time.monotonic()
        stop = end if loaded is None else min(loaded + SETTLE_CAP, deadline,
                                              loaded + SETTLE_CAP if inflight else last + QUIET)
        if now >= stop:
            # ponytail: an indicator at LOAD_CAP is shot anyway (status ok)
            if loaded is None or now >= end or not _busy(cdp):
                break
            stop = min(now + 0.25, end)  # poll again in about 250 ms
        if (ev := cdp.event(stop - now)) is not None:
            handle(ev)
    while cdp.events:  # events queued during the last _busy call, e.g. the console line logged as it cleared
        handle(cdp.events.popleft())
    if loaded is None:
        res["status"] = "timeout"
        return res
    res["final_url"] = cdp.call("Runtime.evaluate", {"expression": "location.href", "returnByValue": True},
                                timeout=10).get("result", {}).get("value")
    if res["http_status"] is not None and res["http_status"] >= 400:
        res["status"] = "http_error"
    elif _route(res["final_url"] or "") != _route(path):
        res["status"] = "redirected"
    return res


def _route(url: str) -> tuple[str, str]:
    """(path without a trailing /, query) of url; the fragment is ignored."""
    u = urlparse(url)
    return u.path.rstrip("/") or "/", u.query


# Phone layout limits (job 2374). MEASURE_JS reads them as line counts / fractions of the 739 px viewport height.
# Calibration: onewitharts 2694 (Set Up Costs and Order Totals makeover, 7dc8d3b21) and 1815 (footer spacing,
# eff0107c8) change neither an h1/dialog title nor a fixed/sticky element (git show <commit> | grep), so neither
# measurement can catch them; the limits come from the fixture cases in tests/test_render.py CALIBRATION instead.
TITLE_MAX_LINES = 2  # 1 and 2 line titles (2 x 32 px = 9% of 739) pass; a 3 line title (96 px = 13%) fails on lines
TITLE_MAX_VH = 0.15  # 3 lines at 48 px line-height = 144 px = 19% fails; 2 lines at 48 px = 96 px = 13% passes
BOTTOM_MAX_VH = 0.20  # a 64 px bar (9%) and a 96 px bar of two stacked buttons (13%) pass; a 180 px bar (24%) fails

MEASURE_JS = r"""(() => {
  const name = (e, tag) => tag + (e.id ? '#' + e.id : e.classList.length ? '.' + e.classList[0] : '');
  const shown = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const out = [], min = innerWidth - 32;
  for (const e of document.querySelectorAll('button, a[href], input:not([type=hidden]), select')) {
    if (!shown(e) || (e.tagName === 'A' && getComputedStyle(e).display === 'inline')) continue;
    let r = e.getBoundingClientRect(), w = Math.round(r.width), h = Math.round(r.height);
    if (w <= 1 && h <= 1) {  // a sr-only control (skip link): measure it as a keyboard user sees it, focused
      e.focus({preventScroll: true});
      r = e.getBoundingClientRect(); w = Math.round(r.width); h = Math.round(r.height);
      e.blur();
    }
    if (w >= 44 && h >= 44) continue;
    const text = (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 30);
    out.push(`${name(e, e.tagName.toLowerCase())}${text ? ' "' + text + '"' : ''} ${w}x${h} (min 44x44)`);
  }
  for (const e of document.querySelectorAll('[role=dialog]')) {
    const w = Math.round(e.getBoundingClientRect().width);
    if (shown(e) && w < min) out.push(`${name(e, 'dialog')} ${w} px wide (min ${min} at viewport ${innerWidth})`);
  }
  const vh = innerHeight, pct = x => Math.round(x * 100);
  const label = e => (e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 30);
  const titles = new Set([...document.querySelectorAll('h1')].filter(h => !h.closest('[role=dialog]')));
  for (const d of document.querySelectorAll('[role=dialog]')) {
    const h = d.querySelector('h1, h2, h3, h4, h5, h6, [role=heading]');
    if (h && shown(d)) titles.add(h);
  }
  for (const h of titles) {
    if (!shown(h)) continue;
    const r = h.getBoundingClientRect(), cs = getComputedStyle(h), t = h.closest('[role=dialog]') ? 'dialog title' : 'h1';
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2, lines = Math.max(1, Math.round(r.height / lh));
    const tag = `${t} "${label(h)}"`;
    if (lines > __TITLE_MAX_LINES__) out.push(`${tag} ${lines} lines (max __TITLE_MAX_LINES__)`);
    if (r.height > __TITLE_MAX_VH__ * vh) out.push(`${tag} ${pct(r.height / vh)}% of viewport height (max ${pct(__TITLE_MAX_VH__)}%)`);
    const clip = /hidden|clip/.test(cs.overflowX) && h.scrollWidth > h.clientWidth;
    if (clip) out.push(`${tag} clipped sideways (scrollWidth ${h.scrollWidth} > clientWidth ${h.clientWidth})`);
    else if (r.left < 0 || r.right > innerWidth) out.push(`${tag} outside the viewport (left ${Math.round(r.left)}, right ${Math.round(r.right)} of ${innerWidth})`);
  }
  const pinned = e => { for (let a = e; a && a !== document.documentElement; a = a.parentElement) if (getComputedStyle(a).position === 'fixed') return true; return false; };
  const bars = () => {
    const found = [];
    for (const e of document.querySelectorAll('body *')) {
      const p = getComputedStyle(e).position;
      if ((p !== 'fixed' && p !== 'sticky') || !shown(e)) continue;
      const r = e.getBoundingClientRect();
      if (r.height <= 0 || r.top <= 0 || r.top >= vh || r.bottom < vh - 4) continue;
      if (found.some(f => f.contains(e))) continue;
      found.push(e);
    }
    return found;
  };
  const atBottom = bars();
  if (atBottom.length) {
    const sum = atBottom.reduce((n, e) => n + e.getBoundingClientRect().height, 0);
    if (sum > __BOTTOM_MAX_VH__ * vh) out.push(`fixed bar ${pct(sum / vh)}% of viewport height (max ${pct(__BOTTOM_MAX_VH__)}%)`);
    const btn = [...document.querySelectorAll('button[type=submit]')].find(b => shown(b) && !pinned(b))
      || [...document.querySelectorAll('main button')].find(b => shown(b) && !pinned(b));
    if (btn) {
      const r = btn.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      if (atBottom.some(e => { const b = e.getBoundingClientRect(); return cx >= b.left && cx <= b.right && cy >= b.top && cy <= b.bottom; }))
        out.push(`fixed bar covers the main button "${label(btn)}"`);
    }
    const y = scrollY;
    scrollTo(0, document.documentElement.scrollHeight);
    const end = bars(), host = document.querySelector('main') || document.body;
    const row = [...host.children].filter(c => shown(c) && !/^(SCRIPT|STYLE|LINK|TEMPLATE)$/.test(c.tagName)
      && !end.some(b => c === b || c.contains(b)) && !['fixed', 'sticky'].includes(getComputedStyle(c).position)).pop();
    if (row) {
      const r = row.getBoundingClientRect();
      if (end.some(e => { const b = e.getBoundingClientRect(); return r.bottom > b.top + 1 && r.top < b.bottom && r.right > b.left && r.left < b.right; }))
        out.push(`fixed bar covers the last row of content "${label(row)}" at scroll end`);
    }
    scrollTo(0, y);
  }
  return out;
})()""".replace("__TITLE_MAX_LINES__", str(TITLE_MAX_LINES)).replace("__TITLE_MAX_VH__", str(TITLE_MAX_VH)).replace(
    "__BOTTOM_MAX_VH__", str(BOTTOM_MAX_VH))


def _measure(cdp: CDP) -> list[str]:
    """The page's touch-target, dialog-width, title and bottom-bar FAIL strings (MEASURE_JS); [] when they cannot be read."""
    try:
        r = cdp.call("Runtime.evaluate", {"expression": MEASURE_JS, "returnByValue": True}, timeout=10)
    except (RuntimeError, TimeoutError):
        return []
    value = r.get("result", {}).get("value")
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


RANK = {"ok": 0, "redirected": 1, "http_error": 2, "click_failed": 3, "timeout": 4}

CLICK_JS = """(() => {{
  let e; try {{ e = [...document.querySelectorAll({sel})].find(n => n.getClientRects().length > 0); }}
  catch (x) {{ return false; }}
  if (!e) return false;
  const t = (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
  if ({probe} && (e.disabled || /\\b(delete|remove|send|pay|charge)/i.test(t + ' ' + e.getAttribute('aria-label'))))
    return false;
  Object.assign(window, {{__scrumClicked: e, __scrumHref: location.href}});
  e.click(); return t.slice(0, 30);
}})()"""
# The clicked button's busy state BUSY_WITHIN s after the click: a spinner inside it (role=status, aria-busy or the
# shared spinner: billmeez LoadingSpinner's [data-loading-pack], .animate-spin), disabled, or aria-busy on it, a region
# around it or the region its aria-controls names. null (not checked) when it left the page or the URL changed.
BUSY_CHECK_JS = """(() => {
  const b = window.__scrumClicked;
  if (!b || !b.isConnected || location.href !== window.__scrumHref || b.closest('a[href]')) return null;
  const ctl = b.getAttribute('aria-controls'), region = ctl && document.getElementById(ctl);
  return !!(b.disabled || b.getAttribute('aria-disabled') === 'true' || b.closest('[aria-busy=true]')
    || b.querySelector('[role=status],[aria-busy=true],[data-loading-pack],.animate-spin')
    || (region && region.getAttribute('aria-busy') === 'true'));
})()"""
PROBE_JS = """(() => { let n = 0;
  for (const b of document.querySelectorAll('[role=dialog] button, form button'))
    if (!b.disabled && b.getAttribute('aria-disabled') !== 'true' && b.getClientRects().length > 0) b.dataset.scrumProbe = n++;
  return n; })()"""
NAV_EVENTS = ("Page.frameRequestedNavigation", "Page.frameStartedLoading", "Page.navigatedWithinDocument")


def _eval(cdp: CDP, js: str):
    return cdp.call("Runtime.evaluate", {"expression": js, "returnByValue": True}, timeout=10).get("result", {}).get("value")


def _click(cdp: CDP, selector: str, probe: bool = False) -> str | None:
    """Click the first visible element matching selector and return its text; None when there is none or the selector
    is bad, or for a probe when it is disabled or its text reads as delete, remove, send, pay or charge."""
    text = _eval(cdp, CLICK_JS.format(sel=json.dumps(selector), probe=json.dumps(probe)))
    return text if isinstance(text, str) else None


def _hold(cdp: CDP, nav: bool):
    """Start holding fetch/XHR requests (and navigations when nav) in cdp.held until _unhold."""
    cdp.held = []
    kinds = HOLD_KINDS if nav else HOLD_KINDS[:2]
    cdp.call("Fetch.enable", {"patterns": CACHE_PATTERNS + [{"urlPattern": "*", "resourceType": k,
                                                             "requestStage": "Request"} for k in kinds]})


def _answer(cdp: CDP, held: list, abort: bool):
    for p in held:
        cdp.reply(*(("Fetch.failRequest", {"requestId": p["requestId"], "errorReason": "Aborted"}) if abort else
                    ("Fetch.continueRequest", {"requestId": p["requestId"]})))


def _unhold(cdp: CDP, abort: bool):
    """Stop holding, then let every held request go on, or abort each one (a probe never submits for real)."""
    cdp.call("Fetch.enable", {"patterns": CACHE_PATTERNS})  # a request paused before this reply lands in held
    held, cdp.held = cdp.held or [], None
    _answer(cdp, held, abort)


TIMERS = ("setTimeout", "setInterval", "requestAnimationFrame", "requestIdleCallback")


def _timer_started(ev: dict) -> bool:
    """True when a Network.requestWillBeSent event's initiator stack runs under a timer callback (a polling page)."""
    stack = ev.get("params", {}).get("initiator", {}).get("stack")
    while stack:
        if stack.get("description") in TIMERS:
            return True
        stack = stack.get("parent")
    return False


def _navigates(events: list, held: list) -> bool:
    """True when the click's events show a navigation, or a held request is a document or RSC fetch."""
    return any(e.get("method") in NAV_EVENTS for e in events) or any(
        p.get("resourceType") == "Document" or "_rsc=" in p.get("request", {}).get("url", "")
        or "rsc" in {k.lower() for k in p.get("request", {}).get("headers", {})} for p in held)


def _checked_click(cdp: CDP, selector: str, path: str, width: int, log, probe: bool = False):
    """Click selector with its requests held (_hold already on); (clicked, UB-47 FAIL string or None). A click that
    starts no request or navigates is not checked; a checked one writes a `<path> <width> hold:` line to log. The
    held requests are answered HOLD s after the click: a probe aborts them, a --click step lets them go on."""
    t0 = time.monotonic()
    before = len(cdp.held)  # requests held before the click (a polling page's) are never the click's
    if (text := _click(cdp, selector, probe)) is None:
        return False, None
    events = []
    while (left := t0 + BUSY_WITHIN - time.monotonic()) > 0:
        if (ev := cdp.event(left)) is not None:
            events.append(ev)
    # The busy reading is taken here, BUSY_WITHIN s after the click, before the read-on below can run it up to INITIATOR_WAIT
    # s late: a spinner that shows only after 150 ms must still fail. Not read mid-navigation (it would hang), nor with
    # nothing held; a request paused during the read-on is read after it.
    unread = object()
    busy = unread
    if (mine := cdp.held[before:]) and not _navigates(events, mine):
        busy = _eval(cdp, BUSY_CHECK_JS)
    seen = {e["params"].get("requestId") for e in events if e.get("method") == "Network.requestWillBeSent"}
    # A request paused in the window can have its requestWillBeSent still unread (Chrome may send it after the pause, and a
    # loaded machine delays it): read on, up to INITIATOR_WAIT s, so a poll is never taken for the click's own request.
    while (left := t0 + INITIATOR_WAIT - time.monotonic()) > 0 and any(
            p.get("networkId") and p["networkId"] not in seen for p in cdp.held[before:]):
        if (ev := cdp.event(min(left, 0.05))) is not None:
            events.append(ev)
            if ev.get("method") == "Network.requestWillBeSent":
                seen.add(ev["params"].get("requestId"))
    timers = {e["params"].get("requestId") for e in events
              if e.get("method") == "Network.requestWillBeSent" and _timer_started(e)}
    held = [p for p in cdp.held[before:] if p.get("networkId") not in timers]  # only the click's own requests
    nav = _navigates(events, held)
    if busy is unread:
        busy = None if nav or not held else _eval(cdp, BUSY_CHECK_JS)  # never evaluated mid-navigation: it would hang
    nav = nav or busy is None
    fail = None
    if held:
        verdict = "navigates, not checked" if nav else "busy shown" if busy else "no spinner, disabled or aria-busy"
        log.write(f"{path} {width} hold: {len(held)} request{'s' * (len(held) > 1)} held {round(HOLD * 1000)} ms "
                  f"after \"{text}\": {verdict}\n")
        fail = None if nav or busy else f'UB-47 busy: "{text}" on {path}'
        while (left := t0 + HOLD - time.monotonic()) > 0:
            if (ev := cdp.event(left)) is not None:
                events.append(ev)
    if not probe:
        cdp.events.extend(events)  # console lines raised meanwhile go to log through _settle
    else:  # abort what this probe started now; one paused later is aborted by the next probe or _unhold
        _answer(cdp, cdp.held, True)
        cdp.held.clear()
    return True, fail


def _probe(cdp: CDP, path: str, width: int, deadline: float, log) -> list[str]:
    """Busy-check each enabled button in a dialog or form (at most PROBE_MAX); the UB-47 FAIL strings."""
    fails = []
    n = _eval(cdp, PROBE_JS)
    _hold(cdp, True)
    try:
        for i in range(min(n if isinstance(n, int) else 0, PROBE_MAX)):
            if time.monotonic() >= deadline:
                break
            try:
                fail = _checked_click(cdp, f'[data-scrum-probe="{i}"]', path, width, log, probe=True)[1]
            except (TimeoutError, RuntimeError):  # a page a probe left unreadable ends the probes, never the render
                break
            if fail and fail not in fails:
                fails.append(fail)
    finally:
        _unhold(cdp, True)
    return fails


def _settle(cdp: CDP, deadline: float, path: str, width: int, log) -> int:
    """After a click: wait QUIET, then while a loading indicator shows (at most SETTLE_CAP s); console lines raised
    meanwhile go to log like _load's, other events are dropped. Returns the error count."""
    end = min(time.monotonic() + SETTLE_CAP, deadline)
    time.sleep(QUIET)
    while time.monotonic() < end and _busy(cdp):
        time.sleep(0.25)
    errors = 0
    while cdp.events:
        errors += _log_console(cdp.events.popleft(), path, width, log)
    return errors


def render(url: str, out_dir: Path, paths: list[str], cookies: Path | None = None,
           clicks: dict[str, list[str]] | None = None) -> dict:
    """Render every path at 430 and 1920 px into out_dir (deleted and re-created first); return the manifest.
    clicks maps a path to the selectors to click, in order, for the extra <slug>-clicked-<width>.png shot."""
    start, url, out_dir = time.monotonic(), url.rstrip("/"), Path(out_dir)
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    manifest = {"url": url, "cookies": None, "pages": []}
    tmp, proc, ws = tempfile.mkdtemp(prefix="scrum-render-"), None, None
    try:
        if not (chrome := find_chrome()):
            where = os.environ.get("SCRUM_CHROME")
            manifest["error"] = f"no Chrome found at {where}" if where is not None else "no Chrome found"
            return manifest
        try:
            proc, ws_url = _start_chrome(chrome, tmp)
        except OSError as e:
            manifest["error"] = f"Chrome failed to start: {e.strerror or e}"
            return manifest
        if not ws_url:
            manifest["error"] = f"Chrome failed to start: no DevTools page within {START_WAIT} s"
            return manifest
        try:
            ws = WebSocket(ws_url)
            cdp = CDP(ws)
            for domain in ("Page", "Runtime", "Log", "Network"):
                cdp.call(f"{domain}.enable")
            cdp.call("Debugger.enable")  # async stacks, set before the page loads, name the timer behind a request
            cdp.call("Debugger.setAsyncCallStackDepth", {"maxDepth": 16})
            cdp.call("Fetch.enable", {"patterns": CACHE_PATTERNS})
        except (OSError, RuntimeError, TimeoutError) as e:
            manifest["error"] = f"cannot connect to the CDP websocket: {e}"
            return manifest
        if cookies is not None:
            manifest["cookies"] = _load_cookies(cdp, Path(cookies))
        deadline = start + BUDGET
        with open(out_dir / "console.log", "a", encoding="utf-8") as log, \
                open(out_dir / "layout-fails.md", "a", encoding="utf-8") as fails_md:
            def load_page(path, fails):
                page = {"path": path, "final_url": None, "http_status": None, "status": "ok", "shots": [],
                        "console_errors": 0, "fails": fails}

                def measure(width, found=None):
                    for f in _measure(cdp) if found is None else found:
                        if f not in page["fails"]:
                            page["fails"].append(f)
                            fails_md.write(f"{path} {width}: {f}\n")
                if clicks and clicks.get(path):
                    page["clicks"] = list(clicks[path])
                for width, mobile in WIDTHS:
                    if time.monotonic() >= deadline:
                        page["status"] = "timeout"
                        break
                    try:
                        res = _load(cdp, url + path, path, width, mobile, deadline, log)
                        if res["status"] != "timeout":
                            shot = cdp.call("Page.captureScreenshot", {"format": "png"})["data"]
                            name = f"{slug(path)}-{width}.png"
                            (out_dir / name).write_bytes(base64.b64decode(shot))
                            page["shots"].append(name)
                            if mobile:
                                measure(width)
                            if clicks and clicks.get(path):
                                for sel in clicks[path]:
                                    _hold(cdp, False)
                                    try:
                                        clicked, miss = _checked_click(cdp, sel, path, width, log)
                                    finally:
                                        _unhold(cdp, False)
                                    if not clicked:
                                        res["status"] = "click_failed"
                                        break
                                    measure(width, [miss] if miss else [])
                                    res["errors"] += _settle(cdp, deadline, path, width, log)
                                else:
                                    if mobile:
                                        measure(width)
                                    shot = cdp.call("Page.captureScreenshot", {"format": "png"})["data"]
                                    name = f"{slug(path)}-clicked-{width}.png"
                                    (out_dir / name).write_bytes(base64.b64decode(shot))
                                    page["shots"].append(name)
                            if mobile:  # last at this width: the probes click and change the page
                                measure(width, _probe(cdp, path, width, deadline, log))
                    except (TimeoutError, RuntimeError, KeyError, ValueError):
                        res = {"status": "timeout", "errors": 0, "http_status": None, "final_url": None}
                    log.flush()
                    fails_md.flush()
                    page["console_errors"] += res["errors"]
                    page["final_url"] = res["final_url"] or page["final_url"]
                    page["http_status"] = res["http_status"] or page["http_status"]
                    page["status"] = max(page["status"], res["status"], key=RANK.get)
                return page

            def score(page):  # lower is better
                return RANK[page["status"]], -len(page["shots"])

            for path in paths:
                manifest["pages"].append(load_page(path, []))
            for i, page in enumerate(manifest["pages"]):
                if page["status"] == "timeout":  # once more, after the other pages, inside the same BUDGET
                    first = {name: (out_dir / name).read_bytes() for name in page["shots"]}
                    # the same fails list, so a FAIL both loads find is written once
                    manifest["pages"][i] = kept = min(page, load_page(page["path"], page["fails"]), key=score)
                    if kept is page:  # the retry wrote its shots to the same file names
                        for name, png in first.items():
                            (out_dir / name).write_bytes(png)
        return manifest
    except OSError as e:  # the websocket dropped mid-run
        manifest["error"] = f"cannot connect to the CDP websocket: {e}"
        return manifest
    finally:
        if ws:
            ws.close()
        _kill(proc)
        shutil.rmtree(tmp, ignore_errors=True)
        (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def drop_base(out_dir: Path, base_dir: Path) -> int:
    """Move each page's manifest fails entry the base manifest lists for the same path into base_fails and rewrite
    layout-fails.md without it; returns how many entries moved."""
    manifest = json.loads((out_dir / "manifest.json").read_text())
    base = {p["path"]: set(p.get("fails", [])) for p in json.loads((base_dir / "manifest.json").read_text())["pages"]}
    dropped = set()
    for page in manifest["pages"]:
        old = [f for f in page.get("fails", []) if f in base.get(page["path"], ())]
        page["fails"] = [f for f in page.get("fails", []) if f not in old]
        page["base_fails"] = page.get("base_fails", []) + old
        dropped.update((page["path"], f) for f in old)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    md = out_dir / "layout-fails.md"
    if md.is_file():
        keep = []
        for line in md.read_text(encoding="utf-8").splitlines(keepends=True):
            head, _, fail = line.rstrip("\n").partition(": ")
            if (head.rsplit(" ", 1)[0], fail) not in dropped:
                keep.append(line)
        md.write_text("".join(keep), encoding="utf-8")
    return len(dropped)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--drop-base"]:
        if len(argv) != 3 or not all((Path(d) / "manifest.json").is_file() for d in argv[1:]):
            print(USAGE, file=sys.stderr)
            return 2
        print(json.dumps({"dropped": drop_base(Path(argv[1]), Path(argv[2]))}))
        return 0
    if list(argv) == ["--reap"]:
        print(json.dumps({"reaped": reap()}))
        return 0
    args, cookies = list(argv), None
    if "--cookies" in args:
        i = args.index("--cookies")
        if i + 1 >= len(args):
            print(USAGE, file=sys.stderr)
            return 2
        cookies = Path(args.pop(i + 1))
        args.pop(i)
    raw_clicks = []
    while "--click" in args:
        i = args.index("--click")
        if i + 1 >= len(args):
            print(USAGE, file=sys.stderr)
            return 2
        raw_clicks.append(args.pop(i + 1))
        args.pop(i)
    if len(args) < 3 or not all(p.startswith("/") for p in args[2:]) or args[0].startswith("-"):
        print(USAGE, file=sys.stderr)
        return 2
    url, out_dir, paths = args[0], Path(args[1]), args[2:]
    clicks: dict[str, list[str]] = {}
    for raw in raw_clicks:  # <path>=<selector>: the longest listed path that fits, as a path can hold an =
        owner = max((p for p in paths if raw.startswith(p + "=") and len(raw) > len(p) + 1), key=len, default=None)
        if owner is None:
            print(USAGE, file=sys.stderr)
            return 2
        clicks.setdefault(owner, []).append(raw[len(owner) + 1:])
    if out_dir.exists() and (not out_dir.is_dir() or any(
            not p.is_file() or not (p.name in OUR_FILES or p.suffix == ".png") for p in out_dir.iterdir())):
        print(f"render.py: {out_dir} holds files render.py did not write; refusing to delete it", file=sys.stderr)
        return 2
    reap()  # a Chrome a dead render.py left behind (job 1451)
    board = buildlock.board_module()  # a hot machine holds Chrome's start (job 1227); BUDGET counts after it
    why, cap = buildlock.machine_hold(board), time.monotonic() + HOLD_CAP
    if why:
        print(f"render.py: holding for the machine: {why}", file=sys.stderr, flush=True)
    while why and time.monotonic() < cap:
        time.sleep(HOLD_POLL)
        why = buildlock.machine_hold(board)
    olds = {sig: signal.signal(sig, lambda *_: sys.exit(1))  # run the finally that kills Chrome
            for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        manifest = render(url, out_dir, paths, cookies, clicks)
    finally:
        for sig, old in olds.items():
            signal.signal(sig, old)
    print(json.dumps({"pages": [{"path": p["path"], "status": p["status"]} for p in manifest["pages"]],
                      "error": manifest.get("error")}))
    return 0 if "error" not in manifest and all(p["status"] != "timeout" for p in manifest["pages"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
