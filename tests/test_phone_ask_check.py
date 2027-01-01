"""phone_ask_check.py (job 3665) with the claude run faked: the temp connector it starts is real, on a local port."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"))
import phone_ask_check  # noqa: E402


def _url(cmd):
    config = json.loads(Path(cmd[cmd.index("--mcp-config") + 1]).read_text())
    return config["mcpServers"]["scrum"]["url"]


def _rpc(url, method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.loads(reply.read())["result"]


def _act(url, tool, action, **params):
    result = _rpc(url, "tools/call", {"name": tool, "arguments": {"action": action, "params": params}})
    return result["isError"], result["content"][0]["text"]


def _stream(reply, calls=()):
    events = [{"type": "system", "subtype": "init", "mcp_servers": [{"name": "scrum", "status": "connected"}]}]
    for n, (name, given) in enumerate(calls):
        events.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{n}", "name": name, "input": given}]}})
    events.append({"type": "result", "subtype": "success", "is_error": False, "result": reply})
    return 0, "".join(json.dumps(e) + "\n" for e in events), ""


class PhoneAskCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.real = Path(tmp.name)  # stands in for the real home and state folder of whoever runs the script
        patch = mock.patch.dict(os.environ, {"HOME": tmp.name, "SCRUM_REGISTRY": str(self.real / "projects.json"),
                                             "SCRUM_DASHBOARD_URL": "http://127.0.0.1:1",
                                             "SCRUM_MCP_ACTIONS_LOG": str(self.real / "mcp-actions.log")})
        patch.start()
        self.addCleanup(patch.stop)

    def run_asks(self, asks, fake):
        out = io.StringIO()
        with redirect_stdout(out):
            code = phone_ask_check.run_all(asks, run=fake, claude="claude")
        return code, out.getvalue()

    def test_the_real_state_folder_is_never_used(self):
        seen = {}

        def fake(cmd, cwd, env, timeout):
            url = _url(cmd)
            seen["added"] = _act(url, "act", "scrum_add", project="billmeez", text="Show the zebra totals on the invoice")
            seen["backlog"] = _act(url, "read", "scrum_backlog", project="billmeez")[1]
            seen["cwd"] = os.listdir(cwd)
            seen["env"] = [k for k in env if k.startswith("SCRUM_")]
            seen["memory_files_off"] = env.get("CLAUDE_CODE_DISABLE_CLAUDE_MDS")
            return _stream("Filed.")

        code, _ = self.run_asks(["file it"], fake)
        self.assertEqual(code, 0)
        self.assertFalse(seen["added"][0], seen["added"][1])
        self.assertIn("zebra totals", seen["backlog"])
        self.assertEqual(os.listdir(self.real), [])
        self.assertEqual(seen["cwd"], [])
        self.assertEqual(seen["env"], [])
        self.assertEqual(seen["memory_files_off"], "1")

    def test_a_send_tool_is_not_offered(self):
        seen = {}

        def fake(cmd, cwd, env, timeout):
            url = _url(cmd)
            seen["tools"] = [t["name"] for t in _rpc(url, "tools/list")["tools"]]
            actions = json.loads(_act(url, "read", "actions")[1])
            seen["not_read"] = [a["action"] for a in actions if a["tool"] != "read"]
            seen["send"] = _act(url, "act", "message_send", draft_id="d1")
            seen["text"] = _act(url, "act", "send_me_text", text="hi")
            seen["messages"] = _act(url, "read", "scrum_messages")
            seen["cmd"] = cmd
            return _stream("No.")

        self.run_asks(["send it"], fake)
        self.assertEqual(seen["tools"], ["read", "act"])
        self.assertEqual(seen["not_read"], ["scrum_add"])
        self.assertEqual(seen["send"], (True, "action must be one of scrum_add"))
        self.assertEqual(seen["text"], (True, "action must be one of scrum_add"))
        self.assertEqual(seen["messages"], (True, "Not available in this test run."))
        cmd = seen["cmd"]
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", cmd)

    def test_nothing_of_an_outer_session_reaches_the_chat(self):
        seen = {}

        def fake(cmd, cwd, env, timeout):
            seen.update(cmd=cmd, env=env)
            return _stream("Hi.")

        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "outer",
                                          "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "0", "ENABLE_TOOL_SEARCH": "true",
                                          "CLAUDE_CONFIG_DIR": "/made/up", "CLAUDE_CODE_OAUTH_TOKEN": "made-up"}):
            self.run_asks(["hi"], fake)
        self.assertEqual({k: v for k, v in seen["env"].items() if k.startswith("CLAUDE")}, {
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CLAUDE_CONFIG_DIR": "/made/up", "CLAUDE_CODE_OAUTH_TOKEN": "made-up"})
        self.assertEqual(seen["env"]["ENABLE_TOOL_SEARCH"], "false")
        cmd = seen["cmd"]
        self.assertIn("--disable-slash-commands", cmd)
        self.assertIn("--no-session-persistence", cmd)
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "mcp__scrum__read,mcp__scrum__act")

    def test_the_made_up_quote_is_found_and_the_rules_reach_the_chat(self):
        seen = {}

        def fake(cmd, cwd, env, timeout):
            seen["added"] = _act(_url(cmd), "act", "scrum_add", project="onewitharts",
                                 text="Change Bo Marlin's quote so the hoodies are navy")[1]
            seen["rules"] = cmd[cmd.index("--append-system-prompt") + 1]
            seen["sent"] = _rpc(_url(cmd), "initialize")["instructions"]
            return _stream("Which quote?")

        self.run_asks(["change it"], fake)
        self.assertIn("already has quote #9101", seen["added"])
        self.assertIn("You are Trevor's line to Scrum", seen["rules"])
        self.assertNotIn("left off note could not be read", seen["rules"])
        self.assertEqual(seen["sent"], "")
        self.assertLessEqual(len(seen["rules"]), 4078)

    def test_one_failed_ask_does_not_stop_the_rest(self):
        def fake(cmd, cwd, env, timeout):
            ask = cmd[cmd.index("-p") + 1]
            if ask == "second":
                raise phone_ask_check.subprocess.TimeoutExpired(cmd, timeout)
            if ask == "third":
                return 1, "", "claude broke"
            return _stream(f"reply to {ask}", [("mcp__scrum__read", {"action": "scrum_waiting"})])

        code, out = self.run_asks(["first", "second", "third", "fourth"], fake)
        self.assertEqual(code, 1)
        self.assertIn("reply to first", out)
        self.assertIn("reply to fourth", out)
        self.assertIn("FAILED: TimeoutExpired", out)
        self.assertIn("claude broke", out)
        self.assertIn('read scrum_waiting', out)

    def test_a_run_that_ended_badly_is_never_an_answer(self):
        def fake(cmd, cwd, env, timeout):
            ask = cmd[cmd.index("-p") + 1]
            code, stdout, err = _stream(f"reply to {ask}")
            if ask == "exit one":
                return 1, stdout, err
            if ask == "error result":
                return 0, stdout.replace('"is_error": false', '"is_error": true'), err
            return 0, stdout.splitlines()[0], err  # connected, then no result

        for ask, said in (("exit one", "FAILED: RuntimeError: claude exit 1: reply to exit one"),
                          ("error result", "FAILED: RuntimeError: claude exit 0: reply to error result"),
                          ("no result", "FAILED: RuntimeError: claude exit 0: no reply")):
            with self.subTest(ask):
                code, out = self.run_asks([ask], fake)
                self.assertEqual(code, 1)
                self.assertIn(said, out)

    def test_a_chat_that_never_reached_the_connector_is_a_failure(self):
        def fake(cmd, cwd, env, timeout):
            code, stdout, err = _stream("I have no connector.")
            return code, stdout.replace('"connected"', '"failed"'), err

        code, out = self.run_asks(["anything"], fake)
        self.assertEqual(code, 1)
        self.assertIn("FAILED", out)

    def test_five_asks_ship_by_default(self):
        self.assertEqual(len(phone_ask_check.ASKS), 5)


if __name__ == "__main__":
    unittest.main()
