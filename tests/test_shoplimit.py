"""Job 3098: shoplimit.py, each shop worker's own job limit. next_limit takes the clock as `now`, so no test reads the
real one, and every file lives in a temp dir (SCRUM_REGISTRY)."""
import os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real shop-limit.json
import shop  # noqa: E402
import shoplimit  # noqa: E402

T0 = 1_000_000.0  # a fixed clock
ROOM = {"free_ram_pct": 78.0, "cpu_load_pct": 25.0, "swap_pct": 0.0, "vm_pressure": 1}  # Trevor's 5:35 pm reading
MID = {"free_ram_pct": 30.0, "cpu_load_pct": 40.0, "swap_pct": 0.0, "vm_pressure": 1}  # under 35% free: no raise, no lower
TIGHT = {"free_ram_pct": 15.0, "cpu_load_pct": 40.0, "swap_pct": 0.0, "vm_pressure": 1}  # under 20% free


def feed(state, values, start, end, ceiling=8, running=99, step=30):
    """One fresh reading of `values` every `step` s from `start` to `end` (both included), each read at its own `now`.
    Returns (state, [(now, limit, why) for each call whose why is not None])."""
    moves, now = [], start
    while now <= end:
        state, why = shoplimit.next_limit(state, {**values, "at": now}, now, ceiling, running)
        if why is not None:
            moves.append((now, state["limit"], why))
        now += step
    return state, moves


class ShopLimitTest(unittest.TestCase):
    def test_hand_set_ceiling_caps_limit(self):
        """A workers.txt line `shopmac 2 owa,main` is a hard ceiling of 2: hours of room never raise past it, a stored
        limit above it (an older, higher number) clamps at once, and the effective limit is never above it."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "workers.txt").write_text("shopmac 2 owa,main\n")
        with mock.patch.dict(os.environ, SCRUM_REGISTRY=str(tmp / "projects.json")):
            ceiling = shop.workers()[0].max
        self.assertEqual(ceiling, 2)
        state, moves = feed(None, ROOM, T0, T0 + 7200, ceiling=ceiling)
        self.assertEqual(state["limit"], 2)
        self.assertEqual(state["peak"], 2)
        self.assertEqual([m[1] for m in moves], [2], "only the start: two hours of room never pass the ceiling")
        state, why = shoplimit.next_limit({**state, "limit": 5, "peak": 5}, {**ROOM, "at": T0 + 7230}, T0 + 7230, 2, 99)
        self.assertEqual((state["limit"], state["since"]), (2, T0 + 7230), "a stored 5 over a ceiling of 2 clamps at once")
        self.assertIn("ceiling 2", why)
        self.assertEqual([shoplimit.effective({"limit": 5}, 2), shoplimit.effective(None, 2), shoplimit.effective(None, 1),
                          shoplimit.effective(None, 8), shoplimit.effective({"limit": 6}, 8)], [2, 2, 1, 2, 6])


if __name__ == "__main__":
    unittest.main()
