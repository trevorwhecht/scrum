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

    def test_raises_one_step_after_settle(self):
        """In use (running >= limit) with room in every reading: one step up 600 s after the start, the next one 600 s
        after that, each by exactly 1, and raised_at and peak follow."""
        self.assertEqual((shoplimit.SETTLE_S, shoplimit.RAISE_FREE_RAM_PCT, shoplimit.RAISE_CPU_LOAD_PCT,
                          shoplimit.RAISE_SWAP_PCT, shoplimit.RAISE_VM_PRESSURE), (600, 35, 60, 10, 1))
        state, moves = feed(None, ROOM, T0, T0 + 1230)
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0, 2), (T0 + 600, 3), (T0 + 1200, 4)])
        self.assertTrue(moves[1][2].startswith("raised to 3: 10 min with room"), moves[1][2])
        self.assertEqual((state["limit"], state["since"], state["raised_at"], state["peak"], state["why"]),
                         (4, T0 + 1200, T0 + 1200, 4, moves[2][2]))
        edge = {"free_ram_pct": 35.0, "cpu_load_pct": 60.0, "swap_pct": 10.0, "vm_pressure": 1}  # each band's own edge
        self.assertEqual([m[1] for m in feed(None, edge, T0, T0 + 600)[1]], [2, 3], "the raise band includes its edges")

    def test_no_raise_when_unused_or_unsettled_or_blocked_or_unread(self):
        two = feed(None, ROOM, T0, T0)[0]  # limit 2, set at T0
        with self.subTest("unused: running below the limit"):
            state, moves = feed(two, ROOM, T0 + 30, T0 + 7200, running=1)
            self.assertEqual((state["limit"], moves), (2, []))
        with self.subTest("unsettled: one reading out of the band restarts the 600 s"):
            state, moves = feed(two, ROOM, T0 + 30, T0 + 270)
            state, _ = feed(state, MID, T0 + 300, T0 + 300)
            state, moves = feed(state, ROOM, T0 + 330, T0 + 960)
            self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 930, 3)])
        for name, values in (("RAM under 35% free", {**ROOM, "free_ram_pct": 34.9}), ("CPU over 60%", {**ROOM, "cpu_load_pct": 60.1}),
                             ("swap over 10%", {**ROOM, "swap_pct": 10.1}), ("vm pressure 2", {**ROOM, "vm_pressure": 2})):
            with self.subTest(f"one reading with {name} in the window"):
                state, _ = feed(two, ROOM, T0 + 30, T0 + 270)
                state, _ = feed(state, values, T0 + 300, T0 + 300)
                state, moves = feed(state, ROOM, T0 + 330, T0 + 900)
                self.assertEqual(moves, [])
        with self.subTest("inside SETTLE_S of the last change, whatever the readings before it"):
            state, moves = feed({**two, "since": T0 + 1000}, ROOM, T0 + 30, T0 + 1570)
            self.assertEqual(moves, [])
            self.assertEqual([m[1] for m in feed(state, ROOM, T0 + 1600, T0 + 1600)[1]], [3], "600 s after the change")
        with self.subTest("at the ceiling"):
            state, moves = feed(None, ROOM, T0, T0 + 7200, ceiling=3)
            self.assertEqual([m[1] for m in moves], [2, 3])
        with self.subTest("under a blocked entry until it ends"):
            state, moves = feed({**two, "blocked": {"3": T0 + 5000}}, ROOM, T0 + 30, T0 + 7200)
            self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 5010, 3), (T0 + 5610, 4), (T0 + 6210, 5), (T0 + 6810, 6)])
        for name, values in (("free RAM", {"free_ram_pct": None}), ("CPU", {"cpu_load_pct": None}), ("swap", {"swap_pct": None}),
                             ("vm pressure", {"vm_pressure": None}),
                             ("shop down", {"free_ram_pct": None, "cpu_load_pct": None, "swap_pct": None, "vm_pressure": None})):
            with self.subTest(f"unreadable: no {name} reading"):
                state, moves = feed(two, {**ROOM, **values}, T0 + 30, T0 + 7200)
                self.assertEqual((state["limit"], moves), (2, []))
        with self.subTest("stale: every reading read 121 s before now"):
            state, now = two, T0 + 30
            while now <= T0 + 7200:
                state, why = shoplimit.next_limit(state, {**ROOM, "at": now - 121}, now, 8, 99)
                self.assertIsNone(why)
                now += 30
            self.assertEqual(state["limit"], 2)
        with self.subTest("an unreadable reading in the window restarts it"):
            state, _ = feed(two, ROOM, T0 + 30, T0 + 270)
            state, _ = feed(state, {**ROOM, "swap_pct": None}, T0 + 300, T0 + 300)
            state, moves = feed(state, ROOM, T0 + 330, T0 + 900)
            self.assertEqual(moves, [])


if __name__ == "__main__":
    unittest.main()
