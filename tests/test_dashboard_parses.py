import re, shutil, subprocess, tempfile, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"
SCRIPT_RE = re.compile(r"<script([^>]*)>(.*?)</script>", re.S)


class DashboardParsesTest(unittest.TestCase):
    def test_inline_scripts_parse(self):
        node = shutil.which("node")
        if node is None:
            raise unittest.SkipTest("node not on PATH")
        checked = 0
        for n, (attrs, body) in enumerate(SCRIPT_RE.findall(DASHBOARD.read_text())):
            if "src=" in attrs:
                continue
            kind = re.search(r'type="([^"]*)"', attrs)
            if kind and kind.group(1) not in ("module", "text/javascript"):
                continue
            ext = ".mjs" if kind and kind.group(1) == "module" else ".js"
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"script{n}{ext}"
                path.write_text(body)
                run = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, f"inline script {n} does not parse:\n{run.stderr}")
            checked += 1
        self.assertGreater(checked, 0, "no inline script found")


if __name__ == "__main__":
    unittest.main()
