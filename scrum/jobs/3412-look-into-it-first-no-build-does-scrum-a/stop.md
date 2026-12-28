# Does Scrum agree with the phone chat plan? (job 3412, no build)

**Short answer: mostly yes. Item 1 is right and already built. Item 2 is right and partly wrong. Item 3 is right, but it comes last.**

## What I found in the code
- The read tools for One With Arts already exist: owa_orders, owa_order_detail, owa_customer, owa_recent_quotes, owa_top_customers, owa_schema and owa_query (`mcp_bridge.py`, `owa_read.py`, jobs 2220 and 2233). Order 602's sizes are one owa_order_detail call.
- They fail for one reason: `owa_read.py` says "not set up yet" until Trevor runs `python3 ~/.claude/skills/trevskills-scrum/owa_read.py --setup` on the main Mac. That is the "dashboard read is not set up" the chat hit. It is one command, not a missing feature.
- I could not find backlog items 6kji or 6960 from this shop session (the shop board does not hold the One With Arts backlog). I take them to be the setup and the dashboard read, so check their text before trusting that.
- The Cotton Collective miss comes from `owa_route` in `mcp_bridge.py`. Any add in a project with a `Features-to` line that Jev ranks "feature" goes to billmeez, unless the text says "OWA now". A blanks order for a customer is work, not a feature, but Jev ranked it a feature, so it left One With Arts.

## Do I agree?
1. **Get the dashboard read working: agree, and it is the cheapest fix.** Cost: Trevor runs the one setup command (a read-only database login). No code. Part is already done: all the read tools, jobs 2220 and 2233.
2. **Move rules into the connector: agree, with two changes.**
   - **Auto-file blanks, supplies and customer orders as One With Arts: agree.** Change `owa_route` so these never reach the feature ranking: a blanks, supplies or order-number word, or a `customer_waiting` add, stays in One With Arts. Cost: about 1 small job (points 2), a few lines plus tests. Related and already built: `customer_waiting` (job 3157 area) files customer work urgent. The risk is a false stay: a real feature that mentions blanks stays in One With Arts when it should go to billmeez. Keep the word list short and make the reply say where it went.
   - **A failed read names the other actions that can answer: agree, but only where one exists.** The seven owa_ read tools share one database path, so when the setup is missing they all fail together and no sibling helps. owa_orders (`open_order.py`) is a different path, so it can answer order lists. Today's text says "Trevor runs this first", which is true but tells the chat nothing to try. Cost: 1 small job. Do item 1 first; once the setup is done this matters much less.
3. **Shrink the phone rules: agree, last.** Rule 3 and the "OWA now: yes" bullet become code once item 2 files correctly. The tool must enforce a rule before its text goes, so this follows item 2. Cost: edits to `phone-chat-rules.md`, `KNOW_THIS` and `TOOL_HINTS`, plus the pinned test text. A saved copy of the tool list cannot change (`FIXED_TOOLS`), so none of this touches the tool list.

## Where the plan is thin
- "Is the structure wrong, or is the chat not reading?" Both, as the chat said. But order 602 was a setup gap, not a rule the chat forgot, so no rule change would have fixed it.
- The chat said "can't" three times. Rule 9 already forbids that. A hook cannot catch it; only a tool reply that names an alternative can.

## Order I would run them
1. Trevor runs the owa_read setup command (minutes). The chat can then read orders.
2. One small job: blanks, supplies and customer orders stay in One With Arts (item 2a).
3. One small job: failed read replies name alternatives (item 2b), only if item 1 leaves gaps.
4. One docs job to trim the rules, after 2a has run a week.

## Costs
Item 1: no job cost. Item 2a: about 2 points. Item 2b: about 1 point. Item 3: about 2 points. All of it is small; none needs billmeez.
