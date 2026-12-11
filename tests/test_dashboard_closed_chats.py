"""Closed chats (job 2412): one Chats · N button right after Checks in the header; a click posts
api/closed-chats/resume-top, which opens the 4 chats Jev ranks highest. The per-chat list (job 1983) is gone."""
import json, re, shutil, subprocess, unittest

from test_dashboard_ai_focus import DASHBOARD
from test_dashboard_machine_meter import fn_body


def node_run(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


class ChatsButton(unittest.TestCase):
    def test_list_removed(self):
        text = DASHBOARD.read_text()
        for gone in ("closedChats", "closedChatsHtml", "closedHtml", "closedErr", "closedBusy", "closedResumeAll", "resume-all"):
            self.assertFalse(gone in text, f"{gone} is still in dashboard.html")
        self.assertIn('getJson("api/closed-chats", []).then(renderClosedChats)', fn_body(text, "poll"))

    def test_label_and_hidden(self):
        text = DASHBOARD.read_text()
        src = text[text.index("function renderClosedChats("):text.index('$("chatsBtn")?.addEventListener(')]
        script = ("const b = {textContent: 'Chats', hidden: true}; const $ = id => id === 'chatsBtn' ? b : null; const out = [];" + src +
                  "for (const list of [[{session: 's1'}, {session: 's2'}], [], null, {error: 'x'}, [{session: 's3'}]]) {"
                  " renderClosedChats(list); out.push([b.textContent, b.hidden]); }"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(node_run(script), [["Chats · 2", False], ["Chats · 0", True], ["Chats · 0", True],
                                            ["Chats · 0", True], ["Chats · 1", False]])

    def test_markup_and_order(self):
        text = DASHBOARD.read_text()
        menu = text[text.index('<div id="menu">'):text.index("</header>")]
        self.assertRegex(menu, r'^<div id="menu">\s*<button class="btn" id="checksBtn" [^>]*>Checks</button>\s*'
                               r'<button class="btn" id="chatsBtn" type="button" hidden data-agent-hint="[^"]*resume-top[^"]*">Chats</button>\s*'
                               r'<button class="btn" id="rankBtn"')
        style = text[:text.index("</style>")]
        self.assertIn("#checks .close,#checksBtn,#chatsBtn{min-height:44px;min-width:44px}", style)
        desktop = re.search(r"@media \(min-width:641px\)\{([^\n]*)\}", style).group(1)
        self.assertIn("#checksBtn{order:4}#chatsBtn{order:4}#filter{order:5}", desktop)
        self.assertIn("Pipelines, AI-Settings, Checks, Chats, GitHub", text)
        body = text[text.index("<body>"):]
        self.assertRegex(body, r'<p class="error" id="checkoutAlert" role="alert" hidden></p>\s*'
                               r'<p class="error" id="chatsError" role="alert" hidden></p>\s*'
                               r'<p id="chatsNote" role="status" hidden></p>')


class ChatsClick(unittest.TestCase):
    def run_click(self, replies):
        """Clicks #chatsBtn once per reply ([status, text]: 200 resolves with {message: text}, else rejects), clicking a
        second time while the first post is still in flight. Returns the state seen mid-flight and after each click."""
        text = DASHBOARD.read_text()
        start = text.index("let chatsBusy")
        src = text[start:text.index("async function loadRouting(", start)]
        script = ("let handler; const posts = []; let release, refetches = 0;"
                  "const els = {chatsBtn: {disabled: false, hidden: false, textContent: '', addEventListener: (t, f) => { handler = f; }},"
                  " chatsError: {hidden: true, textContent: ''}, chatsNote: {hidden: true, textContent: ''}};"
                  "const $ = id => els[id];"
                  f"const replies = {json.dumps(replies)};"
                  "const post = (url, body) => { posts.push([url, body]); const [code, msg] = replies[posts.length - 1];"
                  " return new Promise((res, rej) => { release = () => code === 200 ? res({message: msg})"
                  " : rej(Object.assign(new Error(msg), {status: code})); }); };"
                  "const getJson = async () => { refetches++; return [{session: 's1'}]; };" + src +
                  "(async () => { const seen = [];"
                  " for (let i = 0; i < replies.length; i++) {"
                  "  const p = handler({}); await new Promise(r => setTimeout(r, 0));"
                  "  const mid = {disabled: els.chatsBtn.disabled}; await handler({}); const midPosts = posts.length;"
                  "  release(); await p;"
                  "  seen.push({mid, midPosts, disabled: els.chatsBtn.disabled, err: [els.chatsError.hidden, els.chatsError.textContent],"
                  "   note: [els.chatsNote.hidden, els.chatsNote.textContent], label: els.chatsBtn.textContent}); }"
                  " console.log(JSON.stringify({seen, posts, refetches})); })();")
        return node_run(script)

    def test_posts_and_disables_while_running(self):
        out = self.run_click([[200, "4 chats reopened in 1 Ghostty window."]])
        self.assertEqual(out["posts"], [["api/closed-chats/resume-top", {}]], "a second click while it runs posts nothing")
        one = out["seen"][0]
        self.assertEqual((one["mid"], one["midPosts"]), ({"disabled": True}, 1))
        self.assertFalse(one["disabled"])
        self.assertEqual(one["note"], [False, "4 chats reopened in 1 Ghostty window."])
        self.assertEqual((one["label"], out["refetches"]), ("Chats · 1", 1))

    def test_error_in_alert_line(self):
        one = self.run_click([[500, "1 of 4 chats didn't open; they stay listed."]])["seen"][0]
        self.assertEqual(one["err"], [False, "1 of 4 chats didn't open; they stay listed."])
        self.assertFalse(one["disabled"])

    def test_404_text_and_success_clears(self):
        missing, ok = self.run_click([[404, "no closed chats"], [200, "2 chats reopened in 1 Ghostty window."]])["seen"]
        self.assertEqual(missing["err"], [False, "No closed chats to resume."])
        self.assertEqual(ok["err"][0], True)
        self.assertEqual(ok["note"], [False, "2 chats reopened in 1 Ghostty window."])


if __name__ == "__main__":
    unittest.main()
