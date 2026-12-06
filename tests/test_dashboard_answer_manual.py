"""dashboard.html's answer() marks every answer POST as Trevor's own click (manual: true), so serve.py raises the job
window only for him; a scripted /answer sends no manual and opens behind."""
import re, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"


class AnswerPostsManual(unittest.TestCase):
    def test_answer_post_bodies_hold_manual_true(self):
        html = DASHBOARD.read_text()
        body = html[html.index("async function answer(key, k, note)"):html.index("// answer() end")]
        post = re.search(r"await post\(`api/p/\$\{enc\(job\.project\)\}/jobs/\$\{enc\(job\.id\)\}/answer`, (.*)\);", body).group(1)
        self.assertIn("{key: k, manual: true, cooldown_bypass: true}", post)  # without a note
        self.assertIn("{key: k, note, manual: true, cooldown_bypass: true}", post)  # with a note


if __name__ == "__main__":
    unittest.main()
