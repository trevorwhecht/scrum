"""phone_ask_check.py (job 3665) with the claude run faked: the temp connector it starts is real, on a local port."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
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
        # ServeTest's setup leaves SCRUM_CLAUDE set, and a run_parallel.py shard runs both in one process
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("SCRUM_", "CLAUDE"))}
        patch = mock.patch.dict(os.environ, kept | {"HOME": tmp.name, "SCRUM_REGISTRY": str(self.real / "projects.json"),
                                             "SCRUM_DASHBOARD_URL": "http://127.0.0.1:1",
                                             "SCRUM_MCP_ACTIONS_LOG": str(self.real / "mcp-actions.log")}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def run_asks(self, asks, fake):
        out = io.StringIO()
        with redirect_stdout(out):
            code = phone_ask_check.run_all(asks, run=fake)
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
        self.assertEqual(seen["env"]["HOME"], str(self.real))  # claude's sign in is found through it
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

    def test_the_chat_reads_the_made_up_board_map_and_orders(self):
        seen = {}

        def fake(cmd, cwd, env, timeout):
            url = _url(cmd)
            for action, params in (("scrum_map", {}), ("owa_orders", {}), ("scrum_projects", {}),
                                   ("notes_search", {"query": "zebra"}), ("scrum_board", {"project": "billmeez"})):
                seen[action] = _act(url, "read", action, **params)
            for text, urgency in (("Show zebra totals", "later"), ("Goes at the front", "next"),
                                  ("Goes at the front of everything", "next")):
                _act(url, "act", "scrum_add", project="onewitharts", text=text, urgency=urgency)
            seen["backlog"] = json.loads(_act(url, "read", "scrum_backlog", project="onewitharts")[1])
            return _stream("Done.")

        self.run_asks(["look"], fake)
        self.assertEqual([a for a, got in seen.items() if a != "backlog" and got[0]], [])
        self.assertIn("# Scrum map (test)", seen["scrum_map"][1])
        self.assertIn("#9102 Juniper Bakery, Ines Paloma: Print Ready, due Mar 4, 2027, 60 pieces", seen["owa_orders"][1])
        self.assertEqual(json.loads(seen["scrum_projects"][1]), ["onewitharts", "billmeez", "messageManager"])
        self.assertIn("41-invoice-pdf", seen["scrum_board"][1])
        texts = [i["text"] for i in seen["backlog"]]
        self.assertEqual([t.split(" [")[0].split(" Also:")[0] for t in texts],
                         ["Goes at the front", "Fix the due date on the pick up email", "Show zebra totals"])
        self.assertIn("Also: Goes at the front of everything", texts[0])  # a near repeat edits the first item

    def test_the_test_board_refuses_every_other_route(self):
        servers = []
        real = phone_ask_check.ThreadingHTTPServer

        def keep(*args):
            servers.append(real(*args))
            return servers[-1]

        def fake(cmd, cwd, env, timeout):
            base = f"http://127.0.0.1:{servers[0].server_address[1]}"
            for path, data in (("/api/p/billmeez/start", b"{}"), ("/api/p/other/backlog", b'{"op": "add"}'),
                               ("/api/p/other/backlog", None), ("/p/other/board.json", None)):
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    urllib.request.urlopen(urllib.request.Request(base + path, data=data), timeout=60)
                self.assertEqual(refused.exception.code, 404)
                refused.exception.close()
            return _stream("Done.")

        before = set(threading.enumerate())  # another test file's server may still run in this process
        with mock.patch.object(phone_ask_check, "ThreadingHTTPServer", keep):
            code, out = self.run_asks(["look"], fake)
        self.assertEqual(code, 0, out)
        self.assertEqual(servers[0].fileno(), -1)  # closed again after the ask
        self.assertEqual([t.name for t in set(threading.enumerate()) - before if "serve_forever" in t.name], [])

    def test_the_temp_connector_stops_after_its_ask(self):
        urls = []

        def fake(cmd, cwd, env, timeout):
            urls.append(_url(cmd))
            raise RuntimeError("claude broke")

        self.run_asks(["look"], fake)
        with self.assertRaises(urllib.error.URLError):
            _rpc(urls[0], "tools/list")

    def test_the_printout_marks_refused_calls_and_skips_noise(self):
        tool = {"type": "tool_use", "id": "t1", "name": "mcp__scrum__act", "input": {"action": "handoff", "params": {"a": 1}}}
        events = [{"type": "system", "subtype": "init", "mcp_servers": [{"name": "scrum", "status": "connected"}]},
                  {"type": "system", "subtype": "status"},
                  {"type": "user", "message": {"content": "plain words"}},
                  {"type": "assistant", "message": {"content": [{"type": "text", "text": "hm"}, tool, tool | {"id": "t2"}]}},
                  {"type": "user", "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "t1", "is_error": True},
                      {"type": "tool_result", "tool_use_id": "t2", "is_error": False}]}},
                  {"type": "result", "is_error": False, "result": "No handoff."}]
        stream = "not json\n" + "".join(json.dumps(e) + "\n" for e in events)
        code, out = self.run_asks(["hand off"], lambda *a: (0, stream, ""))
        self.assertEqual(code, 0)
        self.assertEqual(out, '\n=== Ask 1 of 1: hand off\nCalls:\n  act handoff {"a": 1} (refused)\n'
                              '  act handoff {"a": 1}\nReply:\nNo handoff.\n\n1 of 1 asks answered.\n')

    def test_the_asks_cover_a_quote_change_a_short_answer_and_filing_with_made_up_customers(self):
        change, question, note = phone_ask_check.ASKS[:3]
        bo, _, dana = (f"{o['firstName']} {o['lastName']}" for o in phone_ask_check.ORDERS)
        self.assertTrue(change.startswith(bo))
        self.assertIn("straight into the quote", change)
        self.assertTrue(question.startswith("Are we able to") and question.endswith("?"))
        self.assertIn("make a note", note)
        self.assertIn(dana, note)

    def test_the_command_line_runs_the_five_asks_or_the_ones_given(self):
        ran = []

        def claude(cmd, **kwargs):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, *_stream("Hi."))

        with mock.patch.object(phone_ask_check.subprocess, "run", claude), redirect_stdout(io.StringIO()), \
                mock.patch.object(phone_ask_check.shutil, "which", side_effect=["/found/claude", None]):
            self.assertEqual(phone_ask_check.main([]), 0)
            self.assertEqual(phone_ask_check.main(["only this", "--model", "sonnet"]), 0)
            with mock.patch.dict(os.environ, {"SCRUM_CLAUDE": "/set/claude"}):
                self.assertEqual(phone_ask_check.main(["a third"]), 0)
        self.assertEqual([ran[0][0], ran[5][0], ran[6][0]], ["/found/claude", "claude", "/set/claude"])
        asks = [cmd[cmd.index("-p") + 1] for cmd in ran]
        self.assertEqual(asks[:5], list(phone_ask_check.ASKS))
        self.assertEqual(asks[5:], ["only this", "a third"])
        self.assertNotIn("--model", ran[0])
        self.assertEqual(ran[5][-2:], ["--model", "sonnet"])


if __name__ == "__main__":
    unittest.main()
