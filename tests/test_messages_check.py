"""Job 3566: messages_check.py times one scrum_messages call. The HTTP call is always faked."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import messages_check  # noqa: E402

SECRET = "s3cret-" + "x" * 32
PRIVATE = (SECRET, "example.test", "Jane Doe", "see you at noon")


def reply(age=40, error=None, digest=None):
    """A tools/call reply as the connector sends it; age is how old its as_of is."""
    at = datetime.fromtimestamp(time.time() - age, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    people = [{"name": "Jane Doe", "messages": [{"text": "see you at noon"}]}, {"name": None, "messages": []}]
    text = error or json.dumps({"as_of": at, "people": people} if digest is None else digest)
    return json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
        "content": [{"type": "text", "text": text}], "isError": bool(error)}}).encode()


class MessagesCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.secret = Path(tmp.name) / "mcp-secret"
        self.secret.write_text(SECRET + "\n")
        (Path(tmp.name) / "mcp-public-url").write_text("https://example.test\n")
        env = mock.patch.dict(os.environ, {"SCRUM_MCP_SECRET_FILE": str(self.secret)})
        env.start()
        self.addCleanup(env.stop)
        url = mock.patch.object(messages_check.mcp_bridge, "public_url_path", lambda: Path(tmp.name) / "mcp-public-url")
        url.start()
        self.addCleanup(url.stop)

    def check(self, body=None, took=1.0, raises=None):
        """(exit code, everything printed, requests sent) for one run whose answer takes `took` seconds."""
        sent, clock = [], [100.0]

        def urlopen(req, timeout):
            sent.append(req)
            clock[0] += took
            if raises:
                raise raises
            return contextlib.closing(io.BytesIO(body))

        out = io.StringIO()
        with mock.patch.object(messages_check.urllib.request, "urlopen", urlopen), \
                mock.patch.object(messages_check.time, "monotonic", lambda: clock[0]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = messages_check.main()
        for private in PRIVATE:
            self.assertNotIn(private, out.getvalue())
        return code, out.getvalue(), sent

    def test_messages_check_passes_and_fails(self):
        code, out, sent = self.check(reply())
        self.assertEqual((code, len(sent)), (0, 1), out)
        self.assertEqual(sent[0].full_url, f"https://example.test/mcp/{SECRET}")
        call = json.loads(sent[0].data)
        self.assertEqual((call["method"], call["params"]),
                         ("tools/call", {"name": "read", "arguments": {"action": "scrum_messages", "params": {"days": 5}}}))
        self.assertIn("1.0 s", out)
        self.assertIn("2 people", out)
        self.assertRegex(out, r"4\d s old")

        building = "the message list is still being built: try again in a minute"
        self.assertEqual(self.check(reply(error=building))[0], 75)
        http = urllib.error.HTTPError(f"https://example.test/mcp/{SECRET}", 502, "Jane Doe", {}, None)
        for name, run, says in (
                ("slow", {"body": reply(), "took": 5.0}, "5 s"),
                ("slow building", {"body": reply(error=building), "took": 9.0}, "still being built"),
                ("old", {"body": reply(age=301)}, "300 s"),
                ("error", {"body": reply(error="Jane Doe: see you at noon")}, "error"),
                ("no as_of", {"body": reply(digest={"people": []})}, "not readable"),
                ("no people", {"body": reply(digest={"as_of": "2026-01-01T00:00:00Z"})}, "not readable"),
                ("bad as_of", {"body": reply(digest={"as_of": "Jane Doe", "people": []})}, "not readable"),
                ("not JSON", {"body": b"Jane Doe"}, "not readable"),
                ("rpc error", {"body": b'{"jsonrpc":"2.0","id":1,"error":{"message":"Jane Doe"}}'}, "not readable"),
                ("http", {"raises": http}, "HTTP 502"),
                ("down", {"raises": urllib.error.URLError("example.test")}, "URLError"),
                ("timeout", {"raises": TimeoutError("example.test"), "took": 30.0}, "TimeoutError")):
            with self.subTest(name):
                code, out, sent = self.check(**run)
                self.assertEqual((code, len(sent)), (75 if name == "slow building" else 1, 1), out)
                self.assertIn(says, out)

    def test_messages_check_makes_no_secret(self):
        self.secret.unlink()
        code, out, sent = self.check(reply())
        self.assertEqual((code, sent, self.secret.exists()), (1, [], False), out)
        r = subprocess.run([sys.executable, str(SKILL / "messages_check.py")], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (1, "no connector secret on this Mac\n"), r.stderr)  # as a command


if __name__ == "__main__":
    unittest.main()
