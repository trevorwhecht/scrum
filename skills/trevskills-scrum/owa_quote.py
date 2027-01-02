#!/usr/bin/env python3
"""Edit a One With Arts quote through the app's agent API, for the direct tasks in direct-tasks.json (job 3421).

  owa_quote.py <art|ink|color|shirt|sizes|quantity|version|copy> --order=N [--line=N|all] [--location=L] [--art=P]
               [--colors=N] [--color=C] [--style=S] [--sizes=T] [--qty=N] [--yes=yes] [--again=again] [--dev]

Without --yes=yes an edit of an existing quote only reads it and says what it would do. With it, the script writes a
snapshot file, sends the customer's picks (never a money field: the app prices), reads the quote back and checks the
mockups. A copy makes one new quote. Every outcome it understands is a plain sentence and exit 0, so the dashboard does
not turn it into a job that redoes the edit by hand.

Routes (only these, none sends the customer anything): GET /api/quotes/agent/lines, POST /api/quotes/agent/update (a
body with `lines: []` writes nothing), POST /api/quotes/agent/clone, GET /api/quotes/agent/link?mockups=1, the
unconfirmed preview of POST /api/orders/agent/discount and, through owa_center.py after a save or a copy, the public GET
/api/orders/<n>/public and the photo and mockup files (no token).

Stdlib only. Env: SCRUM_OWA_URL (the app; with --dev it must be localhost or 127.0.0.1), SCRUM_OWA_DIR (the onewitharts
checkout holding .env.prod, or .env.local with --dev), SCRUM_OWA_QUOTE_DIR (snapshots, locks and the copy record).
"""
import argparse, base64, contextlib, fcntl, hashlib, http.client, json, os, re, stat, sys, time, urllib.error, urllib.parse, urllib.request  # noqa: E401
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import owa_center  # noqa: E402
from ink_label import owa_dir  # noqa: E402
from mcp_bridge import OWA_URL  # noqa: E402

LINES, UPDATE, CLONE, LINK, DISCOUNT = ("/api/quotes/agent/lines", "/api/quotes/agent/update", "/api/quotes/agent/clone",
                                        "/api/quotes/agent/link", "/api/orders/agent/discount")
ALLOWED = {("GET", LINES), ("POST", UPDATE), ("POST", CLONE), ("GET", LINK), ("POST", DISCOUNT)}
KINDS = ("art", "ink", "color", "shirt", "sizes", "quantity", "version", "copy")
DEV_URL = "http://localhost:3000"
BUDGET = 80  # s in all: the dashboard stops a slow direct run at task_size.SLOW_TIMEOUT_MAX (90)
UPDATE_WAIT = 65  # s: the app's update may remake mockups for up to 60 s
READ_WAIT = 20
LOCK_WAIT = 60
ART_MAX = 3 * 1024 * 1024
ART_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml"}
ART_DIRS = ("~/Downloads", "~/Desktop", "~/Documents")  # where a bare art file name is looked for (SCRUM_OWA_ART_DIRS overrides)
COPY_HOURS = 24
LOCATIONS = {"front": "front", "back": "back", "leftsleeve": "leftSleeve", "rightsleeve": "rightSleeve"}
TOKEN_NAME = "AGENT_API_TOKEN"


class Refuse(Exception):
    """A plain sentence to print: a refusal, a missing input or an outcome that is not a save."""


class NoAnswer(Exception):
    """The app gave no clear answer (no connection, a cut-off reply, a 5xx, a body that is not JSON)."""


def norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def money(n):
    return f"${n:,.2f}" if isinstance(n, (int, float)) else "unknown"


# --- where and who ---

def base_url(dev):
    given = os.environ.get("SCRUM_OWA_URL")
    if not dev:
        return (given or OWA_URL).rstrip("/")
    url = (given or DEV_URL).rstrip("/")
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or parts.hostname not in ("localhost", "127.0.0.1"):
        raise Refuse(f"--dev only runs against a local app (localhost or 127.0.0.1), not {parts.hostname or url}. "
                     "Nothing was read or saved.")
    return url


def read_token(dev):
    """AGENT_API_TOKEN from the onewitharts checkout's .env.prod (.env.local with --dev), read per call."""
    path = owa_dir() / (".env.local" if dev else ".env.prod")
    try:
        lines = path.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == TOKEN_NAME and value.strip().strip("\"'"):
            return value.strip().strip("\"'")
    raise Refuse(f"{TOKEN_NAME} is not set in {path}, so nothing was read or saved.")


class Api:
    def __init__(self, base, token, deadline):
        self.base, self.token, self.deadline = base, token, deadline

    def call(self, method, path, body=None, query=None, cap=READ_WAIT):
        """(status, JSON object or {}) of one allowed route. NoAnswer when there is no answer to read."""
        if (method, path) not in ALLOWED:
            raise AssertionError(f"{method} {path} is not a route this script may call")
        data = None if body is None else json.dumps(body, sort_keys=True).encode()
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        if path in (UPDATE, DISCOUNT):
            headers["Idempotency-Key"] = "owa-quote-" + hashlib.sha256(data or b"").hexdigest()
        url = self.base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        wait = max(1, min(cap, self.deadline - time.monotonic()))
        try:
            try:
                with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=headers),
                                            timeout=wait) as r:
                    status, raw = r.status, r.read()
            except urllib.error.HTTPError as e:
                status, raw = e.code, e.read()
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise NoAnswer(f"no answer ({e.__class__.__name__})") from None
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        if status >= 500 or not isinstance(obj, dict):
            raise NoAnswer(f"an unclear answer ({status})")
        return status, obj


def refusal(status, obj):
    """The app's own words as they stand, with the choices it names."""
    said = [str(obj.get("error") or f"status {status}")]
    for key in ("availableColors", "availableSizes"):
        if obj.get(key):
            said.append(f"{key}: {', '.join(map(str, obj[key]))}")
    details = obj.get("details") or {}
    said += [*(details.get("formErrors") or []), *(m for ms in (details.get("fieldErrors") or {}).values() for m in ms)]
    text = f"One With Arts said no ({status}): " + "; ".join(said)
    return text if text.endswith((".", "!", "?")) else text + "."


# --- the quote as read ---

def read_quote(api, order):
    """(current total, the lines). The empty update writes nothing and carries the app's own state and payment refusals."""
    try:
        status, obj = api.call("POST", UPDATE, {"orderId": order, "lines": []}, cap=30)
        if status != 200:
            raise Refuse(refusal(status, obj) + " Nothing was saved.")
        total = (obj.get("quote") or {}).get("totalPrice")
        status, obj = api.call("GET", LINES, query={"orderId": order})
        if status != 200:
            raise Refuse(refusal(status, obj) + " Nothing was saved.")
    except NoAnswer as e:
        raise Refuse(f"Could not read quote {order}: One With Arts gave {e}. Nothing was saved.") from None
    return total, [{"lineId": ln["lineId"], "style": ln.get("style"), "vendorCode": ln.get("vendorCode"),
                    "color": ln.get("color"), "qty": ln.get("qty"), "sizes": ln.get("sizes") or {},
                    "prints": ln.get("prints") or []} for ln in obj.get("lines") or []]


def read_mockups(api, order):
    """(link, {(lineId, location): print}) from link?mockups=1."""
    status, obj = api.call("GET", LINK, query={"orderId": order, "mockups": 1})
    if status != 200:
        raise NoAnswer(refusal(status, obj))
    return obj.get("link"), {(p["lineId"], norm(p["location"])): p for p in obj.get("prints") or []}


def sizes_text(sizes):
    return ", ".join(f"{k} {v}" for k, v in sizes.items()) or "no sizes"


def prints_text(prints):
    return ", ".join(f"{p['location']} {p.get('colorCount')} color{'' if p.get('colorCount') == 1 else 's'}" for p in prints) or "no prints"


def describe(order, total, lines):
    rows = [f"Line {n}: {ln['style']} {ln['color']}, {ln['qty']} pieces ({sizes_text(ln['sizes'])}); {prints_text(ln['prints'])}"
            for n, ln in enumerate(lines, 1)]
    return [f"Quote {order}, current total {money(total)}.", *rows]


# --- choosing the line, the print and the art ---

def pick_lines(lines, want, allow_all, order):
    listing = "\n".join(describe(order, None, lines)[1:])
    if not lines:
        raise Refuse(f"Quote {order} has no lines. Nothing was saved.")
    if want == "all":
        if not allow_all:
            raise Refuse(f"This edit takes one line at a time. Say which, for example line 1:\n{listing}\nNothing was saved.")
        return list(lines)
    if want:
        if not 1 <= want <= len(lines):
            raise Refuse(f"Quote {order} has {len(lines)} line(s), not {want}:\n{listing}\nNothing was saved.")
        return [lines[want - 1]]
    if len(lines) == 1:
        return list(lines)
    raise Refuse(f"Quote {order} has {len(lines)} lines. Say which, for example line 1" + (" or all lines" if allow_all else "")
                 + f":\n{listing}\nNothing was saved.")


def pick_location(targets, want, order):
    """The print's location name as the app spells it."""
    shown = [t["prints"] for t in targets]
    if want:
        key = LOCATIONS.get(norm(want))
        if not key:
            raise Refuse(f"Location must be front, back, left sleeve or right sleeve, not {want}. Nothing was saved.")
        have = [p["location"] for ps in shown for p in ps if norm(p["location"]) == norm(key)]
        if not have:
            raise Refuse(f"No chosen line has a {want} print:\n" + "\n".join(describe(order, None, targets)[1:])
                         + "\nNothing was saved.")
        return have[0]
    sets = [{p["location"] for p in ps} for ps in shown]
    if sets and all(len(s) == 1 for s in sets) and len({next(iter(s)) for s in sets}) == 1:
        return next(iter(sets[0]))
    choices = sorted({p["location"] for ps in shown for p in ps})
    raise Refuse("Which print? The choices are: " + (", ".join(choices) or "none (the line has no prints)")
                 + ". Add front, back, left sleeve or right sleeve to the ask. Nothing was saved.")


def art_stat(path):
    """os.stat of the path, None when nothing is there (missing, under a file, a broken link); any other OSError is raised."""
    try:
        return os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def find_art(name):
    """A bare file name (no folder) is looked for in the art folders; one match is the file, none or several is a refusal.
    A folder that cannot be listed or searched is skipped and named in the refusals."""
    dirs = os.environ.get("SCRUM_OWA_ART_DIRS")
    dirs = [d for d in dirs.split(os.pathsep) if d] if dirs else list(ART_DIRS)
    names = [name] if Path(name).suffix.lower() in ART_TYPES else [name + ext for ext in ART_TYPES]
    found, searched, unlistable = [], [], []
    for d in dirs:
        folder = Path(d).expanduser()
        try:  # os.stat, not is_dir/is_file: from Python 3.14 those answer False for a path they may not check
            info = art_stat(folder)
            if info and stat.S_ISDIR(info.st_mode):
                art_stat(os.path.join(folder, "."))  # raises when the folder can be listed but not searched
                matches = []  # added only once every entry was checked
                for p in sorted(folder.iterdir()):
                    if p.name.lower() in {n.lower() for n in names}:
                        info = art_stat(p)
                        if info and stat.S_ISREG(info.st_mode):
                            matches.append(p)
                found += matches
        except OSError:
            unlistable.append(str(folder))
            continue
        searched.append(str(folder))
    skipped = ""
    if unlistable:
        skipped = f" Could not list {', '.join(unlistable)}, so {'it was' if len(unlistable) == 1 else 'they were'} not searched."
    if len(found) > 1:
        raise Refuse(f"More than one art file is named {name}: " + ", ".join(str(p) for p in found) + f".{skipped} Give the full path. Nothing was saved.")
    if unlistable and not searched:
        raise Refuse(f"Could not list {', '.join(unlistable)}, so no art folder was searched for {name}. Give the full path. Nothing was saved.")
    if not found:
        raise Refuse(f"No art file named {name} is in {', '.join(searched)}.{skipped} Nothing was saved.")
    return found[0]


def art_place(text):
    """The https link as given, or the full path of the art file; a bare file name is found in the art folders."""
    text = (text or "").strip()
    if not text:
        raise Refuse("No art was given. Name a file name, a file path or an https link. Nothing was saved.")
    if text.startswith("https://"):
        return text
    if re.match(r"[a-z][a-z0-9+.-]*://", text, re.I):
        raise Refuse("Art links must be https. Nothing was saved.")
    path = Path(text).expanduser()
    if len(path.parts) == 1 and not text.startswith("~") and not path.exists():
        path = find_art(text)
    return str(path.absolute())


def art_source(text):
    """An https link as given, or a png/jpg/svg file of at most 3 MB as a data URL."""
    place = art_place(text)
    if place.startswith("https://"):
        return place
    path = Path(place)
    mime = ART_TYPES.get(path.suffix.lower())
    try:
        info = art_stat(path)  # not is_file: from Python 3.14 that answers False for a path it may not check
        if not info or not stat.S_ISREG(info.st_mode):
            raise Refuse(f"The art file {path} does not exist. Nothing was saved.")
        if not mime:
            raise Refuse(f"The art file {path.name} must be a png, jpg or svg. Nothing was saved.")
        if info.st_size > ART_MAX:
            raise Refuse(f"The art file {path.name} is {info.st_size / 1048576:.1f} MB; the most is 3 MB. Nothing was saved.")
        data = path.read_bytes()
    except OSError:
        raise Refuse(f"The art file {path} cannot be read. Nothing was saved.") from None
    return f"data:{mime};base64," + base64.b64encode(data).decode()


def parse_sizes(text):
    sizes = {}
    for part in (text or "").split(","):
        m = re.fullmatch(r"\s*([A-Za-z0-9]+)\s+([0-9]+)\s*", part)
        if not m or int(m[2]) < 1 or m[1].upper() in sizes:
            raise Refuse(f"Sizes must look like S 5, M 10 (each size once, at least 1), not {text!r}. Nothing was saved.")
        sizes[m[1].upper()] = int(m[2])
    return sizes


def whole(text, name):
    if not re.fullmatch(r"[0-9]+", str(text or "")) or int(text) < 1:
        raise Refuse(f"{name} must be a whole number of 1 or more, not {text!r}. Nothing was saved.")
    return int(text)


def art_at(line, location):
    return next((p.get("imageUrl") for p in line["prints"] if norm(p["location"]) == norm(location)), None)


# --- the plan for each kind ---

def plan_edit(args, lines):
    """{say, body, affected [(lineId, location or None)], fresh (mockups must be remade), art [(lineId, location,
    old art URL)], applied(after lines) -> bool}; for `version` also add (the addLines body) and reuse (a line made earlier)."""
    kind, order = args.kind, args.order
    want = args.line
    base = {"orderId": order, "lines": []}
    if kind in ("art", "ink"):
        targets = pick_lines(lines, want, True, order)
        where = pick_location(targets, args.location, order)
        targets = [t for t in targets if any(norm(p["location"]) == norm(where) for p in t["prints"])]
        ids = [t["lineId"] for t in targets]
        names = ", ".join(f"line {lines.index(t) + 1}" for t in targets)
        if kind == "art":
            change = {"lineIds": ids, "location": where, "artwork": art_source(args.art)}
            return {"say": f"swap the {where} art on {names} to {args.art}", "body": {**base, "changePrints": [change]},
                    "affected": [(i, where) for i in ids], "fresh": True,
                    "art": [(t["lineId"], where, art_at(t, where)) for t in targets],
                    "applied": lambda after: all(art_at(next(x for x in after if x["lineId"] == t["lineId"]), where) != art_at(t, where)
                                                 for t in targets)}
        count = whole(args.colors, "Ink colors")
        return {"say": f"set the {where} ink colors on {names} to {count}",
                "body": {**base, "changePrints": [{"lineIds": ids, "location": where, "colors": count}]},
                "affected": [(i, where) for i in ids], "fresh": False, "art": [],
                "applied": lambda after: all(any(norm(p["location"]) == norm(where) and p.get("colorCount") == count
                                                 for p in next(x for x in after if x["lineId"] == i)["prints"]) for i in ids)}
    if kind == "version":
        return plan_version(args, lines, base)
    line = pick_lines(lines, want, False, order)[0]
    n, i = lines.index(line) + 1, line["lineId"]
    find = lambda after: next(x for x in after if x["lineId"] == i)  # noqa: E731
    if kind == "color":
        color = (args.color or "").strip()
        if not color:
            raise Refuse("No color was given. Nothing was saved.")
        return {"say": f"change line {n} color from {line['color']} to {color}",
                "body": {**base, "lines": [{"lineId": i, "color": color}]}, "affected": [(i, None)], "fresh": True, "art": [],
                "applied": lambda after: norm(find(after)["color"]) == norm(color)}
    if kind == "shirt":
        style = (args.style or "").strip()
        if not style:
            raise Refuse("No style code was given. Nothing was saved.")
        return {"say": f"change line {n} shirt from {line['style']} to {style}",
                "body": {**base, "lines": [{"lineId": i, "style": style}]}, "affected": [(i, None)], "fresh": True, "art": [],
                "applied": lambda after: norm(style) in (norm(find(after)["style"]), norm(find(after)["vendorCode"]))}
    if kind == "sizes":
        sizes = parse_sizes(args.sizes)
    else:  # quantity
        qty = whole(args.qty, "Quantity")
        if len(line["sizes"]) != 1:
            raise Refuse(f"Line {n} has {'several sizes' if line['sizes'] else 'no sizes'} ({sizes_text(line['sizes'])}), so a "
                         f"bare quantity is ambiguous. Give the sizes, for example: change quote {order} line {n} sizes to "
                         "S 5, M 10. Nothing was saved.")
        sizes = {next(iter(line["sizes"])): qty}
    return {"say": f"change line {n} sizes from {sizes_text(line['sizes'])} to {sizes_text(sizes)} ({sum(sizes.values())} pieces)",
            "body": {**base, "lines": [{"lineId": i, "sizes": sizes}]}, "affected": [(i, None)], "fresh": False, "art": [],
            "applied": lambda after: {k.upper(): v for k, v in find(after)["sizes"].items()} == sizes}


def earlier_source(lines, color):
    """The line a half-done second version was copied from, when the ask named no line: the one other line of that
    style whose art matches the one line already in `color`. None when that is not exactly one line."""
    made = [x for x in lines if norm(x["color"]) == norm(color)]
    if len(made) != 1:
        return None
    twins = [y for y in lines if y is not made[0] and norm(y["color"]) != norm(color) and norm(y["style"]) == norm(made[0]["style"])
             and [p.get("imageUrl") for p in y["prints"]] == [p.get("imageUrl") for p in made[0]["prints"]]]
    return twins[0] if len(twins) == 1 else None


def plan_version(args, lines, base):
    twin = earlier_source(lines, args.color or "") if args.line is None and len(lines) > 1 else None
    source = twin or pick_lines(lines, args.line, False, args.order)[0]
    n = lines.index(source) + 1
    where = pick_location([source], args.location, args.order)
    color = (args.color or "").strip()
    if not color:
        raise Refuse("No color was given. Nothing was saved.")
    artwork = art_source(args.art)
    sizes = parse_sizes(args.sizes) if args.sizes else dict(source["sizes"])
    if not sizes:
        raise Refuse(f"Line {n} has no sizes to copy; give them with sizes. Nothing was saved.")
    earlier = [x for x in lines if x["lineId"] != source["lineId"] and norm(x["color"]) == norm(color)
               and norm(x["style"]) == norm(source["style"])
               and {k.upper(): v for k, v in x["sizes"].items()} == sizes]  # only a line this ask would have added
    reuse = earlier[0] if earlier else None
    if reuse and art_at(reuse, where) != art_at(source, where):
        raise Refuse(f"Line {lines.index(reuse) + 1} ({color}) is already on the quote with different art; nothing to do. "
                     "Nothing was saved.")
    pieces = sum(sizes.values())
    say = (f"finish line {lines.index(reuse) + 1} ({color}), added earlier with the old art: give it the new {where} art from {args.art}"
           if reuse else f"add a {color} line like line {n} ({sizes_text(sizes)}) and give it the new {where} art from {args.art}; "
                         f"the piece count goes up from {sum(x['qty'] for x in lines)} to {sum(x['qty'] for x in lines) + pieces}")
    return {"say": say, "kind": "version", "source": source, "where": where, "artwork": artwork, "reuse": reuse,
            "add": {**base, "addLines": [{"fromLineId": source["lineId"], "color": color, "sizes": sizes}]},
            "affected": [], "fresh": True, "art": [], "body": None,
            "applied": lambda after: len(after) > len(lines) or reuse is not None}


# --- files: the lock, the snapshot, the copy record ---

def quote_dir():
    d = Path(os.environ.get("SCRUM_OWA_QUOTE_DIR") or "~/.claude/trevskills-scrum/quote-edits").expanduser()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


@contextlib.contextmanager
def locked(name, deadline):
    """One edit of one quote at a time: an exclusive flock, waited for up to LOCK_WAIT s."""
    with open(quote_dir() / name, "a") as f:
        stop = min(deadline, time.monotonic() + LOCK_WAIT)
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > stop:
                    raise Refuse("Another edit of this quote is still running. Nothing was sent; ask again in a minute.") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def write_snapshot(args, token, total, lines, link, prints):
    snap = {"order": args.order, "ask": {k: v for k, v in vars(args).items() if v not in (None, False)}, "at": datetime.now().isoformat(),
            "total": total, "lines": lines, "link": link,
            "mockups": [{"lineId": k[0], "location": k[1], **{f: p.get(f) for f in ("mockupUrl", "problem")}} for k, p in prints.items()]}
    text = json.dumps(snap, indent=1).replace(token, "[token]")
    path = quote_dir() / f"quote-{args.order}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}-{args.kind}.json"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
    except OSError as e:
        raise Refuse(f"Could not write the snapshot in {path.parent} ({e.__class__.__name__}), so nothing was sent.") from None
    return path


# --- after a save ---

def label(lines, line_id, location):
    n = next((i for i, x in enumerate(lines, 1) if x["lineId"] == line_id), line_id)
    return f"line {n}" + (f" {location}" if location else "")


def verify(plan, before_prints, after_prints, before_lines, after_lines):
    """([problems], [(label, mockup URL)]) for every print the edit touched."""
    problems, urls = [], []
    for line_id, location in plan["affected"]:
        keys = [k for k in after_prints if k[0] == line_id and (location is None or k[1] == norm(location))]
        if not keys and location is not None and plan["fresh"]:  # a print with no art has no mockup, and an ink change adds none
            problems.append(f"{label(after_lines, line_id, location)}: no mockup")
        if not plan["fresh"]:
            keys += [k for k in before_prints if k[0] == line_id and k not in after_prints
                     and (location is None or k[1] == norm(location))]
        for k in dict.fromkeys(keys):
            p = after_prints.get(k)
            tag = label(after_lines, line_id, (p or before_prints[k])["location"])
            if p is None:
                problems.append(f"{tag}: lost its mockup")
            elif p.get("problem"):
                problems.append(f"{tag}: {p['problem']}")
            elif not p.get("mockupUrl"):
                problems.append(f"{tag}: no mockup")
            elif plan["fresh"] and (before_prints.get(k) or {}).get("mockupUrl") == p["mockupUrl"]:
                problems.append(f"{tag}: the mockup is the same as before, so it was not remade")
            else:
                urls.append((tag, p["mockupUrl"]))
    for line_id, location, old in plan["art"]:
        now = art_at(next((x for x in after_lines if x["lineId"] == line_id), {"prints": []}), location)
        if not now or now == old:
            problems.append(f"{label(after_lines, line_id, location)}: the line still holds the old art")
    return problems, urls


def centering(api, order):
    """The lines to list for the whole order's prints: off center, not measured, or that the check did not run."""
    try:
        rows = owa_center.check(api.base, order, api.deadline, owa_center.load_pixels)
    except Exception as e:  # noqa: BLE001 - the save stands; whatever stopped the check is said, never taken as a pass
        return [f"centering not checked ({e}): run owa_center.py --order={order} and look before showing the quote"]
    return [line for status, line in rows if status in ("off", "unmeasured")]


def report(order, say, old_total, new_total, link, problems, urls):
    head = "Saved, but check the mockup:" if problems else "Saved."
    out = [head, *(f"- {p}" for p in problems), f"Changed: {say}.", f"Total: {money(old_total)} to {money(new_total)}",
           f"Quote: {link or 'link not read'}"]
    out += [f"Mockup, {tag}: {url}" for tag, url in urls]
    return "\n".join(out)


def after_save(api, args, plan, old_total, before_lines, before_prints, say):
    try:
        new_total, after_lines = read_quote(api, args.order)
        link, after_prints = read_mockups(api, args.order)
    except (NoAnswer, Refuse) as e:
        return (f"Saved, but check the mockup: the quote could not be read back ({e}). Changed: {say}. "
                f"Open quote {args.order} and look before sending it.")
    problems, urls = verify(plan, before_prints, after_prints, before_lines, after_lines)
    problems += centering(api, args.order)
    return report(args.order, say, old_total, new_total, link, problems, urls)


def no_clear_answer(api, args, plan, before_lines, why):
    """After a save with no clear answer: read it back and say whether the change is there. Never sends it again."""
    try:
        total, after = read_quote(api, args.order)
        state = "The change is there" if plan["applied"](after) else "The change is not there"
        total = f" The total is now {money(total)}."
    except (NoAnswer, Refuse):
        state, total = "Whether the change is there is unknown (the read-back failed too)", ""
    more = " For a second version, only the new line is checked, not its art." if plan.get("kind") == "version" else ""
    return (f"One With Arts gave {why} to the save. I read quote {args.order} back. {state}.{total}{more} "
            "I did not send it again; check the quote before asking again.")


def save(api, args, token, plan, old_total, before_lines, before_link, before_prints):
    write_snapshot(args, token, old_total, before_lines, before_link, before_prints)
    say = plan["say"]
    if plan.get("kind") == "version":
        return save_version(api, args, plan, old_total, before_lines, before_prints)
    try:
        status, obj = api.call("POST", UPDATE, plan["body"], cap=UPDATE_WAIT)
        if status == 200 and "quote" not in obj:
            raise NoAnswer("an answer with no quote in it")
    except NoAnswer as e:
        return no_clear_answer(api, args, plan, before_lines, str(e))
    if status != 200:
        return refusal(status, obj) + " Nothing was saved."
    if obj.get("replayed"):
        return f"Nothing changed: quote {args.order} already has this ({say})."
    return after_save(api, args, plan, old_total, before_lines, before_prints, say)


def save_version(api, args, plan, old_total, before_lines, before_prints):
    new_id = plan["reuse"]["lineId"] if plan["reuse"] else None
    if new_id is None:
        try:
            status, obj = api.call("POST", UPDATE, plan["add"], cap=UPDATE_WAIT)
            if status == 200 and not obj.get("added"):
                raise NoAnswer("an answer that names no new line")
        except NoAnswer as e:
            return no_clear_answer(api, args, plan, before_lines, str(e))
        if status != 200:
            return refusal(status, obj) + " Nothing was saved."
        new_id = obj["added"][0]
    pending = (f"Line {new_id} is on quote {args.order} with the old art. Send the same ask again to finish it; it will not "
               "add a third line.")
    body = {"orderId": args.order, "lines": [], "changePrints": [{"lineIds": [new_id], "location": plan["where"], "artwork": plan["artwork"]}]}
    try:
        status, obj = api.call("POST", UPDATE, body, cap=UPDATE_WAIT)
        if status == 200 and "quote" not in obj:
            raise NoAnswer("an answer with no quote in it")
    except NoAnswer as e:
        return f"One With Arts gave {e} to the art change. {pending}"
    if status != 200:
        return f"{refusal(status, obj)} {pending}"
    source_art = art_at(plan["source"], plan["where"])
    done = {**plan, "affected": [(new_id, None)], "art": [(new_id, plan["where"], source_art)]}
    return after_save(api, args, done, old_total, before_lines, before_prints, plan["say"])


# --- a copy ---

def copy_quote(api, args, base, deadline):
    key, path = f"{base}|{args.order}", quote_dir() / "copies.json"
    with locked("copies.lock", deadline):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            record = {}
        if not isinstance(record, dict):
            record = {}
        old = record.get(key)
        if old and not args.again and time.time() - old.get("at", 0) < COPY_HOURS * 3600:
            if old.get("state") == "made":
                return (f"Quote {args.order} was already copied as quote {old['orderId']} within {COPY_HOURS} hours, so nothing "
                        f"was made: {old['link']}\nTo make another, send the same ask ending with \", again\".")
            return (f"An earlier copy of quote {args.order} got no answer, so a copy may already exist and nothing was sent. "
                    "Look for it in the dashboard, or send the same ask ending with \", again\" to make one more.")
        put = lambda value: path.write_text(json.dumps({**record, key: value} if value else {k: v for k, v in record.items() if k != key}))  # noqa: E731
        put({"at": time.time(), "state": "unknown"})  # written first, so a lost answer is on record
        try:
            status, obj = api.call("POST", CLONE, {"orderId": args.order}, cap=READ_WAIT * 2)
            if status >= 300 or not obj.get("orderId") or not obj.get("link"):
                raise NoAnswer("an answer with no new quote in it") if status < 300 else Refuse(refusal(status, obj))
        except NoAnswer as e:
            return (f"One With Arts gave {e} to the copy of quote {args.order}. A copy may exist; I did not send it again. "
                    "Look in the dashboard, or ask again ending with \", again\".")
        except Refuse as e:
            put(None)
            return f"{e} Nothing was made."
        new = obj["orderId"]
        put({"at": time.time(), "state": "made", "orderId": new, "link": obj["link"]})
    try:  # the source's total, from the discount route's preview (nothing is saved without a confirm)
        status, preview = api.call("POST", DISCOUNT, {"orderId": args.order, "amount": 0}, cap=READ_WAIT)
        source = money(preview.get("totalBefore")) if status == 200 and "totalBefore" in preview else "not read"
    except NoAnswer:
        source = "not read"
    new_total = money((obj.get("quote") or {}).get("totalPrice"))
    try:
        _, prints = read_mockups(api, new)
        bad = [f"- {label([], k[0], k[1])}: {p.get('problem') or 'no mockup'}" for k, p in prints.items()
               if p.get("problem") or not p.get("mockupUrl")]
    except NoAnswer:
        bad = ["- the mockups could not be read"]
    bad += [f"- {problem}" for problem in centering(api, new)]
    head = f"Copied quote {args.order} as quote {new}." if not bad else f"Copied quote {args.order} as quote {new}, but check the mockup:"
    return "\n".join([head, *bad, f"Link: {obj['link']}", f"Source total: {source}", f"New total: {new_total}"])


# --- the entry ---

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refuse(f"owa_quote.py could not read the ask ({message}). Nothing was saved.")


def parser():
    p = Parser(prog="owa_quote.py", description="Edit a One With Arts quote through the agent API.")
    p.add_argument("kind", choices=KINDS)
    p.add_argument("--order", required=True, type=int)
    p.add_argument("--line", help="a line number, `line N`, or `all`/`all lines`")
    for name in ("location", "art", "colors", "color", "style", "sizes", "qty", "yes", "again"):
        p.add_argument(f"--{name}")
    p.add_argument("--dev", action="store_true")
    return p


def line_number(text):
    if text is None or str(text).strip() == "":
        return None
    t = str(text).strip().lower()
    if t in ("all", "all lines"):
        return "all"
    m = re.fullmatch(r"(?:line )?([0-9]+)", t)
    if not m or int(m[1]) < 1:
        raise Refuse(f"A line is `line N` (from 1) or `all lines`, not {text!r}. Nothing was saved.")
    return int(m[1])


def execute(args):
    args.line = line_number(args.line)
    if args.order < 1:
        raise Refuse("The quote number must be 1 or more. Nothing was saved.")
    base = base_url(args.dev)
    token = read_token(args.dev)
    deadline = time.monotonic() + BUDGET
    api = Api(base, token, deadline)
    if args.kind == "copy":
        return copy_quote(api, args, base, deadline)
    if args.kind in ("art", "version"):
        args.art = art_place(args.art)  # looked up once, so the file the preview names is the file that is read
        art_source(args.art)  # a missing or wrong art file is refused before anything is read
    yes = (args.yes or "").lower() == "yes"
    with locked(f"quote-{hashlib.sha256(base.encode()).hexdigest()[:8]}-{args.order}.lock", deadline):
        total, lines = read_quote(api, args.order)
        plan = plan_edit(args, lines)
        if not yes:
            return "\n".join([*describe(args.order, total, lines), f"Planned change: {plan['say']}. Nothing was saved.",
                              'To save it, send the same ask ending with ", yes".'])
        try:
            link, prints = read_mockups(api, args.order)
        except NoAnswer as e:
            raise Refuse(f"Could not read the mockups first ({e}), so nothing was saved.") from None
        return save(api, args, token, plan, total, lines, link, prints)


def run(argv=None):
    """The sentence to print for these arguments."""
    text, token = None, None
    try:
        args = parser().parse_args(argv)
        with contextlib.suppress(Refuse, OSError):
            token = read_token(args.dev)
        text = execute(args)
    except Refuse as e:
        text = str(e)
    except Exception as e:  # noqa: BLE001 - understood outcomes are sentences; this one is not, and says so
        text = (f"owa_quote.py hit an unexpected {e.__class__.__name__}: {e}. The quote may or may not have changed: look at it "
                "before asking again, and do not redo the edit by hand without looking.")
    return text.replace(token, "[token]") if token else text


def main(argv=None):
    print(run(sys.argv[1:] if argv is None else argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
