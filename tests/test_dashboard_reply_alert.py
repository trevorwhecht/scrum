"""Job 1922: board.replyAlerts joins the #checkoutAlert line, and a manual check's {reply: …} marker is hidden from its row."""
import json, shutil, subprocess, unittest

from test_dashboard_checkout_alert import render
from test_dashboard_job_modal import DASHBOARD

LINE = "sanmar.com replied: Ready for <test> order (after SanMar onboarding, do X)"


def render_manual(items):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    esc = next(l for l in text.splitlines() if l.startswith("const esc = "))
    start = text.index("function renderManual(")
    fn = text[start:text.index("\n}\n", start) + 3]
    script = (f"const els = {{blManual: {{hidden: true}}, blManualList: {{innerHTML: ''}}}};\nconst $ = id => els[id];\n"
              f"const manuals = {{p: {json.dumps(items)}}};\nconst blProject = () => 'p';\n{esc}\n{fn}\n"
              "renderManual();\nconsole.log(JSON.stringify(els));")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


class ReplyAlert(unittest.TestCase):
    def test_reply_alert_line(self):
        el = render([{"checkoutAlert": None, "replyAlerts": [LINE]}, {"replyAlerts": []}, {"jobs": []}])
        self.assertEqual(el, {"innerHTML": "sanmar.com replied: Ready for &lt;test&gt; order (after SanMar onboarding, do X)",
                              "hidden": False})

    def test_manual_row_hides_marker(self):
        els = render_manual([
            {"index": 0, "done": False, "text": "after SanMar onboarding, do X {reply: sanmar.com 2026-11-10}",
             "reply": {"domain": "sanmar.com", "since": "2026-11-10"}},
            {"index": 1, "done": False, "text": "plain {reply: kept as typed}"}])
        self.assertEqual(els["blManualList"]["innerHTML"],
                         '<li><label><input type="checkbox" data-i="0"><span>after SanMar onboarding, do X</span></label></li>'
                         '<li><label><input type="checkbox" data-i="1"><span>plain {reply: kept as typed}</span></label></li>')
        self.assertFalse(els["blManual"]["hidden"])


if __name__ == "__main__":
    unittest.main()
