"""Job 3087: a CONFIRM card's stop box shows the question, where each {confirm:} tag sits, and the tag's choices with
the safe one marked Recommended; its typed-answer option opens the answer box."""
import re, unittest

from test_dashboard_stop_buttons import js

CARD = {"key": "p/031-confirm", "project": "p", "id": "031-confirm", "title": "Confirm: Which spatulas do we own?",
        "stage": "needs-human", "stopTitle": "CONFIRM", "updatedAt": "2026-01-01T00:00:00Z",
        "reason": "Which spatulas do we own? Until you answer, work goes on with the recommended option.",
        "question": "Which spatulas do we own? Until you answer, work goes on with the recommended option.",
        "options": [{"key": "a", "label": "the 3 in the photo", "command": "shell: board.py confirm-answer 031-confirm a"},
                    {"key": "b", "label": "none", "command": "shell: board.py confirm-answer 031-confirm b"},
                    {"key": "c", "label": "Type my own answer", "command": "shell: board.py confirm-answer 031-confirm c"}],
        "recommend": {"key": "a", "why": "it is the safe choice the tag names first"},
        "confirm": {"key": "which spatulas do we own?", "question": "Which spatulas do we own?",
                    "choices": ["the 3 in the photo", "none"],
                    "places": ["backlog.md {#ab12}", "jobs/050-order-spatulas/feature.md"],
                    "answers": {"a": "the 3 in the photo", "b": "none", "c": None}}}


class ConfirmCard(unittest.TestCase):
    def render(self, job):
        import json
        return js(f"const job = {json.dumps(job)}; out(stopBox(job)); "
                  "out(job.options.map(o => specAnswer(job, o)));")

    def test_card_shows_question_places_and_choices(self):
        box, asks = self.render(CARD)
        self.assertIn("<b>CONFIRM</b>", box)
        self.assertIn("<p>Which spatulas do we own? Until you answer, work goes on with the recommended option.</p>", box)
        self.assertIn("From: backlog.md {#ab12}, jobs/050-order-spatulas/feature.md</p>", box)
        labels = re.findall(r'data-answer="(\w)"[^>]*>([^<]*)', box)
        self.assertEqual(labels, [("a", "the 3 in the photo "), ("b", "none"), ("c", "Type my own answer")])
        self.assertIn('the 3 in the photo <span class="badge">Recommended</span></button>', box)
        self.assertEqual(box.count("Recommended</span>"), 1)
        self.assertEqual(asks, [False, False, True])  # only the typed option opens the answer box

    def test_batch_card_lists_each_question_and_its_safe_option(self):
        batch = {**CARD, "confirm": {**CARD["confirm"], "key": "batch:031-confirm", "answers": {"a": "x", "b": "y"},
                                      "batch": [{"key": "q1", "question": "Which glue?", "choices": ["wood glue", "epoxy"], "places": []},
                                                {"key": "q2", "question": "Which tape?", "choices": ["blue"], "places": []}]}}
        box, _ = self.render(batch)
        self.assertIn("<li>Which glue? <b>wood glue</b></li><li>Which tape? <b>blue</b></li>", box)
        self.assertIn("From: backlog.md {#ab12}", box)
        self.assertNotIn("<li>", self.render(CARD)[0])

    def test_other_stops_show_no_places(self):
        other = {**CARD, "stopTitle": "BUILDER_BLOCKED"}
        box, asks = self.render(other)
        self.assertNotIn("From: ", box)
        self.assertEqual(asks, [False, False, False])


if __name__ == "__main__":
    unittest.main()
