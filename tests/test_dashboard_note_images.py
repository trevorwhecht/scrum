"""Job 3200: a waiting job's note textareas (the option note, "Your answer" and Send back to builder) take a dropped or
pasted image: it uploads to that job's project and appends [screenshot: <path>] to the note, which a re-render keeps.
The stub DOM records the listeners #actions registers, so each test fires the page's own delegated handlers."""
import json, unittest
from pathlib import Path
from unittest import mock

import test_dashboard_play_queued as stub

ROOT = Path(__file__).resolve().parent.parent
STUBS = stub.STUBS.replace("addEventListener() {}, showModal()",
                           "on: {}, addEventListener(t, f) { (this.on[t] ||= []).push(f); }, showModal()")
ASK = {"key": "edit/056-cut", "project": "edit", "id": "056-cut", "title": "Cut", "stage": "needs-human",
       "reason": "CHANGES after 3 rounds.", "updatedAt": "2026-12-23T10:00:00Z",
       "options": [{"key": "a", "label": "Send back with a note", "command": "rework 056-cut"}]}
PLAIN = {**ASK, "options": []}  # no options: the box shows the Send back to builder form
TOKEN = "[screenshot: /s/attachments/aa.png]"

# The page under test: one open job, fake textareas and buttons found by #actions, a FileReader, and a fetch that
# records every POST and holds an upload until release() when `hold` is set.
PAGE = """
globalThis.FileReader = class { readAsDataURL(f) { this.result = "data:" + f.type + ";base64," + f.data; this.onload(); } };
const job = JOB; jobs = [job]; const v = $("viewer"); v.dataset.key = job.key; v.open = true;
const field = name => ({name, value: "", disabled: false, matches(s) { return s.includes(`[name="${name}"]`); }});
const note = field("note"), feedback = field("feedback"), line = {textContent: ""};
const send = {disabled: false}, back = {disabled: false}, talk = {disabled: false};
$("actions").querySelector = s => s === ":scope > .error" ? line : s.includes('name="note"') ? note : s.includes('name="feedback"') ? feedback : null;
$("actions").querySelectorAll = () => [send, back, talk];
const sent = []; let release = null, hold = false, reply = () => ({ok: true, status: 200, json: async () => ({path: "/s/attachments/aa.png"})});
fetchImpl = async (url, opts) => { sent.push([url, JSON.parse(opts.body)]); if (hold) await new Promise(r => release = r); return reply(); };
const tick = () => new Promise(r => setTimeout(r, 5));
const fire = (type, target, data) => { let stopped = false;
  const e = {target, preventDefault() { stopped = true; }, ...data};
  for (const f of $("actions").on[type] || []) f(e);
  return stopped; };
const type = (el, text) => { el.value = text; fire("input", el, {}); };
const png = {type: "image/png", data: "UE5H"};
const drop = (el, files) => fire("drop", el, {dataTransfer: {files}});
const paste = (el, files) => fire("paste", el, {clipboardData: {files}});
"""


def run(tail, job=ASK):
    with mock.patch.object(stub, "STUBS", STUBS):
        return stub.run(PAGE.replace("JOB", json.dumps(job)) + tail)


class NoteImages(unittest.TestCase):
    def test_dropped_image_posts_to_the_jobs_project_and_token_lands_in_the_note(self):
        prevented, sent, value, html = run("""
            await answer(job.key, "a"); type(note, "like this");
            out(drop(note, [png])); await tick();
            out(sent); out(note.value); out(stopBox(job));""")
        self.assertTrue(prevented)
        self.assertEqual(sent, [["api/p/edit/attachments", {"data": "UE5H", "type": "image/png"}]])
        self.assertEqual(value, f"like this {TOKEN}")
        self.assertIn(f">like this {TOKEN}</textarea>", html, "a re-render keeps the note and token")
        self.assertIn('<p class="note">Drop or paste images here</p>', html)

    def test_sent_answer_note_carries_the_token(self):
        sent, = run("""
            await answer(job.key, "a"); drop(note, [png]); await tick(); sent.length = 0;
            fire("click", {closest: s => s.includes("data-send") ? {dataset: {send: "a"}} : null}, {}); await tick();
            out(sent.slice(0, 1));""")
        self.assertEqual(sent, [["api/p/edit/jobs/056-cut/answer",
                                 {"key": "a", "note": TOKEN, "manual": True, "cooldown_bypass": True}]])

    def test_pasted_image_attaches_and_text_paste_or_drag_is_left_to_the_browser(self):
        a, b, c, posts, value = run("""
            await answer(job.key, "a");
            out(paste(note, [])); out(drop(note, [])); out(paste(note, [png])); await tick();
            out(sent.length); out(note.value);""")
        self.assertEqual((a, b, c, posts, value), (False, False, True, 1, TOKEN))

    def test_non_image_shows_the_error_and_posts_nothing(self):
        sent, shown, kept = run("""
            await answer(job.key, "a"); drop(note, [{type: "text/plain", data: ""}]); await tick();
            out(sent); out(line.textContent); out(actionError[job.key].msg);""")
        self.assertEqual((sent, shown, kept), ([], "Only images can be attached", "Only images can be attached"))

    def test_send_is_disabled_while_uploading_and_a_rerender_keeps_the_note(self):
        during, html, typed, after, value = run("""
            await answer(job.key, "a"); type(note, "one"); hold = true; drop(note, [png]); await tick();
            out(send.disabled); out(stopBox(job)); type(note, "one two"); out(answerState[job.key].note);
            release(); await tick(); out(send.disabled); out(stopBox(job));""")
        self.assertTrue(during)
        self.assertRegex(html, r'data-send="a" disabled>Send back<')
        self.assertNotRegex(html, r"<textarea[^>]* disabled>", "typing goes on during an upload")
        self.assertEqual(typed, "one two")
        self.assertFalse(after)
        self.assertIn(f">one two {TOKEN}</textarea>", value)

    def test_send_back_form_keeps_the_token_and_posts_it(self):
        value, during, html, posted, cleared = run("""
            type(feedback, "redo"); hold = true; drop(feedback, [png]); await tick();
            const busy = [send.disabled, actionsHtml(job, "")];
            release(); await tick(); hold = false;
            out(feedback.value); out(busy); out(actionsHtml(job, "")); sent.length = 0;
            const btn = {dataset: {}, textContent: "Send back to builder", disabled: false};
            const form = {dataset: {act: "rework"}, feedback, querySelector: () => btn};
            poll = async () => {};
            for (const f of $("actions").on.submit) await f({target: form, submitter: btn, preventDefault() {}});
            out(sent[0]); out(actionsHtml(job, ""));""", PLAIN)
        self.assertEqual(value, f"redo {TOKEN}")
        self.assertTrue(during[0])
        self.assertIn('<button class="btn" type="submit" disabled>Send back to builder</button>', during[1])
        self.assertRegex(during[1], r'data-act="discuss"[^>]* disabled>Discuss first<')
        self.assertIn(f">redo {TOKEN}</textarea>", html)
        self.assertIn('<p class="note">Drop or paste images here</p>', html)
        self.assertEqual(posted, ["api/p/edit/jobs/056-cut/rework", {"feedback": f"redo {TOKEN}", "cooldown_bypass": True}])
        self.assertNotIn("redo", cleared, "a sent note is not offered again")

    def test_upload_finishing_after_another_job_opened_stays_with_its_own_job(self):
        value, stored = run("""
            type(feedback, "redo"); hold = true; drop(feedback, [png]); await tick();
            v.dataset.key = "edit/other"; feedback.value = ""; release(); await tick();
            out(feedback.value); out(actionsHtml(job, ""));""", PLAIN)
        self.assertEqual(value, "")
        self.assertIn(f">redo {TOKEN}</textarea>", stored)

    def test_refused_upload_and_full_note_show_in_the_boxs_error_line(self):
        refused, full, value, free = run("""
            await answer(job.key, "a");
            reply = () => ({ok: false, status: 400, json: async () => ({error: "image is larger than 10 MB"})});
            drop(note, [png]); await tick(); out(line.textContent);
            reply = () => ({ok: true, status: 200, json: async () => ({path: "/s/attachments/aa.png"})});
            type(note, "x".repeat(1990)); drop(note, [png]); await tick();
            out(line.textContent); out(note.value.length); out(send.disabled);""")
        self.assertEqual((refused, full, value, free),
                         ("image is larger than 10 MB", "Note is too long to add another screenshot", 1990, False))

    def test_disabled_note_takes_no_upload_but_never_opens_the_file(self):
        prevented, sent = run("""
            await answer(job.key, "a"); note.disabled = true; out(drop(note, [png])); await tick(); out(sent);""")
        self.assertEqual((prevented, sent), (True, []))

    def test_upload_finishing_during_a_pending_answer_leaves_send_disabled(self):
        disabled, = run("""
            await answer(job.key, "a"); hold = true; drop(note, [png]); await tick();
            answerState[job.key].pending = "a"; release(); await tick(); out(send.disabled);""")
        self.assertTrue(disabled)

    def test_job_gone_from_the_board_uploads_nothing(self):
        prevented, sent = run("""
            await answer(job.key, "a"); jobs = []; out(drop(note, [png])); await tick(); out(sent);""")
        self.assertEqual((prevented, sent), (True, []))

    def test_upload_finishing_leaves_another_jobs_buttons_alone(self):
        disabled, = run("""
            hold = true; drop(feedback, [png]); await tick();
            v.dataset.key = "edit/other"; back.disabled = true; release(); await tick(); out(back.disabled);""", PLAIN)
        self.assertTrue(disabled)

    def test_other_textareas_keep_the_browsers_own_drop(self):
        prevented, over, sent = run("""
            const other = field("text");
            out(drop(other, [png])); out(fire("dragover", other, {})); await tick(); out(sent);""")
        self.assertEqual((prevented, over, sent), (False, False, []))


class EditLane(unittest.TestCase):
    def test_ledger_step_tells_the_builder_to_read_note_screenshots(self):
        text = (ROOT / "skills/trevskills-scrum/lanes/edit.md").read_text()
        ledger = text[text.index("**Ledger.**"):text.index("**Resume:**")]
        self.assertIn("each `[screenshot: <path>]` in a rework note is a reference image the builder's prompt lists by "
                      "path and the builder Reads", ledger)


if __name__ == "__main__":
    unittest.main()
