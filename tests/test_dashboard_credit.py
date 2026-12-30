import json, os, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"
NOW = 1796385600  # 2026-12-04 12:00 UTC


def fn_body(text, name):
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 2]


def line(pct, text):
    """One credit line under an account's plan line: a tickless bar filled to pct, then its text."""
    return f'<span class="crl"><span class="bar nt" style="--pct:{pct}"></span> <span class="rd">{text}</span></span>'


ACCT = {"seven_day_pct": 20, "resets_at": None, "max_pct": 90}
USAGE = {"accounts": [{**ACCT, "name": "main"}, {**ACCT, "name": "owa"}, {**ACCT, "name": "other"}], "allowance": None}

OWA = {"grant_usd": 200, "spent_usd": 64.8, "expires_at": "2026-12-13T18:27:00Z", "left": 135.2, "expired": False}
MAIN = {"grant_usd": 200, "spent_usd": 0, "expires_at": "2026-12-27T00:00:00Z", "left": 200, "expired": False}
CLOUD = {"usd": 150, "checked_at": "2026-12-01T09:30:00Z", "dispatched": 2, "left": 140, "grant_usd": 250}
FRESH = {"cloud": CLOUD, "api": {"owa": OWA, "main": MAIN}}
MAIN_LINE, OWA_LINE = line(0, "API 0% · $200.00 left · expires Dec 27"), line(32, "API 32% · $135.20 left · expires Dec 13")
ASK = line(0, "API: type the balance")


class CreditGroupTest(unittest.TestCase):
    """Job 1916: aiUsageHtml's third argument, serve.py credit_status(), draws a credit bar under main and owa. Job 2132:
    each is that account's Console API credit (credits.api.main, credits.api.owa); the cloud credit has no line."""

    def node(self, body):
        """Runs `body` after row 2's functions, with the clock at NOW in TZ=UTC; returns its JSON output."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        script = (f"Date.now = () => {NOW} * 1000;\n{esc}\n{ago}\n"
                  + "".join(fn_body(text, f) + "\n" for f in ("heldUntilText", "resetText", "usagePart", "creditDay", "creditLine", "aiUsageHtml"))
                  + body)
        return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True,
                                         env={**os.environ, "TZ": "UTC"}).stdout)

    def lines(self, cases):
        """Each case's credit lines (the crl spans) under main, owa and other, from usagePart(USAGE, case)."""
        out = self.node(f"console.log(JSON.stringify({json.dumps(cases)}.map(c => usagePart({json.dumps(USAGE)}, c))));")
        return [re.findall(r'<span class="crl">.*?</span></span>', h) for h in out]

    def test_api_line_under_main_and_owa(self):
        cases = [FRESH,
                 {"cloud": None, "api": {"owa": None, "main": None}},
                 {"cloud": CLOUD, "api": {"owa": OWA, "main": {**MAIN, "left": 0, "expired": True}}},
                 {"cloud": CLOUD, "api": {"owa": {**OWA, "left": 200, "expires_at": "<b>"}, "main": {**MAIN, "left": -15}}},
                 {"cloud": CLOUD, "api": {"owa": {**OWA, "left": "12"}, "main": {**MAIN, "grant_usd": 0}}},
                 {"cloud": CLOUD, "api": OWA},
                 {"cloud": CLOUD, "api": None},
                 {"cloud": CLOUD},
                 {"cloud": CLOUD, "api": {"owa": {**OWA, "expired": True, "renew_failed": True},
                                          "main": {**MAIN, "expired": True, "renew_failed": True}}}]
        self.assertEqual(self.lines(cases), [
            [MAIN_LINE, OWA_LINE],
            [ASK, ASK],
            [line(100, "API expired"), OWA_LINE],
            [line(100, "API 100% · $-15.00 left · expires Dec 27"), line(0, "API 0% · $200.00 left · expires &lt;b&gt;")],
            [ASK, ASK],
            [ASK, ASK],
            [ASK, ASK],
            [ASK, ASK],
            [line(100, "API expired · renewal check failed")] * 2])

    def test_no_cloud_kind_on_the_meter(self):
        out = self.node(f"console.log(JSON.stringify([usagePart({json.dumps(USAGE)}, {json.dumps(FRESH)}), usagePart('unknown', {json.dumps({'cloud': CLOUD})})]));")
        for html in out:
            self.assertNotIn("cloud", html)
            self.assertNotIn("claude.ai/settings/usage", html)
        fn = fn_body(DASHBOARD.read_text(), "creditLine")
        self.assertNotIn("cloud", fn)
        self.assertNotIn("checked_at", fn)

    def test_credit_line_sits_inside_its_account_after_the_plan_line(self):
        out = self.node(f"console.log(JSON.stringify(usagePart({json.dumps(USAGE)}, {json.dumps(FRESH)})));")
        accts = ['<span class="acct ' + x for x in out.split('<span class="acct ')[1:]]
        self.assertEqual(len(accts), 3)
        self.assertRegex(accts[0], r'^<span class="acct ok"><span class="bar" style="--pct:20;--cap:90"></span> <span class="rd">main 20%</span><span class="crl">.*API 0% · \$200\.00 left · expires Dec 27')
        self.assertRegex(accts[1], r'owa 20%</span><span class="crl">.*API 32%')
        self.assertNotIn("crl", accts[2], "an account that is neither main nor owa has no credit line")

    def test_no_credit_group_and_no_credits_unchanged(self):
        out = self.node(f"console.log(JSON.stringify([aiUsageHtml({json.dumps(USAGE)}, null, {json.dumps(FRESH)}), usagePart({json.dumps(USAGE)}), aiUsageHtml(undefined, undefined, {json.dumps(FRESH)})]));")
        self.assertNotIn("Credit</span>", out[0])
        self.assertNotIn("crl", out[1])
        self.assertEqual(out[2], "", "credits alone draw nothing")
        self.assertEqual(out[0].count('class="crl"'), 2)

    def test_claude_main_and_owa_tiles(self):
        """Job 1994: row 2's Claude group is two tiles. Claude main holds main's row with its API credit (job 2132),
        any account named neither main nor owa, and the allowance, hold and Fable text; Claude owa holds owa's row with
        its API credit. Each tile is drawn only when it has something; Codex is unchanged."""
        held = {**USAGE, "allowance": 1, "fable": "warn"}
        only = lambda names: {**USAGE, "accounts": [a for a in USAGE["accounts"] if a["name"] in names]}
        out = self.node("console.log(JSON.stringify([" + ", ".join((
            f"aiUsageHtml({json.dumps(held)}, undefined, {json.dumps(FRESH)})",
            f"aiUsageHtml({json.dumps(only(['main']))}, undefined, null)",
            f"aiUsageHtml({json.dumps(only(['owa']))})",
            f"aiUsageHtml('unknown', undefined, {json.dumps(FRESH)})",
            "aiUsageHtml('unknown')",
            f"aiUsageHtml({json.dumps(only(['main']))}, {{codex: {{}}, codex_limits: {{}}}})"))
            + "]));")
        tiles = [[(g[g.index('"ttl">') + 6:g.index("</span>")], g[g.index("</span> ") + 8:-7]) for g in h.split('<span class="grp">')[1:]]
                 for h in out]
        row = lambda name, credit="": (f'<span class="acct ok"><span class="bar" style="--pct:20;--cap:90"></span> '
                                       f'<span class="rd">{name} 20%</span>{credit}</span>')
        self.assertEqual(tiles[0], [("Claude main", row("main", MAIN_LINE) + " " + row("other") + ' <span class="low">allowance 1</span>'
                                     ' <span class="low">Fable near limit (main)</span>'),
                                    ("Claude owa", row("owa", OWA_LINE))])
        self.assertEqual(tiles[1], [("Claude main", row("main"))])
        self.assertEqual(tiles[2], [("Claude owa", row("owa"))], "no empty Claude main tile")
        self.assertEqual(tiles[3], [("Claude main", f'<span class="ok">usage: unknown</span> <span class="acct ok">{MAIN_LINE}</span>'),
                                    ("Claude owa", f'<span class="acct ok">{OWA_LINE}</span>')])
        self.assertEqual(tiles[4], [("Claude main", '<span class="ok">usage: unknown</span>')])
        self.assertEqual([t for t, _ in tiles[5]], ["Claude main", "Codex"])

    def test_layout_css(self):
        text = DASHBOARD.read_text()
        self.assertIn("#meters .bar.nt::after{display:none}", text, "no tick on a credit bar")
        self.assertIn("#meters .acct>.crl{display:contents}", text, "phone: credit bar and text join the account's grid")
        self.assertNotIn("function creditPart", text)
        self.assertIn("#meters .acct>.crl>.rd{grid-column:2/-1;width:0;min-width:100%;white-space:normal}", text, "phone: the long credit text never widens the plan line's columns")

    def test_credit_lines_still_show_when_usage_is_unknown(self):
        out = self.node(f"console.log(JSON.stringify([usagePart('unknown', {json.dumps(FRESH)}), usagePart('unknown')]));")
        self.assertTrue(out[0].startswith('<span class="ok">usage: unknown</span>'))
        self.assertEqual(re.findall(r'<span class="crl">.*?</span></span>', out[0]), [MAIN_LINE, OWA_LINE])
        self.assertEqual(out[1], '<span class="ok">usage: unknown</span>')

    def test_usage_dialog_credit_inputs(self):
        text = DASHBOARD.read_text()
        dialog = text[text.index('<dialog id="usage"'):text.index("</dialog>", text.index('<dialog id="usage"'))]
        for account in ("main", "owa"):
            form = re.search(rf'<form class="credit" data-kind="api" data-account="{account}"[^>]*>(.*?)</form>', dialog, re.S)
            self.assertIsNotNone(form, account)
            self.assertRegex(form.group(1), rf'<label[^>]*>{account} API credit left \(\$\)</label>', account)
            self.assertRegex(form.group(1), r'<input [^>]*type="number"', account)
            self.assertRegex(form.group(1), r'<p class="error" role="alert"', account)
            self.assertIn('type="submit">Save</button>', form.group(1), account)
        self.assertNotIn('data-kind="cloud"', dialog, "job 2132: no cloud credit field")
        self.assertNotIn("Cloud credit left", dialog)
        self.assertIn("form.credit input{", text)
        css = text[text.index("form.credit input{"):text.index("}", text.index("form.credit input{"))]
        self.assertIn("font-size:16px", css)
        self.assertIn("min-height:44px", css)
        self.assertIn("if (usage || aiCredits)", text, "the meter opens the dialog once credits loaded, routing status or not")


class CreditSaveTest(unittest.TestCase):
    """Job 2132: saveCredit posts one account's typed grant, and only the newest save's reply redraws row 2: an older
    reply that lands later is dropped (the 2 s machine poll re-reads both)."""

    def test_older_reply_landing_last_is_dropped(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        script = (r"""
const posts = [], drawn = [];
const post = (url, body) => new Promise((ok, fail) => posts.push({url, body, ok, fail}));
const renderAiUsage = m => drawn.push(m.credits);
const STALE = "stale"; let aiClaude = {accounts: []};
const form = (account, value) => {
  const input = {value}, button = {disabled: false}, error = {textContent: ""};
  return {dataset: {kind: "api", account}, querySelector: s => s === "input" ? input : s === "button" ? button : error, input, button, error};
};
""" + text[text.index("let creditSeq"):text.index("\n", text.index("let creditSeq"))] + "\nasync " + fn_body(text, "saveCredit") + r"""
(async () => {
  const main = form("main", " 200 "), owa = form("owa", "150");
  const a = saveCredit(main), b = saveCredit(owa);
  const busy = [main.button.disabled, owa.button.disabled];
  posts[1].ok({api: {main: "m1", owa: "o2"}}); await b;
  posts[0].ok({api: {main: "m1", owa: "o1"}}); await a;
  const c = saveCredit(owa); posts[2].fail(Object.assign(new Error("account must be main or owa"), {status: 400})); await c;
  console.log(JSON.stringify({bodies: posts.map(p => [p.url, p.body]), busy, drawn,
    after: [main.button.disabled, owa.button.disabled, main.input.value, owa.input.value, owa.error.textContent]}));
})();
""")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["bodies"], [["api/credit", {"kind": "api", "account": "main", "usd": 200}],
                                         ["api/credit", {"kind": "api", "account": "owa", "usd": 150}],
                                         ["api/credit", {"kind": "api", "account": "owa", "usd": None}]])
        self.assertEqual(out["busy"], [True, True])
        self.assertEqual(out["drawn"], [{"api": {"main": "m1", "owa": "o2"}}], "the older main reply landing last is dropped")
        self.assertEqual(out["after"], [False, False, "", "", "account must be main or owa"])


if __name__ == "__main__":
    unittest.main()


class FreeResetLineTest(unittest.TestCase):
    """Job 2130: the free weekly reset's line under an account's bar (freeResetLine), from account.free_reset_at."""

    def lines_for(self, used, secs_left):
        acct = {"name": "main", "seven_day_pct": used, "resets_at": None, "max_pct": 98, "free_reset_at": NOW + secs_left}
        body = (f"console.log(JSON.stringify(usagePart({{accounts: [{json.dumps(acct)}], allowance: null}}, null)));")
        text = DASHBOARD.read_text()
        fns = "".join(fn_body(text, f) + "\n" for f in ("heldUntilText", "resetText", "usagePart", "freeResetDay", "freeResetLine"))
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        script = f"Date.now = () => {NOW} * 1000;\n{esc}\n{ago}\n{fns}{body}"
        out = subprocess.run([shutil.which("node"), "-e", script], capture_output=True, text=True, check=True,
                             env={**os.environ, "TZ": "UTC"}).stdout
        return json.loads(out)

    def test_plain_line_with_the_needed_rate(self):
        # NOW is Fri Dec 4 2026 12:00 UTC; Dec 10 2:00 PM is 6 days 2 hours (6.0833 days) away; (98 - 6) / 6.0833 = 15.1
        html = self.lines_for(6, 6 * 86400 + 2 * 3600)
        self.assertIn('<span class="frl"><span class="rd">Free reset · expires Thu Dec 10 2:00 PM · 6% used · '
                      'needs ~15%/day to reach 98%</span></span>', html)
        self.assertNotIn("Click Reset", html)

    def test_no_click_prompt_at_95_percent_or_3_hours_left(self):
        line = lambda text: f'<span class="frl"><span class="rd">{text}</span></span>'
        # NOW is Fri Dec 4 2026 12:00 UTC
        cases = [(95, 5 * 86400, "Free reset · expires Wed Dec 9 12:00 PM · 95% used"),
                 (100, 5 * 86400, "Free reset · expires Wed Dec 9 12:00 PM · 100% used"),
                 (10, 3 * 3600, "Free reset · expires Fri Dec 4 3:00 PM · 10% used"),
                 # (98 - 94) / (10860 / 86400) = 31.8
                 (94, 3 * 3600 + 60, "Free reset · expires Fri Dec 4 3:01 PM · 94% used · needs ~32%/day to reach 98%"),
                 (None, 5 * 86400, "Free reset · expires Wed Dec 9 12:00 PM"),
                 (None, 3600, "Free reset · expires Fri Dec 4 1:00 PM")]
        for used, left, text in cases:
            html = self.lines_for(used, left)
            self.assertIn(line(text), html)
            for gone in ("Click Reset", "claude.ai", "frl low"):
                self.assertNotIn(gone, html)
        self.assertNotIn("frl", self.lines_for(50, -5), "an entry already past draws nothing")

    def test_line_stays_muted_inside_an_amber_or_red_account(self):
        self.assertIn("#meters .frl .rd,#meters .pcl .rd{color:var(--muted)}", DASHBOARD.read_text())


PACE_HINT = ("The first number is the share of this account's week already gone, so the percent it needs to have "
             "used by now to use the whole week; the second is the time left until its weekly reset.")


END_HINT = PACE_HINT + " The last number is where the account ends the week at the last 3 hours' rate."


def pace(text, hint=PACE_HINT):
    """One pace line under an account's bar: its hint, then its text."""
    return f'<span class="pcl" data-agent-hint="{hint}"><span class="rd">{text}</span></span>'


class PaceLineTest(unittest.TestCase):
    """Job 3129: the pace line under an account's bar (paceLine), from account.pace_pct and account.hours_left."""

    def html(self, acct, credits=None):
        """usagePart's HTML for one account, with the clock at NOW in TZ=UTC."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        acct = {"name": "owa", "seven_day_pct": 18, "resets_at": None, "max_pct": 97, **acct}
        text = DASHBOARD.read_text()
        fns = "".join(fn_body(text, f) + "\n" for f in ("heldUntilText", "resetText", "usagePart", "paceLine", "freeResetDay",
                                                        "freeResetLine", "creditDay", "creditLine"))
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        body = f"console.log(JSON.stringify(usagePart({{accounts: [{json.dumps(acct)}], allowance: null}}, {json.dumps(credits)})));"
        out = subprocess.run([node, "-e", f"Date.now = () => {NOW} * 1000;\n{esc}\n{ago}\n{fns}{body}"], capture_output=True,
                             text=True, check=True, env={**os.environ, "TZ": "UTC"}).stdout
        return json.loads(out)

    def test_line_text_hours_and_minutes(self):
        self.assertIn(pace("needs 94% by now · 9 h left"), self.html({"pace_pct": 94.3452, "hours_left": 9.4}))
        self.assertIn(pace("needs 95% by now · 10 h left"), self.html({"pace_pct": 94.5, "hours_left": 9.5}), "both numbers round to the nearest")
        self.assertIn(pace("needs 99% by now · 40 min left"), self.html({"pace_pct": 99.4, "hours_left": 2 / 3}))
        self.assertIn(pace("needs 48% by now · 87 h left"), self.html({"name": "main", "seven_day_pct": 100, "pace_pct": 48.2, "hours_left": 87}))
        self.assertIn(pace("needs 0% by now · 168 h left"), self.html({"seven_day_pct": 0, "pace_pct": 0, "hours_left": 168}))
        self.assertIn(pace("needs 99% by now · 1 h left"), self.html({"pace_pct": 99.4, "hours_left": 1}))
        self.assertIn(pace("needs 99% by now · 59 min left"), self.html({"pace_pct": 99.4, "hours_left": 0.99}))
        self.assertIn(pace("needs 99% by now · 1 h left"), self.html({"pace_pct": 99.4, "hours_left": 0.9999}),
                      "59.99 minutes rounds up to the hour, never 60 min")
        self.assertIn(pace("needs 100% by now · 1 min left"), self.html({"pace_pct": 99.99, "hours_left": 0.001}),
                      "under half a minute still reads 1 min, never 0 min")

    def test_line_sits_after_the_credit_line_and_before_the_free_reset_line(self):
        html = self.html({"pace_pct": 94.3, "hours_left": 9.4, "free_reset_at": NOW + 6 * 86400}, FRESH)
        self.assertEqual(html.count('class="pcl"'), 1)
        self.assertRegex(html, r'^<span class="acct ok"><span class="bar" style="--pct:18;--cap:97"></span> <span class="rd">owa 18%</span>'
                               r'<span class="crl">.*API 32% · \$135\.20 left · expires Dec 13</span></span>'
                               r'<span class="pcl" [^>]*><span class="rd">needs 94% by now · 9 h left</span></span>'
                               r'<span class="frl"><span class="rd">Free reset · expires Thu Dec 10 12:00 PM · ')

    def test_line_never_changes_the_bar_percent_or_reset(self):
        acct = {"resets_at": NOW + 9 * 3600 + 1800}
        with_line = self.html({**acct, "pace_pct": 94.3, "hours_left": 9.4})
        line_html = pace("needs 94% by now · 9 h left")
        self.assertIn(line_html, with_line)
        self.assertEqual(with_line.replace(line_html, ""), self.html(acct), "the bar, its tick, the percent and the reset text")
        self.assertIn('<span class="bar" style="--pct:18;--cap:97"></span> <span class="rd">owa 18%</span> <span class="rs">resets ', with_line)

    def test_line_adds_on_track_at_reset(self):
        """Job 3174: account.end_pct (serve.py pace_end_pct) adds where the week ends at the last 3 hours' rate."""
        acct = {"name": "main", "pace_pct": 48.2, "hours_left": 87}
        self.assertIn(pace("needs 48% by now · 87 h left · on track for 71% at reset", END_HINT),
                      self.html({**acct, "end_pct": 70.6}))
        self.assertIn(pace("needs 48% by now · 87 h left · on track for 0% at reset", END_HINT),
                      self.html({**acct, "end_pct": 0}), "0 is a number")
        for why, extra in (("stale", {"stale": True}), ("no weekly %", {"seven_day_pct": None}), ("reset", {"hours_left": 0})):
            with self.subTest(why):
                self.assertNotIn("on track", self.html({**acct, "end_pct": 71, **extra}))

    def test_line_without_end_pct_unchanged(self):
        acct = {"name": "main", "pace_pct": 48.2, "hours_left": 87}
        line = pace("needs 48% by now · 87 h left")
        want = self.html(acct)
        self.assertIn(line, want)
        for why, end in (("null", None), ("NaN", float("nan")), ("text", "71"), ("bool", True)):
            with self.subTest(why):
                self.assertEqual(self.html({**acct, "end_pct": end}), want)

    def test_line_left_out(self):
        good = {"pace_pct": 94.3, "hours_left": 9.4}
        self.assertIn('class="pcl"', self.html(good))
        cases = {"no pace_pct": {"hours_left": 9.4},
                 "pace_pct null": {**good, "pace_pct": None},
                 "pace_pct text": {**good, "pace_pct": "94"},
                 "pace_pct NaN": {**good, "pace_pct": float("nan")},  # json.dumps writes NaN, which node reads as a number
                 "hours_left NaN": {**good, "hours_left": float("nan")},
                 "hours_left missing": {"pace_pct": 94.3},
                 "hours_left null": {**good, "hours_left": None},
                 "hours_left text": {**good, "hours_left": "9"},
                 "seven_day_pct null": {**good, "seven_day_pct": None},
                 "seven_day_pct text": {**good, "seven_day_pct": "18"},
                 "stale": {**good, "stale": True},
                 "hours_left 0": {**good, "hours_left": 0},
                 "hours_left under 0": {**good, "hours_left": -2}}
        for why, acct in cases.items():
            with self.subTest(why):
                html = self.html(acct)
                self.assertNotIn("pcl", html)
                self.assertNotIn("by now", html)
                self.assertNotIn(" left", html)
                for bad in ("NaN", "null", "undefined", "Infinity"):
                    self.assertNotIn(bad, html)
                self.assertEqual(html, self.html({k: v for k, v in acct.items() if k not in ("pace_pct", "hours_left")}),
                                 "nothing stands in for the line, no dash either")

    def test_layout_css(self):
        css = DASHBOARD.read_text()
        self.assertIn("#meters .frl,#meters .pcl{display:block;margin-top:2px}", css, "its own line under the bar, like the free reset line")
        self.assertIn("#meters .acct>.frl,#meters .acct>.pcl{grid-column:1/-1;width:0;min-width:100%;white-space:normal}", css,
                      "phone: the line wraps inside its tile and never widens the account's columns")
        self.assertIn("#meters .pcl .rd{color:var(--muted)}", css, "muted, never the bar's amber or red")
        self.assertIn("#meters .acct>.pcl{width:0;min-width:100%;white-space:normal}  /* job 3174", css,
                      "desktop: the longer line wraps inside its account block and never widens it")


class FreeResetInputWidthTest(unittest.TestCase):
    """Job 2130 round 1: the datetime-local field must not inherit the credit input's 12ch width, which clips the
    time off "mm/dd/yyyy, hh:mm AM". Both rules have the same specificity, so the wider one has to come later."""

    def test_freereset_width_rule_comes_after_the_credit_input_rule(self):
        css = DASHBOARD.read_text()
        credit = css.index("form.credit input{width:12ch")
        wide = re.search(r"form\.freereset input\{width:(\d+)ch", css)
        self.assertIsNotNone(wide)
        self.assertGreater(wide.start(), credit)
        self.assertGreaterEqual(int(wide.group(1)), 22)
