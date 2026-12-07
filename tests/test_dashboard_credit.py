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

FRESH = {"cloud": {"usd": 150, "checked_at": "2026-12-01T09:30:00Z", "dispatched": 2, "left": 140, "grant_usd": 250},
         "api": {"grant_usd": 80, "spent_usd": 12.5, "expires_at": "2026-12-13T23:59:59Z", "left": 67.5, "expired": False}}


class CreditGroupTest(unittest.TestCase):
    """Job 1916: aiUsageHtml's third argument, serve.py credit_status(), draws a credit bar under main and owa."""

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

    def test_percent_lines_stacked_under_main_and_owa(self):
        cases = [FRESH,
                 {"cloud": None, "api": None},
                 {"cloud": None, "api": {**FRESH["api"], "left": 0, "expired": True}},
                 {"cloud": {**FRESH["cloud"], "left": 250}, "api": {**FRESH["api"], "left": 80, "expires_at": "<b>"}},
                 {"cloud": {**FRESH["cloud"], "left": -15}, "api": {**FRESH["api"], "left": 90}},
                 {"cloud": {**FRESH["cloud"], "left": "12"}, "api": {**FRESH["api"], "left": None}},
                 {"cloud": {**FRESH["cloud"], "grant_usd": 0}, "api": None}]
        self.assertEqual(self.lines(cases), [
            [line(44, "cloud 44% · $140.00 left · typed Dec 1"), line(16, "API 16% · $67.50 left · expires Dec 13")],
            [line(0, "cloud: type the balance from claude.ai/settings/usage"), line(0, "API: type the balance")],
            [line(0, "cloud: type the balance from claude.ai/settings/usage"), line(100, "API expired")],
            [line(0, "cloud 0% · $250.00 left · typed Dec 1"), line(0, "API 0% · $80.00 left · expires &lt;b&gt;")],
            [line(100, "cloud 100% · $-15.00 left · typed Dec 1"), line(0, "API 0% · $90.00 left · expires Dec 13")],
            [line(0, "cloud: type the balance from claude.ai/settings/usage"), line(0, "API: type the balance")],
            [line(0, "cloud: type the balance from claude.ai/settings/usage"), line(0, "API: type the balance")]])

    def test_credit_line_sits_inside_its_account_after_the_plan_line(self):
        out = self.node(f"console.log(JSON.stringify(usagePart({json.dumps(USAGE)}, {json.dumps(FRESH)})));")
        accts = ['<span class="acct ' + x for x in out.split('<span class="acct ')[1:]]
        self.assertEqual(len(accts), 3)
        self.assertRegex(accts[0], r'^<span class="acct ok"><span class="bar" style="--pct:20;--cap:90"></span> <span class="rd">main 20%</span><span class="crl">.*cloud 44%')
        self.assertRegex(accts[1], r'owa 20%</span><span class="crl">.*API 16%')
        self.assertNotIn("crl", accts[2], "an account that is neither main nor owa has no credit line")

    def test_no_credit_group_and_no_credits_unchanged(self):
        out = self.node(f"console.log(JSON.stringify([aiUsageHtml({json.dumps(USAGE)}, null, {json.dumps(FRESH)}), usagePart({json.dumps(USAGE)}), aiUsageHtml(undefined, undefined, {json.dumps(FRESH)})]));")
        self.assertNotIn("Credit</span>", out[0])
        self.assertNotIn("crl", out[1])
        self.assertEqual(out[2], "", "credits alone draw nothing")
        self.assertEqual(out[0].count('class="crl"'), 2)

    def test_claude_main_and_owa_tiles(self):
        """Job 1994: row 2's Claude group is two tiles. Claude main holds main's row with its cloud credit, any account
        named neither main nor owa, and the allowance, hold and Fable text; Claude owa holds owa's row with its API
        credit. Each tile is drawn only when it has something; Codex is unchanged."""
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
        cloud, api = line(44, "cloud 44% · $140.00 left · typed Dec 1"), line(16, "API 16% · $67.50 left · expires Dec 13")
        self.assertEqual(tiles[0], [("Claude main", row("main", cloud) + " " + row("other") + ' <span class="low">allowance 1</span>'
                                     ' <span class="low">Fable near limit (main)</span>'),
                                    ("Claude owa", row("owa", api))])
        self.assertEqual(tiles[1], [("Claude main", row("main"))])
        self.assertEqual(tiles[2], [("Claude owa", row("owa"))], "no empty Claude main tile")
        self.assertEqual(tiles[3], [("Claude main", f'<span class="ok">usage: unknown</span> <span class="acct ok">{cloud}</span>'),
                                    ("Claude owa", f'<span class="acct ok">{api}</span>')])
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
        self.assertEqual(re.findall(r'<span class="crl">.*?</span></span>', out[0]),
                         [line(44, "cloud 44% · $140.00 left · typed Dec 1"), line(16, "API 16% · $67.50 left · expires Dec 13")])
        self.assertEqual(out[1], '<span class="ok">usage: unknown</span>')

    def test_usage_dialog_credit_inputs(self):
        text = DASHBOARD.read_text()
        dialog = text[text.index('<dialog id="usage"'):text.index("</dialog>", text.index('<dialog id="usage"'))]
        for kind, label in (("cloud", "Cloud credit left"), ("api", "owa API credit left")):
            form = re.search(rf'<form class="credit" data-kind="{kind}"[^>]*>(.*?)</form>', dialog, re.S)
            self.assertIsNotNone(form, kind)
            self.assertRegex(form.group(1), rf'<label[^>]*>{label} \(\$\)</label>', kind)
            self.assertRegex(form.group(1), r'<input [^>]*type="number"', kind)
            self.assertRegex(form.group(1), r'<p class="error" role="alert"', kind)
            self.assertIn('type="submit">Save</button>', form.group(1), kind)
        self.assertIn("form.credit input{", text)
        css = text[text.index("form.credit input{"):text.index("}", text.index("form.credit input{"))]
        self.assertIn("font-size:16px", css)
        self.assertIn("min-height:44px", css)
        self.assertIn("if (usage || aiCredits)", text, "the meter opens the dialog once credits loaded, routing status or not")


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
        self.assertIn('<span class="frl"><span class="rd">Free reset · click by Thu Dec 10 2:00 PM · 6% used · '
                      'needs ~15%/day to reach 98%</span></span>', html)
        self.assertNotIn("Click Reset", html)

    def test_warning_line_at_95_percent_or_3_hours_left(self):
        link = ('<span class="frl low"><a href="https://claude.ai/settings/usage" target="_blank" rel="noopener">'
                'Click Reset for free now</a></span>')
        self.assertIn(link, self.lines_for(95, 5 * 86400))
        self.assertIn(link, self.lines_for(10, 3 * 3600))
        self.assertNotIn("Click Reset", self.lines_for(94, 3 * 3600 + 60))
        self.assertNotIn("frl", self.lines_for(50, -5), "an entry already past draws nothing")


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
