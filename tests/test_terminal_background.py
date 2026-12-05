import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"


class TerminalOpensInBackground(unittest.TestCase):
    """Scrum's Ghostty windows never take focus from what Trevor is typing in (2026-11-10)."""

    def test_no_focus_steal(self):
        serve = (SKILL / "serve.py").read_text()
        new_window = re.search(r'NEW_WINDOW_SCRIPT = """(.*?)"""', serve, re.S).group(1)
        script = (SKILL / "job-window.applescript").read_text()
        grid = (SKILL / "ghostty-grid.applescript").read_text()
        # raise-only code: the raiseTerm handler and the doRaise-gated activate
        keep = re.sub(r"(?s)on raiseTerm\(t\).*?end raiseTerm", "", script)
        keep = keep.replace("if doRaise then activate", "")
        for name, text in (("job-window.applescript", keep), ("NEW_WINDOW_SCRIPT", new_window), ("ghostty-grid.applescript", grid)):
            self.assertIn('tell application "Ghostty"', text, name)
            self.assertNotRegex(text, r"(?m)^\s*(activate|focus)\b", name)
            self.assertNotRegex(text, r"\b(activate window|select tab)\b", name)
            self.assertNotIn("set index of", text, name)
        raise_code = re.search(r"(?s)on raiseTerm\(t\).*?end raiseTerm", script).group(0)
        self.assertRegex(raise_code, r"(?m)^\s*focus t$")
        self.assertRegex(raise_code, r"(?m)^\s*activate$")
        self.assertIn("my raiseTerm", script)
        self.assertEqual(script.count("my raiseTerm"), script.count("if doRaise then my raiseTerm"))
        self.assertEqual(script.count("if doRaise then activate"), 1)

if __name__ == "__main__":
    unittest.main()
