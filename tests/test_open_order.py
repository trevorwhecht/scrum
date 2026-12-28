"""open_order.py and open-order-lookup.mjs: open_order's input checks, the read-only order lookup and name matching,
and the open flow on a Mac. ssh, sh, ioreg, osascript, caffeinate and open-link are fakes in a temp folder
(SCRUM_OPEN_ORDER_BIN, plus a fake home for ~/.local/bin/open-link), and the lookup reads fixture rows
(SCRUM_OPEN_ORDER_ROWS); nothing reaches a real Mac, Chrome or database."""
import json, os, re, shlex, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock  # noqa: E401
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
LOOKUP = SKILL / "open-order-lookup.mjs"
sys.path.insert(0, str(SKILL))
import mcp_bridge  # noqa: E402
import ink_label  # noqa: E402
import open_order  # noqa: E402

NODE = shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), *mcp_bridge.UV_EXTRA_DIRS]))
DB_URL = "postgresql://owa:hunter2@db.example.com:5432/owa?sslmode=require"
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "shopmac"]
DASH = "https://onewitharts.com/admin/dashboard?view=orders&orderId="
DASH_WWW = "https://www.onewitharts.com/admin/dashboard?view=orders&orderId="
DASH_TITLE = "Admin Dashboard - One With Arts"
DEFAULT_LOOKUP_TIMEOUT = open_order.LOOKUP_TIMEOUT  # read at import, before MacCase raises it
# The CLI in a child process, with both timeouts raised as MacCase raises them: a slow process start is not a hang.
CLI_WRAPPER = (f"import sys; sys.path.insert(0, {str(SKILL)!r}); import open_order; "
               "open_order.LOOKUP_TIMEOUT = open_order.MAC_TIMEOUT = 600; sys.exit(open_order.main(sys.argv[1:]))")

# One fake for every command the open flow runs on a Mac, picked by the name its wrapper passes first. It logs each
# call to calls.jsonl and acts on mac.json: the lock state ioreg reports ("absent", "false" or "true"), ssh's exit
# code, a shell that hangs, Chrome's tabs ([window id, tab index, URL]), the front tab (front_now, or the queued
# `front` replies first), where an opened URL lands (redirect) and its title (titles), and open-link failing.
FAKE_MAC = r'''
import json, os, subprocess, sys, time
from pathlib import Path
BIN = Path(__file__).resolve().parent
name, args = sys.argv[1], sys.argv[2:]
state_file = BIN / "mac.json"
mac = json.loads(state_file.read_text())


def log(**extra):
    with open(BIN / "calls.jsonl", "a") as f:
        f.write(json.dumps({"cmd": name, "args": args, "remote": bool(os.environ.get("FAKE_REMOTE")), **extra}) + "\n")


def save():  # whole, so a background caffeinate never reads half a file
    tmp = BIN / f"mac.json.{os.getpid()}"
    tmp.write_text(json.dumps(mac))
    os.replace(tmp, state_file)


log()
if name in ("ssh", "sh"):
    if name == "ssh" and mac["ssh_exit"]:
        print("ssh: connect to host shopmac port 22: Operation timed out", file=sys.stderr)
        sys.exit(mac["ssh_exit"])
    if mac["hang"]:
        time.sleep(600)
    env = {"PATH": f"{BIN}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(BIN.parent / "home")}
    if name == "ssh":
        env["FAKE_REMOTE"] = "1"
    run = ["/bin/sh", "-c", args[-1]] if name == "ssh" else ["/bin/sh", *args]
    sys.exit(subprocess.run(run, env=env, stdin=subprocess.DEVNULL).returncode)
if name == "ioreg":
    lock = {"absent": "", "false": "\t\t\t<key>CGSSessionScreenIsLocked</key>\n\t\t\t<false/>\n",
            "true": "\t\t\t<key>CGSSessionScreenIsLocked</key>\n\t\t\t<true/>\n"}[mac["lock"]]
    print('<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n\t<key>IOConsoleLocked</key>\n'
          "\t<false/>\n\t<key>IOConsoleUsers</key>\n\t<array>\n\t\t<dict>\n" + lock
          + "\t\t\t<key>kCGSSessionOnConsoleKey</key>\n\t\t\t<true/>\n\t\t\t<key>kCGSessionLoginDoneKey</key>\n"
          "\t\t\t<true/>\n\t\t</dict>\n\t</array>\n</dict>\n</plist>")
    sys.exit(0)
if name == "osascript":
    if args[:1] != ["-e"] or len(args) < 2:
        sys.exit(2)
    script, argv = args[1], args[2:]
    if "URL of every tab" in script:
        print("\n".join(f"{w} {i} {u}" for w, i, u in mac["tabs"]))
    elif "set active tab index" in script:
        w, i = int(argv[0]), int(argv[1])
        url = next(u for tw, ti, u in mac["tabs"] if tw == w and ti == i)
        mac["raised"].append([w, i])
        mac["front_now"] = [url, mac["titles"].get(url, "Admin Dashboard - One With Arts")]
        save()
    elif "loading of" in script:
        reply = mac["front"].pop(0) if mac["front"] else mac["front_now"]
        save()
        if reply is None:
            sys.exit(1)
        print(f"{reply[0]}\t{reply[1]}")
    elif "activate" not in script:
        sys.exit(3)
    sys.exit(0)
if name == "open-link":
    mac["opened"].append(args)
    save()
    if mac["open_link_exit"]:
        print("open-link: no Chrome profile for owa", file=sys.stderr)
        sys.exit(mac["open_link_exit"])
    url = mac["redirect"].get(args[-1], args[-1])
    mac["front_now"] = [url, mac["titles"].get(url, "Admin Dashboard - One With Arts")]
    save()
sys.exit(0)
'''

# Stands in for `node open-order-lookup.mjs`: logs its argv to lookups.jsonl, then runs the real lookup.
FAKE_LOOKUP = r'''
import json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
with open(HERE / "lookups.jsonl", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
node, lookup = os.environ["FAKE_NODE"], os.environ["FAKE_LOOKUP_MJS"]
os.execv(node, [node, lookup, *sys.argv[1:]])
'''


def order_row(id, state=3, nickname=None, first="Jane", last="Doe", company=None, due=None):
    return {"id": id, "stateId": state, "nickname": nickname, "dueDate": due,
            "user": {"firstName": first, "lastName": last} if first is not None else None,
            "company": {"name": company} if company else None}


class MacCase(unittest.TestCase):
    """A temp folder with the fake Mac commands, a fake home holding open-link, a fake OWA checkout and the lookup
    wrapper, wired in through env."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="open-order-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        (self.bin / "fake_mac.py").write_text(FAKE_MAC)
        link_dir = self.dir / "home" / ".local" / "bin"
        link_dir.mkdir(parents=True)
        for path in [self.bin / n for n in ("ssh", "sh", "ioreg", "osascript", "caffeinate")] + [link_dir / "open-link"]:
            path.write_text(f"#!/bin/sh\nexec {sys.executable} {self.bin / 'fake_mac.py'} {path.name} \"$@\"\n")
            path.chmod(0o755)
        self.mac()
        self.owa = self.dir / "owa"
        (self.owa / "node_modules").mkdir(parents=True)
        self.lookups_dir = self.dir / "lookup"
        self.lookups_dir.mkdir()
        (self.lookups_dir / "lookup.py").write_text(FAKE_LOOKUP)
        env = {"SCRUM_OPEN_ORDER_BIN": str(self.bin), "SCRUM_OWA_DIR": str(self.owa),
               "SCRUM_OPEN_ORDER_LOOKUP": f"{sys.executable} {self.lookups_dir / 'lookup.py'}",
               "FAKE_NODE": NODE or "node", "FAKE_LOOKUP_MJS": str(LOOKUP)}
        patcher = unittest.mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A fake ssh or lookup that starts slowly under full-run load must not read as "asleep or not reachable".
        timeouts = unittest.mock.patch.multiple(open_order, MAC_TIMEOUT=600, LOOKUP_TIMEOUT=600)
        timeouts.start()
        self.addCleanup(timeouts.stop)
        self.rows([order_row(560, company="Compa Coffee", due="2026-12-30T20:00:00.000Z")])

    def mac(self, **over):
        state = {"lock": "absent", "ssh_exit": 0, "hang": False, "open_link_exit": 0,
                 "tabs": [[101, 1, "https://mail.google.com/mail/u/0/"], [101, 2, "https://github.com/"]],
                 "front_now": ["https://github.com/", "GitHub"], "front": [], "redirect": {}, "titles": {},
                 "opened": [], "raised": [], **over}
        (self.bin / "mac.json").write_text(json.dumps(state))

    def mac_state(self):
        return json.loads((self.bin / "mac.json").read_text())

    def rows(self, orders):
        os.environ["SCRUM_OPEN_ORDER_ROWS"] = json.dumps({"orders": orders})

    def calls(self, cmd=None):
        f = self.bin / "calls.jsonl"
        rows = [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []
        return [r for r in rows if cmd is None or r["cmd"] == cmd]

    def lookups(self):
        f = self.lookups_dir / "lookups.jsonl"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def assert_nothing_ran(self):
        self.assertEqual(self.lookups(), [])
        self.assertEqual(self.calls(), [])

    def refused(self, *args, **kw):
        with self.assertRaises(open_order.OrderError) as ctx:
            open_order.open_order(*args, **kw)
        return str(ctx.exception)


class OwaDirTest(unittest.TestCase):
    def test_owa_dir_is_ink_labels(self):
        self.assertIs(open_order.owa_dir, ink_label.owa_dir)
        self.assertFalse(hasattr(open_order, "OWA_DIR_DEFAULT"))


class InputCheckTest(MacCase):
    def test_blank_order_and_unknown_mac_refused(self):
        cases = [
            ({"order": "", "mac": "shop"}, "order is blank. Give an order number or a customer name."),
            ({"order": "   ", "mac": "shop"}, "order is blank. Give an order number or a customer name."),
            ({"mac": "shop"}, "order is blank. Give an order number or a customer name."),
            ({"order": "560"}, "mac is required: main or shop."),
            ({"order": "560", "mac": ""}, "mac is required: main or shop."),
            ({"order": "560", "mac": "kitchen"}, "mac must be main or shop, not 'kitchen'."),
        ]
        for args, text in cases:
            with self.subTest(args):
                r = mcp_bridge.call_tool("open_order", args)
                self.assertEqual((r["isError"], r["content"][0]["text"]), (True, text))
                self.assertEqual(self.refused(args.get("order"), args.get("mac")), text)
        # The connector reads 560 as "560" and refuses a list before open_order runs (job 3144); open_order itself refuses both.
        self.assertEqual(self.refused(560, "shop"), "order must be text: an order number or a customer name.")
        self.assertEqual(self.refused("560", ["shop"]), "mac must be main or shop, not ['shop'].")
        r = mcp_bridge.call_tool("open_order", {"order": "560", "mac": ["shop"]})
        self.assertEqual((r["isError"], r["content"][0]["text"]), (True, "mac must be text"))
        self.assert_nothing_ran()
        self.assertEqual(self.mac_state()["opened"], [])


@unittest.skipUnless(NODE, "node is not installed")
class LookupTest(MacCase):
    """The real open-order-lookup.mjs over --rows fixture rows, through the logging wrapper."""

    def test_digits_are_an_order_id(self):
        self.rows([order_row(56, nickname="560 shirts"), order_row(560, company="Compa Coffee", due="2026-12-30T20:00:00Z"),
                   order_row(5600, nickname="Order 560")])
        for text in ("560", " 560 ", "#560", "0560"):
            with self.subTest(text):
                self.assertEqual(open_order.find(text), {"id": 560, "stateId": 3, "nickname": None, "firstName": "Jane",
                                                         "lastName": "Doe", "company": "Compa Coffee", "due": "Dec 30, 2026"})
        self.assertEqual([a[a.index("--owa-dir") + 2:a.index("--rows")] for a in self.lookups()], [["--id", "560"]] * 4)
        self.assertEqual(open_order.open_order("999", "shop"), "No order #999. Nothing was opened.")
        self.assertEqual(open_order.open_order("99999999999", "shop"), "No order #99999999999. Nothing was opened.")
        self.assertEqual(len(self.lookups()), 5)  # an id past Postgres' int range is never looked up
        self.assertEqual(self.calls(), [])

    def test_archived_and_completed_orders_skipped(self):
        self.rows([order_row(10 + state, state=state, company="Compa Coffee") for state in range(7)])
        self.assertEqual([o["id"] for o in open_order._lookup("--open")], [11, 12, 13, 14, 15])
        self.assertEqual(open_order.open_order("10", "shop"),
                         "Order #10 (Compa Coffee, Jane Doe) is archived, so it is not open. Nothing was opened.")
        self.assertEqual(open_order.open_order("16", "shop"),
                         "Order #16 (Compa Coffee, Jane Doe) is completed, so it is not open. Nothing was opened.")
        self.rows([order_row(10, state=0, company="Compa Coffee"), order_row(16, state=6, company="Compa Coffee"),
                   order_row(13, state=3, nickname="Spring tees", first="Ann", last="Lee")])
        self.assertEqual(open_order.find("compa"), "No open order matches 'compa'. Nothing was opened.")
        self.assertEqual(self.calls(), [])

    def test_due_date_is_the_pacific_day_across_daylight_saving(self):
        # The dashboard's order card shows formatDate(dueDate) in the Mac's zone (America/Los_Angeles); node runs
        # here in Tokyo, so a lookup that used its own zone would show the next day.
        os.environ["TZ"] = "Asia/Tokyo"
        dues = {1: "2026-03-08T07:30:00.000Z", 2: "2026-03-09T07:30:00.000Z", 3: "2026-11-01T07:30:00.000Z",
                4: "2026-11-02T07:30:00.000Z", 5: None}
        self.rows([order_row(i, nickname=f"Due {i}", due=d) for i, d in dues.items()])
        self.assertEqual({o["id"]: o["due"] for o in open_order._lookup("--open")},
                         {1: "Mar 7, 2026", 2: "Mar 9, 2026", 3: "Nov 1, 2026", 4: "Nov 1, 2026", 5: None})

    def test_lookup_failure_is_named_and_redacted(self):
        r = subprocess.run([NODE, str(LOOKUP), "--owa-dir", str(self.owa), DB_URL], capture_output=True, text=True,
                           timeout=300)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "open-order-lookup: unknown argument [redacted]\n"))
        r = subprocess.run([NODE, str(LOOKUP), "--owa-dir", str(self.owa), "--id", "56x"], capture_output=True,
                           text=True, timeout=300)
        self.assertEqual((r.returncode, r.stderr), (1, "open-order-lookup: --id must be a whole number\n"))
        crash = self.dir / "crash.py"
        crash.write_text(f"import sys\nprint('PrismaClientInitializationError: cannot reach {DB_URL}', file=sys.stderr)\n"
                         "sys.exit(1)\n")
        os.environ["SCRUM_OPEN_ORDER_LOOKUP"] = f"{sys.executable} {crash}"
        self.assertEqual(self.refused("560", "shop"), "The order lookup failed: PrismaClientInitializationError: "
                                                      "cannot reach [redacted]. Nothing was opened.")
        crash.write_text("print('not json')\n")
        self.assertEqual(self.refused("560", "shop"), "The order lookup gave no answer. Nothing was opened.")
        hang = self.dir / "hang.py"
        hang.write_text("import time\ntime.sleep(600)\n")
        os.environ["SCRUM_OPEN_ORDER_LOOKUP"] = f"{sys.executable} {hang}"
        started = time.monotonic()
        with unittest.mock.patch.object(open_order, "LOOKUP_TIMEOUT", 1):
            self.assertEqual(self.refused("560", "shop"), "The order lookup gave no answer in 1 s. Nothing was opened.")
        self.assertLess(time.monotonic() - started, 300)  # under the fake's 600 s
        self.assertEqual(self.calls(), [])

    def test_node_or_onewitharts_missing_is_named(self):
        os.environ.pop("SCRUM_OPEN_ORDER_LOOKUP")
        empty = self.dir / "no-node"
        empty.mkdir()
        with unittest.mock.patch.dict(os.environ, {"PATH": str(empty)}), \
                unittest.mock.patch.object(open_order, "UV_EXTRA_DIRS", [str(empty)]):
            self.assertIn("node was not found on PATH", self.refused("560", "shop"))
        shutil.rmtree(self.owa / "node_modules")
        self.assertEqual(self.refused("560", "shop"),
                         f"{self.owa / 'node_modules'} is missing; run npm install in {self.owa}. Nothing was opened.")
        shutil.rmtree(self.owa)
        self.assertEqual(self.refused("560", "shop"),
                         f"The onewitharts checkout {self.owa} is missing, so there is no order lookup. Nothing was opened.")
        self.assertEqual(self.calls(), [])

    def test_lookup_reads_only(self):
        src = LOOKUP.read_text()
        tx_calls = re.findall(r"\btx\.(\w+)\.(\w+)\(", src)
        self.assertEqual(sorted({m for _, m in tx_calls}), ["findMany", "findUnique"])
        self.assertEqual(sorted({t for t, _ in tx_calls}), ["order"])
        self.assertEqual(re.findall(r"\$\w+", re.sub(r"\$\{", "", src)), ["$transaction", "$executeRaw", "$disconnect"])
        self.assertRegex(src, r"\$transaction\(\s*async \(tx\) => \{\s*await tx\.\$executeRaw`SET TRANSACTION READ ONLY`;")
        self.assertNotRegex(src, r"\b\w+\.\w+\.(create|createMany|update|updateMany|upsert|delete|deleteMany)\(")
        self.assertNotRegex(src, r"executeRawUnsafe|queryRaw|include:")
        self.assertEqual(re.findall(r"\bprisma\.(\$?\w+)", src), ["$transaction", "$disconnect"])
        self.assertIn("const OPEN_STATES = [1, 2, 3, 4, 5];", src)
        self.assertIn("where: { stateId: { in: OPEN_STATES } }", src)


@unittest.skipUnless(NODE, "node is not installed")
class MatchTest(MacCase):
    """A customer name against the open orders' nickname, first and last name and company."""

    def setUp(self):
        super().setUp()
        self.rows([order_row(560, company="Compa Coffee", due="2026-12-30T20:00:00.000Z"),
                   order_row(31, nickname="Spring tees", first="Ann", last="Lee"),
                   order_row(32, nickname="Spring hats", first="Anne", last="Lee", due="2027-01-05T20:00:00.000Z")])

    def test_one_match_opens(self):
        self.assertIn("order #560 (Compa Coffee, Jane Doe)", open_order.open_order("compa", "shop"))
        self.assertEqual([c["args"] for c in self.calls("open-link")], [["owa", DASH + "560"]])
        self.assertIn("orderId=560'", remote_script(self.calls("ssh")[0]))
        # Words that match exactly win over the near ones: Ann is not Anne.
        self.assertEqual(open_order.find("Ann Lee")["id"], 31)
        self.assertEqual(open_order.find("the spring tees order")["id"], 31)
        self.assertEqual(open_order.find("jane")["id"], 560)

    def test_two_matches_return_choices_and_open_nothing(self):
        self.assertEqual(open_order.open_order("lee", "shop"),
                         "2 open orders match 'lee':\n"
                         "- #32 Anne Lee \"Spring hats\", due Jan 5, 2027\n"
                         "- #31 Ann Lee \"Spring tees\", no due date\n"
                         "Say which order number to open. Nothing was opened.")
        self.assertEqual(open_order.open_order("spring", "main"),
                         "2 open orders match 'spring':\n"
                         "- #32 Anne Lee \"Spring hats\", due Jan 5, 2027\n"
                         "- #31 Ann Lee \"Spring tees\", no due date\n"
                         "Say which order number to open. Nothing was opened.")
        self.rows([order_row(100 + i, company="Compa Coffee") for i in range(12)])
        self.assertEqual(open_order.open_order("compa coffee", "shop"),
                         "12 open orders match 'compa coffee':\n"
                         + "".join(f"- #{i} Compa Coffee, Jane Doe, no due date\n" for i in range(111, 101, -1))
                         + "- and 2 more\nSay which order number to open. Nothing was opened.")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.mac_state()["opened"], [])

    def test_no_match_says_so(self):
        for text in ("Zebra", "  Zebra ", "Compa Zebra"):
            with self.subTest(text):
                self.assertEqual(open_order.open_order(text, "shop"),
                                 f"No open order matches '{text.strip()}'. Nothing was opened.")
        self.assertEqual(self.calls(), [])

    def test_misspelled_name_still_matches(self):
        for text in ("Compro", "compa cofee", "COMPA-COFFEE!", "Coffee, Compa", "Compa's", "Compa\u2019s"):
            with self.subTest(text):
                self.assertEqual(open_order.find(text)["id"], 560)
        self.assertEqual(open_order.find("Zebra"), "No open order matches 'Zebra'. Nothing was opened.")

    def test_literal_percent_and_underscore(self):
        self.rows([order_row(40, nickname="100% cotton tees", first="Ray", last="Diaz"),
                   order_row(41, nickname="shop_floor", first=None),
                   order_row(42, company="Red Dog")])
        self.assertEqual(open_order.find("100%")["id"], 40)
        self.assertEqual(open_order.find("shop_floor")["id"], 41)
        for text in ("%", "_", "%%", "r_d", "R%"):
            with self.subTest(text):
                self.assertEqual(open_order.find(text), f"No open order matches '{text}'. Nothing was opened.")
        self.assertEqual(self.calls(), [])


def remote_script(call):
    """The shell script an ssh call ran on the Mac: its one remote command is `/bin/sh -c <script>`."""
    words = shlex.split(call["args"][-1])
    assert words[:2] == ["/bin/sh", "-c"] and len(words) == 3, words
    return words[2]


@unittest.skipUnless(NODE, "node is not installed")
class OpenFlowTest(MacCase):
    def wait_call(self, cmd):
        """The fake's log of `cmd`, polled: caffeinate runs in the background, so its line can land after the answer."""
        deadline = time.monotonic() + 300
        while not self.calls(cmd) and time.monotonic() < deadline:
            time.sleep(0.05)
        return self.calls(cmd)

    def test_open_runs_the_report_command_in_one_ssh_call(self):
        open_order.open_order("560", "shop")
        ssh = self.calls("ssh")
        self.assertEqual(len(ssh), 1)
        self.assertEqual(ssh[0]["args"][:5], SSH_OPTIONS)
        self.assertEqual(len(ssh[0]["args"]), 6)
        script = remote_script(ssh[0])
        wake = script.index("caffeinate -u -t 5 ")
        link = script.index("~/.local/bin/open-link owa 'https://onewitharts.com/admin/dashboard?view=orders&orderId=560'")
        front = script.index("tell application \"Google Chrome\" to activate")
        self.assertLess(wake, link)
        self.assertLess(link, front)
        self.assertEqual([(c["args"], c["remote"]) for c in self.wait_call("caffeinate")], [(["-u", "-t", "5"], True)])
        self.assertEqual([(c["args"], c["remote"]) for c in self.calls("open-link")], [(["owa", DASH + "560"], True)])
        ran = [c["cmd"] + (" activate" if c["cmd"] == "osascript" and "to activate" in c["args"][1] else "")
               for c in self.calls()]
        self.assertLess(ran.index("open-link"), ran.index("osascript activate"))
        self.assertEqual(self.calls("sh"), [])

    def test_order_id_comes_from_the_lookup_never_the_callers_text(self):
        self.rows([order_row(560, company="Compa Coffee"), order_row(7, nickname="x'; touch pwned; '")])
        for text in ("0560", "#560", "compa coffee"):
            with self.subTest(text):
                open_order.open_order(text, "shop")
                script = remote_script(self.calls("ssh")[-1])
                self.assertIn("orderId=560'", script)
                self.assertNotIn(text, script.lower())
        self.assertEqual([c["args"] for c in self.calls("open-link")], [["owa", DASH + "560"]] * 3)
        self.assertFalse((self.dir / "home" / "pwned").exists())
        with self.assertRaises(AssertionError):  # an AppleScript with a ' would end the shell's quoting early
            open_order._osa('tell application "Google Chrome" to get title of front window -- it\'s')

    def test_main_runs_locally_with_no_ssh(self):
        open_order.open_order("560", "main")
        self.assertEqual(self.calls("ssh"), [])
        sh = self.calls("sh")
        self.assertEqual(len(sh), 1)
        self.assertEqual(sh[0]["args"][0], "-c")
        self.assertIn("~/.local/bin/open-link owa 'https://onewitharts.com/admin/dashboard?view=orders&orderId=560'",
                      sh[0]["args"][1])
        self.assertEqual([(c["args"], c["remote"]) for c in self.calls("open-link")], [(["owa", DASH + "560"], False)])
        self.assertEqual([c["remote"] for c in self.wait_call("caffeinate")], [False])

    def test_already_open_tab_brought_forward_not_reopened(self):
        near = [[101, 1, DASH + "5600"], [101, 2, "https://example.com/?view=orders&orderId=560"],
                [101, 3, "https://onewitharts.com/order/560"], [101, 4, DASH + "56"]]
        self.mac(tabs=near)
        open_order.open_order("560", "shop")
        self.assertEqual(self.mac_state()["raised"], [])
        self.assertEqual([c["args"] for c in self.calls("open-link")], [["owa", DASH + "560"]])
        self.wait_call("caffeinate")
        for url in (DASH_WWW + "560", "https://onewitharts.com/admin/dashboard?orderId=560&view=orders",
                    DASH + "560#notes"):
            with self.subTest(url):
                (self.bin / "calls.jsonl").unlink()
                self.mac(tabs=near + [[202, 1, "https://github.com/"], [202, 2, url], [303, 1, DASH + "560"]])
                self.assertIn("order #560", open_order.open_order("560", "shop"))
                self.assertEqual(self.mac_state()["raised"], [[202, 2]])
                self.assertEqual(self.mac_state()["opened"], [])
                self.assertEqual(self.calls("open-link"), [])
                self.assertEqual(len(self.calls("ssh")), 1)
                raise_call = [c for c in self.calls("osascript") if "set active tab index" in c["args"][1]]
                self.assertEqual([c["args"][2:] for c in raise_call], [["202", "2"]])
                self.assertIn("set index of w to 1", raise_call[0]["args"][1])
                self.assertEqual([c["remote"] for c in self.wait_call("caffeinate")], [True])

    def test_other_tabs_never_closed_or_changed(self):
        scripts = []
        for tabs in ([[101, 1, "https://mail.google.com/mail/u/0/"]],
                     [[101, 1, "https://mail.google.com/mail/u/0/"], [202, 1, DASH + "560"]]):
            self.mac(tabs=tabs)
            open_order.open_order("560", "shop")
            self.wait_call("caffeinate")
            self.assertEqual(self.mac_state()["tabs"], tabs)
            scripts.append(remote_script(self.calls("ssh")[-1]))
            (self.bin / "calls.jsonl").rename(self.bin / f"calls-{len(scripts)}.jsonl")
        scripts += [json.loads(line)["args"][1] for n in (1, 2) for line in (self.bin / f"calls-{n}.jsonl").read_text()
                    .splitlines() if json.loads(line)["cmd"] == "osascript"]
        self.assertEqual(self.mac_state()["raised"], [[202, 1]])
        scripts += [c["args"][1] for c in self.calls("osascript")]
        forbidden = re.compile(r"\b(close|set URL|reload|execute|delete|move|go back|go forward|quit)\b", re.I)
        self.assertGreaterEqual(len(scripts), 4)
        for script in scripts:
            self.assertIsNone(forbidden.search(script), script)

    def test_answers_only_after_front_tab_matches(self):
        opened = "Opened order #560 (Compa Coffee, Jane Doe) on the shop Mac: Admin Dashboard - One With Arts"
        self.assertEqual(open_order.open_order("560", "shop"), opened)
        ran = [c["cmd"] + (" front" if c["cmd"] == "osascript" and "loading of" in c["args"][1] else "")
               for c in self.calls()]
        self.assertLess(ran.index("open-link"), ran.index("osascript front"))
        self.assertEqual([c["args"][2:] for c in self.calls("osascript") if "loading of" in c["args"][1]],
                         [["orderId=560"]])
        # The dashboard as Chrome shows it after the site's redirect to www (onewitharts job 3405).
        self.mac(redirect={DASH + "560": DASH_WWW + "560"})
        self.assertEqual(open_order.open_order("560", "shop"), opened)
        self.mac(tabs=[[202, 4, DASH_WWW + "560&tab=art"]], titles={DASH_WWW + "560&tab=art": "Compa Coffee - Admin"})
        self.assertEqual(open_order.open_order("compa", "main"),
                         "Opened order #560 (Compa Coffee, Jane Doe) on the main Mac: Compa Coffee - Admin. Its tab "
                         "was already open, so no new tab was made.")

    def test_answer_names_the_customer_else_the_nickname(self):
        # Order.userId, companyId and nickname are all optional in onewitharts' schema ("No Account Yet" orders).
        for row, who in ((order_row(560), "Jane Doe"), (order_row(560, first="Jane ", last=" Doe"), "Jane Doe"),
                         (order_row(560, first=" ", last="Doe"), "Doe"),
                         (order_row(560, nickname=" Spring tees ", first=None), "Spring tees"),
                         (order_row(560, first=None), "no name")):
            with self.subTest(who):
                self.rows([row])
                self.assertEqual(open_order.open_order("560", "shop"),
                                 f"Opened order #560 ({who}) on the shop Mac: Admin Dashboard - One With Arts")
                self.wait_call("caffeinate")

    def test_reading_tabs_never_starts_chrome(self):
        # `tell application` starts an app that is not running, which a dry run must not do, so each read checks
        # first; the fake osascript runs no AppleScript, so this is pinned as text.
        self.assertEqual(open_order.TABS.splitlines()[:2],
                         ['if application "Google Chrome" is running then', 'tell application "Google Chrome"'])
        self.assertEqual(open_order.FRONT.splitlines()[1:3],
                         ['if application "Google Chrome" is not running then return ""', 'tell application "Google Chrome"'])

    def test_front_check_stops_on_the_needle_as_given(self):
        # The fake osascript runs no AppleScript, so the exit test is pinned as text: it stops on the argument as
        # given ('orderId=560', '/order/560'), never a prefixed copy of it, and on '' (the dry run) once the tab has
        # loaded, since in AppleScript "abc" contains "" is false.
        exit_test = [line for line in open_order.FRONT.splitlines() if "exit repeat" in line]
        self.assertEqual(exit_test, ['if not (loading of t) and ((item 1 of argv) is "" or (URL of t) contains '
                                     '(item 1 of argv)) then exit repeat'])

    def test_front_tab_different_says_not_confirmed(self):
        cases = [(["https://github.com/", "GitHub"], "its front Chrome tab is https://github.com/."),
                 ([DASH + "5600", DASH_TITLE], f"its front Chrome tab is {DASH}5600."),
                 (["https://example.com/admin/dashboard?orderId=560", "Example"],
                  "its front Chrome tab is https://example.com/admin/dashboard?orderId=560."),
                 (None, "its front Chrome tab could not be read.")]
        for front, said in cases:
            with self.subTest(front):
                self.mac(front=[front])
                answer = open_order.open_order("560", "shop")
                self.assertEqual(answer, f"Could not confirm order #560 (Compa Coffee, Jane Doe) is on the shop Mac's "
                                         f"screen: {said}")
                self.assertNotIn("opened", answer.lower())
                self.assertEqual(self.mac_state()["opened"], [["owa", DASH + "560"]])

    def test_not_signed_in_opens_public_page_and_says_so(self):
        sign_in = "https://www.onewitharts.com/?callbackUrl=%2Fadmin%2Fdashboard%3Fview%3Dorders%26orderId%3D560"
        public = "https://onewitharts.com/order/560"
        self.mac(redirect={DASH + "560": sign_in}, titles={sign_in: "One With Arts", public: "Order 560 | One With Arts"})
        self.assertEqual(open_order.open_order("560", "shop"),
                         "Opened the public page of order #560 (Compa Coffee, Jane Doe) on the shop Mac: Order 560 | "
                         "One With Arts. Its Chrome is not signed in to the dashboard.")
        self.assertEqual(self.mac_state()["opened"], [["owa", DASH + "560"], ["owa", public]])
        self.assertEqual(len(self.calls("ssh")), 1)
        self.assertEqual([c["args"][2:] for c in self.calls("osascript") if "loading of" in c["args"][1]],
                         [["orderId=560"], ["/order/560"]])
        self.mac(redirect={DASH + "560": sign_in, public: "https://github.com/"})
        self.assertEqual(open_order.open_order("560", "main"),
                         "Could not confirm the public page of order #560 (Compa Coffee, Jane Doe) is on the main Mac's "
                         "screen: its front Chrome tab is https://github.com/. Its Chrome is not signed in to the "
                         "dashboard.")
        self.mac(redirect={DASH + "560": DASH_WWW + "561"})  # signed in, another order in front
        self.assertTrue(open_order.open_order("560", "shop").startswith("Could not confirm order #560"))
        self.assertEqual(self.mac_state()["opened"], [["owa", DASH + "560"]])

    def test_locked_mac_says_so_and_opens_nothing(self):
        for mac in open_order.MACS:
            with self.subTest(mac):
                self.mac(lock="true", tabs=[[202, 1, DASH + "560"]])
                self.assertEqual(open_order.open_order("560", mac),
                                 f"The {mac} Mac is locked, so order #560 (Compa Coffee, Jane Doe) is not on its "
                                 "screen. Unlock it and ask again.")
                self.assertEqual([c["args"] for c in self.calls("ioreg")][-1:], [["-n", "Root", "-d1", "-a"]])
                self.assertEqual((self.calls("osascript"), self.calls("caffeinate"), self.calls("open-link")), ([], [], []))
                self.assertEqual((self.mac_state()["opened"], self.mac_state()["raised"]), ([], []))
        self.mac(lock="false")
        self.assertTrue(open_order.open_order("560", "shop").startswith("Opened order #560"))

    def test_asleep_or_ssh_down_says_so(self):
        self.mac(ssh_exit=255)
        self.assertEqual(self.refused("560", "shop"), "The shop Mac is asleep or not reachable (ssh: connect to host "
                                                      "shopmac port 22: Operation timed out). Nothing was opened.")
        self.assertEqual([c["cmd"] for c in self.calls()], ["ssh"])
        self.mac(hang=True)
        started = time.monotonic()
        with unittest.mock.patch.object(open_order, "MAC_TIMEOUT", 1):
            self.assertEqual(self.refused("560", "shop"), "The shop Mac is asleep or not reachable: it gave no answer in "
                                                          "1 s, so order #560 may not be on its screen.")
            self.assertEqual(self.refused("560", "main"), "The main Mac gave no answer in 1 s, so order #560 may not be "
                                                          "on its screen.")
        self.assertLess(time.monotonic() - started, 300)  # under the fake's 600 s
        self.mac(ssh_exit=1)  # 255 is ssh's own failure; any other exit is the remote shell's
        self.assertEqual(self.refused("560", "shop"), "The shop Mac's shell failed (ssh: connect to host shopmac port "
                                                      "22: Operation timed out), so order #560 may not be on its screen.")
        self.mac()  # nothing was left behind: the next call opens it
        self.assertTrue(open_order.open_order("560", "shop").startswith("Opened order #560"))

    def test_open_link_failure_is_named(self):
        self.mac(open_link_exit=2)
        self.assertEqual(self.refused("560", "shop"), "On the shop Mac, open-link exit 2: open-link: no Chrome profile "
                                                      "for owa. Order #560 is not on its screen.")
        self.assertEqual([c["args"][1] for c in self.calls("osascript") if "loading of" in c["args"][1]], [])

    def test_no_password_or_keystroke_in_any_command(self):
        self.mac(lock="true")
        open_order.open_order("560", "shop")
        self.mac(tabs=[[202, 1, DASH + "560"]])
        open_order.open_order("560", "shop")
        self.mac(redirect={DASH + "560": "https://onewitharts.com/"})
        open_order.open_order("560", "main")
        self.wait_call("caffeinate")
        texts = [" ".join(c["args"]) for c in self.calls()] + [(SKILL / "open_order.py").read_text()]
        forbidden = re.compile(r"passw|keystroke|key code|System Events|loginwindow|sudo|\bsecurity\b|keychain|"
                               r"CGSession -suspend|pmset", re.I)
        for text in texts:
            self.assertIsNone(forbidden.search(text), text[:300])
        self.assertEqual(len(self.calls("ssh")), 2)

    def test_one_node_and_one_ssh_per_call(self):
        sign_in = "https://onewitharts.com/?callbackUrl=%2Fadmin%2Fdashboard"
        for text, mac, over, lookup, shells in [("560", "shop", {}, ["--id", "560"], ["ssh"]),
                                                ("compa", "shop", {}, ["--open"], ["ssh"]),
                                                ("560", "shop", {"redirect": {DASH + "560": sign_in}}, ["--id", "560"],
                                                 ["ssh"]),
                                                ("560", "shop", {"tabs": [[202, 1, DASH + "560"]]}, ["--id", "560"],
                                                 ["ssh"]),
                                                ("560", "main", {}, ["--id", "560"], ["sh"])]:
            with self.subTest((text, mac, over)):
                self.mac(**over)
                for f in (self.bin / "calls.jsonl", self.lookups_dir / "lookups.jsonl"):
                    f.unlink(missing_ok=True)
                open_order.open_order(text, mac)
                self.wait_call("caffeinate")
                self.assertEqual([a[a.index("--owa-dir") + 2:a.index("--rows")] for a in self.lookups()], [lookup])
                self.assertEqual([c["cmd"] for c in self.calls() if c["cmd"] in ("ssh", "sh")], shells)
                if mac == "shop":
                    self.assertEqual(self.calls("ssh")[0]["args"][:4], ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5"])
        self.assertEqual(DEFAULT_LOOKUP_TIMEOUT, 20)
        # The front check ends within 3 s when the tab never shows the order: 8 polls 0.25 s apart, each poll up to
        # 0.08 s of AppleScript besides its delay (12 polls took 3.68 s and 9 took 2.84 to 3.01 s on the main Mac,
        # 2026-12-21).
        self.assertEqual((open_order.FRONT_TRIES, open_order.FRONT_DELAY), (8, 0.25))
        script = open_order.remote_script(560, "owa")
        self.assertEqual(script.count("repeat 8 times"), 2)
        self.assertEqual(script.count("delay 0.25"), 2)

    def test_cli_prints_the_answer_and_seconds(self):
        def cli(*args):
            r = subprocess.run([sys.executable, "-c", CLI_WRAPPER, *args], capture_output=True, text=True,
                               timeout=300)
            out = json.loads(r.stdout)
            self.assertIsInstance(out.pop("seconds"), float)
            return r.returncode, out
        self.assertEqual(cli("--order", "560", "--mac", "shop"), (0, {
            "answer": "Opened order #560 (Compa Coffee, Jane Doe) on the shop Mac: Admin Dashboard - One With Arts"}))
        self.assertEqual(cli("--order", "560", "--mac", "kitchen"), (1, {"error": "mac must be main or shop, not 'kitchen'."}))
        self.mac(ssh_exit=255)
        self.assertEqual(cli("--order", "560", "--mac", "shop"), (1, {
            "error": "The shop Mac is asleep or not reachable (ssh: connect to host shopmac port 22: Operation timed "
                     "out). Nothing was opened."}))
        self.mac()
        code, out = cli("--dry-run", "--order", "560", "--mac", "main")
        self.assertEqual((code, out["answer"][:9]), (0, "Dry run: "))
        self.assertEqual(self.mac_state()["opened"], [])

    def test_dry_run_reads_tabs_and_changes_nothing(self):
        self.assertEqual(open_order.open_order("560", "shop", dry_run=True),
                         "Dry run: would open order #560 (Compa Coffee, Jane Doe) on the shop Mac; no tab of it is open "
                         "there. Its front Chrome tab is https://github.com/. Nothing changed.")
        self.mac(tabs=[[202, 1, DASH + "560"]], front_now=[DASH + "12", DASH_TITLE])
        self.assertEqual(open_order.open_order("compa", "main", dry_run=True),
                         "Dry run: would bring the open tab of order #560 (Compa Coffee, Jane Doe) to the front on the "
                         f"main Mac. Its front Chrome tab is {DASH}12. Nothing changed.")
        self.mac(lock="true")
        self.assertEqual(open_order.open_order("560", "shop", dry_run=True),
                         "Dry run: the shop Mac is locked, so order #560 (Compa Coffee, Jane Doe) would not open. Nothing "
                         "changed.")
        self.mac(front_now=None)
        self.assertEqual(open_order.open_order("560", "shop", dry_run=True),
                         "Dry run: would open order #560 (Compa Coffee, Jane Doe) on the shop Mac; no tab of it is open "
                         "there. Its front Chrome tab could not be read. Nothing changed.")
        self.assertEqual(open_order.open_order("Zebra", "shop", dry_run=True),
                         "No open order matches 'Zebra'. Nothing was opened.")
        self.assertEqual(sorted({c["cmd"] for c in self.calls()}), ["ioreg", "osascript", "sh", "ssh"])
        osa = [c["args"] for c in self.calls("osascript")]
        self.assertEqual(sorted({"tabs" if "URL of every tab" in a[1] else "front" if "loading of" in a[1] else a[1]
                                 for a in osa}), ["front", "tabs"])
        self.assertEqual([a[2:] for a in osa if "loading of" in a[1]], [[""]] * 3)
        self.assertEqual((self.mac_state()["opened"], self.mac_state()["raised"]), ([], []))
        self.assertEqual(self.calls("caffeinate"), [])  # a dry run's script has no caffeinate to land late

    def test_a_test_never_reaches_a_real_mac(self):
        os.environ.pop("SCRUM_OPEN_ORDER_BIN")
        real_popen, reached = subprocess.Popen, []

        def popen(cmd, **kw):  # the lookup runs; anything else would be the real Mac
            if str(self.lookups_dir) in " ".join(cmd):
                return real_popen(cmd, **kw)
            reached.append(cmd)
            raise AssertionError(f"reached a real Mac: {cmd[:3]}")
        for mac in open_order.MACS:
            with self.subTest(mac), unittest.mock.patch.object(subprocess, "run") as run, \
                    unittest.mock.patch.object(subprocess, "Popen", side_effect=popen):
                self.assertEqual(self.refused("560", mac), "A test may not reach a real Mac: set SCRUM_OPEN_ORDER_BIN "
                                                           "to a folder of fake Mac commands.")
                run.assert_not_called()
        self.assertEqual(reached, [])

    def test_mac_with_no_answer_is_an_error(self):
        for out, dry_run, said in [("", False, "The shop Mac gave no answer (no output)."),
                                   ("FRONT \n", False, "The shop Mac gave no answer (FRONT)."),
                                   ("", True, "The shop Mac gave no answer to the dry run.")]:
            with self.subTest((out, dry_run)), unittest.mock.patch.object(open_order, "_on_mac", return_value=out):
                self.assertEqual(self.refused("560", "shop", dry_run=dry_run), said)

def digest_row(id, state=3, state_name="In production", nickname=None, qty=50, **kw):
    """An order row as the digest select reads it, plus every field the digest must never carry out."""
    row = order_row(id, state=state, nickname=nickname, **kw)
    row.update({
        "state": {"name": state_name}, "totalQty": qty, "totalPrintPrice": 1234.5, "paymentStatus": "paid",
        "stripePaymentIntentId": "pi_SECRET", "shippingAddress": "12 Secret Lane", "email": "leak@example.com",
        "phone": "208-555-0199",
        "orderLineItems": [
            {"qty": qty, "rate": 9.99, "amount": 499.5, "blankMaster": {"styleName": "Gildan 5000"},
             "blankVariant": None,
             "orderLineItemSizes": [{"qty": 30, "price": 3.5, "blankVariant": {"color": "Black"}},
                                    {"qty": 12, "price": 3.5, "blankVariant": {"color": "Black"}},
                                    {"qty": 8, "price": 3.5, "blankVariant": {"color": "Navy"}}],
             "embellishmentBridge": {"embellishments": [
                 {"location": "front", "colorCount": 2, "inkType": "plastisol", "price": 4.25},
                 {"location": "back", "colorCount": 1, "inkType": None, "price": 5.5}]}},
            {"qty": 7, "blankMaster": {"styleName": "Bella 3001"}, "blankVariant": {"color": "White"},
             "orderLineItemSizes": [],
             "embellishmentBridge": {"embellishments": [
                 {"location": "front", "colorCount": 2, "inkType": "plastisol", "price": 4.25}]}},
        ],
    })
    return row


LEAKS = ("1234", "paid", "pi_SECRET", "Secret Lane", "leak@example.com", "208-555-0199", "9.99", "4.25", "price",
         "email", "phone", "address", "payment")


@unittest.skipUnless(NODE, "node is not installed")
class DigestLookupTest(MacCase):
    def run_digest(self):
        return json.loads(subprocess.run([NODE, str(LOOKUP), "--owa-dir", str(self.owa), "--digest", "--rows",
                                          os.environ["SCRUM_OPEN_ORDER_ROWS"]], capture_output=True, text=True,
                                         check=True).stdout)["orders"]

    def test_digest_lists_open_states_only_with_garments_and_prints(self):
        self.rows([digest_row(10, state=0, nickname="Gone"), digest_row(11, state=1, state_name="Needs review"),
                   digest_row(12, state=5, state_name="Picked Up", nickname="Necessity", company="Necessity Co",
                              due="2026-12-30T20:00:00Z"), digest_row(13, state=6, nickname="Done")])
        orders = self.run_digest()
        self.assertEqual([o["id"] for o in orders], [11, 12])
        self.assertEqual(orders[1], {
            "id": 12, "stateId": 5, "stateName": "Picked Up", "nickname": "Necessity", "firstName": "Jane",
            "lastName": "Doe", "company": "Necessity Co", "due": "Dec 30, 2026", "totalQty": 50,
            "items": [{"style": "Gildan 5000", "color": "Black", "qty": 42}, {"style": "Gildan 5000", "color": "Navy", "qty": 8},
                      {"style": "Bella 3001", "color": "White", "qty": 7}],
            "prints": [{"location": "front", "colorCount": 2, "inkType": "plastisol"},
                       {"location": "back", "colorCount": 1, "inkType": None}]})

    def test_disabled_print_locations_are_left_out_per_line_item(self):
        row = digest_row(12, nickname="Necessity")
        a, b = row["orderLineItems"]
        a["disabledPrintLocations"] = ["back"]
        b["disabledPrintLocations"] = ["front"]
        b["embellishmentBridge"]["embellishments"].append(
            {"location": "back", "colorCount": 3, "inkType": None})
        self.rows([row])
        prints = self.run_digest()[0]["prints"]
        self.assertEqual(prints, [{"location": "front", "colorCount": 2, "inkType": "plastisol"},
                                  {"location": "back", "colorCount": 3, "inkType": None}])

    def test_digest_json_and_text_carry_no_price_payment_or_contact(self):
        self.rows([digest_row(12, nickname="Necessity")])
        raw = json.dumps(self.run_digest())
        cache = self.dir / "cache.json"
        cache.write_text(json.dumps({"at": time.time(), "ok": True, "orders": json.loads(raw)}))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_ORDERS_DIGEST_CACHE": str(cache)}):
            text = open_order.orders_digest_text()
        for leak in LEAKS:
            self.assertNotIn(leak.lower(), raw.lower())
            self.assertNotIn(leak.lower(), text.lower())

    def test_digest_selects_no_money_or_contact_field(self):
        src = LOOKUP.read_text()
        block = src[src.index("const DIGEST_SELECT"):src.index("const DB_URL")]
        for field in ("price", "rate", "amount", "cost", "email", "phone", "address", "payment", "stripe", "total"):
            self.assertNotRegex(block.replace("totalQty", ""), "(?i)" + field)


class DigestTextTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="digest-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cache = self.dir / "cache.json"
        patcher = unittest.mock.patch.dict(os.environ, {
            "SCRUM_ORDERS_DIGEST_CACHE": str(self.cache), "SCRUM_OWA_DIR": str(self.dir),
            "SCRUM_OPEN_ORDER_LOOKUP": f"{sys.executable} -c 'import sys; sys.exit(3)'"})
        patcher.start()
        self.addCleanup(patcher.stop)
        # A refresh's slow lookup process must not be written as "gave no answer".
        timeout = unittest.mock.patch.object(open_order, "LOOKUP_TIMEOUT", 600)
        timeout.start()
        self.addCleanup(timeout.stop)

    def write(self, age=0, **data):
        self.cache.write_text(json.dumps({"at": time.time() - age, "ok": True, "orders": [], **data}))

    def wait_cache(self, check):
        deadline = time.time() + 300
        while time.time() < deadline:
            data = json.loads(self.cache.read_text()) if self.cache.exists() else {}
            if check(data):
                return data
            time.sleep(0.05)
        self.fail("the background refresh never wrote the cache")

    def necessity(self):
        return {"id": 12, "stateId": 3, "stateName": "In production", "nickname": "Necessity", "firstName": "Jane",
                "lastName": "Doe", "company": None, "due": "Dec 30, 2026", "totalQty": 50,
                "items": [{"style": "Gildan 5000", "color": "Black", "qty": 50}],
                "prints": [{"location": "front", "colorCount": 2, "inkType": "plastisol"}]}

    def test_cached_text_is_instant_with_the_pacific_read_time_first(self):
        self.write(orders=[self.necessity()])
        with unittest.mock.patch.object(open_order.threading, "Thread") as thread:  # a fresh cache waits on nothing
            text = open_order.orders_digest_text()
        thread.assert_not_called()
        self.assertRegex(text.splitlines()[0], r"^Open orders, read at [A-Z][a-z]{2} \d+, \d{4} \d+:\d\d [AP]M P[SD]T \(Pacific\)")

    def test_pacific_time_is_converted(self):
        self.cache.write_text(json.dumps({"at": 1782000000, "ok": True, "orders": []}))  # 2026-06-21 00:00 UTC
        self.assertIn("read at Jun 20, 2026 5:00 PM PDT", open_order.orders_digest_text())

    def test_pacific_abbreviation_follows_daylight_saving(self):
        rows = ((1766404800, "Dec 22, 2025 4:00 AM PST"), (1782129600, "Jun 22, 2026 5:00 AM PDT"),
                (1772963999, "Mar 8, 2026 1:59 AM PST"), (1772964000, "Mar 8, 2026 3:00 AM PDT"),
                (1793523599, "Nov 1, 2026 1:59 AM PDT"), (1793523600, "Nov 1, 2026 1:00 AM PST"))
        for at, want in rows:
            self.cache.write_text(json.dumps({"at": at, "ok": True, "orders": []}))
            with unittest.mock.patch.object(open_order.threading, "Thread"):  # the old cache would start a refresh
                self.assertIn("read at " + want, open_order.orders_digest_text())

    def test_null_qty_line_reads_as_zero(self):
        order = self.necessity()
        order["items"] = [{"style": "Gildan 5000", "color": "Black", "qty": None}]
        self.write(orders=[order])
        self.assertIn("Garments: 0 Gildan 5000 Black", open_order.orders_digest_text())

    def test_necessity_fixture_names_the_size_and_state(self):
        self.write(orders=[self.necessity()])
        text = open_order.orders_digest_text()
        self.assertIn('#12 "Necessity" Jane Doe: In production, due Dec 30, 2026, 50 pieces', text)
        self.assertIn("Garments: 50 Gildan 5000 Black", text)
        self.assertIn("Prints: front, 2 colors, plastisol", text)
        self.assertIn("Completed and archived orders are not listed", text)

    def test_failure_names_time_and_reason_without_the_database_url(self):
        self.cache.write_text(json.dumps({"at": time.time(), "ok": False, "error": "The order lookup failed: boom."}))
        text = open_order.orders_digest_text()
        self.assertRegex(text, r"open orders could not be read at .* P[SD]T: The order lookup failed: boom\.")
        self.assertNotIn("postgres", text)

    def test_refresh_writes_a_failure_with_the_url_redacted(self):
        crash = self.dir / "crash.py"
        crash.write_text(f"import sys; sys.stderr.write('open-order-lookup: bad {DB_URL} here'); sys.exit(1)")
        os.environ["SCRUM_OPEN_ORDER_LOOKUP"] = f"{sys.executable} {crash}"
        (self.dir / "node_modules").mkdir()
        open_order._refresh_digest(self.cache)
        data = json.loads(self.cache.read_text())
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "The order lookup failed: bad [redacted] here.")
        self.assertNotIn("hunter2", self.cache.read_text())

    def test_old_cache_is_labeled_may_be_out_of_date(self):
        with unittest.mock.patch.object(open_order.threading, "Thread"):  # a left refresh would hold the lock
            self.write(age=16 * 60, orders=[self.necessity()])
            self.assertRegex(open_order.orders_digest_text().splitlines()[0], r"\(Pacific\), may be out of date")
            self.write(age=10 * 60, orders=[self.necessity()])
            self.assertNotIn("out of date", open_order.orders_digest_text())

    def test_missing_or_empty_cache_says_not_loaded_and_lists_nothing(self):
        with unittest.mock.patch.object(open_order.threading, "Thread"):  # a refresh would write over the empty cache
            self.assertIn("not loaded yet", open_order.orders_digest_text())
            self.cache.write_text("")
            text = open_order.orders_digest_text()
        self.assertIn("not loaded yet", text)
        self.assertNotIn("#", text)

    def test_missing_cache_starts_a_refresh_that_fills_it(self):
        (self.dir / "node_modules").mkdir()
        open_order.orders_digest_text()
        data = self.wait_cache(lambda d: "at" in d)
        self.assertFalse(data["ok"])  # the fake lookup exits 3

    def test_fresh_cache_starts_no_refresh(self):
        self.write(orders=[self.necessity()])
        with unittest.mock.patch.object(open_order.threading, "Thread") as thread:
            open_order.orders_digest_text()
            thread.assert_not_called()
            self.write(age=6 * 60)
            open_order.orders_digest_text()
            thread.assert_called_once()

    def order(self, oid, state, due):
        return {"id": oid, "stateId": state, "stateName": f"Step {state}", "nickname": f"Run {oid}", "firstName": "Ann",
                "lastName": "Lee", "company": None, "due": due, "totalQty": oid,
                "items": [{"style": "Gildan 5000", "color": "Black", "qty": oid}],
                "prints": [{"location": "front", "colorCount": 1, "inkType": "plastisol"}]}

    def test_digest_puts_orders_being_printed_first(self):
        """Job 3100: in queue (3) and ready (4) first, soonest due first, undated last, ties by number, with their
        Garments and Prints lines; then review, quoted and picked up (1, 2, 5), one line each."""
        self.write(orders=[self.order(25, 3, "Dec 28, 2026"), self.order(24, 5, "Dec 24, 2026"), self.order(23, 3, None),
                           self.order(22, 4, "Dec 28, 2026"), self.order(21, 3, "Jan 5, 2027"),
                           self.order(20, 1, "Dec 25, 2026"), self.order(19, 2, "Dec 20, 2026")])  # newest first
        lines = open_order.orders_digest_text().splitlines()
        self.assertEqual([ln.split(" ", 1)[0] for ln in lines if ln.startswith("#")],
                         ["#22", "#25", "#21", "#23", "#19", "#20", "#24"])
        self.assertEqual(lines[lines.index('#23 "Run 23" Ann Lee: Step 3, no due date, 23 pieces') + 3],
                         "Also open (in review, quoted or picked up):")
        first = lines.index('#22 "Run 22" Ann Lee: Step 4, due Dec 28, 2026, 22 pieces')
        self.assertEqual(lines[first + 1:first + 3], ["  Garments: 22 Gildan 5000 Black", "  Prints: front, 1 color, plastisol"])
        undated = lines.index('#23 "Run 23" Ann Lee: Step 3, no due date, 23 pieces')
        self.assertEqual(lines[undated + 1], "  Garments: 23 Gildan 5000 Black")
        review = lines.index('#20 "Run 20" Ann Lee: 20 pieces')
        self.assertFalse(lines[review + 1].startswith("  "), lines[review + 1])
        self.assertIn('#24 "Run 24" Ann Lee: 24 pieces', lines)
        self.assertEqual(sum(ln.startswith("  Garments: ") for ln in lines), 4)
        self.assertRegex(lines[0], r"^Open orders, read at .* \(Pacific\)")

    def test_digest_sort_survives_missing_and_bad_due(self):
        """Job 3100: an undated or unparsable due sorts after the dated ones, by number, and never raises."""
        self.write(orders=[self.order(34, 4, ""), self.order(31, 3, "soon-ish"), self.order(33, 3, "Dec 31, 2026"),
                           self.order(30, 3, None), self.order(32, 4, 20261231)])
        lines = open_order.orders_digest_text().splitlines()
        self.assertEqual([ln.split(" ", 1)[0] for ln in lines if ln.startswith("#")], ["#33", "#30", "#31", "#32", "#34"])
        self.assertIn('#31 "Run 31" Ann Lee: Step 3, due soon-ish, 31 pieces', lines)
        self.assertNotIn("Also open", "\n".join(lines))  # only in queue and ready orders: no empty label line
        self.write(orders=[])
        self.assertIn("No open orders.", open_order.orders_digest_text())
        self.cache.write_text(json.dumps({"at": time.time(), "ok": False, "error": "boom"}))
        self.assertIn("could not be read", open_order.orders_digest_text())

    def test_a_test_run_with_no_cache_path_reads_nothing(self):
        del os.environ["SCRUM_ORDERS_DIGEST_CACHE"]
        with unittest.mock.patch.object(open_order.threading, "Thread") as thread:
            self.assertIn("not loaded yet", open_order.orders_digest_text())
            thread.assert_not_called()


class OrdersByColumnTest(MacCase):
    """orders_by_column, the owa_orders action: live orders under the dashboard's column titles."""

    def setUp(self):
        super().setUp()
        self.cache = self.dir / "cache.json"
        patcher = unittest.mock.patch.dict(os.environ, {"SCRUM_ORDERS_DIGEST_CACHE": str(self.cache)})
        patcher.start()
        self.addCleanup(patcher.stop)
        # an earlier test's background refresh may still hold the lock, and orders_by_column would then read nothing
        self.assertTrue(open_order._refresh_lock.acquire(timeout=300))
        open_order._refresh_lock.release()

    def write(self, age=0, **data):
        self.cache.write_text(json.dumps({"at": time.time() - age, "ok": True, "orders": [], **data}))

    def cached(self, oid, state=3, due=None, qty=10):
        return {"id": oid, "stateId": state, "stateName": "In production", "nickname": None, "firstName": "Jane",
                "lastName": "Doe", "company": None, "due": due, "totalQty": qty, "items": [], "prints": []}

    def test_orders_by_column_groups_all_five_columns(self):
        self.rows([digest_row(10, state=0, nickname="Gone"), digest_row(11, state=1, qty=None),
                   digest_row(14, state=3, qty=30), digest_row(15, state=3, qty=1, due="2026-12-30T20:00:00Z"),
                   digest_row(16, state=3, qty=4, due="2026-12-28T20:00:00Z"), digest_row(17, state=4, qty=1),
                   digest_row(13, state=6, nickname="Done")])
        lines = open_order.orders_by_column().splitlines()
        self.assertRegex(lines[0], r"^Open orders by column, read at [A-Z][a-z]{2} \d+, \d{4} \d+:\d\d [AP]M P[SD]T "
                                   r"\(Pacific\)\. Archived and completed orders are not listed\.$")
        self.assertEqual([ln for ln in lines[1:] if not ln.startswith("  ")], [
            "Needs Review: 1 order, 0 pieces", "#11 Jane Doe: In production, no due date, ? pieces",
            "Awaiting Payment: no orders.",
            "Print Ready: 3 orders, 35 pieces", "#16 Jane Doe: In production, due Dec 28, 2026, 4 pieces",
            "#15 Jane Doe: In production, due Dec 30, 2026, 1 pieces",
            "#14 Jane Doe: In production, no due date, 30 pieces",
            "Pick Up Ready: 1 order, 1 piece", "#17 Jane Doe: In production, no due date, 1 pieces",
            "Payment Needed: no orders."])
        first = lines.index("#16 Jane Doe: In production, due Dec 28, 2026, 4 pieces")
        self.assertEqual(lines[first + 1:first + 3], [
            "  Garments: 42 Gildan 5000 Black; 8 Gildan 5000 Navy; 7 Bella 3001 White",
            "  Prints: front, 2 colors, plastisol; back, 1 color"])
        self.assertEqual(sum(ln.startswith("  Garments: ") for ln in lines), 5)

    def test_orders_by_column_filters_one_column(self):
        self.write(orders=[self.cached(21, state=3, qty=12), self.cached(22, state=2, qty=5)])
        for name in ("Print Ready", "print ready", "print-ready", "printready", " PRINT_READY. "):
            with self.subTest(name):
                self.assertEqual(open_order.orders_by_column(name).splitlines()[1:], [
                    "Print Ready: 1 order, 12 pieces", "#21 Jane Doe: In production, no due date, 12 pieces"])
        self.assertEqual(open_order.orders_by_column("payment needed").splitlines()[1:], ["Payment Needed: no orders."])
        for blank in ("", "   "):
            with self.subTest(blank=blank):
                self.assertEqual(open_order.orders_by_column(blank), open_order.orders_by_column())

    def test_orders_by_column_refuses_unknown_column(self):
        for bad in ("Printing", "print", "---", "Print Ready and Needs Review", 3, ["Print Ready"], False, 0):
            with self.subTest(bad=bad), self.assertRaises(open_order.OrderError) as caught:
                open_order.orders_by_column(bad)
            self.assertIn("Needs Review, Awaiting Payment, Print Ready, Pick Up Ready, Payment Needed",
                          str(caught.exception))
        self.assertEqual(self.lookups(), [])

    def test_orders_by_column_refreshes_an_old_cache_first(self):
        self.rows([digest_row(31, nickname="Fresh")])
        for age in (None, 6 * 60, 3600):
            with self.subTest(age=age):
                self.cache.unlink(missing_ok=True)
                if age:
                    self.write(age=age, orders=[self.cached(99)])
                before = len(self.lookups())
                text = open_order.orders_by_column()
                self.assertIn('#31 "Fresh" Jane Doe', text)
                self.assertNotIn("#99", text)
                self.assertNotIn("out of date", text)
                self.assertEqual(len(self.lookups()), before + 1)

    def test_orders_by_column_fresh_cache_runs_no_lookup(self):
        self.write(age=4 * 60, orders=[self.cached(99)])
        self.assertIn("#99 Jane Doe", open_order.orders_by_column())
        self.assertEqual(self.lookups(), [])

    def test_orders_by_column_failure_names_time_and_reason_redacted(self):
        crash = self.dir / "crash.py"
        crash.write_text(f"import sys; sys.stderr.write('open-order-lookup: bad {DB_URL} here'); sys.exit(1)")
        os.environ["SCRUM_OPEN_ORDER_LOOKUP"] = f"{sys.executable} {crash}"
        self.write(age=3600, orders=[self.cached(99)])
        text = open_order.orders_by_column()
        self.assertRegex(text, r"^Open orders could not be read at [A-Z][a-z]{2} \d+, \d{4} \d+:\d\d [AP]M P[SD]T "
                               r"\(Pacific\): The order lookup failed: bad \[redacted\] here\.$")
        self.assertNotIn("hunter2", text)
        self.assertEqual(open_order.orders_by_column("print ready"), text)

    def test_orders_by_column_failure_that_writes_no_cache_lists_no_order(self):
        os.environ["SCRUM_OPEN_ORDER_LOOKUP"] = str(self.dir / "no-such-command")
        self.write(age=10 * 60, orders=[self.cached(99)])
        text = open_order.orders_by_column()
        self.assertIn("could not be read", text)
        self.assertIn("no-such-command", text)
        self.assertNotIn("#99", text)

    def test_orders_by_column_failure_with_no_message_names_the_error(self):
        with unittest.mock.patch.object(open_order, "_lookup", side_effect=OSError()):
            self.assertIn("(Pacific): OSError", open_order.orders_by_column())

    def test_orders_by_column_broken_lookup_reply_redacts_the_url(self):
        with unittest.mock.patch.object(open_order, "_lookup", side_effect=OSError(f"bad {DB_URL} here")):
            text = open_order.orders_by_column()
        self.assertIn("(Pacific): bad [redacted] here", text)
        self.assertNotIn("hunter2", text)

    def test_orders_by_column_keeps_a_good_read_the_cache_cannot_hold(self):
        self.rows([digest_row(31, nickname="Fresh")])
        with unittest.mock.patch.object(open_order.os, "replace", side_effect=OSError("disk full")):
            self.assertIn('#31 "Fresh" Jane Doe', open_order.orders_by_column())

    def test_orders_by_column_while_another_refresh_runs(self):
        self.assertTrue(open_order._refresh_lock.acquire(blocking=False))
        try:
            self.assertIn("not loaded yet", open_order.orders_by_column())
            self.write(age=10 * 60, orders=[self.cached(99)])
            text = open_order.orders_by_column()
            self.assertIn("#99 Jane Doe", text)
            self.assertNotIn("out of date", text)
            self.write(age=16 * 60, orders=[self.cached(99)])
            text = open_order.orders_by_column()
            self.assertRegex(text.splitlines()[0], r"\(Pacific\), may be out of date\. Archived")
            self.assertIn("#99 Jane Doe", text)
        finally:
            open_order._refresh_lock.release()
        self.assertEqual(self.lookups(), [])

    def test_orders_by_column_no_open_orders(self):
        self.rows([digest_row(10, state=0), digest_row(13, state=6)])
        for column in (None, "Print Ready"):
            with self.subTest(column):
                lines = open_order.orders_by_column(column).splitlines()
                self.assertEqual(lines[1:], ["No open orders."])
                self.assertIn("read at ", lines[0])

    def test_orders_by_column_carries_no_price_payment_or_contact(self):
        self.rows([digest_row(12, nickname="Necessity")])
        text = open_order.orders_by_column()
        self.assertIn('#12 "Necessity" Jane Doe', text)
        for title in ("Awaiting Payment", "Payment Needed"):  # the dashboard's own column titles
            text = text.replace(title, "")
        for leak in LEAKS:
            self.assertNotRegex(text, "(?i)" + re.escape(leak))

    def test_orders_by_column_test_run_reads_nothing(self):
        del os.environ["SCRUM_ORDERS_DIGEST_CACHE"]
        self.assertIn("not loaded yet", open_order.orders_by_column())
        self.assertEqual(self.lookups(), [])


if __name__ == "__main__":
    unittest.main()
