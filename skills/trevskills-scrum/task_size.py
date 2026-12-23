#!/usr/bin/env python3
"""Sorts an ask into `direct` (a script, no Claude session), `quick` (one short task session) or `build` (the lanes)."""
import re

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
