"""A job Trevor paused (board `paused` true) stays in its stage column: red outline, a `paused` badge, no stale text,
and Play instead of Pause in its panel."""
import json, re, unittest

from test_dashboard_job_modal import DASHBOARD, run


def section(start, end):
    text = DASHBOARD.read_text()
    return text[text.index(start):text.index(end)]


class PausedCard(unittest.TestCase):
    def test_card_css_uses_the_theme_red(self):
        css = section("<style>", "</style>")
        rule = re.search(r"\.card\.paused\{([^}]*)\}", css)
        self.assertIsNotNone(rule, ".card.paused rule missing")
        self.assertIn("border:2px solid var(--human)", rule.group(1))
        self.assertNotRegex(rule.group(1), r"#[0-9a-fA-F]{3,6}|rgb", "no raw colour")

    def test_card_markup(self):
        card = section("function card(job)", "function render(")
        self.assertIn('${hold ? " paused" : ""}', card)
        self.assertIn('${hold ? \'<span class="badge">paused</span>\' : ""}', card)
        self.assertIn("!hold && !held", card)  # a paused card is never stale
        self.assertIn('const colOf = job => job.stage === "aborted" ? "done" : job.stage === "needs-human" ? "needs-human" : isStalled(job) || limitHeld(job) ? "stalled"'
                      ' : playQueued(job) ? "waiting" : GROUPED[job.stage] || job.stage;', DASHBOARD.read_text())

    def test_play_branch_in_panel(self):
        self.assertTrue(run('heldByTrevor({stage: "build", paused: true})'))
        self.assertFalse(run('heldByTrevor({stage: "build", waiting: "question: x"})'))
        self.assertEqual(run('pauseForm({stage: "build", paused: true})'), "")
        self.assertEqual(run('playForm({stage: "build", paused: true, reason: "stalled in build: paused by Trevor. Fix: click Play."})'),
                         '<form data-act="resume"><button class="btn primary tall" type="submit">Play</button></form>')
        self.assertEqual(run('playForm({stage: "build", reason: "stalled in build: paused by Trevor. Fix: click Play."})'), "")
        body = section("function renderActions(job)", '$("actions").addEventListener("submit"')
        self.assertIn("playForm(job) + reopenForm(job)", body)

    def test_new_shape_stalled_card_not_stale(self):
        from test_dashboard_play_queued import run as render_run
        job = {"key": "p/030-n", "project": "p", "id": "030-n", "title": "New stall", "stage": "build", "stalled": True,
               "reason": "stalled: no live session", "updatedAt": "2026-01-01T00:00:00Z"}
        html, = render_run(f"out(card({json.dumps(job)}));")
        self.assertNotIn("human", re.search(r'<button class="([^"]*)"', html).group(1).split())
        self.assertNotIn("stale since", html)
        self.assertRegex(html, r'<span class="badge" data-agent-hint="[^"]+">stalled</span>')
        old, = render_run(f"out(card({json.dumps({**job, 'stalled': False})}));")
        self.assertIn("stale since", old)  # the contrast: the same job unflagged is stale
        queued, = render_run(f"out(card({json.dumps({**job, 'stalled': False, 'play_queued': True})}));")
        self.assertNotIn("stale since", queued)  # waiting its turn, not stuck

    def test_paused_child_waits_on_trevor(self):
        self.assertTrue(run('needsYou({stage: "build", paused: true})'))


if __name__ == "__main__":
    unittest.main()
