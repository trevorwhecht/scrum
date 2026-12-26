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


if __name__ == "__main__":
    unittest.main()
