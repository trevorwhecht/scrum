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


if __name__ == "__main__":
    unittest.main()
