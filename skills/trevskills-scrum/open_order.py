#!/usr/bin/env python3
"""Put a One With Arts order on one of Trevor's Macs' screens, from the phone connector (open_order) or the CLI.

  python3 open_order.py --order TEXT --mac main|shop [--dry-run]

open-order-lookup.mjs reads the order, or every open order, from prod read-only. An order of digits is an order id;
other text is matched here against open orders' nickname, customer name and company, misspellings included.

Stdlib only. Env: SCRUM_OWA_DIR (the onewitharts checkout), SCRUM_OPEN_ORDER_LOOKUP (a command run instead of
`node open-order-lookup.mjs`), SCRUM_OPEN_ORDER_ROWS (fixture rows passed as --rows), SCRUM_ORDERS_DIGEST_CACHE (the
digest cache file; a test run with none set reads and refreshes nothing).

orders_by_column, the connector's owa_orders action, lists the open orders under the dashboard's column titles.
"""
import argparse, difflib, json, os, re, shlex, shutil, signal, subprocess, sys, threading, time  # noqa: E401
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mcp_bridge import UV_EXTRA_DIRS  # noqa: E402  node sits beside uv, off the LaunchAgent's PATH
from ink_label import owa_dir  # noqa: E402  the one onewitharts checkout path and its SCRUM_OWA_DIR override

# Mac name: (ssh alias, or None for this Mac; the account open-link opens the order in). Only Trevor's own Macs.
MACS = {"main": (None, "owa"), "shop": ("shopmac", "owa")}
LOOKUP = HERE / "open-order-lookup.mjs"
LOOKUP_TIMEOUT = 20
DB_URL = re.compile(r"(?:prisma\+postgres|postgres(?:ql)?)://\S+")
ORDER_ID = re.compile(r"#?(\d+)")
ID_MAX = 2**31 - 1  # Order.id is a Postgres int
OPEN_STATES = range(1, 6)  # ORDER_STEP in onewitharts src/lib/orderStates.ts: 0 archived, 6 completed
CLOSED_STATES = {0: "archived", 6: "completed"}
NOTHING = "Nothing was opened."
FUZZY = 0.7  # difflib ratio for a misspelled word: Compro to Compa is 0.73, Zebra to any of them under 0.5
FILLER = {"the", "order", "orders", "for"}  # "the Compa order" said aloud
CHOICES_MAX = 10  # choices read back by voice
DASHBOARD = "https://onewitharts.com/admin/dashboard?view=orders&orderId={id}"
# The order's public page, onewitharts src/app/(pages)/order/[id]/page.tsx: no sign-in (proxy.ts guards /admin).
PUBLIC = "https://onewitharts.com/order/{id}"
PUBLIC_URL = r"https://(www\.)?onewitharts\.com/order/{id}([/?#]|$)"
LOCKED_KEY = "<key>CGSSessionScreenIsLocked</key>"  # `ioreg -n Root -d1 -a` has <true/> after it while locked
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
MAC_TIMEOUT = 30
ACTIVATE = 'tell application "Google Chrome" to activate'
# A dashboard URL on order {id}: www or not, its query in any order, never orderId=5600 for 560. An ERE that
# Python's re reads the same.
DASHBOARD_URL = r"https://(www\.)?onewitharts\.com/admin/dashboard/?\?([^#]*&)?orderId={id}([&#]|$)"
# Every Chrome tab as "<window id> <tab index> <URL>" lines, front window first; nothing when Chrome is not running.
TABS = """if application "Google Chrome" is running then
tell application "Google Chrome"
set out to ""
repeat with w in windows
set urls to URL of every tab of w
repeat with i from 1 to count of urls
set out to out & ((id of w) as text) & " " & i & " " & (item i of urls) & linefeed
end repeat
end repeat
return out
end tell
end if"""
# Tab <index> of window <id> becomes its window's active tab and the window comes to the front, as open-link
# raises a window (un-minimized, index 1, Chrome activated).
RAISE = """on run argv
tell application "Google Chrome"
set w to window id ((item 1 of argv) as integer)
if minimized of w then set minimized of w to false
set active tab index of w to ((item 2 of argv) as integer)
set index of w to 1
activate
end tell
end run"""
# The front window's active tab as "<URL><tab><title>", read once it has loaded and its URL holds the argument as
# given (`orderId=560`, `/order/560`; '' is any URL, since in AppleScript "abc" contains "" is false), or after
# FRONT_TRIES tries FRONT_DELAY s apart whatever it is: within 3 s, as each try costs up to 0.08 s besides its delay
# (12 tries took 3.68 s and 9 took 2.84 to 3.01 s on the main Mac, 2026-12-21); nothing when Chrome has no window.
# `character id 9`, since inside the tell, `tab` is Chrome's tab class.
FRONT_TRIES, FRONT_DELAY = 8, 0.25
FRONT = f"""on run argv
if application "Google Chrome" is not running then return ""
tell application "Google Chrome"
repeat {FRONT_TRIES} times
if (count of windows) > 0 then
set t to active tab of front window
if not (loading of t) and ((item 1 of argv) is "" or (URL of t) contains (item 1 of argv)) then exit repeat
end if
delay {FRONT_DELAY}
end repeat
if (count of windows) is 0 then return ""
set t to active tab of front window
return (URL of t) & (character id 9) & (title of t)
end tell
end run"""


class OrderError(Exception):
    """A refused call or a failed open. Its text says why."""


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


def open_quotes():
    """The open orders not yet paid (1 Needs Review, 2 Awaiting Payment)."""
    return [o for o in _lookup("--open") if o["stateId"] in (1, 2)]


DIGEST_REFRESH = 300  # s: the cache is refilled in the background once it is older than this
DIGEST_STALE = 900  # s: a cache older than this is labeled as possibly out of date
PRINTING_STATES = (3, 4)  # in queue and ready for pickup: the orders on the press or the shelf, listed first
DUE_FORMAT = "%b %d, %Y"  # open-order-lookup.mjs writes due as `Dec 30, 2026`
OTHERS_HEAD = "Also open (in review, quoted or picked up):"
PACIFIC = ZoneInfo("America/Los_Angeles")
# State id: the orders board's column title, in board order. A copy of ORDER_STATE_COLUMNS in onewitharts
# src/lib/orderStates.ts, which Python cannot import: a column renamed there needs the same edit here.
COLUMNS = {1: "Needs Review", 2: "Awaiting Payment", 3: "Print Ready", 4: "Pick Up Ready", 5: "Payment Needed"}
_refresh_lock = threading.Lock()


def _digest_cache():
    """The digest cache file, or None in a test run with no SCRUM_ORDERS_DIGEST_CACHE (so no test reads prod)."""
    env = os.environ.get("SCRUM_ORDERS_DIGEST_CACHE")
    if env:
        return Path(env)
    if "unittest" in sys.modules:
        return None
    return Path.home() / ".cache" / "trevskills-scrum" / "orders-digest.json"


def _read_cache(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) and isinstance(data.get("at"), (int, float)) else None
    except (OSError, ValueError):
        return None


def _refresh_digest(path):
    """Run the digest lookup and write its orders, or its failure with the time and first error line, to `path`.
    Returns what this read got, written or not, or None when another refresh is running."""
    if not _refresh_lock.acquire(blocking=False):
        return None  # one lookup at a time
    data = None
    try:
        try:
            data = {"at": time.time(), "ok": True, "orders": _lookup("--digest")}
        except OrderError as e:
            said = DB_URL.sub("[redacted]", str(e).splitlines()[0]).replace(f" {NOTHING}", "")
            data = {"at": time.time(), "ok": False, "error": said}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001 - a background refresh never takes the connector down
        if data is None:  # the lookup itself broke; with data read, only the cache write did
            said = DB_URL.sub("[redacted]", (str(e).splitlines() or [e.__class__.__name__])[0])
            data = {"at": time.time(), "ok": False, "error": said}
    finally:
        _refresh_lock.release()
    return data


def _pacific(at):
    return datetime.fromtimestamp(at, PACIFIC).strftime("%b %-d, %Y %-I:%M %p %Z")


def _digest_name(o):
    nick = (o.get("nickname") or "").strip()
    who = customer(o)
    return " ".join([f"#{o['id']}"] + ([f'"{nick}"'] if nick and nick != who else []) + [who])


def _pieces(o):
    return f"{o.get('totalQty') if o.get('totalQty') is not None else '?'} pieces"


def _digest_order(o):
    state = o.get("stateName") or f"state {o.get('stateId')}"
    lines = [_digest_name(o) + f": {state}, " + (f"due {o['due']}" if o.get("due") else "no due date") + f", {_pieces(o)}"]
    items = [f"{i.get('qty') or 0} {i.get('style') or 'garment'}" + (f" {i['color']}" if i.get("color") else "")
             for i in o.get("items") or []]
    if items:
        lines.append("  Garments: " + "; ".join(items))
    prints = [f"{p.get('location') or 'print'}, {p.get('colorCount')} color" + ("" if p.get("colorCount") == 1 else "s")
              + (f", {p['inkType']}" if p.get("inkType") else "") for p in o.get("prints") or []]
    if prints:
        lines.append("  Prints: " + "; ".join(prints))
    return "\n".join(lines)


def _due_order(o):
    """Soonest due first; no due date, or one that does not read as `Dec 30, 2026`, after the dated ones; ties by number."""
    try:
        due = datetime.strptime(o.get("due"), DUE_FORMAT)
    except (TypeError, ValueError):
        due = None
    return due is None, due or datetime.min, o["id"]


def orders_digest_parts():
    """The "Open orders" block every chat starts with, in three parts: its head line (the whole answer when the cache is
    missing, failed or empty), the in queue and ready orders (states 3 and 4) soonest due first with their Garments and
    Prints lines, and one line (number, name, pieces) for each other open order. From the cache file only, so it returns
    at once; a cache missing or older than DIGEST_REFRESH s starts a background refresh."""
    path = _digest_cache()
    data = _read_cache(path) if path else None
    if path and (data is None or time.time() - data["at"] > DIGEST_REFRESH):
        threading.Thread(target=_refresh_digest, args=(path,), daemon=True).start()
    if data is None:
        return "Open orders: not loaded yet. Say so, and try again in a minute; never guess at an order.", [], []
    when = _pacific(data["at"])
    old = ", may be out of date" if time.time() - data["at"] > DIGEST_STALE else ""
    head = f"Open orders, read at {when} (Pacific){old}"
    if not data.get("ok"):
        return f"{head}\nopen orders could not be read at {when}: {data.get('error') or 'unknown error'}", [], []
    orders = data.get("orders") or []
    note = "Completed and archived orders are not listed; look one up when he asks."
    if not orders:
        return f"{head}\nNo open orders. {note}", [], []
    printing = sorted((o for o in orders if o.get("stateId") in PRINTING_STATES), key=_due_order)
    others = sorted((o for o in orders if o.get("stateId") not in PRINTING_STATES), key=lambda o: o["id"])
    return (f"{head}, states 1 to 5, in queue and ready first, soonest due first. {note}",
            [_digest_order(o) for o in printing], [f"{_digest_name(o)}: {_pieces(o)}" for o in others])


def orders_digest_text():
    """The whole "Open orders" block, uncapped: the phone rules note and the connector's opening text end with it."""
    head, printing, others = orders_digest_parts()
    return "\n".join([head, *printing, *([OTHERS_HEAD, *others] if others else [])])


def _count(number, noun):
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _wanted_columns(column):
    """COLUMNS, or only the one `column` names, whatever its case, spaces or punctuation."""
    refused = f"column must be one of {', '.join(COLUMNS.values())}"
    if column is not None and not isinstance(column, str):
        raise OrderError(f"{refused}, as text.")
    if column is None or not column.strip():
        return COLUMNS
    for state, title in COLUMNS.items():
        if "".join(words(column)) == "".join(words(title)):
            return {state: title}
    raise OrderError(f"{refused}, not {column!r}.")


def orders_by_column(column=None):
    """The open orders under the dashboard's column titles (COLUMNS), or under the one `column` names, soonest due
    first. Raises OrderError for a `column` that names none."""
    wanted = _wanted_columns(column)
    path = _digest_cache()
    data = _read_cache(path) if path else None
    if path and (data is None or time.time() - data["at"] > DIGEST_REFRESH):
        data = _refresh_digest(path) or _read_cache(path)
    if data is None:
        return "Open orders: not loaded yet. Say so, and try again in a minute; never guess at an order."
    when = _pacific(data["at"])
    if not data.get("ok"):
        return f"Open orders could not be read at {when} (Pacific): {data.get('error') or 'unknown error'}"
    old = ", may be out of date" if time.time() - data["at"] > DIGEST_STALE else ""
    lines = [f"Open orders by column, read at {when} (Pacific){old}. Archived and completed orders are not listed."]
    orders = data.get("orders") or []
    if not any(o.get("stateId") in COLUMNS for o in orders):
        return "\n".join([*lines, "No open orders."])
    for state, title in wanted.items():
        inside = sorted((o for o in orders if o.get("stateId") == state), key=_due_order)
        if not inside:
            lines.append(f"{title}: no orders.")
            continue
        pieces = sum(o.get("totalQty") or 0 for o in inside)
        lines.append(f"{title}: {_count(len(inside), 'order')}, {_count(pieces, 'piece')}")
        lines.extend(_digest_order(o) for o in inside)
    return "\n".join(lines)


def customer(o):
    """The company and the customer's name, else the order nickname."""
    person = " ".join(p.strip() for p in (o.get("firstName"), o.get("lastName")) if p)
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
    hits = match(text, _lookup("--open"))
    if len(hits) == 1:
        return hits[0]
    if not hits:
        return f"No open order matches '{text}'. {NOTHING}"
    hits.sort(key=lambda o: -o["id"])
    lines = [f"{len(hits)} open orders match '{text}':"] + [f"- {choice(o)}" for o in hits[:CHOICES_MAX]]
    if len(hits) > CHOICES_MAX:
        lines.append(f"- and {len(hits) - CHOICES_MAX} more")
    return "\n".join(lines + [f"Say which order number to open. {NOTHING}"])


def words(text):
    """Lowercase words with punctuation gone: % and _ split words like any other mark, so they never act as
    wildcards. An apostrophe joins its word (O'Brien is obrien)."""
    return re.findall(r"[^\W_]+", (text or "").casefold().replace("'", "").replace("\u2019", ""))


def match(text, orders):
    """The orders whose nickname, first and last name and company hold every word of `text` (filler words like
    "the" and "order" left out): those where every word is exact if any are, else those where every word is
    within difflib's ratio FUZZY of one of theirs."""
    wanted = [w for w in words(text) if w not in FILLER]
    if not wanted:
        return []
    pools = [(o, set(words(" ".join(str(o.get(k) or "") for k in ("nickname", "firstName", "lastName", "company")))))
             for o in orders]
    exact = [o for o, pool in pools if all(w in pool for w in wanted)]
    if exact:
        return exact
    return [o for o, pool in pools
            if all(any(difflib.SequenceMatcher(None, w, p).ratio() >= FUZZY for p in pool) for w in wanted)]


def choice(o):
    """One line of a choices answer: order number, customer, nickname, due date."""
    nick = (o.get("nickname") or "").strip()
    name = customer(o) + (f' "{nick}"' if nick and nick != customer(o) else "")
    return f"#{o['id']} {name}, " + (f"due {o['due']}" if o.get("due") else "no due date")


def _osa(script):
    """`osascript -e '<script>'` for a shell line; the AppleScript holds no single quote, so it needs no escaping."""
    assert "'" not in script, script
    return f"osascript -e '{script}'"


def _open_link(account, url, indent):
    """Shell lines that open `url` through open-link and bring Chrome to the front, or print FAIL and stop."""
    return [indent + line for line in [
        f"said=$(~/.local/bin/open-link {account} '{url}' 2>&1 </dev/null); rc=$?",
        """if [ "$rc" != 0 ]; then printf 'FAIL open-link exit %s: %s\\n' "$rc" "$(printf %s "$said" | tail -n 1)"; exit 0; fi""",
        f"{_osa(ACTIVATE)} </dev/null >/dev/null 2>&1",
    ]]


def remote_script(oid, account):
    """The one shell script run on the Mac for order `oid` (an int from the lookup; no caller text reaches it).
    A locked Mac stops it before anything changes. Otherwise it wakes the display, then brings a Chrome tab already
    on the order to the front of its window and that window to the front, else opens the dashboard link through
    open-link, and reads the front tab back. When that tab has left the dashboard for another onewitharts.com page
    (the sign-in page), it opens the order's public page too and reads the front tab again. It prints STATE, FAIL
    and FRONT lines for open_order to read, and never closes, moves or reloads a tab."""
    oid = int(oid)
    tab = "^[0-9]+ [0-9]+ " + DASHBOARD_URL.format(id=oid)
    return "\n".join([
        'PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH',
        f"if ioreg -n Root -d1 -a 2>/dev/null </dev/null | grep -A1 '{LOCKED_KEY}' | grep -q '<true/>'; then",
        "  echo 'STATE locked'; exit 0",
        "fi",
        "caffeinate -u -t 5 </dev/null >/dev/null 2>&1 &",
        f"tabs=$({_osa(TABS)} 2>/dev/null </dev/null)",
        f"""hit=$(printf '%s\\n' "$tabs" | grep -E '{tab}' | head -n 1)""",
        'if [ -n "$hit" ]; then',
        f"""  {_osa(RAISE)} "$(printf %s "$hit" | cut -d ' ' -f 1)" "$(printf %s "$hit" | cut -d ' ' -f 2)" \\""",
        "    </dev/null >/dev/null 2>&1",
        "  echo 'STATE reused'",
        "else",
        *_open_link(account, DASHBOARD.format(id=oid), "  "),
        "  echo 'STATE opened'",
        "fi",
        f"front=$({_osa(FRONT)} 'orderId={oid}' 2>/dev/null </dev/null)",
        """printf 'FRONT %s\\n' "$front\"""",
        'case "$front" in',
        "  https://onewitharts.com/admin/dashboard*|https://www.onewitharts.com/admin/dashboard*) ;;",
        "  https://onewitharts.com/*|https://www.onewitharts.com/*)",
        *_open_link(account, PUBLIC.format(id=oid), "    "),
        "    echo 'STATE public'",
        f"""    printf 'FRONT %s\\n' "$({_osa(FRONT)} '/order/{oid}' 2>/dev/null </dev/null)\"""",
        "    ;;",
        "esac",
    ]) + "\n"


def dry_run_script(oid):
    """The read-only script a dry run runs on the Mac: the lock check, the tab read and the front tab, as
    remote_script reads them. No wake, no open-link, no raise."""
    oid = int(oid)
    tab = "^[0-9]+ [0-9]+ " + DASHBOARD_URL.format(id=oid)
    return "\n".join([
        'PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH',
        f"if ioreg -n Root -d1 -a 2>/dev/null </dev/null | grep -A1 '{LOCKED_KEY}' | grep -q '<true/>'; then",
        "  echo 'STATE locked'; exit 0",
        "fi",
        f"tabs=$({_osa(TABS)} 2>/dev/null </dev/null)",
        f"""if printf '%s\\n' "$tabs" | grep -Eq '{tab}'; then echo 'STATE would-reuse'; else echo 'STATE would-open'; fi""",
        f"""printf 'FRONT %s\\n' "$({_osa(FRONT)} '' 2>/dev/null </dev/null)\"""",
    ]) + "\n"


def _tool(name):
    fake = os.environ.get("SCRUM_OPEN_ORDER_BIN")
    return str(Path(fake) / name) if fake else {"ssh": "/usr/bin/ssh", "sh": "/bin/sh"}[name]


def _on_mac(mac, script, oid):
    """The script's stdout, run in one shell on the Mac: over one ssh call, or in /bin/sh here for a local Mac.
    The shell and all it started are stopped after MAC_TIMEOUT seconds; nothing is left behind for a retry."""
    if "unittest" in sys.modules and not os.environ.get("SCRUM_OPEN_ORDER_BIN"):
        raise OrderError("A test may not reach a real Mac: set SCRUM_OPEN_ORDER_BIN to a folder of fake Mac commands.")
    alias = MACS[mac][0]
    if alias is None:
        cmd = [_tool("sh"), "-c", script]
    else:
        cmd = [_tool("ssh"), *SSH_OPTIONS, alias, "/bin/sh -c " + shlex.quote(script)]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    try:
        out, err = proc.communicate(timeout=MAC_TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        away = " is asleep or not reachable: it" if alias else ""
        raise OrderError(f"The {mac} Mac{away} gave no answer in {MAC_TIMEOUT} s, so order #{oid} may not be on its "
                         "screen.") from None
    if proc.returncode != 0:
        said = ((err or out).strip().splitlines() or [f"exit {proc.returncode}"])[-1]
        if alias and proc.returncode == 255:  # ssh's own failure: no connection, so nothing ran there
            raise OrderError(f"The {mac} Mac is asleep or not reachable ({said}). {NOTHING}")
        raise OrderError(f"The {mac} Mac's shell failed ({said}), so order #{oid} may not be on its screen.")
    return out


def _dry_run_answer(state, who, mac, seen):
    if state == ["locked"]:
        return f"Dry run: the {mac} Mac is locked, so {who} would not open. Nothing changed."
    if state == ["would-reuse"]:
        return f"Dry run: would bring the open tab of {who} to the front on the {mac} Mac. {seen[0].upper()}{seen[1:]} " \
               "Nothing changed."
    if state == ["would-open"]:
        return f"Dry run: would open {who} on the {mac} Mac; no tab of it is open there. {seen[0].upper()}{seen[1:]} " \
               "Nothing changed."
    raise OrderError(f"The {mac} Mac gave no answer to the dry run.")


def open_order(order, mac, dry_run=False):
    """The answer text for putting `order` (an order number or a customer name) on `mac`'s screen. Raises OrderError
    on a refused call or a failed open."""
    order, mac = _checked(order, mac)
    found = find(order)
    if isinstance(found, str):
        return found
    oid = int(found["id"])
    out = _on_mac(mac, dry_run_script(oid) if dry_run else remote_script(oid, MACS[mac][1]), oid)
    states = [line[6:] for line in out.splitlines() if line.startswith("STATE ")]
    failed = [line[5:] for line in out.splitlines() if line.startswith("FAIL ")]
    fronts = [line[6:] for line in out.splitlines() if line.startswith("FRONT")]
    url, _, title = (fronts[-1] if fronts else "").partition("\t")
    seen = f"its front Chrome tab is {url}." if url else "its front Chrome tab could not be read."
    who = f"order #{oid} ({customer(found)})"
    if dry_run:
        return _dry_run_answer(states[-1:], who, mac, seen)
    if failed:
        raise OrderError(f"On the {mac} Mac, {failed[-1]}. Order #{oid} is not on its screen.")
    if states[-1:] == ["locked"]:
        return f"The {mac} Mac is locked, so {who} is not on its screen. Unlock it and ask again."
    if states[-1:] not in (["opened"], ["reused"], ["public"]):
        raise OrderError(f"The {mac} Mac gave no answer ({out.strip()[-200:] or 'no output'}).")
    if states[-1] == "public":
        signed_out = "Its Chrome is not signed in to the dashboard."
        if not re.match(PUBLIC_URL.format(id=oid), url):
            return f"Could not confirm the public page of {who} is on the {mac} Mac's screen: {seen} {signed_out}"
        return f"Opened the public page of {who} on the {mac} Mac: {title}. {signed_out}"
    if not re.match(DASHBOARD_URL.format(id=oid), url):
        return f"Could not confirm {who} is on the {mac} Mac's screen: {seen}"
    reused = " Its tab was already open, so no new tab was made." if states[-1] == "reused" else ""
    return f"Opened {who} on the {mac} Mac: {title}{'.' if reused else ''}{reused}"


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
