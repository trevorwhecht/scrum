import json, os, re, shutil, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

import browser_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"  # no test run makes a sound

PROJECT = "urgency-repo"
BACKLOG = "# Backlog\n- [ ] Old first\n- [ ] Old second {p:4}\n"

# Drives the real dashboard in headless Chromium against a real serve.py: the Backlog add form's Urgency select.
SCRIPT = r"""
let chromium;
try { ({chromium} = require("playwright")); } catch (e) { console.log(JSON.stringify({skip: "playwright module not found"})); process.exit(0); }
(async () => {
  let browser;
  try { browser = await chromium.launch(); }
  catch (e) {
    try { browser = await chromium.launch({channel: "chrome"}); }
    catch (e2) { console.log(JSON.stringify({skip: "chromium failed to launch: " + String(e.message).split("\n")[0]})); return; }
  }
  try {
    const page = await browser.newPage({viewport: {width: +process.env.WIDTH, height: 844}});
    const posts = [];
    page.on("request", r => { if (r.method() === "POST" && r.url().endsWith("/backlog")) posts.push(JSON.parse(r.postData())); });
    await page.goto(process.env.DASH_URL);
    await page.waitForSelector(".card[data-key]");
    await page.$eval("#backlogBtn", b => b.click());
    await page.waitForSelector("#blList li[data-i]");
    const sel = "#blAdd select[name=urgency]";
    const got = {};
    got.layout = await page.evaluate(() => {
      const form = document.getElementById("blAdd"), fr = form.getBoundingClientRect(), u = form.urgency;
      return {options: [...u.options].map(o => [o.value, o.textContent]), value: u.value, label: u.getAttribute("aria-label"),
              before: !!(u.compareDocumentPosition(form.points) & 4),
              tops: [...form.children].map(c => Math.round(c.getBoundingClientRect().top)),
              inside: [...form.children].every(c => { const r = c.getBoundingClientRect(); return r.left >= fr.left - 0.5 && r.right <= fr.right + 0.5; }),
              formScroll: form.scrollWidth, formClient: form.clientWidth,
              docScroll: document.documentElement.scrollWidth, docClient: document.documentElement.clientWidth,
              height: u.getBoundingClientRect().height, width: u.getBoundingClientRect().width, font: getComputedStyle(u).fontSize};
    });
    // A pick that was never submitted does not survive closing and reopening the dialog.
    await page.selectOption(sel, "now");
    await page.click("#backlog .close");
    await page.$eval("#backlogBtn", b => b.click());
    got.reopened = await page.$eval(sel, u => u.value);
    await page.selectOption(sel, "next");
    await page.fill("#blAdd textarea[name=text]", "Jump the queue");
    await page.click("#blAdd button[type=submit]");
    await page.waitForFunction(() => document.querySelector("#blAdd textarea[name=text]").value === "");
    await page.waitForFunction(() => document.querySelector("#blList li[data-i] textarea")?.value === "Jump the queue");
    got.afterNext = await page.evaluate(() => ({first: document.querySelector("#blList li[data-i] textarea").value,
      urgency: document.getElementById("blAdd").urgency.value, open: document.getElementById("backlog").open,
      blError: document.getElementById("blError").textContent}));
    await page.selectOption(sel, "now");
    await page.fill("#blAdd textarea[name=text]", "Start this now");
    await page.click("#blAdd button[type=submit]");
    await page.waitForFunction(() => !document.getElementById("backlog").open);
    got.afterNow = {blError: await page.$eval("#blError", e => e.textContent)};
    got.posts = posts;
    console.log(JSON.stringify(got));
  } finally { await browser.close(); }
})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });
"""


# Job 3168: a direct Now add shows its result below the form, which the next add, a reopen and a project change clear.
SAY_SCRIPT = r"""
let chromium;
try { ({chromium} = require("playwright")); } catch (e) { console.log(JSON.stringify({skip: "playwright module not found"})); process.exit(0); }
(async () => {
  let browser;
  try { browser = await chromium.launch(); }
  catch (e) {
    try { browser = await chromium.launch({channel: "chrome"}); }
    catch (e2) { console.log(JSON.stringify({skip: "chromium failed to launch: " + String(e.message).split("\n")[0]})); return; }
  }
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    page.setDefaultTimeout(60000);
    let gate = null;
    await page.route("**/backlog", async route => { if (route.request().method() === "POST" && gate) await gate; await route.continue(); });
    await page.goto(process.env.DASH_URL);
    await page.waitForSelector(".card[data-key]");
    const open = async () => { await page.$eval("#backlogBtn", b => b.click()); await page.waitForSelector("#blAdd textarea[name=text]"); };
    const say = () => page.$eval("#blSay", s => s.textContent);
    const idle = () => page.waitForFunction(() => !document.querySelector("#blAdd button[type=submit]").hasAttribute("aria-busy"));
    const submit = async () => {
      await page.selectOption("#blAdd select[name=urgency]", "now");
      await page.fill("#blAdd textarea[name=text]", "print ink label black");
      await page.click("#blAdd button[type=submit]");
    };
    const direct = async () => { await submit(); await page.waitForFunction(() => document.getElementById("blSay").textContent !== ""); await idle(); };
    const held = () => { let release; gate = new Promise(r => release = r); return () => { gate = null; release(); }; };
    const got = {};
    await open();
    await page.selectOption("#blProject", process.env.FIRST);
    await direct();
    got.shown = await page.evaluate(() => { const s = document.getElementById("blSay"), f = document.getElementById("blAdd");
      return {say: s.textContent, open: document.getElementById("backlog").open, text: f.text.value,
              below: s.getBoundingClientRect().top >= f.getBoundingClientRect().bottom, fits: s.scrollWidth <= s.clientWidth,
              docFits: document.documentElement.scrollWidth <= document.documentElement.clientWidth}; });
    let release = held();
    await submit();
    got.nextAdd = await say();
    release(); await idle();
    await page.click("#backlog .close"); await open();
    got.reopened = await say();
    await direct();
    await page.selectOption("#blProject", process.env.SECOND);
    got.otherProject = await say();
    await page.selectOption("#blProject", process.env.FIRST);
    release = held();
    await submit();
    await page.selectOption("#blProject", process.env.SECOND);
    release(); await idle();
    got.lateReply = await say();
    console.log(JSON.stringify(got));
  } finally { await browser.close(); }
})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });
"""


class DashboardBacklogUrgencyBrowserTest(unittest.TestCase):
    def setUp(self):
        self.node = shutil.which("node")
        if not self.node:
            raise unittest.SkipTest("node not on PATH")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(os.path.realpath(self.tmp.name)) / "home"
        user, managed, self.repo = home / ".claude", Path(self.tmp.name) / "managed", home / PROJECT
        for d in (user, managed, self.repo / "scrum" / "jobs" / "001-done"):
            d.mkdir(parents=True)
        (home / ".claude.json").write_text("{}")
        (self.repo / "scrum" / "backlog.md").write_text(BACKLOG)
        (self.repo / "scrum" / "board.json").write_text(json.dumps({"jobs": [
            {"id": "001-done", "title": "Done", "stage": "done", "files": []}]}))
        registry = Path(self.tmp.name) / "projects.json"
        registry.write_text(json.dumps([str(self.repo)]))
        patcher = mock.patch.dict(os.environ, CLAUDE_HOME=str(user), CLAUDE_MANAGED_DIR=str(managed), SCRUM_REGISTRY=str(registry),
                                  SCRUM_SIZE_JEV=os.devnull)  # job 3168: the now add sorts with no live Jev call
        patcher.start()
        self.addCleanup(patcher.stop)
        import serve  # noqa: E402
        for name, value in (("estimate", None), ("spawn", None)):
            p = mock.patch.object(serve, name, return_value=value)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        status = mock.patch.object(serve.route, "status", return_value={"codex": {"5h": 1, "weekly": 1},
                                                                         "claude_exhausted_until": None})
        status.start()
        self.addCleanup(status.stop)
        self.server = serve.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def browse(self, width):
        env = dict(os.environ, WIDTH=str(width), DASH_URL=f"http://127.0.0.1:{self.server.server_address[1]}/dashboard.html")
        got = browser_env.run(self, self.node, SCRIPT, env)
        self.assertNotIn("error", got, got)
        return got

    def check(self, got):
        lay = got["layout"]
        self.assertEqual(lay["options"], [["later", "Later"], ["next", "Next"], ["now", "Now"]], got)
        self.assertEqual((lay["value"], lay["label"], lay["before"]), ("later", "Urgency", True), got)
        self.assertEqual(got["reopened"], "later", got)
        self.assertEqual(got["afterNext"], {"first": "Jump the queue", "urgency": "later", "open": True, "blError": ""}, got)
        self.assertEqual(got["afterNow"], {"blError": ""}, got)
        self.assertEqual(got["posts"], [{"op": "add", "text": "Jump the queue", "urgency": "next"},
                                        {"op": "add", "text": "Start this now", "urgency": "now", "cooldown_bypass": True}], got)
        scrum = self.repo / "scrum"
        text, tags = re.subn(r" \{#[a-z0-9]{4}\}", "", re.sub(r" \{on:\d{4}-\d{2}-\d{2}\}", "", (scrum / "backlog.md").read_text()))
        self.assertEqual(tags, 1, text)  # the random id tag is present; only its value is ignored
        self.assertEqual(text, "# Backlog\n- [ ] Jump the queue {p:5} {by:t}\n" + BACKLOG[len("# Backlog\n"):])
        job = json.loads((scrum / "board.json").read_text())["jobs"][-1]
        self.assertEqual((job["title"], job["stage"]), ("Start this now", "spec"), got)
        self.assertEqual((scrum / "jobs" / job["id"] / "feature.md").read_text(), "Start this now\nSize: build\n")
        self.assertEqual(self.spawn.call_args.args[2:], (job["id"], "start", f"/trevskills-scrum start {job['id']}"))
        self.assertIn(self.repo.name, self.spawn.call_args.args[0])
        self.assertTrue(self.estimate.called)  # Next with no points still gets the estimate
        self.assertTrue(lay["inside"], got)
        self.assertLessEqual(lay["formScroll"], lay["formClient"], got)
        self.assertLessEqual(lay["docScroll"], lay["docClient"], got)
        self.assertEqual(len(set(lay["tops"])), 1, got)  # urgency, points, input and + on one row
        return lay

    def test_urgency_desktop(self):
        self.check(self.browse(1440))

    def test_urgency_390px(self):
        lay = self.check(self.browse(390))
        self.assertGreaterEqual(lay["height"], 44, lay)
        self.assertGreaterEqual(lay["width"], 44, lay)
        self.assertEqual(lay["font"], "16px", lay)

    def test_direct_result_shows_and_clears(self):
        other = self.repo.parent / "other-repo"
        (other / "scrum" / "jobs").mkdir(parents=True)
        (other / "scrum" / "backlog.md").write_text("# Backlog\n")
        Path(os.environ["SCRUM_REGISTRY"]).write_text(json.dumps([str(self.repo), str(other)]))
        registry = Path(self.tmp.name) / "direct.json"
        registry.write_text(json.dumps([{"name": "label", "patterns": ["print ink label black"], "timeout": 15,
                                         "command": ["{python}", "-c", "print('black label sent ' + 'x' * 120)"]}]))
        env = dict(os.environ, DASH_URL=f"http://127.0.0.1:{self.server.server_address[1]}/dashboard.html",
                   FIRST=PROJECT, SECOND="other-repo")
        with mock.patch.dict(os.environ, SCRUM_DIRECT_TASKS=str(registry)):
            got = browser_env.run(self, self.node, SAY_SCRIPT, env)
        self.assertNotIn("error", got, got)
        self.assertEqual(got["shown"], {"say": "black label sent " + "x" * 120, "open": True, "text": "", "below": True,
                                        "fits": True, "docFits": True}, got)
        self.assertEqual((got["nextAdd"], got["reopened"], got["otherProject"], got["lateReply"]), ("", "", "", ""), got)
        self.spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
