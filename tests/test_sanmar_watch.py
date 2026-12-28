import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

SKILL_DIR = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL_DIR))

import sanmar_watch  # noqa: E402

SANMAR = "SanMar Integrations <sanmarintegrations@sanmar.com>"
ME = "Trevor <trevor@example.com>"
NOW = 1796000000.0


def msg(mid, sender=SANMAR, labels=("INBOX",), at=NOW - 100, subject="Re: API access", text="Your key is live.",
        html=None):
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")
    body = {"mimeType": "text/html", "body": {"data": enc(html)}} if html is not None else {
        "mimeType": "text/plain", "body": {"data": enc(text)}}
    return {"id": mid, "labelIds": list(labels), "internalDate": str(int(at * 1000)),
            "payload": {"mimeType": "multipart/alternative", "parts": [body], "headers": [
                {"name": "From", "value": sender}, {"name": "Subject", "value": subject},
                {"name": "Date", "value": "Mon, 30 Nov 2026 10:00:00 -0700"}]}}


def mine(mid, at=NOW - 500, labels=("SENT",), text="Can you turn on our access?"):
    return msg(mid, sender=ME, labels=labels, at=at, subject="API access", text=text)


class Watch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(self.tmp / "state" / "projects.json")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SCRUM_PULSE", None)
        os.environ.pop("SCRUM_MCP_ACTIONS_LOG", None)
        (self.tmp / "state").mkdir()
        self.repo = self.tmp / "onewitharts"
        self.root = self.repo / "scrum"
        self.root.mkdir(parents=True)
        (self.repo / ".env.local").write_text(
            "GMAIL_CLIENT_ID=cid-1\nGMAIL_CLIENT_SECRET=sec-2\nGMAIL_REFRESH_TOKEN=ref-3\nOTHER=x\n")
        self.threads = {}
        self.calls = []
        self.started = []
        self.texts = []
        self.boom = None

    def fetch(self, url, data=None, token=None):
        self.calls.append((url, data, token))
        if self.boom:
            raise self.boom
        if data is not None:
            return {"access_token": "tok"}
        path = urlparse(url).path
        if path.endswith("/messages"):
            return {"messages": [{"id": m["id"], "threadId": t} for t, ms in self.threads.items() for m in ms
                                 if "sanmar" in str(m["payload"]["headers"])]}
        return {"id": path.rsplit("/", 1)[1], "messages": self.threads[path.rsplit("/", 1)[1]]}

    def tick(self, now=NOW, repo=None, send_ok=True):
        repo = repo or self.repo
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            sanmar_watch.tick(repo, repo / "scrum", now=now, fetch=self.fetch, start_job=self.started.append,
                              send_text=lambda text, to: self.texts.append((text, to)) or send_ok)
        self.err = err.getvalue()

    def jobs(self):
        try:
            return json.loads((self.root / "board.json").read_text())["jobs"]
        except OSError:
            return []

    def feature(self, job_id):
        return (self.root / "jobs" / job_id / "feature.md").read_text()

    def test_only_integration_replies(self):
        self.threads = {
            "a1": [mine("a10"), msg("a11")],
            "b1": [msg("b10", subject="Maintenance window")],
            "c1": [mine("c10"), msg("c11", sender="SanMar <promo@sanmar.com>")],
            "d1": [mine("d10"), msg("d11"), mine("d12", at=NOW - 50)],
            "e1": [mine("e10"), msg("e11"), mine("e12", at=NOW - 50, labels=("DRAFT",))],
            "f1": [mine("f10", labels=("DRAFT",)), msg("f11")],
        }
        self.tick(repo=self.tmp / "billmeez")
        self.assertEqual(self.calls, [])
        self.tick()
        self.assertEqual(len(self.started), 2)
        features = "".join(self.feature(j) for j in self.started)
        self.assertIn("a11", features)
        self.assertIn("e11", features)
        url, data, _ = self.calls[0]
        self.assertEqual(url, "https://oauth2.googleapis.com/token")
        self.assertEqual(parse_qs(data), {"client_id": ["cid-1"], "client_secret": ["sec-2"],
                                                   "refresh_token": ["ref-3"], "grant_type": ["refresh_token"]})
        self.assertEqual(parse_qs(urlparse(self.calls[1][0]).query)["q"],
                         ["from:sanmarintegrations@sanmar.com newer_than:14d"])
        self.assertEqual(self.calls[1][2], "tok")

    def test_gmail_failure_changes_nothing(self):
        self.threads = {"a1": [mine("a10"), msg("a11")]}
        self.boom = OSError("boom sec-2 ref-3")
        self.tick()
        self.assertEqual(self.err, "watchdog: sanmar: OSError\n")
        self.assertEqual(self.started, [])
        self.assertEqual(self.jobs(), [])
        self.assertEqual(list((self.tmp / "state").glob("sanmar-watch.json")), [])
        self.assertEqual(self.texts, [])


if __name__ == "__main__":
    unittest.main()
