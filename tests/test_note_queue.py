"""note_queue.py (job 3037): the phone notes queue, its batches, filing, log and undo, and serve.py's note_tick."""
import contextlib
import fcntl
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
import serve  # noqa: E402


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

    def test_two_notes_with_the_same_fact_file_it_once(self):
        """A corrected note and its correction carry the same fact, so both close on one edit."""
        self.batch("red ink flashes 30 s", "no, red ink flashes 40 s", "230 for halftones", "halftones on 230")
        self.apply([self.detail()], [self.detail()], [self.new()], [self.new()])
        self.assertIn("2 taught facts", self.jobs()[0]["title"])
        self.assertEqual(sorted(r["action"] for r in self.log()), ["already had it", "already had it", "saved", "updated"])
        self.assertEqual(self.status(), ["done"] * 4)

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

    def memory_fact(self, outcome, after, **more):
        return {"outcome": outcome, "file": str(self.fact_file), "after": after, **more}

    def test_a_memory_line_that_starts_another_is_changed_alone(self):
        self.fact_file.write_text("- Red ink: 2 passes\n- Red ink: 2 passes on black\n  - Blue ink: 1 pass on white\n")
        self.batch("hats need a jig", "red flashes 40 s", "blue is 1 pass on anything")
        self.apply([self.memory_fact("new", "- Hats need a jig")],
                   [self.memory_fact("detail", "- Red ink: 2 passes, 40 s flash", before="- Red ink: 2 passes")],
                   [self.memory_fact("detail", "  - Blue ink: 1 pass", before="  - Blue ink: 1 pass on white")])
        self.assertEqual(self.fact_file.read_text(), "- Red ink: 2 passes, 40 s flash\n- Red ink: 2 passes on black\n"
                                                     "  - Blue ink: 1 pass\n\n- 2026-12-26: Hats need a jig\n")
        self.assertEqual(note_queue.read_batch(self.b["id"])["state"], "filed")
        self.assertEqual([r["after"] for r in self.log()],
                         ["- 2026-12-26: Hats need a jig", "- Red ink: 2 passes, 40 s flash", "  - Blue ink: 1 pass"])

    def test_a_memory_line_is_changed_under_the_memory_folders_lock(self):
        """memory_save from the phone never writes between the read and the write of a line."""
        self.batch("hats by noon", "hats need a jig")
        real, tried = note_queue.write, []

        def write(path, text):
            if path.name == "hats.md":
                fd = os.open(self.memory, os.O_RDONLY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    tried.append("free")
                except BlockingIOError:
                    tried.append("held")
                finally:
                    os.close(fd)
            real(path, text)
        with mock.patch.object(note_queue, "write", write):
            self.apply([self.memory_fact("detail", "- Hats go out by noon", before="- Hats go out Friday")],
                       [self.memory_fact("new", "- Hats need a jig")])
        self.assertEqual(tried, ["held", "held"])

    def test_a_memory_line_changed_since_the_check_is_not_logged(self):
        self.batch("hats by noon")
        real = note_filing.check

        def check(*a):
            steps = real(*a)
            self.fact_file.write_text("- Hats go out Monday\n")  # memory_save got there first
            return steps
        with mock.patch.object(note_filing, "check", check), self.assertRaisesRegex(ValueError, "in the file 0 times"):
            self.apply([self.memory_fact("detail", "- Hats go out by noon", before="- Hats go out Friday")])
        self.assertEqual((self.fact_file.read_text(), self.log()), ("- Hats go out Monday\n", []))

    def test_a_memory_list_fact_keeps_its_mark_and_is_known_again(self):
        self.batch("white dries 40 s", "black dries 50 s")
        self.apply([self.memory_fact("new", "- White dries 40 s")], [self.memory_fact("new", "- Black dries 50 s")])
        want = ("---\nname: hats\ndescription: Hats\n---\n\n- Hats go out Friday\n- 2026-12-26: White dries 40 s\n"
                "- 2026-12-26: Black dries 50 s\n")
        self.assertEqual(self.fact_file.read_text(), want)
        self.batch("white dries 40 s")
        with self.assertRaisesRegex(ValueError, "already there"):
            self.apply([self.memory_fact("new", "- White dries 40 s")])
        self.assertEqual(self.fact_file.read_text(), want)

    def test_a_memory_refusal_comes_before_the_first_write(self):
        self.batch("hats by noon", "another")
        first = self.memory_fact("detail", "- Hats go out by noon", before="- Hats go out Friday")
        fresh = {"outcome": "new", "file": str(self.memory / "socks.md"), "after": "Socks use the small platen", "title": "Socks",
                 "description": "Platen for socks", "type": "project"}
        before = {p.name: p.read_bytes() for p in self.memory.iterdir()}
        for why, second in {
            "on this topic exists": [{**fresh, "title": "Hats"}],
            "on the same topic": [fresh, {**fresh, "file": str(self.memory / "sock-press.md"), "after": "Press socks at 300 F"}],
            "type is one of": [{**fresh, "type": "shop"}],
            "name takes": [{**fresh, "file": str(self.memory / "Big Socks.md")}],
            "fact is 1 to 4000": [self.memory_fact("new", "x" * 3995)],
            "name takes 1 to 80": [{**fresh, "file": str(self.memory / "MEMORY.md")}],
        }.items():
            with self.subTest(why):
                with self.assertRaisesRegex(ValueError, why):
                    self.apply([first], second)
                self.assertEqual({p.name: p.read_bytes() for p in self.memory.iterdir()}, before)
        self.assertEqual((self.log(), self.status()), ([], ["open", "open"]))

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
            "after is one": self.new("- "),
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
        self.assertEqual([(r["action"], r["after"]) for r in self.log()], [("needs question", "")])  # nothing to undo
        q =note_contradiction.next_question(note_contradiction.questions_path())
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
        with self.assertRaisesRegex(ValueError, "no longer holds"):  # he has not picked the new line
            note_queue.undo(self.log()[0]["id"])
        was = self.doc.read_text()
        self.doc.write_text(was.replace("- Blue ink: 1 pass", "- 2026-12-26: Blue ink: 2 passes"))  # his pick, merged
        note_queue.undo(self.log()[0]["id"])
        self.assertEqual(self.doc.read_text(), was)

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


class NoteTickTest(FilingCase):
    """serve.note_tick with the clock, the machine gate, the accounts and the session start all faked."""
    NOW = 1_800_000_000.0

    def setUp(self):
        super().setUp()
        self.started, self.alive, self.procs = [], {}, []
        self.logged, self.hold = [], None

        def popen(argv, **kw):
            pid = 9000 + len(self.started)
            self.started.append((argv, kw))
            self.alive[pid] = "Sat Dec 26 10:00:00 2026"
            proc = mock.Mock(pid=pid, poll=lambda: None if pid in self.alive else 0)
            return proc
        for p in (mock.patch.object(serve.board, "machine_ok", lambda *a, **k: self.hold),
                  mock.patch.object(serve.board, "pick_account", lambda now: ("main", None)),
                  mock.patch.object(serve.board, "hard_stop", lambda *a: None),
                  mock.patch.object(serve.board, "log_process", lambda name, result, **f: self.logged.append((name, result, f))),
                  mock.patch.object(serve, "pid_started", lambda pid: self.alive.get(pid, "")),
                  mock.patch.object(serve, "note_popen", popen),
                  mock.patch.object(serve.os, "killpg", lambda pid, sig: self.alive.pop(pid, None)),
                  mock.patch.dict(serve.NOTE_PROCS, clear=True), mock.patch.dict(serve.NOTE_HOLD, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def put(self, *ages, text="note {}"):
        """Queue one note per age in seconds, oldest first as given."""
        for i, age in enumerate(ages):
            with mock.patch.object(note_queue.time, "time", return_value=self.NOW - age):
                note_queue.enqueue(text.format(i) if "{" in text else f"{text} {i}")

    def tick(self, later=0):
        self.ticks = getattr(self, "ticks", 0) + 1  # each tick a little later, so batches sort by when they were claimed
        now = self.NOW + later + self.ticks / 1000
        with mock.patch.object(note_queue.time, "time", return_value=now):
            serve.note_tick(now)
        return len(self.started)

    def batches(self):
        return sorted((json.loads(p.read_text()) for p in (self.dir / "batches").glob("*.json")), key=lambda b: b["at"])

    def test_note_tick_waits_for_quiet(self):
        self.assertEqual(self.tick(), 0)  # an empty queue starts nothing
        self.put(90_000, 5_000, 899)
        self.assertEqual(self.tick(), 0)
        self.assertEqual(len(self.queued()), 3)
        self.assertEqual(self.tick(later=1), 1)
        self.assertEqual(self.queued(), [])
        self.assertEqual([n["text"] for n in self.batches()[0]["notes"]], ["note 0", "note 1", "note 2"])

    def test_note_tick_save_request(self):
        self.put(1)
        self.assertEqual(self.tick(), 0)
        note_queue.request_save()
        self.assertEqual(self.tick(), 1)
        self.put(0, text="later")
        self.assertEqual(note_queue.due(self.NOW), "")  # the claim used the request up

    def test_a_save_request_with_nothing_queued_is_dropped(self):
        note_queue.request_save()
        self.assertEqual(self.tick(), 0)
        self.put(1)
        self.assertEqual(self.tick(), 0)

    def test_note_tick_ten_notes(self):
        self.put(*[1] * 9)
        self.assertEqual(self.tick(), 0)
        self.put(1, text="tenth")
        self.assertEqual(self.tick(), 1)

    def test_note_tick_char_limit(self):
        self.put(1, 1, text="x" * 897)  # two notes of 899 characters
        self.assertEqual(self.tick(), 0)
        self.put(1, text="")
        self.assertEqual(sum(len(n["text"]) for n in self.queued()), 1799)
        self.assertEqual(self.tick(), 0)
        with mock.patch.object(note_queue.time, "time", return_value=self.NOW):
            note_queue.enqueue("y")
        self.assertEqual(self.tick(), 1)

    def test_note_tick_one_session(self):
        self.put(1000)
        self.assertEqual(self.tick(), 1)
        self.put(1, text="later")
        note_queue.request_save()
        self.assertEqual(self.tick(), 1)  # the first session still runs
        self.assertEqual(len(self.queued()), 1)
        self.apply_open()
        self.alive.clear()
        self.assertEqual(self.tick(), 2)  # the save he asked for meanwhile
        self.assertEqual([n["text"] for n in self.batches()[-1]["notes"]], ["later 0"])

    def apply_open(self):
        """What the session does: a plan for its batch."""
        self.b = next(b for b in self.batches() if b["state"] == "claimed")
        return self.apply(*[[{"outcome": "unclear", "question": f"What is {n['text']}?"}] for n in self.b["notes"]])

    def test_the_session_command(self):
        self.put(1000)
        self.tick()
        argv, kw = self.started[0]
        self.assertEqual(argv[1], "-p")
        self.assertIn("agents/scrum-note-taker.md", argv[2])
        self.assertIn(str(self.dir / "batches" / f"{self.batches()[0]['id']}.json"), argv[2])
        self.assertIn("note_filing.py apply", argv[2])
        self.assertEqual(argv[argv.index("--model") + 1], "haiku")
        self.assertEqual(argv[-3:], ["--strict-mcp-config", "--settings", '{"disableAllHooks": true}'])
        self.assertTrue(kw["start_new_session"])
        self.assertEqual(kw["env"]["CLAUDE_NOTIFIER_DISABLE"], "1")

    def test_dead_batch_requeued(self):
        self.put(1000, 950)
        self.tick()
        self.alive.clear()  # the session died before it filed anything
        self.assertEqual(self.tick(), 2)
        first, second = self.batches()
        self.assertEqual((first["state"], second["state"]), ("requeued", "claimed"))
        self.assertEqual([n["text"] for n in second["notes"]], ["note 0", "note 1"])
        self.assertEqual(self.tick(), 2)
        with self.assertRaisesRegex(ValueError, "no plan to finish"):  # the dead session's late filing is refused
            note_filing.apply({"batch": first["id"], "notes": []})

    def test_a_requeue_logs_why_the_session_ended(self):
        self.put(1000)
        self.tick()
        run = self.dir / "runs" / f"{self.batches()[0]['id']}.log"
        run.write_text("Warning: something\n\nNot logged in - Please run /login" + "x" * 300 + "\n\n")
        self.alive.clear()
        self.tick()
        run.unlink()
        [entry] = [f for _, result, f in self.logged if result == "requeued"]
        self.assertEqual((entry["notes"], entry["why"]), (1, "Not logged in - Please run /login" + "x" * 167))
        second = self.batches()[1]["id"]
        (self.dir / "runs" / f"{second}.log").unlink()  # no log left: the notes still go back
        self.alive.clear()
        self.tick()
        self.assertEqual([f["why"] for _, result, f in self.logged if result == "requeued"][1], "its log is empty")

    def test_a_batch_that_keeps_dying_waits_longer_each_time(self):
        self.put(*[1000] * 10)
        self.tick()
        self.alive.clear()
        self.assertEqual(self.tick(), 2)
        self.alive.clear()
        self.assertEqual(self.tick(), 2)
        self.assertEqual(self.tick(later=899), 2)
        self.assertEqual(self.tick(later=900), 3)
        self.alive.clear()
        self.assertEqual(self.tick(later=901), 3)
        note_queue.request_save()  # his own word skips the wait
        self.assertEqual(self.tick(later=902), 4)

    def test_a_filing_cut_short_is_finished_by_the_tick(self):
        self.put(1000)
        self.tick()
        with mock.patch.object(note_contradiction, "queue_question", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.apply_open()
        self.assertEqual(self.batches()[0]["state"], "filing")
        self.alive.clear()
        self.assertEqual(self.tick(), 1)
        self.assertEqual(self.batches()[0]["state"], "filed")

    def test_a_batch_that_cannot_be_finished_holds_back_no_other(self):
        self.put(1000)
        self.tick()
        self.b = self.batches()[0]
        with mock.patch.object(note_queue, "log_change", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.apply([self.detail()])
        self.alive.clear()
        self.put(1000, text="later")
        os.environ["SCRUM_REGISTRY"] = str(self.tmp / "gone.json")  # the project left the board
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(self.tick(), 2)
        self.assertIn(f"batch {self.b['id']}", err.getvalue())
        self.assertEqual(self.batches()[0]["state"], "filing")

    def test_requeued_notes_are_never_doubled(self):
        self.put(1000, 950)
        self.tick()
        notes_ = self.batches()[0]["notes"]
        note_queue.write_lines(self.dir / "queue.jsonl", [notes_[0]])  # a requeue cut short, then the second note told again
        with mock.patch.object(note_queue.time, "time", return_value=self.NOW):
            note_queue.enqueue("NOTE 1")
        self.assertEqual(note_queue.requeue(self.batches()[0]["id"], self.NOW), 0)
        self.assertEqual([n["text"] for n in self.queued()], ["note 0", "NOTE 1"])
        self.assertEqual(note_queue.requeue(self.batches()[0]["id"], self.NOW), 0)

    def test_an_unclear_note_is_not_claimed_again(self):
        self.put(1000)
        self.tick()
        self.apply_open()
        self.alive.clear()
        self.assertEqual(self.tick(later=5000), 1)
        self.assertEqual((self.queued(), self.batches()[0]["notes"][0]["status"]), ([], "needs question"))

    def test_a_reused_pid_is_not_the_session(self):
        self.put(1000)
        self.tick()
        serve.NOTE_PROCS.clear()  # serve.py restarted
        self.alive[9000] = "Sat Dec 26 11:11:11 2026"
        self.assertEqual(self.tick(), 2)

    def test_an_unreadable_process_list_starts_nothing(self):
        self.put(1000)
        self.tick()
        serve.NOTE_PROCS.clear()  # serve.py restarted
        with mock.patch.object(serve, "pid_started", lambda pid: None):
            self.assertEqual(self.tick(), 1)
        self.assertEqual(self.batches()[0]["state"], "claimed")

    def test_a_claim_cut_short_before_its_session_starts_waits_two_minutes(self):
        self.put(1000)
        with mock.patch.object(note_queue.time, "time", return_value=self.NOW):
            note_queue.claim()
        self.assertEqual(self.tick(later=119), 0)
        self.assertEqual(self.tick(later=121), 1)

    def test_a_session_past_its_time_is_stopped(self):
        self.put(1000)
        self.tick()
        self.assertEqual(self.tick(later=1799), 1)
        self.assertEqual(self.tick(later=1801), 1)
        self.assertEqual(self.alive, {})
        self.assertEqual(self.tick(later=1802), 2)

    def test_a_failed_start_puts_the_notes_back(self):
        self.put(1000)
        with mock.patch.object(serve, "note_popen", side_effect=OSError("no claude")), self.assertRaises(OSError):
            self.tick()
        self.assertEqual([n["text"] for n in self.queued()], ["note 0"])

    def test_a_busy_machine_or_a_full_account_leaves_the_queue_alone(self):
        self.put(1000)
        self.hold = "free RAM 3% (< 10%)"
        self.assertEqual((self.tick(), self.tick()), (0, 0))
        self.hold = None
        with mock.patch.object(serve.board, "pick_account", lambda now: (None, mock.Mock(reason="main limited until 12:00"))):
            self.assertEqual(self.tick(), 0)
        with mock.patch.object(serve.board, "hard_stop", lambda *a: "7d at 98%"):
            self.assertEqual(self.tick(), 0)
        self.assertEqual([r for _, r, _ in self.logged], ["held"] * 3)
        self.assertEqual(len(self.queued()), 1)
        self.assertEqual(self.tick(), 1)

    def test_a_hold_whose_number_moves_is_logged_once(self):
        self.put(1000)
        for self.hold in ("swap used 91%", "swap used 92%", "free RAM 3% (< 10%)"):
            self.assertEqual(self.tick(), 0)
        self.assertEqual([f["reason"] for _, _, f in self.logged], ["swap used 91%", "free RAM 3% (< 10%)"])

    def test_the_session_and_its_limit_follow_the_picked_account(self):
        """Either account can file a batch: its own login folder, and its own hard stop."""
        second = self.tmp / "claude-owa"
        second.mkdir()
        asked, full = [], [False]

        def hard_stop(account, now):
            asked.append(account)
            return f"{account} 7d at 98%" if full[0] else None
        env = {"SCRUM_ACCOUNTS": json.dumps([["main", str(self.tmp / "claude"), None], ["owa", str(second), None]]),
               "CLAUDE_CONFIG_DIR": "/elsewhere"}
        with mock.patch.dict(os.environ, env), mock.patch.object(serve.board, "hard_stop", hard_stop):
            for name, folder in (("owa", str(second)), ("main", None)):
                with self.subTest(name), mock.patch.object(serve.board, "pick_account", lambda now, name=name: (name, None)):
                    self.alive.clear()
                    asked.clear()
                    before = len(self.started)
                    self.put(1000, text=name)
                    full[0] = True
                    self.assertEqual(self.tick(), before)
                    self.assertEqual(self.logged[-1], ("Note taker", "held", {"reason": f"{name} 7d at 98%"}))
                    full[0] = False
                    self.assertEqual(self.tick(), before + 1)
                    self.assertEqual(self.started[-1][1]["env"].get("CLAUDE_CONFIG_DIR"), folder)
                    self.assertEqual(asked, [name, name])
                    self.apply_open()

    def test_never_the_real_notes_folder(self):
        self.put(1000)
        with mock.patch.dict(os.environ):
            del os.environ["SCRUM_NOTES_DIR"]
            with mock.patch.object(note_queue, "due", side_effect=AssertionError("read the real queue")):
                self.assertEqual(self.tick(), 0)

    def test_note_tick_bg_runs_one_at_a_time(self):
        go, ran = threading.Event(), []

        def slow():
            ran.append(1)
            go.wait(30)
            raise RuntimeError("boom")
        err = io.StringIO()
        with mock.patch.object(serve, "note_tick", slow), mock.patch("sys.stderr", err):
            self.assertTrue(serve.note_tick_bg())
            self.assertFalse(serve.note_tick_bg())
            go.set()
            for t in list(serve.NOTE_TICK_THREADS):
                t.join(30)
            self.assertTrue(serve.note_tick_bg())
            for t in list(serve.NOTE_TICK_THREADS):
                t.join(30)
        self.assertEqual(len(ran), 2)
        self.assertIn("watchdog: note taker: boom", err.getvalue())


class ChatFolderTest(FilingCase):
    """Job 3647: a file under ~/Developer/mechanical (edited straight from a chat) is saved in place, never by a job."""

    START = ("# Tacoma\n\n## Last done\n| Item | Date |\n|---|---|\n| Transfer case oil | |\n\n"
             "## History\n- 2026: rack replaced\n\n## Sources\n- manual\n")

    def setUp(self):
        super().setUp()
        self.truck = self.tmp / "home" / "Developer" / "mechanical" / "tacoma" / "maintenance.md"
        self.truck.parent.mkdir(parents=True)
        self.truck.write_text(self.START)
        self.batch("transfer case oil was never changed, rear diff done in 2019")

    def row(self, **more):
        return {"outcome": "detail", "file": str(self.truck), "before": "| Transfer case oil | |",
                "after": "| Transfer case oil | never |", **more}

    def line(self, after="- 2019: rear diff oil changed", **more):
        return {"outcome": "new", "file": str(self.truck), "section": "History", "after": after, **more}

    def test_a_chat_folder_fact_is_saved_in_place_and_undone(self):
        self.apply([self.row(), self.line()])
        self.assertEqual(self.truck.read_text(), "# Tacoma\n\n## Last done\n| Item | Date |\n|---|---|\n| Transfer case oil | never |\n\n"
                         "## History\n- 2026: rack replaced\n- 2019: rear diff oil changed\n\n## Sources\n- manual\n")
        self.assertEqual(([r["action"] for r in self.log()], self.status(), self.jobs()), (["updated", "saved"], ["done"], []))
        self.assertEqual([c["state"] for c in note_filing.changes()["changes"]], ["can_undo", "can_undo"])
        for r in self.log():
            self.assertEqual(note_filing.undo_change(r["id"]), {"job": None})
        self.assertEqual((self.truck.read_text(), self.jobs()), (self.START, []))

    def test_a_line_for_the_last_section_ends_the_file(self):
        self.apply([self.line("- dealer sheet", section="Sources")])
        self.assertEqual(self.truck.read_text(), self.START + "- dealer sheet\n")

    def test_a_row_for_an_empty_table_stays_in_the_table(self):
        self.truck.write_text("## Parts\n| Part | Got |\n|---|---|\n")
        self.apply([self.line("| Gasket | no |", section="Parts")])
        self.assertEqual(self.truck.read_text(), "## Parts\n| Part | Got |\n|---|---|\n| Gasket | no |\n")

    def test_a_row_goes_under_its_table_when_words_follow_it(self):
        start = ("## Last done\n| Item | Date |\n|---|---|\n| Battery | |\n\nOdometer: 161,272 miles.\n```\n| not a row |\n```\n\n"
                 "## Sources\n- manual\n")
        self.truck.write_text(start)
        self.apply([self.line("| Brake pads | 2027-01-01 |", section="Last done")])
        self.assertEqual(self.truck.read_text(), "## Last done\n| Item | Date |\n|---|---|\n| Battery | |\n| Brake pads | 2027-01-01 |\n\n"
                         "Odometer: 161,272 miles.\n```\n| not a row |\n```\n\n## Sources\n- manual\n")
        note_filing.undo_change(self.log()[0]["id"])
        self.assertEqual(self.truck.read_text(), start)

    def test_a_row_for_a_section_with_no_table_goes_at_its_end(self):
        self.apply([self.line("| Battery | 2027 |")])
        self.assertEqual(self.truck.read_text(), self.START.replace("- 2026: rack replaced\n", "- 2026: rack replaced\n\n| Battery | 2027 |\n"))

    def test_a_hash_in_a_code_block_does_not_end_the_section(self):
        self.truck.write_text("## History\n```\n# a comment\n```\n- 2026: rack replaced\n\n## Sources\n- manual\n")
        self.apply([self.line()])
        self.assertEqual(self.truck.read_text(), "## History\n```\n# a comment\n```\n- 2026: rack replaced\n"
                         "- 2019: rear diff oil changed\n\n## Sources\n- manual\n")

    def test_a_memory_file_that_is_no_md_is_refused(self):
        other = self.memory / "hats.txt"
        other.write_text("- Hats go out Friday\n")
        with self.assertRaisesRegex(ValueError, "no registered project"):
            self.apply([{"outcome": "detail", "file": str(other), "before": "- Hats go out Friday", "after": "- Hats go out Monday"}])
        self.assertEqual(other.read_text(), "- Hats go out Friday\n")

    def test_a_line_of_another_kind_starts_after_a_blank_line(self):
        self.truck.write_text("## Last done\n| Item |\n|---|\n| Battery |\n\n## Sources\nThe manual.\n")
        self.apply([self.line("- Tires: new", section="Last done"), self.line("The dealer.", section="Sources")])
        self.assertEqual(self.truck.read_text(), "## Last done\n| Item |\n|---|\n| Battery |\n\n- Tires: new\n\n"
                         "## Sources\nThe manual.\n\nThe dealer.\n")

    def test_a_change_to_a_missing_memory_note_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no such file"):
            self.apply([{"outcome": "detail", "file": str(self.memory / "gone.md"), "before": "- a", "after": "- a b"}])

    def test_a_projects_file_in_the_memory_folder_needs_its_section(self):
        (self.tmp / "home" / ".claude" / "scrum" / "jobs").mkdir(parents=True)
        (self.tmp / "projects.json").write_text(json.dumps([str(self.repo), str(self.tmp / "home" / ".claude")]))
        other = self.memory / "hats.txt"
        other.write_text("## Hats\n- Friday\n")
        with self.assertRaisesRegex(ValueError, "no section 'Dryer'"):
            self.apply([self.line(file=str(other), section="Dryer")])

    def test_a_list_line_goes_after_the_words_under_a_table(self):
        self.truck.write_text("## Last done\n| Item |\n|---|\n| Battery |\n\n- Odometer: 161,272\n\n## Sources\n- manual\n")
        self.apply([self.line("- Tires: new", section="Last done")])
        self.assertEqual(self.truck.read_text(), "## Last done\n| Item |\n|---|\n| Battery |\n\n- Odometer: 161,272\n- Tires: new\n\n"
                         "## Sources\n- manual\n")

    def pdf_script(self, body="open(p[:-3] + '.pdf', 'w').write(open(p).read())"):
        """A stand-in for ~/.claude/scripts/md-pdf.py (no Chrome): notes each file it was run on, then runs body."""
        script = self.tmp / "home" / ".claude" / "scripts" / "md-pdf.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(f"import sys\np = sys.argv[1]\nopen({str(self.tmp / 'runs')!r}, 'a').write(p + '\\n')\n{body}\n")
        runs = self.tmp / "runs"
        return lambda: runs.read_text().splitlines() if runs.exists() else []

    def test_a_parts_list_gets_its_pdf_again_on_save_and_undo(self):
        runs = self.pdf_script()
        parts, pdf = self.truck.with_name("parts.md"), self.truck.with_name("parts.pdf")
        start = "## Job parts\n| Part | Got |\n|---|---|\n| Speakers | |\n"
        parts.write_text(start)
        self.apply([self.row(), self.row(file=str(parts), before="| Speakers | |", after="| Speakers | yes |"),
                    self.line("| Gasket | no |", file=str(parts), section="Job parts")])
        self.assertEqual(runs(), [str(parts)])  # once for both facts, and never for maintenance.md
        self.assertEqual(pdf.read_text(), "## Job parts\n| Part | Got |\n|---|---|\n| Speakers | yes |\n| Gasket | no |\n")
        truck, speakers, gasket = (r["id"] for r in self.log())
        note_filing.undo_change(truck)
        self.assertEqual(len(runs()), 1)
        note_filing.undo_change(speakers)
        self.assertEqual(len(runs()), 2)
        note_filing.undo_change(gasket)
        self.assertEqual((len(runs()), pdf.read_text()), (3, start))

    def test_a_memory_note_named_parts_makes_no_pdf(self):
        runs = self.pdf_script()
        note = self.memory / "parts.md"
        note.write_text("---\nname: parts\ndescription: Parts\n---\n\n- Parts come Friday\n")
        self.apply([{"outcome": "detail", "file": str(note), "before": "- Parts come Friday", "after": "- Parts come Friday at 9"}])
        self.assertIn("- Parts come Friday at 9", note.read_text())
        self.assertEqual(runs(), [])

    def test_a_pdf_that_fails_never_stops_the_filing_or_the_undo(self):
        parts = self.truck.with_name("parts.md")
        parts.write_text("| Speakers | |\n")
        fact = self.row(file=str(parts), before="| Speakers | |", after="| Speakers | yes |")
        for why, body in (("no script", None), ("Chrome is gone", "sys.exit('Chrome is gone')"),
                          ("exit 3", "sys.exit(3)")):
            with self.subTest(why), contextlib.redirect_stderr(io.StringIO()) as err:
                if body:
                    self.pdf_script(body)
                    self.batch(f"got the speakers, {why}")
                self.apply([fact])
                self.assertEqual((parts.read_text(), self.status()), ("| Speakers | yes |\n", ["done"]))
                self.assertEqual(note_filing.undo_change(self.log()[-1]["id"]), {"job": None})
                self.assertEqual(parts.read_text(), "| Speakers | |\n")
                self.assertEqual(err.getvalue().count("parts.pdf may be out of date"), 2)
                self.assertIn(why if body else "md-pdf.py", err.getvalue())

    def test_a_pdf_that_hangs_is_given_up(self):
        parts = self.truck.with_name("parts.md")
        parts.write_text("| Speakers | |\n")
        self.pdf_script("import time; time.sleep(600)")
        with mock.patch.object(note_filing, "PDF_TIMEOUT", 1), contextlib.redirect_stderr(io.StringIO()) as err:
            self.apply([self.row(file=str(parts), before="| Speakers | |", after="| Speakers | yes |")])
        self.assertEqual((parts.read_text(), self.status()), ("| Speakers | yes |\n", ["done"]))
        self.assertIn("timed out", err.getvalue())

    def test_a_filing_that_stops_part_way_still_makes_the_pdf(self):
        runs = self.pdf_script()
        parts = self.truck.with_name("parts.md")
        parts.write_text("| Speakers | |\n")
        real = note_filing.save_memory

        def save(batch, step):
            if step["file"] == str(self.truck):
                raise OSError("disk full")
            real(batch, step)
        with mock.patch.object(note_filing, "save_memory", save), self.assertRaisesRegex(OSError, "disk full"):
            self.apply([self.row(file=str(parts), before="| Speakers | |", after="| Speakers | yes |"), self.row()])
        self.assertEqual((runs(), self.truck.with_name("parts.pdf").read_text()), ([str(parts)], "| Speakers | yes |\n"))

    def test_only_an_existing_md_file_in_the_chat_folder_with_no_secret(self):
        developer = self.tmp / "home" / "Developer"
        stray = developer / "investing" / "truck.md"
        stray.parent.mkdir()
        stray.write_text(self.START)
        text = self.truck.with_name("codes.txt")
        text.write_text(self.START)
        link = self.truck.with_name("link.md")
        link.symlink_to(stray)
        bad = {
            "no registered project": [self.row(file=str(stray)), self.row(file=str(text)), self.row(file=str(link))],
            "no such file": [self.line(file=str(self.truck.with_name("gone.md")), title="Gone", description="Gone", type="project")],
            "no section": [self.line(section="Dryer")],
            "secret": [self.line("- key sk-ant-api03-" + "a" * 40)],
        }
        for why, facts in bad.items():
            for fact in facts:
                with self.subTest(why, file=fact["file"]), self.assertRaisesRegex(ValueError, why):
                    self.apply([fact])
        self.assertEqual((stray.read_text(), self.truck.read_text()), (self.START, self.START))
        self.assertFalse(self.truck.with_name("gone.md").exists())
        self.assertEqual((self.jobs(), self.log()), ([], []))

    def test_a_small_clash_in_the_chat_folder_asks(self):
        self.apply([self.row(outcome="contradiction", clear=False, heavy=True, unsure=True, question="Never, or once?")])
        self.assertEqual((self.truck.read_text(), self.status(), self.jobs()), (self.START, ["needs question"], []))


class SectionTest(unittest.TestCase):
    def test_a_fenced_hash_is_no_heading(self):
        lines = ["## Ink", "- red", "```", "# a comment", "```", "- blue", "", "## Mesh", "- 156"]
        self.assertEqual(note_filing.section_of(lines, heading="Ink"), ("Ink", 5))
        self.assertEqual(note_filing.section_of(lines, line="- blue"), ("Ink", 5))
        self.assertEqual(note_filing.section_of(lines, heading="a comment"), ("", 0))


class CutShortTest(FilingCase):
    def test_a_pick_is_asked_once(self):
        self.batch("blue ink takes 2 maybe")
        with mock.patch.object(note_queue, "log_change", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.apply([self.clash(heavy=True)])
        root = self.repo / "scrum"
        board.cmd_abort(root, self.jobs()[0]["id"], requeue=False)  # he kept the old line before the filing was finished
        note_filing.finish(self.b["id"])
        self.assertEqual([j["stage"] for j in self.jobs()], ["aborted"])

    def test_two_facts_never_change_one_line(self):
        self.batch("red ink flashes 40 s", "red ink needs 156 mesh")
        with self.assertRaisesRegex(ValueError, "one line that says both"):
            self.apply([self.detail()], [self.detail("- Red ink: 2 passes, 156 mesh")])
        self.assertEqual(self.jobs(), [])


class ChangeLogTest(FilingCase):
    """note_filing.changes and undo_change (job 3311): the dashboard's view of the log and its undo."""

    def setUp(self):
        super().setUp()
        self.batch("red ink flashes 40 s")
        self.after = "- Red ink: 2 passes, 40 s flash"

    def change(self, file=None, before="- Red ink: 2 passes", after=None, action="updated"):
        return note_queue.log_change(self.b["id"], str(file or self.doc), before, self.after if after is None else after, action)

    def put(self, text):
        self.doc.write_text(text)

    def stage(self, job, stage):
        with board.locked_board(self.repo / "scrum") as b:
            next(j for j in b["jobs"] if j["id"] == job)["stage"] = stage

    def state(self, change):
        return next(c for c in note_filing.changes()["changes"] if c["id"] == change)["state"]

    def test_changes_newest_first_with_state(self):
        self.put("# Press\n- Red ink: 2 passes, 40 s flash\n- Blue ink: 1 pass\n")
        can = self.change()
        had = self.change(before="- Blue ink: 1 pass", after="- Blue ink: 1 pass", action="already had it")
        gone = self.change(after="- Green ink: 9 passes")
        empty = self.change(before="- Blue ink: 1 pass", after="", action="needs question")
        self.fact_file.write_text("- Hats go out Friday by noon\n")
        home = self.change(self.fact_file, "- Hats go out Friday", "- Hats go out Friday by noon")
        other = self.tmp / "other.md"
        other.write_text(self.after + "\n")
        outside = self.change(other)
        self.put("# Press\n- Red ink: 2 passes, 40 s flash\n- Blue ink: 1 pass\n- Mesh 230\n")
        done = self.change(before="", after="- Mesh 230")
        note_queue.undo(done)
        got = note_filing.changes()
        self.assertEqual([c["id"] for c in got["changes"]], [done, outside, home, empty, gone, had, can])
        self.assertEqual([c["state"] for c in got["changes"]], ["undone", "gone", "can_undo", "none", "gone", "none", "can_undo"])
        self.assertEqual(got["total"], 7)
        first = got["changes"][-1]
        self.assertEqual({k: first[k] for k in ("text", "file", "before", "after", "action", "job")},
                         {"text": "red ink flashes 40 s", "file": str(self.doc), "before": "- Red ink: 2 passes",
                          "after": self.after, "action": "updated", "job": None})
        self.assertIsInstance(first["at"], float)
        self.put("# Press\n" + self.after + "\n" + self.after + "\n")
        self.assertEqual(self.state(can), "gone")  # a line that is there twice
        many = [self.change(after=f"- Line {i}") for i in range(103)]
        capped = note_filing.changes()
        self.assertEqual((len(capped["changes"]), capped["total"], capped["changes"][0]["id"]), (100, 110, many[-1]))

    def test_changes_missing_and_unreadable_log(self):
        self.assertEqual(note_filing.changes(), {"changes": [], "total": 0})
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "log.jsonl").write_text('{"id": "a"}\n{oops\n')
        with self.assertRaises(ValueError):
            note_filing.changes()
        self.assertEqual(serve.notes_log()[0], 503)
        self.assertIn("error", serve.notes_log()[1])

    def test_undo_change_memory_note(self):
        self.fact_file.write_text("- Hats go out Friday by noon\n")
        c = self.change(self.fact_file, "- Hats go out Friday", "- Hats go out Friday by noon")
        added = self.change(self.fact_file, "", "- Hats go out Friday by noon")
        held = []
        real = note_queue.undo

        def undo(*a, **k):
            fd = os.open(self.memory, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append("free")
            except BlockingIOError:
                held.append("held")
            finally:
                os.close(fd)
            return real(*a, **k)
        with mock.patch.object(note_queue, "undo", undo):
            self.assertEqual(note_filing.undo_change(c), {"job": None})
        self.assertEqual(held, ["held"])
        self.assertEqual(self.fact_file.read_text(), "- Hats go out Friday\n")
        self.assertEqual((self.state(c), self.jobs()), ("undone", []))
        self.fact_file.write_text("- Hats go out Friday by noon\n")
        note_filing.undo_change(added)  # no before: the line is removed
        self.assertEqual(self.fact_file.read_text(), "")
        self.assertEqual(serve.notes_undo(added)[0], 409)

    def test_undo_change_project_file_raises_one_job(self):
        self.put("# Press\n- Red ink: 2 passes, 40 s flash\n")
        c = self.change()
        with mock.patch.object(board, "pin_main_only", wraps=board.pin_main_only) as pin:
            out = note_filing.undo_change(c)
        (job,) = self.jobs()
        pin.assert_called_once_with(self.repo / "scrum", job["id"])
        self.assertEqual(out, {"job": job["id"]})
        self.assertEqual(job["title"], f"Undo taught fact ({c})")
        self.assertEqual(self.doc.read_text(), "# Press\n- Red ink: 2 passes, 40 s flash\n")
        text = self.feature(job)
        top, blank, lane = text.split("\n")[:3]
        self.assertTrue(top and not blank and lane == "Lane: simple — knowledge save", text)
        self.assertIn("in `press.md`, replace this line:\n\n    - Red ink: 2 passes, 40 s flash\n\nwith\n\n    - Red ink: 2 passes", text)
        self.assertEqual(job["queued_launch"]["action"], "start")
        self.assertEqual(self.log()[-1]["undo"], c)
        self.assertEqual((self.log()[-1]["job"], self.log()[-1]["project"]), (job["id"], "shop"))

    def test_undo_change_removes_added_line_job(self):
        self.put("# Press\n- Blue ink: 1 pass\n- Mesh 230\n")
        c = self.change(before="", after="- Mesh 230")
        note_filing.undo_change(c)
        text = self.feature(self.jobs()[0])
        self.assertIn("in `press.md`, remove this line:\n\n    - Mesh 230\n", text)
        self.assertNotIn("with", text.split("remove this line")[1])

    def test_undo_change_job_states(self):
        self.put("# Press\n" + self.after + "\n")
        c = self.change()
        self.assertEqual(self.state(c), "can_undo")
        job = note_filing.undo_change(c)["job"]
        got = next(x for x in note_filing.changes()["changes"] if x["id"] == c)
        self.assertEqual((got["state"], got["job"]), ("sent", job))
        self.stage(job, "needs-human")
        self.assertEqual(self.state(c), "sent")
        self.stage(job, "done")
        got = next(x for x in note_filing.changes()["changes"] if x["id"] == c)
        self.assertEqual((got["state"], got["job"]), ("undone", job))
        self.stage(job, "aborted")
        self.assertEqual(self.state(c), "can_undo")
        second = note_filing.undo_change(c)["job"]
        self.assertNotEqual(second, job)
        self.assertEqual(len(self.jobs()), 2)
        with board.locked_board(self.repo / "scrum") as b:
            b["jobs"] = [j for j in b["jobs"] if j["id"] != second]
        self.assertEqual(self.state(c), "undone")  # gone from the board

    def test_undo_change_refusals(self):
        self.put("# Press\n" + self.after + "\n")
        had = self.change(after=self.after, action="already had it")
        sent = self.change()
        note_filing.undo_change(sent)
        self.put("# Press\n- Other\n")
        missing = self.change(after="- Not there")
        self.put("# Press\n" + self.after + "\n" + self.after + "\n")
        twice = self.change()
        other = self.tmp / "other.md"
        other.write_text(self.after + "\n")
        outside = self.change(other)
        self.fact_file.write_text("- Hats go out Friday by noon\n")
        home = self.change(self.fact_file, "- Hats go out Friday", "- Hats go out Friday by noon")
        note_filing.undo_change(home)
        before = (self.doc.read_text(), other.read_text(), self.fact_file.read_text(), len(self.jobs()), len(self.log()))
        for ref in ("nope", None, had, sent, missing, twice, outside, home):
            with self.subTest(ref), self.assertRaises(ValueError) as cm:
                note_filing.undo_change(ref)
            self.assertNotIn("\n", str(cm.exception))
            code, obj = serve.notes_undo(ref)
            self.assertEqual(code, 409, ref)
            self.assertTrue(obj["error"] and "\n" not in obj["error"])
        self.assertEqual((self.doc.read_text(), other.read_text(), self.fact_file.read_text(), len(self.jobs()), len(self.log())), before)

    def test_undo_change_twice_at_once(self):
        self.put("# Press\n" + self.after + "\n")
        c = self.change()
        start, results = threading.Barrier(2), []

        def go():
            start.wait(30)
            try:
                results.append(note_filing.undo_change(c))
            except ValueError as e:
                results.append(e)
        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(sorted(type(r).__name__ for r in results), ["ValueError", "dict"])
        self.assertEqual(len(self.jobs()), 1)
        self.assertEqual(len([r for r in self.log() if r.get("undo") == c]), 1)

    def test_undo_change_retry_reuses_job(self):
        self.put("# Press\n" + self.after + "\n")
        c = self.change()
        with mock.patch.object(note_queue, "write_lines", side_effect=OSError("disk")), self.assertRaises(OSError):
            note_filing.undo_change(c)
        (first,) = self.jobs()
        self.assertEqual(self.state(c), "can_undo")
        self.assertEqual(note_filing.undo_change(c), {"job": first["id"]})
        self.assertEqual([j["id"] for j in self.jobs()], [first["id"]])
        self.assertEqual(self.state(c), "sent")


if __name__ == "__main__":
    unittest.main()
