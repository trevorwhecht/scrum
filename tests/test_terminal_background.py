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
        # the one focus outside raiseTerm: back to the terminal that was focused before the new window (prevId)
        self.assertEqual(len(re.findall(r"(?m)^\s*focus p$", keep)), 1)
        keep = re.sub(r"(?s)repeat with p in terminals.*?end repeat", "", keep)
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

    def test_job_window_reuses_free_pane_first(self):
        script = (SKILL / "job-window.applescript").read_text()
        self.assertLess(script.index('serveCmd & " --free-panes"'), script.index("set cfg to new surface configuration"))
        self.assertIn("not doRaise", script)
        self.assertIn("is not prevId", script)  # skips Ghostty's focused terminal
        self.assertEqual(script.count('send key "c" modifiers "control"'), 2)
        self.assertLess(script.index("ps -t"), script.index("input text"))
        self.assertIn('return "reused "', script)
        reuse = script[script.index('serveCmd & " --free-panes"'):script.index("set cfg to new surface configuration")]
        self.assertNotRegex(reuse, r"(?m)^\s*(activate|focus)\b")


    def test_lane_terminal_command_carries_job_window_marker(self):
        newjob = (SKILL / "lanes" / "newjob.md").read_text()
        self.assertIn("job-window.applescript \"$REPO\" <id> keep '' env SCRUM_JOB_WINDOW=<id> claude '/trevskills-scrum lilguy <id>'", newjob)
        self.assertNotIn("keep '' claude", newjob)  # job_window_live needs the marker in claude's environment


if __name__ == "__main__":
    unittest.main()
