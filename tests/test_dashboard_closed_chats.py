"""Closed chats block (job 1983): a Resume all button in the header and one compact row per chat."""
import json, re, shutil, subprocess, unittest

from test_dashboard_ai_focus import DASHBOARD


def node_run(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


def esc_line(text):
    return re.search(r"^const esc = .*$", text, re.M).group(0)


class ClosedChatsMarkup(unittest.TestCase):
    def render(self, busy=(), first=None):
        text = DASHBOARD.read_text()
        src = text[text.index("function closedChatsHtml("):text.index("function renderClosedChats(")]
        chats = [{"session": "s1", "status": "question", "first": 'fix <b>"it"</b> & more' if first is None else first, "end": "which <one>?", "idleSince": 100},
                 {"session": "s2", "status": "idle", "first": "second ask", "end": "done?", "idleSince": 50}]
        return node_run(esc_line(text) + f"\nlet closedErr = ''; const closedBusy = new Set({json.dumps(list(busy))});\n" + src +
                        f"console.log(JSON.stringify(closedChatsHtml({json.dumps(chats)})));")

    def test_header_has_resume_all(self):
        html = self.render()
        self.assertIn('<div class="head"><h2 id="closedChatsTitle">Closed chats · 2</h2>'
                      '<button class="btn" id="closedResumeAll" type="button" data-act="resume-all">Resume all</button></div>', html)
        self.assertIn('data-act="resume-all" disabled>Resume all<', self.render(["resume-all"]))

    def test_one_row_per_chat(self):
        html = self.render()
        rows = re.findall(r'<div class="card human chat" data-session="(s\d)" title="([^"]*)">(.*?)</div></div>', html, re.S)
        self.assertEqual([r[0] for r in rows], ["s1", "s2"])
        session, title, inner = rows[0]
        self.assertEqual(title, "fix &lt;b&gt;&quot;it&quot;&lt;/b&gt; &amp; more\n\nwhich &lt;one&gt;?")
        self.assertRegex(inner, r'^<span class="what"><strong>question</strong> · idle since [^<]+ · '
                                r'fix &lt;b&gt;&quot;it&quot;&lt;/b&gt; &amp; more</span>')
        self.assertIn('<div class="acts"><button class="btn primary" type="button" data-act="resume">Resume</button>'
                      '<button class="btn" type="button" data-act="dismiss">Dismiss</button>', inner)
        self.assertNotIn("<p", html)
        self.assertNotIn("tall", html)
        self.assertIn('data-act="dismiss" disabled>Dismiss<', self.render(["s2:dismiss"]))

    def test_empty_first_ask_has_no_trailing_dot(self):
        row = re.search(r'<span class="what">.*?</span>', self.render(first=""), re.S).group(0)
        self.assertNotIn("· </span>", row)
        self.assertRegex(row, r'idle since [^<]+</span>$')

    def test_44px_buttons_only_on_phones(self):
        text = DASHBOARD.read_text()
        style = text[:text.index("</style>")]
        rule = "#closedChats .acts .btn,#closedChats .head .btn{min-height:44px;min-width:44px}"
        self.assertEqual(style.count(rule), 1)
        start = style.rindex("@media (max-width:640px){", 0, style.index(rule))
        between = style[start:style.index(rule)]
        self.assertGreater(between.count("{") - between.count("}"), 0, "the 44px rule sits inside the 640px block")
        self.assertEqual(len(re.findall(r"#closedChats[^{}]*\{[^}]*min-height:44px", style)), 1)
        # phones: the row wraps so the first ask shows in full above the buttons (the title tooltip is out of touch's reach)
        wrap = "#closedChats .chat{flex-wrap:wrap}#closedChats .chat .what{flex-basis:100%;white-space:normal;overflow-wrap:anywhere}#closedChats .acts{margin-left:auto}"
        self.assertEqual(style.count(wrap), 1)
        start = style.rindex("@media (max-width:640px){", 0, style.index(wrap))
        between = style[start:style.index(wrap)]
        self.assertGreater(between.count("{") - between.count("}"), 0, "the wrap rule sits inside the 640px block")
        for want in ("#closedChats{flex:1 1 100%;min-width:0;", "#closedChats .btn{min-height:32px}", "#closedChats .chat{display:flex;align-items:center", "#closedChats .chat .what{flex:1 1 auto;min-width:0;"
                     "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}"):
            self.assertIn(want, style)


class ResumeAllClick(unittest.TestCase):
    def run_click(self, fail=None):
        text = DASHBOARD.read_text()
        start = text.index('$("closedChats")?.addEventListener("click"')
        src = text[start:text.index("async function loadRouting(", start)]
        fail_js = "null" if fail is None else json.dumps(fail)
        script = ("let handler; const $ = () => ({addEventListener: (t, f) => { handler = f; }});"
                  "let closedErr = '', renders = 0; const closedBusy = new Set(); const posts = []; let release;"
                  f"const fail = {fail_js};"
                  "const post = (url, body) => { posts.push([url, body]); return new Promise((res, rej) => { release = () => {"
                  " if (fail) { const e = new Error(fail[1]); e.status = fail[0]; rej(e); } else res({}); }; }); };"
                  "const getJson = async () => [];"
                  "const renderClosedChats = () => { renders++; };" + src +
                  "const b = {dataset: {act: 'resume-all'}, disabled: false, closest: s => s === '[data-session]' ? null : b};"
                  "(async () => { const p = handler({target: {closest: () => b}}); await new Promise(r => setTimeout(r, 0));"
                  " const mid = {disabled: b.disabled, busy: closedBusy.has('resume-all')};"
                  " handler({target: {closest: () => b}}); release(); await p;"
                  " console.log(JSON.stringify({mid, posts, disabled: b.disabled, busy: closedBusy.size, err: closedErr, renders})); })();")
        return node_run(script)

    def test_posts_and_disables_while_running(self):
        out = self.run_click()
        self.assertEqual(out["mid"], {"disabled": True, "busy": True})
        self.assertEqual(out["posts"], [["api/closed-chats/resume-all", {}]], "a second click while it runs posts nothing")
        self.assertEqual((out["disabled"], out["busy"], out["err"]), (False, 0, ""))

    def test_error_in_alert_line(self):
        self.assertEqual(self.run_click([500, "2 of 5 chats didn't open; they stay listed."])["err"],
                         "2 of 5 chats didn't open; they stay listed.")
        self.assertEqual(self.run_click([404, "no closed chats"])["err"], "No closed chats to resume.")


if __name__ == "__main__":
    unittest.main()
