import base64
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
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
        os.environ.pop("LIVE_CHECK_SINCE", None)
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
        self.thread_errors = {}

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
        if path.rsplit("/", 1)[1] in self.thread_errors:
            error = urllib.error.HTTPError(url, self.thread_errors[path.rsplit("/", 1)[1]], "no", {}, io.BytesIO())
            self.addCleanup(error.close)  # an unclosed one prints a warning into the captured log
            raise error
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
        (self.tmp / "billmeez").mkdir()
        (self.tmp / "billmeez" / ".env.local").write_text((self.repo / ".env.local").read_text())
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

    def helper(self, watched=None):
        """Message Helper as `draft` uses it: it replies in the newest thread with the address unless given a thread."""
        mail = lambda mid, body: types.SimpleNamespace(id=mid, body=body)
        threads = {"a1": watched or [mail("a10", "Can you turn on our access?"), mail("a11", "Your key is live.\n> quoted"),
                                     mail("a12", "unsent words")],
                   "b1": [mail("b10", "Visit our tradeshow booth.")]}
        asked = self.asked = []
        gmail = types.SimpleNamespace(get_thread=lambda t, token: threads[t],
                                      search_thread_ids=lambda *a, **k: ["b1"])

        def draft(query, channel, about, *, thread=None):
            if not about.strip():
                return {"status": "refused", "reason": "--about or --body is needed"}
            asked.append((query, channel, about, thread))
            record = {"id": "00112233aabbccdd", "person": query, "channel": channel, "to": query,
                      "thread": thread or gmail.search_thread_ids()[0], "text": "Thank you.", "sent": None}
            (self.drafts / f"{record['id']}.json").write_text(json.dumps(record))
            return {"status": "drafted", **record}

        return types.SimpleNamespace(gmail=gmail, _gmail_access=lambda: "tok", _gmail_to=lambda p, now: {},
                                     draft=draft)

    def run_draft(self, job, helper, about="It's on, café"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sanmar_watch.main(["draft", job, "--about", about], helper=helper)
        return code, json.loads(out.getvalue())

    def test_draft_lands_in_the_watched_thread(self):
        """A broadcast newer than the reply, in another thread, never takes the draft."""
        job = self.started_job()
        self.threads["b1"] = [msg("b10", at=NOW - 10, subject="Tradeshow")]
        helper = self.helper()
        newest, search = helper._gmail_to, helper.gmail.search_thread_ids
        code, made = self.run_draft(job, helper)
        self.assertEqual(code, 0)
        self.assertEqual(made["thread"], "a1")
        self.assertEqual(self.asked, [("sanmarintegrations@sanmar.com", "gmail", "It's on, café", "a1")])
        self.assertIs(helper._gmail_to, newest)  # Message Helper is asked for the thread, never patched
        self.assertIs(helper.gmail.search_thread_ids, search)
        (self.root / "jobs" / job / "reply-draft.json").write_text(json.dumps({"draft_id": made["id"]}))
        self.assertEqual(self.sendable(job), (0, "sendable\n"))

    def test_draft_that_cannot_be_made_says_why(self):
        job = self.started_job()
        self.assertEqual(self.run_draft("999-other", self.helper()),
                         (1, {"status": "refused", "reason": "no SanMar reply is waiting on job 999-other"}))
        gone = self.helper(watched=[types.SimpleNamespace(id="a10", body="x")])
        self.assertEqual(self.run_draft(job, gone),
                         (1, {"status": "refused", "reason": "the SanMar message is not in its thread any more"}))
        broken = self.helper()
        broken.gmail.get_thread = mock.Mock(side_effect=OSError("secret-token"))
        self.assertEqual(self.run_draft(job, broken),
                         (1, {"status": "failed", "reason": "Gmail could not be read (OSError)"}))
        self.assertEqual(self.run_draft(job, self.helper(), about=" ")[0], 1)
        self.assertEqual(list(self.drafts.iterdir()), [])

    def test_draft_loads_message_helper_from_the_working_directory(self):
        core = self.tmp / "mm" / "message_manager" / "core"
        core.mkdir(parents=True)
        (core / "message_helper.py").write_text("NAME = 'from the working directory'\n")
        code = ("import sys; sys.path[:] = [p for p in sys.path if p]; "
                f"sys.path.insert(0, {str(SKILL_DIR)!r}); import sanmar_watch; "
                "print(sanmar_watch.message_helper().NAME)")
        run = subprocess.run([sys.executable, "-c", code], cwd=self.tmp / "mm", capture_output=True, text=True, timeout=120)
        self.assertEqual((run.stdout, run.returncode), ("from the working directory\n", 0), run.stderr)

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
        self.assertEqual(self.check(NOW + 900), 75)
        self.assertEqual(self.check(NOW + 1200), 1)
        self.tick(now=NOW + 1200)
        self.assertEqual(self.check(NOW + 1260), 0)
        self.boom = OSError("x")
        self.assertEqual(self.check(NOW + 1260), 75)
        self.boom = None
        self.threads["a1"].append(msg("a13", at=NOW + 2000))
        self.assertEqual(self.check(NOW + 5000), 1)
        self.threads["a1"].append(mine("a14", at=NOW + 2100))
        self.assertEqual(self.check(NOW + 5000), 0)

    def old_reply(self):
        self.register()
        self.threads = {"a1": [mine("a10", at=NOW - 8 * 86400), msg("a11", at=NOW - 7 * 86400)]}

    def test_check_fails_once_the_watch_is_out_of_time(self):
        self.old_reply()
        self.tick()  # the watch takes the week-old reply at NOW
        self.assertEqual(self.state()["a11"]["made"], NOW)
        self.assertEqual(self.said(NOW + 1199), (75, "a11: unanswered and he has not been told yet\n"))
        self.assertEqual(self.said(NOW + 1200), (1, "a11: unanswered and he has not been told\n"))
        self.tick(now=NOW + 1300)  # no alert handle, so nothing is delivered
        self.assertEqual(self.texts, [])
        self.assertEqual(self.said(NOW + 1300)[0], 1)
        self.assertEqual(self.state()["a11"]["made"], NOW)
        state = json.loads((self.tmp / "state" / "sanmar-watch.json").read_text())
        for delivered, want in ((None, 1), ("texting", 1), ("chat", 0), ("text", 0)):
            self.seed(state["messages"], [self.note("a11", kind="nothing", delivered=delivered)])
            self.assertEqual(self.said(NOW + 1300)[0], want, delivered)

    def test_check_counts_from_mark_done_for_an_unrecorded_reply(self):
        self.old_reply()
        with mock.patch.dict(os.environ, {"LIVE_CHECK_SINCE": str(int(NOW))}):
            self.assertEqual(self.said(NOW), (75, "a11: unanswered and he has not been told yet\n"))
            self.assertEqual(self.said(NOW + 1199)[0], 75)
            self.assertEqual(self.said(NOW + 1200), (1, "a11: unanswered and he has not been told\n"))
            self.threads["b1"] = [mine("b10", at=NOW + 50), msg("b11", at=NOW + 100)]  # arrived after Mark done
            self.assertEqual(self.said(NOW + 1299), (1, "a11: unanswered and he has not been told\n"
                                                        "b11: unanswered and he has not been told yet\n"))
            del self.threads["a1"]
            self.assertEqual(self.said(NOW + 1300)[0], 1)
        self.assertFalse((self.tmp / "state" / "sanmar-watch.json").exists())

    def test_check_without_live_check_since(self):
        self.old_reply()
        for since in (None, "", "abc"):
            env = {} if since is None else {"LIVE_CHECK_SINCE": since}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(self.said(NOW), (1, "a11: unanswered and he has not been told\n"), since)
        self.threads = {"a1": [mine("a10", at=NOW - 200), msg("a11", at=NOW - 100)]}
        self.seed({"a11": {"thread": "a1", "subject": "Re: API access", "at": int((NOW - 100) * 1000), "job": "1",
                           "replaced": False}})  # written before entries had `made`
        with mock.patch.dict(os.environ, {"LIVE_CHECK_SINCE": str(int(NOW + 1000))}):
            self.assertEqual(self.said(NOW + 1099)[0], 75)
            self.assertEqual(self.said(NOW + 1100), (1, "a11: unanswered and he has not been told\n"))


    # one case per guard: each fails when its guard alone is taken out

    def seed(self, messages=None, notices=None):
        (self.tmp / "state" / "sanmar-watch.json").write_text(
            json.dumps({"messages": messages or {}, "notices": notices or []}))

    def all_notices(self):
        return json.loads((self.tmp / "state" / "sanmar-watch.json").read_text())["notices"]

    def kinds(self):
        return [(n["msg"], n["kind"]) for n in self.all_notices()]

    def note(self, msg_id="m1", kind="sent", **over):
        return {"msg": msg_id, "kind": kind, "text": "\U0001F916 " + msg_id, "created": NOW, "delivered": None, **over}

    def register(self):
        (self.tmp / "state" / "projects.json").write_text(json.dumps([str(self.repo)]))

    def test_every_key_is_needed(self):
        for env in ("GMAIL_CLIENT_ID=a\nGMAIL_CLIENT_SECRET=b\nOTHER=x\n",
                    "GMAIL_CLIENT_ID=a\nGMAIL_CLIENT_SECRET=b\nGMAIL_REFRESH_TOKEN=\n"):
            (self.repo / ".env.local").write_text(env)
            self.tick()
            self.assertIn("keys are missing", self.err, env)
        self.assertEqual(self.calls, [])

    def test_a_token_that_is_no_token(self):
        for bad in (5, ""):
            with mock.patch.object(Watch, "fetch", lambda s, url, data=None, token=None: {"access_token": bad}):
                self.tick()
            self.assertEqual(self.err, "watchdog: sanmar: ValueError\n", bad)

    def test_state_folder_is_made(self):
        with mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(self.tmp / "new" / "projects.json")}):
            with sanmar_watch.locked_state() as state:
                state["messages"]["a"] = {}
        self.assertTrue((self.tmp / "new" / "sanmar-watch.json").is_file())

    def test_state_path_outside_tests(self):
        os.environ.pop("SCRUM_REGISTRY")
        with mock.patch.object(sanmar_watch.mcp_bridge, "state_dir", lambda: self.tmp / "real"):
            self.assertIsNone(sanmar_watch.state_path())
            with mock.patch.dict(sys.modules):
                del sys.modules["unittest"]
                self.assertEqual(sanmar_watch.state_path(), self.tmp / "real" / "sanmar-watch.json")

    def test_part_without_data(self):
        self.assertEqual(sanmar_watch.part_text({"mimeType": "text/plain", "body": {"size": 0}}, "text/plain"), "")

    def test_job_logs_its_ask(self):
        job = self.started_job()
        self.assertIn(f" ASK {job} ", (self.root / board.TASK_LOG).read_text())

    def test_a_late_failure_keeps_the_job(self):
        self.threads = {"a1": [mine("a10"), msg("a11")]}
        with mock.patch.object(board, "log_task", side_effect=OSError("late")):
            self.tick()
        self.assertEqual(len(self.started), 1)
        self.assertIn(f"watchdog: sanmar: job {self.started[0]}: late\n", self.err)

    def test_failed_new_job_is_logged_and_not_started(self):
        self.threads = {"a1": [mine("a10"), msg("a11")]}
        with mock.patch.object(board, "cmd_new", side_effect=OSError("disk")):
            self.tick()
        self.assertEqual((self.started, self.err), ([], "watchdog: sanmar: disk\n"))

    def test_start_failure_and_no_starter(self):
        self.threads = {"a1": [mine("a10"), msg("a11")]}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            sanmar_watch.tick(self.repo, self.root, now=NOW, fetch=self.fetch)
        self.assertEqual(err.getvalue(), "")
        self.threads["b1"] = [mine("b10"), msg("b11")]

        def boom(job_id):
            raise OSError("no window")

        with contextlib.redirect_stderr(err):
            self.assertTrue(sanmar_watch.tick(self.repo, self.root, now=NOW + 60, fetch=self.fetch, start_job=boom))
        job = self.jobs()[-1]["id"]
        self.assertEqual(err.getvalue(), f"watchdog: sanmar: start {job}: no window\n")

    def test_closed_older_message_stays_closed(self):
        self.threads = {"a1": [mine("a10"), msg("a11", at=NOW - 300), msg("a12", at=NOW - 200)]}
        self.tick()
        self.threads["a1"].pop()  # the newer one is deleted
        self.tick(now=NOW + 60)
        self.assertEqual(len(self.started), 1)

    def test_only_a_sent_gmail_draft_is_told(self):
        self.handle()
        job = self.started_job()
        for over in ({"sent": None}, {"sent": NOW + 5, "channel": "text"}):
            self.draft(job, **over)
            self.tick(now=NOW + 30)
            self.assertEqual(self.texts, [], over)

    def test_claim_a_crash_left_is_skipped(self):
        self.seed({"m1": {"thread": "a1", "subject": "s", "at": 1, "job": None, "made": NOW, "replaced": False}})
        self.threads = {"a1": []}
        self.tick(now=NOW + 1)
        self.assertEqual(self.started, [])

    def test_no_nothing_notice_once_told_answered_or_replaced(self):
        base = {"subject": "s", "at": int((NOW - 100) * 1000), "job": "", "made": NOW - 900}
        self.seed({"t": {**base, "thread": "t1", "told": True, "replaced": False},
                   "a": {**base, "thread": "t2", "answered": True, "replaced": False},
                   "r": {**base, "thread": "t3", "replaced": True}})
        self.threads = {"t1": [], "t2": [], "t3": []}
        self.tick()
        self.assertEqual(self.all_notices(), [])

    def test_replaced_drops_a_queued_nothing_notice_and_keeps_a_delivered_one(self):
        entry = {"thread": "a1", "subject": "s", "at": 1, "job": "", "made": NOW}
        self.seed({"m1": {**entry, "replaced": True}, "m2": {**entry, "answered": True, "replaced": False}},
                  [self.note("m1", "nothing"), self.note("m2", "nothing", delivered="text", delivered_at=NOW)])
        self.handle()
        self.tick()
        self.assertEqual((self.texts, self.kinds()), ([], [("m2", "nothing")]))

    def test_gmail_down_sends_no_nothing_notice(self):
        self.handle()
        self.seed(notices=[self.note("m1", "nothing")])
        self.threads = {}
        self.boom = OSError("x")
        self.tick()
        self.assertEqual(self.texts, [])
        (self.tmp / "state" / "alert-to.txt").unlink()
        self.tick()
        self.assertEqual(self.err, "watchdog: sanmar: OSError\n")

    def test_a_text_being_sent_is_left_until_stale(self):
        self.handle()
        self.seed(notices=[self.note(delivered="texting", texting_at=NOW - 10)])
        self.tick()
        self.assertEqual(self.texts, [])
        self.tick(now=NOW + 400)
        self.assertEqual([t for t, _ in self.texts], ["\U0001F916 m1"])

    def test_chat_cannot_carry_a_text_being_sent(self):
        self.handle()
        self.seed(notices=[self.note()])
        carried = []
        sanmar_watch.deliver(NOW, lambda text, to: carried.append(sanmar_watch.notice(now=NOW)) or True)
        self.assertEqual(carried, [""])

    def test_half_sent_text_goes_on_past_an_open_chat(self):
        self.handle()
        self.chat_call(NOW)
        self.seed(notices=[self.note(done=1, text="x " * 1000)])
        self.assertEqual(sanmar_watch.notice(now=NOW + 1), "")
        self.tick(now=NOW + 1)
        self.assertEqual(len(self.texts), 1)
        self.assertTrue(self.texts[0][0].startswith("\U0001F916 SanMar reply, part 2 of 2\n"))

    def test_chat_carries_only_what_waits(self):
        self.seed(notices=[self.note("m1", delivered="text"), self.note("m2")])
        self.assertEqual(sanmar_watch.notice(now=NOW), "SanMar notice for Trevor, say it first.\n\U0001F916 m2")

    def delete_thread(self):
        """a1 is gone from Gmail for good; a new SanMar reply waits in b1."""
        self.threads = {"b1": [mine("b10"), msg("b11")]}
        self.thread_errors = {"a1": 404}

    def test_deleted_thread_does_not_stop_the_watch(self):
        self.started_job()  # no handle, so a notice made by mistake stays in the state
        self.delete_thread()
        self.tick(now=NOW + 700)
        self.assertEqual(self.err, "watchdog: sanmar: thread a1 is gone from Gmail\n")
        self.assertEqual(len(self.started), 2)
        self.assertIn("Message: b11\n", self.feature(self.started[1]))
        self.assertEqual(self.kinds(), [])
        self.calls = []
        self.tick(now=NOW + 760)
        self.assertEqual([u for u, _, _ in self.calls if "/threads/a1" in u], [])
        self.assertEqual((self.err, self.kinds()), ("", []))

    def test_deleted_thread_drops_a_queued_nothing_notice(self):
        self.started_job()
        self.tick(now=NOW + 600)  # no handle yet, so the notice waits
        self.assertEqual(self.kinds(), [("a11", "nothing")])
        self.handle()
        self.delete_thread()
        self.tick(now=NOW + 660)
        self.assertEqual((self.texts, self.kinds()), ([], []))

    def test_a_thread_not_fetched_is_not_gone(self):
        self.handle()
        self.seed({"m1": {"thread": "old", "subject": "s", "at": 1, "job": "j", "made": NOW - 9000, "replaced": False,
                          "warned": True, "reminded": True}}, [self.note("m1", "reminder")])
        self.tick()  # the query no longer lists "old", and its reminder still waits
        self.assertEqual([t for t, _ in self.texts], ["\U0001F916 m1"])

    def test_other_thread_error_changes_nothing(self):
        self.handle()
        self.started_job()
        before = self.state()
        self.delete_thread()
        self.thread_errors = {"a1": 500}
        self.tick(now=NOW + 700)
        self.assertEqual(self.err, "watchdog: sanmar: HTTPError 500\n")
        self.assertEqual((len(self.started), self.state(), self.texts), (1, before, []))

    def test_closed_threads_are_not_fetched(self):
        entry = {"subject": "s", "at": 1, "job": "", "made": NOW, "replaced": False, "told": True}
        self.seed({"a": {**entry, "thread": "gone-answered", "answered": True},
                   "p": {**entry, "thread": "gone-replaced", "replaced": True},
                   "r": {**entry, "thread": "gone-reminded", "reminded": True},
                   "o": {**entry, "thread": "open"}})
        self.threads = {"open": [], "gone-answered": [], "gone-replaced": [], "gone-reminded": []}
        self.tick()
        fetched = [urlparse(u).path.rsplit("/", 1)[1] for u, _, _ in self.calls if "/threads/" in u]
        self.assertEqual(fetched, ["open"])

    def test_osascript_that_cannot_run(self):
        for error in (OSError("x"), subprocess.TimeoutExpired("osascript", 60)):
            with mock.patch.object(sanmar_watch.subprocess, "run", side_effect=error):
                self.assertFalse(sanmar_watch.imessage("x", "+15550001111"), error)

    def test_chat_open_reads_the_log_tail_and_skips_bad_lines(self):
        log = self.tmp / "state" / "mcp-actions.log"
        self.chat_call(NOW)
        with open(log, "a") as fh:
            fh.write('garbage\n{"x": 1}\n5\n')
        self.assertTrue(sanmar_watch.chat_open(NOW + 1))
        with open(log, "a") as fh:
            fh.write("y" * 70000 + "\n")
        self.assertFalse(sanmar_watch.chat_open(NOW + 1))

    def test_parts_cut_at_a_space_or_line(self):
        out = sanmar_watch.parts("longer " * 600)
        self.assertTrue(all(p.endswith(" ") for p in out), [p[-10:] for p in out])
        self.assertEqual(len(sanmar_watch.parts("z" * 3000)), 3)

    def test_draft_ids_and_files(self):
        self.assertIsNone(sanmar_watch.draft_record(5))
        (self.tmp / "outside.json").write_text("{}")
        self.assertIsNone(sanmar_watch.draft_record("../outside"))
        (self.drafts / "0123456789abcdef.json").write_text("{not json")
        self.assertIsNone(sanmar_watch.draft_record("0123456789abcdef"))
        os.environ.pop("MESSAGE_HELPER_DRAFTS")
        folder = self.tmp / "home" / ".claude" / "message-helper-drafts"
        folder.mkdir(parents=True)
        (folder / "0123456789abcdef.json").write_text('{"text": "from home"}')
        with mock.patch.object(Path, "home", return_value=self.tmp / "home"):
            self.assertIsNone(sanmar_watch.draft_record("0123456789abcdef"))
            with mock.patch.dict(sys.modules):
                del sys.modules["unittest"]
                self.assertEqual(sanmar_watch.draft_record("0123456789abcdef"), {"text": "from home"})

    def test_sendable_with_no_registered_project(self):
        self.seed({"m1": {"thread": "a1", "at": 1, "job": "7", "replaced": False}})
        self.assertEqual(self.sendable("7"), (1, "no SanMar reply is waiting on job 7\n"))

    def test_check_says_why(self):
        self.assertIn("no onewitharts project", self.said(NOW)[1])
        self.register()
        self.boom = OSError("x")
        self.assertEqual(self.said(NOW), (75, "Gmail could not be checked (OSError)\n"))
        self.boom = None
        self.threads = {"a1": [mine("a10", at=NOW - 2000), msg("a11", at=NOW - 1900)],
                        "b1": [mine("b10"), msg("b11")]}
        code, out = self.said(NOW)
        self.assertEqual(code, 1)
        self.assertEqual(out, "a11: unanswered and he has not been told\n"
                              "b11: unanswered and he has not been told yet\n")
        (self.repo / ".env.local").write_text("")
        self.assertEqual(self.said(NOW), (1, "the Gmail keys are missing from .env.local\n"))

    def said(self, now):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return sanmar_watch.main(["check"], fetch=self.fetch, now=now), out.getvalue()

    def test_command_line(self):
        job = self.started_job()
        self.draft(job)
        self.assertEqual(self.sendable(job), (0, "sendable\n"))
        for argv in (["sendable"], ["other", job], ["draft", job], ["draft", job, "--body", "x"], []):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(sanmar_watch.main(argv, fetch=self.fetch), 2, argv)
            self.assertIn("usage: sanmar_watch.py", err.getvalue())
        run = subprocess.run([sys.executable, str(SKILL_DIR / "sanmar_watch.py")], capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 2)

    def test_a_test_reads_no_real_gmail_and_sends_no_text(self):
        ran = []
        with mock.patch.object(sanmar_watch, "reply_fetch", self.fetch), \
                mock.patch.object(sanmar_watch.subprocess, "run", lambda *a, **k: ran.append(a) or mock.Mock(returncode=0)):
            self.assertFalse(sanmar_watch.tick(self.repo, self.root, now=NOW))
            self.assertEqual(self.calls, [])
            self.handle()
            self.seed(notices=[self.note()])
            sanmar_watch.tick(self.repo, self.root, now=NOW, fetch=self.fetch)
            self.assertEqual(ran, [])

    def test_outside_tests_it_uses_real_gmail_and_osascript(self):
        self.register()
        self.handle()
        self.seed(notices=[self.note()])
        ran = []
        with mock.patch.object(sanmar_watch, "reply_fetch", self.fetch), \
                mock.patch.object(sanmar_watch.subprocess, "run", lambda argv, **k: ran.append(argv) or mock.Mock(returncode=0)), \
                mock.patch.dict(sys.modules):
            del sys.modules["unittest"]
            self.assertTrue(sanmar_watch.tick(self.repo, self.root, now=NOW))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sanmar_watch.main(["check"], now=NOW), 0)
        self.assertEqual([a[-2:] for a in ran], [["\U0001F916 m1", "+15550001111"]])
        self.assertEqual(len([1 for u, d, _ in self.calls if d]), 2)


if __name__ == "__main__":
    unittest.main()
