"""Job 3311: the header #notesBtn opens the #notes dialog, the note log from GET /api/notes with an Undo for each change
that can be taken back (POST /api/notes/undo). The functions run under node against fake elements."""
import json, re, shutil, subprocess, unittest

from test_dashboard_job_modal import DASHBOARD

START, END = "// Notes log (job 3311)", "// End of Notes log"
STALE = "Dashboard server is out of date. Restart serve.py."


def run(calls, pre=""):
    """Runs `pre` (JS), the Notes block under node, then `calls` (JS), and returns the fake elements as JSON."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    lines = [l for l in text.splitlines() if l.startswith(("const esc = ", "const diffHtml = ", "const shortPath = "))]
    block = text[text.index(START):text.index(END)]
    script = (
        "const els = {ntList: {innerHTML: '', querySelectorAll: () => []}, ntError: {textContent: ''}};\n"
        "const $ = id => els[id] || null;\nconst STALE = %s;\n" % json.dumps(STALE)
        + "\n".join(lines) + f"\n{pre}\n{block}\n"
        f"(async () => {{ {calls}\n"
        "console.log(JSON.stringify({list: els.ntList.innerHTML, error: els.ntError.textContent, seen: typeof seen === 'undefined' ? null : seen})); })();")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


def change(i, state, **more):
    return {"id": f"c{i}", "at": 1766800000 + i, "text": f"note {i}", "file": f"/Users/me/Developer/repos/shop/press{i}.md",
            "before": "- old line", "after": "- new line", "action": "updated", "state": state, "job": None, **more}


def render(data):
    return run(f"notesData = {json.dumps(data)}; renderNotes();")


class NotesRowsTest(unittest.TestCase):
    def test_notes_rows_by_state(self):
        rows = [change(1, "can_undo"), change(2, "sent", job="3320-undo-x"), change(3, "undone"), change(4, "gone"), change(5, "none", action="already had it")]
        html = render({"changes": rows, "total": 5})["list"]
        parts = html.split('<div class="prop" ')[1:]
        self.assertEqual(len(parts), 5)
        self.assertIn('data-id="c1"', parts[0])
        self.assertIn(">Undo</button>", parts[0])
        self.assertIn("Undo sent · job 3320</span>", parts[1])
        self.assertIn('<span class="note">Undone</span>', parts[2])
        self.assertIn("Line changed or not in the file yet", parts[3])
        for i in (1, 2, 3, 4):
            self.assertNotIn("<button", parts[i])
        self.assertNotIn("Undo sent", parts[4])
        self.assertNotIn("Undone", parts[4])
        self.assertNotIn("Line changed", parts[4])
        self.assertIn('<span class="chip">already had it</span>', parts[4])
        self.assertIn('<span class="path" title="/Users/me/Developer/repos/shop/press1.md">shop/press1.md</span>', parts[0])
        self.assertIn("<span>note 1</span>", parts[0])
        self.assertIn('<pre>- old line</pre>', parts[0])
        self.assertIn('<pre>- new line</pre>', parts[0])
        self.assertNotIn("undefined", html)

    def test_log_text_is_escaped(self):
        html = render({"changes": [change(1, "can_undo", text="<b>x</b>", before="<i>", after="a&b", file="/x/<y>.md", action="<s>")], "total": 1})["list"]
        for raw in ("<b>x", "<i>", "a&b", "<y>", "<s>"):
            self.assertNotIn(raw, html)
        for esc in ("&lt;b&gt;x&lt;/b&gt;", "<pre>&lt;i&gt;</pre>", "a&amp;b", "&lt;y&gt;.md", "&lt;s&gt;"):
            self.assertIn(esc, html)

    def test_notes_empty_error_and_capped(self):
        self.assertIn("Loading…", run("renderNotes();")["list"])
        self.assertIn('<p class="empty">No notes filed yet</p>', render({"changes": [], "total": 0})["list"])
        rows = [change(i, "none") for i in range(100)]
        capped = render({"changes": rows, "total": 130})["list"]
        self.assertIn("Newest 100 of 130", capped)
        self.assertNotIn("Newest", render({"changes": rows, "total": 100})["list"])

        def load(status, body):
            fetch = f"const fetch = async () => ({{status: {status}, ok: {str(status < 300).lower()}, json: async () => ({json.dumps(body)})}});"
            return run("await loadNotes();", fetch)
        got = load(404, {})
        self.assertEqual((got["error"], got["list"]), (STALE, ""))
        got = load(503, {"error": "Couldn't read the note log: bad line"})
        self.assertEqual((got["error"], got["list"]), ("Couldn't read the note log: bad line", ""))
        got = load(200, {"changes": [change(1, "none")], "total": 1})
        self.assertEqual(got["error"], "")
        self.assertIn("note 1", got["list"])
        got = run("await loadNotes();", "const fetch = async () => { throw new Error('offline'); };")
        self.assertEqual(got["error"], "Couldn't load the notes.")


class OverlapTest(unittest.TestCase):
    def test_older_reply_arriving_last_is_dropped(self):
        pre = """const replies = [];
const fetch = () => new Promise(res => replies.push(res));
const reply = (res, n) => res({status: 200, ok: true, json: async () => ({changes: [%s], total: 1})});
""" % json.dumps(change(1, "can_undo")).replace("note 1", "OLDREPLY")
        calls = """const a = loadNotes(); const b = loadNotes();
const mk = text => ({status: 200, ok: true, json: async () => ({changes: [{id: 'c9', at: 1766800000, text, file: '/x/y.md', before: '', after: '', action: 'updated', state: 'undone', job: null}], total: 1})});
replies[1](mk('NEWREPLY')); await b; replies[0](mk('OLDREPLY')); await a;"""
        got = run(calls, pre)
        self.assertIn("NEWREPLY", got["list"])
        self.assertNotIn("OLDREPLY", got["list"])


class UndoClickTest(unittest.TestCase):
    PRE = """
let seen = [];
const rows = {changes: [%s], total: 1};
const fetch = async () => ({status: 200, ok: true, json: async () => rows});
"""

    def go(self, post):
        pre = self.PRE % json.dumps(change(1, "can_undo")) + post
        return run("notesData = rows; renderNotes(); await undoNote('c1');", pre)

    def test_undo_click_success_and_failure(self):
        ok = self.go("""const post = async (url, body) => { seen.push([url, body, els.ntList.innerHTML.includes('aria-busy="true"')]);
          rows.changes[0].state = 'undone'; return {}; };""")
        self.assertEqual(ok["seen"], [["api/notes/undo", {"id": "c1"}, True]])  # disabled with the spinner while it is out
        self.assertIn('<span class="note">Undone</span>', ok["list"])
        self.assertNotIn("<button", ok["list"])
        bad = self.go("""const post = async () => { throw new Error('the file no longer holds that line; nothing was changed'); };""")
        self.assertIn('<p class="error" role="alert">the file no longer holds that line; nothing was changed</p>', bad["list"])
        self.assertIn("data-undo>Undo</button>", bad["list"])  # enabled again, so it can be retried
        self.assertNotIn("aria-busy", bad["list"])
        self.assertNotIn("disabled", bad["list"])


class HeaderTest(unittest.TestCase):
    def test_button_dialog_and_wiring(self):
        text = DASHBOARD.read_text()
        header = text[text.index("<header>"):text.index("</header>")]
        ids = re.findall(r'<button class="btn" id="(\w+)"', header)
        self.assertEqual(ids[ids.index("digestBtn") + 1], "notesBtn")
        menu = text[text.index('<div id="menu">'):]
        self.assertIn('id="notesBtn"', menu[:menu.index("</div>")])
        self.assertIn("#digestBtn{order:10}#notesBtn{order:10}", text)
        self.assertRegex(text, r'<dialog id="notes" aria-label="Notes">\s*<div class="tabs"><b>Notes</b>')
        self.assertIn("#digest,#notes,#backlog,#viewer", text)
        self.assertIn("#digest article,#notes article,#backlog article", text)
        wiring = text[text.index(END):]
        self.assertIn('$("notesBtn").addEventListener("click", () => { notesData = null; notesError = ""; renderNotes(); $("notes").showModal(); loadNotes(); });', wiring)
        poll = text[text.index("async function poll()"):]
        self.assertNotIn("api/notes", poll[:poll.index("\n}\n")])


if __name__ == "__main__":
    unittest.main()
