"""Job 2280: a board write from a thread an earlier test left running (serve's backlog estimate) overlaps
ServeTest.edit_job. The overlap is forced here with events, on a private board, so no load or timing luck is needed."""
import tempfile, threading, unittest
from pathlib import Path
from unittest import mock

import test_serve  # first: sets the test env and sys.path
import board


class ServeLoadFlakeReproTest(unittest.TestCase):
    def test_serve_load_flake_repro(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        case = test_serve.ServeTest("edit_job")  # only the helper: no server, no shared class fixture
        case.root = Path(tmp.name) / "scrum"
        job_id = board.cmd_new(case.root, "Edited while a thread writes")
        opened, edited, errors = threading.Event(), threading.Event(), []
        real_write_text = Path.write_text

        def write_text(path, text, *args, **kwargs):
            if threading.current_thread() is not writer or path.name != "board.json.tmp":
                return real_write_text(path, text, *args, **kwargs)
            with open(path, "w") as f:  # the writer holds its tmp file open, as a descheduled thread does
                opened.set()
                edited.wait(2)  # set at once when edit_job did not wait for the board lock
                return f.write(text)

        def background_write():
            try:
                with board.locked_board(case.root):
                    pass
            except OSError as e:
                errors.append(e)

        writer = threading.Thread(target=background_write, daemon=True)
        with mock.patch.object(Path, "write_text", write_text):
            writer.start()
            self.assertTrue(opened.wait(30), "the background writer never reached board.json.tmp")
            case.edit_job(job_id, note="x" * 500)  # longer than the writer's board, so a shared tmp file keeps a tail
            edited.set()
            writer.join(30)
        self.assertFalse(writer.is_alive(), "the background writer never finished")
        later = board.cmd_new(case.root, "Next test's job")  # what every later ServeTest test does first
        jobs = board.read_board(case.root)["jobs"]
        self.assertEqual([j["id"] for j in jobs], [job_id, later])
        self.assertEqual(jobs[0].get("note"), "x" * 500, "edit_job's write was lost")
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
