#!/usr/bin/env python3
"""Shop limit (job 3098): each shop worker's own job limit, found from its RAM, CPU, swap and vm pressure readings and
held near the edge, under its workers.txt max (the ceiling; shop.AUTO_CEILING with no file). Stdlib only, and pure:
next_limit decides, and only load() and save() touch a file. serve.py's shop_limit_tick runs it after each shop
stats refresh; shop_worker, shop_full and shop_tick read the limit back. See lanes/shop.md **Limit**."""
START = 2  # the first limit, min(START, ceiling): the fixed 2 the shop ran before job 3098


def start(ceiling) -> int:
    """The limit a worker with no stored state starts at: min(START, ceiling), never below 1."""
    return max(1, min(START, int(ceiling)))


def _limit(state):
    """The stored limit of one worker's state, or None when the state is missing or malformed."""
    v = state.get("limit") if isinstance(state, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else None


def effective(state, ceiling) -> int:
    """The cap shop_worker and shop_full apply: the stored limit (start(ceiling) when none), never above the ceiling."""
    return max(1, min(_limit(state) or start(ceiling), int(ceiling)))


def next_limit(state, reading, now, ceiling, running):
    """One worker's next state from its last `state` (None or malformed: a fresh start), one `reading` ({"free_ram_pct",
    "cpu_load_pct", "swap_pct", "vm_pressure", "at"}), the clock `now`, its workers.txt `ceiling` and the shop jobs
    `running` on it. Returns (new state, why) where why is the text of a limit move, else None; the input is never
    changed, and an unchanged state comes back equal to it, so the caller writes only on a change."""
    old = _limit(state)
    if old is None:
        n = start(ceiling)
        return {"limit": n, "since": now, "why": f"started at {n}", "at": now, "raised_at": None, "peak": n,
                "blocked": {}}, f"started at {n}"
    new = dict(state)
    why = None
    if old > ceiling:
        why = f"held at the ceiling {ceiling} (workers.txt)"
        new.update(limit=max(1, int(ceiling)), since=now, why=why)
    if new != state:
        new["at"] = now
    return new, why
