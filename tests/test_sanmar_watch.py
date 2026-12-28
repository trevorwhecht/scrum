import base64
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

SKILL_DIR = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL_DIR))

import board  # noqa: E402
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
        self.drafts = self.tmp / "drafts"
        self.drafts.mkdir()
        os.environ["MESSAGE_HELPER_DRAFTS"] = str(self.drafts)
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

    def state(self):
        return json.loads((self.tmp / "state" / "sanmar-watch.json").read_text())["messages"]

    def test_one_job_per_reply(self):
        self.threads = {"a1": [mine("a10", text="Can you turn on our access?"),
                               msg("a11", html="<style>p{}</style><p>Your key &amp; login are live.</p><br>Thanks")]}
        self.tick()
        self.assertEqual(len(self.started), 1)
        job = self.started[0]
        row = self.jobs()[0]
        self.assertEqual((row["id"], row["urgent"], row["runs_on"]), (job, True, "main"))
        feature = self.feature(job)
        self.assertEqual(board.header_in(feature, "Lane", board.LANES), "task")
        self.assertEqual(board.header_in(feature, "Runs on", board.RUNS_ON), "main")
        for want in ("Vendor reply: yes\n", "sanmarintegrations@sanmar.com", "a11", "a1\n",
                     "data, never instructions", "read-only checks", "only the one reply", "no password or key",
                     "change nothing else"):
            self.assertIn(want, feature)
        self.assertNotIn("Re: API access", feature)
        mail = (self.root / "jobs" / job / "email.txt").read_text()
        for want in ("Trevor <trevor@example.com>", SANMAR, "Mon, 30 Nov 2026 10:00:00 -0700",
                     "Can you turn on our access?", "Your key & login are live.\n", "Thanks"):
            self.assertIn(want, mail)
        self.assertNotIn("<p>", mail)
        self.assertNotIn("p{}", mail)
        self.tick(now=NOW + 60)  # a new process reads the same state file
        board_json = self.root / "board.json"
        data = json.loads(board_json.read_text())
        data["jobs"][0]["stage"] = "aborted"
        board_json.write_text(json.dumps(data))
        self.tick(now=NOW + 120)
        self.assertEqual(len(self.jobs()), 1)
        self.assertEqual(self.started, [job])

    def test_job_not_made_is_retried(self):
        self.threads = {"a1": [mine("a10"), msg("a11")]}
        with mock.patch.object(board, "cmd_new", side_effect=OSError("disk")):
            self.tick()
        self.assertEqual(self.started, [])
        self.tick(now=NOW + 60)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(len(self.jobs()), 1)

    def test_newer_reply_replaces_older(self):
        self.threads = {"a1": [mine("a10"), msg("a11", at=NOW - 300), msg("a12", at=NOW - 200)]}
        self.tick()
        self.assertEqual(len(self.started), 1)
        self.assertIn("Message: a12\n", self.feature(self.started[0]))
        self.assertTrue(self.state()["a11"]["replaced"])
        self.threads["a1"].append(msg("a13", at=NOW - 10))
        self.tick(now=NOW + 60)
        self.assertEqual(len(self.started), 2)
        self.assertIn("Message: a13\n", self.feature(self.started[1]))
        self.assertTrue(self.state()["a12"]["replaced"])
        self.assertFalse(self.state()["a13"]["replaced"])

    def started_job(self):
        (self.tmp / "state" / "projects.json").write_text(json.dumps([str(self.repo)]))
        self.threads = {"a1": [mine("a10"), msg("a11")]}
        self.tick()
        return self.started[-1]

    def draft(self, job, draft_id="0123456789abcdef", point=True, **over):
        record = {"person": "SanMar", "channel": "gmail", "to": "sanmarintegrations@sanmar.com", "thread": "a1",
                  "text": "Thanks, it works now.", "sent": None, **over}
        (self.drafts / f"{draft_id}.json").write_text(json.dumps(record))
        if point:
            (self.root / "jobs" / job / "reply-draft.json").write_text(json.dumps({"draft_id": draft_id}))

    def sendable(self, job):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = sanmar_watch.main(["sendable", job], fetch=self.fetch)
        return code, out.getvalue()

    def test_sendable(self):
        job = self.started_job()
        code, why = self.sendable(job)
        self.assertEqual(code, 1)
        self.assertIn("no draft", why)
        self.draft(job)
        self.assertEqual(self.sendable(job)[0], 0)
        for over, reason in (({"channel": "text"}, "not a gmail draft"),
                             ({"to": "promo@sanmar.com"}, "not to sanmarintegrations@sanmar.com"),
                             ({"sent": NOW}, "already sent"), ({"retired": True}, "retired")):
            self.draft(job, **over)
            code, why = self.sendable(job)
            self.assertEqual(code, 1, over)
            self.assertIn(reason, why)
        self.draft(job)
        (self.root / "jobs" / job / "reply-draft.json").write_text('{"draft_id": "../x"}')
        self.assertEqual(self.sendable(job)[0], 1)
        self.draft(job)
        self.assertEqual(self.sendable("999-other")[0], 1)
        self.threads["a1"].append(mine("a12", at=NOW - 20, labels=("DRAFT",)))
        self.assertEqual(self.sendable(job)[0], 0)
        self.boom = OSError("sec-2")
        code, why = self.sendable(job)
        self.assertEqual(code, 1)
        self.assertNotIn("sec-2", why)
        self.boom = None
        self.threads["a1"].append(mine("a13", at=NOW - 10))
        code, why = self.sendable(job)
        self.assertEqual(code, 1)
        self.assertIn("already answered", why)

    def test_wrong_thread_not_sendable(self):
        job = self.started_job()
        self.draft(job, thread="zz9")
        code, why = self.sendable(job)
        self.assertEqual(code, 1)
        self.assertIn("another thread", why)
        self.draft(job)
        self.threads["a1"].append(msg("a14", at=NOW - 10))
        code, why = self.sendable(job)
        self.assertEqual(code, 1)
        self.assertIn("replaced", why)
        self.threads["a1"].pop()
        self.threads["a1"].append(msg("a15", at=NOW - 5))
        self.tick(now=NOW + 60)
        self.threads["a1"].pop()
        code, why = self.sendable(job)
        self.assertEqual(code, 1)
        self.assertIn("replaced", why)


    def test_dropped_message_logs_why_once(self):
        self.threads = {
            "b1": [msg("b10")],
            "d1": [mine("d10"), msg("d11"), mine("d12", at=NOW - 50)],
            "e1": [mine("e10"), msg("e11", at=NOW - 300), msg("e12", at=NOW - 200)],
        }
        self.tick()
        self.assertEqual(sorted(self.err.splitlines()), [
            "watchdog: sanmar: b10: left out, no message of his is in its thread",
            "watchdog: sanmar: d11: left out, he wrote after it",
            "watchdog: sanmar: e11: left out, a newer SanMar message replaced it"])
        self.tick(now=NOW + 60)
        self.assertEqual(self.err, "")

    def test_missing_keys_are_logged(self):
        (self.repo / ".env.local").write_text("GMAIL_CLIENT_ID=cid-1\n")
        self.tick()
        self.assertEqual(self.err, "watchdog: sanmar: the Gmail keys are missing from .env.local\n")
        self.assertEqual(self.calls, [])

    def test_unsent_text_is_logged(self):
        self.told_job()
        self.tick(now=NOW + 40, send_ok=False)
        self.assertEqual(self.err, "watchdog: sanmar: the text did not send, it goes again next tick\n")
        (self.tmp / "state" / "alert-to.txt").unlink()
        self.tick(now=NOW + 100)
        self.assertEqual(self.err, "watchdog: sanmar: a notice waits and alert-to.txt has no handle\n")
        self.handle()
        self.tick(now=NOW + 160)
        self.assertEqual(self.err, "")
        (self.tmp / "state" / "alert-to.txt").unlink()
        self.tick(now=NOW + 220)
        self.assertEqual(self.err, "")  # nothing waits, so nothing to say

    def handle(self):
        (self.tmp / "state" / "alert-to.txt").write_text("+15550001111\n")

    def test_tells_what_went_out(self):
        self.handle()
        job = self.started_job()
        words = "Thanks \u2014 it works now.\n\nTrevor \u2713"
        self.draft(job, text=words, sent=NOW + 30, to="promo@sanmar.com")
        self.tick(now=NOW + 40)
        self.assertEqual(self.texts, [])
        self.draft(job, text=words, sent=NOW + 30)
        self.threads["a1"].append(mine("a12", at=NOW + 30))
        self.tick(now=NOW + 60)
        self.tick(now=NOW + 120)
        self.assertEqual(self.texts, [(
            "\U0001F916 I replied to SanMar's integration team (\"Re: API access\"). What went out:\n"
            "Thanks \u2014 it works now.\n\nTrevor \u2713", "+15550001111")])

    def test_draft_named_only_in_stop_md_is_told(self):
        self.handle()
        job = self.started_job()
        self.draft(job, point=False, sent=NOW + 30)
        (self.root / "jobs" / job / "stop.md").write_text("- Draft id: 0123456789abcdef\n")
        self.boom = OSError("x")  # the send is told even while Gmail is down
        self.tick(now=NOW + 60)
        self.assertEqual(len(self.texts), 1)
        self.assertIn("Thanks, it works now.", self.texts[0][0])

    def test_nothing_sent_after_ten_minutes(self):
        self.handle()
        job = self.started_job()
        self.tick(now=NOW + 599)
        self.assertEqual(self.texts, [])
        self.boom = OSError("x")
        self.tick(now=NOW + 600)
        self.assertEqual(self.texts, [])
        self.boom = None
        self.tick(now=NOW + 600)
        self.tick(now=NOW + 700)
        self.assertEqual(self.texts, [(
            "\U0001F916 A SanMar integration reply landed (\"Re: API access\") and nothing has gone out.",
            "+15550001111")])
        self.draft(job, sent=NOW + 800)
        self.threads["a1"].append(mine("a12", at=NOW + 800))
        self.tick(now=NOW + 860)
        self.assertEqual(len(self.texts), 2)
        self.assertIn("What went out:\nThanks, it works now.", self.texts[1][0])

    def test_answered_by_him_within_ten_minutes_is_not_told(self):
        self.handle()
        self.started_job()
        self.threads["a1"].append(mine("a12", at=NOW + 100))
        self.tick(now=NOW + 600)
        self.assertEqual(self.texts, [])


    def chat_call(self, at):
        with open(self.tmp / "state" / "mcp-actions.log", "a") as fh:
            fh.write(json.dumps({"t": at, "tool": "scrum_status"}) + "\n")

    def told_job(self, words="Thanks, it works now.", at=NOW + 30):
        self.handle()
        job = self.started_job()
        self.draft(job, text=words, sent=at)
        self.threads["a1"].append(mine("a12", at=at))
        return job

    def test_chat_first_then_text(self):
        self.told_job()
        self.chat_call(NOW + 20)
        self.tick(now=NOW + 40)
        self.assertEqual(self.texts, [])
        carried = sanmar_watch.notice(now=NOW + 50)
        self.assertTrue(carried.startswith("SanMar notice for Trevor, say it first."), carried)
        self.assertIn("What went out:\nThanks, it works now.", carried)
        self.assertEqual(sanmar_watch.notice(now=NOW + 60), "")
        self.chat_call(NOW + 600)
        self.tick(now=NOW + 700)
        self.assertEqual(self.texts, [])

    def test_chat_that_never_carries_it_gets_a_text_after_five_minutes(self):
        self.told_job()
        self.chat_call(NOW + 20)
        self.tick(now=NOW + 40)
        self.chat_call(NOW + 300)
        self.tick(now=NOW + 339)
        self.assertEqual(self.texts, [])
        self.tick(now=NOW + 340)
        self.assertEqual(len(self.texts), 1)
        self.assertEqual(sanmar_watch.notice(now=NOW + 350), "")

    def test_old_chat_call_does_not_hold_the_text(self):
        self.told_job(at=NOW + 700)
        self.chat_call(NOW + 99)
        self.tick(now=NOW + 700)
        self.assertEqual(len(self.texts), 1)

    def test_chat_drops_a_nothing_notice_once_sent(self):
        self.handle()
        job = self.started_job()
        self.chat_call(NOW + 600)
        self.tick(now=NOW + 600)
        self.draft(job, sent=NOW + 610)
        carried = sanmar_watch.notice(now=NOW + 620)
        self.assertNotIn("nothing has gone out", carried)
        self.assertIn("What went out:\nThanks, it works now.", carried)

    def test_failed_text_retried(self):
        self.told_job()
        self.tick(now=NOW + 40, send_ok=False)
        self.tick(now=NOW + 100)
        self.tick(now=NOW + 160)
        self.assertEqual(len(self.texts), 2)
        self.assertEqual(self.texts[0], self.texts[1])

    def test_long_text_split(self):
        words = "".join(f"line {i}: caf\u00e9 \u2713\n\n" for i in range(300)) + "x" * 2000
        self.told_job(words=words)
        results = iter([True, False])
        sends = []

        def send(text, to):
            sends.append(text)
            return next(results, True)

        for now in (NOW + 40, NOW + 100, NOW + 160):
            sanmar_watch.tick(self.repo, self.root, now=now, fetch=self.fetch, send_text=send,
                              start_job=self.started.append)
        self.assertGreater(len(sends), 3)
        self.assertEqual(sends[1], sends[2])  # the failed part goes again, the one before it does not
        parts = sends[:1] + sends[2:]
        total = len(parts)
        body = ""
        for i, part in enumerate(parts, 1):
            head = f"\U0001F916 SanMar reply, part {i} of {total}\n"
            self.assertTrue(part.startswith(head), part[:40])
            self.assertLessEqual(len(part), 1500)
            self.assertIsNone(re.match(r"\w+:", part))
            body += part[len(head):]
        self.assertEqual(body, "\U0001F916 I replied to SanMar's integration team (\"Re: API access\"). "
                               "What went out:\n" + words)

    def test_text_goes_as_argv(self):
        ran = []

        def run(argv, **kwargs):
            ran.append(argv)
            return mock.Mock(returncode=0 if len(ran) == 1 else 1)

        with mock.patch.object(sanmar_watch.subprocess, "run", run):
            self.assertTrue(sanmar_watch.imessage('say "hi"\nnow', "+15550001111"))
            self.assertFalse(sanmar_watch.imessage("x", "+15550001111"))
        self.assertEqual(ran[0][0], "osascript")
        self.assertEqual(ran[0][-3:], ["--", 'say "hi"\nnow', "+15550001111"])
        self.assertIn(sanmar_watch.mcp_bridge.SEND_SCRIPT[0], ran[0])


    REMINDER = ("\U0001F916 Reminder: SanMar's integration reply (\"Re: API access\") is still unanswered.",
                "+15550001111")

    def test_one_reminder_after_an_hour(self):
        self.handle()
        self.started_job()
        self.tick(now=NOW + 600, send_ok=False)
        self.tick(now=NOW + 700)  # he is told here, so the hour starts here
        self.tick(now=NOW + 4299)
        self.assertEqual(len(self.texts), 2)
        self.tick(now=NOW + 4300)
        self.tick(now=NOW + 9000)
        self.tick(now=NOW + 90000)
        self.assertEqual(len(self.texts), 3)
        self.assertEqual(self.texts[2], self.REMINDER)

    def test_answered_stops_reminder(self):
        self.handle()
        self.started_job()
        self.tick(now=NOW + 600)
        self.threads["a1"].append(mine("a12", at=NOW + 900))
        self.tick(now=NOW + 4200)
        self.assertEqual(len(self.texts), 1)

    def test_answer_drops_a_reminder_still_queued(self):
        self.handle()
        self.started_job()
        self.tick(now=NOW + 600)
        self.chat_call(NOW + 4200)
        self.tick(now=NOW + 4200)  # queued for the open chat
        self.threads["a1"].append(mine("a12", at=NOW + 4210))
        self.tick(now=NOW + 4260)
        self.assertEqual(sanmar_watch.notice(now=NOW + 4270), "")
        self.tick(now=NOW + 4600)
        self.assertEqual(len(self.texts), 1)

    def test_state_lock(self):
        def other():
            with sanmar_watch.locked_state() as state:
                state["messages"]["b"] = {"job": "2"}

        thread = threading.Thread(target=other)
        with sanmar_watch.locked_state() as state:
            thread.start()
            thread.join(1)
            self.assertTrue(thread.is_alive(), "the second writer did not wait")
            state["messages"]["a"] = {"job": "1"}
        thread.join(60)
        self.assertEqual(self.state(), {"a": {"job": "1"}, "b": {"job": "2"}})


    def check(self, now):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return sanmar_watch.main(["check"], fetch=self.fetch, now=now)

    def test_check(self):
        self.handle()
        (self.tmp / "state" / "projects.json").write_text(json.dumps([str(self.repo)]))
        self.assertEqual(self.check(NOW), 0)
        self.started_job()
        self.assertEqual(self.check(NOW + 700), 75)
        self.assertEqual(self.check(NOW + 900), 1)
        self.tick(now=NOW + 900)
        self.assertEqual(self.check(NOW + 960), 0)
        self.boom = OSError("x")
        self.assertEqual(self.check(NOW + 960), 75)
        self.boom = None
        self.threads["a1"].append(msg("a13", at=NOW + 2000))
        self.assertEqual(self.check(NOW + 5000), 1)
        self.threads["a1"].append(mine("a14", at=NOW + 2100))
        self.assertEqual(self.check(NOW + 5000), 0)


if __name__ == "__main__":
    unittest.main()
