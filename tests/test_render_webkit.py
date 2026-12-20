"""skills/trevskills-scrum/render-webkit.mjs: the WebKit iPhone 15 Pro Max shot beside render.py's Chrome shots (job 2373)."""
import functools, http.server, json, os, shutil, struct, subprocess, tempfile, threading, unittest
from pathlib import Path

import browser_env

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum" / "render-webkit.mjs"
NODE = shutil.which("node")
PAGE = "<!doctype html><title>t</title><meta name='viewport' content='width=device-width, initial-scale=1'><body style='margin:0'><h1>hello</h1></body>"


def playwright_dir():
    for root in browser_env.FALLBACK_ROOTS:
        if (Path(root) / "playwright").is_dir():
            return Path(root)
    return None


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipUnless(NODE, "node not on PATH")
class RenderWebkitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = self.tmp / "render"
        self.out.mkdir()
        (self.tmp / "site").mkdir()
        (self.tmp / "site" / "index.html").write_text(PAGE)
        handler = functools.partial(Quiet, directory=str(self.tmp / "site"))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def project(self, with_playwright):
        proj = self.tmp / "proj"
        proj.mkdir(exist_ok=True)
        (proj / "package.json").write_text('{"name": "p"}\n')
        root = playwright_dir()
        if with_playwright and root and not (proj / "node_modules").exists():
            (proj / "node_modules").symlink_to(root, target_is_directory=True)
        return proj

    def run_script(self, proj, *paths, extra=(), timeout=120, registry=None):
        env = {k: v for k, v in os.environ.items() if k != "NODE_PATH"}
        reg = self.tmp / "registry.json"
        reg.write_text(json.dumps(registry or []))
        env["SCRUM_REGISTRY"] = str(reg)
        return subprocess.run([NODE, str(SCRIPT), "--url", self.url, "--out", str(self.out), "--project-dir", str(proj),
                               *extra, *paths], capture_output=True, text=True, timeout=timeout, env=env)

    def manifest(self):
        return json.loads((self.out / "manifest.json").read_text())

    def need_webkit(self):
        if not playwright_dir():
            self.skipTest("no Playwright found")
        r = self.run_script(self.project(True), "/")
        self.assertEqual(r.returncode, 0, r.stderr)
        if "skipped" in self.manifest()["webkit"]:
            self.skipTest(self.manifest()["webkit"]["skipped"])
        shutil.rmtree(self.out)
        self.out.mkdir()

    def test_no_webkit_skips(self):
        r = self.run_script(self.project(False), "/")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("npx playwright install webkit", self.manifest()["webkit"]["skipped"])
        self.assertEqual(list(self.out.glob("*.png")), [])

    def test_registered_project_supplies_playwright(self):
        if not playwright_dir():
            self.skipTest("no Playwright found")
        bare = self.project(False)
        donor = self.tmp / "donor"
        donor.mkdir()
        (donor / "package.json").write_text('{"name": "d"}\n')
        (donor / "node_modules").symlink_to(playwright_dir(), target_is_directory=True)
        empty = self.tmp / "empty"
        empty.mkdir()
        r = self.run_script(bare, "/", registry=[str(empty), str(donor)])
        self.assertEqual(r.returncode, 0, r.stderr)
        webkit = self.manifest()["webkit"]
        self.assertNotIn("not installed", webkit.get("skipped", ""))  # webkit itself may be missing on this Mac
        if "skipped" not in webkit:
            self.assertEqual(webkit["pages"], [{"path": "/", "shot": "root-430-webkit.png", "status": "ok"}])

    def test_usage_error_exits_2(self):
        r = subprocess.run([NODE, str(SCRIPT), "--url", self.url], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage: node render-webkit.mjs --url <url>", r.stderr)

    def test_shot_is_860_wide(self):
        self.need_webkit()
        r = self.run_script(self.project(True), "/")
        self.assertEqual(r.returncode, 0, r.stderr)
        png = (self.out / "root-430-webkit.png").read_bytes()
        self.assertEqual(struct.unpack(">I", png[16:20])[0], 860)
        self.assertEqual(self.manifest()["webkit"]["pages"],
                         [{"path": "/", "shot": "root-430-webkit.png", "status": "ok"}])

    def test_manifest_keeps_render_entries(self):
        self.need_webkit()
        before = {"pages": [{"path": "/", "status": "ok", "shots": ["root-430.png"]}], "n": 3}
        (self.out / "manifest.json").write_text(json.dumps(before))
        (self.out / "console.log").write_text("keep me")
        r = self.run_script(self.project(True), "/")
        self.assertEqual(r.returncode, 0, r.stderr)
        after = self.manifest()
        self.assertEqual(after.pop("webkit")["pages"][0]["status"], "ok")
        self.assertEqual(json.dumps(after), json.dumps(before))
        self.assertEqual((self.out / "console.log").read_text(), "keep me")

    def test_failed_page_never_fails_round(self):
        self.need_webkit()
        r = self.run_script(self.project(True), "/missing", "/")
        self.assertEqual(r.returncode, 0, r.stderr)
        pages = {p["path"]: p for p in self.manifest()["webkit"]["pages"]}
        self.assertNotEqual(pages["/missing"]["status"], "ok")
        self.assertEqual(pages["/"]["status"], "ok")
        self.assertTrue((self.out / "root-430-webkit.png").is_file())
        self.assertFalse((self.out / "missing-430-webkit.png").exists())


if __name__ == "__main__":
    unittest.main()
