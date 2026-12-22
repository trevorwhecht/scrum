#!/usr/bin/env python3
"""Put a One With Arts order on one of Trevor's Macs' screens, from the phone connector (open_order) or the CLI.

  python3 open_order.py --order TEXT --mac main|shop [--dry-run]

open-order-lookup.mjs reads the order, or every open order, from prod read-only. An order of digits is an order id;
other text is matched here against open orders' nickname, customer name and company, misspellings included.

Stdlib only. Env: SCRUM_OWA_DIR (the onewitharts checkout), SCRUM_OPEN_ORDER_LOOKUP (a command run instead of
`node open-order-lookup.mjs`), SCRUM_OPEN_ORDER_ROWS (fixture rows passed as --rows).
"""
import argparse, json, os, re, shlex, shutil, signal, subprocess, sys, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mcp_bridge import UV_EXTRA_DIRS  # noqa: E402  node sits beside uv, off the LaunchAgent's PATH

# Mac name: (ssh alias, or None for this Mac; the account open-link opens the order in). Only Trevor's own Macs.
MACS = {"main": (None, "owa"), "shop": ("shopmac", "owa")}
LOOKUP = HERE / "open-order-lookup.mjs"
OWA_DIR_DEFAULT = Path.home() / "Developer" / "repos" / "nextjs" / "onewitharts"
LOOKUP_TIMEOUT = 20
DB_URL = re.compile(r"(?:prisma\+postgres|postgres(?:ql)?)://\S+")
ORDER_ID = re.compile(r"#?(\d+)")
ID_MAX = 2**31 - 1  # Order.id is a Postgres int
OPEN_STATES = range(1, 6)  # ORDER_STEP in onewitharts src/lib/orderStates.ts: 0 archived, 6 completed
CLOSED_STATES = {0: "archived", 6: "completed"}
NOTHING = "Nothing was opened."
DASHBOARD = "https://onewitharts.com/admin/dashboard?view=orders&orderId={id}"
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
MAC_TIMEOUT = 30
ACTIVATE = 'tell application "Google Chrome" to activate'


class OrderError(Exception):
    """A refused call or a failed open. Its text says why."""


def owa_dir():
    return Path(os.environ.get("SCRUM_OWA_DIR") or OWA_DIR_DEFAULT).expanduser()


def _checked(order, mac):
    if order is not None and not isinstance(order, str):
        raise OrderError("order must be text: an order number or a customer name.")
    if order is None or not order.strip():
        raise OrderError("order is blank. Give an order number or a customer name.")
    if mac is None or mac == "":
        raise OrderError(f"mac is required: {' or '.join(MACS)}.")
    if not isinstance(mac, str) or mac not in MACS:
        raise OrderError(f"mac must be {' or '.join(MACS)}, not {mac!r}.")
    return order.strip(), mac


def _lookup_command(owa):
    if not owa.is_dir():
        raise OrderError(f"The onewitharts checkout {owa} is missing, so there is no order lookup. {NOTHING}")
    if not (owa / "node_modules").is_dir():
        raise OrderError(f"{owa / 'node_modules'} is missing; run npm install in {owa}. {NOTHING}")
    custom = os.environ.get("SCRUM_OPEN_ORDER_LOOKUP")
    if custom:
        return shlex.split(custom)
    node = shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), *UV_EXTRA_DIRS]))
    if not node:
        raise OrderError("node was not found on PATH or in " + ", ".join(UV_EXTRA_DIRS) + f". {NOTHING}")
    return [node, str(LOOKUP)]


def _lookup(*args):
    """The lookup's orders for `--id N` or `--open`: one node process, stopped with all it started after
    LOOKUP_TIMEOUT seconds."""
    owa = owa_dir()
    cmd = _lookup_command(owa) + ["--owa-dir", str(owa), *args]
    if os.environ.get("SCRUM_OPEN_ORDER_ROWS"):
        cmd += ["--rows", os.environ["SCRUM_OPEN_ORDER_ROWS"]]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    try:
        out, err = proc.communicate(timeout=LOOKUP_TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise OrderError(f"The order lookup gave no answer in {LOOKUP_TIMEOUT} s. {NOTHING}") from None
    if proc.returncode != 0:
        text = (err or out).strip()
        said = DB_URL.sub("[redacted]", text.splitlines()[-1]) if text else f"exit {proc.returncode}"
        raise OrderError(f"The order lookup failed: {said.removeprefix('open-order-lookup: ')}. {NOTHING}")
    try:
        return json.loads(out.strip().splitlines()[-1])["orders"]
    except (ValueError, IndexError, KeyError, TypeError):
        raise OrderError(f"The order lookup gave no answer. {NOTHING}") from None


def customer(o):
    """The company and the customer's name, else the order nickname."""
    person = " ".join(p for p in (o.get("firstName"), o.get("lastName")) if p and p.strip())
    return ", ".join(p.strip() for p in (o.get("company"), person) if p and p.strip()) or (o.get("nickname") or "").strip() \
        or "no name"


def find(text):
    """The open order `text` names, or the answer when it names none or several, or a closed one."""
    text = text.strip()
    by_id = ORDER_ID.fullmatch(text)
    if by_id:
        oid = int(by_id.group(1))
        rows = _lookup("--id", str(oid)) if 1 <= oid <= ID_MAX else []
        if not rows:
            return f"No order #{oid}. {NOTHING}"
        o = rows[0]
        if o["stateId"] not in OPEN_STATES:
            state = CLOSED_STATES.get(o["stateId"], f"in state {o['stateId']}")
            return f"Order #{oid} ({customer(o)}) is {state}, so it is not open. {NOTHING}"
        return o
    hits = [o for o in _lookup("--open") if text.casefold() in customer(o).casefold()]
    if len(hits) == 1:
        return hits[0]
    return f"No open order matches '{text}'. {NOTHING}"


def remote_script(oid, account):
    """The one shell script run on the Mac for order `oid` (an int from the lookup; no caller text reaches it):
    wake the display, open the dashboard link through open-link, bring Chrome to the front. It prints STATE and
    FAIL lines for open_order to read."""
    dash = DASHBOARD.format(id=int(oid))
    return "\n".join([
        'PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH',
        "caffeinate -u -t 5 </dev/null >/dev/null 2>&1 &",
        f"said=$(~/.local/bin/open-link {account} '{dash}' 2>&1 </dev/null); rc=$?",
        'if [ "$rc" != 0 ]; then echo "FAIL open-link exit $rc: $(printf %s "$said" | tail -n 1)"; exit 0; fi',
        f"osascript -e '{ACTIVATE}' >/dev/null 2>&1",
        "echo 'STATE opened'",
    ]) + "\n"


def _tool(name):
    fake = os.environ.get("SCRUM_OPEN_ORDER_BIN")
    return str(Path(fake) / name) if fake else {"ssh": "/usr/bin/ssh", "sh": "/bin/sh"}[name]


def _on_mac(mac, script):
    """The script's stdout, run in one shell on the Mac: over one ssh call, or in /bin/sh here for a local Mac."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_OPEN_ORDER_BIN"):
        raise OrderError("A test may not reach a real Mac: set SCRUM_OPEN_ORDER_BIN to a folder of fake Mac commands.")
    alias = MACS[mac][0]
    if alias is None:
        cmd = [_tool("sh"), "-c", script]
    else:
        cmd = [_tool("ssh"), *SSH_OPTIONS, alias, "/bin/sh -c " + shlex.quote(script)]
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=MAC_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise OrderError(f"The {mac} Mac gave no answer in {MAC_TIMEOUT} s.") from None
    if proc.returncode != 0:
        said = ((proc.stderr or proc.stdout).strip().splitlines() or [f"exit {proc.returncode}"])[-1]
        raise OrderError(f"The {mac} Mac's shell failed ({said}).")
    return proc.stdout


def open_order(order, mac, dry_run=False):
    """The answer text for putting `order` (an order number or a customer name) on `mac`'s screen. Raises OrderError
    on a refused call or a failed open."""
    order, mac = _checked(order, mac)
    found = find(order)
    if isinstance(found, str):
        return found
    oid = int(found["id"])
    out = _on_mac(mac, remote_script(oid, MACS[mac][1]))
    states = [line[6:] for line in out.splitlines() if line.startswith("STATE ")]
    failed = [line[5:] for line in out.splitlines() if line.startswith("FAIL ")]
    if failed:
        raise OrderError(f"On the {mac} Mac, {failed[-1]}. Order #{oid} is not on its screen.")
    if states[-1:] != ["opened"]:
        raise OrderError(f"The {mac} Mac gave no answer ({out.strip()[-200:] or 'no output'}).")
    return f"Sent order #{oid} ({customer(found)}) to the {mac} Mac."


def main(argv=None):
    p = argparse.ArgumentParser(description="Put a One With Arts order on a Mac's screen.")
    p.add_argument("--order", required=True, help="order number or customer name")
    p.add_argument("--mac", required=True, help=" or ".join(MACS))
    p.add_argument("--dry-run", action="store_true", help="look it up and read the Mac's tabs; open nothing")
    a = p.parse_args(argv)
    started = time.monotonic()
    try:
        answer = open_order(a.order, a.mac, dry_run=a.dry_run)
    except OrderError as e:
        print(json.dumps({"error": str(e), "seconds": round(time.monotonic() - started, 2)}))
        return 1
    print(json.dumps({"answer": answer, "seconds": round(time.monotonic() - started, 2)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
