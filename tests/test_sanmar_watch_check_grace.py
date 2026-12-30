import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_sanmar_watch import NOW, SKILL_DIR, mine, msg  # noqa: E402

sys.path.insert(0, str(SKILL_DIR))
import sanmar_watch  # noqa: E402

WEEK = 7 * 86400


class CheckGraceRepro(unittest.TestCase):
    """Job 3518: `check` failed a reply the watch had taken 642 s earlier because the email itself was a week old."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        state = self.tmp / "state"
        state.mkdir()
        env = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(state / "projects.json")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LIVE_CHECK_SINCE", None)
        self.repo = self.tmp / "onewitharts"
        (self.repo / "scrum").mkdir(parents=True)
        (self.repo / ".env.local").write_text("GMAIL_CLIENT_ID=a\nGMAIL_CLIENT_SECRET=b\nGMAIL_REFRESH_TOKEN=c\n")
        (state / "projects.json").write_text(json.dumps([str(self.repo)]))
        self.threads = {"a1": [mine("a10", at=NOW - WEEK - 3600), msg("a11", at=NOW - WEEK)]}
        (state / "sanmar-watch.json").write_text(json.dumps({"messages": {"a11": {
            "thread": "a1", "subject": "Re: API access", "at": int((NOW - WEEK) * 1000), "job": "3245",
            "made": NOW - 642, "replaced": False}}, "notices": []}))

    def fetch(self, url, data=None, token=None):
        if data is not None:
            return {"access_token": "tok"}
        if url.split("?")[0].endswith("/messages"):
            return {"messages": [{"id": m["id"], "threadId": t} for t, ms in self.threads.items() for m in ms]}
        thread = url.split("?")[0].rsplit("/", 1)[1]
        return {"id": thread, "messages": self.threads[thread]}

    def test_check_waits_for_an_old_reply_the_watch_just_took(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sanmar_watch.main(["check"], fetch=self.fetch, now=NOW)
        self.assertEqual((code, out.getvalue()), (75, "a11: unanswered and he has not been told yet\n"))


if __name__ == "__main__":
    unittest.main()
