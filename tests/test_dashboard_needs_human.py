"""Job 3406: every needs-human job's card is green, and a queued one keeps its question and answer buttons."""
import json, re, unittest

from test_dashboard_play_queued import run

BASE = {"project": "p", "stage": "needs-human", "reason": "CHANGES after 3 rounds.", "updatedAt": "2026-12-27T10:00:00Z"}
QUEUED_AT = "2026-12-27T10:05:00Z"
OPTIONS = [{"key": "a", "label": "Approve this cut", "command": "approve 601-q"},
           {"key": "b", "label": "Send back with a note", "command": "rework 601-q \"notes\""},
           {"key": "c", "label": "Remove this job", "command": "abort 601-q --cascade"}]


def job(job_id, **fields):
    return {**BASE, "key": f"p/{job_id}", "id": job_id, "title": job_id, **fields}


def classes(card):
    return re.match(r'<button class="([^"]*)"', card).group(1).split()


class NeedsHuman(unittest.TestCase):
    def test_needs_human_cards_are_green(self):
        green = [job("501-ask"), job("502-titled", stopTitle="MERGE_CONFLICT"), job("503-answering"), job("504-rework"),
                 job("505-shop", shop=4321), job("506-runner", runner="api"), job("507-queued", play_queued=QUEUED_AT),
                 job("508-stuck", stuck=True, question="Dev database drifted."),
                 job("509-legacy", reason="stalled in plan: x. Fix: click Resume.")]
        prompt = job("510-prompt", stage="build", waiting="permission: Bash", reason=None)
        cards, statuses = run(f"""runs = {{"p/503-answering": {{alive: true, action: "answer"}}, "p/504-rework": {{alive: true, action: "rework"}}}};
            const all = {json.dumps(green + [prompt])}; out(all.map(card)); out(all.map(statusLine));""")
        for j, card in zip(green, cards):
            with self.subTest(job=j["id"]):
                self.assertLessEqual({"card", "human", "approve"}, set(classes(card)))
        self.assertIn("human", classes(cards[-1]))
        self.assertNotIn("approve", classes(cards[-1]))
        self.assertEqual(statuses[7], "Stuck, Claude clears it: Dev database drifted.")
        self.assertIn('<span class="status">Stuck, Claude clears it: Dev database drifted.</span>', cards[7])
        self.assertIn('<span class="badge">MERGE CONFLICT</span>', cards[1])

    def test_queued_needs_human_job_shows_question_and_options(self):
        queued = job("601-q", play_queued=QUEUED_AT, queued_launch={"action": "resume", "stage": "needs-human"},
                     question="Keep the inverted print?", page="view.html", worktree="/w",
                     preview=[{"n": 0, "name": "v2.jpg", "type": "image"}], options=OPTIONS[1:])
        box, actions = run(f"""jobs = [{json.dumps(queued)}]; runs = {{}}; out(stopBox(jobs[0]));
            renderActions(jobs[0]); out(els.actions.innerHTML);""")
        self.assertIn("<p>Keep the inverted print?</p>", box)
        self.assertIn('href="api/p/p/jobs/601-q/page/view.html" target="_blank" rel="noopener">Open the page', box)
        self.assertIn('src="api/p/p/jobs/601-q/preview/0"', box)
        self.assertEqual(re.findall(r'data-answer="(\w)"', box), ["b", "c"])
        self.assertIn("Send back with a note", box)
        self.assertIn('<button class="btn primary tall" type="submit">Start now</button>', actions)
        self.assertIn('<p class="note" role="status">queued, starts next</p>', actions)

    def test_queued_job_hides_approve_and_warns_on_replace(self):
        base = job("601-q", question="Keep the inverted print?", options=OPTIONS, recommend={"key": "a", "why": "it passed review"})
        rework = {**base, "play_queued": QUEUED_AT, "queued_launch": {"action": "rework", "stage": "needs-human"}}
        approve = {**base, "play_queued": QUEUED_AT, "queued_launch": {"action": "approve", "stage": "needs-human"}}
        card = {"draft_id": "d1", "person": "Sam", "channel": "text", "text": "Hi"}
        boxes = run(f"""runs = {{}}; out(stopBox({json.dumps(rework)})); out(stopBox({json.dumps(approve)}));
            out(stopBox({json.dumps(base)})); out(stopBox({json.dumps({**rework, "draftCard": card})}));
            out(stopBox({json.dumps({**base, "draftCard": card})}));""")
        queued_rework, queued_approve, plain, draft, plain_draft = boxes
        warning = "A send-back is already queued. Picking here replaces it."
        for box in (queued_rework, queued_approve, draft):
            self.assertEqual(re.findall(r'data-answer="(\w)"', box), ["b", "c"])
            self.assertNotIn("it passed review", box)
        self.assertEqual(re.findall(r'data-answer="(\w)"', plain), ["a", "b", "c"])
        self.assertEqual(re.findall(r'data-answer="(\w)"', plain_draft), ["a", "b", "c"])
        self.assertIn(warning, queued_rework)
        self.assertIn(warning, draft)
        for box in (queued_approve, plain, plain_draft):
            self.assertNotIn("send-back is already queued", box)

    def test_queued_draft_card_has_no_send(self):
        base = job("603-d", options=OPTIONS, draftCard={"draft_id": "d1", "person": "Sam", "channel": "text", "text": "Hi"})
        queued = {**base, "play_queued": QUEUED_AT, "queued_launch": {"action": "resume", "stage": "needs-human"}}
        waiting, unqueued = run(f"runs = {{}}; out(stopBox({json.dumps(queued)})); out(stopBox({json.dumps(base)}));")
        self.assertNotIn('data-draft="send"', waiting)
        self.assertIn('data-draft="back"', waiting)
        self.assertRegex(waiting, r'<textarea name="draft"[^>]* disabled>')
        self.assertNotRegex(waiting, r'<textarea name="redraft"[^>]* disabled>')
        self.assertIn('data-draft="send"', unqueued)
        self.assertIn('data-draft="back"', unqueued)
        self.assertNotRegex(unqueued, r'<textarea name="draft"[^>]* disabled>')

    def test_legacy_stalled_job_keeps_resume_without_stop_box(self):
        legacy = job("602-l", reason="stalled in plan: x. Fix: click Resume.", worktree="/w", options=OPTIONS)
        queued = {**legacy, "play_queued": QUEUED_AT, "queued_launch": {"action": "resume", "stage": "needs-human"}}
        got = run(f"""runs = {{}}; const all = {json.dumps([legacy, queued])};
            for (const j of all) {{ jobs = [j]; out(stopBox(j)); renderActions(j); out(els.actions.innerHTML); }}""")
        self.assertEqual(got[0::2], ["", ""])
        self.assertIn('<button class="btn primary tall" type="submit">Resume</button>', got[1])
        self.assertIn('<button class="btn primary tall" type="submit">Start now</button>', got[3])


if __name__ == "__main__":
    unittest.main()
