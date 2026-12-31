import collections, json, os, shutil, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

import browser_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"  # no test run makes a sound

PROJECT = "a-very-long-project-name-for-the-phone-test"  # >= 30 characters, shown as a #filter option
FILES = ["feature.md", "spec.md", "build.md", "round-1/check.md", "round-1/review-code.md", "round-1/review-ui.md",
         "round-1/review-ux.md", "decision.md"]

# Drives the real dashboard in headless Chromium against a real serve.py. Prints one JSON line: {"skip": why} when
# Playwright or Chromium is missing, else what MODE measured (header, tabs, actions or desktop).
SCRIPT = r"""
let chromium;
try { ({chromium} = require("playwright")); } catch (e) { console.log(JSON.stringify({skip: "playwright module not found"})); process.exit(0); }
(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({skip: "chromium failed to launch: " + String(e.message).split("\n")[0]})); return; }
  try {
    const mode = process.env.MODE, wide = mode === "desktop";
    const page = await browser.newPage({viewport: wide ? {width: 1280, height: 800} : {width: +process.env.WIDTH || 390, height: 844}});
    if (mode === "hang") {  // job 501: hung api/projects requests time out, show the server message, and a later tick recovers
      await page.addInitScript(() => { const t = AbortSignal.timeout.bind(AbortSignal); AbortSignal.timeout = ms => t(ms === 15000 ? 300 : ms); });
      let requests = 0, answered = 0;
      // Hold the bare first poll() and the first single(poll) tick; a third request only comes if that tick's run ended.
      await page.route("**/api/projects", route => { if (++requests > 2) { answered++; route.continue(); } });
      await page.goto(process.env.DASH_URL);
      // Poll from node: page.waitForFunction evals in the page, which a CSP without unsafe-eval refuses (shop Mac).
      for (const end = Date.now() + 30000; !(await page.textContent("#status")).startsWith("Can't reach the server"); await new Promise(r => setTimeout(r, 50)))
        if (Date.now() > end) throw new Error("status never showed the server message");
      const before = {status: await page.textContent("#status"), board: await page.textContent("#board"), requests, answered};
      await page.waitForSelector(".card[data-key]", {timeout: 20000});
      const after = await page.evaluate(() => ({options: document.getElementById("colPick").options.length,
        shown: [...document.querySelectorAll("#board .col")].filter(c => c.getClientRects().length).length}));
      console.log(JSON.stringify({before, after: {...after, requests, answered}}));
      return;
    }
    await page.goto(process.env.DASH_URL);
    await page.waitForSelector(".card[data-key]");
    if (mode === "header") {
      // The tallest header: both rows filled (This Mac and Shop Mac, each with its Cool down line, then Claude main, Claude
      // owa and Codex) and Checks shown.
      await page.waitForFunction(() => !document.getElementById("machine").hidden && document.querySelector("#machine #cooldown")
        && document.querySelectorAll("#machine .grp").length >= 2 && document.querySelector("#machine .spark") && !document.getElementById("checksBtn").hidden
        && !document.getElementById("aiUsage").hidden && document.querySelectorAll("#aiUsage .grp").length === 3);
      const got = await page.evaluate(() => {
        const box = el => { const r = el.getBoundingClientRect(); return {id: el.id || el.tagName, left: r.left, right: r.right, top: r.top, bottom: r.bottom,
                                                                           width: r.width, height: r.height}; };
        return {
        scrollWidth: document.documentElement.scrollWidth,
        options: [...document.getElementById("filter").options].map(o => o.textContent),
        // The header's items: its own children, with the meters' box counted as its two rows and the buttons' #controls
        // box counted as the buttons inside it.
        children: [...document.querySelectorAll("header > :not(#controls, #meters), #meters > *, #controls > *, #menu > *")].filter(el => el.getClientRects().length).map(box),
        meters: box(document.getElementById("meters")),
        // Each meter group's row (1: #machine, 2: #aiUsage) and box.
        groups: [...document.querySelectorAll("#meters .grp")].map(g => ({row: g.closest("#machine") ? 1 : 2, ...box(g)})),
        sparks: [...document.querySelectorAll("#meters .spark")].filter(s => s.checkVisibility()).length,
        bars: [...document.querySelectorAll("#meters .bar")].filter(s => s.checkVisibility()).length,
        usage: document.getElementById("aiUsage").textContent,
        shopBtns: [...document.querySelectorAll("#machine button[data-worker]")].map(box),  // job 1185
        selects: Object.fromEntries(["filter", "laneFilter"].map(i => { const el = document.getElementById(i), c = document.createElement("span");
          c.style.cssText = "position:absolute;visibility:hidden;white-space:nowrap;font:" + getComputedStyle(el).font;
          c.textContent = el.selectedOptions[0].textContent; document.body.append(c); const w = c.getBoundingClientRect().width; c.remove();
          return [i, {clientWidth: el.clientWidth, labelWidth: w}]; })),
        height: document.querySelector("header").getBoundingClientRect().height}; });
      console.log(JSON.stringify(got));
      return;
    }
    if (mode === "options") {  // the modal's stop box (opened by clicking the card's title); cards carry no option buttons
      const boxes = sel => page.evaluate(s => [...document.querySelectorAll(s)].map(b => {
        const r = b.getBoundingClientRect(); return {text: b.textContent, top: r.top, left: r.left, right: r.right, bottom: r.bottom, height: r.height};
      }), sel);
      const card = await boxes(".card button");
      await page.click(".card[data-key] .title");
      await page.waitForFunction(() => document.getElementById("viewer").open && document.querySelector("#actions .stop button"));
      const modal = await boxes("#actions .stop button[data-answer], #actions .stop .note, #actions .stop > p");
      const fit = await page.evaluate(() => { const s = document.querySelector("#actions .stop"), v = document.getElementById("viewer");
        return {stop: s.scrollWidth <= s.clientWidth, viewer: v.scrollWidth <= v.clientWidth, right: s.getBoundingClientRect().right, width: innerWidth}; });
      console.log(JSON.stringify({card, modal, fit}));
      return;
    }
    if (mode === "picker") {  // the phone stage picker: one visible column, labelled options, a pick that survives reload
      const state = () => page.evaluate(() => { const p = document.getElementById("colPick"), r = p.getBoundingClientRect();
        const shown = [...document.querySelectorAll("#board .col")].filter(c => c.getClientRects().length);
        return {value: p.value, labels: [...p.options].map(o => o.textContent), height: r.height, bottom: r.bottom,
                boardTop: document.getElementById("board").getBoundingClientRect().top, scrollWidth: document.documentElement.scrollWidth,
                shown: shown.map(c => c.dataset.col), cards: shown.flatMap(c => [...c.querySelectorAll(".card[data-key]")].map(k => k.dataset.key)),
                empty: shown.map(c => !!c.querySelector(".empty")), focused: document.activeElement === p};
      });
      const first = await state();
      if (process.env.ONLY_FIRST) { console.log(JSON.stringify({first})); return; }
      await page.focus("#colPick");
      await page.selectOption("#colPick", "build");
      const picked = await state();
      await page.reload();
      await page.waitForFunction(() => document.getElementById("colPick").options.length);
      const reloaded = await state();
      console.log(JSON.stringify({first, picked, reloaded}));
      return;
    }
    if (mode === "kids") {  // a 12-child parent: its card's Load more, empty columns hidden, then the modal's own Load more
      const key = process.env.PARENT, sel = `.card[data-key="${key}"]`;
      await page.selectOption("#colPick", "running");
      await page.waitForSelector(sel);
      const state = () => page.evaluate(s => {
        const more = document.querySelector("#board [data-kids-more]");
        return {lines: document.querySelectorAll(`${s} .meta.kid`).length, more: !!more,
                sibling: !!more && more.previousElementSibling === document.querySelector(s) && more.parentElement.matches(".col"),
                focused: !!document.activeElement?.matches("[data-kids-more]"), viewer: document.getElementById("viewer").open,
                build: document.querySelector('[data-col="build"]').getClientRects().length,
                running: document.querySelector('[data-col="running"]').getClientRects().length};
      }, sel);
      const board = [await state()];
      await page.click("#board [data-kids-more]");
      board.push(await state());
      await page.click("#board [data-kids-more]");
      board.push(await state());
      await page.reload();
      await page.waitForSelector(sel);
      await page.click(`${sel} .title`);
      await page.waitForFunction(() => document.getElementById("viewer").open && document.querySelector("#actions .kids"));
      const modal = () => page.evaluate(() => ({rows: document.querySelectorAll("#actions .kids .kid").length,
        more: !!document.querySelector("#actions .kids [data-kids-more]"), open: document.getElementById("viewer").open,
        key: document.getElementById("viewer").dataset.key}));
      const before = await modal();
      await page.click("#actions [data-kids-more]");
      console.log(JSON.stringify({board, modal: [before, await modal()]}));
      return;
    }
    await page.click(".card[data-key]");
    await page.waitForFunction(() => document.getElementById("viewer").open && document.querySelector("#tabs .close"));
    const measure = () => page.evaluate(() => {
      const tabs = document.getElementById("tabs"), close = tabs.querySelector(".close"), c = close.getBoundingClientRect();
      return {overflow: tabs.scrollWidth > tabs.clientWidth, paddingRight: getComputedStyle(tabs).paddingRight,
              marginLeft: getComputedStyle(close).marginLeft, position: getComputedStyle(close).position,
              tabsRight: tabs.getBoundingClientRect().right, build: document.querySelector('[data-col="build"]').getClientRects().length,
              picker: document.getElementById("colPick").getClientRects().length, close: {width: c.width, height: c.height, right: c.right},
              actions: [...document.querySelectorAll("#actions .btn, #actions summary")].filter(b => b.checkVisibility())
                .map(b => { const r = b.getBoundingClientRect(); return {text: b.textContent.trim(), height: r.height, width: r.width}; })};
    });
    const before = await measure();
    await page.evaluate(() => { const t = document.getElementById("tabs"); t.scrollLeft = t.scrollWidth; });
    await page.waitForTimeout(100);
    const after = await measure();
    console.log(JSON.stringify({before, after}));
  } finally { await browser.close(); }
})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });
"""


class DashboardMobile390BrowserTest(unittest.TestCase):
    def setUp(self):
        self.node = shutil.which("node")
        if not self.node:
            raise unittest.SkipTest("node not on PATH")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(os.path.realpath(self.tmp.name)) / "home"
        user, managed, repo = home / ".claude", Path(self.tmp.name) / "managed", home / PROJECT
        job = repo / "scrum" / "jobs" / "007-human"
        for d in (user, managed, job / "round-1"):
            d.mkdir(parents=True)
        for f in FILES:
            (job / f).write_text(f"# {f}\n")
        (home / ".claude.json").write_text("{}")
        self.board_path = repo / "scrum" / "board.json"
        self.board_path.write_text(json.dumps({"jobs": [
            {"id": "007-human", "title": "Needs a human", "stage": "needs-human", "reason": "review: CHANGES after 3 rounds",
             "worktree": str(repo), "tty": "ttys001", "files": FILES}]}))
        registry = Path(self.tmp.name) / "projects.json"
        registry.write_text(json.dumps([str(repo)]))
        patcher = mock.patch.dict(os.environ, CLAUDE_HOME=str(user), CLAUDE_MANAGED_DIR=str(managed), SCRUM_REGISTRY=str(registry),
                                  SCRUM_USAGE=str(home / "no-usage.json"), SCRUM_COOLDOWN=str(home / "no-cooldown"))
        patcher.start()
        self.addCleanup(patcher.stop)
        import serve  # noqa: E402
        resets = time.time() + 2 * 86400
        status = mock.patch.object(serve.route, "status", return_value={
            "codex": {"5h": 42, "weekly": 17, "5h_resets_at": resets, "weekly_resets_at": resets},
            "codex_limits": {"5h": 85, "weekly": 90}, "claude_exhausted_until": None})
        status.start()
        self.addCleanup(status.stop)
        # The widest header: the shop Mac's RAM and CPU rings both read (job 1116), with no background refresh.
        shop = mock.patch.dict(serve.SHOP_STATS, at=time.monotonic(), busy=False, value=[
            {"name": "shopmac", "free_ram_pct": 41.0, "cpu_load_pct": 62.5, "cpu_cores": 4, "at": time.time()}])
        shop.start()
        self.addCleanup(shop.stop)
        # ... both Claude accounts' usage bars, 2 sparkline readings per ring, and the Checks button (job 1116 rework).
        usage = mock.patch.object(serve, "machine_usage", return_value={"accounts": [
            {"name": "main", "seven_day_pct": 49, "resets_at": time.time() + 86400, "max_pct": 90},
            {"name": "owa", "seven_day_pct": 90, "resets_at": time.time() + 86400, "max_pct": 90}], "allowance": None, "fable": "ok", "hold_until": None})
        usage.start()
        self.addCleanup(usage.stop)
        ttl = mock.patch.object(serve, "MACHINE_USAGE_TTL", 0)  # job 3350: each page reads the patched machine_usage inline
        ttl.start()
        self.addCleanup(ttl.stop)
        t = time.time()
        history = mock.patch.dict(serve.HISTORY, {key: collections.deque([(t - 120, 50.0, 30.0), (t - 60, 45.0, 60.0)], maxlen=serve.HISTORY_LEN)
                                                  for key in ("mac", ("shop", "shopmac"))})
        history.start()
        self.addCleanup(history.stop)
        (repo / "scrum" / "e2e-full.json").write_text(json.dumps({"at": t, "head": "abc1234def", "result": "pass"}))
        # ... and no live verdict, so this Mac's own memory pressure never adds a meter group to the measured header.
        verdict = mock.patch.object(serve.board, "machine_ok", return_value=None)
        verdict.start()
        self.addCleanup(verdict.stop)
        # ... and none of this Mac's real closed chats, so the Chats button stays hidden: shown, it would add a row to the
        # measured header (closed_chats_path reads Path.home(), not CLAUDE_HOME).
        closed = mock.patch.object(serve, "closed_chats_path", return_value=home / "no-closed-chats.json")
        closed.start()
        self.addCleanup(closed.stop)
        # ... and no real api-credit.json, so row 2 reads "API: type the balance", the width every budget was measured
        # against: a live credit reading widens it and wraps the buttons (job 3582; credit_dir reads Path.home()).
        credit = mock.patch.object(serve, "credit_dir", return_value=home / "no-credit")
        credit.start()
        self.addCleanup(credit.stop)
        serve.MACHINE_CACHE.clear()
        self.server = serve.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def browse(self, mode, width=None, **extra):
        env = dict(os.environ, **extra, MODE=mode, WIDTH=str(width or ""), DASH_URL=f"http://127.0.0.1:{self.server.server_address[1]}/dashboard.html")
        got = browser_env.run(self, self.node, SCRIPT, env)
        self.assertNotIn("error", got, got)
        return got

    def test_header_fits_390px(self):
        got = self.browse("header")
        self.assertRegex(" ".join(got["usage"].split()), r"^Claude main main 49% resets \w{3} \d{1,2}(:\d\d)? [AP]M .*Claude owa owa 90% resets .*Codex 5h 42% resets .* week 17% resets ", got)
        self.assertIn(PROJECT, got["options"], got)
        self.assertGreaterEqual(len(PROJECT), 30)
        self.assertLessEqual(got["scrollWidth"], 390, got)
        ids = [c["id"] for c in got["children"]]
        self.assertNotIn("routing", [c["id"] for c in got["children"]], got)
        for want in ("H1", "status", "machine", "aiUsage", "menuBtn", "filter", "laneFilter"):  # job 1225: the buttons sit behind #menuBtn
            self.assertIn(want, ids, got)
        for c in got["children"]:
            self.assertGreaterEqual(c["left"], 0, c)
            self.assertLessEqual(c["right"], 390, c)

    def test_header_compact_390px(self):
        got = self.browse("header")
        # 358 before job 550; 204 after; 215 with job 648's 44 px controls; 233 with job 1116's shop rings (a 2nd meter line),
        # still 235 with its usage bars, sparklines and the Checks button; 305 with job 1171's two titled rows (row 2 is
        # 4 lines at 390 px: each account's or window's reading with its reset is about 200 px, so one fits per line);
        # 322 (+12, measured 305 -> 317) with job 1185's 44 px Cool down button closing the Shop group, whose own line
        # was the rings' 32 px
        # 297 (measured 297.2) with job 1225: the buttons sit behind the hamburger (one 44 px row with both selects), while each
        # meter group is titled on its own line with one account or window per line
        # 387 (measured 387.2 on origin/main at job 1994's start: job 1916's credit lines and the TTD group); 440 (measured
        # 425.2, and 439.2 when the resets fall on the hour: the shorter reset text narrows the tile, so the cloud
        # placeholder wraps one more line) with job 1994: each Mac's 44 px Cool down line under its title, the rings beside
        # its button, and the Claude owa tile's own title
        self.assertLessEqual(got["height"], 440, got)
        by = {c["id"]: c for c in got["children"]}
        self.assertEqual(len({by[i]["top"] for i in ("menuBtn", "filter", "laneFilter")}), 1, got)
        self.assertGreaterEqual(by["menuBtn"]["height"], 44, got)

    def test_header_held_and_fable_390px(self):
        """Job 1136: with the Claude group at its longest (allowance 0, held until, Fable near limit) the header stays
        within the phone cap (job 1171's two rows: 319 px measured, as the held and Fable notes add a line to row 2; 331 px
        with job 1185's 44 px Cool down button on the Shop group's line), and both selects are wide enough for their label."""
        import serve
        held = {"accounts": [{"name": "main", "seven_day_pct": 49, "resets_at": time.time() + 86400, "max_pct": 90},
                             {"name": "owa", "seven_day_pct": 90, "resets_at": time.time() + 86400, "max_pct": 90}],
                "allowance": 0, "fable": "warn", "hold_until": time.time() + 3 * 86400}
        with mock.patch.object(serve, "machine_usage", return_value=held):
            serve.MACHINE_CACHE.clear()
            got = self.browse("header")
        self.assertLessEqual(got["height"], 468, got)  # 415.2 on origin/main at job 1994's start; 453.2 (467.2 with on-the-hour resets) with job 1994's cool lines and Claude owa tile
        self.assertIn("held until", got["usage"], got)
        for i in ("filter", "laneFilter"):
            self.assertGreaterEqual(got["selects"][i]["clientWidth"], got["selects"][i]["labelWidth"], got)

    CONTROLS = ("checksBtn", "filter", "rankBtn", "laneFilter", "SPAN", "backlogBtn", "digestBtn", "notesBtn", "agentsBtn", "aiBtn", "githubBtn")  # at 1440 px and up
    PHONE = ("menuBtn", "filter", "laneFilter")  # at 390 px (job 1225)

    def buttons_row(self, got, width):
        """The header's buttons: in DOM order left to right on one row, each 44 px tall, 8 px apart, flush right."""
        by = {c["id"]: c for c in got["children"]}
        controls = sorted((by[i] for i in self.CONTROLS), key=lambda c: c["left"])
        self.assertEqual([c["id"] for c in controls], list(self.CONTROLS), got)
        self.assertEqual({c["height"] for c in controls}, {44}, got)
        self.assertEqual({c["top"] for c in controls}, {controls[0]["top"]}, got)
        self.assertEqual({round(b["left"] - a["right"]) for a, b in zip(controls, controls[1:])}, {8}, got)
        self.assertAlmostEqual(controls[-1]["right"], width - 16, delta=1, msg=got)
        return by, controls

    def rows_stacked(self, got):
        """Row 1's groups each sit on one line, row 2's on one line under them; returns the two rows' boxes. Row 1's groups
        share their top (job 1994: a Mac's group is its title over its cool line, TTD one line, all top-aligned); row 2's
        share their centre."""
        by = {c["id"]: c for c in got["children"]}
        self.assertEqual(len({round(g["top"]) for g in got["groups"] if g["row"] == 1}), 1, got)
        self.assertEqual(len({round(g["top"] + g["height"] / 2) for g in got["groups"] if g["row"] == 2}), 1, got)
        self.assertLessEqual(by["machine"]["bottom"], by["aiUsage"]["top"] + 0.5, got)
        return by["machine"], by["aiUsage"]

    def test_header_two_rows_1440(self):
        """Job 1171: at 1440 px the title and the two meter rows (This Mac and Shop, then Claude and Codex) sit on the
        left, each row on one line, row 1 above row 2; the 11 buttons do not fit beside them, so they are one row of their
        own under the meters, flush right, 44 px tall with the same 8 px gap. The header measured 160 px."""
        got = self.browse("header", 1440)
        self.assertLessEqual(got["scrollWidth"], 1440, got)
        self.assertEqual((got["sparks"], got["bars"]), (4, 6), got)  # job 1916's credit lines add the cloud and API bars
        machine, ai = self.rows_stacked(got)
        by, controls = self.buttons_row(got, 1440)
        self.assertTrue(controls[0]["top"] >= ai["bottom"] - 0.5 or controls[0]["left"] >= got["meters"]["right"], got)
        self.assertGreaterEqual(ai["height"], 44, got)
        # 162.8 on origin/main at job 1994's start; 227.4 with job 1994: each Mac's group is its title over its 44 px cool
        # line, and row 2 with the Claude owa tile's title (1328 px with this fixture's long cloud placeholder) no longer
        # fits beside the page title, which takes its own line
        self.assertLessEqual(got["height"], 228, got)
        self.shop_button_fits(got, controls)

    def shop_button_fits(self, got, controls):
        """Job 1185: the shop Mac's own Cool down button is a 44x44 tap target that stays on screen and above the buttons row."""
        self.assertEqual(len(got["shopBtns"]), 1, got)
        for b in got["shopBtns"]:
            self.assertGreaterEqual(min(b["width"], b["height"]), 44, b)
            self.assertGreaterEqual(b["top"], 0, b)
            self.assertLessEqual(b["bottom"], min(c["top"] for c in controls), (b, got))

    def test_header_one_row_wide(self):
        """Job 1171: where everything fits (2300 px), the title and the two stacked meter rows sit on the left and the
        buttons flush right on the same band, every item centred on it. 2200 px before job 1994, whose Claude owa tile
        title widens row 2 by about 137 px (1328 px with this fixture's long cloud placeholder)."""
        got = self.browse("header", 2300)
        self.assertLessEqual(got["scrollWidth"], 2300, got)
        self.rows_stacked(got)
        by, controls = self.buttons_row(got, 2300)
        centre = got["meters"]["top"] + got["meters"]["height"] / 2
        for c in [by["H1"], controls[0]]:
            self.assertAlmostEqual(c["top"] + c["height"] / 2, centre, delta=1, msg=c)
        self.assertLess(got["meters"]["right"], controls[0]["left"], got)

    def test_header_two_bands_390(self):
        """Job 1171: at 390 px the header is the title, then row 1 (This Mac, Shop), then row 2 (Claude, Codex) as one
        44 px tall button, then the buttons, with no overlap and no sideways scroll; Checks shares the Cool down row, and
        the sparklines hide so each row stays short."""
        got = self.browse("header", 390)
        self.assertLessEqual(got["scrollWidth"], 390, got)
        self.assertEqual((got["sparks"], got["bars"]), (0, 6), got)  # job 1916's credit lines add the cloud and API bars
        kids = [c for c in got["children"] if c["width"] and c["height"]]
        for i, a in enumerate(kids):
            for b in kids[i + 1:]:
                overlap = a["left"] < b["right"] and b["left"] < a["right"] and a["top"] < b["bottom"] and b["top"] < a["bottom"]
                self.assertFalse(overlap, (a, b))
        one = [g for g in got["groups"] if g["row"] == 1]
        two = [g for g in got["groups"] if g["row"] == 2]
        self.assertEqual((len(one), len(two)), (3, 3), got)  # This Mac, Shop Mac, TTD; Claude main, Claude owa, Codex (job 1994)
        self.assertLessEqual(max(g["bottom"] for g in one), min(g["top"] for g in two) + 0.5, got)
        by = {c["id"]: c for c in got["children"]}
        controls = [by[i] for i in self.PHONE]
        self.assertGreaterEqual(by["aiUsage"]["height"], 44, got)
        self.assertLessEqual(by["aiUsage"]["bottom"], min(c["top"] for c in controls), got)
        self.assertLessEqual(by["aiUsage"]["right"], 390 - 12 + 0.5, got)
        for c in controls:
            self.assertGreaterEqual(c["height"], 44, c)
            self.assertLessEqual(c["right"], 390 - 12 + 0.5, c)
        self.assertLessEqual(got["shopBtns"][0]["right"], 390 - 12 + 0.5, got)
        self.assertEqual(len(got["shopBtns"]), 1, got)
        self.assertGreaterEqual(min(got["shopBtns"][0]["width"], got["shopBtns"][0]["height"]), 44, got)  # job 1185

    def test_viewer_tabs_close_44_flush_right(self):
        got = self.browse("tabs")
        self.assertTrue(got["before"]["overflow"], got)
        for when in ("before", "after"):
            m = got[when]
            self.assertEqual(m["paddingRight"], "0px", (when, m))
            self.assertGreaterEqual(m["close"]["width"], 44, (when, m))
            self.assertGreaterEqual(m["close"]["height"], 44, (when, m))
            self.assertAlmostEqual(m["close"]["right"], m["tabsRight"], delta=1, msg=(when, m))

    def test_viewer_action_buttons_44px(self):
        actions = self.browse("actions")["before"]["actions"]
        self.assertEqual([a["text"] for a in actions],
                         ["Approve & merge", "Discuss first", "Send back to builder", "More"], actions)  # Abort sits inside More
        for a in actions:
            self.assertGreaterEqual(a["height"], 44, a)
            self.assertGreaterEqual(a["width"], 44, a)

    def test_viewer_tabs_desktop_unchanged(self):
        m = self.browse("desktop")["before"]
        self.assertEqual(m["paddingRight"], "10px", m)
        self.assertEqual(m["position"], "static", m)
        self.assertGreater(float(m["marginLeft"].removesuffix("px")), 0, m)  # margin-left:auto pushes the ✕ right
        self.assertAlmostEqual(m["close"]["right"], m["tabsRight"] - 10, delta=1, msg=m)  # 10 px padding after the ✕
        self.assertGreater(m["build"], 0, m)  # an empty column stays visible above 640 px
        self.assertEqual(m["picker"], 0, m)  # the stage picker is phone-only

    def test_parent_card_load_more_390(self):
        board = json.loads(self.board_path.read_text())
        kids = [f"{n:03d}-kid" for n in range(21, 33)]
        board["jobs"] += [{"id": "020-run-all", "title": "Run all", "stage": "running", "children": kids, "files": ["feature.md"]}] + [
            {"id": k, "title": k, "stage": "waiting", "parent": "020-run-all", "depends_on": []} for k in kids]
        self.board_path.write_text(json.dumps(board))
        (self.board_path.parent / "jobs" / "020-run-all").mkdir()
        (self.board_path.parent / "jobs" / "020-run-all" / "feature.md").write_text("# feature\n")
        key = f"{PROJECT}/020-run-all"
        got = self.browse("kids", PARENT=key)
        first, second, third = got["board"]
        self.assertEqual((first["lines"], first["more"], first["sibling"], first["viewer"]), (5, True, True, False), got)
        self.assertEqual((first["build"], first["running"] > 0), (0, True), got)  # empty column hidden at 390 px
        self.assertEqual((second["lines"], second["more"], second["focused"], second["viewer"]), (10, True, True, False), got)
        self.assertEqual((third["lines"], third["more"], third["viewer"]), (12, False, False), got)
        before, after = got["modal"]
        self.assertEqual((before["rows"], before["more"]), (5, True), got)
        self.assertEqual((after["rows"], after["more"], after["open"], after["key"]), (10, True, True, key), got)

    def add_running(self, keep_human=True):
        board = json.loads(self.board_path.read_text())
        board["jobs"] = (board["jobs"] if keep_human else []) + [{"id": "030-run", "title": "Running job", "stage": "running", "files": ["feature.md"]}]
        self.board_path.write_text(json.dumps(board))
        (self.board_path.parent / "jobs" / "030-run").mkdir()
        (self.board_path.parent / "jobs" / "030-run" / "feature.md").write_text("# feature\n")

    def test_stage_picker_390(self):
        self.add_running()
        got = self.browse("picker")
        first, picked, reloaded = got["first"], got["picked"], got["reloaded"]
        self.assertEqual(first["labels"], ["spec (0)", "build (0)", "review (0)", "shipping (0)",
                                           "stalled (0)", "needs-human (1)", "running (1)", "done (0)"], got)
        self.assertEqual((first["value"], first["shown"], first["cards"]), ("needs-human", ["needs-human"], [f"{PROJECT}/007-human"]), got)
        self.assertLessEqual(first["bottom"], first["boardTop"], got)  # the picker sits above the board
        self.assertGreaterEqual(first["height"], 44, got)
        self.assertLessEqual(first["scrollWidth"], 390, got)
        self.assertEqual((picked["value"], picked["shown"], picked["empty"], picked["cards"], picked["focused"]),
                         ("build", ["build"], [True], [], True), got)
        self.assertEqual((reloaded["value"], reloaded["shown"]), ("build", ["build"]), got)

    def test_first_poll_hang_recovers(self):
        got = self.browse("hang")
        before, after = got["before"], got["after"]
        self.assertEqual(before["status"], "Can't reach the server.", got)
        self.assertEqual(before["board"], "Couldn't load the board.", got)
        self.assertEqual(before["answered"], 0, got)
        self.assertGreaterEqual(after["requests"], 3, got)  # a new poll ran after the hung single(poll) tick
        self.assertGreater(after["options"], 0, got)
        self.assertEqual(after["shown"], 1, got)

    def test_stage_picker_falls_back_to_first_busy_column(self):
        self.add_running(keep_human=False)
        first = self.browse("picker", ONLY_FIRST="1")["first"]
        self.assertEqual((first["value"], first["shown"], first["cards"]), ("running", ["running"], [f"{PROJECT}/030-run"]), first)

    def test_option_buttons_390px(self):
        board = json.loads(self.board_path.read_text())
        board["jobs"] = [{**board["jobs"][0], "id": "008-asked", "question": "Which way?", "reason": "blocked: pick one",
                          "recommend": {"key": "b", "why": "Small fix"},
                          "options": [{"key": "a", "label": "Ship it", "command": "approve 008-asked"},
                                      {"key": "b", "label": "Send it back with a much longer label", "command": 'rework 008-asked "again"'},
                                      {"key": "c", "label": "Drop it", "command": "abort 008-asked"}]}]
        self.board_path.write_text(json.dumps(board))
        for width in (390, 1440):
            with self.subTest(width=width):
                got = self.browse("options", width)
                self.assertEqual(got["card"], [])
                boxes = got["modal"]
                self.assertEqual([b["text"] for b in boxes], ["Which way?", "Send it back with a much longer label Recommended",
                                                              "Small fix", "Ship it", "Drop it"])
                self.assertTrue(got["fit"]["stop"] and got["fit"]["viewer"], got["fit"])
                self.assertLessEqual(got["fit"]["right"], got["fit"]["width"], got["fit"])
                for i, a in enumerate(boxes):
                    if a["text"] in ("Ship it", "Drop it") or a["text"].endswith(" Recommended"):
                        self.assertGreaterEqual(a["height"], 44, a)
                    for b in boxes[i + 1:]:
                        overlap = a["left"] < b["right"] and b["left"] < a["right"] and a["top"] < b["bottom"] and b["top"] < a["bottom"]
                        self.assertFalse(overlap, (a, b))

if __name__ == "__main__":
    unittest.main()
