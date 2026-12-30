# How the scrum spends Claude usage

One page on where automated scrum work gets its tokens, what holds it back, and where each number is read. Constants are in `board.py` unless named otherwise; read the code when a value here looks off, since the code is what runs.

## The four pools, in spend order

1. **Plan quota on two accounts** (`ACCOUNTS`): `main` (`~/.claude`) then `owa` (`~/.claude-owa`). Each has a 5h window and a 7d (weekly) window, each with its own `resets_at`. Unused weekly quota is lost at reset, so the scrum spends the account whose week ends first.
2. **Shop Mac plan quota**: the shop Mac (`shopmac`, `shop.py`, `workers.txt` beside `projects.json`) has no quota of its own. Its sessions run on the same `main`/`owa` accounts (`shop.SHOP_ACCOUNTS`), so they draw on the same 5h and 7d windows.
3. **API credit** (owa Console grant): spent by the cloud runner's Managed Agents sessions (`cloud_runner.py`), billed in dollars, never against plan quota.
4. **Cloud credit** (claude.ai `claude --cloud` sessions on main's account): the fallback when the API credit is out.

## Which account a session runs on

- **`primary_account(now)`**: the account whose 7d `resets_at` is the soonest one in the future (a free weekly reset's expiry counts when sooner; `effective_reset`). Ties and missing readings follow `ACCOUNTS` order.
- **`pick_account(now, live, prefer)`**: tries `prefer` first, then the soonest 7d reset first. An account is skipped while it has a `limit_until` marker ahead (`limit_path`, written by `note_limit` when a run exits on a usage limit), a usage allowance at or below the live count, or a reserve reached (`reserve_hit`). With no room anywhere it returns `(None, "no account has room: ...")` and nothing automated starts.
- **`PRIMARY_RESERVE = {"owa": (None, 97), "main": (None, 98)}`**: the only cap on the primary: owa stops taking new work at 97% 7d (room for messageManager and Trevor's chats, job 1208), main at 98% 7d (the hard-stop line). The primary has no 5h cap and no pace (job 1182), so it burns down to its reset.
- **Backup reserve** (each `ACCOUNTS` entry's third field, `(None, 97)` for both, so 90-97% runs at the band's medium effort instead of parking, Trevor 2026-12-21): the non-primary account is held at that 7d percent, so Trevor keeps it. The backup also gets the 5h pacing below (job 1242). A lone account (no backup listed) keeps pace, hold and taper on both windows.
- **`HARD_STOP_PCT = 98`**: at 98% 7d `board.hard_stop` makes `spawn` raise `HardStop` for every start on that account, Trevor's clicks included, and serve.py `hard_stop_tick` holds and stops its running sessions until the final hour before the window resets (they auto-resume then, or sooner on another account with room).
- **`FINAL_HOUR_SECS = 3600`**: in the last hour before an account's 7d reset (or free-reset expiry), neither the hard stop nor a 7d reserve holds it; only a used-up window (100%) does, so the last quota is spent rather than lost.
- **Message jobs are the exception** (job 3109): a lane `task` job of the `messageManager` repo (`board.message_job`) runs on any account with no fresh window at 100% (`board.message_account`), past every reserve, `HARD_STOP_PCT` and pace, and `hard_stop_tick` leaves it running. A missing or stale reading counts as under 100%; an account with no `limit_until` marker is preferred. Cool down and the machine gates still apply, and serve.py `tell_message_held` texts Trevor once when one can't run.
- Any window at 100% always holds the account (job 1216): Claude would refuse the session.

Behind pace (job 3173): while the primary account is `PACE_LEAD_PCT` points or more behind the week gone (`board.pace_behind`, from a fresh usage.json), pace-light work (`board.pace_light`: a light job, an ops-content job, one whose Likely files are all `.md`, `.mdx` or `.txt`, a queued review or approve launch, or a job Jev's `low-cpu` step says yes to) starts first, its `Complex: yes` jobs before the rest, and past the CPU busy and CPU load gates only; RAM, memory pressure, swap, disk and the session ceiling still hold it. Resumes and ready starts give pace-light work the same CPU bypass (job 3343): `serve.auto_resume` (with `resume_held`) resumes a stalled pace-light job and `serve.start_ready` (and the parent sweep) claims a parent's pace-light waiting children while only CPU busy or CPU load holds them; the queue, solo and quiet-check waits keep every limit. A heavy claimed job that is not pace-light runs its spec past the CPU gates too (`board.cpu_ahead`), then waits for CPU room before its build: its spec exit parks it on `board.CPU_PARK` until CPU load and busy are under the limits and the heavy cap has room.

## The 5h pace (the backup account, or a lone one)

`usage_allowance` gives how many live headless sessions automated claims may run:

- **Pace**: a window whose used % runs `PACE_LEAD_PCT = 15` points or more ahead of its elapsed % gives 0.
- **Hold**: a window at `USAGE_HOLD_PCT = 90` used or more gives 0 until it resets.
- **Taper ladder** by remaining %: under `USAGE_LOW_PCT = 10` allows 3, under `USAGE_LOWER_PCT = 5` allows 1, under `USAGE_STOP_PCT = 2` allows 0 (`USAGE_STEPS = (3, 1, 0)`). A reset within `USAGE_RELAX_SECS = 1200` s relaxes one rung; one further than `USAGE_TIGHTEN_SECS = 10800` s tightens one.

With a backup listed, the backup is checked on the 5h window only (its 7d budget needs no pace: the primary's fresh week arrives first), and the primary skips `usage_allowance` entirely. A `usage.json` older than `USAGE_STALE_SECS = 300` s counts as unknown, and unknown holds nothing.

Fable: `FABLE_SWITCH_5H_PCT = 80` / `FABLE_SWITCH_7D_PCT = 85` used switch eligible spawns off Fable (`fable_state`); warnings at 65 / 75. A `Complex: yes` job's builder also gets Fable (`fable-ok <id> builder`), only within `FABLE_BUILDER_RESET_H = 12` hours of that account's known 7-day reset: weekly usage that would expire (Trevor 2026-12-22). `fable-ok` answers none for a job marked `Complex: yes — ... Fable overnight` from 07:00 to 22:00 local (`fable_night`), and for every job while the account's `fable-hold` file, beside its usage.json, holds a UTC ISO time still ahead (`fable_held`).

## Free weekly resets (job 2130)

claude.ai sometimes grants an account a free weekly reset that must be used before it expires. `free_reset_scan_tick` (serve.py) finds it on its own: about every 30 min (`FREE_RESET_SCAN_SECS = 1800`) per account it reads that account's Keychain token (read only, never logged or written, no refresh) and asks `/api/oauth/usage?cedar_ember=1&skip_spend=1` (`board.held_free_reset`), writing the earliest held weekly grant through `set_free_reset` and clearing the entry when none is held; an unknown answer changes nothing, and each scan appends a line to `free-reset-scan.log` beside pulse.log. Trevor can still type the expiry in the dashboard's Usage dialog as the fallback (POST `/api/free-reset`); it is kept in `~/.claude/trevskills-scrum/free-resets.json` as `{account: {"expires_at": ISO}}`. While it stands, `effective_reset` uses the earlier of the real 7d reset and that expiry, so primary choice treats the expiry as the week's end; and while that expiry is the sooner one, neither the hard stop nor the 7d reserve holds the account, so it burns to 100% as fast as the Macs allow (Trevor 2026-12-07: "burned ... then right when it hits 99.9%" reset it). `free_reset_alert_tick` (serve.py) uses a due reset itself (job 3115): `free_reset_due` is true at a weekly used % of at least `FREE_RESET_ALERT_PCT = 99.9` with the expiry before the week's end and no other account holding weekly room (under 95%) whose week ends sooner, or at any weekly % above 0 once the expiry is 6 h or less away. It reads `board.held_free_reset` live (0 clears the entry quietly, unknown drives nothing and, in the last 6 h, texts Trevor to click Reset), writes the attempt to `free-reset-use.json` beside pulse.log, then on one background thread runs `limit_reset.use_free_reset` (`/limit-reset` in an interactive `claude` on a pty under that account; it presses only the weekly option and fails closed on any other screen). One drive per account and expiry, ever. Success needs the driver done, the grant gone and a lower weekly % after a usage refresh; the entry is cleared and Trevor gets the outcome text, or on any failure a text asking him to click Reset before the expiry (a failed text is re-sent without driving again, keyed in `free-reset-alert.json`). A limit refusal names the old week's reset, so while the entry stands a limit hold and its `limit_until` marker retry within `FREE_RESET_RETRY_SECS = 30 * 60` (board.py `limit_hold_until`). The entry clears itself once it expires, or once the account's 7d used % drops `FREE_RESET_DROP_PTS = 50` points under the highest reading seen (the reset was clicked).

## API credit and the cloud runner (job 2131)

- `~/.claude/trevskills-scrum/api-credit.json`: `{"grant_usd", "spent_usd", "expires_at"}`. Trevor types the grant on the dashboard (sets `spent_usd` to the grant minus the typed balance; default expiry `serve.API_CREDIT_EXPIRES`). Every `cloud_runner.SETTLE_EVERY = 300` s, `cloud_runner.settle` adds each ended API session's cost to `spent_usd` and sets the job's `apiCost`.
- **Monthly renewal** (`serve.api_renew_tick`, `cloud_runner.renew_credits`): each account's credit is a monthly grant. Once an entry is past `expires_at`, the watchdog sends one `POST /v1/messages` with `max_tokens` 1 on that account's key, whether or not any project is offloadable. A success sets `spent_usd` 0, `expires_at` to the next monthly date (same UTC time; a missing day becomes the month's last) and `starts_at` to the one before it. A failure, or no key, keeps the entry, sets `renew_failed_at` and tries again after an hour; the meter reads "API expired · renewal check failed". A balance typed on an expired entry gets the next monthly date with no call. A session created before `starts_at` is not charged to the new grant.
- **`cloud_runner.pick_route`** picks `api` while that credit is unexpired and `left - held - API_FLOOR_USD (1) >= API_MIN_CAP_USD (2.5)`, or with nothing held (`held` 0) while `left >= API_LAST_USD (1)`: that last session's cap is `left` with no floor, so one session at a time spends the remainder. Held is each uncosted API job's `apiCap` (`API_HOLD_USD = 5` without one). Else `cloud` while `cloud-credit.json` was typed under 7 days ago and `usd > 25 + 5 * dispatched`. Else wait.
- A session's budget is `session_cap`: $8 for `Lane: fast`, $20 otherwise (`LANE_CAP_USD`), or what is left after the floor and holds, whichever is less. At most `MAX_IN_FLIGHT = 4` stage-cloud jobs run at once; a failed start holds the project for `RETRY_EVERY = 600` s.
- **`serve.offload_tick`** claims at most one item per pass, only with an `- Auto continue:` line and the project not `shop_project_excluded`. It is an **overload claim** when this Mac's RAM or CPU gate holds new work, and a **worker claim** (api route only, with `cloud-runner.env` complete and `PROVEN=1`) when this Mac has room. It first sends the oldest held launch (`offload_held`: held on RAM, CPU or a full shop Mac, naming Likely files). Otherwise `board.cmd_cloud_claim(plain=True)` takes the next backlog item, with or without a pre-written spec (job 2131); it leaves open digest proposal items, `Runs on: main` items, items naming a `main_only_terms` term and small simple-sized items this Mac keeps, except while owa's API credit is behind pace (`cloud_runner.behind_pace`): then a simple-sized item is claimable too, with a session cap of `LANE_CAP_USD["simple"]` ($4) so its hold leaves room for other offloads.

## Where work goes, in order

1. **This Mac** claims on `pick_account`'s account while the machine gates and the usage rules above allow.
2. **The shop Mac** (`serve.shop_tick`) takes held work whenever a worker has a free slot, and an `any` waiting child goes there first for up to `SHOP_FIRST_MAX_S = 300` s. Its account is `pick_account`'s own choice, then the worker's listed accounts, among those ready on that worker, so the shop spends the same account this Mac would.
3. **The cloud runner** (`offload_tick`) takes held launches and backlog items on the API credit, then on the cloud credit.

## Where each number is read

| Number | Source | Written by |
|---|---|---|
| 5h and 7d used %, `resets_at` per account | `<account dir>/usage.json` | the status line (`board.py statusline`) of any chat on that account, and `serve.usage_refresh_tick` (a headless haiku turn, `refresh_usage`) when the file is over `USAGE_REFRESH_SECS = 180` s old or its `probed_at` is over `USAGE_PROBE_SECS = 1800` s old (at least every 30 min); a probe replaces a lower same-window reading, the status line never lowers it |
| Limit marker | `<account dir>/limit_until` | `note_limit` after a usage-limit exit |
| Free reset expiry | `~/.claude/trevskills-scrum/free-resets.json` | `free_reset_scan_tick` from `/api/oauth/usage?cedar_ember=1`, or Trevor in the dashboard |
| API grant and spend | `~/.claude/trevskills-scrum/api-credit.json` | Trevor (grant), `cloud_runner.settle` (spend), `cloud_runner.renew_credits` (monthly renewal) |
| Cloud credit | `~/.claude/trevskills-scrum/cloud-credit.json` | Trevor (typed), +1 `dispatched` per cloud start |
| Real API balance | Console billing page, API credit (Ultra) | Anthropic; read by eye only |

The dashboard meter (GET `/api/machine`, `machine_usage` and `credits`) shows each account's 7d %, its red line (`account_reserve`, else 90), any free reset, the claims allowance and both credits.

## What no tool can read

- The cloud credit balance (claude.ai/settings/usage) and the API credit grant: claude.ai has no API for them, so Trevor types them and they are only as fresh as his last entry.
- The true API balance: `spent_usd` is the settled session costs (reported `list_cost`, else an estimate), so only the Console billing page shows what Anthropic actually charged.
- A fresh 5h window from a headless refresh: the stream-json `rate_limit_event` carries only the 7d window (verified 2026-11-26), so the 5h reading is only as fresh as the last interactive status line.
- Live usage between readings: `usage.json` lags every session on the account, this Mac's, the shop Mac's and Trevor's chats elsewhere, until the next status line or refresh.
