"""ink_label.py and ink-label-render.mjs: print_ink_label's input checks, the read-only ink lookup, the app's label
gates, the PDF check, and that only the named CUPS queue prints. lp, lpstat and ssh are fakes in a temp folder
(SCRUM_INK_LABEL_BIN); nothing reaches a real printer or the shop Mac."""
import json, os, re, shutil, struct, subprocess, sys, tempfile, time, unittest, unittest.mock  # noqa: E401
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
RENDERER = SKILL / "ink-label-render.mjs"
sys.path.insert(0, str(SKILL))
import ink_label  # noqa: E402

DB_URL = "postgresql://owa:hunter2@db.example.com:5432/owa?sslmode=require"
# The CLI in a child process, with the timeouts raised as ShopCase raises them: a slow process start is not a hang.
CLI_WRAPPER = (f"import sys; sys.path.insert(0, {str(SKILL)!r}); import ink_label; "
               "ink_label.COMMAND_TIMEOUT = ink_label.RENDER_TIMEOUT = 300; sys.exit(ink_label.main(sys.argv[1:]))")

# One fake for lp, lpstat and ssh, picked by the name it runs as. It logs each call to calls.jsonl and acts on
# shop.json: each queue's state, lp failing or giving no request id, how many `lpstat -o` polls a job stays queued
# ("race": a job leaves `lpstat -o` on the poll before it shows as completed), a job list failing, a tool that
# never answers, and ssh's exit code.
FAKE_TOOL = r'''
import json, os, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
name, args = Path(sys.argv[0]).stem, sys.argv[1:]
shop = json.loads((HERE / "shop.json").read_text())
jobs_file = HERE / "jobs.json"
jobs = json.loads(jobs_file.read_text()) if jobs_file.exists() else {}
call = {"cmd": name, "args": args, "remote": bool(os.environ.get("FAKE_REMOTE"))}


def log(**extra):
    with open(HERE / "calls.jsonl", "a") as f:
        f.write(json.dumps({**call, **extra}) + "\n")


def done(job):
    return shop["done_after"] is not None and job["polls"] >= shop["done_after"]


if name == shop["hang"]:
    log()
    time.sleep(60)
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
    if shop["lp_no_id"]:
        sys.exit(0)
    queue = args[args.index("-d") + 1]
    job = f"{queue}-{41 + len(jobs)}"
    jobs[job] = {"queue": queue, "polls": 0}
    jobs_file.write_text(json.dumps(jobs))
    print(f"request id is {job} (1 file(s))")
    sys.exit(0)
log()
queue = args[-1]
if args[0] != "-p" and shop["lpstat_fail"]:
    print(shop["lpstat_fail"], file=sys.stderr)
    sys.exit(1)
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
            if "-l" in args:  # the long list: indented lines under the job's header line
                print("\tStatus: Job completed successfully.")
                print("\tAlerts: " + shop.get("alerts", {}).get(job, "processing-to-stop-point"))
                print(f"\tqueued for {queue}")
else:
    for job, j in jobs.items():
        last_poll = shop["race"] and j["polls"] + 1 == shop["done_after"]
        if j["queue"] == queue and not done(j) and not shop["vanish"] and not last_poll:
            print(f"{job}                trevor         120425   Mon Dec 21 09:00:01 2026")
        j["polls"] += 1
    jobs_file.write_text(json.dumps(jobs))
'''

# Stands in for `node ink-label-render.mjs`: logs its argv, then answers from reply.json. An ok reply writes
# good.pdf to --out; "crash" prints its text to stderr and exits 1; "hang" starts a child in its process group, as
# the renderer starts Chromium, and waits ("ignore_term" makes both ignore SIGTERM).
FAKE_RENDER = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
with open(HERE / "render-calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\n")
reply = json.loads((HERE / "reply.json").read_text())
if "say" in reply:  # a renderer whose stdout is not its JSON answer
    print(reply["say"], end="")
    sys.exit(0)
if "crash" in reply:
    print(reply["crash"], file=sys.stderr)
    sys.exit(1)
if "hang" in reply:
    if reply.get("ignore_term"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = subprocess.Popen(["/bin/sleep", "600"])
    (HERE / "pids.tmp").write_text(json.dumps([os.getpid(), child.pid]))
    os.replace(HERE / "pids.tmp", HERE / "pids.json")  # whole or absent, however early the group is stopped
    time.sleep(600)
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
    font_names = (b"WishfulWaves", b"SuperFunky") if fonts else (b"Helvetica", b"Helvetica-Bold")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [" + media.encode() + b"] /Resources << /Font << /F1 6 0 R /F2 7 0 R >>"
        + b" /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /XObject /Subtype /Image /Width 72 /Height 63 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length "
        + str(len(pix)).encode() + b" >>\nstream\n" + bytes(pix) + b"\nendstream",
        *(b"<< /Type /Font /Subtype /Type1 /BaseFont /" + name + b" >>" for name in font_names),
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


def ink_row(id, name, pantone=None, active=True, ingredients=2, series=None, code=None, ink_type="waterbased",
            group=None, brand="Matsui", recipe=None):
    """recipe is [(name, percent), ...] in place of the first `ingredients` default rows."""
    rows = [{"name": n, "percent": p, "sortOrder": i} for i, (n, p) in
            enumerate(recipe or [("Royal Blue", 80), ("Clear Base", 20)][:ingredients])]
    return {"id": id, "name": name, "pantoneCode": pantone, "inkType": ink_type, "isActive": active, "brand": brand,
            "group": group, "librarySeries": series, "libraryCode": code, "ingredients": rows}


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
               "SCRUM_INK_LABEL_CACHE": str(self.dir / "cache"), "SCRUM_INK_LABEL_WAIT": "300"}
        patcher = unittest.mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("SCRUM_INK_LABEL_ROWS", None)
        # A fake that starts slowly on a loaded machine must not read as hung; a test of a timeout sets its own.
        timeouts = unittest.mock.patch.multiple(ink_label, COMMAND_TIMEOUT=300, RENDER_TIMEOUT=300)
        timeouts.start()
        self.addCleanup(timeouts.stop)

    def shop(self, **over):
        state = {"queues": {"POLONO_PL60": "idle", "Knaon_Printer_1": "idle", "FILM_AUTO": "idle"}, "lp_fail": "",
                 "lp_no_id": False, "done_after": 1, "vanish": False, "race": False, "lpstat_fail": "", "hang": "",
                 "ssh_exit": 0, "alerts": {}, **over}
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
        self.assertIn("ink must be text", self.refused(ink=139))
        for tub in ("121", True, 0, -4, 1.5):
            self.assertIn("tub must be a tub id", self.refused(tub=tub), tub)
        self.assertIn("order_name must be text", self.refused(tub=121, order_name=5))
        self.assert_nothing_ran()

    def test_unknown_printer_refused(self):
        for printer in ("attic", "Upstairs", "POLONO_PL60", "Knaon_Printer_1", "FILM_AUTO", "", None):
            msg = self.refused(tub=121, printer=printer)
            self.assertIn("printer must be upstairs or downstairs", msg, printer)
        self.assert_nothing_ran()


SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "shopmac"]


@unittest.skipUnless(Path("/usr/bin/sips").exists(), "check_pdf renders with macOS sips")
class QueueTest(ShopCase):
    """Only the named queue gets the label; the fake renderer hands over a PDF that passes check_pdf."""

    def assert_no_print(self):
        self.assertEqual(self.calls("lp"), [])

    def test_upstairs_prints_to_polono_only(self):
        result = ink_label.print_ink_label(tub=121, copies=2)
        self.assertEqual((result["result"], result["queue"], result["job"]), ("printed", "POLONO_PL60", "POLONO_PL60-41"))
        [lp] = self.calls("lp")
        self.assertEqual(lp["args"][:-1], ["-d", "POLONO_PL60", "-n", "2", "-o", "media=Custom.4x6in"])
        self.assertEqual((lp["remote"], lp["is_pdf"], lp["file_bytes"]), (False, True, len(make_pdf())))
        self.assertFalse(Path(lp["file"]).exists())  # the per-call temp folder is gone
        lpstat = self.calls("lpstat")
        self.assertEqual(lpstat[0]["args"], ["-p", "POLONO_PL60"])
        self.assertTrue(all(c["args"][-1] == "POLONO_PL60" and not c["remote"] for c in lpstat), lpstat)
        self.assertEqual(self.calls("ssh"), [])
        self.assertNotIn("FILM_AUTO", json.dumps(self.calls()))
        self.assertNotIn("Knaon_Printer_1", json.dumps(self.calls()))

    def test_downstairs_prints_over_ssh_to_knaon_only(self):
        result = ink_label.print_ink_label(tub=121, copies=3, printer="downstairs")
        self.assertEqual((result["result"], result["queue"], result["job"]),
                         ("printed", "Knaon_Printer_1", "Knaon_Printer_1-41"))
        ssh = self.calls("ssh")
        self.assertTrue(ssh)
        self.assertTrue(all(c["args"][:5] == SSH_OPTIONS and len(c["args"]) == 6 for c in ssh), ssh)
        self.assertEqual(ssh[0]["args"][5], "lpstat -p Knaon_Printer_1")
        [sent] = [c for c in ssh if c["stdin_bytes"]]
        self.assertEqual(sent["stdin_bytes"], len(make_pdf()))
        self.assertIn("lp -d Knaon_Printer_1 -n 3 -o media=w288h432", sent["args"][5])
        [lp] = self.calls("lp")
        self.assertEqual(lp["args"][:-1], ["-d", "Knaon_Printer_1", "-n", "3", "-o", "media=w288h432"])
        self.assertEqual((lp["remote"], lp["is_pdf"], lp["file_bytes"]), (True, True, len(make_pdf())))
        self.assertTrue(lp["file"].startswith("/tmp/ink-label."), lp["file"])
        self.assertFalse(Path(lp["file"]).exists())  # the remote script removed its mktemp file
        self.assertTrue(all(c["remote"] for c in self.calls() if c["cmd"] != "ssh"), self.calls())
        self.assertTrue(all(c["args"][-1] == "Knaon_Printer_1" for c in self.calls("lpstat")))
        self.assertNotIn("FILM_AUTO", json.dumps(self.calls()))
        self.assertNotIn("POLONO_PL60", json.dumps(self.calls()))

    def test_printer_offline_or_disabled_prints_nothing(self):
        queues = {"POLONO_PL60": "idle", "Knaon_Printer_1": "idle", "FILM_AUTO": "idle"}
        cases = [
            ("upstairs", {"POLONO_PL60": "missing"},
             'POLONO_PL60 is not set up on this Mac (lpstat: Invalid destination name in list "POLONO_PL60".). '
             "Nothing printed."),
            ("upstairs", {"POLONO_PL60": "disabled"},
             "POLONO_PL60 is disabled (printer POLONO_PL60 disabled since Mon Dec 21 09:00:00 2026 - Paused). "
             "Nothing printed."),
            ("downstairs", {"Knaon_Printer_1": "disabled"},
             "Knaon_Printer_1 is disabled (printer Knaon_Printer_1 disabled since Mon Dec 21 09:00:00 2026 - Paused). "
             "Nothing printed."),
        ]
        for printer, state, message in cases:
            with self.subTest(printer=printer, state=state):
                (self.bin / "calls.jsonl").unlink(missing_ok=True)
                self.shop(queues={**queues, **state})
                self.assertEqual(self.refused(tub=121, printer=printer), message)
                self.assert_no_print()
                self.assertEqual([c["args"] for c in self.calls("lpstat")], [["-p", ink_label.QUEUES[printer]]])

    def test_printed_only_after_queue_completes(self):
        self.shop(done_after=3)
        result = ink_label.print_ink_label(tub=121, copies=2)
        self.assertEqual({k: result[k] for k in ("ink", "ink_id", "tub_id", "grams", "order_name", "copies", "printer",
                                                 "queue", "result", "job", "choices")},
                         {"ink": "6218 C Grey", "ink_id": 139, "tub_id": 121, "grams": 800, "order_name": "Compa Coffee",
                          "copies": 2, "printer": "upstairs", "queue": "POLONO_PL60", "result": "printed",
                          "job": "POLONO_PL60-41", "choices": []})
        polls = [c["args"] for c in self.calls("lpstat")]
        self.assertEqual(polls.count(["-o", "POLONO_PL60"]), 3)
        self.assertEqual(polls[-1], ["-l", "-W", "completed", "-o", "POLONO_PL60"])
        self.assertGreaterEqual(result["seconds"], 1.5)  # three 0.5 s waits while the job sat in the queue
        self.assertEqual(ink_label.answer_text(result),
                         "Printed 2 copies of the 6218 C Grey label (800 g, order Compa Coffee) on upstairs "
                         "(POLONO_PL60), CUPS job POLONO_PL60-41.")

        os.environ["SCRUM_INK_LABEL_WAIT"] = "1"
        self.shop(done_after=None)
        result = ink_label.print_ink_label(tub=121)
        self.assertEqual((result["result"], result["job"]), ("waiting", "POLONO_PL60-42"))
        text = ink_label.answer_text(result)
        self.assertEqual(text, "Sent 1 copy of the 6218 C Grey label (800 g, order Compa Coffee) to upstairs (POLONO_PL60) "
                               "as CUPS job POLONO_PL60-42, but it is not printed yet: the job is still in the queue "
                               "after 1 s; lpstat -p says: printer POLONO_PL60 is idle.  enabled since Mon Dec 21 "
                               "09:00:00 2026")
        self.assertNotIn("Printed", text)

        self.shop(lp_fail="lp: Error - The printer or class does not exist.")
        self.assertEqual(self.refused(tub=121),
                         "lp on POLONO_PL60 failed (lp: Error - The printer or class does not exist.). Nothing printed.")
        self.shop(done_after=None, vanish=True)
        self.assertEqual(self.refused(tub=121),
                         "POLONO_PL60-43 is in neither lpstat -l -W completed -o POLONO_PL60 nor lpstat -o POLONO_PL60, "
                         "so it is not known if it printed.")

    def test_canceled_job_reported_failed(self):
        for kw in ({}, {"done_after": 3}, {"race": True}):
            for printer, queue in (("upstairs", "POLONO_PL60"), ("downstairs", "Knaon_Printer_1")):
                with self.subTest(printer=printer, **kw):
                    (self.bin / "jobs.json").unlink(missing_ok=True)
                    self.shop(alerts={f"{queue}-41": "job-canceled-by-user"}, **kw)
                    self.assertEqual(self.refused(tub=121, printer=printer),
                                     f"{queue}-41 on {queue} was canceled, so nothing printed.")
                    self.assertEqual(self.calls("lpstat")[-1]["args"], ["-l", "-W", "completed", "-o", queue])
        # another job's canceled block in the same list does not fail this one
        (self.bin / "jobs.json").write_text(json.dumps({"POLONO_PL60-40": {"queue": "POLONO_PL60", "polls": 9}}))
        self.shop(alerts={"POLONO_PL60-40": "job-canceled-by-user"})
        result = ink_label.print_ink_label(tub=121)
        self.assertEqual((result["result"], result["job"]), ("printed", "POLONO_PL60-42"))
        self.assertTrue(all(c["cmd"] != "cancel" for c in self.calls()))

    def test_aborted_job_reported_failed(self):
        self.shop(alerts={"POLONO_PL60-41": "job-aborted-by-system"})
        msg = self.refused(tub=121)
        self.assertEqual(msg, "POLONO_PL60-41 on POLONO_PL60 was aborted, so nothing printed.")
        self.assertNotIn("Printed", msg)

    def test_ssh_never_waits_on_the_callers_stdin(self):
        # The caller's stdin is a pipe that never closes; only the label PDF may reach ssh's stdin.
        read, write = os.pipe()
        saved = os.dup(0)
        os.dup2(read, 0)
        try:
            result = ink_label.print_ink_label(tub=121, printer="downstairs")
        finally:
            os.dup2(saved, 0)
            for fd in (saved, read, write):
                os.close(fd)
        self.assertEqual((result["result"], result["job"]), ("printed", "Knaon_Printer_1-41"))
        # lpstat -p, lp, lpstat -W completed -o, lpstat -o, lpstat -W completed -o
        self.assertEqual([c["stdin_bytes"] for c in self.calls("ssh")], [0, len(make_pdf()), 0, 0, 0])

    def test_odd_queue_answers_are_told_as_they_are(self):
        self.shop(race=True)  # gone from lpstat -o one poll before lpstat -W completed lists it
        result = ink_label.print_ink_label(tub=121)
        self.assertEqual((result["result"], result["job"]), ("printed", "POLONO_PL60-41"))
        self.shop(lp_no_id=True)
        self.assertEqual(self.refused(tub=121),
                         "lp on POLONO_PL60 gave no request id (), so it is not known if it printed.")
        self.shop(lpstat_fail="lpstat: Bad file descriptor")
        self.assertEqual(self.refused(tub=121, printer="downstairs"),
                         "lpstat -l -W completed -o Knaon_Printer_1 failed (lpstat: Bad file descriptor). "
                         "Knaon_Printer_1-42 was sent to Knaon_Printer_1, so it may still print.")
        with unittest.mock.patch.object(ink_label, "COMMAND_TIMEOUT", 1):
            for tool, printer in (("lpstat", "upstairs"), ("ssh", "downstairs")):
                with self.subTest(tool):
                    self.shop(hang=tool)
                    self.assertEqual(self.refused(tub=121, printer=printer),
                                     f"{tool} gave no answer in 1 s. Nothing printed.")
        self.assertEqual([c["remote"] for c in self.calls("lp")], [False, False, True])  # no lp once a tool hangs

    def test_downstairs_unreachable_or_missing_queue_says_so(self):
        self.shop(ssh_exit=255)
        self.assertEqual(self.refused(tub=121, printer="downstairs"),
                         "the shop Mac is not reachable (ssh: connect to host shopmac port 22: Operation timed out). "
                         "Nothing printed.")
        self.assertEqual(len(self.calls("ssh")), 1)
        self.assert_no_print()
        (self.bin / "calls.jsonl").unlink()
        self.shop(queues={"POLONO_PL60": "idle", "FILM_AUTO": "idle"})
        self.assertEqual(self.refused(tub=121, printer="downstairs"),
                         "the downstairs printer is not set up: the shop Mac has no Knaon_Printer_1 queue "
                         '(lpstat: Invalid destination name in list "Knaon_Printer_1".). Nothing printed.')
        self.assert_no_print()


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class FailureTest(ShopCase):
    """Each failure is a tool error that names it, with any database URL redacted, and nothing printed."""

    def test_renderer_failure_redacts_database_url(self):
        accel = "prisma+postgres://accelerate.prisma-data.net/?api_key=eyJhbGciOi"
        self.reply({"crash": f"PrismaClientInitializationError: cannot reach {DB_URL} or {accel} now"})
        msg = self.refused(tub=121)
        self.assertEqual(msg, "The label renderer failed: PrismaClientInitializationError: cannot reach [redacted] or "
                              "[redacted] now. Nothing printed.")
        self.reply({"ok": False, "error": "Tub 121 lookup failed at postgres://owa:hunter2@db.example.com/owa"})
        self.assertEqual(self.refused(tub=121), "Tub 121 lookup failed at [redacted]")
        for said in ({"say": "Debugger attached."}, {"say": ""}, {"ok": False}):
            with self.subTest(said):
                self.reply(said)
                self.assertEqual(self.refused(tub=121), "The label renderer gave no answer. Nothing printed.")
        self.assertEqual(self.calls(), [])

    def test_node_or_onewitharts_missing_is_named(self):
        os.environ.pop("SCRUM_INK_LABEL_RENDER")
        nowhere = self.dir / "no-node"
        nowhere.mkdir()
        with unittest.mock.patch.dict(os.environ, {"PATH": str(nowhere)}), \
                unittest.mock.patch.object(ink_label, "UV_EXTRA_DIRS", [str(nowhere / "uv")]):
            self.assertEqual(self.refused(tub=121),
                             f"node was not found on PATH or in {nowhere / 'uv'}. Nothing printed.")
        shutil.rmtree(self.owa / "node_modules")
        self.assertEqual(self.refused(tub=121),
                         f"{self.owa / 'node_modules'} is missing; run npm install in {self.owa}. Nothing printed.")
        os.environ["SCRUM_OWA_DIR"] = str(self.dir / "no-owa")
        self.assertEqual(self.refused(tub=121), f"The onewitharts checkout {self.dir / 'no-owa'} is missing, so there "
                                                "is no label code to run. Nothing printed.")
        self.assert_nothing_ran()

    def test_renderer_still_running_is_stopped_with_its_children(self):
        for ignore_term in (False, True):
            with self.subTest(ignore_term=ignore_term):
                self.reply({"hang": True, "ignore_term": ignore_term})
                pids_file = self.fake / "pids.json"
                pids_file.unlink(missing_ok=True)
                # The timeout doubles until a loaded machine got the fake as far as its child and pids.json.
                timeout, start = 4, time.monotonic()
                while True:
                    with unittest.mock.patch.object(ink_label, "RENDER_TIMEOUT", timeout):
                        self.assertEqual(self.refused(tub=121), f"The label renderer was still running after {timeout} s, "
                                                                "so it and its Chromium were stopped. Nothing printed.")
                    if pids_file.exists() or time.monotonic() - start >= 300:
                        break
                    timeout *= 2
                pids = json.loads(pids_file.read_text())
                deadline = time.monotonic() + 300  # under the fakes' 600 s sleeps, so neither exits on its own
                while not all(map(gone, pids)) and time.monotonic() < deadline:
                    time.sleep(0.2)
                self.assertEqual([gone(p) for p in pids], [True, True])
        self.assertEqual(self.calls(), [])

    @unittest.skipUnless(Path("/usr/bin/sips").exists(), "check_pdf renders with macOS sips")
    def test_dry_run_prints_nothing(self):
        out = self.dir / "saved" / "label.pdf"
        out.parent.mkdir()
        result = ink_label.print_ink_label(tub=121, copies=2, printer="downstairs", dry_run=True, out=str(out))
        self.assertEqual((result["result"], result["job"], result["pdf"]), ("dry run", None, str(out)))
        self.assertEqual(out.read_bytes(), make_pdf())
        self.assertEqual(ink_label.answer_text(result),
                         "Dry run: made the 6218 C Grey label (800 g, order Compa Coffee) for 2 copies on downstairs "
                         f"(Knaon_Printer_1) and saved it to {out}. Nothing printed.")
        kept = ink_label.print_ink_label(tub=121, dry_run=True)["pdf"]
        self.addCleanup(os.unlink, kept)
        self.assertEqual(Path(kept).read_bytes(), make_pdf())
        (self.fake / "good.pdf").write_bytes(make_pdf(text=False))
        self.assertIn("failed its text box check", self.refused(tub=121, dry_run=True, out=str(out)))
        (self.fake / "good.pdf").write_bytes(make_pdf())
        nowhere = self.dir / "no-such-folder" / "label.pdf"
        self.assertEqual(self.refused(tub=121, dry_run=True, out=str(nowhere)),
                         f"The label could not be saved to {nowhere} (No such file or directory). Nothing printed.")
        self.assertEqual(self.calls(), [])
        self.assertEqual(len(self.renders()), 4)

    @unittest.skipUnless(Path("/usr/bin/sips").exists(), "check_pdf renders with macOS sips")
    def test_cli_prints_the_result_and_exits_1_on_error_or_when_slow(self):
        out = self.dir / "label.pdf"
        cli = [sys.executable, "-c", CLI_WRAPPER]
        r = subprocess.run([*cli, "--dry-run", "--tub", "121", "--out", str(out)], capture_output=True, text=True,
                           timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        answer = json.loads(r.stdout)
        self.assertEqual({k: answer[k] for k in ("result", "ink", "grams", "order_name", "pdf")},
                         {"result": "dry run", "ink": "6218 C Grey", "grams": 800, "order_name": "Compa Coffee",
                          "pdf": str(out)})
        r = subprocess.run([*cli, "--dry-run", "--tub", "121", "--max-seconds", "0"], capture_output=True, text=True,
                           timeout=300)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["result"], "dry run")
        self.assertIn("slower than --max-seconds 0", r.stderr)
        os.unlink(json.loads(r.stdout)["pdf"])
        r = subprocess.run([*cli, "--tub", "121", "--copies", "9"], capture_output=True, text=True, timeout=300)
        self.assertEqual((r.returncode, json.loads(r.stdout)), (1, {"error": "copies must be a whole number from 1 to 5."}))
        self.assertEqual(self.calls(), [])

    @unittest.skipUnless(Path("/usr/bin/sips").exists(), "check_pdf renders with macOS sips")
    def test_cli_exits_1_for_a_canceled_job(self):
        self.shop(alerts={"POLONO_PL60-41": "job-canceled-by-user"})
        r = subprocess.run([sys.executable, "-c", CLI_WRAPPER, "--tub", "121"], capture_output=True, text=True,
                           timeout=300)
        self.assertEqual((r.returncode, json.loads(r.stdout)),
                         (1, {"error": "POLONO_PL60-41 on POLONO_PL60 was canceled, so nothing printed."}))


@unittest.skipUnless(Path("/usr/bin/sips").exists(), "check_pdf renders with macOS sips")
class PdfCheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ink-label-pdf-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def check(self, data):
        path = self.dir / "label.pdf"
        path.write_bytes(data)
        return ink_label.check_pdf(path)

    def test_bad_pdf_refused(self):
        # The ring is the 288x252 frame less its 272x236 inside (8,384 px); the box is 100x20 pt (2,000 px).
        self.assertIsNone(self.check(make_pdf()))
        # counts are in 1x pixels whatever size sips renders at (600x900 on macOS 12), so a few percent of drift is allowed.
        label, box = ink_label._dark_in_render(self.dir / "label.pdf")
        self.assertTrue(abs(label - 10384) <= 0.03 * 10384 and abs(box - 2000) <= 0.03 * 2000, (label, box))
        self.assertIsNone(self.check(make_pdf(media="0 0 288 432", cm="288 0 0 252 0 180 cm")))
        two_pages = make_pdf().replace(b"4 0 obj\n", b"8 0 obj\n<< /Type /Page /Parent 2 0 R >>\nendobj\n4 0 obj\n", 1)
        bad = [
            (b"%!PS-Adobe-3.0\nnot a pdf\n", "failed its PDF check: it is not a PDF"),
            (two_pages, "failed its page count check: 2 pages, not 1"),
            (make_pdf(media="0 0 288. 252."), "failed its page size check: MediaBox 0 0 288 252, not 0 0 288 432"),
            (make_pdf(media="0 0 432 288"), "failed its page size check: MediaBox 0 0 432 288, not 0 0 288 432"),
            (make_pdf(frame=None), "failed its frame check: no 288 0 0 252 0 180 cm"),
            (make_pdf(cm="288 0 0 432 0 0 cm"), "failed its frame check: no 288 0 0 252 0 180 cm"),
            (make_pdf(fonts=False), "failed its fonts check: no WishfulWaves, SuperFunky"),
            (make_pdf(frame="blank", text=False), "failed its label area check: 0 dark pixels, under 5000"),
            (make_pdf(frame="blank"), "dark pixels, under 5000"),
            (make_pdf(text=False), "failed its text box check: 0 dark pixels, under 1000"),
        ]
        for data, phrase in bad:
            with self.subTest(phrase):
                with self.assertRaises(ink_label.LabelError) as ctx:
                    self.check(data)
                self.assertIn(phrase, str(ctx.exception))
                self.assertIn("Nothing printed.", str(ctx.exception))
        with self.assertRaises(ink_label.LabelError) as ctx:
            ink_label.check_pdf(self.dir / "gone.pdf")
        self.assertIn("failed its PDF check: it is missing", str(ctx.exception))
        locked = self.dir / "locked.pdf"
        locked.write_bytes(make_pdf())
        locked.chmod(0)
        with self.assertRaises(ink_label.LabelError) as ctx:
            ink_label.check_pdf(locked)
        self.assertEqual(str(ctx.exception),
                         "The label PDF failed its PDF check: it cannot be read (Permission denied). Nothing printed.")

    def test_bad_render_refused(self):
        def bmp(width=288, height=-432, bpp=32, compression=3, header=124, dark=(), cut=0):
            pixels = bytearray(b"\xff" * (width * 4 * abs(height)))
            for x, y, alpha in dark:  # y counts from the top of the page
                row = y if height < 0 else abs(height) - 1 - y
                pixels[(row * width + x) * 4:(row * width + x + 1) * 4] = bytes([0, 0, 0, alpha])
            info = struct.pack("<IiiHHI5I", header, width, height, 1, bpp, compression, 0, 0, 0, 0, 0)
            info += struct.pack("<4I", 0xFF0000, 0xFF00, 0xFF, 0xFF000000)
            info = info.ljust(header, b"\0")
            data = b"BM" + struct.pack("<IHHI", 14 + len(info) + len(pixels), 0, 0, 14 + len(info)) + info + pixels
            return data[:len(data) - cut]

        self.assertEqual(ink_label._dark_counts(bmp()), (0, 0))
        # (30, 70) is in the label and its text box, (5, 100) only in the label, (30, 300) below the label.
        dots = [(30, 70, 255), (5, 100, 255), (30, 300, 255), (40, 70, 0)]
        self.assertEqual(ink_label._dark_counts(bmp(dark=dots)), (2, 1))
        self.assertEqual(ink_label._dark_counts(bmp(height=432, dark=dots)), (2, 1))  # bottom-up rows
        # macOS 12 sips renders at 600x900: the label rows and text box scale with it.
        big = [(63, 146, 255), (10, 208, 255), (63, 625, 255)]
        self.assertEqual(ink_label._dark_counts(bmp(width=600, height=-900, dark=big)), (2, 1))
        # macOS 12 sips on the shop Mac writes plain 32-bit BGRA (compression 0, header 40).
        plain = bmp(width=600, height=-900, compression=0, header=40, dark=[(63, 146, 255), (10, 208, 255), (63, 625, 255)])
        self.assertEqual(ink_label._dark_counts(plain), (2, 1))
        bad = [
            (b"PK\x03\x04" + b"\0" * 60, "failed its render check: sips wrote no BMP"),
            (bmp(width=100), "failed its size check: it renders at 100x432, not 288x432"),
            (bmp(bpp=24, compression=0), "failed its render check: sips wrote a 24-bit BMP with compression 0"),
            (bmp(header=40), "failed its render check: sips wrote a 32-bit BMP with compression 3"),
            (bmp(cut=1), "failed its render check: sips wrote a short BMP"),
        ]
        for data, phrase in bad:
            with self.subTest(phrase):
                with self.assertRaises(ink_label.LabelError) as ctx:
                    ink_label._dark_counts(data)
                self.assertEqual(str(ctx.exception), f"The label PDF {phrase}. Nothing printed.")
        (self.dir / "label.pdf").write_bytes(make_pdf())
        for sips, phrase in ((self.dir / "no-sips", "failed its render check: sips did not finish ([Errno 2] No such"),
                             (Path("/usr/bin/false"), "failed its render check: sips could not render it. Nothing")):
            with self.subTest(sips=str(sips)), unittest.mock.patch.object(ink_label, "SIPS", str(sips)):
                with self.assertRaises(ink_label.LabelError) as ctx:
                    ink_label.check_pdf(self.dir / "label.pdf")
                self.assertIn(phrase, str(ctx.exception))


NODE =shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"]))


@unittest.skipUnless(NODE, "node is not installed")
class LookupTest(ShopCase):
    """The real renderer's lookup over --rows fixture rows. The fake OWA folder has no playwright-core, so a call
    that would render fails there; every case here answers before the render."""

    def setUp(self):
        super().setUp()
        os.environ.pop("SCRUM_INK_LABEL_RENDER")

    def rows(self, inks, tubs=()):
        os.environ["SCRUM_INK_LABEL_ROWS"] = json.dumps({"inks": inks, "tubs": list(tubs), "settings": []})

    def pick(self, *args):
        """The renderer's --pick-only answer for the rows set by rows()."""
        r = subprocess.run([NODE, str(RENDERER), "--owa-dir", str(self.owa), "--rows", os.environ["SCRUM_INK_LABEL_ROWS"],
                            "--pick-only", *args], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.splitlines()[-1])

    def test_renderer_redacts_database_url_in_its_own_errors(self):
        # A crash quotes what it failed on; here the argument parser quotes a URL.
        r = subprocess.run([NODE, str(RENDERER), "--owa-dir", str(self.owa), DB_URL], capture_output=True, text=True,
                           timeout=300)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "ink-label-render: unknown argument [redacted]\n"))

    def test_wrong_name_prints_nothing(self):
        self.rows([ink_row(7, "Test Blue", "2935 C")], [tub_row(70, 7)])
        self.assertEqual(self.refused(ink="Nope Purple"), "No active ink matches 'Nope Purple'")
        self.assertEqual(self.refused(ink="--pick-only"), "No active ink matches '--pick-only'")
        self.assertEqual(self.calls(), [])

    def test_two_matches_return_choices(self):
        self.rows([ink_row(7, "Test Blue", "2935 C"), ink_row(8, "Test Blue Light"), ink_row(9, "Red")],
                  [tub_row(70, 7), tub_row(80, 8, grams=400), tub_row(81, 8, grams=1600)])
        out = ink_label.print_ink_label(ink="blue")
        self.assertEqual(out["result"], "choices")
        self.assertEqual(out["choices"], [
            {"ink_id": 7, "name": "Test Blue", "tubs": [{"tub_id": 70, "grams": 800}]},
            {"ink_id": 8, "name": "Test Blue Light", "tubs": [{"tub_id": 80, "grams": 400}, {"tub_id": 81, "grams": 1600}]}])
        self.assertIn("2 inks match 'blue'", out["detail"])
        self.assertEqual(self.calls(), [])
        # Exact beats substring, ignoring case and whitespace, on the name or the Pantone code.
        for text in ("test blue", "  TEST   blue ", "TestBlue", "2935c", "2935 C"):
            self.assertEqual(self.pick("--ink", text)["ink"], {"id": 7, "name": "Test Blue"}, text)

    def test_choices_show_ten_then_and_n_more(self):
        self.rows([ink_row(i, f"Grey {i}") for i in range(1, 13)], [tub_row(100 + i, i) for i in range(1, 13)])
        out = ink_label.print_ink_label(ink="grey")
        self.assertEqual([c["ink_id"] for c in out["choices"]], list(range(1, 11)))
        self.assertIn("and 2 more", out["detail"])
        self.assertIn("and 2 more", ink_label.answer_text(out))

    def test_id_and_name_hits_return_choices(self):
        self.rows([ink_row(12, "Navy"), ink_row(40, "Pantone 12 Navy"), ink_row(7, "Test Blue")],
                  [tub_row(120, 12), tub_row(400, 40), tub_row(70, 7)])
        out = ink_label.print_ink_label(ink="12")
        self.assertEqual(out["result"], "choices")
        self.assertEqual([c["ink_id"] for c in out["choices"]], [12, 40])
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.pick("--ink", "7")["ink"], {"id": 7, "name": "Test Blue"})

    def test_literal_percent_and_underscore(self):
        self.rows([ink_row(1, "50% Grey"), ink_row(2, "500 Grey"), ink_row(3, "Red_2"), ink_row(4, "Red22")],
                  [tub_row(10 + i, i) for i in range(1, 5)])
        self.assertEqual(self.pick("--ink", "50%")["ink"]["id"], 1)
        self.assertEqual(self.pick("--ink", "%")["ink"]["id"], 1)
        self.assertEqual(self.pick("--ink", "red_")["ink"]["id"], 3)
        self.assertEqual(self.refused(ink="r_d"), "No active ink matches 'r_d'")

    def test_inactive_ink_skipped_by_name(self):
        self.rows([ink_row(5, "Old Teal", active=False)], [tub_row(50, 5)])
        self.assertEqual(self.refused(ink="old teal"), "No active ink matches 'old teal'")
        self.assertEqual(self.pick("--ink", "5")["ink"], {"id": 5, "name": "Old Teal"})
        self.assertEqual(self.pick("--tub", "50")["tub"], {"id": 50, "sizeGrams": 800})
        self.assertEqual(self.calls(), [])

    def test_ink_with_two_tubs_returns_tub_choices(self):
        self.rows([ink_row(8, "Test Blue Light")], [tub_row(80, 8, grams=400, note="Compa"), tub_row(81, 8, grams=1600, note=None)])
        out = ink_label.print_ink_label(ink="test blue light")
        self.assertEqual(out["result"], "choices")
        self.assertEqual(out["choices"], [
            {"ink_id": 8, "name": "Test Blue Light", "tub_id": 80, "grams": 400, "note": "Compa"},
            {"ink_id": 8, "name": "Test Blue Light", "tub_id": 81, "grams": 1600, "note": ""}])
        self.assertIn("2 tubs", out["detail"])
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.pick("--tub", "81", "--order-name", "Ad hoc")["orderName"], "Ad hoc")

    def test_refuses_no_tub_no_recipe_library_and_formula_tub(self):
        self.rows([ink_row(1, "Lonely"), ink_row(2, "Empty", ingredients=0), ink_row(3, "Lib", series="hsa", code="123"),
                   ink_row(4, "Half Lib", series="hsa")],
                  [tub_row(20, 2), tub_row(30, 3), tub_row(40, 4), {"id": 90, "inkColorId": None, "sizeGrams": 800,
                                                                   "note": "Formula", "formulaSeries": "hsa"}])
        self.assertIn("Lonely has no tub", self.refused(ink="lonely"))
        self.assertIn("Save its tub first", self.refused(ink="lonely"))
        self.assertIn("Empty has no recipe rows", self.refused(ink="empty"))
        self.assertIn("Empty has no recipe rows", self.refused(tub=20))
        self.assertIn("Lib is linked to a library formula", self.refused(ink="lib"))
        self.assertIn("Lib is linked to a library formula", self.refused(tub=30))
        self.assertIn("Tub 90 is a formula tub", self.refused(tub=90))
        self.assertEqual(self.refused(tub=91), "No tub 91")
        self.assertEqual(self.pick("--ink", "half lib")["ink"], {"id": 4, "name": "Half Lib"})
        self.assertEqual(self.calls(), [])

    def test_blank_order_name_refused_unless_given(self):
        self.rows([ink_row(1, "Grey A"), ink_row(2, "Grey B"), ink_row(3, "Grey C")],
                  [tub_row(10, 1, note=None), tub_row(20, 2, note="   "), tub_row(30, 3, note="  Compa Coffee  ")])
        for kw in ({"tub": 10}, {"tub": 20}, {"tub": 20, "order_name": "   "}, {"ink": "grey a"}):
            self.assertIn("Call again with order_name", self.refused(**kw), kw)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.pick("--tub", "10", "--order-name", " Ad hoc ")["orderName"], "Ad hoc")
        self.assertEqual(self.pick("--tub", "30")["orderName"], "Compa Coffee")
        self.assertEqual(self.pick("--tub", "30", "--order-name", "Other")["orderName"], "Other")

    def test_renderer_reads_only(self):
        src = RENDERER.read_text()
        tx_calls = re.findall(r"\btx\.(\w+)\.(\w+)\(", src)
        self.assertEqual(sorted({m for _, m in tx_calls}), ["findMany", "findUnique"])
        self.assertEqual(sorted({t for t, _ in tx_calls}), ["inkColor", "inkContainer", "universalSettings"])
        self.assertEqual(re.findall(r"\$\w+", re.sub(r"\$\{", "", src)), ["$transaction", "$executeRaw", "$disconnect"])
        self.assertRegex(src, r"\$transaction\(\s*async \(tx\) => \{\s*await tx\.\$executeRaw`SET TRANSACTION READ ONLY`;")
        self.assertNotRegex(src, r"\b\w+\.\w+\.(create|createMany|update|updateMany|upsert|delete|deleteMany)\(")
        self.assertNotRegex(src, r"executeRawUnsafe|queryRaw")
        self.assertEqual(re.findall(r"\bprisma\.(\$?\w+)", src), ["$transaction", "$disconnect"])
        self.assertIn('setting: { startsWith: "inkAdditives" }', src)


REAL_OWA = ink_label.owa_dir()
FIXTURE_ROWS = {"inks": [ink_row(7, "Test Blue", "2935 C")], "tubs": [tub_row(70, 7)], "settings": []}
LABEL_FILES = ("ink-label-template.svg", "fonts/WishfulWaves.ttf", "fonts/SuperFunky.ttf")


def pdf_strings(data):
    """Each string the label draws, in order. jsPDF writes the app's two fonts as glyph ids, read back here through
    each font's ToUnicode map; the built-in Helvetica is written as literal text."""
    objs = {int(n): body for n, body in re.findall(rb"\n(\d+) 0 obj\n(.*?)endobj", data, re.S)}
    glyphs = {}
    for name, ref in re.findall(rb"/(F\d+) (\d+) 0 R", data):
        cmap = re.search(rb"/ToUnicode (\d+) 0 R", objs[int(ref)])
        if cmap:
            pairs = re.findall(rb"<([0-9a-f]{4})><([0-9a-f]{4})>", objs[int(cmap[1])].split(b"beginbfchar", 1)[1])
            glyphs[name] = {g.decode(): chr(int(u, 16)) for g, u in pairs}
    out, font = [], None
    for name, hexed, literal in re.findall(rb"/(F\d+) [\d.]+ Tf|<([0-9a-f]+)> Tj|\(((?:\\.|[^\\()])*)\) Tj", data):
        if name:
            font = name
        elif hexed:
            out.append("".join(glyphs[font][hexed[i:i + 4].decode()] for i in range(0, len(hexed), 4)))
        else:
            out.append(literal.decode("latin-1"))
    return out


def real_render_missing():
    """Why the real render cannot run here, or None: node, the OWA packages it loads, and Chromium."""
    if not NODE:
        return "node is not installed"
    for pkg in ("playwright-core", "jspdf", "typescript"):
        if not (REAL_OWA / "node_modules" / pkg / "package.json").exists():
            return f"{REAL_OWA}/node_modules has no {pkg}"
    r = subprocess.run([NODE, "-e", "process.stdout.write(require(process.argv[1]).chromium.executablePath())",
                        str(REAL_OWA / "node_modules" / "playwright-core")], capture_output=True, text=True, timeout=300)
    if r.returncode or not r.stdout or not Path(r.stdout).exists():
        return "playwright-core's Chromium is not installed"
    return None


@unittest.skipIf(real_render_missing(), real_render_missing())
class RealRenderTest(unittest.TestCase):
    """The app's own label code in headless Chromium, from fixture rows (no database)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ink-label-render-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def render(self, owa, *args, rows=FIXTURE_ROWS):
        return subprocess.run([NODE, str(RENDERER), "--owa-dir", str(owa), "--rows", json.dumps(rows),
                               "--cache", str(self.dir / "cache"), *args], capture_output=True, text=True, timeout=300)

    def bundle(self, owa, cache):
        r = subprocess.run([NODE, str(RENDERER), "--owa-dir", str(owa), "--cache", str(cache), "--bundle-only"],
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def owa_copy(self):
        """A copy of the label's source graph and public files, with the real node_modules linked in."""
        files = self.bundle(REAL_OWA, self.dir / "graph-cache")["files"]
        self.assertIn("src/utils/generateInkLabel.ts", files)
        owa = self.dir / "owa"
        for rel in [*files, *(f"public/{f}" for f in LABEL_FILES)]:
            (owa / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REAL_OWA / rel, owa / rel)
        (owa / "node_modules").symlink_to(REAL_OWA / "node_modules")
        return owa, files

    def test_real_render_from_fixture_rows(self):
        pdf = self.dir / "label.pdf"
        r = self.render(REAL_OWA, "--tub", "70", "--out", str(pdf))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out, {"ok": True, "ink": {"id": 7, "name": "Test Blue"}, "tub": {"id": 70, "sizeGrams": 800},
                               "grams": 800, "orderName": "Fixture Order", "pdf": str(pdf), "aborted": 0})
        body = pdf.read_bytes()
        for text in (b"(PRODUCT) Tj", b"(Royal Blue) Tj", b"(640.000 g) Tj", b"(160.000 g) Tj", b"(80 g) Tj"):
            self.assertIn(text, body)
        self.assertIn(b"/BaseFont /SuperFunky", body)
        if Path(ink_label.SIPS).exists():
            ink_label.check_pdf(pdf)  # the app's real label passes the check every print goes through

    def label_text(self, **ink):
        """The strings on an 800 g label for one waterbased ink."""
        pdf = self.dir / "label.pdf"
        rows = {"inks": [ink_row(7, "Test Blue", "2935 C", **ink)], "tubs": [tub_row(70, 7)], "settings": []}
        r = self.render(REAL_OWA, "--tub", "70", "--out", str(pdf), rows=rows)
        self.assertEqual(r.returncode, 0, r.stderr)
        return pdf_strings(pdf.read_bytes())

    def test_magna_ink_label_has_no_rv_additive(self):
        for recipe in (None, [("Royal Blue", 80), ("Matte 301M", 20)]):
            with self.subTest(recipe=recipe):
                words = self.label_text(brand="Magna", recipe=recipe)
                self.assertNotIn("RV Additive", words)
                self.assertIn("Quick Additive", words)
                self.assertIn("80 g", words)  # Quick Additive, 10% of 800 g

    def test_matte_lsa_ink_label_keeps_rv_additive(self):
        matte = [("Royal Blue", 80), ("Matte 301M", 20)]
        words = self.label_text(group="lsa", recipe=matte)
        self.assertIn("RV Additive", words)
        self.assertIn("24 g", words)  # 3% of 800 g
        for recipe in (None, [("Royal Blue", 100), ("Matte 301M", 0)]):
            with self.subTest(recipe=recipe):
                words = self.label_text(group="lsa", recipe=recipe)
                self.assertNotIn("RV Additive", words)
                self.assertIn("Quick Additive", words)

    def test_missing_template_or_font_fails_with_its_path(self):
        owa, _ = self.owa_copy()
        for rel in LABEL_FILES:
            with self.subTest(rel):
                gone = owa / "public" / rel
                saved = gone.read_bytes()
                gone.unlink()
                pdf = self.dir / "label.pdf"
                r = self.render(owa, "--tub", "70", "--out", str(pdf))
                self.assertEqual(r.returncode, 1)
                self.assertIn(str(gone), r.stderr)
                self.assertFalse(pdf.exists())
                gone.write_bytes(saved)

    def test_font_that_fails_to_load_never_falls_back_to_helvetica(self):
        owa, _ = self.owa_copy()
        font = owa / "public" / "fonts" / "SuperFunky.ttf"
        font.unlink()
        font.mkdir()  # there, but its fetch fails, so labelPdf.ts would fall back to helvetica
        pdf = self.dir / "label.pdf"
        r = self.render(owa, "--tub", "70", "--out", str(pdf))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Failed to load custom fonts", r.stderr)
        self.assertFalse(pdf.exists())

    def test_bundle_rebuilds_when_label_source_changes(self):
        owa, files = self.owa_copy()
        cache = self.dir / "cache"
        first = self.bundle(owa, cache)
        self.assertTrue(first["built"])
        self.assertEqual(self.bundle(owa, cache), {**first, "built": False})
        (owa / "src" / "lib" / "unrelated.ts").write_text("export const x = 1\n")
        self.assertFalse(self.bundle(owa, cache)["built"])
        self.assertIn("src/lib/inkSeries.ts", files)
        with open(owa / "src" / "lib" / "inkSeries.ts", "a") as f:
            f.write("\n")
        second = self.bundle(owa, cache)
        self.assertTrue(second["built"])
        self.assertNotEqual(second["bundle"], first["bundle"])
        self.assertFalse(self.bundle(owa, cache)["built"])
        with open(owa / "src" / "lib" / "inkSeries.ts", "a") as f:
            f.write("import 'left-pad'\n")
        r = subprocess.run([NODE, str(RENDERER), "--owa-dir", str(owa), "--cache", str(cache), "--bundle-only"],
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 1)
        self.assertIn("src/lib/inkSeries.ts imports the package left-pad", r.stderr)


if __name__ == "__main__":
    unittest.main()
