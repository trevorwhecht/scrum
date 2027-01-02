"""owa_center.py on made up images (job 3673): a local stub serves the public order route and the tests pass their own
photo loader, so they need no node, sharp or network."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest  # noqa: E401
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import owa_center  # noqa: E402
import owa_quote  # noqa: E402

SIZE = 400
WHITE, PINK, BEIGE, GRAY, INK = (255, 255, 255), (250, 215, 226), (224, 214, 190), (150, 150, 150), (20, 30, 90)


def image(background, *rects):
    """RGB bytes of a SIZE square: rects are (color, left, top, right, bottom), right and bottom exclusive."""
    rgb = bytearray(bytes(background) * SIZE * SIZE)
    for color, left, top, right, bottom in rects:
        for y in range(top, bottom):
            rgb[(y * SIZE + left) * 3:(y * SIZE + right) * 3] = bytes(color) * (right - left)
    return bytes(rgb)


def art(center, width=80, top=160):
    return (INK, center - width // 2, top, center + width // 2, top + 40)


# uneven sleeves: 60 px on the left, 20 px on the right; the body's center is 200
SHIRT = ((GRAY, 100, 60, 300, 360), (GRAY, 40, 60, 100, 180), (GRAY, 300, 60, 320, 180))
# a handle off to the left of a body centered on 200
BAG = ((BEIGE, 100, 140, 300, 360), (BEIGE, 120, 40, 132, 140), (BEIGE, 180, 40, 192, 140), (BEIGE, 120, 40, 192, 52))
CROWN = (GRAY, 100, 60, 300, 300)
SEAM = (INK, 214, 60, 216, 300)  # the seam is 15 px right of the crown edges' middle


class Stub(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.lines, self.log = [], []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.log.append((self.command, self.path, self.headers.get("Authorization")))
        status = 200 if self.path == "/api/orders/610/public" else 404
        body = json.dumps({"order": {"id": 610, "orderLineItems": self.server.lines}}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class CenterTest(unittest.TestCase):
    def setUp(self):
        self.stub = Stub()
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        self.base = f"http://127.0.0.1:{self.stub.server_address[1]}"
        env = mock.patch.dict(os.environ, {"SCRUM_OWA_URL": self.base})
        env.start()
        self.addCleanup(env.stop)
        self.photos, self.loaded = {}, []

    def load(self, blank_url, mockup_url, deadline):
        self.loaded.append((blank_url, mockup_url))
        blank, made = self.photos[mockup_url]
        return SIZE, SIZE, blank, made

    def add(self, garment, blank_rects, art_rect, location="front", inches=8, scale=0.2, background=WHITE, **line):
        """One order line with one print; its mockup is the blank photo with the art drawn on it."""
        n = len(self.stub.lines) + 1
        url = f"https://cdn.example/mockup-{n}.png"
        blank = image(background, *blank_rects)
        self.photos[url] = (blank, image(background, *blank_rects, art_rect) if art_rect else blank)
        variant = {"id": f"v{n}", "color": "Natural", "frontImageUrl": "https://cdn.example/front.png",
                   "backImageUrl": "https://cdn.example/back.png"}
        self.stub.lines.append({
            "blankMaster": {"vendorCode": f"S{n}", "garmentType": garment, "blankVariants": [variant]},
            "blankVariant": variant, "providedBlank": None, "orderLineItemSizes": [], "disabledPrintLocations": [],
            "embellishmentBridge": {"embellishments": [{"location": location, "imageUrl": "https://cdn.example/art.png"}]},
            "mockups": [{"id": n, "location": location, "url": url, "width": inches, "scale": scale}], **line})
        return self.stub.lines[-1]

    def check(self):
        return owa_center.check(self.base, 610, time.monotonic() + 60, self.load)

    def main(self):
        out = io.StringIO()
        with mock.patch.object(owa_center, "load_pixels", self.load), contextlib.redirect_stdout(out):
            code = owa_center.main(["--order=610"])
        return code, out.getvalue().splitlines()

    # --- criterion 1 ---

    def test_one_line_per_print_and_exit_codes(self):
        self.assertEqual(self.main(), (0, ["Order 610: no front or back prints to check."]))
        self.add("T-shirt", SHIRT, art(200))
        self.add("T-shirt", SHIRT, art(200), disabledPrintLocations=["front"])
        self.add("T-shirt", SHIRT, art(200), location="leftSleeve")
        self.add("T-shirt", SHIRT, art(200), embellishmentBridge={"embellishments": [{"location": "front", "imageUrl": ""}]})
        self.assertEqual(self.main(), (0, ["S1 Natural front: centered (0.00 in right)"]))
        self.add("T-shirt", SHIRT, None, location="back")
        self.assertEqual(self.main(), (2, ["S1 Natural front: centered (0.00 in right)",
                                           "S5 Natural back: could not measure (no differing pixels), look by eye"]))
        self.add("Bag", BAG, art(192))
        code, lines = self.main()
        self.assertEqual((code, lines[-1]), (1, "S6 Natural front: OFF 0.80 in left of center"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = owa_center.main(["--order=611"])
        self.assertEqual((code, out.getvalue()), (2, "Order 611: could not check (One With Arts answered 404).\n"))

    def test_missing_node_is_not_a_pass(self):
        self.add("T-shirt", SHIRT, art(200))
        out = io.StringIO()
        with mock.patch.object(owa_center.subprocess, "run", side_effect=FileNotFoundError), contextlib.redirect_stdout(out):
            code = owa_center.main(["--order=610"])
        self.assertEqual((code, out.getvalue()), (2, "Order 610: could not check (node is not installed).\n"))

    def test_a_crash_is_not_an_off_print(self):
        self.add("T-shirt", SHIRT, art(200), embellishmentBridge={"embellishments": [{"imageUrl": "a.png"}]})
        code, lines = self.main()
        self.assertEqual((code, lines), (2, ["Order 610: could not check ('location')."]))

    def test_art_above_the_cap_could_not_measure(self):
        self.add("Hat", (CROWN,), art(200, top=10), location="back", inches=4)
        self.assertEqual(self.check(), [("unmeasured", "S1 Natural back: could not measure (the crown's edges cannot be "
                                                       "found against the background), look by eye")])

    def test_decoder_answers(self):
        done = lambda code, out=b"", err=b"": mock.Mock(returncode=code, stdout=out, stderr=err)  # noqa: E731
        later = time.monotonic() + 60
        with mock.patch.object(owa_center.subprocess, "run", return_value=done(0, b"1 1\nabcxyz")) as run:
            self.assertEqual(owa_center.load_pixels("https://a/b", "https://a/m", later), (1, 1, b"abc", b"xyz"))
        self.assertEqual(run.call_args.args[0][-2:], ["https://a/b", "https://a/m"])
        for answer, error, words in ((done(3, err=b"sharp is not installed"), owa_center.NoDecoder, "sharp is not installed"),
                                     (done(1, err=b"status 404 for a photo"), ValueError, "status 404 for a photo"),
                                     (done(0, b"1 1\nabc"), ValueError, "cut short")):
            with mock.patch.object(owa_center.subprocess, "run", return_value=answer), self.assertRaisesRegex(error, words):
                owa_center.load_pixels("https://a/b", "https://a/m", later)
        with mock.patch.object(owa_center.subprocess, "run") as run, self.assertRaises(TimeoutError):
            owa_center.load_pixels("https://a/b", "https://a/m", time.monotonic() - 1)
        run.assert_not_called()

    def test_the_script_exits_with_the_result(self):
        done = subprocess.run([sys.executable, str(SKILL / "owa_center.py"), "--order=611"], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (2, "Order 611: could not check (One With Arts answered 404).\n"))

    def test_no_server_and_no_decoder_answer(self):
        self.stub.shutdown()
        self.stub.server_close()
        with self.assertRaisesRegex(owa_center.Unread, r"no answer from One With Arts \(URLError\)"):
            self.check()
        later = time.monotonic() + 60
        with mock.patch.object(owa_center.subprocess, "run", side_effect=subprocess.TimeoutExpired("node", 1)):
            with self.assertRaisesRegex(TimeoutError, "no time left"):
                owa_center.load_pixels("https://a/b", "https://a/m", later)
        silent = mock.Mock(returncode=1, stdout=b"", stderr=b"")
        with mock.patch.object(owa_center.subprocess, "run", return_value=silent):
            with self.assertRaisesRegex(ValueError, "owa-pixels.mjs exit 1"):
                owa_center.load_pixels("https://a/b", "https://a/m", later)

    def test_empty_fields_are_no_prints(self):
        self.stub.lines = None
        self.assertEqual(self.check(), [])
        art_on_front = {"embellishments": [{"location": "front", "imageUrl": "a.png"}]}
        self.stub.lines = [
            {"blankMaster": None, "embellishmentBridge": None},
            {"embellishmentBridge": {"embellishments": None}},
            {"embellishmentBridge": {"embellishments": [{"location": "front", "imageUrl": None}]}},
        ]
        self.assertEqual(self.check(), [])
        self.stub.lines = [{"blankMaster": {"blankVariants": None}, "embellishmentBridge": art_on_front, "mockups": None}]
        self.assertEqual(self.check(), [("unmeasured", "None None front: could not measure (no blank photo), look by eye")])

    def test_no_print_starts_after_the_deadline(self):
        self.add("T-shirt", SHIRT, art(200))
        self.add("T-shirt", SHIRT, art(200))
        clock = [0]

        def slow(*args):
            clock[0] += 10
            return self.load(*args)

        with mock.patch.object(owa_center, "time", mock.Mock(monotonic=lambda: clock[0])):
            with self.assertRaises(TimeoutError):
                owa_center.check(self.base, 610, 5, slow)
        self.assertEqual(len(self.loaded), 1)

    # --- criterion 2 ---

    def test_centered_passes(self):
        self.add("T-shirt", SHIRT, art(200))
        self.add("T-shirt", SHIRT, art(202))  # 0.20 in: within 1/4
        self.assertEqual(self.check(), [("ok", "S1 Natural front: centered (0.00 in right)"),
                                        ("ok", "S2 Natural front: centered (0.20 in right)")])

    def test_bag_on_pink_off_left_fails(self):
        self.add("Bag", BAG, art(192), background=PINK)
        self.assertEqual(self.check(), [("off", "S1 Natural front: OFF 0.80 in left of center")])

    def test_cap_off_right_fails(self):
        self.add("Hat", (CROWN, SEAM), art(220), inches=4)  # 20 px an inch
        self.add("Hat", (CROWN, SEAM), art(217), inches=4)
        self.assertEqual(self.check(), [("off", "S1 Natural front: OFF 0.25 in right of center"),
                                        ("ok", "S2 Natural front: centered (0.10 in right)")])

    # --- criterion 3 ---

    def test_sleeves_and_handles_do_not_move_center(self):
        self.add("T-shirt", SHIRT, art(200, top=90))  # level with the sleeves
        self.add("Bag", BAG, art(200), background=PINK)
        self.assertEqual([line for _, line in self.check()], ["S1 Natural front: centered (0.00 in right)",
                                                              "S2 Natural front: centered (0.00 in right)"])

    def test_cap_seam_is_center_else_crown_edges(self):
        self.add("Hat", (CROWN, SEAM), art(215), inches=4)
        self.add("Hat", (CROWN,), art(200), inches=4)
        # a back cap with no seam: the opening, 10 px right of the edges' middle
        self.add("Hat", (CROWN, (WHITE, 180, 240, 240, 300)), art(210), location="back", inches=4)
        self.assertEqual([line for _, line in self.check()], [
            "S1 Natural front: centered (0.00 in right)",
            "S2 Natural front: centered (0.00 in right) (from the crown's edges, seam not found)",
            "S3 Natural back: centered (0.00 in right)"])

    # --- criterion 4 ---

    def test_blending_garment_could_not_measure(self):
        self.add("T-shirt", (((252, 252, 252), 100, 60, 300, 360),), art(200))
        self.add("Hat", (((252, 252, 252), 100, 60, 300, 300),), art(200), inches=4)
        self.add("T-shirt", ((GRAY, 100, 60, 106, 360), (GRAY, 294, 60, 300, 360)), art(200))  # only outlines
        self.assertEqual(self.check(), [
            (status, f"S{n} Natural front: could not measure ({why}), look by eye") for n, status, why in (
                (1, "unmeasured", "the garment is too close to its background"),
                (2, "unmeasured", "the garment is too close to its background"),
                (3, "unmeasured", "the body edges cannot be found against the background"))])

    def test_wrong_blank_or_missing_data_could_not_measure(self):
        self.add("T-shirt", SHIRT, art(200, width=54))  # 68% of the 80 px expected
        self.add("T-shirt", SHIRT, art(200, width=90))  # 112%
        self.add("T-shirt", SHIRT, art(200), blankVariant=None,
                 blankMaster={"vendorCode": "S3", "garmentType": "T-shirt", "blankVariants": []})
        self.add("T-shirt", SHIRT, art(200), mockups=[])
        self.add("T-shirt", SHIRT, art(200), inches=None)
        self.add("T-shirt", SHIRT, art(200), scale=0)
        self.add("T-shirt", SHIRT, None)
        self.add("T-shirt", SHIRT, art(200))
        del self.photos["https://cdn.example/mockup-8.png"]  # the loader raises: a photo that cannot be fetched
        self.add("T-shirt", SHIRT, art(200), mockups=[{"id": 1, "location": "front", "url": "", "width": 8, "scale": 0.2}])
        self.add("T-shirt", SHIRT, art(200), scale=None)
        self.add("T-shirt", SHIRT, art(200), scale=-0.2)
        self.add("T-shirt", SHIRT, art(200), inches=-8)
        rows = self.check()
        self.assertEqual([status for status, _ in rows], ["unmeasured"] * 12)
        whys = [line.split("could not measure (")[1].split("), look by eye")[0] for _, line in rows]
        self.assertEqual(whys[:7], [
            "the changed area is 68% of the art's expected width", "the changed area is 112% of the art's expected width",
            "no blank photo", "no mockup", "no stored width or scale", "no stored width or scale", "no differing pixels"])
        self.assertTrue(whys[7].startswith("a photo could not be read: "), whys[7])
        self.assertEqual(whys[8:], ["no mockup", *["no stored width or scale"] * 3])

    def test_the_background_is_sampled_on_all_four_sides(self):
        noisy = (240, 240, 240)  # 45 from white, on 360 of the border's pixels along one side only
        for side in ((noisy, 100, 0, 160, 6), (noisy, 100, 394, 160, 400), (noisy, 0, 100, 6, 160),
                     (noisy, 394, 100, 400, 160)):
            with self.subTest(side=side):
                self.assertEqual(owa_center.Photo(SIZE, SIZE, image(WHITE, CROWN, side)).threshold, 51)

    def test_three_changed_pixels_are_noise(self):
        blank = image(WHITE)
        square = [(INK, 10, 10, 11, 11), (INK, 11, 10, 12, 11), (INK, 10, 11, 11, 12), (INK, 11, 11, 12, 12)]
        self.assertEqual(owa_center.art_box(SIZE, SIZE, blank, image(WHITE, *square)), (10, 10, 12, 12))
        for missing in range(4):
            with self.subTest(missing=missing):
                three = [pixel for n, pixel in enumerate(square) if n != missing]
                self.assertIsNone(owa_center.art_box(SIZE, SIZE, blank, image(WHITE, *three)))

    def test_unclear_body_could_not_measure(self):
        self.add("T-shirt", ((GRAY, 175, 60, 225, 360),), art(200))  # narrower than the print
        self.add("T-shirt", tuple((GRAY, 165 - 15 * (y % 8), 60 + y, 235 + 15 * (y % 8), 61 + y) for y in range(300)), art(200))  # few alike
        for left in (0, 200):  # ten rows reach the photo's edge
            self.add("T-shirt", ((GRAY, 100, 60, 300, 300), (GRAY, left, 300, left + 200, 310), (GRAY, 100, 310, 300, 360)),
                     art(200))
        why = "could not measure (the body edges cannot be found against the background), look by eye"
        self.assertEqual([line for _, line in self.check()], [f"S{n} Natural front: {why}" for n in (1, 2, 3, 4)])

    def test_unclear_crown_could_not_measure(self):
        self.add("Hat", ((GRAY, 175, 60, 225, 300),), art(200), inches=4)  # narrower than the print
        for left in (0, 200):
            self.add("Hat", ((GRAY, 100, 60, 300, 165), (GRAY, left, 165, left + 200, 175), (GRAY, 100, 175, 300, 300)),
                     art(200), inches=4)
        why = "could not measure (the crown's edges cannot be found against the background), look by eye"
        self.assertEqual([line for _, line in self.check()], [f"S{n} Natural front: {why}" for n in (1, 2, 3)])

    def test_seam_search_skips_empty_and_narrow_rows(self):
        stem, crown = (GRAY, 180, 60, 220, 140), (GRAY, 100, 160, 300, 300)
        self.add("Hat", (stem, crown, (INK, 214, 160, 216, 300)), art(215), inches=4)
        self.assertEqual(self.check(), [("ok", "S1 Natural front: centered (0.00 in right)")])

    def test_back_opening_rules(self):
        hole = (WHITE, 180, 240, 240, 300)
        self.add("Hat", (CROWN, (INK, 180, 240, 240, 300)), art(210), location="back", inches=4)  # a deep shadow
        self.add("Hat", (CROWN, hole, (WHITE, 152, 240, 156, 300)), art(210), location="back", inches=4)  # a speck
        self.add("Hat", (CROWN, (WHITE, 160, 200, 170, 225), hole), art(210), location="back", inches=4)  # a narrow gap
        self.add("Hat", (CROWN, SEAM, (WHITE, 160, 240, 220, 300)), art(215), location="back", inches=4)  # seam first
        self.add("Hat", (CROWN, hole), art(200), inches=4)  # a front has no opening
        self.assertEqual([line for _, line in self.check()], [
            *(f"S{n} Natural back: centered (0.00 in right)" for n in (1, 2, 3, 4)),
            "S5 Natural front: centered (0.00 in right) (from the crown's edges, seam not found)"])

    # --- criterion 5 ---

    def test_chest_print_not_failed_wide_print_held(self):
        shirt = dict(inches=4, scale=0.1)  # 40 px, 10 px an inch
        self.add("T-shirt", SHIRT, art(225, width=40), **shirt)
        self.add("T-shirt", SHIRT, art(220, width=40), **shirt)  # exactly 2 in
        self.add("T-shirt", SHIRT, art(219, width=40), **shirt)  # 1.9 in
        self.add("T-shirt", SHIRT, art(225, width=50), inches=5, scale=0.125)
        self.add("T-shirt", SHIRT, art(225, width=60), inches=6, scale=0.15)
        self.add("T-shirt", SHIRT, art(225, width=40), location="back", **shirt)
        self.add("Bag", BAG, art(225, width=40), **shirt)
        self.add("Hat", (CROWN, SEAM), art(255, width=40), **shirt)
        rows = self.check()
        self.assertEqual([status for status, _ in rows], ["chest", "chest", "off", "chest", "off", "off", "off", "off"])
        self.assertEqual(rows[0][1], "S1 Natural front: chest print, look at it")
        self.assertEqual(self.main()[0], 1)
        del self.stub.lines[2:]
        self.assertEqual(self.main()[0], 0)

    # --- criterion 6 ---

    def test_only_unauthenticated_gets_and_photo_choice(self):
        photo = lambda n, front=None, back=None, color="Red": {"id": n, "color": color, "frontImageUrl": front,  # noqa: E731
                                                              "backImageUrl": back}
        bare, own, size, same = photo("a"), photo("b", "own-f", "own-b"), photo("c", "size-f"), photo("d", "same-f")
        other = photo("0", "other-f", color="Blue")
        line = lambda variant, rows=(), variants=(), garment="T-shirt": {  # noqa: E731
            "blankVariant": variant, "orderLineItemSizes": [{"id": i, "blankVariantId": v} for i, v in enumerate(rows)],
            "blankMaster": {"garmentType": garment, "blankVariants": list(variants)}, "providedBlank": None}
        pick = lambda the_line, location="front": owa_center.photo_url(owa_center.photo_source(the_line), location)  # noqa: E731
        provided = {**line(own), "providedBlank": {"frontImageUrl": "provided-f", "garmentType": "Bag"}}
        self.assertEqual(pick(provided), "provided-f")
        self.assertEqual(pick(provided, "back"), "provided-f")
        self.assertEqual(pick(line(own, ["c"], [size, same])), "own-f")
        self.assertEqual(pick(line(own), "back"), "own-b")
        self.assertEqual(pick(line(bare, ["c"], [bare, size, same])), "size-f")
        self.assertEqual(pick(line(bare, ["a"], [other, bare, same])), "same-f")
        self.assertIsNone(pick(line(bare, [], [other, bare])))
        self.assertIsNone(pick(line(size), "back"))
        self.assertEqual(pick(line(size, garment="Bag"), "back"), "size-f")
        self.assertEqual(pick(line(own, garment="Bag"), "back"), "own-f")
        rear = photo("e", back="back-only")
        self.assertEqual(pick(line(rear, garment="Bag"), "back"), "back-only")
        self.assertIsNone(pick(line(rear, garment="Bag")))
        self.assertEqual(pick(line(bare, [], [bare, rear]), "back"), "back-only")
        self.assertEqual(pick(line(bare, ["d"], [bare, size, same])), "same-f")
        self.assertIsNone(pick({"blankMaster": None, "blankVariant": None, "orderLineItemSizes": None}))

        entry = self.add("T-shirt", SHIRT, art(200))
        entry["mockups"].insert(0, {"id": 99, "location": "front", "url": "https://cdn.example/later.png", "width": 8,
                                    "scale": 0.2})
        with mock.patch.object(owa_quote, "read_token", side_effect=AssertionError("the token was read")):
            self.assertEqual(self.main()[0], 0)
        self.assertEqual(self.stub.log, [("GET", "/api/orders/610/public", None)])
        self.assertEqual(self.loaded, [("https://cdn.example/front.png", "https://cdn.example/mockup-1.png")])
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"SCRUM_OWA_URL": "https://onewitharts.vercel.app"}), contextlib.redirect_stdout(out):
            code = owa_center.main(["--order=610", "--dev"])
        self.assertEqual(code, 2)
        self.assertIn("--dev only runs against a local app", out.getvalue())


# a stand in for sharp: a "photo" is the text "<width>x<height>x<letter>", and its raw pixels are that letter
FAKE_SHARP = """
module.exports = (bytes) => {
  const [width, height, letter] = String(bytes).split("x");
  let size = { width: Number(width), height: Number(height) };
  const chain = {
    flatten: () => chain,
    toColourspace: () => chain,
    raw: () => chain,
    resize: (to) => { if (to.fit === "fill") size = { width: to.width, height: to.height }; return chain; },
    metadata: async () => size,
    toBuffer: async () => ({ data: Buffer.alloc(size.width * size.height * 3, letter), info: size }),
  };
  return chain;
};
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PixelsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.owa = Path(folder.name)
        (self.owa / "package.json").write_text("{}")

    def run_script(self, blank, mockup):
        done = subprocess.run(["node", str(SKILL / "owa-pixels.mjs"), str(self.owa), blank, mockup], capture_output=True,
                              timeout=60)
        return done.returncode, done.stdout, done.stderr.decode()

    def test_the_decoder_script(self):
        code, _, said = self.run_script("data:,2x1xa", "data:,2x1xb")
        self.assertEqual((code, said), (3, f"sharp is not installed in {self.owa}"))
        sharp = self.owa / "node_modules" / "sharp"
        sharp.mkdir(parents=True)
        (sharp / "index.js").write_text(FAKE_SHARP)
        self.assertEqual(self.run_script("data:,2x1xa", "data:,4x2xb"), (0, b"2 1\naaaaaabbbbbb", ""))
        self.assertEqual(self.run_script("data:,2x1xa", "data:,2x2xb"),
                         (1, b"", "the mockup and the blank photo are different shapes"))
        stub = Stub()
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        self.addCleanup(stub.server_close)
        self.addCleanup(stub.shutdown)
        missing = f"http://127.0.0.1:{stub.server_address[1]}/gone.png"
        self.assertEqual(self.run_script(missing, "data:,2x1xb"), (1, b"", "status 404 for a photo"))


if __name__ == "__main__":
    unittest.main()
