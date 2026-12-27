"""drafts.py: which Message Helper drafts wait for Trevor's OK, and the texts that carry them."""
import io, json, os, sys, tempfile, unittest, unittest.mock  # noqa: E401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import drafts  # noqa: E402

DRAFT = "To: Dana <dana@example.com>\nChannel: email\n\nHi Dana,\nit's \"ready\" \u2014 caf\u00e9.\n"


def task_job(n, **more):
    return {"id": f"10{n}-job", "lane": "task", "stage": "needs-human", **more}


def make_root(base, jobs, files=None, project="messageManager"):
    """A scrum folder of `project` under base, holding board.json and files ({"<job>/<name>": str or bytes})."""
    root = Path(base) / project / "scrum"
    (root / "jobs").mkdir(parents=True, exist_ok=True)
    (root / "board.json").write_text(json.dumps({"jobs": jobs}))
    for rel, body in (files or {}).items():
        path = root / "jobs" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode())
    return root


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class WaitingTest(Base):
    def test_waiting_lists_only_task_needs_human_drafts(self):
        jobs = [task_job(1), task_job(2, stage="done"), task_job(3, stage="aborted"), task_job(4, stage="build"),
                task_job(5, stage="waiting"), task_job(6, lane="standard"), {"id": "107-job", "stage": "needs-human"}]
        files = {f"10{n}-job/draft-1.md": DRAFT for n in range(1, 8)}
        files["101-job/draft-email.md"] = "To: +1 (555) 555-0100\n\nYo\n"
        files["101-job/report.md"] = "not a draft"
        root = make_root(self.tmp, jobs, files)
        self.assertEqual([(d["job_id"], d["file"], d["to"], d["channel"], d["text"]) for d in drafts.waiting(root)],
                         [("101-job", "draft-1.md", "Dana <dana@example.com>", "email", DRAFT),
                          ("101-job", "draft-email.md", "+1 (555) 555-0100", "text", "To: +1 (555) 555-0100\n\nYo\n")])
        other = make_root(self.tmp, [task_job(1)], {"101-job/draft-1.md": DRAFT}, project="billmeez")
        self.assertEqual(drafts.waiting(other), [])

    def test_waiting_skips_answered_blank_and_unreadable(self):
        jobs = [task_job(1, queued_launch={"action": "resume"}), task_job(2), task_job(3), task_job(4), task_job(5),
                {"id": "../outside", "lane": "task", "stage": "needs-human"}]
        root = make_root(self.tmp, jobs, {"101-job/draft-1.md": DRAFT, "102-job/draft-1.md": " \n\t\n", "103-job/draft-1.md": b"\xff\xfe\x00",
                                          "104-job/draft-1.md/inner": "a folder", "105-job/draft-1.md": "Hi\r\nthere\r\n",
                                          "../outside/draft-1.md": DRAFT})
        self.assertTrue((root / "outside" / "draft-1.md").is_file())
        self.assertEqual([(d["job_id"], d["to"], d["channel"], d["text"]) for d in drafts.waiting(root)],
                         [("105-job", "not stated", "not stated", "Hi\r\nthere\r\n")])


class PartsTest(Base):
    def item(self, text):
        return {"job_id": "481-lane-task", "file": "draft-1.md", "to": "Dana <dana@example.com>", "channel": "email",
                "text": text}

    def test_message_parts_hold_recipient_channel_and_verbatim_draft(self):
        self.assertEqual(drafts.message_parts(self.item(DRAFT)), [
            "\U0001F916 Draft waiting for your OK (job 481)\nTo: Dana <dana@example.com>\nChannel: email\n\n"
            + DRAFT + "\n\nTo approve: say yes in the voice chat, or use the dashboard."])

    def test_long_draft_splits_without_losing_words(self):
        text = "To: a@b.co\n\n" + "".join(f"word{i} \U0001F600\U0001F389\n" for i in range(400)) + "x" * 3100 + " end"
        parts = drafts.message_parts(self.item(text))
        self.assertGreater(len(parts), 3)
        self.assertTrue(all(len(p) <= 1500 for p in parts), [len(p) for p in parts])
        body = []
        for i, part in enumerate(parts, 1):
            head = f"\U0001F916 Draft waiting for your OK (job 481, part {i} of {len(parts)})\n"
            self.assertTrue(part.startswith(head), part[:80])
            body.append(part[len(head):])
        top = "To: Dana <dana@example.com>\nChannel: email\n\n"
        end = "\n\nTo approve: say yes in the voice chat, or use the dashboard."
        self.assertTrue(body[0].startswith(top))
        self.assertTrue(body[-1].endswith(end))
        body[0] = body[0][len(top):]
        body[-1] = body[-1][:-len(end)]
        self.assertEqual("".join(body), text)
        self.assertTrue(body[0].endswith("\n"), "cut after a line, not inside a word")

    def test_a_very_long_to_line_still_fits(self):
        item = {**self.item("To: " + "a" * 2000 + "\n\nHi\n"), "to": "a" * 2000}
        parts = drafts.message_parts(item)
        self.assertTrue(all(len(p) <= 1500 for p in parts), [len(p) for p in parts])


class CheckTest(Base):
    def run_check(self, root):
        registry = self.tmp / "projects.json"
        registry.write_text(json.dumps([str(root.parent)]))
        with unittest.mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(registry)}), \
                unittest.mock.patch("sys.stdout", new=io.StringIO()), unittest.mock.patch("sys.stderr", new=io.StringIO()):
            return drafts.main(["check"])

    def test_check_exit_codes(self):
        root = make_root(self.tmp, [task_job(1)], {"101-job/draft-1.md": DRAFT})
        told = root / "jobs" / "101-job" / "draft-told.json"
        self.assertEqual(self.run_check(root), 75, "nothing texted")
        self.assertFalse(told.exists(), "check only reads")
        told.write_text(json.dumps({"draft-1.md": {"told": None, "partial": DRAFT, "sent": 1}}))
        self.assertEqual(self.run_check(root), 75, "part way")
        (root / "board.json").write_text(json.dumps({"jobs": [task_job(1, stage="done")]}))
        self.assertEqual(self.run_check(root), 75, "a part-texted draft of a finished job is not texted")
        (root / "board.json").write_text(json.dumps({"jobs": [task_job(1)]}))
        told.write_text(json.dumps({"draft-1.md": {"told": DRAFT}}))
        self.assertEqual(self.run_check(root), 0)
        (root / "board.json").write_text(json.dumps({"jobs": [task_job(1, stage="done")]}))
        self.assertEqual(self.run_check(root), 0, "a texted draft of a finished job still counts")
        (root / "board.json").write_text(json.dumps({"jobs": [task_job(1), task_job(2)]}))
        (root / "jobs" / "102-job").mkdir()
        (root / "jobs" / "102-job" / "draft-1.md").write_text("To: a@b.co\n\nnew\n")
        self.assertEqual(self.run_check(root), 75, "one waiting draft untexted")
        (root / "board.json").write_text("{not json")
        self.assertEqual(self.run_check(root), 75)
        other = make_root(self.tmp, [], project="billmeez")
        self.assertEqual(self.run_check(other), 75, "no messageManager project")


if __name__ == "__main__":
    unittest.main()
