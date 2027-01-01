#!/usr/bin/env python3
"""Read the One With Arts prod database for the phone connector (owa_top_customers, owa_schema, owa_query and the
owa_customer, owa_order_detail and owa_recent_quotes lookups) or the CLI.

  python3 owa_read.py --setup [--dry-run]   make the claude_read role and its column grants, then verify them
  python3 owa_read.py --check-top           run the real top customers read and print only how many customers came back

owa-read.mjs does every database step. A query is checked here first (check_sql), then runs read-only as claude_read,
a role with no login that may select named columns only: never a password, token, session or key column. The connecting
user is a superuser and SQL can call a function that undoes the role, so the allowlist in check_sql is part of that
boundary, and so is owa-read.mjs asking the database which names in the query are functions (_function_names). A column
added later is not readable until --setup runs again.

Stdlib only. Env: SCRUM_OWA_DIR (the onewitharts checkout), SCRUM_OWA_READ_LOOKUP (a command run instead of
`node owa-read.mjs`), SCRUM_OWA_READ_ROWS (fixture rows passed as --rows). A test run with neither reads nothing.
"""
import argparse, json, os, re, shlex, shutil, signal, subprocess, sys  # noqa: E401
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import notes  # noqa: E402  its redact covers every secret shape the connector knows
from ink_label import owa_dir  # noqa: E402
from mcp_bridge import UV_EXTRA_DIRS  # noqa: E402
from open_order import CLOSED_STATES, COLUMNS, DB_URL, PACIFIC  # noqa: E402

LOOKUP = HERE / "owa-read.mjs"
LOOKUP_TIMEOUT = 30  # s: over the lookup's own 10 s query limit and 15 s transaction limit
SETUP_TIMEOUT = 120
SETUP_COMMAND = "python3 ~/.claude/skills/trevskills-scrum/owa_read.py --setup"
COUNTED_STATES = (3, 4, 5, 6)  # production to completed, ORDER_STEP in onewitharts src/lib/orderStates.ts
SQL_MAX = 5000
ROWS_MAX = 200
VALUE_MAX = 500
REPLY_MAX = 40000
ERROR_MAX = 1000
CENT = Decimal("0.01")


class OwaReadError(Exception):
    """A refused call or a failed read. Its text says why."""


# --- the lookup ---

def _lookup_command(owa):
    custom = os.environ.get("SCRUM_OWA_READ_LOOKUP")
    if "unittest" in sys.modules and not custom and not os.environ.get("SCRUM_OWA_READ_ROWS"):
        raise OwaReadError("This is a test run with no fixture, so nothing was read.")
    if not owa.is_dir():
        raise OwaReadError(f"The onewitharts checkout {owa} is missing, so the database cannot be read.")
    if not (owa / "node_modules").is_dir():
        raise OwaReadError(f"{owa / 'node_modules'} is missing; run npm install in {owa}.")
    if custom:
        return shlex.split(custom)
    node = shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), *UV_EXTRA_DIRS]))
    if not node:
        raise OwaReadError("node was not found on PATH or in " + ", ".join(UV_EXTRA_DIRS) + ".")
    return [node, str(LOOKUP)]


def _lookup(*args, text="", timeout=None):
    """owa-read.mjs's answer: one node process, stopped with all it started after `timeout` seconds."""
    timeout = timeout or LOOKUP_TIMEOUT
    owa = owa_dir()
    cmd = _lookup_command(owa) + ["--owa-dir", str(owa), *args]
    if os.environ.get("SCRUM_OWA_READ_ROWS"):
        cmd += ["--rows", os.environ["SCRUM_OWA_READ_ROWS"]]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                encoding="utf-8", errors="replace", start_new_session=True)
    except OSError as e:
        raise OwaReadError(f"The database read could not start: {_redact(str(e))}") from None
    try:
        out, err = proc.communicate(text, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise OwaReadError(f"The database read gave no answer in {timeout} s.") from None
    if proc.returncode != 0:
        said = _one_line((err or out).rpartition("owa-read: ")[2])
        raise OwaReadError(f"The database read failed: {said or f'exit {proc.returncode}'}")
    try:
        answer = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        answer = None
    if not isinstance(answer, dict):
        raise OwaReadError("The database read gave no answer.")
    if "notSetUp" in answer:
        raise _not_set_up(_one_line(str(answer["notSetUp"])))
    return answer


def _not_set_up(why):
    return OwaReadError(f"Reading the database with owa_query and owa_schema is not set up yet ({why}). "
                        f"Trevor runs this on his Mac first: {SETUP_COMMAND}")


# --- the answer's text ---

def _redact(text):
    return notes.redact(DB_URL.sub("[redacted]", text))


def _one_line(error):
    return " ".join(_redact(error).split())[:ERROR_MAX]


def _value(value):
    """One value as it is shown: on one line, secrets redacted, at most VALUE_MAX characters."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, default=float, ensure_ascii=False)
    raw = str(value).encode("utf-8", "replace").decode()  # a lone surrogate cannot be sent
    text = " ".join(_redact(raw).split())
    return text if len(text) <= VALUE_MAX else text[:VALUE_MAX - 6] + " (cut)"


def _count(number, noun):
    return f"{number:,} {noun}" + ("" if number == 1 else "s")


def _fit(head, lines, hint, more=False):
    """head and as many whole lines as REPLY_MAX holds; when any are left out (`more`: some already were), it says so."""
    note = "More rows were left out: only the first {} are shown. " + hint
    room = REPLY_MAX - len(head) - len(note) - 10
    shown = []
    for line in lines:
        room -= len(line) + 1
        if room < 0:
            break
        shown.append(line)
    if lines and not shown:
        raise OwaReadError(f"The first row alone is over {REPLY_MAX:,} characters. {hint}")
    if more or len(shown) < len(lines):
        shown.append(note.format(len(shown)))
    return "\n".join([head, *shown])


# --- top customers ---

def _choice(args, name, options):
    value = args.get(name)
    if value is None or value == "":
        return options[0]
    if value not in options:
        raise OwaReadError(f"{name} must be {' or '.join(options)}, not {value!r}.")
    return value


def _number(args, name, low, high, whole=True):
    value = args.get(name)
    if value is None or value == "":
        return None
    kind = "a whole number" if whole else "a number"
    wrong = OwaReadError(f"{name} must be {kind} from {low} to {high:,}, not {value!r}.")
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise wrong from None
    if not number.is_finite() or not low <= number <= high or (whole and number != int(number)):
        raise wrong
    return int(number) if whole else number


def _day(args, name):
    value = args.get(name)
    if value is None or value == "":
        return None
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise OwaReadError(f"{name} must be a real date as YYYY-MM-DD, not {value!r}.") from None


def _filters(args):
    f = {"group_by": _choice(args, "group_by", ("customer", "business")),
         "sort": _choice(args, "sort", ("total", "orders")),
         "from": _day(args, "from"), "to": _day(args, "to"),
         "min_total": _number(args, "min_order_total", 0, 10**9, whole=False),
         "min_pieces": _number(args, "min_order_pieces", 0, 10**9),
         "max_difficulty": _number(args, "max_difficulty", 1, 10),
         "limit": _number(args, "limit", 1, ROWS_MAX) or 25}
    if f["from"] and f["to"] and f["from"] > f["to"]:
        raise OwaReadError(f"from {f['from']} is after to {f['to']}.")
    return f


def _amount(o):
    """What the order came to before sales tax, to the cent."""
    price = o.get("finalPrice")
    if price is None:
        price = o.get("totalPrice") or 0
    amount = Decimal(str(price)) - Decimal(str(o.get("salesTax") or 0))
    return max(Decimal(0), amount).quantize(CENT, ROUND_HALF_UP)


def _pacific_day(at):
    return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(PACIFIC).date()


def _difficulty(who):
    """(score, its words) from the account when it has a score, else from one linked lead, never a mix of the two."""
    score, trend, tail = who.get("difficultyScore"), who.get("difficultyTrend"), ""
    if score is None:
        leads = [ld for ld in who.get("leads") or [] if ld.get("difficultyScore") is not None]
        if not leads:
            return None, "difficulty unrated"
        best = max(leads, key=lambda ld: (bool(ld.get("difficultyEdited")), ld.get("createdAt") or ""))
        score, trend = best["difficultyScore"], best.get("difficultyTrend")
        tail = ", from the lead" + (", edited by hand" if best.get("difficultyEdited") else "")
    return score, f"difficulty {score} of 10" + (f", trend {_value(trend)}" if trend else "") + tail


def _person(who):
    return " ".join(p.strip() for p in (who.get("firstName"), who.get("lastName")) if p and p.strip())


def _groups(orders, f):
    """(one dict a customer or business, orders left out for having none)."""
    groups, left_out = {}, 0
    for o in orders:
        day, amount = _pacific_day(o["createdAt"]), _amount(o)
        if (o.get("stateId") not in COUNTED_STATES or (f["from"] and day < f["from"]) or (f["to"] and day > f["to"])
                or (f["min_total"] is not None and amount < f["min_total"])
                or (f["min_pieces"] is not None and (o.get("totalQty") or 0) < f["min_pieces"])):
            continue
        owner = o.get("user") if f["group_by"] == "customer" else o.get("company")
        if not owner:
            left_out += 1
            continue
        g = groups.setdefault(owner["id"], {"id": owner["id"], "owner": owner, "orders": 0, "total": Decimal(0),
                                            "newest": o, "users": {}})
        g["orders"] += 1
        g["total"] += amount
        g["newest"] = max(g["newest"], o, key=lambda x: (x["createdAt"], x["id"]))
        if o.get("user"):
            g["users"][o["user"]["id"]] = o["user"]
    kept = []
    for g in groups.values():
        rated = [_difficulty(g["users"][uid]) for uid in sorted(g["users"])] or [(None, "difficulty unrated")]
        g["score"], g["difficulty"] = max(rated, key=lambda d: d[0] or 0)
        g["last"] = _pacific_day(g["newest"]["createdAt"])
        name = g["owner"].get("name") if f["group_by"] == "business" else _person(g["owner"])
        g["name"] = name or f"No name (id {g['id']})"
        if not (f["max_difficulty"] and g["score"] is not None and g["score"] > f["max_difficulty"]):
            kept.append(g)
    return kept, left_out


def _opt_outs(g, business):
    text = ""
    for field, words in (("smsOptOut", "TEXTS BLOCKED"), ("marketingEmailOptOut", "MARKETING EMAIL OFF")):
        out = [_person(u) or f"id {uid}" for uid, u in sorted(g["users"].items()) if u.get(field)]
        if out:
            text += f", {words}" + (f" for {_value(', '.join(out))}" if business else "")
    return text


def _head(f, left_out):
    said = ["orders in states 3 to 6"]
    if f["from"] and f["to"]:
        said.append(f"{f['from']} to {f['to']} Pacific")
    elif f["from"] or f["to"]:
        said.append(f"from {f['from']} Pacific" if f["from"] else f"through {f['to']} Pacific")
    if f["min_total"] is not None:
        said.append(f"at least ${f['min_total']:,.2f} an order")
    if f["min_pieces"] is not None:
        said.append(f"at least {_count(f['min_pieces'], 'piece')} an order")
    if f["max_difficulty"]:
        said.append(f"difficulty {f['max_difficulty']} or lower or unrated")
    who = "customers" if f["group_by"] == "customer" else "businesses"
    return (f"Top {who} by {f['sort']}, up to {f['limit']}: {', '.join(said)}. Totals leave out sales tax. "
            f"{_count(left_out, 'order')} left out for having no {f['group_by']}.")


def top_customers(args):
    """The customers (or businesses) with the most in counted orders, one a line, under a line saying what was counted."""
    f = _filters(args)
    groups, left_out = _groups(_lookup("--orders")["orders"], f)
    business, head = f["group_by"] == "business", _head(f, left_out)
    if not groups:
        return f"{head}\nNo customers match."
    by, other = ("total", "orders") if f["sort"] == "total" else ("orders", "total")
    groups.sort(key=lambda g: (-g[by], -g[other], g["name"], str(g["id"])))
    last = groups[min(f["limit"], len(groups)) - 1][by]
    rows = []
    for n, g in enumerate((g for g in groups if g[by] >= last), 1):
        company = None if business else (g["newest"].get("company") or {}).get("name") or g["owner"].get("companyName")
        rows.append(f"{n}. {_value(g['name'])}{f', {_value(company)}' if company else ''}: "
                    f"{_count(g['orders'], 'order')}, ${g['total']:,.2f}, last order {g['last']}, "
                    f"{g['difficulty']}{_opt_outs(g, business)}")
    return _fit(head, rows[:ROWS_MAX], "Narrow it with a filter or a smaller limit.", len(rows) > ROWS_MAX)


# --- owa_query's SQL check ---

BAD_CHARACTER = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
# As Postgres scans it: every character past ASCII is part of a name, so a no-break space never ends one.
TOKEN = re.compile(r"""(?P<space>[ \t\r\n]+)|(?P<comment>--|/\*)|(?P<string>'(?:[^']|'')*')|(?P<quoted>"(?:[^"]|"")*")"""
                   r"""|(?P<open>['"])|(?P<name>[A-Za-z_\x80-\U0010ffff][A-Za-z0-9_\x80-\U0010ffff]*)|(?P<other>.)""", re.S)
WRITES = set("insert update delete merge drop alter create truncate grant revoke copy set reset into lock call do "
             "execute prepare".split())
LOCKS = {"update", "share", "no", "key"}
# Words that stand before a parenthesis without calling anything, and types that take a length. Only types Postgres keeps
# as keywords: bpchar(...) and timestamptz(...) are real function calls, and bpchar can pad a value to any length.
BEFORE_PAREN = set("""select distinct on from join lateral using where and or not in any some all exists between symmetric
    like ilike similar is as over filter group by having order limit offset union intersect except values case when then
    else row array cast sets rollup cube within materialized zone
    numeric decimal varchar char character varying timestamp time bit""".split())
# Read-only functions that cannot build a huge value from a short query (no repeat, lpad, rpad, format), read a setting
# or a file, wait, or run text as SQL.
FUNCTIONS = set("""count sum avg min max stddev stddev_pop stddev_samp variance var_pop var_samp corr mode percentile_cont
    percentile_disc bool_and bool_or every string_agg array_agg json_agg jsonb_agg json_object_agg jsonb_object_agg grouping
    row_number rank dense_rank percent_rank cume_dist ntile lag lead first_value last_value nth_value
    coalesce nullif greatest least abs ceil ceiling floor round trunc mod power sqrt sign ln log exp width_bucket
    lower upper initcap length char_length character_length octet_length trim btrim ltrim rtrim left right substring substr
    position strpos split_part replace translate reverse concat concat_ws starts_with ascii chr md5 regexp_replace
    regexp_match regexp_count regexp_like regexp_substr string_to_array
    now date date_trunc date_part extract age to_char to_date to_timestamp to_number make_date make_interval
    justify_days justify_hours justify_interval date_bin isfinite
    array_length array_position array_to_string cardinality unnest generate_series
    json_array_length jsonb_array_length json_array_elements jsonb_array_elements json_array_elements_text
    jsonb_array_elements_text json_each jsonb_each json_each_text jsonb_each_text json_object_keys jsonb_object_keys
    json_extract_path jsonb_extract_path json_extract_path_text jsonb_extract_path_text json_typeof jsonb_typeof
    json_build_object jsonb_build_object json_build_array jsonb_build_array to_json to_jsonb row_to_json
    jsonb_path_query jsonb_path_exists jsonb_strip_nulls""".split())
# Names refused wherever they stand, system tables included. The functions Postgres also calls as value.name are not
# listed here: the database itself is asked for those (_function_names).
NEVER_NAMED = re.compile(r"(?!pg_catalog$)pg_.*|lo_.*|dblink.*|.*_to_xml.*|set_config|current_setting", re.I | re.S)


def _tokens(sql):
    """(kind, text) of each token. A quoted name is unquoted; any other name is folded to lower case as Postgres does."""
    tokens = []
    for m in TOKEN.finditer(sql):
        kind, text, after = m.lastgroup, m[0], sql[m.end():m.end() + 2]
        if kind == "space":
            continue
        if kind == "comment":
            raise OwaReadError("sql may not hold a comment (-- or /*).")
        if kind == "open":
            raise OwaReadError(f"sql has a {text} quote that never ends.")
        if kind == "string" and "\\'" in text:
            raise OwaReadError("sql may not have a backslash right before a quote in a string.")
        if text == "$":
            raise OwaReadError("sql may not use $ outside a string: no parameters, no $$ quotes.")
        if kind == "name":
            text = "".join(c.lower() if c.isascii() else c for c in text)
            if text == "e" and after[:1] == "'":
                raise OwaReadError("sql may not use an E'' string.")
            if text == "u" and after in ("&'", '&"'):
                raise OwaReadError("sql may not use a U& string or name.")
        if kind == "quoted":
            text = text[1:-1].replace('""', '"')
        tokens.append((kind, text))
    return tokens


def check_sql(sql):
    """`sql` without its trailing semicolon, when it is one plain read-only SELECT; else OwaReadError says why not."""
    if not isinstance(sql, str):
        raise OwaReadError("sql must be text: one SELECT statement.")
    if not sql.strip():
        raise OwaReadError("sql is blank. Give one SELECT statement.")
    if len(sql) > SQL_MAX:
        raise OwaReadError(f"sql is {len(sql):,} characters; the most is {SQL_MAX:,}.")
    if BAD_CHARACTER.search(sql):
        raise OwaReadError("sql holds a character that is not allowed (a control character or broken Unicode).")
    sql = sql.strip(" \t\r\n")
    tokens = _tokens(sql)
    if tokens[-1] == ("other", ";"):
        sql, tokens = sql[:-1].rstrip(" \t\r\n"), tokens[:-1]
    if ("other", ";") in tokens:
        raise OwaReadError("sql must be one statement, with no ; before its end.")
    if not tokens or tokens[0] not in (("name", "select"), ("name", "with")):
        raise OwaReadError("sql must start with SELECT or WITH.")
    depth = 0
    padded = [("", "")] * 2 + tokens + [("", "")]  # so a token's neighbors are always there
    for i in range(2, len(padded) - 1):
        kind, text = padded[i]
        if kind == "other":
            depth += {"(": 1, ")": -1}.get(text, 0)
            if depth < 0:
                break
        if kind not in ("name", "quoted"):
            continue
        plain, dotted = kind == "name", padded[i - 1] == ("other", ".")
        if plain and text in WRITES:
            raise OwaReadError(f"sql may only read: {text.upper()} is refused. Quote it if it is a column's name.")
        if plain and text == "for" and padded[i + 1][0] == "name" and padded[i + 1][1] in LOCKS:
            raise OwaReadError(f"sql may not lock rows: FOR {padded[i + 1][1].upper()} is refused.")
        if NEVER_NAMED.fullmatch(text):
            raise OwaReadError(f"sql may not use {text}: system tables and functions are refused.")
        if dotted and padded[i - 2] in (("other", ")"), ("other", "]")):
            raise OwaReadError(f"sql may not read .{text} off a value in parentheses: that can call a function.")
        if padded[i + 1] != ("other", "(") or (plain and not dotted and text in BEFORE_PAREN):
            continue
        if text not in FUNCTIONS or (dotted and padded[i - 2][1] != "pg_catalog"):
            raise OwaReadError(f"sql may not call {text}(): it is not on the list of allowed read-only functions. "
                               "(A WITH name takes no column list: name the columns inside it with AS.)")
    if depth:
        raise OwaReadError("sql has parentheses that do not match.")
    return sql


def _function_names(sql):
    """The names in a checked query that may reach a function, for owa-read.mjs to look up before the query runs.

    `dotted`: names after a dot that are not on the allowlist. Postgres reads x.f as f(x) when x has no column f, so one
    that is a function there is refused. `called`: names before a parenthesis, and allowed ones after a dot. They are
    checked against Postgres' own functions only, so one of that name outside pg_catalog is refused.
    """
    tokens = [("", ""), *_tokens(sql), ("", "")]
    dotted, called = set(), set()
    for before, (kind, text), after in zip(tokens, tokens[1:], tokens[2:]):
        if kind not in ("name", "quoted"):
            continue
        if after == ("other", "(") or (before == ("other", ".") and text in FUNCTIONS):
            called.add(text)
        elif before == ("other", "."):
            dotted.add(text)
    return {"dotted": sorted(dotted), "called": sorted(called)}


# --- owa_query and owa_schema ---

def _pairs(pairs):
    """An object's pairs, a repeated name kept as `name (2)`."""
    row = {}
    for name, value in pairs:
        n, key = 1, name
        while key in row:
            n += 1
            key = f"{name} ({n})"
        row[key] = value
    return row


def _whole(digits):
    return int(digits) if len(digits) < 4000 else digits  # Python refuses to read a longer one


def _rows(sql):
    """The rows (dicts) of one checked SELECT, run read-only as claude_read."""
    sql = check_sql(sql)
    answer = _lookup("--query", text=json.dumps({"sql": sql, **_function_names(sql)}))
    if answer.get("functions"):
        names = ", ".join(_value(name) for name in answer["functions"])
        raise OwaReadError(f"sql may not use {names}: the database has a function of that name that is not on the list of "
                           "allowed read-only functions. If it is a name the query gives with AS, choose another.")
    try:
        return [json.loads(t, parse_float=Decimal, parse_int=_whole, object_pairs_hook=_pairs) for t in answer["rows"]]
    except (ValueError, RecursionError):
        raise OwaReadError("The database's rows could not be read.") from None


def query(sql):
    """_rows as numbered lines under a header."""
    rows = _rows(sql)
    if not rows:
        return "No rows."
    shown = rows[:ROWS_MAX]
    head = f"{_count(len(shown), 'row')}. Times are UTC.\n" + " | ".join(_value(name) for name in rows[0])
    lines = [f"{n}. " + " | ".join(_value(v) for v in row.values()) for n, row in enumerate(shown, 1)]
    return _fit(head, lines, "Select fewer columns, or page with ORDER BY, LIMIT and OFFSET.", len(rows) > len(shown))


def schema(table=None):
    """The tables and columns claude_read may select, or one table's, with the order state ids."""
    if table is not None and not isinstance(table, str):
        raise OwaReadError("table must be text: one table's name.")
    tables = {}
    for c in _lookup("--schema")["columns"]:
        kind = c["type"].replace(" without time zone", "").replace("character varying", "varchar")
        tables.setdefault(c["table"], []).append(f'"{c["column"]}" {kind}')
    if not tables:
        raise _not_set_up("claude_read may read no column")
    if table and table.strip():
        want = table.strip().removeprefix("public.").strip('"')
        found = [t for t in tables if t == want] or [t for t in tables if t.lower() == want.lower()]
        if not found:
            raise OwaReadError(f"There is no table {_value(want)} that owa_query may read. Tables: {', '.join(tables)}")
        tables = {t: tables[t] for t in found}
    states = ", ".join(f"{n} {name}" for n, name in sorted({**COLUMNS, **CLOSED_STATES}.items()))
    head = ('Tables and columns owa_query may read. Keep the double quotes on names. Times are UTC. '
            f'"Order"."stateId": {states}.')
    return _fit(head, [f'"{t}": {", ".join(columns)}' for t, columns in tables.items()], "Give table to see one table.")


# --- the dedicated lookups: fixed SELECTs run through query(), so every one passes the same gate ---

NAME_MAX = 100
STATE_NAMES = {**COLUMNS, **CLOSED_STATES}


def _text(args, name):
    """A search word as a SQL string literal, or OwaReadError. No backslash or % or _ , so it only ever matches itself."""
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise OwaReadError(f"{name} must be text: a name to look for.")
    value = " ".join(value.split())
    if len(value) > NAME_MAX or BAD_CHARACTER.search(value) or re.search(r"[\\%_]", value):
        raise OwaReadError(f"{name} must be at most {NAME_MAX} characters, with no backslash, % or _.")
    return "'" + value.replace("'", "''") + "'"


def customer(args):
    """Customers whose name or company holds the words, up to 10, each with their order count, total and difficulty."""
    like = "'%' || " + _text(args, "name") + " || '%'"
    return query(
        'SELECT u."id" AS "customer id", u."firstName" AS "first name", u."lastName" AS "last name", '
        'u."companyName" AS "company", u."difficultyScore" AS "difficulty", u."difficultyTrend" AS "trend", '
        '(SELECT count(*) FROM "Order" o WHERE o."userId" = u."id") AS "orders", '
        '(SELECT max(o."createdAt") FROM "Order" o WHERE o."userId" = u."id") AS "last order" FROM "User" u '
        f'WHERE concat(u."firstName", \' \', u."lastName") ILIKE {like} OR u."companyName" ILIKE {like} '
        'ORDER BY "last order" DESC NULLS LAST LIMIT 10')


def order_detail(args):
    """One order by its number: state, customer, size and money, then each line's style, color, sizes and counts."""
    number = _number(args, "order", 1, 2147483647)
    if number is None:
        raise OwaReadError("order must be a whole number: the order's number.")
    order = query(
        'SELECT o."id" AS "order", o."stateId" AS "state id", o."createdAt" AS "made", o."totalQty" AS "pieces", '
        'o."totalPrice" AS "total price", o."finalPrice" AS "final price", o."salesTax" AS "sales tax", '
        'u."id" AS "customer id", u."firstName" AS "first name", u."lastName" AS "last name", u."companyName" AS "company" '
        f'FROM "Order" o LEFT JOIN "User" u ON u."id" = o."userId" WHERE o."id" = {number}')
    if order == "No rows.":
        return order
    # a line with no size rows still shows, with its own qty and variant color; a customer's garment keeps its own names
    lines = query(
        'SELECT l."id" AS "line", COALESCE(p."styleName", m."styleName") AS "style", '
        'COALESCE(p."color", sv."color", lv."color") AS "color", s."size" AS "size", COALESCE(s."qty", l."qty") AS "qty" '
        'FROM "OrderLineItem" l LEFT JOIN blank_masters m ON m."id" = l."blankMasterId" '
        'LEFT JOIN provided_blanks p ON p."id" = l."providedBlankId" '
        'LEFT JOIN order_line_item_sizes s ON s."orderLineItemId" = l."id" '
        'LEFT JOIN blank_variants sv ON sv."id" = s."blankVariantId" '
        'LEFT JOIN blank_variants lv ON lv."id" = l."blankVariantId" '
        f'WHERE l."orderId" = {number} ORDER BY l."id", s."id"')
    return f"{order}\nLines:\n{lines}"


def recent_quotes(args):
    """The newest orders (quotes are orders), at most `limit`, optionally only those in one state."""
    limit = _number(args, "limit", 1, 50) or 10
    state = _number(args, "state", 0, 6)
    where = "" if state is None else f' WHERE o."stateId" = {state}'
    answer = query(
        'SELECT o."id" AS "order", o."stateId" AS "state id", o."createdAt" AS "made", o."totalQty" AS "pieces", '
        'o."totalPrice" AS "total price", u."firstName" AS "first name", u."lastName" AS "last name", '
        'u."companyName" AS "company" FROM "Order" o LEFT JOIN "User" u ON u."id" = o."userId"'
        f'{where} ORDER BY o."createdAt" DESC, o."id" DESC LIMIT {limit}')
    states = ", ".join(f"{n} {name}" for n, name in sorted(STATE_NAMES.items()))
    return f"{answer}\nState ids: {states}."


def open_quotes():
    """The quotes not yet paid (states 1 and 2), newest first: dicts of order, first, last and company."""
    return _rows('SELECT o."id" AS "order", u."firstName" AS "first", u."lastName" AS "last", u."companyName" AS "company" '
                 'FROM "Order" o JOIN "User" u ON u."id" = o."userId" WHERE o."stateId" IN (1, 2) '
                 'ORDER BY o."createdAt" DESC LIMIT 200')


# --- the CLI ---

def setup(dry_run=False):
    plan = _lookup("--setup", *(["--dry-run"] if dry_run else []), timeout=SETUP_TIMEOUT)
    left = [f'  "{t["table"]}": ' + ("the whole table" if t["wholeTable"] else ", ".join(t["columns"]))
            for t in plan["leftOut"]]
    if dry_run:
        return "\n".join([*(s + ";" for s in plan["statements"]), "", "Left out:", *left, "", "Dry run. Nothing changed."])
    return "\n".join(['claude_read is set up. Checked under the role: "User"."id" reads, "User"."password" is refused.',
                      "Left out:", *left])


def check_top():
    count = len(_groups(_lookup("--orders")["orders"], _filters({}))[0])
    if not count:
        raise OwaReadError("no customer with an order in states 3 to 6 came back")
    return _count(count, "customer")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up or check the One With Arts database reads.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--setup", action="store_true", help="make the claude_read role and its grants, then verify them")
    mode.add_argument("--check-top", action="store_true", help="run the top customers read, print only the count")
    parser.add_argument("--dry-run", action="store_true", help="with --setup: print the statements, change nothing")
    args = parser.parse_args(argv)
    if args.dry_run and not args.setup:
        parser.error("--dry-run goes with --setup")
    try:
        print(setup(args.dry_run) if args.setup else check_top())
    except OwaReadError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
