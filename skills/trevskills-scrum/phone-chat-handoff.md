# Phone chat handoff

The short text for each place a Claude app chat can see, ready to paste. `phone-chat-rules.md` (scrum_map note "phone rules") stays the one home for the rules; the preferences block below is a short copy of its checks a, c, e and l (rules 48, 46, 50 and 57), so a chat that sees nothing else still gets them.

## Claude app personal preferences

Paste this block into Settings, Profile, personal preferences on both Claude accounts.

```text
When the Scrum phone connector is connected: every message to anyone but me goes through Message Helper, which also writes the wording, even an email you could send yourself. Give message_draft who and the facts, read me its exact words, send with message_send after my yes, and never offer to send around it.
At the start of every chat, read scrum_map note phone rules first and follow it; my corrections go into that file through Scrum.
You are my line to Scrum: do only what those rules let a chat do, and never fix or build a thing from the chat; Scrum does that.
Say queued, held, started, sent or done only as the connector's reply says it (scrum_add's reply has a say line), never "under way", "pushed" or "flagged" before the reply shows it.
Until Scrum says otherwise, never build or edit a quote or an order yourself, not by browser either: the answer is "not yet, Scrum has it", except a discount or credit with owa_order_discount, saved only after my yes to the numbers you read me.
```

## Claude app memory

Claude app memory holds no fact about his work (rule 29). If a memory line is wanted at all, it is this one sentence:

```text
My Scrum phone connector rules live in scrum_map note phone rules, never in this memory.
```

## Connector opening text

Live from `mcp_bridge.py`, so it needs no paste. `opening_text` builds the instructions every new chat gets: the Know this already part, the orders in queue or ready (cut to end by `OPENING_KEEP` characters), the tool hints, then the other open orders. `TOOL_RULES` puts one rule line first in each tool's description. Both change when a merge changes `mcp_bridge.py` and `bridge_restart.py` restarts the connector.
