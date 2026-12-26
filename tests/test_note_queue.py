"""note_queue.py (job 3037): the phone notes queue, its batches, filing, log and undo, and serve.py's note_tick."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
import board  # noqa: E402
import note_contradiction  # noqa: E402
import note_filing  # noqa: E402
import note_queue  # noqa: E402
import notes  # noqa: E402


class NoteQueueCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.dir = self.tmp / "notes"
        p = mock.patch.dict(os.environ, {"SCRUM_NOTES_DIR": str(self.dir)})
        p.start()
        self.addCleanup(p.stop)

    def queued(self):
        path = self.dir / "queue.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class EnqueueTest(NoteQueueCase):
    def test_same_note_twice_queues_once(self):
        first = note_queue.enqueue("Red ink takes two passes")
        again = note_queue.enqueue("  red INK takes\n two passes ")
        self.assertEqual(first["reply"], "queued")
        self.assertEqual(again["reply"], "already queued")
        self.assertEqual([n["text"] for n in self.queued()], ["Red ink takes two passes"])


class ClaimTest(NoteQueueCase):
    def test_two_notes_at_once(self):
        start = threading.Barrier(2)

        def add(word):
            start.wait(30)
            for i in range(20):
                note_queue.enqueue(f"{word} {i}")
        threads = [threading.Thread(target=add, args=(w,)) for w in ("red", "blue")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        texts = [n["text"] for n in self.queued()]
        self.assertEqual(len(texts), 40)
        self.assertEqual(set(texts), {f"{w} {i}" for w in ("red", "blue") for i in range(20)})

    def test_claim_beside_enqueue_loses_none(self):
        done, taken = threading.Event(), []

        def add():
            for i in range(40):
                note_queue.enqueue(f"note {i}")
            done.set()

        def take():
            while True:
                last = done.is_set()
                if batch := note_queue.claim():
                    taken.append(batch)
                if last:
                    return
        threads = [threading.Thread(target=add), threading.Thread(target=take)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(self.queued(), [])
        self.assertEqual(sorted(n["text"] for b in taken for n in b["notes"]), sorted(f"note {i}" for i in range(40)))
        on_disk = [json.loads(p.read_text()) for p in (self.dir / "batches").glob("*.json")]
        self.assertEqual(sorted(n["text"] for b in on_disk for n in b["notes"]), sorted(f"note {i}" for i in range(40)))

    def test_claim_of_an_empty_queue_makes_no_batch(self):
        self.assertIsNone(note_queue.claim())
        self.assertFalse((self.dir / "batches").exists())


class UndoTest(NoteQueueCase):
    def setUp(self):
        super().setUp()
        self.doc = self.tmp / "press.md"
        self.doc.write_text("# Press\n- Red ink: 2 passes, 40 s flash\n- Blue ink: 1 pass\n")
        note_queue.enqueue("red ink needs 2 passes with a 40 second flash")
        self.batch = note_queue.claim()

    def log(self):
        return [json.loads(line) for line in (self.dir / "log.jsonl").read_text().splitlines()]

    def updated(self):
        return note_queue.log_change(self.batch["id"], str(self.doc), "- Red ink: 2 passes",
                                     "- Red ink: 2 passes, 40 s flash", "updated")

    def test_undo_restores_line(self):
        change = self.updated()
        note_queue.undo(change)
        self.assertEqual(self.doc.read_text(), "# Press\n- Red ink: 2 passes\n- Blue ink: 1 pass\n")
        row = self.log()[0]
        self.assertEqual({k: row[k] for k in ("batch", "file", "before", "after", "action", "text")},
                         {"batch": self.batch["id"], "file": str(self.doc), "before": "- Red ink: 2 passes",
                          "after": "- Red ink: 2 passes, 40 s flash", "action": "updated",
                          "text": "red ink needs 2 passes with a 40 second flash"})

    def test_undo_of_a_new_line_removes_it(self):
        change = note_queue.log_change(self.batch["id"], str(self.doc), "", "- Blue ink: 1 pass", "saved")
        note_queue.undo(change)
        self.assertEqual(self.doc.read_text(), "# Press\n- Red ink: 2 passes, 40 s flash\n")

    def test_undo_refuses_when_file_moved(self):
        change = self.updated()
        text = "# Press\n- Red ink: 3 passes\n- Blue ink: 1 pass\n"
        self.doc.write_text(text)
        with self.assertRaisesRegex(ValueError, "^the file no longer holds that line; nothing was changed$"):
            note_queue.undo(change)
        self.assertEqual(self.doc.read_text(), text)

    def test_undo_refuses_a_line_found_twice(self):
        change = self.updated()
        text = "- Red ink: 2 passes, 40 s flash\n" * 2
        self.doc.write_text(text)
        with self.assertRaisesRegex(ValueError, "holds that line 2 times"):
            note_queue.undo(change)
        self.assertEqual(self.doc.read_text(), text)

    def test_undo_twice_refused(self):
        change = self.updated()
        note_queue.undo(change)
        self.doc.write_text("- Red ink: 2 passes, 40 s flash\n")  # the line came back by hand: a second undo still refuses
        with self.assertRaisesRegex(ValueError, "already undone"):
            note_queue.undo(change)
        self.assertEqual(self.doc.read_text(), "- Red ink: 2 passes, 40 s flash\n")

    def test_undo_refuses_what_changed_nothing(self):
        change = note_queue.log_change(self.batch["id"], str(self.doc), "- Blue ink: 1 pass", "- Blue ink: 1 pass", "already had it")
        for ref, why in ((change, "changed nothing"), ("nope", "no change 'nope'")):
            with self.assertRaisesRegex(ValueError, why):
                note_queue.undo(ref)

    def test_log_change_refuses_an_unknown_action(self):
        with self.assertRaisesRegex(ValueError, "action is one of"):
            note_queue.log_change(self.batch["id"], str(self.doc), "", "x", "wrote")
        self.assertFalse((self.dir / "log.jsonl").exists())


class FilingCase(NoteQueueCase):
    """One registered project with a doc, and a home memory folder with one note, all in the temp folder."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "shop"
        (self.repo / "scrum" / "jobs").mkdir(parents=True)
        self.doc = self.repo / "press.md"
        self.doc.write_text("# Press\n\n## Ink\n- Red ink: 2 passes\n- Blue ink: 1 pass\n\n## Mesh\n- 156 for flash\n")
        registry = self.tmp / "projects.json"
        registry.write_text(json.dumps([str(self.repo)]))
        p = mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home"), "SCRUM_REGISTRY": str(registry), "SCRUM_MUTE": "1"})
        p.start()
        self.addCleanup(p.stop)
        self.memory = notes.memory_dir()
        self.memory.mkdir(parents=True)
        self.fact_file = self.memory / "hats.md"
        self.fact_file.write_text("---\nname: hats\ndescription: Hats\n---\n\n- Hats go out Friday\n")
        (self.memory / "MEMORY.md").write_text("- [Hats](hats.md) — Hats\n")

    def batch(self, *texts):
        for t in texts:
            note_queue.enqueue(t)
        self.b = note_queue.claim()
        return [n["id"] for n in self.b["notes"]]

    def apply(self, *notes_facts, answers=()):
        plan = {"batch": self.b["id"], "answers": list(answers),
                "notes": [{"note": n["id"], "facts": f} for n, f in zip(self.b["notes"], notes_facts)]}
        return note_filing.apply(plan, today="2026-12-26")

    def jobs(self):
        return board.read_board(self.repo / "scrum")["jobs"]

    def feature(self, job):
        return (self.repo / "scrum" / "jobs" / job["id"] / "feature.md").read_text()

    def log(self):
        path = self.dir / "log.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def status(self):
        return [n["status"] for n in note_queue.read_batch(self.b["id"])["notes"]]

    def detail(self, after="- Red ink: 2 passes, 40 s flash"):
        return {"outcome": "detail", "file": str(self.doc), "before": "- Red ink: 2 passes", "after": after}

    def new(self, after="- 230 for halftones", section="Mesh"):
        return {"outcome": "new", "file": str(self.doc), "section": section, "after": after}

    def clash(self, **flags):
        return {"outcome": "contradiction", "file": str(self.doc), "before": "- Blue ink: 1 pass", "after": "Blue ink: 2 passes",
                "clear": False, "heavy": False, "unsure": True, "question": "Is blue ink 1 pass or 2?",
                "if_old": "Blue stays one pass.", "if_new": "Blue costs one more pass.", "recommended": "b", **flags}


class FilingTest(FilingCase):
    def test_a_batch_is_one_job_per_project(self):
        self.batch("red ink flashes 40 s", "230 mesh for halftones", "156 mesh for flash")
        self.apply([self.detail()], [self.new()], [{"outcome": "already", "file": str(self.doc), "line": "- 156 for flash"}])
        jobs = self.jobs()
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0]["stage"], jobs[0]["queued_launch"]["action"]), ("spec", "start"))
        text = self.feature(jobs[0])
        self.assertRegex(text, r"(?m)^Lane: simple — knowledge save$")
        for part in ("- Red ink: 2 passes, 40 s flash", "- 230 for halftones", "`press.md`", "scrum-note-taker"):
            self.assertIn(part, text)
        self.assertNotIn("156 for flash", text)
        self.assertEqual([r["action"] for r in self.log()], ["updated", "saved", "already had it"])
        self.assertEqual(self.log()[0]["text"], "red ink flashes 40 s")
        self.assertEqual(self.status(), ["done", "done", "done"])
        self.assertIn("- Red ink: 2 passes\n", self.doc.read_text())  # only the job edits a repo

    def test_applied_twice_files_once(self):
        self.batch("red ink flashes 40 s")
        self.apply([self.detail()])
        self.apply([self.detail()])
        self.assertEqual((len(self.jobs()), len(self.log())), (1, 1))

    def test_a_filing_cut_short_is_finished_once(self):
        self.batch("red ink flashes 40 s", "blue ink?")
        with mock.patch.object(note_contradiction, "queue_question", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.apply([self.detail()], [{"outcome": "unclear", "question": "What about blue ink?"}])
        self.assertEqual(note_queue.read_batch(self.b["id"])["state"], "filing")
        note_filing.finish(self.b["id"])
        self.assertEqual((len(self.jobs()), len(self.log())), (1, 2))
        self.assertEqual(self.status(), ["done", "needs question"])

    def test_a_long_section_is_merged_in_the_job(self):
        self.doc.write_text("## Ink\n" + "".join(f"- line {i}\n" for i in range(40)) + "## Mesh\n- 156 for flash\n")
        self.batch("a", "b")
        self.apply([self.new("- one more", "Ink")], [self.new()])
        text = self.feature(self.jobs()[0])
        self.assertEqual(text.count("merge the lines that say the same thing"), 1)
        self.assertIn('Section "Ink" of `press.md` would hold 41 lines', text)
        self.assertIn("before and after in build.md", text)

    def test_memory_facts_are_saved_at_once_and_undone(self):
        self.batch("hats go out Friday by noon", "hats need a jig")
        f = str(self.fact_file)
        self.apply([{"outcome": "detail", "file": f, "before": "- Hats go out Friday", "after": "- Hats go out Friday by noon"}],
                   [{"outcome": "new", "file": f, "after": "Hats need a jig"}])
        self.assertEqual(self.jobs(), [])
        text = self.fact_file.read_text()
        self.assertIn("\n- Hats go out Friday by noon\n", text)
        self.assertRegex(text, r"\n\d{4}-\d\d-\d\d: Hats need a jig\n$")
        for row in self.log():
            note_queue.undo(row["id"])
        self.assertEqual(self.fact_file.read_text().rstrip("\n"),
                         "---\nname: hats\ndescription: Hats\n---\n\n- Hats go out Friday")

    def test_a_new_memory_note_is_listed_in_the_index(self):
        self.batch("socks print on the small platen")
        new = {"outcome": "new", "file": str(self.memory / "socks.md"), "after": "Socks print on the small platen"}
        with self.assertRaisesRegex(ValueError, "needs title, description and type"):
            self.apply([new])
        self.apply([{**new, "title": "Socks", "description": "How socks print", "type": "project"}])
        self.assertIn("Socks print on the small platen", (self.memory / "socks.md").read_text())
        self.assertIn("(socks.md)", (self.memory / "MEMORY.md").read_text())

    def test_a_bad_plan_changes_nothing(self):
        self.batch("red ink flashes 40 s", "hats by noon")
        before = self.doc.read_text(), self.fact_file.read_text()
        hats = {"outcome": "detail", "file": str(self.fact_file), "before": "- Hats go out Friday", "after": "- Hats by noon"}
        stray = self.tmp / "stray.md"
        stray.write_text("x\n")
        bad = {
            "is not in the file": {**self.detail(), "before": "- Green ink"},
            "one line": self.detail("a\nb"),
            "no registered project": {**self.new(), "file": str(stray)},
            "no such file": {**self.new(), "file": str(self.repo / "gone.md")},
            "no section": self.new(section="Dryer"),
            "secret": self.new("- key sk-ant-api03-" + "a" * 40),
            "already there": self.new("- 156 for flash"),
            "outcome is one of": {"outcome": "maybe"},
            "needs a question": {"outcome": "unclear"},
            "clear, heavy and unsure": {k: v for k, v in self.clash().items() if k != "heavy"},
            "one home": {**hats, "after": "- Red ink: 2 passes, 40 s flash"},
        }
        for why, fact in bad.items():
            with self.subTest(why), self.assertRaisesRegex(ValueError, why):
                self.apply([fact, hats] if why != "one home" else [fact], [self.detail()])
        with self.assertRaisesRegex(ValueError, "every open note"):
            self.apply([self.detail()])
        with self.assertRaisesRegex(ValueError, "at least one fact"):
            self.apply([self.detail()], [])
        self.assertEqual((self.doc.read_text(), self.fact_file.read_text()), before)
        self.assertEqual((self.jobs(), self.log(), self.status()), ([], [], ["open", "open"]))

    def test_unclear_note_kept_open(self):
        ids = self.batch("the thing with the blue one", "red ink flashes 40 s")
        self.apply([{"outcome": "unclear", "question": "What did you mean by the blue one?"}], [self.detail()])
        self.assertEqual(self.status(), ["needs question", "done"])
        row = next(r for r in self.log() if r["note"] == ids[0])
        self.assertEqual((row["action"], row["file"], row["after"], row["text"]),
                         ("needs question", "", "", "the thing with the blue one"))
        self.assertNotIn("blue one", self.feature(self.jobs()[0]))
        q = note_contradiction.next_question(note_contradiction.questions_path())
        self.assertEqual((q["question"], q["note"]), ("What did you mean by the blue one?", ids[0]))
        self.assertIsNone(note_queue.claim())
        # his answer comes in as a later note, and closes it
        asked = self.b
        self.batch("the blue one is the 230 screen, use it for halftones")
        self.apply([self.new()], answers=[q["key"]])
        self.assertIsNone(note_contradiction.next_question(note_contradiction.questions_path()))
        self.assertEqual(note_queue.read_batch(asked["id"])["notes"][0]["status"], "done")

    def test_a_clear_clash_replaces_the_dated_line_in_the_job(self):
        self.batch("blue ink takes 2 now")
        self.apply([self.clash(corrected=True, heavy=True)])
        self.assertIn("- 2026-12-26: Blue ink: 2 passes", self.feature(self.jobs()[0]))
        self.assertEqual([(r["before"], r["after"], r["action"]) for r in self.log()],
                         [("- Blue ink: 1 pass", "- 2026-12-26: Blue ink: 2 passes", "updated")])

    def test_a_small_unsure_clash_only_asks(self):
        self.batch("blue ink takes 2 maybe")
        self.apply([self.clash()])
        self.assertEqual((self.jobs(), self.status()), ([], ["needs question"]))
        q = note_contradiction.next_question(note_contradiction.questions_path())
        self.assertEqual((q["old"], q["new"], q["question"]),
                         ("- Blue ink: 1 pass", "Blue ink: 2 passes", "Is blue ink 1 pass or 2?"))

    def test_a_heavy_unsure_clash_waits_on_his_pick_alone(self):
        self.batch("blue ink takes 2 maybe", "red ink flashes 40 s")
        self.apply([self.clash(heavy=True)], [self.detail()])
        by_stage = {j["stage"]: j for j in self.jobs()}
        self.assertEqual(sorted(by_stage), ["needs-human", "spec"])
        pick, batch_job = by_stage["needs-human"], by_stage["spec"]
        self.assertEqual((pick["stopTitle"], pick["lane"], pick["kind"], pick["recommend"]["key"]), ("PICK", "simple", "knowledge", "b"))
        self.assertEqual([(o["label"], o["command"]) for o in pick["options"]],
                         [("Keep the old line", f"abort {pick['id']}"), ("Use the new line", f"resume {pick['id']}"),
                          ("Remove this job", f"abort {pick['id']} --cascade")])
        self.assertIn("Blue ink: 1 pass", pick["question"])
        self.assertIn("Blue ink: 2 passes", pick["question"])
        self.assertNotIn("queued_launch", pick)
        self.assertIn("Blue costs one more pass.", (self.repo / "scrum" / "jobs" / pick["id"] / "stop.md").read_text())
        self.assertIn("- 2026-12-26: Blue ink: 2 passes", self.feature(pick))
        self.assertNotIn("Blue ink", self.feature(batch_job))
        self.assertIn("- Blue ink: 1 pass\n", self.doc.read_text())
        self.assertEqual([r["action"] for r in self.log()], ["needs question", "updated"])
        note_filing.finish(self.b["id"])
        self.assertEqual(len(self.jobs()), 2)

    def test_a_heavy_unsure_clash_in_home_memory_asks(self):
        self.batch("hats go out Thursday")
        self.apply([{**self.clash(heavy=True), "file": str(self.fact_file), "before": "- Hats go out Friday", "after": "Hats go out Thursday",
                     "question": "Do hats go out Friday or Thursday?"}])
        self.assertEqual((self.jobs(), self.status()), ([], ["needs question"]))
        self.assertIn("- Hats go out Friday\n", self.fact_file.read_text())

    def test_command_line_prints_the_reason(self):
        self.batch("red ink flashes 40 s")
        plan = self.tmp / "plan.json"
        good = {"batch": self.b["id"], "notes": [{"note": self.b["notes"][0]["id"], "facts": [self.detail()]}]}
        for text, code, say in (("{", 1, "plan.json is not JSON"), (json.dumps({**good, "notes": []}), 1, "every open note"),
                                (json.dumps(good), 0, "updated")):
            plan.write_text(text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(note_filing.main(["apply", str(plan)]), code)
            self.assertIn(say, out.getvalue())


if __name__ == "__main__":
    unittest.main()
