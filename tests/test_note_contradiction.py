"""note_contradiction.py (job 3037, merged from 3036): what happens when a new note disagrees with a saved line."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import note_contradiction as nc  # noqa: E402

TODAY = "2026-12-26"
THIRD_OLD = "- An auto run needs a third screen for the flash"
THIRD_NEW = "on an auto I wouldn't make a third screen, so the shirts go around once"


class NoteContradictionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.doc, self.log, self.questions = self.tmp / "press.md", self.tmp / "log.jsonl", self.tmp / "questions.json"
        self.text = f"# Press\n- Choke: 0.005\n{THIRD_OLD}\n"
        self.doc.write_text(self.text)

    def rows(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def replace(self, today=TODAY):
        return nc.apply_replace(self.doc, "- Choke: 0.005", "Choke: 0.02", today, self.log)

    def test_newer_number_replaces_by_itself(self):
        got = nc.classify("Choke: 0.005", "Choke: 0.02", clear=False, heavy=True, unsure=False, newer_value=True)
        self.assertEqual(got["outcome"], "replace")
        self.replace()
        self.assertEqual(self.doc.read_text(), f"# Press\n- 2026-12-26: Choke: 0.02\n{THIRD_OLD}\n")
        self.assertEqual([(r["before"], r["after"]) for r in self.rows()], [("- Choke: 0.005", "- 2026-12-26: Choke: 0.02")])

    def test_clear_reasons_replace_and_unsure_never_does(self):
        for flags in ({"corrected": True}, {"old_source": "guess"}, {"old_source": "agent"}):
            got = nc.classify("a", "b", clear=False, heavy=True, unsure=True, **flags)
            self.assertEqual(got["outcome"], "replace", flags)
        for heavy, want in ((True, "needs_human"), (False, "ask")):  # no evidence, both flags off, or both on: never picked silently
            for clear, unsure in ((False, False), (True, True), (False, True)):
                self.assertEqual(nc.classify("a", "b", clear=clear, heavy=heavy, unsure=unsure)["outcome"], want)
        with self.assertRaisesRegex(ValueError, "old_source is one of"):
            nc.classify("a", "b", clear=True, heavy=False, unsure=False, old_source="Trevor said")

    def test_undo_restores_old_line(self):
        self.replace()
        nc.undo_last(self.log)
        self.assertEqual(self.doc.read_text(), self.text)
        with self.assertRaisesRegex(ValueError, "nothing to undo"):
            nc.undo_last(self.log)

    def test_replace_retry_is_idempotent(self):
        first, again, next_day = self.replace(), self.replace(), self.replace("2026-12-27")
        self.assertEqual((again, next_day), (first, first))
        self.assertEqual(self.doc.read_text(), f"# Press\n- 2026-12-26: Choke: 0.02\n{THIRD_OLD}\n")
        self.assertEqual(len(self.rows()), 1)

    def test_replace_stopped_before_its_log_line_logs_on_the_retry(self):
        self.doc.write_text(f"# Press\n- 2026-12-26: Choke: 0.02\n{THIRD_OLD}\n")
        self.replace("2026-12-27")
        self.assertEqual([(r["before"], r["after"]) for r in self.rows()], [("- Choke: 0.005", "- 2026-12-26: Choke: 0.02")])

    def test_small_unsure_queues_question_keeps_old_line(self):
        got = nc.classify(THIRD_OLD, THIRD_NEW, clear=False, heavy=False, unsure=True)
        self.assertEqual(got["outcome"], "ask")
        ask = "Does an auto run still need the third screen?"
        first = nc.queue_question(self.questions, THIRD_OLD, THIRD_NEW, ask)
        self.assertEqual(nc.queue_question(self.questions, THIRD_OLD, THIRD_NEW, ask), first)
        nc.queue_question(self.questions, "- old", "new", "A later question?")
        self.assertEqual(len(json.loads(self.questions.read_text())), 2)
        self.assertEqual(nc.next_question(self.questions)["question"], ask)
        self.assertEqual(nc.next_question(self.questions)["question"], ask)  # until resolved
        nc.resolve_question(self.questions, first)
        self.assertEqual(nc.next_question(self.questions)["question"], "A later question?")
        with self.assertRaisesRegex(ValueError, "no open question"):
            nc.resolve_question(self.questions, first)
        self.assertEqual(self.doc.read_text(), self.text)

    def test_heavy_unsure_goes_to_needs_human(self):
        got = nc.classify("Rush orders cost 25% more", "Rush orders cost the same", clear=False, heavy=True, unsure=True)
        self.assertEqual(got["outcome"], "needs_human")
        nc.pick_text("Rush orders cost 25% more", "2026-11-02", "Rush orders cost the same", "x", "y", "a")
        self.assertEqual(self.doc.read_text(), self.text)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["press.md"])

    def test_pick_text_fits_the_ask(self):
        got = nc.pick_text("Rush orders cost 25% more", "2026-11-02", "Rush orders cost the same",
                           "Customers keep paying the rush fee", "Rush orders lose the fee", "b")
        for part in ("Rush orders cost 25% more", "2026-11-02", "Rush orders cost the same", "Recommended: b"):
            self.assertIn(part, got["question"])
        for part in ("Rush orders cost 25% more", "2026-11-02", "Rush orders cost the same", "Customers keep paying the rush fee",
                     "Rush orders lose the fee", "Keep the old line", "Use the new line", "Remove this job", "Recommended: b"):
            self.assertIn(part, got["stop_md"])

    def test_pick_text_cuts_long_words_and_paths(self):
        old = "see docs/pricing.md rule 12 " + "word " * 60
        got = nc.pick_text(old, "2026-11-02", "new " * 60, "x", "y", "a")
        self.assertLessEqual(len(got["question"].split()), 40)
        self.assertNotIn("/", got["question"])
        self.assertNotIn("rule 12", got["question"])
        self.assertIn(old.strip(), got["stop_md"])
        self.assertIn('a) "red and/or 1/2 inch"', nc.pick_text("red and/or 1/2 inch", "", "blue", "x", "y", "a")["question"])
        with self.assertRaisesRegex(ValueError, "recommended is a or b"):
            nc.pick_text("x", "2026-11-02", "y", "x", "y", "c")

    def test_the_date_goes_behind_the_row_heading_or_list_mark(self):
        for old, new, want in (
            ("| Red | 230 |", "| Red | 240 |", "| 2026-12-26: Red | 240 |"),
            ("| 2026-11-02: Red | 230 |", "| Red | 240 |", "| 2026-12-26: Red | 240 |"),
            ("### Cure at 320 F", "### Cure at 330 F", "### 2026-12-26: Cure at 330 F"),
            ("  - Cure at 320 F", "Cure at 330 F", "  - 2026-12-26: Cure at 330 F"),
            ("2. Cure at 320 F", "2. Cure at 330 F", "2. 2026-12-26: Cure at 330 F"),
            ("Cure at 320 F", "#10 envelopes cure at 330 F", "2026-12-26: #10 envelopes cure at 330 F"),
        ):
            with self.subTest(old):
                self.doc.write_text(f"top\n{old}\nend\n")
                change = nc.apply_replace(self.doc, old, new, TODAY, self.log)
                self.assertEqual(self.doc.read_text(), f"top\n{want}\nend\n")
                self.assertEqual(nc.apply_replace(self.doc, old, new, "2026-12-27", self.log), change)
                nc.undo_last(self.log)
                self.assertEqual(self.doc.read_text(), f"top\n{old}\nend\n")

    def test_a_table_row_is_replaced_by_a_whole_row(self):
        self.doc.write_text("| Red | 230 |\n")
        with self.assertRaisesRegex(ValueError, "whole row"):
            nc.apply_replace(self.doc, "| Red | 230 |", "Red is 240", TODAY, self.log)
        self.assertEqual(self.doc.read_text(), "| Red | 230 |\n")

    def test_heavy_but_clear_replaces(self):
        got = nc.classify("Rush orders cost 25% more", "Rush orders cost 30% more", clear=True, heavy=True, unsure=False)
        self.assertEqual(got["outcome"], "replace")

    def test_never_both_lines(self):
        self.replace()
        text = self.doc.read_text()
        self.assertNotIn("0.005", text)
        self.assertEqual(text.count("0.02"), 1)
        self.doc.write_text("- Choke: 0.005\n- 2026-12-26: Choke: 0.02\n")  # both already there: refuse, never add a third
        with self.assertRaisesRegex(ValueError, "already holds both lines"):
            self.replace()

    def test_bad_input_changes_nothing(self):
        cases = (("- Choke: 0.9", "Choke: 0.02", self.text, "old line is not in"),
                 ("- Choke: 0.005", "  ", self.text, "new line is empty"),
                 ("- Choke: 0.005", "- ", self.text, "new line is empty"),
                 ("- Choke: 0.005", "one\ntwo", self.text, "one line"),
                 ("- Choke: 0.005", "Choke: 0.005", self.text, "same as the old"),
                 ("- Choke: 0.005", "Choke: 0.02", "- Choke: 0.005\n- Choke: 0.005\n", "is there 2 times"))
        for old, new, text, why in cases:
            with self.subTest(old=old, new=new):
                self.doc.write_text(text)
                with self.assertRaisesRegex(ValueError, why):
                    nc.apply_replace(self.doc, old, new, TODAY, self.log)
                self.assertEqual(self.doc.read_text(), text)
                self.assertFalse(self.log.exists())

    def test_command_line(self):
        def run(*args):
            return subprocess.run([sys.executable, str(SKILL / "note_contradiction.py"), *args], capture_output=True, text=True)
        out = run("classify", "Choke: 0.005", "Choke: 0.02", "--heavy", "--unsure")
        self.assertEqual(json.loads(out.stdout)["outcome"], "needs_human")
        bad = run("replace", str(self.doc), "- Choke: 0.9", "x", "--log", str(self.log))
        self.assertEqual(bad.returncode, 1)
        self.assertIn("old line is not in", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)


if __name__ == "__main__":
    unittest.main()
