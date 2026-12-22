"""ink_label.py and ink-label-render.mjs: print_ink_label's input checks, the read-only ink lookup, the app's label
gates, the PDF check, and that only the named CUPS queue prints. lp, lpstat and ssh are fakes in a temp folder
(SCRUM_INK_LABEL_BIN); nothing reaches a real printer or the shop Mac."""
import json, os, shutil, sys, tempfile, unittest, unittest.mock  # noqa: E401
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
RENDERER = SKILL / "ink-label-render.mjs"
sys.path.insert(0, str(SKILL))
import ink_label  # noqa: E402

DB_URL = "postgresql://owa:hunter2@db.example.com:5432/owa?sslmode=require"

# One fake for lp, lpstat and ssh, picked by the name it runs as. It logs each call to calls.jsonl and acts on
# shop.json: each queue's state, lp failing, how many `lpstat -o` polls a job stays queued, and ssh's exit code.
FAKE_TOOL = r'''
import json, os, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
name, args = Path(sys.argv[0]).name, sys.argv[1:]
shop = json.loads((HERE / "shop.json").read_text())
jobs_file = HERE / "jobs.json"
jobs = json.loads(jobs_file.read_text()) if jobs_file.exists() else {}
call = {"cmd": name, "args": args, "remote": bool(os.environ.get("FAKE_REMOTE"))}


def log(**extra):
    with open(HERE / "calls.jsonl", "a") as f:
        f.write(json.dumps({**call, **extra}) + "\n")


def done(job):
    return shop["done_after"] is not None and job["polls"] >= shop["done_after"]


if name == "ssh":
    data = sys.stdin.buffer.read()
    log(stdin_bytes=len(data))
    if shop["ssh_exit"]:
        print("ssh: connect to host shopmac port 22: Operation timed out", file=sys.stderr)
        sys.exit(shop["ssh_exit"])
    env = {**os.environ, "PATH": f"{HERE}:{os.environ['PATH']}", "FAKE_REMOTE": "1"}
    sys.exit(subprocess.run(["/bin/sh", "-c", args[-1]], input=data, env=env).returncode)
if name == "lp":
    path = args[-1]
    log(file=path, file_bytes=os.path.getsize(path), is_pdf=Path(path).read_bytes()[:4] == b"%PDF")
    if shop["lp_fail"]:
        print(shop["lp_fail"], file=sys.stderr)
        sys.exit(1)
    queue = args[args.index("-d") + 1]
    job = f"{queue}-{41 + len(jobs)}"
    jobs[job] = {"queue": queue, "polls": 0}
    jobs_file.write_text(json.dumps(jobs))
    print(f"request id is {job} (1 file(s))")
    sys.exit(0)
log()
queue = args[-1]
if args[0] == "-p":
    state = shop["queues"].get(queue, "missing")
    if state == "missing":
        print(f'lpstat: Invalid destination name in list "{queue}".', file=sys.stderr)
        sys.exit(1)
    if state == "disabled":
        print(f"printer {queue} disabled since Mon Dec 21 09:00:00 2026 -\n\tPaused")
    else:
        print(f"printer {queue} is {state}.  enabled since Mon Dec 21 09:00:00 2026")
elif "completed" in args:
    for job, j in jobs.items():
        if j["queue"] == queue and done(j):
            print(f"{job}                trevor         120425   Mon Dec 21 09:00:01 2026")
else:
    for job, j in jobs.items():
        if j["queue"] == queue and not done(j) and not shop["vanish"]:
            print(f"{job}                trevor         120425   Mon Dec 21 09:00:01 2026")
        j["polls"] += 1
    jobs_file.write_text(json.dumps(jobs))
'''

# Stands in for `node ink-label-render.mjs`: logs its argv, then answers from reply.json. An ok reply writes
# good.pdf to --out; "crash" prints its text to stderr and exits 1; "hang" starts a child in its own group and waits.
FAKE_RENDER = r'''
import json, os, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
with open(HERE / "render-calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\n")
reply = json.loads((HERE / "reply.json").read_text())
if "crash" in reply:
    print(reply["crash"], file=sys.stderr)
    sys.exit(1)
if "hang" in reply:
    child = subprocess.Popen(["/bin/sleep", "120"])
    (HERE / "pids.json").write_text(json.dumps([os.getpid(), child.pid]))
    time.sleep(120)
if reply.get("ok"):
    out = args[args.index("--out") + 1]
    Path(out).write_bytes((HERE / "good.pdf").read_bytes())
    reply["pdf"] = out
print(json.dumps(reply))
'''

OK_REPLY = {"ok": True, "ink": {"id": 139, "name": "6218 C Grey"}, "tub": {"id": 121, "sizeGrams": 800}, "grams": 800,
            "orderName": "Compa Coffee", "aborted": 0}


def make_pdf(media="0 0 288. 432.", frame="ring", cm="288. 0 0 252. 0. 180. cm", text=True, fonts=True):
    """A one-page PDF like the app's label: a 72x63 grey image drawn by `cm` (a 2 px dark ring when frame is "ring",
    all white when "blank", none when None), a filled 100x20 pt box inside the text area when `text`, and font
    resources naming WishfulWaves and SuperFunky when `fonts`."""
    w, h = 72, 63
    pix = bytearray(b"\xff" * (w * h))
    if frame == "ring":
        for y in range(h):
            for x in range(w):
                if x < 2 or x >= w - 2 or y < 2 or y >= h - 2:
                    pix[y * w + x] = 0
    content = "q\n" + (f"{cm}\n/Im1 Do\n" if frame else "") + "Q\n" + ("0 g\n40 250 100 20 re\nf\n" if text else "")
    content = content.encode()
    font_res = b"/Font << /F1 6 0 R /F2 7 0 R >>" if fonts else b""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [" + media.encode() + b"] /Resources << " + font_res
        + b" /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /XObject /Subtype /Image /Width 72 /Height 63 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length "
        + str(len(pix)).encode() + b" >>\nstream\n" + bytes(pix) + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /WishfulWaves >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /SuperFunky >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def ink_row(id, name, pantone=None, active=True, ingredients=2, series=None, code=None, ink_type="waterbased"):
    rows = [{"name": "Royal Blue", "percent": 80, "sortOrder": 0}, {"name": "Clear Base", "percent": 20, "sortOrder": 1}]
    return {"id": id, "name": name, "pantoneCode": pantone, "inkType": ink_type, "isActive": active, "brand": "Matsui",
            "librarySeries": series, "libraryCode": code, "ingredients": rows[:ingredients]}


def tub_row(id, ink_id, grams=800, note="Fixture Order"):
    return {"id": id, "inkColorId": ink_id, "sizeGrams": grams, "note": note}


class ShopCase(unittest.TestCase):
    """A temp folder with fake lp/lpstat/ssh, a fake OWA checkout and the fake renderer, wired in through env."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ink-label-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        tool = self.bin / "fake_tool.py"
        tool.write_text(f"#!{sys.executable}\n" + FAKE_TOOL)
        for name in ("lp", "lpstat", "ssh"):
            (self.bin / name).write_text(f"#!/bin/sh\nexec {sys.executable} {self.bin / name}.py \"$@\"\n")
            (self.bin / f"{name}.py").symlink_to(tool)
            (self.bin / name).chmod(0o755)
        self.shop()
        self.owa = self.dir / "owa"
        (self.owa / "node_modules").mkdir(parents=True)
        self.fake = self.dir / "render"
        self.fake.mkdir()
        (self.fake / "render.py").write_text(FAKE_RENDER)
        (self.fake / "good.pdf").write_bytes(make_pdf())
        self.reply(OK_REPLY)
        env = {"SCRUM_INK_LABEL_BIN": str(self.bin), "SCRUM_OWA_DIR": str(self.owa),
               "SCRUM_INK_LABEL_RENDER": f"{sys.executable} {self.fake / 'render.py'}",
               "SCRUM_INK_LABEL_CACHE": str(self.dir / "cache"), "SCRUM_INK_LABEL_WAIT": "10"}
        patcher = unittest.mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("SCRUM_INK_LABEL_ROWS", None)

    def shop(self, **over):
        state = {"queues": {"POLONO_PL60": "idle", "Knaon_Printer_1": "idle", "FILM_AUTO": "idle"}, "lp_fail": "",
                 "done_after": 1, "vanish": False, "ssh_exit": 0, **over}
        (self.bin / "shop.json").write_text(json.dumps(state))

    def reply(self, reply):
        (self.fake / "reply.json").write_text(json.dumps(reply))

    def calls(self, cmd=None):
        f = self.bin / "calls.jsonl"
        rows = [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []
        return [r for r in rows if cmd is None or r["cmd"] == cmd]

    def renders(self):
        f = self.fake / "render-calls.jsonl"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def assert_nothing_ran(self):
        self.assertEqual(self.renders(), [])
        self.assertEqual(self.calls(), [])

    def refused(self, **kw):
        with self.assertRaises(ink_label.LabelError) as ctx:
            ink_label.print_ink_label(**kw)
        return str(ctx.exception)


class InputCheckTest(ShopCase):
    def test_copies_outside_1_to_5_refused(self):
        for copies in (0, 6, -1, 2.5, True, "2", None):
            msg = self.refused(tub=121, copies=copies)
            self.assertIn("copies must be a whole number from 1 to 5", msg, copies)
        self.assert_nothing_ran()

    def test_needs_exactly_one_of_ink_or_tub(self):
        for kw in ({}, {"ink": "grey", "tub": 121}, {"ink": None, "tub": None}):
            self.assertIn("exactly one of ink or tub", self.refused(**kw), kw)
        self.assertIn("ink is blank", self.refused(ink="   "))
        for tub in ("121", True, 0, -4, 1.5):
            self.assertIn("tub must be a tub id", self.refused(tub=tub), tub)
        self.assertIn("order_name must be text", self.refused(tub=121, order_name=5))
        self.assert_nothing_ran()

    def test_unknown_printer_refused(self):
        for printer in ("attic", "Upstairs", "POLONO_PL60", "Knaon_Printer_1", "FILM_AUTO", "", None):
            msg = self.refused(tub=121, printer=printer)
            self.assertIn("printer must be upstairs or downstairs", msg, printer)
        self.assert_nothing_ran()


if __name__ == "__main__":
    unittest.main()
