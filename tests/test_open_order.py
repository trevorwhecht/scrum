"""open_order.py and open-order-lookup.mjs: open_order's input checks, the read-only order lookup and name matching,
and the open flow on a Mac. ssh, sh, ioreg, osascript, caffeinate and open-link are fakes in a temp folder
(SCRUM_OPEN_ORDER_BIN, plus a fake home for ~/.local/bin/open-link), and the lookup reads fixture rows
(SCRUM_OPEN_ORDER_ROWS); nothing reaches a real Mac, Chrome or database."""
import json, os, shutil, sys, tempfile, unittest, unittest.mock  # noqa: E401
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
LOOKUP = SKILL / "open-order-lookup.mjs"
sys.path.insert(0, str(SKILL))
import mcp_bridge  # noqa: E402
import open_order  # noqa: E402

NODE = shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), *mcp_bridge.UV_EXTRA_DIRS]))
DB_URL = "postgresql://owa:hunter2@db.example.com:5432/owa?sslmode=require"
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "shopmac"]
DASH = "https://onewitharts.com/admin/dashboard?view=orders&orderId="
DASH_WWW = "https://www.onewitharts.com/admin/dashboard?view=orders&orderId="
DASH_TITLE = "Admin Dashboard - One With Arts"

# One fake for every command the open flow runs on a Mac, picked by the name its wrapper passes first. It logs each
# call to calls.jsonl and acts on mac.json: the lock state ioreg reports ("absent", "false" or "true"), ssh's exit
# code, Chrome's tabs ([window id, tab index, URL]), the front tab (front_now, or the queued `front` replies first),
# where an opened URL lands (redirect) and its title (titles), and open-link failing.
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


def save():
    state_file.write_text(json.dumps(mac))


log()
if name in ("ssh", "sh"):
    if name == "ssh" and mac["ssh_exit"]:
        print("ssh: connect to host shopmac port 22: Operation timed out", file=sys.stderr)
        sys.exit(mac["ssh_exit"])
    if name == "ssh" and mac["ssh_hang"]:
        time.sleep(60)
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
        self.rows([order_row(560, company="Compa Coffee", due="2026-12-30T20:00:00.000Z")])

    def mac(self, **over):
        state = {"lock": "absent", "ssh_exit": 0, "ssh_hang": False, "open_link_exit": 0,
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


class InputCheckTest(MacCase):
    def test_blank_order_and_unknown_mac_refused(self):
        cases = [
            ({"order": "", "mac": "shop"}, "order is blank. Give an order number or a customer name."),
            ({"order": "   ", "mac": "shop"}, "order is blank. Give an order number or a customer name."),
            ({"mac": "shop"}, "order is blank. Give an order number or a customer name."),
            ({"order": 560, "mac": "shop"}, "order must be text: an order number or a customer name."),
            ({"order": "560"}, "mac is required: main or shop."),
            ({"order": "560", "mac": ""}, "mac is required: main or shop."),
            ({"order": "560", "mac": "kitchen"}, "mac must be main or shop, not 'kitchen'."),
            ({"order": "560", "mac": ["shop"]}, "mac must be main or shop, not ['shop']."),
        ]
        for args, text in cases:
            with self.subTest(args):
                r = mcp_bridge.call_tool("open_order", args)
                self.assertEqual((r["isError"], r["content"][0]["text"]), (True, text))
                self.assertEqual(self.refused(args.get("order"), args.get("mac")), text)
        self.assert_nothing_ran()
        self.assertEqual(self.mac_state()["opened"], [])


if __name__ == "__main__":
    unittest.main()
