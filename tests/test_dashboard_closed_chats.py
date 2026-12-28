"""Closed chats (jobs 2412, 3259): the header's Chats · N button counts the chats left for Trevor (rows with a reason) and opens
the Chats dialog: Open top 4 (api/closed-chats/resume-top), then one row per left chat with its reason, Resume and Dismiss."""
import json, re, shutil, subprocess, unittest

from test_dashboard_ai_focus import DASHBOARD
from test_dashboard_machine_meter import fn_body


def node_run(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


def chats_source():
    """The Closed chats block of dashboard.html, plus its real esc helper."""
    text = DASHBOARD.read_text()
    start = text.index("let chatsBusy")
    esc = re.search(r"^const esc = .*$", text, re.M).group(0)
    return esc + "\n" + text[start:text.index("async function loadRouting(", start)]


STUBS = """
const handlers = {}; const posts = []; let release, fetches = 0, stored = [], opened = 0, replies = [];
const mk = (extra = {}) => ({hidden: true, disabled: false, textContent: '', innerHTML: '', ...extra});
const els = {};
for (const id of ['chatsBtn', 'chatsTop', 'chatsList', 'chatsPending', 'chatsError', 'chatsNote']) {
  els[id] = mk({addEventListener: (t, f) => { handlers[id] = f; }});
}
els.chats = {showModal: () => { opened++; }};
const $ = id => els[id];
const document = {querySelectorAll: () => [els.chatsTop]};
const post = (url, body) => { posts.push([url, body]); const [code, msg] = replies[posts.length - 1];
  return new Promise((res, rej) => { release = () => code === 200 ? res({message: msg}) : rej(Object.assign(new Error(msg), {status: code})); }); };
const getJson = async () => { fetches++; return stored; };
"""


def run(body):
    return node_run(f"{STUBS}{chats_source()}\n(async () => {{ {body} }})();")


ROWS = ("[{session: 'a', first: 'old ask', reason: 'Needs you: spends money', idleSince: 10},"
        " {session: 'b', first: 'new <b>ask</b> & \"q\"', reason: 'Filed <i>x</i>', idleSince: 30},"
        " {session: 'c', first: 'not judged', idleSince: 40}, {session: 'd', first: 'not judged either', idleSince: 50}]")


class ChatsButton(unittest.TestCase):
    def test_list_removed(self):
        text = DASHBOARD.read_text()
        for gone in ("closedChats", "closedChatsHtml", "closedHtml", "closedErr", "closedBusy", "closedResumeAll", "resume-all"):
            self.assertFalse(gone in text, f"{gone} is still in dashboard.html")
        self.assertIn('getJson("api/closed-chats", []).then(renderClosedChats)', fn_body(text, "poll"))

    def test_label_and_hidden(self):
        out = run("const out = [];"
                  f"for (const list of [{ROWS}, [{{session: 's1'}}], [], null, {{error: 'x'}}, [{{session: 's3', reason: 'r'}}]]) {{"
                  " renderClosedChats(list); out.push([els.chatsBtn.textContent, els.chatsBtn.hidden]); }"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(out, [["Chats · 2", False], ["Chats · 0", False], ["Chats · 0", True], ["Chats · 0", True],
                               ["Chats · 0", True], ["Chats · 1", False]])

    def test_markup_and_order(self):
        text = DASHBOARD.read_text()
        menu = text[text.index('<div id="menu">'):text.index("</header>")]
        self.assertRegex(menu, r'^<div id="menu">\s*<button class="btn" id="checksBtn" [^>]*>Checks</button>\s*'
                               r'<button class="btn" id="chatsBtn" type="button" hidden aria-haspopup="dialog" data-agent-hint="[^"]*Open top 4[^"]*">Chats</button>\s*'
                               r'<button class="btn" id="rankBtn"')
        style = text[:text.index("</style>")]
        self.assertIn("#checks .close,#checksBtn,#chatsBtn{min-height:44px;min-width:44px}", style)
        self.assertIn("#chats{width:min(640px,94vw);overscroll-behavior:contain}#chats .close,#chats .btn{min-height:44px;min-width:44px}", style)
        self.assertIn("@media (max-width:640px){#chats{width:100%;max-width:none;max-height:100dvh;border-radius:0;border-inline:0}#chats article{padding-inline:12px}}", style)
        desktop = re.search(r"@media \(min-width:641px\)\{([^\n]*)\}", style).group(1)
        self.assertIn("#checksBtn{order:4}#chatsBtn{order:4}#filter{order:5}", desktop)
        self.assertIn("Pipelines, AI-Settings, Checks, Chats, GitHub", text)
        body = text[text.index("<body>"):]
        self.assertNotRegex(body, r'<p class="error" id="checkoutAlert" role="alert" hidden></p>\s*<p class="error" id="chatsError"')
        self.assertRegex(body, r'<dialog id="chats" aria-label="Chats">\s*<div class="tabs"><b>Chats</b><button class="close" type="button" aria-label="Close">✕</button></div>\s*'
                               r'<article>\s*<p class="error" id="chatsError" role="alert" hidden></p>\s*<p id="chatsNote" role="status" hidden></p>\s*'
                               r'<button class="btn" id="chatsTop" type="button" [^>]*>Open top 4</button>\s*<ul id="chatsList"></ul>\s*<p id="chatsPending" hidden></p>')


class ChatsDialog(unittest.TestCase):
    def test_dialog_lists_only_left_chats_with_reasons(self):
        out = run(f"renderClosedChats({ROWS}); const before = opened; handlers.chatsBtn({{}});"
                  "const first = {html: els.chatsList.innerHTML, pending: [els.chatsPending.hidden, els.chatsPending.textContent], opened: opened - before};"
                  "renderClosedChats([{session: 'z', first: 'x'}]);"
                  "const none = {html: els.chatsList.innerHTML, pending: [els.chatsPending.hidden, els.chatsPending.textContent]};"
                  "renderClosedChats([]);"
                  "console.log(JSON.stringify({first, none, empty: els.chatsList.innerHTML, emptyPending: els.chatsPending.hidden}));")
        html = out["first"]["html"]
        self.assertEqual(out["first"]["opened"], 1)
        self.assertEqual(out["first"]["pending"], [False, "2 not sorted yet"])
        self.assertEqual(re.findall(r'<p class="chatFirst">(.*?)</p><p class="chatWhy">(.*?)</p>', html),
                         [("new &lt;b&gt;ask&lt;/b&gt; &amp; &quot;q&quot;", "Filed &lt;i&gt;x&lt;/i&gt;"),
                          ("old ask", "Needs you: spends money")], "newest first, escaped, rows with no reason left out")
        self.assertNotIn("not judged", html)
        self.assertEqual(html.count('data-chat="resume"'), 2)
        self.assertEqual(html.count('data-chat="dismiss"'), 2)
        self.assertIn('data-chat="resume" data-session="b">Resume</button>', html)
        self.assertEqual(out["none"], {"html": '<li class="note">Nothing needs you.</li>', "pending": [False, "1 not sorted yet"]})
        self.assertEqual((out["empty"], out["emptyPending"]), ('<li class="note">Nothing needs you.</li>', True))

    def test_row_buttons_post_resume_and_dismiss(self):
        out = run("replies = [[200, 'Chat reopened in a new Ghostty window.'], [200, 'ok'], [409, 'That chat is already open in another window.']];"
                  "stored = [{session: 'a', first: 'f', reason: 'r'}];"
                  "const btn = (kind, s) => ({dataset: {chat: kind, session: s}, disabled: false});"
                  "const click = b => handlers.chatsList({target: {closest: () => b}});"
                  "const seen = [];"
                  "for (const [kind, s] of [['resume', 'a'], ['dismiss', 'b'], ['resume', 'c']]) {"
                  " const b = btn(kind, s); click(b); await new Promise(r => setTimeout(r, 0));"
                  " const mid = {disabled: b.disabled, top: els.chatsTop.disabled}; click(btn('dismiss', 'x')); const midPosts = posts.length;"
                  " release(); await new Promise(r => setTimeout(r, 0)); await new Promise(r => setTimeout(r, 0));"
                  " seen.push({mid, midPosts, after: [b.disabled, els.chatsTop.disabled], err: [els.chatsError.hidden, els.chatsError.textContent],"
                  "  note: [els.chatsNote.hidden, els.chatsNote.textContent], label: els.chatsBtn.textContent}); }"
                  "console.log(JSON.stringify({seen, posts, fetches}));")
        self.assertEqual(out["posts"], [["api/closed-chats/resume", {"session": "a"}], ["api/closed-chats/dismiss", {"session": "b"}],
                                        ["api/closed-chats/resume", {"session": "c"}]], "a click while a post runs posts nothing")
        one, two, three = out["seen"]
        self.assertEqual([s["midPosts"] for s in out["seen"]], [1, 2, 3])
        for seen in out["seen"]:
            self.assertEqual(seen["mid"], {"disabled": True, "top": True})
            self.assertEqual(seen["after"], [False, False])
        self.assertEqual(one["note"], [False, "Chat reopened in a new Ghostty window."])
        self.assertEqual(two["note"], [False, "Dismissed."])
        self.assertEqual(two["err"][0], True)
        self.assertEqual(three["err"], [False, "That chat is already open in another window."])
        self.assertEqual((three["label"], out["fetches"]), ("Chats · 1", 3))


class ChatsTop(unittest.TestCase):
    def click(self, replies):
        """Clicks Open top 4 once per reply ([status, text]), clicking again while the post runs. State after each click."""
        return run(f"replies = {json.dumps(replies)};"
                   "stored = [{session: 's1', reason: 'r'}]; const seen = [];"
                   "for (let i = 0; i < replies.length; i++) {"
                   " const p = handlers.chatsTop({}); await new Promise(r => setTimeout(r, 0));"
                   " const mid = {disabled: els.chatsTop.disabled}; await handlers.chatsTop({}); const midPosts = posts.length;"
                   " release(); await p;"
                   " seen.push({mid, midPosts, disabled: els.chatsTop.disabled, err: [els.chatsError.hidden, els.chatsError.textContent],"
                   "  note: [els.chatsNote.hidden, els.chatsNote.textContent], label: els.chatsBtn.textContent}); }"
                   "console.log(JSON.stringify({seen, posts, fetches}));")

    def test_posts_and_disables_while_running(self):
        out = self.click([[200, "4 chats reopened in 1 Ghostty window."]])
        self.assertEqual(out["posts"], [["api/closed-chats/resume-top", {}]], "a second click while it runs posts nothing")
        one = out["seen"][0]
        self.assertEqual((one["mid"], one["midPosts"]), ({"disabled": True}, 1))
        self.assertFalse(one["disabled"])
        self.assertEqual(one["note"], [False, "4 chats reopened in 1 Ghostty window."])
        self.assertEqual((one["label"], out["fetches"]), ("Chats · 1", 1))

    def test_error_in_alert_line(self):
        one = self.click([[500, "1 of 4 chats didn't open; they stay listed."]])["seen"][0]
        self.assertEqual(one["err"], [False, "1 of 4 chats didn't open; they stay listed."])
        self.assertFalse(one["disabled"])

    def test_404_text_and_success_clears(self):
        missing, ok = self.click([[404, "no closed chats"], [200, "2 chats reopened in 1 Ghostty window."]])["seen"]
        self.assertEqual(missing["err"], [False, "No closed chats to resume."])
        self.assertEqual(ok["err"][0], True)
        self.assertEqual(ok["note"], [False, "2 chats reopened in 1 Ghostty window."])


if __name__ == "__main__":
    unittest.main()
