# Review: how light work leaves the main Mac

Job 2884. Read-only review; figures are frozen at 2026-12-20. The logs cover 12-05 to 12-20 (329 watched
hours in `pulse.log`). "Light" means a job in the lane then called lilguy (now simple), a `Kind: ops` job
other than ops-data, or one that names only `.md` or `.txt` files.

## Findings

- The cloud offload sent 95 jobs from 12-05 to 12-09 and none since, for lack of usable credit.
- Longest holds on the whole Mac: free disk 56 h, memory pressure warn 54 h, usage limit 41 h, swap 40 h.
  Free disk already has a filed cleanup job (trevorhecht-skills 267).
- 306 light jobs ran on this Mac. About 138 could have gone to the cloud. Of the other 168, 97 are billmeez
  jobs the shop could take.
- Sending light jobs to the cloud first even when there is room is not recommended: they use little RAM and
  it costs money. Only 20 of the movable ones ever waited on a RAM, CPU or disk gate.
- `Kind: ops` jobs do badly on the shop: 17 of 20 came back with no PR, against 147 of 1148 other jobs.
- Most memory hog alerts: Chrome 14 and Spotify 4, of 38.

## Ranked proposals

1. **Put credit back into the offload.** No code; credit is typed into the dashboard's Usage dialog. It moved
   95 jobs in the 4.5 days it had credit. Cost: spends money.
2. **Let the shop take small jobs sooner when memory is short.** Cut the memory hold before the shop may take
   one from 15 min to about 3 min. Cost: more shop usage and slots; 13% of other shop sends came back with no PR.
3. **Quit Chrome and Spotify during big runs.** A habit, not code. 18 of 38 memory hog alerts.
4. **Keep `Kind: ops` jobs on this Mac.** Saves wasted shop runs and jobs stuck waiting on them; frees no RAM.
   Cost: about 20 more light jobs on this Mac in two weeks.

## Decision (2026-12-24)

Trevor approved:

- **Proposal 2**, at about 3 min.
- **Proposal 4**, for all `Kind: ops` jobs.

Proposals 1 and 3 were not part of the choice. Nothing is built by job 2884.

## For the follow-up build

Names in the code moved after the review was frozen. As of 2026-12-24:

- Proposal 2: the constant is `SHOP_SIMPLE_MEM_HELD_SECS` in `skills/trevskills-scrum/board.py`, still 900. It
  is read by `shop_excluded` and `simple_item_held`.
- Proposal 4: `shop_excluded`, `shop_never` (same file) and the `fits` check inside `shop_tick` in
  `skills/trevskills-scrum/serve.py` have no ops check yet.
