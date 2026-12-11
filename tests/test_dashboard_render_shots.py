"""Job 2371: open(job) shows a Screens section from GET .../jobs/<id>/render: one row per page path, phone shot before
desktop shot, lazy images linking to the full PNG in a new tab. A job with no render has no section, and opening another
job clears the first job's section."""
import json, shutil, subprocess, unittest

from test_dashboard_play_queued import DASHBOARD


def run(tail):
    """Run tail (async) in node over dashboard.html's esc, enc and Screens code plus open(), with a stub DOM, fetch and
    no-op stand-ins for the other open() helpers. Returns the JSON values tail prints with out(...)."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    lines = "\n".join(l for l in text.splitlines() if l.startswith(("const esc = ", "const enc = ")))
    src = text[text.index("let screensGen = 0;"):text.index("async function openKey(")]
    stubs = """
const els = {}, fetched = [];
const el = id => els[id] ??= {id, dataset: {}, innerHTML: "", textContent: "", open: false, showModal() { this.open = true; }};
const $ = id => el(id);
const jobTitle = j => j.title, tagButton = () => "", renderActions = () => {}, renderDiverged = () => {}, renderBatchEdits = () => {},
  loadRework = () => {}, loadFinalRoutes = () => {}, show = () => {};
let fetchImpl;
const fetch = async (url, opts) => { fetched.push(url); return fetchImpl(url, opts); };
"""
    script = stubs + lines + "\n" + src + "\nconst out = v => console.log(JSON.stringify(v));\n(async () => { " + tail + " })();"
    res = subprocess.run([node, "-e", script], capture_output=True, text=True)
    if res.returncode:
        raise AssertionError(res.stderr)
    return [json.loads(l) for l in res.stdout.splitlines()]

JOB = {"key": "p/300-a", "project": "p q", "id": "300-a", "title": "A", "stage": "build", "files": []}
OTHER = {**JOB, "key": "p/301-b", "id": "301-b"}
DATA = {"round": 2, "shots": [
    {"path": "/", "width": 1920, "file": "home-1920.png"}, {"path": "/", "width": 430, "file": "home-430.png"},
    {"path": "/a<b", "width": 430, "file": "a b-430.png"}]}

SETUP = """
const render = {};
fetchImpl = async url => {
  const m = url.match(/jobs\\/([^/]+)\\/render$/);
  if (!m) return {ok: true, status: 200, text: async () => ""};
  const v = await render[m[1]]();
  return {ok: true, status: 200, json: async () => v, text: async () => ""};
};
"""


class RenderShots(unittest.TestCase):
    def test_section_rows_and_links(self):
        html, url = run(SETUP + f"render['300-a'] = async () => ({json.dumps(DATA)}); open({json.dumps(JOB)});"
                        "await new Promise(r => setTimeout(r, 20)); out(els.screens.innerHTML); out(fetched.filter(u => u.includes('/render')));")
        self.assertIn(">Screens</h3>", html)
        self.assertEqual(html.count("<h4>"), 2)
        self.assertIn("<h4>/a&lt;b</h4>", html)
        base = "api/p/p%20q/jobs/300-a/render/"
        self.assertLess(html.index(base + "home-430.png"), html.index(base + "home-1920.png"), "phone before desktop")
        self.assertIn(f'<a class="phone" href="{base}home-430.png" target="_blank" rel="noopener"><img loading="lazy"', html)
        self.assertIn(f'<a class="desk" href="{base}home-1920.png" target="_blank" rel="noopener"><img loading="lazy"', html)
        self.assertIn(f'href="{base}a%20b-430.png"', html)
        self.assertEqual(url, ["api/p/p%20q/jobs/300-a/render"])

    def test_phone_slot_shows_390_when_no_430(self):
        data = {"round": 1, "shots": [{"path": "/", "width": 1920, "file": "h-1920.png"}, {"path": "/", "width": 390, "file": "h-390.png"}]}
        html, = run(SETUP + f"render['300-a'] = async () => ({json.dumps(data)}); open({json.dumps(JOB)});"
                    "await new Promise(r => setTimeout(r, 20)); out(els.screens.innerHTML);")
        base = "api/p/p%20q/jobs/300-a/render/"
        self.assertIn(f'<a class="phone" href="{base}h-390.png"', html)
        self.assertIn(f'<a class="desk" href="{base}h-1920.png"', html)
        self.assertLess(html.index("h-390.png"), html.index("h-1920.png"))

    def test_absent_without_render_and_cleared_on_next_job(self):
        first, second, third = run(SETUP + f"render['300-a'] = async () => ({json.dumps(DATA)}); render['301-b'] = async () => ({{}});"
                                   f"open({json.dumps(JOB)}); await new Promise(r => setTimeout(r, 20)); out(els.screens.innerHTML);"
                                   f"open({json.dumps(OTHER)}); out(els.screens.innerHTML); await new Promise(r => setTimeout(r, 20)); out(els.screens.innerHTML);")
        self.assertIn("Screens", first)
        self.assertEqual(second, "", "the first job's section clears at once")
        self.assertEqual(third, "")

    def test_slow_older_answer_is_dropped(self):
        html, = run(SETUP + f"let release; render['300-a'] = () => new Promise(r => release = () => r({json.dumps(DATA)}));"
                    f"render['301-b'] = async () => ({{}}); open({json.dumps(JOB)}); open({json.dumps(OTHER)});"
                    "await new Promise(r => setTimeout(r, 20)); release(); await new Promise(r => setTimeout(r, 20)); out(els.screens.innerHTML);")
        self.assertEqual(html, "")


if __name__ == "__main__":
    unittest.main()
