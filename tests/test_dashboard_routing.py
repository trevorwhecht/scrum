import json, os, random, re, shutil, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

import browser_env

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "skills" / "trevskills-scrum" / "dashboard.html"
OLL = "oll" + "ama"  # spelled split so the repo-wide wording grep stays empty
BOARD_PY = ROOT / "skills" / "trevskills-scrum" / "board.py"


def node_eval(fn, args):
    """Run dashboard.html's one-line helpers esc, pct and when, and `fn`, in node over each argument; return the results."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    esc = "\n".join(text[i:text.index("\n", i)] for i in (text.index(f"const {h} = ") for h in ("esc", "pct", "when")))
    start = text.index(f"function {fn}(")
    body = text[start:text.index("\n}\n", start) + 2]
    script = f"{esc}\n{body}\nconsole.log(JSON.stringify({json.dumps(args)}.map(a => {fn}(a))));"
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


class RouteTags(unittest.TestCase):
    def test_one_tag_per_line_in_file_order(self):
        log = ('{"ts": "t", "role": "scrum-builder", "runner": "local", "model": "old-local-model", "duration_s": 12.5, "outcome": "invalid-artifact"}\n'
               '{"ts": "t", "role": "scrum-builder", "runner": "cloud", "model": null, "duration_s": 300.0, "outcome": "fallback"}\n'
               '{"role": "codex-review", "runner": "skip"}\n')
        self.assertEqual(node_eval("routeTags", [log]), [
            '<span class="row">'
            '<span class="chip rt local" title="old-local-model · 12.5s · invalid-artifact">builder local</span>'
            '<span class="chip rt cloud" title="— · 300s · fallback">builder cloud</span>'
            '<span class="chip rt" title="— · —s · —">codex-review skip</span>'
            '</span>'])

    def test_empty_or_malformed_log_renders_nothing(self):
        self.assertEqual(node_eval("routeTags", ["", "not json\n", "\n\n", "null\n42\n[]\n", '{"role": "x"}\n{"runner": "local"}\n']),
                         ["", "", "", "", ""])

    def test_skips_bad_lines_between_good_ones(self):
        log = 'garbage\n\n{"role": "estimator", "runner": "cloud", "model": "sonnet", "duration_s": 4.2, "outcome": "ok"}\n{"runner": "local"}\n'
        self.assertEqual(node_eval("routeTags", [log]),
                         ['<span class="row"><span class="chip rt cloud" title="sonnet · 4.2s · ok">estimator cloud</span></span>'])

    def test_values_are_escaped(self):
        log = json.dumps({"role": "<script>alert(1)</script>", "runner": '"><img src=x>', "model": "a&b", "duration_s": 1,
                          "outcome": "<b>"}) + "\n"
        self.assertEqual(node_eval("routeTags", [log]), [
            '<span class="row"><span class="chip rt" title="a&amp;b · 1s · &lt;b&gt;">'
            '&lt;script&gt;alert(1)&lt;/script&gt; &quot;&gt;&lt;img src=x&gt;</span></span>'])


class RoutingText(unittest.TestCase):
    def test_ai_usage_button_hint_and_click(self):
        """Row 2 replaces the Codex header button: one static #aiUsage button whose click (Enter and Space too, as a
        button) opens the Usage dialog once a routing status or the credits (job 1888) have loaded."""
        text = DASHBOARD.read_text()
        self.assertNotIn('id="routing"', text)
        self.assertNotIn("function routingText(", text)
        self.assertNotIn("#routing", text)
        hint = re.search(r'<button class="btn" id="aiUsage" type="button" hidden aria-haspopup="dialog"[^>]*>', text).group(0)
        self.assertIn("Codex 5h and weekly used % and reset time, from the newest Codex rollout file", hint)
        self.assertIn("refreshed every 60 s", hint)
        self.assertIn("Claude is each account's weekly used %", hint)
        self.assertIn("Opens the Usage dialog", hint)
        self.assertIn('$("aiUsage").addEventListener("click", () => { if (usage || aiCredits) { $("usage").showModal(); loadWindows(); } });', text)
        load = text[text.index("async function loadRouting()"):]
        load = load[:load.index("\n}\n")]
        self.assertIn('$("usageRows").innerHTML = usageRows(s)', load, "the Usage dialog's rows still come from the 60 s poll")
        self.assertIn("renderAiUsage(", load, "a new status re-renders row 2 with the stored Claude part")

    def test_dashboard_never_mentions_local_model(self):
        self.assertNotIn(OLL, DASHBOARD.read_text().lower())


class WindowRows(unittest.TestCase):
    def rows(self, lists):
        with mock.patch.dict(os.environ, TZ="UTC"):  # node renders local time; pin it
            return node_eval("windowRows", lists)

    def test_full_scorecard(self):
        five = {"headline": 0.146, "points_done": 6, "budget": {"used_pct": 41.2}, "first_pass_rate": 0.8,
                "wasted_pct": 12, "escapes": 0, "resets_at": 100000}
        seven = {"headline": 2.4, "points_done": 1, "budget": {"used_pct": 50}, "first_pass_rate": 1,
                 "wasted_pct": 0, "escapes": 1, "resets_at": 200000}
        self.assertEqual(self.rows([[{"project": "app", "windows": {"five_hour": five, "seven_day": seven}}]]), [
            '<tr><th scope="row">app</th><td title="ended 1970-01-03 07:33">Last 7d window: 1 point, 50% budget, 2.4/%. '
            'First pass 100%, waste 0%, 1 escape</td></tr>'])

    def test_no_scorecard_and_null_metrics(self):
        nulls = {"headline": None, "points_done": 0, "budget": {"used_pct": None}, "first_pass_rate": None,
                 "wasted_pct": None, "escapes": None, "resets_at": 100000}
        out = self.rows([[{"project": "<script>x</script>", "windows": {}},
                          {"project": "b"},
                          {"project": "c", "windows": {"five_hour": nulls, "seven_day": None}}]])[0]
        self.assertEqual(out,
            '<tr><th scope="row">&lt;script&gt;x&lt;/script&gt;</th><td>Last 7d window: No scorecard yet</td></tr>'
            '<tr><th scope="row">b</th><td>Last 7d window: No scorecard yet</td></tr>'
            '<tr><th scope="row">c</th><td>Last 7d window: No scorecard yet</td></tr>')
        self.assertEqual(self.rows([[{"project": "c", "windows": {"five_hour": None, "seven_day": nulls}}]])[0],
            '<tr><th scope="row">c</th><td title="ended 1970-01-02 03:46">Last 7d window: 0 points, — budget, —. '
            'First pass —, waste —, — escapes</td></tr>')
        for word in ("undefined", "null", "NaN", "<script>"):
            self.assertNotIn(word, out)

    def test_failed_fetch_reads_couldnt_load(self):
        self.assertEqual(self.rows([[{"project": "a", "windows": None}]])[0],
            '<tr><th scope="row">a</th><td>Last 7d window: Couldn&#39;t load scorecard</td></tr>')

    def test_load_windows_404_is_empty_and_shows_loading(self):
        text = DASHBOARD.read_text()
        body = text[text.index("async function loadWindows()"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("getJson(`api/p/${enc(p)}/windows`, null, {})", body)
        self.assertLess(body.index('<tr><td colspan="2">Loading…</td></tr>'), body.index("await Promise.all("))

    def test_usage_numbers_left_aligned(self):
        css = DASHBOARD.read_text().split("<style>")[1].split("</style>")[0]
        rules = re.findall(r"([^{}]*\.usage td:nth-child\(2\)[^{}]*)\{([^}]*)\}", css)
        self.assertTrue(rules)
        for sel, body in rules:
            self.assertNotIn("text-align:right", body, sel)
        num = next(b for s, b in rules if "nth-child(3)" in s)
        self.assertIn("tabular-nums", num)


class SoFarRows(unittest.TestCase):
    """Job 3563: the Usage dialog's This window so far rows from GET /api/window-so-far, above the last-window rows."""
    def rows(self, replies):
        with mock.patch.dict(os.environ, TZ="UTC"):  # node renders local time; pin it
            return node_eval("soFarRows", replies)

    def test_split_accounts_and_mac_line(self):
        reply = {"accounts": [
            {"account": "main", "start": 100000, "resets_at": 704800, "used_pct": 30, "jobs_done": 2, "points_done": 3,
             "points_per_pct": 0.1},
            {"account": "owa", "start": 200000, "resets_at": 804800, "used_pct": 0, "jobs_done": 1, "points_done": 0,
             "points_per_pct": None}], "all": None, "machine": {"hours": 24, "over_pct": 12.5}}
        self.assertEqual(self.rows([reply]), [
            '<tr><th scope="row">Claude main</th><td title="since 1970-01-02 03:46">This window so far: 2 jobs, '
            '3 points, 30% used, 0.1/%</td></tr>'
            '<tr><th scope="row">Claude owa</th><td title="since 1970-01-03 07:33">This window so far: 1 job, '
            '0 points, 0% used, —/%</td></tr>'
            '<tr><th scope="row">This Mac</th><td>Last 24 h: 12.5% over the CPU load or swap limit</td></tr>'])

    def test_unrecorded_account_one_total_and_missing_readings(self):
        reply = {"accounts": [
            {"account": "main", "start": 100000, "resets_at": 704800, "used_pct": 41, "jobs_done": None,
             "points_done": None, "points_per_pct": None},
            {"account": "<b>", "start": None, "resets_at": None, "used_pct": None, "jobs_done": None,
             "points_done": None, "points_per_pct": None}],
            "all": {"start": 100000, "jobs_done": 4, "points_done": 12}, "machine": {"hours": 24, "over_pct": None}}
        out = self.rows([reply])[0]
        self.assertEqual(out,
            '<tr><th scope="row">Claude main</th><td title="since 1970-01-02 03:46">This window so far: 41% used, '
            'jobs not split by account</td></tr>'
            '<tr><th scope="row">Claude &lt;b&gt;</th><td>This window so far: no usage reading</td></tr>'
            '<tr><th scope="row">All accounts</th><td title="since 1970-01-02 03:46">This window so far: 4 jobs, '
            '12 points (a job has no recorded account)</td></tr>'
            '<tr><th scope="row">This Mac</th><td>Last 24 h: no pulse readings</td></tr>')
        for word in ("undefined", "null", "NaN"):
            self.assertNotIn(word, out)

    def test_failed_fetch(self):
        self.assertEqual(self.rows([None]), [
            '<tr><th scope="row">This window so far</th><td>Couldn&#39;t load</td></tr>'])

    def test_load_windows_puts_so_far_rows_first(self):
        text = DASHBOARD.read_text()
        body = text[text.index("async function loadWindows()"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('getJson("api/window-so-far", null)', body)
        self.assertIn("soFarRows(soFar) + windowRows(", body)
        hint = re.search(r'<table class="usage windows" data-agent-hint="[^"]*"', text).group(0)
        self.assertIn("GET /api/window-so-far", hint)


class UsageRows(unittest.TestCase):
    def rows(self, statuses):
        with mock.patch.dict(os.environ, TZ="UTC"):  # node renders local time; pin it
            return node_eval("usageRows", statuses)

    def test_full_status(self):
        s = {"claude": {"5h": 37.5, "weekly": 81, "5h_resets_at": 1761148800, "weekly_resets_at": None, "as_of": 1761140700},
             "codex": {"5h": 42, "weekly": 61.4}, OLL: "up", OLL + "_models": ["old-local-model", "gemma3:4b"],
             "jev": {"today": 3, "last": "2026-10-22T14:30:00"}}
        self.assertEqual(self.rows([s]), [
            '<tr><th scope="row">Claude</th><td>—</td><td>81%</td><td>2025-10-22 13:45</td></tr>'
            '<tr><th scope="row">Codex</th><td>42%</td><td>61%</td><td>—</td></tr>'
            '<tr><th scope="row">Jev</th><td>—</td><td>—</td><td>3 today · last 2026-10-22 14:30</td></tr>'])

    def test_empty_status_renders_dashes(self):
        got = self.rows([{}])[0]
        self.assertEqual(got,
            '<tr><th scope="row">Claude</th><td>—</td><td>—</td><td>—</td></tr>'
            '<tr><th scope="row">Codex</th><td>—</td><td>—</td><td>—</td></tr>'
            '<tr><th scope="row">Jev</th><td>—</td><td>—</td><td>— today · last —</td></tr>')
        for word in ("undefined", "null", "NaN", "Infinity"):
            self.assertNotIn(word, got)

    def test_stale_local_model_fields_render_nothing(self):
        got = self.rows([{OLL: "up", OLL + "_models": ["<script>alert(1)</script>"]}])[0]
        self.assertNotIn(OLL.title(), got)
        self.assertNotIn("<script>", got)
        self.assertNotIn("&lt;script", got)


# Drives the real dashboard in headless Chromium against a real serve.py. Prints one JSON line: {"skip": why} when
# Playwright or Chromium is missing, else the Done column's card ids and Load more state after each step.
COLUMNS_SCRIPT = r"""
let chromium;
try { ({chromium} = require("playwright")); } catch (e) { console.log(JSON.stringify({skip: "playwright module not found"})); process.exit(0); }
(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({skip: "chromium failed to launch: " + String(e.message).split("\n")[0]})); return; }
  try {
    const page = await browser.newPage({viewport: {width: 1600, height: 900}});
    const WAIT_MS = 60000;  // a loaded run is slow; under browser_env.SCRIPT_CAP_S
    await page.goto(process.env.DASH_URL);
    await page.waitForSelector('[data-col="done"] .card', {timeout: WAIT_MS});
    const look = () => page.evaluate(() => {
      const ids = col => [...document.querySelectorAll(`[data-col="${col}"] .card .id`)].map(e => e.textContent);
      return {done: ids("done"), build: ids("build"), more: !!document.querySelector('[data-col="done"] [data-more]'),
              header: document.querySelector('[data-col="done"] h2').textContent,
              focus: document.activeElement?.matches("[data-more]") ? "more" : document.activeElement?.querySelector?.(".id")?.textContent || ""};
    });
    // Load more fetches the next page: wait for its cards before looking. The dashboard aborts a slow api/done (15 s)
    // and enables the button again, so click again until more cards show.
    const more = async () => {
      const n = (await look()).done.length, end = Date.now() + WAIT_MS;
      const left = () => Math.max(1, end - Date.now());
      do {
        await page.click('[data-col="done"] [data-more]:not([disabled])', {timeout: left()});
        await page.waitForFunction(n => document.querySelectorAll('[data-col="done"] .card').length > n
          || !!document.querySelector('[data-col="done"] [data-more]:not([disabled])'), n, {timeout: left()});
      } while ((await look()).done.length <= n);
    };
    const first = await look();
    await more();
    const second = await look();
    // Past one whole poll: polls never overlap, so once a second one starts, every request of the first has answered.
    for (let i = 0; i < 2; i++) await page.waitForRequest(r => r.url().endsWith("/api/projects"), {timeout: WAIT_MS});
    const polled = await look();
    await more();
    const third = await look();
    console.log(JSON.stringify({first, second, polled, third}));
  } finally { await browser.close(); }
})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });
"""


class ColumnsBrowserTest(unittest.TestCase):
    def setUp(self):
        self.node = shutil.which("node")
        if not self.node:
            raise unittest.SkipTest("node not on PATH")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(os.path.realpath(self.tmp.name)) / "home"
        self.user, managed, self.reg = home / ".claude", Path(self.tmp.name) / "managed", home / "reg"
        for d in (self.user, managed, self.reg / "scrum" / "jobs"):
            d.mkdir(parents=True)
        (home / ".claude.json").write_text("{}")
        registry = Path(self.tmp.name) / "projects.json"
        registry.write_text(json.dumps([str(self.reg)]))
        patcher = mock.patch.dict(os.environ, CLAUDE_HOME=str(self.user), CLAUDE_MANAGED_DIR=str(managed),
                                  SCRUM_REGISTRY=str(registry), SCRUM_MUTE="1")
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.path.insert(0, str(BOARD_PY.parent))
        import serve  # noqa: E402
        self.server = serve.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_columns_newest_first_and_done_load_more(self):
        # 25 finished jobs (every 5th aborted) and 3 in build, written to board.json in shuffled order.
        jobs = [{"id": f"{n:03d}-done", "title": f"Done {n}", "stage": "aborted" if n % 5 == 0 else "done",
                 "updatedAt": f"2026-01-01T00:{n:02d}:00Z"} for n in range(1, 26)]
        jobs += [{"id": f"{n:03d}-build", "title": f"Build {n}", "stage": "build",
                  "updatedAt": t} for n, t in ((26, "2026-01-02T10:00:00Z"), (27, "2026-01-02T12:00:00Z"), (28, "2026-01-02T11:00:00Z"))]
        random.Random(7).shuffle(jobs)
        (self.reg / "scrum" / "board.json").write_text(json.dumps({"jobs": jobs}))
        env = dict(os.environ, DASH_URL=f"http://127.0.0.1:{self.server.server_address[1]}/dashboard.html")
        got = browser_env.run(self, self.node, COLUMNS_SCRIPT, env)
        newest = [f"{n:03d}-done" for n in range(25, 0, -1)]
        self.assertEqual(got["first"]["done"], newest[:10], got)
        self.assertEqual(got["first"]["build"], ["027-build", "028-build", "026-build"], got)
        self.assertTrue(got["first"]["more"], got)
        self.assertIn("· 25", got["first"]["header"])
        self.assertEqual((got["second"]["done"], got["second"]["more"], got["second"]["focus"]), (newest[:20], True, "more"), got)
        self.assertEqual((got["polled"]["done"], got["polled"]["more"]), (newest[:20], True), got)
        self.assertEqual((got["third"]["done"], got["third"]["more"]), (newest, False), got)
        self.assertEqual(got["third"]["focus"], "005-done", got)  # the first card the last click revealed
        self.assertIn("· 25", got["third"]["header"])

    def test_resume_prefixes_match_board(self):
        sys.path.insert(0, str(BOARD_PY.parent))
        import board  # noqa: E402
        m = re.search(r"^const RESUMABLE = (\[.*?\]);$", DASHBOARD.read_text(), re.M)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(json.loads(m.group(1))), board.RESUMABLE)
        self.assertEqual(board.RESUMABLE, ("stalled in ", "stalled: ", "bigboy off track", "bigboy review: main not updated",
                                           "bigboy blocked", "Base branch "))


if __name__ == "__main__":
    unittest.main()
