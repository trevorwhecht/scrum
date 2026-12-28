"""Job 3468: Trevor's own click on a rework option whose command is still a `<placeholder>` template, with no typed note,
is refused before any pick is recorded; a typed note or a plain rework text still goes through."""
import unittest
from unittest import mock

import test_serve  # module import only: unittest must not collect ServeTest a second time from here

ServeBase = type("ServeBase", (unittest.TestCase,),
                 {k: v for k, v in vars(test_serve.ServeTest).items() if not k.startswith("test_")})


class AnswerPlaceholderNote(ServeBase):
    def asked_rework(self, text):
        job_id = self.serve.board.cmd_new(self.root, "Asked rework")
        opts = [{"key": "a", "label": "Send back with a note", "command": f'rework {job_id} "{text}"'},
                {"key": "b", "label": "Remove this job", "command": f"abort {job_id} --cascade"}]
        self.edit_job(job_id, stage="needs-human", reason="blocked: x. Fix: pick one.", question="Fix it?", options=opts)
        self.addCleanup(lambda: self.stage_of(job_id)["stage"] == "aborted"
                        or self.serve.board.cmd_abort(self.root, job_id, False))
        return job_id

    def answer(self, job_id, body):
        with mock.patch.object(self.serve, "rework_job", return_value=True) as rework:
            return self.raw_post(f"/api/p/repo/jobs/{job_id}/answer", {"key": "a", **body}), rework

    def test_placeholder_without_note_is_refused(self):
        job_id = self.asked_rework("<fix text>")
        for body in ({}, {"note": "   "}):
            (code, out), rework = self.answer(job_id, body)
            self.assertEqual(code, 400)
            self.assertIn("Type what the builder should change", out["error"])
            rework.assert_not_called()
        self.assertEqual(self.stage_of(job_id)["stage"], "needs-human")

    def test_placeholder_with_note_and_plain_text_go_through(self):
        job_id = self.asked_rework("<fix text>")
        (code, _), rework = self.answer(job_id, {"note": "make it blue"})
        self.assertNotEqual(code, 400)
        self.assertEqual(rework.call_args.args[-1], "make it blue")
        other = self.asked_rework("fix the typo")
        (code, _), rework = self.answer(other, {})
        self.assertNotEqual(code, 400)
        self.assertEqual(rework.call_args.args[-1], "fix the typo")


if __name__ == "__main__":
    unittest.main()
