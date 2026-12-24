#!/usr/bin/env python3
"""Use an account's held free weekly reset by typing `/limit-reset` into an interactive `claude` on a pty (job 3115).
The web button cannot be clicked by Claude and `claude -p` does not run the dialog, so the dialog is driven by its screen
text: the screen is read with ANSI codes and whitespace removed, a key is sent only after its own screen is seen, and the
only keys that choose anything are the digits of the weekly option. Anything else (a trust or login prompt, another dialog,
no weekly option, a closed child, a timeout) returns a short reason with no choosing key pressed."""
import errno, fcntl, os, re, select, signal, struct, subprocess, sys, termios, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board  # noqa: E402

IDLE_S = 2.0  # a screen that matches nothing expected and stays quiet this long is an unknown screen
DONE_IDLE_S = 8.0  # after the confirm key: Claude may be quiet while it asks the server
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
OPTION = re.compile(r"(\d)\.(.+?)(?=\d\.|$)")
STOPS = (("trustthisfolder", "folder trust prompt"), ("doyoutrust", "folder trust prompt"), ("selectloginmethod", "login prompt"),
         ("pleaserun/login", "login prompt"), ("notloggedin", "login prompt"))


def squash(raw: str) -> str:
    """raw with ANSI codes and every whitespace character removed."""
    return re.sub(r"\s+", "", ANSI.sub("", raw))


def options(screen: str, after: str) -> list[tuple[str, str]]:
    """The numbered options (digit, text) that follow `after` in a squashed screen."""
    i = screen.rfind(after)
    return OPTION.findall(screen[i + len(after):]) if i >= 0 else []


def decide(state: str, screen: str) -> tuple[str, str | None]:
    """(action, value) for the squashed screen of this state: ("send", keys), ("done", None), ("stop", reason) or ("wait", None)."""
    low = screen.lower()
    for marker, why in STOPS:
        if marker in low:
            return "stop", why
    if state == "start":
        return ("send", "/limit-reset") if "forshortcuts" in low else ("wait", None)
    if state == "picker":
        if "whichresetdoyouwanttouse?" not in low:
            return "wait", None
        for digit, text in options(low, "whichresetdoyouwanttouse?"):
            if "weekly" in text and "fable" not in text and "full" not in text:
                return "send", digit
        return "wait", None
    if state == "confirm":
        j = low.rfind("yes,usemy")
        if j < 0:
            return "wait", None
        digit = re.search(r"(\d)\.$", low[:j])
        kind = re.match(r"([a-z0-9-]+?)(?:reset|\d\.|$)", low[j + len("yes,usemy"):])
        if digit and kind and kind.group(1) == "weekly":
            return "send", digit.group(1)
        return "stop", f"the confirm screen offers {kind.group(1) if kind else 'an unknown reset'}, not the weekly reset"
    if state == "done":
        return ("done", None) if "resetused" in low else ("wait", None)
    return "wait", None


def use_free_reset(acc, argv=None, timeout=90) -> str | None:
    """Run interactive `claude` (never -p) in a pty under board.account_env(acc), send /limit-reset, choose the weekly reset
    and confirm it. None only after the "Reset used" screen; else a short reason. The child's process group is killed on every
    exit. Under unittest the real claude is refused unless `argv` is passed (a fake claude)."""
    if argv is None:
        if "unittest" in sys.modules:
            return "refused under unittest"
        argv = ["claude", *board.SLIM_FLAGS]
    master, slave = os.openpty()
    proc = None
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 200, 0, 0))
        try:
            proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, cwd=str(Path(__file__).resolve().parents[2]),
                                    env=board.account_env(acc), start_new_session=True, close_fds=True)
        except OSError as e:
            return f"could not start claude: {e}"
        os.close(slave)
        slave = -1
        return drive(master, proc, timeout)
    except Exception as e:
        return f"error {type(e).__name__}"
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
        for fd in (master, slave):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass


def drive(master: int, proc, timeout: float) -> str | None:
    """The screen loop of use_free_reset: one state per screen, the screen text cleared after each key."""
    state, raw = "start", ""
    deadline = time.monotonic() + timeout
    quiet = time.monotonic()
    nxt = {"start": "picker", "picker": "confirm", "confirm": "done"}
    while True:
        now = time.monotonic()
        if now >= deadline:
            return f"timed out waiting for the {state} screen"
        ready, _, _ = select.select([master], [], [], min(0.3, deadline - now))
        if ready:
            try:
                data = os.read(master, 65536)
            except OSError as e:
                data = b"" if e.errno == errno.EIO else None
                if data is None:
                    raise
            if not data:
                return "claude closed before the reset was used"
            raw += data.decode("utf-8", "replace")
            quiet = time.monotonic()
        elif proc.poll() is not None:
            return "claude closed before the reset was used"
        screen = squash(raw)
        action, value = decide(state, screen)
        if action == "stop":
            return value
        if action == "done":
            return None
        if action == "send":
            if state == "start":
                os.write(master, value.encode())
                time.sleep(0.5)
                os.write(master, b"\r")
            else:
                os.write(master, value.encode())
            state, raw = nxt[state], ""
            quiet = time.monotonic()
            continue
        if screen and time.monotonic() - quiet >= (DONE_IDLE_S if state == "done" else IDLE_S):
            return "no weekly reset option on the screen" if "whichreset" in screen.lower() else f"unknown screen: {screen[-60:]}"
