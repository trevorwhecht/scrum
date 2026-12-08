import json, os, shutil, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

import browser_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"  # no test run makes a sound

# Job 2161: the real dashboard in headless Chromium. pageBusy() was true on an untouched page (the volume slider, colour
# picker and free reset inputs the page fills itself), so reloadIfStale never reloaded the tab. api/machine's
# dashboard_stamp is rewritten in the browser (page.route, matching api/machine with or without the ?stamp= query the
# page adds once it has a stamp) so the test can serve a new stamp mid-run. With no bundled
# Chromium the script launches $SCRUM_CHROME, else the system Chrome, as browser_env's probe does.
SCRIPT = r"""
let chromium;
try { ({chromium} = require("playwright")); } catch (e) { console.log(JSON.stringify({skip: "playwright module not found"})); process.exit(0); }
(async () => {
  let browser;
  const fallback = process.env.SCRUM_CHROME ? {executablePath: process.env.SCRUM_CHROME} : {channel: "chrome"};
  try { browser = await chromium.launch().catch(() => chromium.launch(fallback)); } catch (e) { console.log(JSON.stringify({skip: "chromium failed to launch: " + String(e.message).split("\n")[0]})); return; }
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(30000);
    let suffix = "";
    await page.route(/\/api\/machine(\?|$)/, async route => {
      try {  // no If-None-Match, so the server never answers 304 with the old stamp's body left in the browser cache
        const headers = {...route.request().headers()};
        delete headers["if-none-match"];
        const res = await route.fetch({headers}), body = JSON.parse(await res.text());
        if (body && body.dashboard_stamp) body.dashboard_stamp += suffix;
        await route.fulfill({response: res, json: body});
      } catch (e) { await route.abort().catch(() => {}); }
    });
    await page.goto(process.env.DASH_URL);
    const polled = () => page.waitForFunction(() => typeof reloadIfStale === "function" && !!reloadIfStale.loaded);
    const busy = () => page.evaluate(() => pageBusy());
    await polled();
    const out = {fresh: await busy()};
    await page.evaluate(() => document.getElementById("usage").showModal());
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.getElementById("usage").open);
    out.afterUsage = await busy();
    await page.click("#aiBtn");
    await page.click('#aiCats button[data-cat="commands"]');
    await page.click("#aiList button[data-id]");
    await page.waitForSelector("#aiText");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.getElementById("aiSettings").open);
    out.afterAi = await busy();
    const loaded = page.waitForEvent("load", {timeout: 15000}).then(() => true, () => false);
    suffix = "-new";
    out.reloaded = await loaded;
    if (!out.reloaded) { console.log(JSON.stringify(out)); return; }
    await polled();
    out.afterReload = await busy();
    await page.click("#backlogBtn");
    await page.click("#blAdd textarea");
    await page.keyboard.type("a draft");
    await page.evaluate(() => document.activeElement.blur());
    out.typedOpen = await busy();
    await page.evaluate(() => document.getElementById("backlog").close());
    out.typedClosed = await busy();
    await page.evaluate(() => document.getElementById("blAdd").reset());  // the draft cleared: no longer holds the reload
    out.afterReset = await busy();
    console.log(JSON.stringify(out));
    await page.unrouteAll({behavior: "ignoreErrors"});
  } finally { await browser.close(); }
})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });
"""


class ReloadBrowserTest(unittest.TestCase):
    def setUp(self):
        self.node = shutil.which("node")
        if not self.node:
            raise unittest.SkipTest("node not on PATH")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(os.path.realpath(self.tmp.name)) / "home"
        user, managed = home / ".claude", Path(self.tmp.name) / "managed"
        for d in (user / "commands", managed):
            d.mkdir(parents=True)
        (user / "commands" / "c.md").write_text("user c")
        (home / ".claude.json").write_text("{}")
        repo = Path(self.tmp.name) / "repo"  # one project, so the backlog dialog shows its add form
        (repo / "scrum").mkdir(parents=True)
        (repo / "scrum" / "backlog.md").write_text("# Backlog\n")
        registry = Path(self.tmp.name) / "projects.json"
        registry.write_text(json.dumps([str(repo)]))
        patcher = mock.patch.dict(os.environ, CLAUDE_HOME=str(user), CLAUDE_MANAGED_DIR=str(managed), SCRUM_REGISTRY=str(registry),
                                  SCRUM_COOLDOWN=str(Path(self.tmp.name) / "no-cooldown"))
        patcher.start()
        self.addCleanup(patcher.stop)
        import serve  # noqa: E402
        self.server = serve.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_untouched_page_is_idle_and_reloads_on_a_new_stamp_but_typed_text_holds_it(self):
        env = dict(os.environ, DASH_URL=f"http://127.0.0.1:{self.server.server_address[1]}/dashboard.html")
        got = browser_env.run(self, self.node, SCRIPT, env)
        self.assertEqual(got, {"fresh": False, "afterUsage": False, "afterAi": False, "reloaded": True,
                               "afterReload": False, "typedOpen": True, "typedClosed": True,
                               "afterReset": False})


if __name__ == "__main__":
    unittest.main()
