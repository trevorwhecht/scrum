"""box_labels.py and box-label-render.mjs: what gets refused, what reaches the printer, which design is fetched and what
the label page can reach. The renderer, lp and lpstat are fakes in a temp folder; nothing reaches a real printer, the
network or prod."""
import json, os, subprocess, tempfile, time, unittest, unittest.mock  # noqa: E401
from pathlib import Path

import test_ink_label as ink_tests  # the module, not its classes: its tests are not collected twice

import box_labels  # noqa: E402  test_ink_label puts the skill folder on sys.path

RENDERER = ink_tests.SKILL / "box-label-render.mjs"
NODE = ink_tests.NODE


class BoxLabelsTest(ink_tests.ShopCase):
    def setUp(self):
        super().setUp()
        self.tmp = self.dir / "tmp"
        self.tmp.mkdir()
        for patcher in (unittest.mock.patch.object(tempfile, "tempdir", str(self.tmp)),
                        unittest.mock.patch.dict(os.environ, {
                            "SCRUM_BOX_LABEL_RENDER": os.environ["SCRUM_INK_LABEL_RENDER"]})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.reply({"ok": True, "order": 598, "boxes": 2, "pages": 2})

    def refusal(self, *args, **kw):
        with self.assertRaises(box_labels.LabelError) as ctx:
            box_labels.box_labels(*args, **kw)
        return str(ctx.exception)

    def assert_not_printed(self):
        self.assertEqual(self.calls("lp"), [])
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_prints_one_pdf_on_the_named_queue(self):
        for printer, queue in (("upstairs", "POLONO_PL60"), ("downstairs", "Knaon_Printer_1")):
            with self.subTest(printer=printer):
                said = box_labels.box_labels(598, 2, printer)
                self.assertRegex(said, rf"^Printed 2 box labels for order 598 on {printer}, CUPS job {queue}-\d+\.$")
                lp = self.calls("lp")[-1]
                self.assertEqual(lp["args"][:4], ["-d", queue, "-n", "1"])
                self.assertTrue(lp["is_pdf"])
                self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(len(self.calls("lp")), 2)
        args = self.renders()[0]
        self.assertEqual(args[:6], ["--owa-dir", str(self.owa), "--order", "598", "--boxes", "2"])

    def test_dry_run_keeps_the_pdf_and_prints_nothing(self):
        said = box_labels.box_labels(598, 2, dry_run=True)
        [pdf] = self.tmp.iterdir()
        self.assertEqual(said, f"Dry run: made 2 box labels for order 598 and saved it to {pdf}. Nothing printed.")
        self.assertEqual(pdf.read_bytes()[:4], b"%PDF")
        self.assertEqual(self.calls(), [])

    def test_boxes_from_1_to_20(self):
        for boxes in (0, 21, -1):
            self.assertEqual(self.refusal(598, boxes), "boxes must be from 1 to 20. Nothing printed.", boxes)
        self.assert_nothing_ran()
        self.reply({"ok": True, "pages": 1})
        self.assertIn("made 1 box label for order 598 and", box_labels.box_labels(598, 1, dry_run=True))
        self.reply({"ok": True, "pages": 20})
        self.assertIn("made 20 box labels for order 598 and", box_labels.box_labels(598, 20, dry_run=True))

    def test_order_zero_and_an_unknown_printer_are_refused(self):
        self.assertEqual(self.refusal(0, 2), "The order must be an order number. Nothing printed.")
        self.assertEqual(self.refusal(598, 2, "attic"), "printer must be upstairs or downstairs. Nothing printed.")
        self.assert_nothing_ran()

    def test_more_pages_than_boxes_are_named(self):
        self.reply({"ok": True, "pages": 4})
        self.assertRegex(box_labels.box_labels(598, 2),
                         r"^Printed 2 box labels for order 598 \(4 stickers: its rows run onto extra ones with no BOX "
                         r"number\) on upstairs, CUPS job POLONO_PL60-\d+\.$")

    def test_a_failed_render_prints_nothing(self):
        for reply, said in (
                ({"crash": "box-label-render: load failed"},
                 "The label renderer failed: box-label-render: load failed. Nothing printed."),
                ({"crash": ""}, "The label renderer failed: 1. Nothing printed."),
                ({"ok": False, "error": "There is no order 598."}, "There is no order 598. Nothing printed."),
                ({"say": ""}, "The label renderer gave no answer. Nothing printed."),
                ({"say": "not json\n"}, "The label renderer gave no answer. Nothing printed.")):
            with self.subTest(reply=reply):
                self.reply(reply)
                self.assertEqual(self.refusal(598, 2), said)
                self.assert_not_printed()

    def test_a_renderer_that_cannot_start_prints_nothing(self):
        os.environ["SCRUM_BOX_LABEL_RENDER"] = str(self.dir / "no-such-renderer")
        self.assertEqual(self.refusal(598, 2),
                         "The label renderer could not start (No such file or directory). Nothing printed.")
        self.assert_not_printed()

    def test_a_slow_render_is_stopped_and_prints_nothing(self):
        self.reply({"hang": True})
        # 4 s leaves the fake time to start its child and write pids.json on a loaded machine.
        with unittest.mock.patch.object(box_labels, "RENDER_TIMEOUT", 4):
            self.assertEqual(self.refusal(598, 2), "The label renderer ran over 4 s. Nothing printed.")
        self.assert_not_printed()
        # a killed grandchild reparented to a late-reaping PID 1 lingers as a zombie, so poll as test_ink_label does
        pids = json.loads((self.fake / "pids.json").read_text())
        deadline = time.monotonic() + 300
        while not all(ink_tests.gone(p) for p in pids) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual([ink_tests.gone(p) for p in pids], [True] * len(pids))

    def test_a_job_still_queued_is_not_called_printed(self):
        self.shop(done_after=None)
        os.environ.pop("SCRUM_INK_LABEL_WAIT")
        said = box_labels.box_labels(598, 2)
        self.assertRegex(said, r"^Sent 2 box labels for order 598 to upstairs as CUPS job POLONO_PL60-\d+, but it is "
                               r"not printed yet: the job is still in the queue after 3 s;")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_cli_says_the_result_or_the_refusal(self):
        for boxes, printer, code, out, err in (
                ("2", "", 0, "Printed 2 box labels for order 598 on upstairs", ""),
                ("2", "Downstairs", 0, "Printed 2 box labels for order 598 on downstairs", ""),
                ("21", "", 1, "", "boxes must be from 1 to 20. Nothing printed.\n")):
            r = subprocess.run([ink_tests.sys.executable, str(ink_tests.SKILL / "box_labels.py"), "--order=598",
                                f"--boxes={boxes}", f"--printer={printer}"], capture_output=True, text=True, timeout=120)
            self.assertEqual((r.returncode, r.stderr), (code, err))
            self.assertTrue(r.stdout.startswith(out) and bool(r.stdout) == bool(out), r.stdout)


class RendererTest(unittest.TestCase):
    """The renderer's own functions, imported by node with a fake fetch and a fake browser."""

    def setUp(self):
        self.assertTrue(NODE, "node is not on PATH; the label renderer needs it")
        tmp = tempfile.TemporaryDirectory(prefix="box-label-test-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def js(self, body):
        """What `body` (an async function body over the module `m`) returns."""
        script = f"const m = await import({json.dumps(RENDERER.as_uri())});\n" \
                 f"const out = await (async () => {{ {body} }})();\nconsole.log(JSON.stringify(out));\n"
        r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    DESIGNS = """
      const e = (location, imageUrl) => ({ location, imageUrl });
      const li = (off, ...embellishments) => ({ disabledPrintLocations: off, embellishmentBridge: { embellishments } });
      const asked = [];
      const reply = { ok: true, headers: new Headers({ "content-type": "image/webp" }), arrayBuffer: async () => new Uint8Array([104, 105]).buffer };
      const answer = (r) => async (url) => { asked.push(String(url)); if (r instanceof Error) throw r; return r; };
      const urls = (o) => o.orderLineItems.map((l) => l.embellishmentBridge.embellishments.map((x) => x.imageUrl));
    """

    def test_lines_sharing_a_design_download_it_once_and_an_undrawn_one_never(self):
        out = self.js(self.DESIGNS + """
          const front = "https://files.example/front.png", back = "https://files.example/back.png";
          const order = { orderLineItems: [li([], e("front", front), e("back", back)), li(null, e("front", front), e("back", back))] };
          const get = m.pageDesigns(order, undefined, answer(reply));
          const paths = urls(order);
          const got = await Promise.all([get(paths[0][0]), get(paths[1][0]), get(paths[0][0])]);
          return { paths, asked, got: got.map((g) => [g.status, g.contentType, g.body.toString()]), other: get("/fonts/x.ttf") ?? null };
        """)
        self.assertEqual(out, {"paths": [["/__design/0", "/__design/1"]] * 2, "asked": ["https://files.example/front.png"],
                               "got": [[200, "image/webp", "hi"]] * 3, "other": None})

    def test_a_disabled_location_loses_its_image_on_that_line_only(self):
        out = self.js(self.DESIGNS + """
          const a = "https://files.example/a.png";
          const order = { orderLineItems: [li(["front"], e("front", a), e("back", a)), li([], e("front", a))] };
          m.pageDesigns(order, undefined, answer(reply));
          return urls(order);
        """)
        self.assertEqual(out, [[None, "/__design/0"], ["/__design/0"]])

    def test_a_design_that_cannot_be_fetched_is_a_404(self):
        out = self.js(self.DESIGNS + """
          const seen = [];
          for (const [src, r] of [["https://files.example/a.png", { ...reply, ok: false }], ["https://files.example/a.png", new Error("offline")], ["private:raw/a.pdf", new Error("bad scheme")]]) {
            const get = m.pageDesigns({ orderLineItems: [li([], e("front", src))] }, undefined, answer(r));
            seen.push(await get("/__design/0"));
          }
          return seen;
        """)
        self.assertEqual(out, [{"status": 404, "body": ""}] * 3)

    def test_store_keys_are_resolved_and_data_urls_and_the_placeholder_are_left_alone(self):
        out = self.js(self.DESIGNS + """
          const order = { orderLineItems: [li([], e("front", "image/a b.png"), e("back", "data:image/png;base64,aGk="),
            e("left", "/tbd-placeholder.svg"), e("right", null), e("tag", " "))] };
          const get = m.pageDesigns(order, "https://files.example/", answer(reply));
          await get("/__design/0");
          return { urls: urls(order)[0], asked };
        """)
        self.assertEqual(out, {"urls": ["/__design/0", "data:image/png;base64,aGk=", "/tbd-placeholder.svg", None, " "],
                               "asked": ["https://files.example/image/a%20b.png"]})

    def run_rows(self, script, order):
        """The renderer run as box_labels.py runs it, on a fixture order; only a refusal answers before the browser."""
        owa = self.dir / "owa"
        owa.mkdir(exist_ok=True)
        return subprocess.run([NODE, str(script), "--owa-dir", str(owa), "--order", "598", "--boxes", "2", "--out",
                               str(self.dir / "out.pdf"), "--rows", json.dumps(order)],
                              capture_output=True, text=True, timeout=60)

    def test_a_guest_order_is_refused(self):
        link = self.dir / "linked.mjs"  # ~/.claude/skills is a symlink
        link.symlink_to(RENDERER)
        for script in (RENDERER, link):
            r = self.run_rows(script, {"id": 598, "user": {"isGuest": True}, "orderLineItems": []})
            self.assertEqual((r.returncode, json.loads(r.stdout or "null")), (0, {
                "ok": False, "error": "Order 598 belongs to a guest, and only the app can make a guest's QR link. "
                                      "Print this one with Print Label in the app."}), r.stderr)
        r = self.run_rows(RENDERER, None)
        self.assertEqual(json.loads(r.stdout), {"ok": False, "error": "There is no order 598."})
        self.assertEqual(self.js("return [m.refusal({ id: 5, user: { isGuest: false } }, 5), m.refusal({ id: 5, user: null }, 5)]"),
                         [None, None])
        self.assertIs(self.js("return m.SELECT.user.select.isGuest"), True)

    def test_every_page_of_a_box_label_is_counted(self):
        out = self.js("""
          const run = async (generateShippingLabel) => {
            const jsPDF = { API: { save() { throw new Error("downloaded"); } } };
            globalThis.window = { owaOrder: { id: 7 }, owaLabel: { jsPDF, generateShippingLabel: (...a) => generateShippingLabel(jsPDF, ...a) } };
            return m.drawLabel({ n: 1, of: 2 }).catch((e) => e.message);
          };
          let args;
          const made = await run(async (jsPDF, ...a) => { args = a; jsPDF.API.save.call({ output: () => "data:x;base64,QUJD", getNumberOfPages: () => 2 }); });
          return { made, args, none: await run(async () => {}) };
        """)
        self.assertEqual(out, {"made": {"b64": "QUJD", "pages": 2}, "args": [{"id": 7}, False, {"n": 1, "of": 2}],
                               "none": "label not made"})

    def test_the_label_page_reaches_only_public_files_and_its_design(self):
        (self.dir / "public" / "api").mkdir(parents=True)
        (self.dir / "public" / "logo.svg").write_text("<svg/>")
        (self.dir / "public" / "api" / "x").write_text("no")
        out = self.js("""
          let handler;
          const page = { route: async (_, h) => { handler = h; }, goto: async () => {}, addScriptTag: async () => {}, evaluate: async () => {} };
          const browser = { newContext: async () => ({ newPage: async () => page }) };
          await m.labelPage(browser, { owa: %s, bundle: "", design: async (p) => (p === "/__design/0" ? { status: 200, body: "d" } : undefined), order: {} });
          const ask = async (url) => { let got; await handler({ request: () => ({ url: () => url }), abort: () => { got = "aborted"; }, fulfill: (f) => { got = f; } }); return got; };
          const own = "https://www.onewitharts.com";
          return [await ask("https://evil.example/logo.svg"), await ask(own + "/api/x"), await ask(own + "/gone.svg"), await ask(own + "/__design/0"), await ask(own + "/logo.svg")];
        """ % json.dumps(str(self.dir)))
        self.assertEqual(out, ["aborted", {"status": 404, "body": ""}, {"status": 404, "body": ""},
                               {"status": 200, "body": "d"}, {"path": str(self.dir / "public" / "logo.svg")}])

    def test_an_unpacked_esbuild_is_run_without_npx(self):
        for name, version in (("aaa", "0.1.0"), ("bbb", "0.28.2")):
            pkg = self.dir / name / "node_modules" / "esbuild"
            pkg.mkdir(parents=True)
            (pkg / "package.json").write_text(json.dumps({"version": version}))
        (self.dir / "aa0").mkdir()
        self.assertEqual(self.js(f"return [m.esbuildCommand({json.dumps(str(self.dir))}), m.esbuildCommand('/no/such/dir')]"),
                         [[str(self.dir / "bbb/node_modules/esbuild/bin/esbuild")], ["npx", "-y", "esbuild@0.28.2"]])


if __name__ == "__main__":
    unittest.main()
