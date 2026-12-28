"""Job 3251: a send-approval card's stop box (serve.py draft_card): person, channel, order link, the whole words in an
editable box with Send, an empty note box with Send back; typed text survives a poll re-render and a refused POST."""
import json, re, unittest

from test_dashboard_stop_buttons import js

LONG = "Hi Nick, your order is ready. " * 40 + "THE END <b>not bold</b> & more"
CARD = {"draft_id": "0123456789abcdef", "person": "Nick Poma", "channel": "text", "to": "", "text": LONG,
        "subject": "", "cc": [], "attach": [], "orderUrl": "https://www.onewitharts.com/order/12345"}
JOB = {"key": "p/031-nick", "project": "p", "id": "031-nick", "title": "Text Nick", "stage": "needs-human", "lane": "task",
       "stopTitle": "BUILDER_BLOCKED", "updatedAt": "2026-01-01T00:00:00Z",
       "reason": "Send to Nick by text: Hi Nick, your or...", "question": "Send to Nick by text: Hi Nick, your or... Full exact words are in the stop.md tab",
       "options": [{"key": "a", "label": "Send these words", "command": "resume 031-nick"},
                   {"key": "b", "label": "Remove this job", "command": "abort 031-nick --cascade"}],
       "recommend": {"key": "a", "why": "the draft is ready"}, "draftCard": CARD}
VIEWER = {**JOB, "key": "p/020-q", "id": "020-q"}  # the harness's open modal is p/020-q


def run(tail, job=VIEWER):
    return js(f"jobs = [{json.dumps(job)}]; {tail}")


class DraftCardBox(unittest.TestCase):
    def test_card_shows_who_order_and_the_whole_words(self):
        box, = run("out(stopBox(jobs[0]));")
        self.assertIn("<p>Nick Poma by text</p>", box)
        self.assertIn('<a href="https://www.onewitharts.com/order/12345" target="_blank" rel="noopener">', box)
        words = re.search(r'<textarea name="draft"[^>]*>(.*?)</textarea>', box, re.S).group(1)
        self.assertEqual(words, LONG.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))  # whole, escaped, never cut
        self.assertIn('data-draft="send"', box)
        self.assertIn(">Send</button>", box)
        self.assertRegex(box, r'<textarea name="redraft"[^>]*maxlength="2000"[^>]*></textarea>')  # empty note box
        self.assertIn('data-draft="back"', box)
        self.assertIn(">Send back</button>", box)
        self.assertNotIn("stop.md tab", box)
        self.assertNotIn("Send these words", box)
        self.assertNotIn("Recommended", box)
        self.assertNotIn("the draft is ready", box)
        self.assertEqual(re.findall(r'data-answer="(\w)"', box), ["b"])
        self.assertIn("Remove this job", box)

    def test_new_email_shows_to_subject_cc_and_attachment_names(self):
        card = {**CARD, "channel": "gmail", "to": "nick@example.com", "subject": "Your proof", "cc": ["a@x.com", "b@x.com"],
                "attach": ["front.pdf", "back.png"], "orderUrl": None}
        box, = run("out(stopBox(jobs[0]));", {**VIEWER, "draftCard": card})
        self.assertIn("<p>Nick Poma by gmail (nick@example.com)</p>", box)
        self.assertIn("Subject: Your proof</p>", box)
        self.assertIn("Cc: a@x.com, b@x.com</p>", box)
        self.assertIn("Attachments: front.pdf, back.png</p>", box)
        self.assertNotIn("onewitharts.com/order", box)
        plain, = run("out(stopBox(jobs[0]));")
        self.assertNotIn("Subject:", plain)
        self.assertNotIn("Cc:", plain)
        self.assertNotIn("Attachments:", plain)

    def test_a_job_without_a_card_keeps_the_old_box_and_shows_a_note(self):
        old = {k: v for k, v in VIEWER.items() if k != "draftCard"}
        box, = run("out(stopBox(jobs[0]));", {**old, "draftCardNote": "That draft was already sent, so there is nothing left to approve here."})
        self.assertIn("Full exact words are in the stop.md tab", box)
        self.assertIn('<p class="note">That draft was already sent, so there is nothing left to approve here.</p>', box)
        self.assertEqual(re.findall(r'data-answer="(\w)"', box), ["a", "b"])
        self.assertNotIn("data-draft", box)
        self.assertNotIn('class="note">undefined', run("out(stopBox(jobs[0]));", old)[0])


class DraftCardPosts(unittest.TestCase):
    CLICK = 'await handlers.click({target: {closest: s => s.includes("data-draft") ? {dataset: {draft: "%s"}} : null}}); await new Promise(r => setTimeout(r, 0));'
    INPUT = 'handlers.input({target: {matches: s => s.includes("data-draft-field"), dataset: {draftField: "%s"}, value: %s}});'

    def test_send_posts_the_box_words_and_the_card_draft_id(self):
        posted, = run('noteValue = "Edited words\\nline two"; ' + self.CLICK % "send" + " out(posted);")
        self.assertEqual(posted, [["api/p/p/jobs/020-q/send-draft",
                                   {"draft_id": "0123456789abcdef", "text": "Edited words\nline two", "manual": True, "cooldown_bypass": True}]])

    def test_send_back_posts_the_note_as_a_rework(self):
        posted, = run('noteValue = "Make it shorter"; ' + self.CLICK % "back" + " out(posted);")
        self.assertEqual(posted, [["api/p/p/jobs/020-q/rework", {"feedback": "Make it shorter", "manual": True, "cooldown_bypass": True}]])

    def test_blank_note_posts_nothing_and_says_why(self):
        posted, err = run('noteValue = "  "; ' + self.CLICK % "back" + " out([posted.length, errP.textContent]);")[0]
        self.assertEqual((posted, err), (0, "Type what should change first."))

    def test_typed_words_survive_a_poll_re_render_and_a_refused_post(self):
        box, refused, err, again = run(
            self.INPUT % ("text", '"my own words"') + self.INPUT % ("note", '"shorter please"')
            + 'const typed = stopBox(jobs[0]); noteValue = "my own words"; postFails = "this card shows an older draft"; '
            + self.CLICK % "send" + 'const failed = stopHtml; out(typed); out(failed); out(errP.textContent); '
            + 'postFails = null; out(stopBox(jobs[0]));')
        for html in (box, refused, again):
            self.assertIn(">my own words</textarea>", html)
            self.assertIn(">shorter please</textarea>", html)
        self.assertEqual(err, "this card shows an older draft")
        self.assertNotIn("disabled", refused)  # a refused POST gives the buttons back
        self.assertNotIn("Sending", refused)

    def test_a_newer_draft_starts_from_its_own_words(self):
        old, new = run(
            self.INPUT % ("text", '"stale edits"') + 'out(stopBox(jobs[0])); '
            + 'jobs[0].draftCard = {...jobs[0].draftCard, draft_id: "fedcba9876543210", text: "Fresh draft"}; out(stopBox(jobs[0]));')
        self.assertIn(">stale edits</textarea>", old)
        self.assertIn(">Fresh draft</textarea>", new)
        self.assertNotIn("stale edits", new)

    def test_a_second_click_while_sending_posts_once(self):
        sent, pending = run('let release; postWait = new Promise(r => release = r); const first = handlers.click({target: {closest: s => s.includes("data-draft") ? {dataset: {draft: "send"}} : null}});'
                            ' await new Promise(r => setTimeout(r, 0)); ' + self.CLICK % "send"
                            + ' out(posted.length); out(stopHtml); release(); await first;')
        self.assertEqual(sent, 1)
        self.assertIn("Sending…", pending)
        self.assertEqual(pending.count("disabled"), 5)  # both boxes, both buttons and Remove this job


if __name__ == "__main__":
    unittest.main()
