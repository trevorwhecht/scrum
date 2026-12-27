import importlib.util, json, tempfile, unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("design_gate", ROOT / "skills" / "trevskills-scrum" / "design-gate.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)

SPEC = """# Spec
## Criteria
1. Built as shown.

## Design rows
- D-01 route: /about hero logo, 240x80, "Hello" — design/about.png:12
- D-02 /shop/new strip 1200x300 — design/mock.html:40
D-03 footer text, no page named design/foot.png

## Build
D-09 /ignored outside the section
"""


class DesignGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.spec = self.tmp / "spec.md"
        self.render = self.tmp / "render"
        self.render.mkdir()
        self.out = self.tmp / "design-gate.md"

    def manifest(self, pages, webkit):
        (self.render / "manifest.json").write_text(json.dumps({"pages": pages, "webkit": webkit}))

    def shot(self, name):
        (self.render / name).write_bytes(b"png")

    def test_parse_rows(self):
        self.spec.write_text(SPEC)
        got = dg.parse(self.spec)
        self.assertEqual(got["rows"], [
            {"id": "D-01", "route": "/about", "design": "design/about.png:12"},
            {"id": "D-02", "route": "/shop/new", "design": "design/mock.html:40"},
            {"id": "D-03", "route": None, "design": "design/foot.png"}])
        self.assertEqual(got["paths"], ["/about", "/shop/new"])

    def test_pass_copies_design_image(self):
        (self.tmp / "design").mkdir()
        (self.tmp / "design" / "about.png").write_bytes(b"design")
        self.spec.write_text("## Design rows\n- D-01 route: /about logo — design/about.png:3\n")
        self.manifest([{"path": "/about", "status": "ok", "shots": ["about-430.png", "about-1920.png"]}],
                      {"pages": [{"path": "/about", "shot": "about-430-webkit.png", "status": "ok"}]})
        self.shot("about-1920.png"); self.shot("about-430-webkit.png")
        self.assertEqual(dg.check(self.spec, self.render, self.out), 0)
        lines = self.out.read_text().splitlines()
        self.assertEqual(lines[0], "DESIGN GATE: PASS")
        self.assertTrue(lines[1].startswith("- D-01 /about PASS"))
        self.assertEqual((self.render / "about-D-01-design.png").read_bytes(), b"design")

    def test_missing_route_fails(self):
        self.spec.write_text("## Design rows\n- D-01 route: /about logo\n- D-02 no route here\n")
        self.manifest([], {"pages": []})
        self.assertEqual(dg.check(self.spec, self.render, self.out), 1)
        lines = self.out.read_text().splitlines()
        self.assertEqual(lines[0], "DESIGN GATE: FAIL")
        self.assertTrue(lines[1].startswith("- D-01 /about FAIL"))
        self.assertTrue(lines[2].startswith("- D-02 none FAIL"))

    def test_webkit_skipped_fails(self):
        self.spec.write_text("## Design rows\n- D-01 route: /about logo\n")
        self.manifest([{"path": "/about", "status": "ok", "shots": ["about-1920.png"]}], {"skipped": "no webkit"})
        self.shot("about-1920.png")
        self.assertEqual(dg.check(self.spec, self.render, self.out), 1)
        self.assertIn("webkit", self.out.read_text().splitlines()[1])

    def test_missing_webkit_shot_on_disk_fails(self):
        self.spec.write_text("## Design rows\n- D-01 route: /about logo\n")
        self.manifest([{"path": "/about", "status": "ok", "shots": ["about-1920.png"]}],
                      {"pages": [{"path": "/about", "shot": "about-430-webkit.png", "status": "ok"}]})
        self.shot("about-1920.png")
        self.assertEqual(dg.check(self.spec, self.render, self.out), 1)
        self.assertTrue(self.out.read_text().splitlines()[1].startswith("- D-01 /about FAIL"))

    def test_table_rows_parse(self):
        self.spec.write_text("## Design rows\n| ID | Route | Design |\n|---|---|---|\n"
                             "| D-01 | /about | design/about.png:3 |\n| D-02 | route: /shop/new | design/m.html |\n")
        self.assertEqual(dg.parse(self.spec)["rows"], [
            {"id": "D-01", "route": "/about", "design": "design/about.png:3"},
            {"id": "D-02", "route": "/shop/new", "design": "design/m.html"}])

    def html_row(self, fake):
        (self.tmp / "design").mkdir()
        (self.tmp / "design" / "m.html").write_text("<p>hi</p>")
        self.spec.write_text("## Design rows\n| D-01 | /about | design/m.html |\n")
        self.manifest([{"path": "/about", "status": "ok", "shots": ["about-1920.png"]}],
                      {"pages": [{"path": "/about", "shot": "about-430-webkit.png", "status": "ok"}]})
        self.shot("about-1920.png"); self.shot("about-430-webkit.png")
        with mock.patch.object(dg.render_py, "render", side_effect=fake) as r:
            return dg.check(self.spec, self.render, self.out), r

    def test_html_design_rendered_beside_build_shot(self):
        def fake(url, out_dir, paths, *a, **k):
            out_dir.mkdir(parents=True)
            for w in (1920, 430):
                (out_dir / f"m.html-{w}.png").write_bytes(b"d%d" % w)
            return {"pages": [{"path": paths[0], "status": "ok"}]}
        code, r = self.html_row(fake)
        self.assertEqual(code, 0)
        self.assertEqual(r.call_args.args[0], "file://" + str((self.tmp / "design").resolve()))
        self.assertEqual(r.call_args.args[2], ["/m.html"])
        self.assertEqual((self.render / "about-D-01-design-1920.png").read_bytes(), b"d1920")
        self.assertEqual((self.render / "about-D-01-design-430.png").read_bytes(), b"d430")
        self.assertIn("about-D-01-design-430.png", self.out.read_text())

    def test_html_design_render_failure_fails_row(self):
        code, _ = self.html_row(lambda *a, **k: {"pages": [], "error": "Chrome failed to start"})
        self.assertEqual(code, 1)
        line = self.out.read_text().splitlines()[1]
        self.assertIn("- D-01 /about FAIL design render failed", line)
        self.assertFalse((self.render / "about-D-01-design-1920.png").exists())

    def test_html_design_missing_file_fails_row(self):
        self.spec.write_text("## Design rows\n| D-01 | /about | design/none.html |\n")
        self.manifest([{"path": "/about", "status": "ok", "shots": ["about-1920.png"]}],
                      {"pages": [{"path": "/about", "shot": "about-430-webkit.png", "status": "ok"}]})
        self.shot("about-1920.png"); self.shot("about-430-webkit.png")
        self.assertEqual(dg.check(self.spec, self.render, self.out), 1)
        self.assertIn("not found", self.out.read_text())

    def test_no_section_is_na(self):
        self.spec.write_text("## Criteria\n1. x\n")
        self.assertEqual(dg.check(self.spec, self.render, self.out), 0)
        self.assertEqual(self.out.read_text().splitlines()[0], "DESIGN GATE: n/a")
        self.assertEqual(dg.parse(self.spec), {"rows": [], "paths": []})

    def test_no_render_dir_or_no_routes_fails(self):
        self.spec.write_text("## Design rows\n- D-01 logo with no route\n")
        missing = self.tmp / "no-render"
        self.assertEqual(dg.check(self.spec, missing, self.out), 1)
        self.assertEqual(self.out.read_text().splitlines()[0], "DESIGN GATE: FAIL")
        self.assertEqual(dg.parse(self.spec)["paths"], [])

    def test_review_lane_runs_check_without_dev_server_and_keeps_ui(self):
        lane = (ROOT / "skills" / "trevskills-scrum" / "lanes" / "review.md").read_text()
        self.assertIn("Whenever design-gate lists any `rows` (no dev server", lane)
        self.assertIn("keep ui in `spawn` even when step 2 skips it", lane)


if __name__ == "__main__":
    unittest.main()
