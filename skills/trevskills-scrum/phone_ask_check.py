#!/usr/bin/env python3
"""Try the phone chat rules on a fresh chat, by hand only (job 3665): each ask goes to its own `claude -p` with only a
temp connector, and the reply is printed with the connector calls it made.

This stands in for a cloud chat and is not one. It runs Claude Code, not the Claude app: the model, the system prompt
and voice differ. Claude Code cuts a connector's instructions at 2 KB, so the temp connector sends none and the first
OPENING_SEEN characters of its opening text are appended to the system prompt instead, about where claude.ai was
measured to cut it. There is no press cheat sheet, and the left off note starts empty. A good run here is a reason to try the app, not proof of it.

    python3 phone_ask_check.py                     # the five ASKS
    python3 phone_ask_check.py "ask one" --model sonnet

Each ask gets its own temp home, state folder and made up scrum board, and its own connector from mcp_bridge.py on a
free local port. The connector offers the read actions and scrum_add, so any other action the rules name (handoff,
message_draft) is refused and a reply may call that broken. A read that would leave the temp folders answers
"Not available in this test run." The board is a stand in for serve.py that only records what is added, so nothing is
ever started or sent. Each ask costs Claude usage."""
import argparse
import contextlib
import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPENING_SEEN = 4078  # claude.ai cut the opening text at this character (mcp_bridge.OPENING_KEEP's note)
ASK_SECONDS = 600
UNAVAILABLE = "Not available in this test run."
# The read actions that see only the temp folders and the temp board. Any other read action, a new one too, answers
# UNAVAILABLE.
LOCAL_READS = {"actions", "scrum_status", "scrum_projects", "scrum_waiting", "scrum_drafts", "scrum_board", "scrum_job",
               "scrum_backlog", "scrum_map", "scrum_find", "call_status", "notes_search", "notes_read", "notes_list",
               "owa_orders"}

# Made up customers and orders. Job 3652's feature.md names what to test and lists no words, so these are written for it:
# a quote change stays on the same quote, answers are short, it says back before filing.
ASKS = (
    "Bo Marlin from Harbor Rowing Club wants the hoodies on his quote in navy instead of black.",
    "How many shirts is the Juniper Bakery order, and when is it due?",
    "The Print Ready cards should show the ink colors. Put that on the list.",
    "Just rules in general. I just need the rules in general to work.",
    "Dana Quill called. She wants 20 more tees on her quote and needs them Friday.",
)

PROJECTS = ("onewitharts", "billmeez", "messageManager")


def _order(oid, state, state_name, first, last, company, qty, style, color, due):
    return {"id": oid, "stateId": state, "stateName": state_name, "firstName": first, "lastName": last,
            "company": company, "nickname": "", "due": due, "totalQty": qty,
            "items": [{"qty": qty, "style": style, "color": color}],
            "prints": [{"location": "front", "colorCount": 2, "inkType": "water based"}]}


ORDERS = [
    _order(9101, 2, "Awaiting Payment", "Bo", "Marlin", "Harbor Rowing Club", 48, "hoodie", "black", "Mar 12, 2027"),
    _order(9102, 3, "Print Ready", "Ines", "Paloma", "Juniper Bakery", 60, "tee", "natural", "Mar 4, 2027"),
    _order(9103, 1, "Needs Review", "Dana", "Quill", "", 35, "tee", "white", "Mar 20, 2027"),
]


def _board():
    return {"jobs": {name: [] for name in PROJECTS} | {"billmeez": [
        {"id": "41-invoice-pdf", "title": "Make the invoice PDF fit one page", "stage": "build"}]},
        "backlog": {name: [] for name in PROJECTS} | {"onewitharts": [
            {"id": "ab12", "text": "Fix the due date on the pick up email", "points": 2, "done": False}]}}


class _Dashboard(BaseHTTPRequestHandler):
    """serve.py's stand in: the few routes the connector reads, and a backlog that only records."""

    def log_message(self, fmt, *args):
        pass

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        board, parts = self.server.board, self.path.split("?")[0].strip("/").split("/")
        if parts == ["api", "projects"]:
            return self.reply([{"name": name} for name in PROJECTS])
        if parts == ["api", "machine"]:
            return self.reply({})
        if len(parts) == 3 and parts[0] == "p" and parts[2] == "board.json" and parts[1] in PROJECTS:
            return self.reply({"jobs": board["jobs"][parts[1]]})
        if len(parts) == 4 and parts[:2] == ["api", "p"] and parts[3] == "backlog" and parts[2] in PROJECTS:
            return self.reply(board["backlog"][parts[2]])
        return self.reply({"error": "not in the test board"}, 404)

    def do_POST(self):
        parts = self.path.strip("/").split("/")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not (len(parts) == 4 and parts[:2] == ["api", "p"] and parts[3] == "backlog" and parts[2] in PROJECTS):
            return self.reply({"error": "not in the test board"}, 404)
        items = self.server.board["backlog"][parts[2]]
        if body.get("op") == "add":
            item = {"id": f"t{secrets.token_hex(2)}", "text": body.get("text"), "points": 1, "done": False}
            items.insert(0 if body.get("urgency") == "next" else len(items), item)
            if body.get("urgency") == "now":
                return self.reply({"feature": item["text"], "id": item["id"]})
            return self.reply(items)
        if body.get("op") == "edit":
            for item in items:
                if item["id"] == body.get("id"):
                    item["text"] = body.get("text")
            return self.reply(items)
        return self.reply({"error": "the test board only adds and edits"}, 400)


def _write_state(root):
    """The temp home, state folder, project repos, map and order cache, and the connector's whole environment."""
    home, state, owa = root / "home", root / "state", root / "owa"
    for folder in (home / ".claude", state, owa / "node_modules", root / "tmp"):
        folder.mkdir(parents=True)
    repos = [root / "repos" / name for name in PROJECTS]
    for repo in repos:
        (repo / "scrum" / "jobs").mkdir(parents=True)
    (state / "projects.json").write_text(json.dumps([str(r) for r in repos]))
    (home / ".claude" / "scrum-map.md").write_text(
        "# Scrum map (test)\n\n- onewitharts: the shop's orders and quotes app.\n- billmeez: the new app; new features "
        "go here.\n- messageManager: drafts and sends messages.\n")
    (state / "orders-digest.json").write_text(json.dumps({"at": time.time(), "ok": True, "orders": ORDERS}))
    secret = secrets.token_urlsafe(32)
    (state / "mcp-secret").write_text(secret + "\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(root / "tmp"), "LANG": "en_US.UTF-8",
           "SCRUM_REGISTRY": str(state / "projects.json"), "SCRUM_MCP_SECRET_FILE": str(state / "mcp-secret"),
           "SCRUM_OWA_DIR": str(owa), "SCRUM_ORDERS_DIGEST_CACHE": str(state / "orders-digest.json"),
           "SCRUM_CHEAT_SHEET": "", "SCRUM_PHONE_ASK_OPENING": str(state / "opening.txt"),
           "SCRUM_OPEN_ORDER_LOOKUP": shlex.join([sys.executable, str(Path(__file__).resolve()), "--lookup"])}
    return env, secret


@contextlib.contextmanager
def connector(root):
    """(the temp connector's URL, its opening text), with its temp board behind it; both are stopped on the way out."""
    env, secret = _write_state(root)
    board = ThreadingHTTPServer(("127.0.0.1", 0), _Dashboard)
    board.board = _board()
    threading.Thread(target=board.serve_forever, daemon=True).start()
    env["SCRUM_DASHBOARD_URL"] = f"http://127.0.0.1:{board.server_address[1]}"
    log = root / "connector.log"
    try:
        with log.open("w") as errors:
            child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--connector"], env=env, cwd=root,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True)
        try:
            port = child.stdout.readline().strip()
            if not port:
                raise RuntimeError(f"the temp connector did not start: {log.read_text()[-2000:]}")
            yield f"http://127.0.0.1:{port}/mcp/{secret}", Path(env["SCRUM_PHONE_ASK_OPENING"]).read_text()
        finally:
            child.terminate()
            child.wait()
            child.stdin.close()
            child.stdout.close()
    finally:
        board.shutdown()
        board.server_close()


def _unavailable(module):
    def refuse(_a):
        raise module.ToolError(UNAVAILABLE)
    return refuse


def serve_connector():
    """The child process: mcp_bridge with only the read actions and scrum_add, and none of main()'s background threads.
    It writes its opening text to a file for the parent, prints its port and stops when its parent's end of stdin
    closes."""
    sys.path.insert(0, str(HERE))
    import mcp_bridge
    for name, tool in list(mcp_bridge.TOOLS.items()):
        if name == "scrum_add":
            continue
        if tool[4] is not mcp_bridge.RO:
            del mcp_bridge.TOOLS[name]
        elif name not in LOCAL_READS:
            mcp_bridge.TOOLS[name] = (_unavailable(mcp_bridge), *tool[1:])
    mcp_bridge.FIXED_TOOLS = tuple(t for t in mcp_bridge.FIXED_TOOLS if mcp_bridge._actions_of(t["name"]))
    import notes  # beside this file
    notes.memory_dir().mkdir(parents=True)  # where the left off note is made
    Path(os.environ["SCRUM_PHONE_ASK_OPENING"]).write_text(mcp_bridge.opening_text())
    mcp_bridge.opening_text = lambda: ""  # appended to the system prompt instead, uncut by Claude Code
    server = mcp_bridge.make_server(0, mcp_bridge.load_secret())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(server.server_address[1], flush=True)
    sys.stdin.read()


def claude_env():
    """This shell's environment for claude (its sign in stays), without the scrum's or an outer session's variables,
    memory files or deferred tools."""
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN"}
    env = {k: v for k, v in os.environ.items() if k in keep or not k.startswith(("SCRUM_", "CLAUDE"))}
    return env | {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
                  "ENABLE_TOOL_SEARCH": "false"}


def run_claude(cmd, cwd, env, timeout):
    done = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    return done.returncode, done.stdout, done.stderr


def read_stream(code, out, err):
    """(the reply, [(tool, its input, True when refused)]) from `claude -p --output-format stream-json`. Raises
    RuntimeError for a run with no good reply, or one that never reached the connector."""
    calls, refused, result, connected = [], set(), None, False
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            connected = any(s.get("status") == "connected" for s in event.get("mcp_servers") or [])
        elif event.get("type") == "result":
            result = event
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use":
                calls.append((block.get("id"), block.get("name"), block.get("input")))
            elif block.get("type") == "tool_result" and block.get("is_error"):
                refused.add(block.get("tool_use_id"))
    if code or not result or result.get("is_error"):
        said = (result or {}).get("result") or err.strip()[-500:] or "no reply"
        raise RuntimeError(f"claude exit {code}: {said}")
    if not connected:
        raise RuntimeError("the chat never connected to the temp connector, so it had no rules")
    return result.get("result") or "", [(name, given, i in refused) for i, name, given in calls]


def _call_line(name, given, refused):
    given = given if isinstance(given, dict) else {}
    params = given.get("params")
    return " ".join([name.removeprefix("mcp__scrum__"), str(given.get("action") or ""),
                     json.dumps(params) if params else ""]).rstrip() + (" (refused)" if refused else "")


def ask_once(ask, claude, run, model=None):
    with tempfile.TemporaryDirectory(prefix="phone-ask-") as tmp:
        root = Path(tmp).resolve()
        empty = root / "empty"
        empty.mkdir()
        with connector(root) as (url, opening):
            config = root / "mcp.json"
            config.write_text(json.dumps({"mcpServers": {"scrum": {"type": "http", "url": url}}}))
            cmd = [claude, "-p", ask, "--output-format", "stream-json", "--verbose",
                   "--mcp-config", str(config), "--strict-mcp-config", "--setting-sources", "", "--tools", "",
                   "--disable-slash-commands", "--no-session-persistence", "--permission-mode", "dontAsk",
                   "--allowedTools", "mcp__scrum__read,mcp__scrum__act",
                   "--append-system-prompt", opening[:OPENING_SEEN], *(["--model", model] if model else [])]
            return read_stream(*run(cmd, str(empty), claude_env(), ASK_SECONDS))


def run_all(asks, run=run_claude, claude=None, model=None):
    """Print each ask's reply and connector calls. 1 when any ask failed, and the rest still run."""
    claude = claude or os.environ.get("SCRUM_CLAUDE") or shutil.which("claude") or "claude"
    failed = 0
    for number, ask in enumerate(asks, 1):
        print(f"\n=== Ask {number} of {len(asks)}: {ask}", flush=True)
        try:
            reply, calls = ask_once(ask, claude, run, model)
        except Exception as e:  # noqa: BLE001 - one failed ask never stops the rest
            failed += 1
            print(f"FAILED: {type(e).__name__}: {str(e)[-800:]}", flush=True)
            continue
        print("Calls:" + ("" if calls else " none"))
        for call in calls:
            print(f"  {_call_line(*call)}")
        print(f"Reply:\n{reply}", flush=True)
    print(f"\n{len(asks) - failed} of {len(asks)} asks answered.")
    return 1 if failed else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--connector"]:
        return serve_connector()
    if argv[:1] == ["--lookup"]:  # the temp connector's order lookup: the made up orders, whatever it asks for
        return print(json.dumps({"orders": ORDERS}))
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("asks", nargs="*", help="what to ask, in quotes; default: the five made up asks")
    ap.add_argument("--model", help="the model claude runs; default: its own")
    a = ap.parse_args(argv)
    return run_all(a.asks or ASKS, model=a.model)


if __name__ == "__main__":
    sys.exit(main())
