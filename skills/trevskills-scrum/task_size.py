#!/usr/bin/env python3
"""Sorts an ask into `direct` (a script, no Claude session), `quick` (one short task session) or `build` (the lanes)."""
import json, os, re, sys  # noqa: E401

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # works through the skill symlink

# The risk rule: a schema or migration, money, logins or auth, a customer-facing page. Whole words, plurals included.
RISK_RE = re.compile(r"\b(?:" + "|".join((
    r"schemas?", r"migrations?", r"migrates?", r"prisma",
    r"(?:database|db)[ -](?:tables?|columns?|fields?|index(?:es)?|indices)",
    r"money", r"payments?", r"pays?", r"refunds?", r"prices?", r"pricing", r"payouts?", r"stripe", r"invoices?",
    r"charges?", r"checkouts?",
    r"logs?[ -]?ins?", r"signs?[ -]?ins?", r"auths?", r"authentication", r"authorizations?", r"passwords?", r"oauth",
    r"permissions?",
    r"customer[ -]facing", r"public[ -]pages?", r"websites?", r"storefronts?", r"home[ -]?pages?", r"landing[ -]pages?",
    r"product[ -]pages?", r"onewitharts\.com",
)) + r")\b", re.I)
BUILD = ("build", None, {})


def sort_ask(root, text: str, ask_jev: bool = True) -> tuple[str, dict | None, dict]:
    """(size, registry entry or None, args as {name: str}); the entry and args are set only for `direct`."""
    if RISK_RE.search(text):
        return BUILD
    return "quick", None, {}


def run_tool(name: str, pairs: list[str]) -> int:
    """Run one connector tool's own function from `key=value` pairs; 0 done, 1 a ToolError, 2 a refused call."""
    import mcp_bridge  # here, not at the top: only a registry command needs the connector
    allowed = name in ("print_ink_label", "open_order") or name.startswith(("sonos_", "spotify_"))
    if not allowed or name not in mcp_bridge.TOOLS or not all("=" in p for p in pairs):
        print(f"task_size.py cannot run {name!r} with those arguments", file=sys.stderr)
        return 2
    fn, _, properties, _, _ = mcp_bridge.TOOLS[name]
    args = dict(p.split("=", 1) for p in pairs)
    for key, value in args.items():
        if value.lower() in properties.get(key, {}).get("enum", ()):
            args[key] = value.lower()
    try:
        mcp_bridge._typed(name, args)  # integer inputs become ints, as the connector itself does
        result = fn(args)
    except mcp_bridge.ToolError as e:
        print(e, file=sys.stderr)
        return 1
    print(result if isinstance(result, str) else json.dumps(result, indent=1))
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] != "tool":
        print("usage: task_size.py tool <tool name> [key=value ...]", file=sys.stderr)
        return 2
    return run_tool(argv[1], argv[2:])


if __name__ == "__main__":
    sys.exit(main())
