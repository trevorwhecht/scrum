#!/usr/bin/env python3
"""Job 3566: one timed `scrum_messages` call (days 5) through the phone connector's public address.

Exits 0 when the answer arrives in under ANSWER_S, is not an error and was read under AGE_S ago, 75 while the message
list is still being built, and 1 otherwise. Prints the seconds taken, the age of as_of, the people count and the reason
for a failure, never the URL, the secret, a name or message text."""
import json, sys, time, urllib.error, urllib.request  # noqa: E401
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_bridge  # noqa: E402

ANSWER_S = 5
AGE_S = 300
WAIT_S = 30  # the socket's own limit, past ANSWER_S so a slow answer is still timed


def check():
    """(exit code, what to print)."""
    if not mcp_bridge.secret_path().exists():  # connector_url would make one
        return 1, "no connector secret on this Mac"
    url = mcp_bridge.connector_url()
    if "<" in url:
        return 1, "the connector has no public address"
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "read", "arguments": {"action": "scrum_messages", "params": {"days": 5}}}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "messages-check"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=WAIT_S) as r:
            raw = r.read()
    except Exception as e:  # noqa: BLE001 - its text can hold the URL, so only its kind is printed
        why = f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else e.__class__.__name__
        return 1, f"no answer after {time.monotonic() - start:.1f} s: {why}"
    took = time.monotonic() - start
    said = f"answered in {took:.1f} s"
    try:
        result = json.loads(raw)["result"]
        text = result["content"][0]["text"]
        if result.get("isError"):
            if mcp_bridge.MESSAGES_BUILDING in text:
                return 75, f"{said}: the message list is still being built"
            return 1, f"{said}: the connector returned an error"
        digest = json.loads(text)
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(digest["as_of"])).total_seconds()
        said += f", list {age:.0f} s old, {len(digest['people'])} people"
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return 1, f"{said}: the answer was not readable"
    if took >= ANSWER_S:
        return 1, f"{said}: it took {ANSWER_S} s or more"
    if age >= AGE_S:
        return 1, f"{said}: the list is {AGE_S} s old or more"
    return 0, said


def main() -> int:
    code, said = check()
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main())
