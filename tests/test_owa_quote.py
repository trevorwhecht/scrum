"""owa_quote.py against a local stub of the One With Arts agent routes (job 3421). The stub keeps one quote in memory and
answers as the routes in onewitharts src/app/api/quotes/agent/ do: GET lines, POST update, GET link?mockups=1, POST clone and
the POST discount preview; and the public order route owa_center.py reads."""
import contextlib, io, json, os, re, sys, tempfile, threading, time, unittest  # noqa: E401
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path[:0] = [str(SKILL), str(Path(__file__).resolve().parent)]
import owa_center  # noqa: E402
import owa_quote  # noqa: E402
from test_owa_center import BAG, PINK, SIZE, art as art_rect, image  # noqa: E402

TOKEN = "tok-3421-secret"
OLD_ART = "https://cdn.example/old.png"


def line(line_id, color="Black", style="5001", sizes=None, locations=("front",), art=OLD_ART):
    sizes = sizes or {"S": 5, "M": 10}
    return {"lineId": line_id, "style": style, "vendorCode": style, "color": color, "qty": sum(sizes.values()), "sizes": sizes,
            "prints": [{"location": loc, "colorCount": 2, "width": None, "placement": None, "imageUrl": art} for loc in locations]}


class Stub(ThreadingHTTPServer):
    """The app: one quote (state, paid, lines, a mockup URL per print) and a log of every request."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.log, self.made, self.in_flight, self.overlap = [], 0, 0, 0
        self.state, self.paid, self.total, self.lines = 1, 0, 150.0, [line(1)]
        self.mockups = {}
        self.stale = False  # an update keeps the old mockup URL
        self.problem = None  # a mockup problem the link route reports
        self.refuse = None  # (status, body) for the next update that is not a read
        self.drop_reply = False  # an update is applied and the answer is cut off
        self.fail_art_change = False
        self.exists = True
        self.clone_drop = False
        self.discount_refuses = False
        self.delay = 0
        self.drop_mockups = False
        self.order_lines, self.public_status = [], 200  # the public order route: the prints to center check
        for ln in self.lines:
            self.remake(ln)

    def remake(self, ln, only=None):
        for p in ln["prints"]:
            if only is None or p["location"] == only:
                self.made += 1
                self.mockups[(ln["lineId"], p["location"])] = f"https://cdn.example/mockup-{self.made}.png"

    def quote_total(self):
        return round(sum(ln["qty"] for ln in self.lines) * 10.0, 2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self, method):
        app = self.server
        path, _, query = self.path.partition("?")
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "POST" else b""
        body = json.loads(raw) if raw else None
        app.log.append({"method": method, "path": path, "query": query, "body": body, "auth": self.headers.get("Authorization"),
                        "key": self.headers.get("Idempotency-Key")})
        app.in_flight += 1
        app.overlap = max(app.overlap, app.in_flight)
        try:
            time.sleep(app.delay)
            self.route(app, method, path, query, body)
        finally:
            app.in_flight -= 1

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def route(self, app, method, path, query, body):
        if method == "GET" and re.fullmatch(r"/api/orders/[0-9]+/public", path):
            return self.reply(app.public_status, {"order": {"orderLineItems": app.order_lines}})
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self.reply(401, {"error": "Unauthorized"})
        if path == "/api/quotes/agent/lines":
            if not app.exists:
                return self.reply(404, {"error": "No order 598"})
            return self.reply(200, {"orderId": 598, "nickname": None, "stateId": app.state, "lines": app.lines})
        if path == "/api/quotes/agent/update":
            return self.update(app, body)
        if path == "/api/quotes/agent/link":
            prints = [{"lineId": lid, "style": "5001", "color": "Black", "location": loc, "mockupUrl": url,
                       "problem": app.problem} for (lid, loc), url in sorted(app.mockups.items())]
            return self.reply(200, {"orderId": 598, "link": "https://app.example/order/598", "ok": not app.problem,
                                    "problems": [], "prints": prints})
        if path == "/api/quotes/agent/clone":
            app.made += 1
            for loc in ("front",):
                app.mockups[(900, loc)] = f"https://cdn.example/mockup-{app.made}.png"
            if app.clone_drop:
                self.close_connection = True
                return self.connection.close()
            return self.reply(201, {"orderId": 700, "sourceOrderId": 598, "link": "https://app.example/order/700",
                                    "sizesEstimated": False, "quote": {"totalPrice": app.total}})
        if path == "/api/orders/agent/discount":
            if app.discount_refuses:
                return self.reply(409, {"error": "no preview"})
            return self.reply(200, {"orderId": 598, "totalBefore": app.total, "totalAfter": app.total})
        self.reply(404, {"error": "not found"})

    def update(self, app, body):
        if not app.exists:
            return self.reply(404, {"error": f"No order {body['orderId']}"})
        if app.state != 1:
            return self.reply(409, {"error": f"Order 598 is in state {app.state}; only a Needs Review quote can be updated"})
        if app.paid:
            return self.reply(409, {"error": "Order 598 has a payment on it; it can no longer be updated"})
        added = []
        writes = any(body.get(k) for k in ("lines", "addLines", "changePrints"))
        if writes and app.refuse:
            return self.reply(*app.refuse)
        if body.get("changePrints") and app.fail_art_change:
            return self.reply(500, {"error": "boom"})
        for new in body.get("addLines") or []:
            src = next(x for x in app.lines if x["lineId"] == new["fromLineId"])
            if new["color"].lower() == src["color"].lower():
                return self.reply(400, {"error": "A line in the source's own garment and colour is already on the quote"})
            made = {**json.loads(json.dumps(src)), "lineId": max(x["lineId"] for x in app.lines) + 1, "color": new["color"],
                    "sizes": new["sizes"], "qty": sum(new["sizes"].values())}
            app.lines.append(made)
            app.remake(made)
            added.append(made["lineId"])
        for edit in body.get("lines") or []:
            ln = next(x for x in app.lines if x["lineId"] == edit["lineId"])
            for key in ("color", "style", "sizes"):
                if key in edit:
                    ln[key] = edit[key]
            if "style" in edit:
                ln["vendorCode"] = edit["style"]
            if "sizes" in edit:
                ln["qty"] = sum(edit["sizes"].values())
            if ("color" in edit or "style" in edit) and not app.stale:
                app.remake(ln)
        for ch in body.get("changePrints") or []:
            for lid in ch["lineIds"]:
                ln = next(x for x in app.lines if x["lineId"] == lid)
                for p in ln["prints"]:
                    if p["location"] == ch["location"]:
                        if "artwork" in ch:
                            p["imageUrl"] = "https://cdn.example/new-art.png"
                        if "colors" in ch:
                            p["colorCount"] = ch["colors"]
                if "artwork" in ch and not app.stale and (lid, ch["location"]) in app.mockups:  # as the app: only a mockup row is remade
                    app.remake(ln, ch["location"])
        if writes and app.drop_mockups:
            app.mockups = {}
        if writes:
            app.total = app.quote_total()
        if app.drop_reply and writes:
            self.close_connection = True
            return self.connection.close()
        self.reply(200, {"replayed": not writes, "orderId": 598, "quote": {"subTotal": app.total, "salesTax": 0, "totalPrice": app.total},
                         "lines": [], "removed": [], "added": added, "adjustedLines": []})


class QuoteTest(unittest.TestCase):
    def setUp(self):
        self.stub = Stub()
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        (self.tmp / "owa").mkdir()
        (self.tmp / "owa" / ".env.prod").write_text(f"OTHER=1\nAGENT_API_TOKEN={TOKEN}\n")
        (self.tmp / "owa" / ".env.local").write_text(f"AGENT_API_TOKEN='{TOKEN}'\n")
        env = mock.patch.dict(os.environ, {"SCRUM_OWA_URL": f"http://127.0.0.1:{self.stub.server_address[1]}",
                                           "SCRUM_OWA_DIR": str(self.tmp / "owa"),
                                           "SCRUM_OWA_QUOTE_DIR": str(self.tmp / "edits")})
        env.start()
        self.addCleanup(env.stop)
        self.art = self.tmp / "new art.png"
        self.art.write_bytes(b"\x89PNG fake")

    def run_ask(self, *argv):
        return owa_quote.run(list(argv))

    def writes(self):
        """The update requests that change something."""
        return [r for r in self.stub.log if r["path"].endswith("/update") and r["body"]
                and any(r["body"].get(k) for k in ("lines", "addLines", "changePrints"))]

    def snapshots(self):
        return sorted((self.tmp / "edits").glob("quote-*.json"))

    def two_lines(self):
        self.stub.lines = [line(1, locations=("front", "back")), line(2, color="Navy", locations=("front", "back"))]
        self.stub.mockups = {}
        for ln in self.stub.lines:
            self.stub.remake(ln)

    # --- criterion 2 ---

    def test_no_yes_writes_nothing(self):
        out = self.run_ask("art", "--order=598", f"--art={self.art}")
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.snapshots(), [])
        self.assertIn("Quote 598, current total $150.00.", out)
        self.assertIn("Line 1: 5001 Black, 15 pieces (S 5, M 10); front 2 colors", out)
        self.assertIn("Planned change: swap the front art on line 1", out)
        self.assertIn('To save it, send the same ask ending with ", yes".', out)
        self.assertEqual(self.stub.log[0]["body"], {"orderId": 598, "lines": []})
        self.assertEqual(self.stub.total, 150.0)

    def test_app_refusal_is_printed(self):
        for state, paid, exists, text in ((3, 0, True, "Order 598 is in state 3; only a Needs Review quote can be updated"),
                                          (1, 50, True, "Order 598 has a payment on it; it can no longer be updated"),
                                          (1, 0, False, "No order 598")):
            with self.subTest(text=text):
                self.stub.state, self.stub.paid, self.stub.exists = state, paid, exists
                for yes in ("", "yes"):
                    out = self.run_ask("color", "--order=598", "--color=Navy", f"--yes={yes}")
                    self.assertIn(f"One With Arts said no ({409 if exists else 404}): {text}", out)
                self.assertEqual(self.writes(), [])
                self.assertEqual(self.snapshots(), [])

    def test_ambiguous_line_or_location(self):
        self.two_lines()
        out = self.run_ask("color", "--order=598", "--color=Red", "--yes=yes")
        self.assertIn("Quote 598 has 2 lines", out)
        self.assertIn("Line 2: 5001 Navy", out)
        out = self.run_ask("art", "--order=598", "--line=1", f"--art={self.art}", "--yes=yes")
        self.assertIn("Which print? The choices are: back, front", out)
        out = self.run_ask("color", "--order=598", "--line=all lines", "--color=Red", "--yes=yes")
        self.assertIn("takes one line at a time", out)
        out = self.run_ask("sizes", "--order=598", "--line=3", "--sizes=S 5", "--yes=yes")
        self.assertIn("has 2 line(s), not 3", out)
        self.assertEqual(self.writes(), [])
        out = self.run_ask("art", "--order=598", "--line=all lines", "--location=back", f"--art={self.art}")
        self.assertIn("swap the back art on line 1, line 2", out)

    def test_art_named_by_file_name(self):
        a, b = self.tmp / "artA", self.tmp / "artB"
        a.mkdir(), b.mkdir()
        (a / "Logo.PNG").write_bytes(b"\x89PNG a")
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": f"{a}{os.pathsep}{b}"}):
            for name in ("Logo.PNG", "logo.png", "Logo"):
                self.assertTrue(owa_quote.art_source(name).startswith("data:image/png;base64,"), name)
            (b / "logo.png").write_bytes(b"\x89PNG b")
            self.assertIn("More than one art file is named logo.png", self.run_ask("art", "--order=598", "--art=logo.png", "--yes=yes"))
            self.assertIn("No art file named zzz.png", self.run_ask("art", "--order=598", "--art=zzz.png", "--yes=yes"))
        self.assertEqual(self.stub.log, [])  # refused before anything was read

    def art_folders(self, *names):
        """Art folders under tmp, made the art folders for this test; their permissions are restored in cleanup."""
        folders = [self.tmp / n for n in names]
        for folder in folders:
            folder.mkdir()
        env = mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": os.pathsep.join(map(str, folders))})
        env.start()
        self.addCleanup(env.stop)
        return folders

    def lock(self, folder, mode=0):
        folder.chmod(mode)
        self.addCleanup(folder.chmod, 0o700)

    def test_an_unlistable_art_folder_is_skipped(self):
        before, here, after = self.art_folders("before", "here", "after")
        (here / "logo.png").write_bytes(b"\x89PNG art")
        self.lock(before), self.lock(after)
        self.assertEqual(owa_quote.art_source("logo"), "data:image/png;base64,iVBORyBhcnQ=")
        out = self.run_ask("art", "--order=598", "--art=logo")
        self.assertIn(f"swap the front art on line 1 to {here}/logo.png. Nothing was saved.", out)
        self.assertNotIn("unexpected", out)

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_the_refusal_names_an_unlistable_art_folder(self):
        a, b, c, d = self.art_folders("a", "b", "c", "d")
        self.lock(b)
        self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                         f"No art file named logo is in {a}, {c}, {d}. Could not list {b}, so it was not searched. Nothing was saved.")
        self.lock(d)
        self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                         f"No art file named logo is in {a}, {c}. Could not list {b}, {d}, so they were not searched. Nothing was saved.")
        self.assertEqual(self.stub.log, [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_every_art_folder_unlistable(self):
        a, b = self.art_folders("a", "b")
        self.lock(a), self.lock(b)
        self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                         f"Could not list {a}, {b}, so no art folder was searched for logo. Give the full path. Nothing was saved.")
        self.assertEqual(self.stub.log, [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_several_matches_and_an_unlistable_art_folder(self):
        a, b, c, d = self.art_folders("a", "b", "c", "d")
        (a / "logo.png").write_bytes(b"\x89PNG a")
        (b / "logo.jpg").write_bytes(b"jpg b")
        self.lock(c)
        found = f"More than one art file is named logo: {a}/logo.png, {b}/logo.jpg."
        self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                         f"{found} Could not list {c}, so it was not searched. Give the full path. Nothing was saved.")
        self.lock(d)
        self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                         f"{found} Could not list {c}, {d}, so they were not searched. Give the full path. Nothing was saved.")
        self.assertEqual(self.stub.log, [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_what_counts_as_an_unlistable_art_folder(self):
        ok, closed, unsearchable, outer, missing = (self.tmp / n for n in ("ok", "closed", "unsearchable", "outer", "missing"))
        for folder in (ok, closed, unsearchable, outer / "inner"):
            folder.mkdir(parents=True)
        (unsearchable / "other.txt").write_text("x")
        (ok / "gone.png").symlink_to(self.tmp / "nowhere")  # a broken link does not make its folder unlistable
        (self.tmp / "file").write_text("x")
        self.lock(closed), self.lock(unsearchable, 0o600), self.lock(outer)
        for folder, unlistable in ((closed, True), (unsearchable, True), (outer / "inner", True), (outer / "absent", True),
                                   (missing, False), (self.tmp / "file", False), (self.tmp / "file" / "sub", False)):
            with self.subTest(folder=folder.name), mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": f"{ok}{os.pathsep}{folder}"}):
                said = (f"is in {ok}. Could not list {folder}, so it was not searched. Nothing was saved." if unlistable
                        else f"is in {ok}, {folder}. Nothing was saved.")
                self.assertEqual(self.run_ask("art", "--order=598", "--art=gone", "--yes=yes"), f"No art file named gone {said}")
        (ok / "logo.png").write_bytes(b"a")
        (ok / "logo.jpg").write_bytes(b"b")
        half = self.tmp / "half"  # its second match cannot be checked, so the whole folder is skipped, the first one too
        half.mkdir()
        (half / "logo.png").write_bytes(b"c")
        (half / "logo.svg").symlink_to(outer / "inner" / "logo.svg")
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": f"{ok}{os.pathsep}{half}"}):
            self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                             f"More than one art file is named logo: {ok}/logo.jpg, {ok}/logo.png. Could not list {half}, "
                             "so it was not searched. Give the full path. Nothing was saved.")
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": f"{ok}{os.pathsep}{missing}{os.pathsep}{self.tmp / 'file'}"}):
            self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                             f"More than one art file is named logo: {ok}/logo.jpg, {ok}/logo.png. Give the full path. Nothing was saved.")
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": os.pathsep}):  # no folders at all: none is unlistable
            self.assertEqual(self.run_ask("art", "--order=598", "--art=logo", "--yes=yes"),
                             "No art file named logo is in . Nothing was saved.")
        self.assertEqual(self.stub.log, [])

    def test_only_a_bare_name_that_is_not_here_is_looked_up(self):
        art = self.tmp / "art"
        art.mkdir()
        (art / "Logo.png").write_bytes(b"\x89PNG a")
        (art / "logo.jpg").mkdir()  # a folder is never the art
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": str(art), "HOME": "home"}):
            self.assertTrue(owa_quote.art_source("Logo").startswith("data:image/png;base64,"))
            for text in ("sub/nope.png", "~"):
                with self.subTest(text=text), self.assertRaisesRegex(owa_quote.Refuse, "does not exist"):
                    owa_quote.art_source(text)
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(self.tmp)
            self.assertTrue(owa_quote.art_source("new art.png").startswith("data:image/png;base64,"))

    def test_an_empty_art_folder_entry_is_not_the_current_folder(self):
        art, here = self.tmp / "art", self.tmp / "here"
        for d, data in ((art, b"\x89PNG art"), (here, b"\x89PNG here")):
            d.mkdir()
            (d / "logo.png").write_bytes(data)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(here)
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": f"{art}{os.pathsep}"}):
            self.assertEqual(owa_quote.art_source("logo"), "data:image/png;base64,iVBORyBhcnQ=")

    def test_the_preview_names_the_art_file_found(self):
        art = self.tmp / "art"
        art.mkdir()
        (art / "logo.jpg").write_bytes(b"old logo")
        link = "https://cdn.example/a.png"
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": str(art)}):
            out = self.run_ask("art", "--order=598", "--art=logo")
            self.assertIn(f"Planned change: swap the front art on line 1 to {art}/logo.jpg. Nothing was saved.", out)
            out = self.run_ask("version", "--order=598", "--color=Red", "--art=logo")
            self.assertIn(f"give it the new front art from {art}/logo.jpg; the piece count goes up from 15 to 30.", out)
            self.assertIn(f"swap the front art on line 1 to {link}.", self.run_ask("art", "--order=598", f"--art={link}"))
            self.stub.fail_art_change = True
            self.run_ask("version", "--order=598", "--color=Red", "--art=logo", "--yes=yes")
            out = self.run_ask("version", "--order=598", "--color=Red", "--art=logo")
            self.assertIn(f"finish line 2 (Red), added earlier with the old art: give it the new front art from {art}/logo.jpg.", out)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(art)  # a name found in the current folder is shown in full too
        self.assertIn(f"{os.getcwd()}/logo.jpg.", self.run_ask("art", "--order=598", "--line=1", "--art=logo.jpg"))

    def test_art_folders_default_to_the_home_ones(self):
        (self.tmp / "Desktop").mkdir()  # no Downloads or Documents here
        (self.tmp / "Desktop" / "mark.svg").write_bytes(b"<svg/>")
        with mock.patch.dict(os.environ, {"SCRUM_OWA_ART_DIRS": "", "HOME": str(self.tmp)}):
            self.assertTrue(owa_quote.art_source("mark").startswith("data:image/svg+xml;base64,"))

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_an_unreadable_art_file_is_refused(self):
        said = lambda path: f"The art file {path} cannot be read. Nothing was saved."  # noqa: E731
        ask = lambda kind, art: self.run_ask(kind, "--order=598", "--color=Red", f"--art={art}", "--yes=yes")  # noqa: E731
        locked = self.tmp / "locked.png"
        locked.write_bytes(b"\x89PNG locked")
        self.lock(locked)
        self.assertEqual(ask("art", locked), said(locked))
        shut = self.tmp / "shut"
        shut.mkdir()
        (shut / "inner.png").write_bytes(b"\x89PNG inner")
        self.lock(shut)
        self.assertEqual(ask("art", shut / "inner.png"), said(shut / "inner.png"))
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertEqual(ask("art", self.art), said(self.art))
        (folder,) = self.art_folders("found")
        (folder / "logo.png").write_bytes(b"\x89PNG logo")
        self.lock(folder / "logo.png")
        for kind in ("art", "version"):
            with self.subTest(kind=kind):
                self.assertEqual(ask(kind, "logo"), said(folder / "logo.png"))
        (self.tmp / "dir.png").mkdir()
        for gone in (self.art / "x.png", self.tmp / "dir.png"):  # under a plain file, a folder
            with self.subTest(gone=gone.name):
                self.assertEqual(ask("art", gone), f"The art file {gone} does not exist. Nothing was saved.")
        self.assertEqual(self.stub.log, [])

    def test_bad_input_is_refused(self):
        bad = self.tmp / "x.gif"
        bad.write_bytes(b"GIF")
        big = self.tmp / "big.png"
        big.write_bytes(b"0" * (3 * 1024 * 1024 + 1))
        for art, why in ((self.tmp / "nope.png", "does not exist"), (bad, "must be a png, jpg or svg"), (big, "the most is 3 MB"),
                         ("http://x.example/a.png", "must be https")):
            with self.subTest(why=why):
                self.assertIn(why, self.run_ask("art", "--order=598", f"--art={art}", "--yes=yes"))
        self.assertEqual(self.stub.log, [])  # refused before anything was read
        self.stub.lines = [line(1, sizes={"S": 5, "M": 10})]
        self.assertIn("bare quantity is ambiguous", self.run_ask("quantity", "--order=598", "--qty=30", "--yes=yes"))
        self.assertIn("Sizes must look like", self.run_ask("sizes", "--order=598", "--sizes=S five", "--yes=yes"))
        self.assertEqual(self.writes(), [])

    # --- criterion 3 ---

    def test_snapshot_before_write(self):
        seen = []
        real = owa_quote.Api.call

        def spy(api, method, path, body=None, **kw):
            if path.endswith("/update") and body.get("lines"):
                seen.append([json.loads(p.read_text()) for p in self.snapshots()])
            return real(api, method, path, body, **kw)

        with mock.patch.object(owa_quote.Api, "call", spy):
            self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        snap = seen[0][0]
        self.assertEqual((snap["order"], snap["ask"]["kind"], snap["ask"]["sizes"], snap["total"]), (598, "sizes", "S 20", 150.0))
        self.assertEqual(snap["lines"][0]["sizes"], {"S": 5, "M": 10})
        self.assertEqual(snap["link"], "https://app.example/order/598")
        self.assertEqual(snap["mockups"][0]["mockupUrl"], "https://cdn.example/mockup-1.png")
        self.assertEqual(oct(self.snapshots()[0].stat().st_mode & 0o777), "0o600")

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_no_snapshot_no_write(self):
        self.run_ask("sizes", "--order=598", "--sizes=S 20")  # a preview makes the folder and the lock
        (self.tmp / "edits").chmod(0o500)
        self.addCleanup((self.tmp / "edits").chmod, 0o700)
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertIn("so nothing was sent", out)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.stub.lines[0]["sizes"], {"S": 5, "M": 10})
        self.assertEqual(self.snapshots(), [])

    def test_request_bodies_carry_no_money(self):
        self.two_lines()
        self.run_ask("sizes", "--order=598", "--line=1", "--sizes=S 20", "--yes=yes")
        self.run_ask("version", "--order=598", "--line=1", "--location=front", "--color=Red", f"--art={self.art}", "--yes=yes")
        self.run_ask("art", "--order=598", "--line=all lines", "--location=back", f"--art={self.art}", "--yes=yes")
        self.run_ask("ink", "--order=598", "--line=2", "--location=back", "--colors=3", "--yes=yes")
        self.run_ask("copy", "--order=598")
        bodies = [r["body"] for r in self.stub.log if r["body"] and not r["path"].endswith("/discount")]
        self.assertGreaterEqual(len(bodies), 8)
        allowed = {"orderId", "lines", "addLines", "changePrints", "lineId", "color", "style", "sizes", "fromLineId", "lineIds",
                   "location", "artwork", "colors"}

        def keys(value):
            if isinstance(value, dict):
                for k, v in value.items():
                    yield k
                    if k != "sizes":
                        yield from keys(v)
            elif isinstance(value, list):
                for v in value:
                    yield from keys(v)

        for body in bodies:
            self.assertLessEqual(set(keys(body)), allowed, body)
        self.assertEqual([r["body"] for r in self.stub.log if r["path"].endswith("/discount")],
                         [{"orderId": 598, "amount": 0}])  # the unconfirmed preview: no confirm, no reason

    def test_only_allowed_routes(self):
        self.run_ask("color", "--order=598", "--color=Navy", "--yes=yes")
        self.run_ask("copy", "--order=598")
        self.assertEqual({(r["method"], r["path"]) for r in self.stub.log},
                         {("POST", "/api/quotes/agent/update"), ("GET", "/api/quotes/agent/lines"), ("GET", "/api/quotes/agent/link"),
                          ("POST", "/api/quotes/agent/clone"), ("POST", "/api/orders/agent/discount"),
                          ("GET", "/api/orders/598/public"), ("GET", "/api/orders/700/public")})
        self.assertEqual({(r["auth"], r["path"].endswith("/public")) for r in self.stub.log},
                         {(f"Bearer {TOKEN}", False), (None, True)})
        with self.assertRaises(AssertionError):
            owa_quote.Api("http://127.0.0.1:1", "t", time.monotonic() + 5).call("POST", "/api/orders/agent/payments", {})

    def test_two_edits_of_one_quote_do_not_overlap(self):
        self.stub.delay = 0.05
        outs = []
        threads = [threading.Thread(target=lambda n=n: outs.append(self.run_ask("sizes", "--order=598", f"--sizes=S {n}", "--yes=yes")))
                   for n in (20, 30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(self.stub.overlap, 1)
        self.assertEqual(len(self.writes()), 2)
        self.assertTrue(all(o.startswith("Saved.") for o in outs), outs)

    # --- criterion 4 ---

    def test_reports_old_and_new_total_and_link(self):
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertEqual(out.splitlines()[:5], ["Saved.", "Changed: change line 1 sizes from S 5, M 10 to S 20 (20 pieces).",
                                                "Total: $150.00 to $200.00", "Quote: https://app.example/order/598",
                                                "Mockup, line 1 front: https://cdn.example/mockup-1.png"])
        out = self.run_ask("color", "--order=598", "--color=Navy", "--yes=yes")
        self.assertEqual(out.splitlines()[0], "Saved.")
        self.assertIn("Mockup, line 1 front: https://cdn.example/mockup-2.png", out)
        out = self.run_ask("art", "--order=598", f"--art={self.art}", "--yes=yes")
        self.assertEqual(out.splitlines()[0], "Saved.")
        self.assertEqual(self.stub.lines[0]["prints"][0]["imageUrl"], "https://cdn.example/new-art.png")
        out = self.run_ask("ink", "--order=598", "--colors=3", "--yes=yes")
        self.assertEqual(out.splitlines()[0], "Saved.")
        self.assertEqual(self.stub.lines[0]["prints"][0]["colorCount"], 3)
        out = self.run_ask("shirt", "--order=598", "--style=3001", "--yes=yes")
        self.assertIn("Saved.", out)
        self.assertEqual(self.stub.lines[0]["style"], "3001")
        out = self.run_ask("quantity", "--order=598", "--line=1", "--qty=30", "--yes=yes")
        self.assertIn("Saved.", out)

    def test_stale_mockup_is_reported(self):
        self.stub.stale = True
        for argv in (("color", "--color=Navy"), ("art", f"--art={self.art}"), ("shirt", "--style=3001")):
            with self.subTest(kind=argv[0]):
                out = self.run_ask(argv[0], "--order=598", argv[1], "--yes=yes")
                self.assertEqual(out.splitlines()[0], "Saved, but check the mockup:")
                self.assertIn("- line 1 front: the mockup is the same as before, so it was not remade", out)
        self.assertNotIn("Saved.", out)
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")  # sizes may keep the mockup
        self.assertEqual(out.splitlines()[0], "Saved.")

    def test_mockup_problem_is_reported(self):
        self.stub.problem = "no mockup"
        out = self.run_ask("ink", "--order=598", "--colors=3", "--yes=yes")
        self.assertEqual(out.splitlines()[:2], ["Saved, but check the mockup:", "- line 1 front: no mockup"])
        self.stub.problem, self.stub.drop_mockups = None, True  # the edit leaves a print with no mockup
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertEqual(out.splitlines()[:2], ["Saved, but check the mockup:", "- line 1 front: lost its mockup"])

    def test_a_print_with_no_mockup_before_is_not_a_failed_ink_change(self):
        """Found on dev: a print with no art has no mockup, so an ink change on it adds none and has nothing to lose."""
        self.stub.lines = [line(1, locations=("front", "rightSleeve"))]
        self.stub.mockups = {(1, "rightSleeve"): "https://cdn.example/sleeve.png"}  # the front print has no mockup
        out = self.run_ask("ink", "--order=598", "--location=front", "--colors=3", "--yes=yes")
        self.assertEqual(out.splitlines()[0], "Saved.")
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertIn("Mockup, line 1 rightSleeve: https://cdn.example/sleeve.png", out)  # shown as the app spells it
        out = self.run_ask("art", "--order=598", "--location=front", f"--art={self.art}", "--yes=yes")  # new art must get one
        self.assertEqual(out.splitlines()[:2], ["Saved, but check the mockup:", "- line 1 front: no mockup"])

    # --- criterion 5 ---

    def test_second_version_two_calls(self):
        out = self.run_ask("version", "--order=598", "--color=Red", f"--art={self.art}", "--yes=yes")
        adds, art = [r["body"] for r in self.writes()]
        self.assertEqual(adds["addLines"], [{"fromLineId": 1, "color": "Red", "sizes": {"S": 5, "M": 10}}])
        self.assertEqual((art["changePrints"][0]["lineIds"], art["changePrints"][0]["location"]), ([2], "front"))
        self.assertTrue(art["changePrints"][0]["artwork"].startswith("data:image/png;base64,"))
        self.assertEqual(out.splitlines()[0], "Saved.")
        self.assertIn("Total: $150.00 to $300.00", out)
        self.assertEqual(len(self.stub.lines), 2)
        preview = self.run_ask("version", "--order=598", "--line=1", "--color=Green", f"--art={self.art}")
        self.assertIn("the piece count goes up from 30 to 45", preview)

    def test_second_version_same_color_refusal(self):
        out = self.run_ask("version", "--order=598", "--color=black", f"--art={self.art}", "--yes=yes")
        self.assertIn("One With Arts said no (400): A line in the source's own garment and colour is already on the quote", out)
        self.assertEqual(len(self.stub.lines), 1)

    def test_second_version_half_done_then_retry(self):
        self.stub.fail_art_change = True
        out = self.run_ask("version", "--order=598", "--color=Red", f"--art={self.art}", "--yes=yes")
        self.assertIn("Line 2 is on quote 598 with the old art. Send the same ask again to finish it", out)
        self.assertEqual(len(self.stub.lines), 2)
        self.stub.fail_art_change = False
        out = self.run_ask("version", "--order=598", "--color=Red", f"--art={self.art}", "--yes=yes")
        self.assertEqual(out.splitlines()[0], "Saved.")
        self.assertEqual(len(self.stub.lines), 2)  # no third line
        self.assertEqual(self.stub.lines[1]["prints"][0]["imageUrl"], "https://cdn.example/new-art.png")
        self.assertEqual(len([r for r in self.writes() if r["body"].get("addLines")]), 1)
        out = self.run_ask("version", "--order=598", "--line=1", "--color=Red", f"--art={self.art}", "--yes=yes")
        self.assertIn("nothing to do", out)
        self.assertIn("Say which", self.run_ask("version", "--order=598", "--color=Red", f"--art={self.art}", "--yes=yes"))

    def test_second_version_never_takes_over_a_line_with_other_sizes(self):
        """A Navy line the customer ordered (other sizes, same art) is not a half-done add: the app's refusal is printed."""
        self.stub.lines = [line(1), line(2, color="Navy", sizes={"L": 7})]
        self.stub.mockups = {}
        for ln in self.stub.lines:
            self.stub.remake(ln)
        self.stub.refuse = (400, {"error": "A garment and colour already there with other sizes"})
        out = self.run_ask("version", "--order=598", "--line=1", "--color=Navy", f"--art={self.art}", "--yes=yes")
        self.assertIn("One With Arts said no (400): A garment and colour already there with other sizes", out)
        self.assertEqual([r["body"].get("changePrints") for r in self.writes() if r["body"].get("changePrints")], [])
        self.assertEqual(self.stub.lines[1]["prints"][0]["imageUrl"], OLD_ART)
        self.assertIn("add a Navy line like line 1", self.run_ask("version", "--order=598", "--line=1", "--color=Navy", f"--art={self.art}"))

    # --- criterion 6 ---

    def test_copy_reports_totals(self):
        self.stub.total = 321.5
        out = self.run_ask("copy", "--order=598")
        self.assertEqual(out.splitlines(), ["Copied quote 598 as quote 700.", "Link: https://app.example/order/700",
                                            "Source total: $321.50", "New total: $321.50"])
        clone = [r for r in self.stub.log if r["path"].endswith("/clone")]
        self.assertEqual([r["body"] for r in clone], [{"orderId": 598}])
        self.stub.discount_refuses = True
        out = self.run_ask("copy", "--order=598", "--again=again")
        self.assertIn("Source total: not read", out)
        self.stub.mockups[(900, "front")] = None
        self.stub.problem = "no mockup"
        out = self.run_ask("copy", "--order=598", "--again=again")
        self.assertIn("but check the mockup:", out.splitlines()[0])

    # --- the centering check (job 3673) ---

    def prints(self, *centers):
        """One bag line per center on the public order route, its art centered there on a bag centered on 200."""
        photos = {}
        for n, center in enumerate(centers, 1):
            url = f"https://cdn.example/print-{n}.png"
            blank = image(PINK, *BAG)
            photos[url] = (blank, image(PINK, *BAG, art_rect(center)) if center else blank)
            self.stub.order_lines.append({
                "blankMaster": {"vendorCode": f"S{n}", "garmentType": "Bag", "blankVariants": []},
                "blankVariant": {"id": "v", "color": "Natural", "frontImageUrl": "https://cdn.example/front.png"},
                "embellishmentBridge": {"embellishments": [{"location": "front", "imageUrl": OLD_ART}]},
                "mockups": [{"id": n, "location": "front", "url": url, "width": 8, "scale": 0.2}]})
        patch = mock.patch.object(owa_center, "load_pixels", lambda blank, made, deadline: (SIZE, SIZE, *photos[made]))
        patch.start()
        self.addCleanup(patch.stop)

    def test_reply_names_off_center_print(self):
        self.prints(192, 200, None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = owa_quote.main(["color", "--order=598", "--color=Navy", "--yes=yes"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().splitlines()[:4], [
            "Saved, but check the mockup:", "- S1 Natural front: OFF 0.80 in left of center",
            "- S3 Natural front: could not measure (no differing pixels), look by eye",
            "Changed: change line 1 color from Black to Navy."])
        self.stub.order_lines.clear()
        self.prints(200)
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertEqual(out.splitlines()[0], "Saved.")
        self.assertNotIn("S1 Natural", out)

    def test_reply_says_when_not_checked(self):
        said = "centering not checked ({}): run owa_center.py --order=598 and look before showing the quote"
        self.prints(200)
        cases = [("One With Arts answered 500", mock.patch.object(self.stub, "public_status", 500)),
                 ("node is not installed", mock.patch.object(owa_center, "load_pixels",
                                                             side_effect=owa_center.NoDecoder("node is not installed"))),
                 ("sharp is not installed", mock.patch.object(owa_center, "load_pixels",
                                                              side_effect=owa_center.NoDecoder("sharp is not installed"))),
                 ("boom", mock.patch.object(owa_center, "check", side_effect=RuntimeError("boom")))]
        for n, (why, broken) in enumerate(cases, 1):
            with self.subTest(why=why), broken:
                out = self.run_ask("sizes", "--order=598", f"--sizes=S {20 + n}", "--yes=yes")
                self.assertEqual(out.splitlines()[:2], ["Saved, but check the mockup:", "- " + said.format(why)])
                self.assertIn("Total: $", out)
                self.assertIn("Quote: https://app.example/order/598", out)
        late = owa_quote.Api(os.environ["SCRUM_OWA_URL"], TOKEN, time.monotonic() - 1)
        self.assertEqual(owa_quote.centering(late, 598), [said.format("no time left")])

    def test_copy_checks_the_new_quote(self):
        self.prints(192)
        out = self.run_ask("copy", "--order=598")
        self.assertEqual(out.splitlines()[:2], ["Copied quote 598 as quote 700, but check the mockup:",
                                                "- S1 Natural front: OFF 0.80 in left of center"])
        self.assertEqual([r["path"] for r in self.stub.log if r["path"].endswith("/public")], ["/api/orders/700/public"])

    def test_copy_twice_makes_one_quote(self):
        self.run_ask("copy", "--order=598")
        out = self.run_ask("copy", "--order=598")
        self.assertIn("already copied as quote 700 within 24 hours, so nothing was made: https://app.example/order/700", out)
        self.assertEqual(len([r for r in self.stub.log if r["path"].endswith("/clone")]), 1)
        self.run_ask("copy", "--order=598", "--again=again")
        self.assertEqual(len([r for r in self.stub.log if r["path"].endswith("/clone")]), 2)
        record = json.loads((self.tmp / "edits" / "copies.json").read_text())
        key = next(iter(record))
        record[key]["at"] = time.time() - 25 * 3600
        (self.tmp / "edits" / "copies.json").write_text(json.dumps(record))
        self.run_ask("copy", "--order=598")  # a day later it copies again
        self.assertEqual(len([r for r in self.stub.log if r["path"].endswith("/clone")]), 3)

    def test_lost_clone_answer_is_not_resent(self):
        self.stub.clone_drop = True
        out = self.run_ask("copy", "--order=598")
        self.assertIn("A copy may exist; I did not send it again", out)
        self.stub.clone_drop = False
        out = self.run_ask("copy", "--order=598")
        self.assertIn("got no answer, so a copy may already exist and nothing was sent", out)
        self.assertEqual(len([r for r in self.stub.log if r["path"].endswith("/clone")]), 1)
        out = self.run_ask("copy", "--order=598", "--again=again")
        self.assertIn("Copied quote 598 as quote 700.", out)

    # --- criterion 7 ---

    def test_refusals_exit_zero(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(owa_quote.main(["color", "--order=598", "--color=Navy"]), 0)
        os.environ["SCRUM_OWA_DIR"] = str(self.tmp / "nowhere")
        for argv in (["color", "--order=598", "--color=Navy"], ["bogus"], ["art", "--order=x"], ["color"]):
            with self.subTest(argv=argv), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(owa_quote.main(argv), 0)
                self.assertTrue(out.getvalue().strip())
        self.assertIn("AGENT_API_TOKEN is not set in", self.run_ask("color", "--order=598", "--color=Navy"))
        os.environ["SCRUM_OWA_DIR"] = str(self.tmp / "owa")
        self.stub.state = 3
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(owa_quote.main(["color", "--order=598", "--color=Navy", "--yes=yes"]), 0)
        self.assertIn("One With Arts said no (409)", out.getvalue())
        os.environ["SCRUM_OWA_URL"] = "http://127.0.0.1:1"  # nothing listens
        out = self.run_ask("color", "--order=598", "--color=Navy", "--yes=yes")
        self.assertIn("Nothing was saved", out)

    def test_no_answer_reads_back_and_never_resends(self):
        self.stub.drop_reply = True
        out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertIn("gave no answer", out)
        self.assertIn("The change is there. The total is now", out)
        self.assertIn("I did not send it again", out)
        self.assertEqual(len(self.writes()), 1)
        self.stub.drop_reply = False
        self.stub.refuse = None
        real = owa_quote.read_quote
        calls = []

        def flaky(api, order):
            calls.append(order)
            if len(calls) > 1:
                raise owa_quote.Refuse("down")
            return real(api, order)

        self.stub.drop_reply = True
        with mock.patch.object(owa_quote, "read_quote", flaky):
            out = self.run_ask("sizes", "--order=598", "--sizes=S 40", "--yes=yes")
        self.assertIn("unknown (the read-back failed too)", out)
        self.assertEqual(len(self.writes()), 2)

    def test_no_answer_and_the_change_is_not_there(self):
        self.stub.drop_reply = True
        self.stub.refuse = None
        real = self.stub.quote_total
        self.stub.quote_total = lambda: real()

        def lost(app, body):  # the app never applied it: answer cut off before any write
            self.stub.log.append({"method": "POST", "path": "/api/quotes/agent/update", "body": body, "query": "", "auth": None, "key": None})

        with mock.patch.object(owa_quote.Api, "call", side_effect=[(200, {"quote": {"totalPrice": 150.0}}),
                                                                   (200, {"lines": [line(1)]}),
                                                                   (200, {"link": "l", "prints": []}),
                                                                   owa_quote.NoAnswer("no answer (timeout)"),
                                                                   (200, {"quote": {"totalPrice": 150.0}}),
                                                                   (200, {"lines": [line(1)]})]):
            out = self.run_ask("sizes", "--order=598", "--sizes=S 20", "--yes=yes")
        self.assertIn("The change is not there. The total is now $150.00.", out)

    def test_token_never_printed(self):
        outs = [self.run_ask("color", "--order=598", "--color=Navy", "--yes=yes"),
                self.run_ask("art", "--order=598", f"--art={TOKEN}.png", "--yes=yes"),  # the token typed into the ask
                self.run_ask("art", "--order=598", f"--art=https://x.example/{TOKEN}.png", "--yes=yes"),
                self.run_ask("copy", "--order=598")]
        self.stub.refuse = (400, {"error": f"echoes {TOKEN}"})
        outs.append(self.run_ask("color", "--order=598", "--color=Red", "--yes=yes"))
        for out in outs:
            self.assertNotIn(TOKEN, out)
        self.assertIn("echoes [token]", outs[-1])
        for path in (self.tmp / "edits").iterdir():
            self.assertNotIn(TOKEN, path.read_text())
        self.assertTrue(self.snapshots())

    # --- criterion 8 ---

    def test_dev_refuses_a_remote_host(self):
        for url in ("https://onewitharts.vercel.app", "http://evil.example:3000", "http://localhost.evil.example"):
            with self.subTest(url=url):
                os.environ["SCRUM_OWA_URL"] = url
                self.assertIn("--dev only runs against a local app", self.run_ask("color", "--order=598", "--color=Navy", "--dev"))
        os.environ["SCRUM_OWA_URL"] = f"http://localhost:{self.stub.server_address[1]}"
        self.assertIn("Quote 598, current total", self.run_ask("color", "--order=598", "--color=Navy", "--dev"))
        os.environ.pop("SCRUM_OWA_URL")
        self.assertEqual(owa_quote.base_url(True), "http://localhost:3000")
        self.assertEqual(owa_quote.base_url(False), "https://onewitharts.vercel.app")
        (self.tmp / "owa" / ".env.prod").write_text("AGENT_API_TOKEN=prod-only\n")
        self.assertEqual(owa_quote.read_token(True), TOKEN)  # --dev reads .env.local, never .env.prod
        self.assertEqual(owa_quote.read_token(False), "prod-only")

    def test_ask_words_map_to_arguments(self):
        self.stub.lines = [line(1, locations=("front", "back", "leftSleeve", "rightSleeve"))]
        for text, want in (("front", "front"), ("left sleeve", "leftSleeve"), ("right sleeve", "rightSleeve"), ("back", "back")):
            out = self.run_ask("art", "--order=598", f"--location={text}", f"--art={self.art}")
            self.assertIn(f"swap the {want} art on line 1", out)
        self.assertIn("swap the back art on line 1", self.run_ask("art", "--order=598", "--line=line 1", "--location=back", f"--art={self.art}"))


if __name__ == "__main__":
    unittest.main()
