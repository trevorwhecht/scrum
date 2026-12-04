import json, os, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"
NOW = 1796385600  # 2026-12-04 12:00 UTC


def fn_body(text, name):
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 2]


def credit(inner):
    """Row 2's Credit group: its title, then one line per credit."""
    return f'<span class="grp"><span class="ttl">Credit</span> {inner}</span>'


FRESH = {"cloud": {"usd": 150, "checked_at": "2026-12-01T09:30:00Z", "dispatched": 2, "left": 140},
         "api": {"grant_usd": 80, "spent_usd": 12.5, "expires_at": "2026-12-13T23:59:59Z", "left": 67.5, "expired": False}}


class CreditGroupTest(unittest.TestCase):
    """Job 1888: aiUsageHtml's third argument, serve.py credit_status(), adds a Credit group after Codex."""

    def node(self, body):
        """Runs `body` after row 2's functions, with the clock at NOW in TZ=UTC; returns its JSON output."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        script = (f"Date.now = () => {NOW} * 1000;\n{esc}\n{ago}\n"
                  + "".join(fn_body(text, f) + "\n" for f in ("heldUntilText", "resetText", "usagePart", "creditDay", "creditPart", "aiUsageHtml"))
                  + body)
        return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True,
                                         env={**os.environ, "TZ": "UTC"}).stdout)

    def test_fresh_missing_expired_and_escaped(self):
        cases = [FRESH,
                 {"cloud": None, "api": None},
                 {"cloud": None, "api": {**FRESH["api"], "left": 0, "expired": True}},
                 {"cloud": {**FRESH["cloud"], "left": -15, "checked_at": "<b>"}, "api": {**FRESH["api"], "expires_at": "<b>"}},
                 {"cloud": {**FRESH["cloud"], "left": "12"}, "api": {**FRESH["api"], "left": None}}]
        out = self.node(f"console.log(JSON.stringify({json.dumps(cases)}.map(c => aiUsageHtml(undefined, undefined, c))));")
        self.assertEqual(out, [
            credit('<span class="cr">cloud $140.00 left · typed Dec 1</span> <span class="cr">owa API $67.50 left · expires Dec 13</span>'),
            credit('<span class="cr">cloud: type the balance from claude.ai/settings/usage</span> <span class="cr">owa API: type the balance</span>'),
            credit('<span class="cr">cloud: type the balance from claude.ai/settings/usage</span> <span class="cr">owa API expired</span>'),
            credit('<span class="cr">cloud $-15.00 left · typed &lt;b&gt;</span> <span class="cr">owa API $67.50 left · expires &lt;b&gt;</span>'),
            credit('<span class="cr">cloud: type the balance from claude.ai/settings/usage</span> <span class="cr">owa API: type the balance</span>')])

    def test_credit_group_follows_codex(self):
        out = self.node(f"console.log(JSON.stringify(aiUsageHtml('unknown', null, {json.dumps(FRESH)})));")
        self.assertEqual(out, '<span class="grp"><span class="ttl">Claude</span> <span class="ok">usage: unknown</span></span>'
                         '<span class="grp"><span class="ttl">Codex</span> <span class="danger" title="Couldn\'t load usage.">—</span></span>'
                         + credit('<span class="cr">cloud $140.00 left · typed Dec 1</span> <span class="cr">owa API $67.50 left · expires Dec 13</span>'))

    def test_no_third_argument_unchanged(self):
        out = self.node("console.log(JSON.stringify([aiUsageHtml('unknown', null), aiUsageHtml(undefined, undefined), aiUsageHtml(undefined, undefined, null)]));")
        self.assertEqual(out, ['<span class="grp"><span class="ttl">Claude</span> <span class="ok">usage: unknown</span></span>'
                               '<span class="grp"><span class="ttl">Codex</span> <span class="danger" title="Couldn\'t load usage.">—</span></span>', "", ""])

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
