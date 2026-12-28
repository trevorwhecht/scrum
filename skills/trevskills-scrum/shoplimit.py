#!/usr/bin/env python3
"""Shop limit (job 3098): each shop worker's own job limit, found from its RAM, CPU, swap and vm pressure readings and
held near the edge, under its workers.txt max (the ceiling; shop.AUTO_CEILING with no file). Stdlib only, and pure:
next_limit decides, and only load() and save() touch a file. serve.py's shop_limit_tick runs it after each shop
stats refresh; shop_worker, shop_full and shop_tick read the limit back. Job 3137: report (over_limit) also lowers a
limit by one on a failure serve.py sees (a shop session that ended unfinished, a dispatch step that timed out while
other jobs ran there), under the same LOCK as update. Job 3138: update_mac steps this Mac's own heavy job limit with
the same rules and this Mac's machine_ok thresholds; a lower there steps down from what runs. Job 3398: this Mac's
sessions have no stepping limit, only a record of the most seen at once (peak_running, kept per shop worker too), which
check-reached reads. Job 3264: a still-running session far past its usual stage times (crawl_after) is reported too, once
per session, by serve.py's shop_crawl_check. See lanes/shop.md **Limit**."""
import json
import statistics
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import shop  # noqa: E402

START = 2  # the first limit, min(START, ceiling): the fixed 2 the shop ran before job 3098
FLOOR = 2  # job 3106: never lowered under min(FLOOR, ceiling), so one slot stays for a quick job (board.quick_job)
RAISE_SETTLE_S = 180  # job 3398: a raise waits this long after the last change, and every reading in that time must have room
SETTLE_S = 600  # swap growth: a rise this old becomes the baseline
LOWER_S = 120  # at most one lower per this many seconds
BLOCK_S = 600  # a lower from N to N-1 keeps a raise back to N off for this long, so the limit eases at the edge
STALE_S = 120  # a reading read longer ago than this is unreadable: it holds the limit
RAISE_FREE_RAM_PCT = 35  # room to raise: free RAM at least this %,
RAISE_CPU_LOAD_PCT = 150  # CPU load (% of all cores: the 5 min load5_pct, else cpu_load_pct) at most this,
RAISE_SWAP_PCT = 10  # swap in use (% of RAM) at most this, or old swap (below),
RAISE_VM_PRESSURE = 1  # and kernel vm pressure at most this (1 normal, 2 warn, 4 critical)
# Job 3131: the shop's heavy-steps.log builds ran 85-100 s up to 200% load, 140 s at 200-250%, 205 s past 300%.
LOWER_CPU_LOAD_PCT = 200  # too tight: CPU load over this, free RAM under board.MIN_FREE_RAM_PCT, swap over board.MAX_SWAP_PCT
LOWER_VM_PRESSURE = 2  # or vm pressure at least this
OLD_SWAP_FREE_RAM_PCT = 50  # swap counts for neither band with this much RAM free and no growth: macOS keeps it long
SWAP_GROW_PCT = 3  # growth: more than this many points over the baseline, the lowest swap seen in the last SETTLE_S or so
CRAWL_FACTOR = 3  # job 3264: a shop session is crawling after this many times its lane's usual walk time,
CRAWL_MIN_S = 3 * 3600  # but never before this (ordinary shop runs are not counted),
CRAWL_MAX_S = 8 * 3600  # and never later than this (some projects' spec spans include queue waits)
LOCK = threading.Lock()  # job 3137: update and report each hold it across load, decide and save, so neither overwrites the other
KEYS = ("free_ram_pct", "cpu_load_pct", "swap_pct", "vm_pressure")  # one reading's values, beside its "at"
SHOP_BANDS = (RAISE_CPU_LOAD_PCT, LOWER_CPU_LOAD_PCT)  # verdict's CPU load (raise at most, lower over) for a shop worker
# Job 3138: this Mac raises at most at this CPU load and lowers only over board.MAX_CPU_LOAD_PCT, its own claim gate:
# its pulse.log read over 300% in 16% of a week, so the shop's bands would pin it low. Job 3398: 200, for at 100 it had
# room in only 12% of samples and never for 10 min running
MAC_RAISE_CPU_LOAD_PCT = 200
MAC_REACHED = 3  # check_reached: the session limit this Mac was stuck at on 2026-12-27
MAC_NAMES = ("heavy",)  # update_mac's stepping limits, keys of mac-limit.json beside "sessions" (peak_running only)


def start(ceiling) -> int:
    """The limit a worker with no stored state starts at: min(START, ceiling), never below 1."""
    return max(1, min(START, int(ceiling)))


def floor(ceiling) -> int:
    """The lowest limit a worker takes: min(FLOOR, ceiling), so its reserved quick slot sits inside the limit."""
    return max(1, min(FLOOR, int(ceiling)))


def _limit(state):
    """The stored limit of one worker's state, or None when the state is missing or malformed."""
    v = state.get("limit") if isinstance(state, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else None


def effective(state, ceiling) -> int:
    """The cap shop_worker and shop_full apply: the stored limit (start(ceiling) when none), never above the ceiling nor
    under floor(ceiling)."""
    return max(floor(ceiling), min(_limit(state) or start(ceiling), int(ceiling)))


def heavy_slots(limit) -> int:
    """Heavy jobs one worker runs at once (serve.py shop_tick): half its limit, never under board.SHOP_HEAVY_PER_WORKER,
    so limit 1 or 2 keeps the one heavy job of before job 3098 and at least half the slots stay light."""
    return max(board.SHOP_HEAVY_PER_WORKER, int(limit) // 2)


def current(state, ceiling):
    """(effective limit, why) for shop_worker's `at limit <n> of <ceiling> (<why>)`: the stored move's text, `held at the
    ceiling` when the stored limit is over the ceiling, `held at the floor` when it is under floor(ceiling), `started
    at <n>` with no stored limit."""
    n = effective(state, ceiling)
    if _limit(state) is None:
        return n, f"started at {n}"
    if _limit(state) > n:
        return n, f"held at the ceiling {n} (workers.txt)"
    if _limit(state) < n:
        return n, f"held at the floor {n} (quick job slot)"
    return n, state.get("why") or f"limit {n}"


def _num(v):
    """v when it is a number (never a bool), else None."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def verdict(reading, now, growing=False, bands=SHOP_BANDS):
    """(kind, text) for one reading at `now`: "unread" when it has no "at" or was read over STALE_S ago, "bad" when a
    known value is past a lower limit (text names each), "unread" when a value is missing, "room" when all four sit in
    the raise band (text gives them), else "mid" (between the bands: the limit holds). `bands` is (raise at most, lower
    over) for CPU load. A reading with a "swap_pressing" key (this Mac's, from board.swap_pressing; job 3138) counts
    swap as over the lower limit exactly while it is true and in the raise band exactly while it is false."""
    r = reading if isinstance(reading, dict) else {}
    at = _num(r.get("at"))
    if at is None or now - at > STALE_S:
        return "unread", "no fresh reading"
    ram, cpu, swap, vm = (_num(r.get(k)) for k in KEYS)
    cpu = cpu if _num(r.get("load5_pct")) is None else r["load5_pct"]
    old_swap = ram is not None and ram >= OLD_SWAP_FREE_RAM_PCT and not growing
    pressing = bool(r["swap_pressing"]) if "swap_pressing" in r else None
    raise_cpu, lower_cpu = bands
    bad = []
    if ram is not None and ram < board.MIN_FREE_RAM_PCT:
        bad.append(f"free RAM {ram:.0f}% (under {board.MIN_FREE_RAM_PCT}%)")
    if cpu is not None and cpu > lower_cpu:
        bad.append(f"CPU load {cpu:.0f}% (over {lower_cpu}%)")
    if swap is not None and (pressing if pressing is not None else swap > board.MAX_SWAP_PCT and not old_swap):
        bad.append(f"swap {swap:.0f}% (over {board.MAX_SWAP_PCT}%)")
    if vm is not None and vm >= LOWER_VM_PRESSURE:
        bad.append(f"vm pressure {vm}")
    if bad:
        return "bad", ", ".join(bad)
    if None in (ram, cpu, swap, vm):
        return "unread", "a value is missing"
    swap_ok = not pressing if pressing is not None else swap <= RAISE_SWAP_PCT or old_swap
    if ram >= RAISE_FREE_RAM_PCT and cpu <= raise_cpu and swap_ok and vm <= RAISE_VM_PRESSURE:
        return "room", f"RAM {ram:.0f}% free, CPU {cpu:.0f}%, swap {swap:.0f}%"
    return "mid", ""


def _put(state, key, value):
    """Set key to value, or drop it when value is None, so a state that gained nothing compares equal to its input."""
    if value is None:
        state.pop(key, None)
    else:
        state[key] = value


def _growing(state, reading) -> bool:
    """True when the reading's swap is more than SWAP_GROW_PCT over the state's stored baseline (swap_ref)."""
    ref = state.get("swap_ref") if isinstance(state, dict) else None
    swap, base = _num((reading or {}).get("swap_pct")), _num(ref.get("pct")) if isinstance(ref, dict) else None
    return None not in (swap, base) and swap - base > SWAP_GROW_PCT


def seen_running(state, reading, now, running, bands=SHOP_BANDS):
    """Job 3398: the peak_running to store after this step: the most jobs seen at once on a reading verdict does not
    class bad or unread, never under the stored one. None when none was ever seen; `running` None is an unknown count."""
    seen = _num(state.get("peak_running")) if isinstance(state, dict) else None
    if running is not None and verdict(reading, now, growing=_growing(state, reading), bands=bands)[0] not in ("bad", "unread"):
        return max(seen or 0, running)
    return seen


def next_limit(state, reading, now, ceiling, running, *, first=None, lowest=None, from_running=False, reserved=1,
               bands=SHOP_BANDS, names=("workers.txt", "quick job slot")):
    """One worker's next state from its last `state` (None or malformed: a fresh start at start(ceiling)), one
    `reading` ({"free_ram_pct", "cpu_load_pct", "swap_pct", "vm_pressure", "at"}), the clock `now`, its workers.txt
    `ceiling` and the shop jobs `running` on it. Returns (new state, why): why is the text of a limit move (start,
    clamp, floor, raise, lower), else None. Job 3138's keywords, each defaulting to the shop's rule: `first` the start
    (start(ceiling) when None), `lowest` the floor (floor(ceiling) when None), `reserved` the slots kept out of "full"
    (a raise needs at least limit - reserved running, never under 1), `bands` verdict's CPU bands, `names` the ceiling
    and floor clamps' sources, and `from_running` (this Mac): a lower goes to max(lowest, min(limit, running) - 1),
    holds with nothing running, and also blocks that step's top level. The input is never changed, and a state
    nothing changed comes back equal to it (same "at"), so the caller writes only on a change. At most one move per
    call.
    State: "limit", "since" (when it took that value), "why" (that move's text), "at" (last change of any field),
    "raised_at", "lowered_at", "peak" (highest limit), "blocked" ({"<n>": until}: no raise to n before then),
    "healthy_since" (the "at" of the first reading of the unbroken run with room; gone once one has none) and
    "bad_since" (the "at" of the first reading of the run over a lower limit; an unreadable reading keeps it, one
    between the bands or with room drops it) and "swap_ref", the swap growth baseline: "pct", and while swap is
    over it "at" (when the rise began, restarted when it passes SWAP_GROW_PCT: after SETTLE_S the baseline moves up)
    and "grew" (the last reading was past SWAP_GROW_PCT). Flat swap never changes it."""
    ceiling = max(1, int(ceiling))
    lo = floor(ceiling) if lowest is None else max(1, min(int(lowest), ceiling))
    if _limit(state) is None:
        n = start(ceiling) if first is None else max(1, min(int(first), ceiling))
        new = {"limit": n, "since": now, "why": f"started at {n}", "at": now, "raised_at": None, "peak": n, "blocked": {}}
        why = new["why"]
    else:
        new, why = dict(state), None
    swap, ref = _num((reading or {}).get("swap_pct")), new.get("swap_ref")
    base = _num(ref.get("pct")) if isinstance(ref, dict) else None
    kind, text = verdict(reading, now, growing=_growing(new, reading), bands=bands)
    if kind != "unread" and swap is not None and "swap_pressing" not in (reading or {}):  # this Mac's swap needs no baseline
        rose = None if base is None else _num(ref.get("at"))
        grew = base is not None and swap - base > SWAP_GROW_PCT
        if base is None or swap <= base:
            new["swap_ref"] = {"pct": swap}
        elif rose is None or (grew and not ref.get("grew")):
            new["swap_ref"] = {"pct": base, "at": now, "grew": grew}
        elif now - rose >= SETTLE_S:
            new["swap_ref"] = {"pct": swap}
        else:
            new["swap_ref"] = {**ref, "grew": grew}
    bad_since = _num(new.get("bad_since"))  # the run before this reading
    _put(new, "healthy_since", (_num(new.get("healthy_since")) or reading["at"]) if kind == "room" else None)
    if kind != "unread":
        _put(new, "bad_since", (bad_since or reading["at"]) if kind == "bad" else None)
    limit, blocked = new["limit"], new.get("blocked") if isinstance(new.get("blocked"), dict) else {}
    top = min(limit, running) if from_running else limit  # a lower steps down from this
    target = max(lo, top - 1)
    if why is None and limit > ceiling:
        why = f"held at the ceiling {ceiling} ({names[0]})"
        new.update(limit=ceiling, since=now, why=why)
    elif why is None and limit < lo:
        why = f"held at the floor {lo} ({names[1]})"
        new.update(limit=lo, since=now, why=why)
    elif why is None and kind == "room" and running >= max(1, limit - reserved) and limit < ceiling \
            and now - (_num(new.get("since")) or 0) >= RAISE_SETTLE_S \
            and now - new["healthy_since"] >= RAISE_SETTLE_S \
            and not (_num(blocked.get(str(limit + 1))) or 0) > now:
        why = f"raised to {limit + 1}: {RAISE_SETTLE_S // 60} min with room ({text})"
        new.update(limit=limit + 1, since=now, why=why, raised_at=now, peak=max(_num(new.get("peak")) or 0, limit + 1),
                   blocked={k: v for k, v in blocked.items() if (_num(v) or 0) > now})
    elif why is None and kind == "bad" and bad_since is not None and reading["at"] > bad_since and target < limit \
            and top >= 1 and now - (_num(new.get("lowered_at")) or 0) >= LOWER_S:
        why = f"lowered to {target}: {text}" + (f" ({running} running)" if from_running else "")
        new.update(limit=target, since=now, why=why, lowered_at=now,
                   blocked={**{k: v for k, v in blocked.items() if (_num(v) or 0) > now}, str(limit): now + BLOCK_S,
                            str(target + 1): now + BLOCK_S})
    if new != state:
        new["at"] = now
    return new, why


def over_limit(state, now, ceiling, text):
    """Job 3137: one worker's next state after a failure report `text` (serve.py: a session ended unfinished, a dispatch
    step timed out under load), and its why: the effective limit N (the stored limit, start(ceiling) when none, never above
    ceiling) goes to N-1 with a raise back to N kept off for BLOCK_S, since = now, healthy_since dropped and why
    `lowered to <N-1>: <text>`. At N = 1 it stays 1 (a raise to 2 is still kept off, why None). A report within LOWER_S of
    the last lower changes nothing (why None), so sessions dying together cost one step. The input is never changed."""
    ceiling = max(1, int(ceiling))
    if _limit(state) is None:
        n = start(ceiling)
        new = {"limit": n, "since": now, "why": f"started at {n}", "at": now, "raised_at": None, "peak": n, "blocked": {}}
    else:
        new = dict(state)
    if now - (_num(new.get("lowered_at")) or -LOWER_S) < LOWER_S:
        return state, None
    n = min(new["limit"], ceiling)
    blocked = new.get("blocked") if isinstance(new.get("blocked"), dict) else {}
    blocked = {**{k: v for k, v in blocked.items() if (_num(v) or 0) > now}, str(n): now + BLOCK_S}
    why = None
    if n > 1:
        why = f"lowered to {n - 1}: {text}"
        new.update(limit=n - 1, since=now, why=why, lowered_at=now)
        new.pop("healthy_since", None)
    new["blocked"] = blocked
    if new != state:
        new["at"] = now
    return new, why


def crawl_after(medians: dict, lane: str) -> float:
    """Job 3264: seconds a running shop session of `lane` may run before serve.py counts it as crawling: min(max(CRAWL_FACTOR
    x usual, CRAWL_MIN_S), CRAWL_MAX_S). Usual is the sum, over board.SHOP_ETA_WALK, of the median of that stage's past
    spans for the lane (`medians` is board.stage_medians' shape); a stage missing for the lane uses the standard lane's
    spans, and one missing from both gives CRAWL_MAX_S."""
    usual = 0.0
    for stage in board.SHOP_ETA_WALK:
        spans = medians.get((lane, stage)) or medians.get(("standard", stage))
        if not spans:
            return float(CRAWL_MAX_S)
        usual += statistics.median(spans)
    return float(min(max(CRAWL_FACTOR * usual, CRAWL_MIN_S), CRAWL_MAX_S))


def report(path, alias, ceiling, text, now):
    """Job 3137: over_limit for `alias` against the state in path, under LOCK (load, decide, save). Returns (old limit or
    None, new limit, why) when the limit moved, else None; saves when the state changed, a block at limit 1 included."""
    with LOCK:
        states = load(path)
        old = states.get(alias)
        state, why = over_limit(old, now, ceiling, text)
        if state != old:
            save(path, {**states, alias: state})
        return (_limit(old), state["limit"], why) if why is not None else None


def load(path) -> dict:
    """{alias: state} from shop-limit.json at path; {} when it is missing, unreadable or not a JSON object, and a
    record that is not an object is left out (next_limit then starts that worker at start(ceiling))."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def save(path, states):
    """Write {alias: state} to path atomically (a temp file in its folder, then os.replace)."""
    board._write_json(Path(path), states)


def update(path, readings, now, ceilings, running):
    """One controller step for every worker in `ceilings` ({alias: workers.txt max}) from `readings` ({alias:
    reading}; a missing one holds) and `running` ({alias: shop jobs on it}), against the states in path. Saves only
    when a state changed; a worker no longer in `ceilings` keeps its record. Each record also keeps "peak_running"
    (seen_running), which over_limit leaves alone. Returns (states, moves): moves lists
    (alias, old limit or None, new limit, why) for each worker whose limit started or moved."""
    with LOCK:
        old = load(path)
        states = dict(old)
        moves = []
        for alias, ceiling in ceilings.items():
            state, why = next_limit(old.get(alias), (readings or {}).get(alias) or {}, now, ceiling,
                                    (running or {}).get(alias, 0))
            peak = seen_running(old.get(alias), (readings or {}).get(alias) or {}, now, (running or {}).get(alias, 0))
            if peak != state.get("peak_running"):
                state = {**state, "peak_running": peak, "at": now}
            states[alias] = state
            if why is not None:
                moves.append((alias, _limit(old.get(alias)), state["limit"], why))
        if states != old:
            save(path, states)
        return states, moves


def mac_specs() -> dict:
    """{name: next_limit arguments} for this Mac's stepping limits (job 3138), read from board at call time: heavy jobs
    from HEAVY_PER_MAC up to HEAVY_PER_MAC_MAX and down to 1. It keeps no reserved slot, uses this Mac's CPU bands and
    lowers from what runs. Sessions have none (job 3398: board.session_limit is fixed)."""
    return {"heavy": {"ceiling": board.HEAVY_PER_MAC_MAX, "first": board.HEAVY_PER_MAC, "lowest": 1,
                      "names": ("HEAVY_PER_MAC_MAX", "one heavy job"), "from_running": True, "reserved": 0,
                      "bands": (MAC_RAISE_CPU_LOAD_PCT, board.MAX_CPU_LOAD_PCT)}}


def update_mac(path, reading, now, running, restart=False):
    """One controller step for this Mac's heavy job limit (job 3138) from one `reading` (serve.py mac_limit_reading) and
    `running` ({"sessions": live sessions or None when unread, "heavy": heavy jobs}), against the states in path
    (mac-limit.json), under LOCK. restart (serve.py: a fresh process, or a gap over STALE_S since the last step) drops
    the state's room and tight runs (healthy_since, bad_since), so no move rests on readings before the gap; the limit
    stays. "sessions" keeps only "peak_running" (seen_running) and "at", its last change (job 3398): any other field,
    a limit stored before that job, goes. Saves only when a state changed. Returns (states, moves): moves lists
    (name, old limit or None, new limit, why)."""
    with LOCK:
        old = load(path)
        states, moves = dict(old), []
        for name, kw in mac_specs().items():
            prev = old.get(name)
            if restart and isinstance(prev, dict):
                prev = {k: v for k, v in prev.items() if k not in ("healthy_since", "bad_since")}
            state, why = next_limit(prev, reading or {}, now, kw.pop("ceiling"), (running or {}).get(name, 0), **kw)
            states[name] = state
            if why is not None:
                moves.append((name, _limit(old.get(name)), state["limit"], why))
        seen = old.get("sessions") or {}
        peak = seen_running(seen, reading or {}, now, (running or {}).get("sessions"), bands=(MAC_RAISE_CPU_LOAD_PCT, board.MAX_CPU_LOAD_PCT))
        if peak is None:
            states.pop("sessions", None)
        elif peak != seen.get("peak_running") or set(seen) - {"peak_running", "at"}:
            states["sessions"] = {"peak_running": peak, "at": now}
        if states != old:
            save(path, states)
        return states, moves


def check_mac(path) -> int:
    """The job 3138 live check: 0 once this Mac's heavy limit in path moved (a raised_at or lowered_at), else 75
    (EX_TEMPFAIL: not yet, or no file). Reads path only."""
    states = load(path)
    moved = [n for n in MAC_NAMES if _num(states.get(n, {}).get("raised_at")) or _num(states.get(n, {}).get("lowered_at"))]
    for n in MAC_NAMES:
        s = states.get(n)
        print(f"{n}: " + ("no record" if s is None else f"limit {s.get('limit')}, why {s.get('why')!r}") + f" ({path})")
    return 0 if moved else 75


def check_reached(mac_path, shop_path) -> int:
    """The job 3398 live check: 0 once this Mac ran more than MAC_REACHED sessions and shop.ALIAS more than START jobs
    at once (peak_running), else 75 (EX_TEMPFAIL: not yet). Prints both peaks, 0 with no record; reads the files only."""
    ok = True
    for who, what, state, need in (("main Mac", "sessions", load(mac_path).get("sessions"), MAC_REACHED),
                                   (shop.ALIAS, "jobs", load(shop_path).get(shop.ALIAS), START)):
        peak = _num((state or {}).get("peak_running")) or 0
        print(f"{who}: peak {peak} {what} at once (need more than {need})")
        ok = ok and peak > need
    return 0 if ok else 75


def check(path) -> int:
    """The live check: 0 once shop.ALIAS's peak passed START (the controller raised it at least once), else 75
    (EX_TEMPFAIL: not yet). Reads path only."""
    state = load(path).get(shop.ALIAS)
    if state is None:
        print(f"{shop.ALIAS}: no record in {path}")
        return 75
    peak = _num(state.get("peak")) or 0
    print(f"{shop.ALIAS}: limit {state.get('limit')}, peak {peak}, why {state.get('why')!r} ({path})")
    return 0 if peak > START else 75


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["check-mac"]:
        return check_mac(board.mac_limit_path())
    if args == ["check-reached"]:
        return check_reached(board.mac_limit_path(), board.shop_limit_path())
    if args != ["check"]:
        print("usage: shoplimit.py check | check-mac | check-reached", file=sys.stderr)
        return 2
    return check(board.shop_limit_path())


if __name__ == "__main__":
    sys.exit(main())
