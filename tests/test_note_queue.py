"""note_queue.py (job 3037): the phone notes queue, its batches, filing, log and undo, and serve.py's note_tick."""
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
import note_queue  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
