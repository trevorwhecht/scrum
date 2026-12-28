"""Job 2761: a needs-human job with `stuck` (serve.py stuck_tick's pass, or its failure) waits on Claude, not on Trevor:
it stays in the needs-human column (job 3406), marked Stuck, is never counted in a parent's
"Waiting on you in:", and its stop box offers no answer buttons. SPEC_QUESTION and EDIT_APPROVE stops stay put."""
import json, re, unittest

from test_dashboard_play_queued import column_of, run

BASE = {"project": "p", "stage": "needs-human", "updatedAt": "2026-12-19T10:00:00Z",
        "options": [{"key": "a", "label": "Try again", "command": "resume x"}, {"key": "b", "label": "Remove", "command": "abort x"}]}
STUCK = {**BASE, "key": "p/301-s", "id": "301-s", "title": "Drift", "stopTitle": "DATABASE_CHANGE", "stuck": True,
         "question": "Dev database drifted from main."}
SPEC = {**BASE, "key": "p/302-q", "id": "302-q", "title": "Wording", "stopTitle": "SPEC_QUESTION", "question": "Which wording?"}
EDIT = {**BASE, "key": "p/303-e", "id": "303-e", "title": "Clip", "stopTitle": "EDIT_APPROVE", "lane": "edit", "question": "Approve the cut?"}
PARENT = {"key": "p/300-p", "project": "p", "id": "300-p", "title": "Parent", "stage": "running", "lane": "runall",
          "children": ["301-s", "302-q"], "reason": "waiting on you in: 301-s, 302-q", "updatedAt": "2026-12-19T10:00:00Z"}


def heading(html, col):
    m = re.search(rf'data-col="{col}"><h2><span>([^<]*)</span> <span>· (\d+)</span></h2>', html)
    return (m[1], int(m[2])) if m else None


class StuckCard(unittest.TestCase):
    def test_col_of(self):
        (cols,) = run(f"out([colOf({json.dumps(STUCK)}), colOf({json.dumps(SPEC)}), colOf({json.dumps(EDIT)})]);")
        self.assertEqual(cols, ["needs-human", "needs-human", "needs-human"])

    def test_board_keeps_stuck_with_the_needs_human_jobs(self):
        html, labels, pick = run(f"""
            jobs = [{json.dumps(STUCK)}, {json.dumps(SPEC)}]; render();
            out(els.board.innerHTML); out(els.colPick.dataset.list.split("\\n")); out(els.colPick.value);""")
        self.assertEqual(column_of(html, "p/301-s"), "needs-human")
        self.assertEqual(column_of(html, "p/302-q"), "needs-human")
        self.assertIsNone(heading(html, "stuck"))
        self.assertEqual(heading(html, "needs-human"), ("needs-human", 2))
        self.assertIn("needs-human (2)", labels)
        self.assertEqual(pick, "needs-human")

    def test_phone_pick_lands_on_needs_human_for_a_stuck_job(self):
        html, pick = run(f"""jobs = [{json.dumps(STUCK)}]; render(); out(els.board.innerHTML); out(els.colPick.value);""")
        self.assertEqual(heading(html, "needs-human"), ("needs-human", 1))
        self.assertEqual(pick, "needs-human")

    def test_not_needs_you_and_no_answer_buttons(self):
        needs, note, card_html, box, status = run(f"""
            const s = {json.dumps(STUCK)}, q = {json.dumps(SPEC)}; jobs = [{json.dumps(PARENT)}, s, q];
            out([needsYou(s), needsYou(q)]); out(waitingNote(jobs[0], "meta")); out(card(s)); out(stopBox(s)); out(statusLine(s));""")
        self.assertEqual(needs, [False, True])
        self.assertEqual(note, '<span class="meta">Waiting on you in: 302-q</span>')
        self.assertIn('class="card human approve"', card_html)
        self.assertIn("DATABASE CHANGE", card_html)
        self.assertNotIn("data-answer", box)
        self.assertIn("Stuck: Claude clears", box)
        self.assertIn("Dev database drifted from main.", box)
        self.assertEqual(status, "Stuck, Claude clears it: Dev database drifted from main.")

    def test_spec_question_keeps_its_answer_buttons(self):
        (box,) = run(f"jobs = [{json.dumps(SPEC)}]; out(stopBox(jobs[0]));")
        self.assertEqual(box.count("data-answer"), 2)


if __name__ == "__main__":
    unittest.main()
