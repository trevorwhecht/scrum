"""skills/trevskills-scrum/visual-diff.mjs: the Check gate's BASE-vs-HEAD capture and pixel diff (job 681)."""
import functools, http.server, json, os, shutil, subprocess, tempfile, threading, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum" / "visual-diff.mjs"
NODE = shutil.which("node")
PROJECT = os.environ.get("SCRUM_VISUAL_PROJECT")


def deps_present(d):
    return bool(d) and all((Path(d) / "node_modules" / p).is_dir() for p in ("playwright", "odiff-bin", "sharp"))


@unittest.skipUnless(NODE, "node not on PATH")
class VisualDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_script(self, *args, timeout=60, no_node_path=False):
        env = {k: v for k, v in os.environ.items() if k != "NODE_PATH"} if no_node_path else None
        return subprocess.run([NODE, str(SCRIPT), *args], capture_output=True, text=True, timeout=timeout, env=env)

    def test_usage_error_exits_2(self):
        out = str(self.tmp / "round-1" / "visual")
        full = ["--base", "http://x", "--head", "http://y", "--out", out, "--project-dir", str(self.tmp)]
        cases = {"no args": [], "no path": full, "no --head": full[:2] + full[4:] + ["/"],
                 "dangling flag": full + ["/", "--mask"], "unknown flag": full + ["--nope", "/"]}
        for name, args in cases.items():
            with self.subTest(name):
                r = self.run_script(*args)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("usage: node visual-diff.mjs --base <url>", r.stderr)
        self.assertFalse((self.tmp / "round-1").exists())

    def test_missing_deps_writes_skipped(self):
        proj = self.tmp / "proj"
        proj.mkdir()
        (proj / "package.json").write_text('{"name": "p"}\n')
        out = self.tmp / "round-2" / "visual"
        r = self.run_script("--base", "http://127.0.0.1:9", "--head", "http://127.0.0.1:9", "--out", str(out),
                            "--project-dir", str(proj), "/", no_node_path=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        reason = f"playwright not installed in {proj}"
        self.assertEqual(json.loads((out / "results.json").read_text()),
                         {"status": "skipped", "reason": reason, "pairs": []})
        md = (self.tmp / "round-2" / "visual-diff.md").read_text()
        self.assertEqual(md.splitlines()[0], f"VISUAL: skipped — {reason}")

    @unittest.skipUnless(deps_present(PROJECT), "SCRUM_VISUAL_PROJECT has no playwright, odiff-bin and sharp")
    def test_capture_finds_changed_and_same_pairs(self):
        page = ('<!doctype html><html><body style="margin:0;font:16px sans-serif;background:#fff">'
                '<h1 style="color:#123">Title</h1><p>Some text here.</p>{}</body></html>')
        sites = {}
        for side, button in (("base", ""), ("head", '<button style="width:120px;height:44px">New</button>')):
            d = self.tmp / side
            d.mkdir()
            (d / "a").write_text(page.format(button))
            (d / "b").write_text(page.format(""))
            mark = '<p style="color:#c00">Changed</p>' if side == "head" else "<p>Same</p>"
            (d / "c").write_text(page.format(mark + '<div style="height:2400px"></div>' + mark))
            sites[side] = self.serve(d)
        out = self.tmp / "round-1" / "visual"
        r = self.run_script("--base", sites["base"], "--head", sites["head"], "--out", str(out),
                            "--project-dir", PROJECT, "/a", "/b", "/c", timeout=240)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads((out / "results.json").read_text())
        self.assertEqual(res["status"], "ok")
        got = {(p["path"], p["width"]): p for p in res["pairs"]}
        self.assertEqual(sorted(got), [("/a", 430), ("/a", 1920), ("/b", 430), ("/b", 1920), ("/c", 430), ("/c", 1920)])
        for w in (430, 1920):
            a, b = got[("/a", w)], got[("/b", w)]
            self.assertEqual(a["status"], "changed", a)
            self.assertEqual(a["crop"], str(out / f"a-{w}.png"))
            self.assertTrue(Path(a["crop"]).is_file())
            self.assertEqual(b["status"], "same", b)
            self.assertIsNone(b["crop"])
        for w in (430, 1920):  # changes 2400 px apart: the 1600 px crop cannot hold both, so reviewers must render it
            c = got[("/c", w)]
            self.assertEqual((c["status"], c["why"]), ("changed", "crop truncated"), c)
            self.assertTrue(Path(c["crop"]).is_file())
            self.assertEqual(self.png_height(c["crop"]), 1600)
        self.assertIsNone(got[("/a", 430)]["why"])
        md = (self.tmp / "round-1" / "visual-diff.md").read_text().splitlines()
        self.assertEqual(md[0], "VISUAL: changed")
        self.assertIn(f"- /a 430: changed — crop {out / 'a-430.png'}", md)
        self.assertIn("- /b 1920: same", md)
        self.assertIn(f"- /c 430: changed — crop truncated — crop {out / 'c-430.png'}", md)

    def stub_project(self, fail_plain=True, fail_chrome=False):
        """A project dir whose stub playwright logs each launch's args to launches.json and fails newContext."""
        proj = self.tmp / "stubproj"
        for name, body in (
            ("playwright", "const fs = require('fs');\n"
             "const log = process.env.STUB_LAUNCH_LOG;\n"
             "module.exports = { chromium: { async launch(o) {\n"
             "  const seen = fs.existsSync(log) ? JSON.parse(fs.readFileSync(log, 'utf8')) : [];\n"
             "  seen.push(o === undefined ? null : o);\n"
             "  fs.writeFileSync(log, JSON.stringify(seen));\n"
             f"  if (!(o && o.executablePath) && {str(fail_plain).lower()}) throw new Error('no playwright chromium');\n"
             f"  if (o && o.executablePath && {str(fail_chrome).lower()}) throw new Error('chrome binary broken');\n"
             "  return { async newContext() { throw new Error('STOP_AFTER_LAUNCH'); }, async close() {} };\n"
             "} } };\n"),
            ("odiff-bin", "module.exports = { compare() {} };\n"),
            ("sharp", "module.exports = () => {};\n"),
        ):
            d = proj / "node_modules" / name
            d.mkdir(parents=True, exist_ok=True)
            (d / "index.js").write_text(body)
        (proj / "package.json").write_text('{"name": "p"}\n')
        return proj

    def test_one_page_screenshot_timeout_skips_only_that_page(self):
        proj = self.tmp / "fakeproj"
        stubs = {
            "playwright": "module.exports = { chromium: { async launch() { return {\n"
            "  async close() {},\n"
            "  async newContext() { return { async newPage() { let u = '';\n"
            "    return { async setViewportSize() {}, async goto(x) { u = x; return { status: () => 200 }; },\n"
            "      url: () => u, async waitForLoadState() {}, async evaluate() {}, async addStyleTag() {},\n"
            "      async waitForTimeout() {}, locator: (s) => s,\n"
            "      async screenshot() { if (u.includes('/bad')) throw new Error('page.screenshot: Timeout 30000ms exceeded.\\nCall log: x');\n"
            "        return Buffer.from('shot'); } }; } }; } }; } } };\n",
            "odiff-bin": "module.exports = { async compare() { return { match: true }; } };\n",
            "sharp": "module.exports = () => ({ async stats() { return { channels: [{ min: 0, max: 1 }] }; } });\n",
        }
        for name, body in stubs.items():
            d = proj / "node_modules" / name
            d.mkdir(parents=True)
            (d / "index.js").write_text(body)
        (proj / "package.json").write_text('{"name": "p"}\n')
        out = self.tmp / "r" / "visual"
        env = {k: v for k, v in os.environ.items() if k != "NODE_PATH"}
        r = subprocess.run([NODE, str(SCRIPT), "--base", "http://127.0.0.1:9", "--head", "http://127.0.0.1:9",
                            "--out", str(out), "--project-dir", str(proj), "/bad", "/good"],
                           capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {(p["path"], p["width"]): p for p in json.loads((out / "results.json").read_text())["pairs"]}
        for w in (430, 1920):
            bad = got[("/bad", w)]
            self.assertEqual(bad["status"], "unscored")
            self.assertEqual(bad["why"], "base error: page.screenshot: Timeout 30000ms exceeded.; "
                                         "head error: page.screenshot: Timeout 30000ms exceeded.")
            self.assertEqual(got[("/good", w)]["status"], "same")

    def run_stub(self, chrome, **kw):
        proj = self.stub_project(**kw)
        log = self.tmp / "launches.json"
        log.unlink(missing_ok=True)
        env = {k: v for k, v in os.environ.items() if k not in ("NODE_PATH", "SCRUM_CHROME")}
        env["STUB_LAUNCH_LOG"] = str(log)
        if chrome is not None:
            env["SCRUM_CHROME"] = chrome
        r = subprocess.run([NODE, str(SCRIPT), "--base", "http://127.0.0.1:9", "--head", "http://127.0.0.1:9",
                            "--out", str(self.tmp / "r" / "visual"), "--project-dir", str(proj), "/"],
                           capture_output=True, text=True, timeout=60, env=env)
        return r, json.loads(log.read_text())

    def test_missing_playwright_chromium_falls_back_to_scrum_chrome(self):
        r, launches = self.run_stub("/fake/chrome")
        self.assertEqual(launches, [None, {"executablePath": "/fake/chrome"}])
        self.assertIn("STOP_AFTER_LAUNCH", r.stderr)  # got past launch with the fallback browser

    def test_plain_launch_wins_over_scrum_chrome(self):
        r, launches = self.run_stub("/fake/chrome", fail_plain=False)
        self.assertEqual(launches, [None])
        self.assertIn("STOP_AFTER_LAUNCH", r.stderr)

    def test_no_scrum_chrome_launch_failure_exits_1(self):
        for chrome in (None, "", "   "):
            with self.subTest(chrome=chrome):
                r, launches = self.run_stub(chrome)
                self.assertEqual(launches, [None])
                self.assertEqual(r.returncode, 1)
                self.assertIn("no playwright chromium", r.stderr)

    def test_scrum_chrome_launch_failure_exits_1(self):
        r, launches = self.run_stub("/fake/chrome", fail_chrome=True)
        self.assertEqual(launches, [None, {"executablePath": "/fake/chrome"}])
        self.assertEqual(r.returncode, 1)
        self.assertIn("chrome binary broken", r.stderr)

    @staticmethod
    def png_height(path):
        return int.from_bytes(Path(path).read_bytes()[20:24], "big")

    def serve(self, d):
        class Quiet(http.server.SimpleHTTPRequestHandler):
            extensions_map = {"": "text/html"}

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(d)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    unittest.main()
