# Phone chat handoff

What a new Claude app chat can see, and where each part lives. The Scrum phone connector sends the rules and the left off note to every new chat on both accounts, so nothing is pasted into either one. `phone-chat-rules.md` (scrum_map note "phone rules") stays the one home for the rules.

## Claude app memory

Claude app memory holds no fact about his work. If a memory line is wanted at all, it is this one sentence:

```text
My Scrum phone connector rules live in scrum_map note phone rules, never in this memory.
```

## Connector opening text

Live from `mcp_bridge.py`, so it needs no paste. `opening_text` builds the instructions from the files each time a chat connects, in this order:

1. The 27 rules, read from `phone-chat-rules.md`.
2. One line that points at scrum_map note "phone rules", for the newer rules and the open orders.
3. The open part of the left off note, the memory note `voice-chat-handoff` that the act action `handoff` keeps; of its already sent lines only the newest show, with a count of the older ones. Parts 1 to 3 end by `OPENING_KEEP` characters, because claude.ai cuts the text near character 4,000.
4. The Know this already part, then the "Waiting on you" line.
5. The tool hints and the list of actions.
6. The press cheat sheet (`cheat_sheet`): the on-press sections and the LSA and HSA lines of the screenprint skill's `onboarding.md` and `notes/`, at most 60 lines, with a line saying so when it is cut or cannot be read.
7. After those, the open orders, whole.

A rule or left off line reaches the next new chat as soon as the file on the Mac changes. A change to `mcp_bridge.py` does once it merges and `bridge_restart.py` restarts the connector.
