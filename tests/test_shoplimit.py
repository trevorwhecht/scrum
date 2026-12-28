"""Job 3098: shoplimit.py, each shop worker's own job limit. next_limit takes the clock as `now`, so no test reads the
real one, and every file lives in a temp dir (SCRUM_REGISTRY)."""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real shop-limit.json
import board  # noqa: E402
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
        """In use (running >= limit) with room in every reading: one step up 180 s after the start, the next one 180 s
        after that, each by exactly 1, and raised_at and peak follow."""
        self.assertEqual((shoplimit.SETTLE_S, shoplimit.RAISE_SETTLE_S, shoplimit.RAISE_FREE_RAM_PCT, shoplimit.RAISE_CPU_LOAD_PCT,
                          shoplimit.RAISE_SWAP_PCT, shoplimit.RAISE_VM_PRESSURE), (600, 180, 35, 150, 10, 1))
        state, moves = feed(None, ROOM, T0, T0 + 390)
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0, 2), (T0 + 180, 3), (T0 + 360, 4)])
        self.assertTrue(moves[1][2].startswith("raised to 3: 3 min with room"), moves[1][2])
        self.assertEqual((state["limit"], state["since"], state["raised_at"], state["peak"], state["why"]),
                         (4, T0 + 360, T0 + 360, 4, moves[2][2]))
        edge = {"free_ram_pct": 35.0, "cpu_load_pct": 150.0, "swap_pct": 10.0, "vm_pressure": 1}  # each band's own edge
        self.assertEqual([m[1] for m in feed(None, edge, T0, T0 + 180)[1]], [2, 3], "the raise band includes its edges")

    def test_no_raise_when_unused_or_unsettled_or_blocked_or_unread(self):
        two = feed(None, ROOM, T0, T0)[0]  # limit 2, set at T0
        with self.subTest("unused: running below the limit"):
            state, moves = feed(two, ROOM, T0 + 30, T0 + 7200, running=0)
            self.assertEqual((state["limit"], moves), (2, []))
        with self.subTest("unsettled: one reading out of the band restarts the 180 s"):
            state, moves = feed(two, ROOM, T0 + 30, T0 + 150)
            state, _ = feed(state, MID, T0 + 300, T0 + 300)
            state, moves = feed(state, ROOM, T0 + 330, T0 + 540)
            self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 510, 3)])
        for name, values in (("RAM under 35% free", {**ROOM, "free_ram_pct": 34.9}), ("CPU over 150%", {**ROOM, "cpu_load_pct": 150.1}),
                             ("swap over 10%", {**ROOM, "free_ram_pct": 49.0, "swap_pct": 10.1}), ("vm pressure 2", {**ROOM, "vm_pressure": 2})):
            with self.subTest(f"one reading with {name} in the window"):
                state, _ = feed(two, ROOM, T0 + 30, T0 + 90)
                state, _ = feed(state, values, T0 + 120, T0 + 120)
                state, moves = feed(state, ROOM, T0 + 150, T0 + 300)
                self.assertEqual(moves, [])
        with self.subTest("inside RAISE_SETTLE_S of the last change, whatever the readings before it"):
            state, moves = feed({**two, "since": T0 + 1000}, ROOM, T0 + 30, T0 + 1150)
            self.assertEqual(moves, [])
            self.assertEqual([m[1] for m in feed(state, ROOM, T0 + 1180, T0 + 1180)[1]], [3], "180 s after the change")
        with self.subTest("at the ceiling"):
            state, moves = feed(None, ROOM, T0, T0 + 7200, ceiling=3)
            self.assertEqual([m[1] for m in moves], [2, 3])
        with self.subTest("under a blocked entry until it ends"):
            state, moves = feed({**two, "blocked": {"3": T0 + 5000}}, ROOM, T0 + 30, T0 + 7200)
            self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 5010, 3), (T0 + 5190, 4), (T0 + 5370, 5), (T0 + 5550, 6), (T0 + 5730, 7), (T0 + 5910, 8)])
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
            state, _ = feed(two, ROOM, T0 + 30, T0 + 90)
            state, _ = feed(state, {**ROOM, "swap_pct": None}, T0 + 120, T0 + 120)
            state, moves = feed(state, ROOM, T0 + 150, T0 + 300)
            self.assertEqual(moves, [])

    def test_raises_after_three_minutes(self):
        """Job 3398: a shop worker at 2 of 6 with one ordinary job running and room for 180 s goes to 3, and not at
        150 s; this Mac's heavy limit at 1 with 1 heavy job and CPU load 180% goes to 2 after 180 s, and a load of 201%
        is outside its band."""
        two = {"limit": 2, "since": T0 - 5000, "why": "lowered to 2: x", "at": T0 - 5000, "peak": 3, "blocked": {}}
        self.assertEqual(feed(two, ROOM, T0, T0 + 150, ceiling=6, running=1)[1], [])
        state, moves = feed(two, ROOM, T0, T0 + 180, ceiling=6, running=1)
        self.assertEqual((state["limit"], moves),
                         (3, [(T0 + 180, 3, "raised to 3: 3 min with room (RAM 78% free, CPU 25%, swap 0%)")]))
        for load, want in ((180.0, 2), (200.0, 2), (201.0, 1)):
            with self.subTest(load=load), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "mac-limit.json"
                path.write_text(json.dumps({"heavy": {**two, "limit": 1}}))
                for now in (T0 + 30 * i for i in range(7)):
                    shoplimit.update_mac(path, {"free_ram_pct": 60.0, "cpu_load_pct": load, "swap_pct": 5.0, "vm_pressure": 1,
                                                "swap_pressing": False, "at": now}, now, {"sessions": 1, "heavy": 1})
                self.assertEqual(json.loads(path.read_text())["heavy"]["limit"], want)

    FOUR = {"limit": 4, "since": T0 - 3600, "why": "raised to 4: 10 min with room", "at": T0 - 3600,
            "raised_at": T0 - 3600, "peak": 4, "blocked": {}}  # raised an hour ago

    def test_lowers_after_two_bad_reads(self):
        """Free RAM under 20%, CPU load over 200%, swap over 25% or vm pressure 2 or more in two readings in a row:
        one step down, its why naming the reading; one such reading, or two with a reading between the bands or with
        room between them, holds."""
        for values, named in ((TIGHT, "free RAM 15% (under 20%)"), ({**ROOM, "cpu_load_pct": 230.0}, "CPU load 230% (over 200%)"),
                              ({**ROOM, "free_ram_pct": 40.0, "swap_pct": 30.0}, "swap 30% (over 25%)"), ({**ROOM, "vm_pressure": 2}, "vm pressure 2"),
                              ({**ROOM, "vm_pressure": 4}, "vm pressure 4")):
            with self.subTest(named):
                state, moves = feed(self.FOUR, values, T0, T0)
                self.assertEqual((state["limit"], moves), (4, []), "one reading holds")
                state, moves = feed(state, values, T0 + 30, T0 + 30)
                self.assertEqual([(m[0], m[1], m[2]) for m in moves], [(T0 + 30, 3, f"lowered to 3: {named}")])
                self.assertEqual((state["since"], state["why"]), (T0 + 30, f"lowered to 3: {named}"))
        edge = {"free_ram_pct": 20.0, "cpu_load_pct": 200.0, "swap_pct": 25.0, "vm_pressure": 1}  # each limit's own edge
        self.assertEqual(feed(self.FOUR, edge, T0, T0 + 600)[1], [], "a reading at the limits is not over them")
        for between in (MID, ROOM):
            with self.subTest("a reading between two bad ones", between=between):
                state, _ = feed(self.FOUR, TIGHT, T0, T0)
                state, _ = feed(state, between, T0 + 30, T0 + 30)
                state, moves = feed(state, TIGHT, T0 + 60, T0 + 60)
                self.assertEqual((state["limit"], moves), (4, []))
        with self.subTest("an unreadable reading between two bad ones neither counts nor breaks the run"):
            state, _ = feed(self.FOUR, TIGHT, T0, T0)
            state, moves = feed(state, {**TIGHT, "free_ram_pct": None, "cpu_load_pct": None}, T0 + 30, T0 + 30)
            self.assertEqual((state["limit"], moves), (4, []))
            self.assertEqual(feed(state, TIGHT, T0 + 60, T0 + 60)[0]["limit"], 3)
        with self.subTest("the same reading twice is one reading"):
            state, _ = shoplimit.next_limit(self.FOUR, {**TIGHT, "at": T0}, T0, 8, 99)
            state, why = shoplimit.next_limit(state, {**TIGHT, "at": T0}, T0 + 30, 8, 99)
            self.assertEqual((state["limit"], why), (4, None))

    def test_lower_floor_and_rate_and_block(self):
        """Tight readings on and on: one step down at most every LOWER_S (120 s), never below 2, and each lower from N
        blocks a raise back to N for 600 s, so the limit climbs back only as each block ends."""
        self.assertEqual((shoplimit.LOWER_S, shoplimit.BLOCK_S), (120, 600))
        state, moves = feed(self.FOUR, TIGHT, T0, T0 + 270)
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 30, 3), (T0 + 150, 2)])
        self.assertEqual((state["limit"], state["lowered_at"], state["blocked"]),
                         (2, T0 + 150, {"4": T0 + 630, "3": T0 + 750}))
        floor, moves = feed(state, TIGHT, T0 + 300, T0 + 1800)
        self.assertEqual((floor["limit"], moves), (2, []), "never below 2")
        state, moves = feed(state, ROOM, T0 + 300, T0 + 1110)  # room from T0 + 300: settled at T0 + 480, blocked till T0 + 750
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 750, 3), (T0 + 930, 4), (T0 + 1110, 5)])
        self.assertEqual(state["blocked"], {}, "a raise drops the blocks that ended")

    def test_floor_keeps_a_quick_slot(self):
        """Job 3106: the limit never goes under min(2, ceiling), so one slot stays for a quick job; a stored 1 reads as 2
        where the ceiling allows it, and a ceiling of 1 keeps 1."""
        self.assertEqual([shoplimit.effective({"limit": 1}, 8), shoplimit.effective({"limit": 1}, 2),
                          shoplimit.effective({"limit": 1}, 1), shoplimit.effective({"limit": 2}, 8)], [2, 2, 1, 2])
        self.assertEqual(shoplimit.current({"limit": 1, "why": "lowered to 1: swap"}, 8),
                         (2, "held at the floor 2 (quick job slot)"))
        state, why = shoplimit.next_limit({**self.FOUR, "limit": 1}, {**MID, "at": T0}, T0, 8, 0)
        self.assertEqual((state["limit"], why), (2, "held at the floor 2 (quick job slot)"))
        for ceiling, floor in ((8, 2), (1, 1)):
            with self.subTest(ceiling=ceiling):
                state, _ = feed(None, TIGHT, T0, T0 + 3600, ceiling=ceiling)
                self.assertEqual(state["limit"], floor)

    def test_raises_with_quick_slot_empty(self):
        """Job 3106: a worker running max(1, limit - 1) jobs, its quick slot empty, still raises; one job fewer holds."""
        three = {**self.FOUR, "limit": 3, "peak": 3}
        self.assertEqual(feed(three, ROOM, T0, T0 + 600, running=2)[0]["limit"], 4)
        self.assertEqual(feed(three, ROOM, T0, T0 + 600, running=1)[0]["limit"], 3)
        two = {**self.FOUR, "limit": 2, "peak": 2}
        self.assertEqual(feed(two, ROOM, T0, T0 + 600, running=1)[0]["limit"], 3)
        self.assertEqual(feed(two, ROOM, T0, T0 + 600, running=0)[0]["limit"], 2)

    def test_middle_band_holds(self):
        """Between the bands (free RAM 20-35%, CPU 150-200%, swap 10-25%) the limit holds for hours. The first reading
        stores the swap baseline; after it the state is returned unchanged, so nothing is written."""
        for values in (MID, {**ROOM, "cpu_load_pct": 180.0}, {**ROOM, "free_ram_pct": 40.0, "swap_pct": 20.0},
                       {"free_ram_pct": 20.0, "cpu_load_pct": 200.0, "swap_pct": 25.0, "vm_pressure": 1}):
            with self.subTest(values=values):
                first, _ = feed(self.FOUR, values, T0, T0)
                self.assertEqual(first, {**self.FOUR, "swap_ref": {"pct": values["swap_pct"]}, "at": T0})
                state, moves = feed(first, values, T0 + 30, T0 + 7200)
                self.assertEqual(moves, [])
                self.assertEqual(state, first)

    def test_old_swap_does_not_block_but_growing_swap_does(self):
        """Job 3131: 46% swap with 83% RAM free raises; the same swap growing, or with under 50% free, lowers. The
        5 min load, when read, is the one judged."""
        old = {**ROOM, "free_ram_pct": 83.0, "swap_pct": 46.0, "cpu_load_pct": 245.0, "load5_pct": 140.0}
        state, moves = feed(None, old, T0, T0 + 180)
        self.assertEqual([m[1] for m in moves], [2, 3])
        state, moves = feed(state, {**old, "swap_pct": 50.0}, T0 + 210, T0 + 240)
        self.assertEqual([m[1] for m in moves], [2])
        self.assertEqual(feed(self.FOUR, {**old, "free_ram_pct": 49.0}, T0, T0 + 30)[0]["limit"], 3)
        self.assertEqual(feed(self.FOUR, {**old, "load5_pct": 210.0}, T0, T0 + 30)[0]["limit"], 3)

    HELD = {**ROOM, "free_ram_pct": 60.0}  # enough free RAM that only growth makes swap count

    def swap(self, pct):
        return {**self.HELD, "swap_pct": pct}

    def test_swap_jump_from_low_counts_as_growing(self):
        """Job 3131: 8% swap held past SETTLE_S, then 30%: no raise, and two readings lower."""
        state, _ = feed(self.FOUR, self.swap(8.0), T0, T0 + 1200, running=0)
        state, moves = feed(state, self.swap(30.0), T0 + 1230, T0 + 1260)
        self.assertEqual([(m[0], m[2]) for m in moves], [(T0 + 1260, "lowered to 3: swap 30% (over 25%)")])

    def test_growth_ends_once_swap_stays_flat_past_settle(self):
        """Swap that climbed and then stayed flat for SETTLE_S is old swap again: the limit rises."""
        state, _ = feed(self.FOUR, self.swap(30.0), T0, T0, running=0)
        state, _ = feed(state, self.swap(40.0), T0 + 30, T0 + 600, running=0)
        self.assertNotIn("healthy_since", state)
        state, _ = feed(state, self.swap(40.0), T0 + 630, T0 + 660, running=0)
        self.assertEqual(state["healthy_since"], T0 + 660)

    def test_swap_baseline_follows_a_fall(self):
        """Swap falls 46 to 30, then rises to 36: growing from 30."""
        state, _ = feed(self.FOUR, self.swap(46.0), T0, T0)
        state, _ = feed(state, self.swap(30.0), T0 + 30, T0 + 30)
        state, _ = feed(state, self.swap(36.0), T0 + 60, T0 + 90)
        self.assertEqual(state["limit"], 3)

    def test_small_rise_does_not_cut_a_later_jump_short(self):
        """A 1 point rise, then a jump just before that rise is SETTLE_S old, still lowers."""
        state, _ = feed(self.FOUR, self.swap(30.0), T0, T0)
        state, _ = feed(state, self.swap(31.0), T0 + 30, T0 + 600, running=0)
        state, _ = feed(state, self.swap(40.0), T0 + 630, T0 + 660)
        self.assertEqual(state["limit"], 3)

    def test_unread_reading_keeps_the_swap_baseline(self):
        """A reading with a value missing, or a stale one, never moves the baseline."""
        state, _ = feed(self.FOUR, self.swap(30.0), T0, T0)
        for values, at in (({**self.swap(20.0), "vm_pressure": None}, T0 + 30), (self.swap(20.0), T0 - 200)):
            state, _ = shoplimit.next_limit(state, {**values, "at": at}, T0 + 30, 8, 99)
            self.assertEqual(state["swap_ref"], {"pct": 30.0})

    def test_bad_reading_without_swap_still_lowers(self):
        """Job 3131: low RAM with no swap value lowers the limit."""
        state, moves = feed(self.FOUR, {**TIGHT, "swap_pct": None}, T0, T0 + 30)
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 30, 3)])

    def test_garbled_fields_still_step(self):
        """A record with a good limit but garbled times and blocks (a hand edit) never stops the controller: each bad
        field reads as unset, so room raises one step after a full settle window and two tight readings lower one."""
        garbled = {"limit": 2, "since": "x", "healthy_since": "x", "bad_since": "x", "lowered_at": "x", "raised_at": "x",
                   "peak": "x", "blocked": "x", "why": "raised to 2"}
        state, moves = feed(garbled, ROOM, T0, T0 + 210)
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 180, 3)])
        self.assertEqual((state["healthy_since"], state["peak"]), (T0, 3))
        state, moves = feed({**garbled, "limit": 3}, TIGHT, T0, T0 + 60)
        self.assertEqual([(m[0], m[1]) for m in moves], [(T0 + 30, 2)])


# A fresh process: loads shop-limit.json at argv[1], feeds one room reading at argv[2], prints [limit, moves].
CONTINUE = ("import json, sys; sys.path.insert(0, sys.argv[3]); import shoplimit; now = float(sys.argv[2]); "
            "r = {'free_ram_pct': 78.0, 'cpu_load_pct': 25.0, 'swap_pct': 0.0, 'vm_pressure': 1, 'at': now}; "
            "states, moves = shoplimit.update(sys.argv[1], {'shopmac': r}, now, {'shopmac': 8}, {'shopmac': 9}); "
            "print(json.dumps([states['shopmac']['limit'], [list(m) for m in moves]]))")


class ShopLimitFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.tmp / "projects.json"))
        self.env.start()
        self.addCleanup(self.env.stop)

    def fresh(self, path, now):
        out = subprocess.run([sys.executable, "-c", CONTINUE, str(path), str(now), str(SKILL)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_state_persists_and_corrupt_file_resets(self):
        """shop-limit.json sits beside projects.json and is written only on a change; a fresh process reads it back and
        continues from it (still inside the settle window, then one step up); a corrupt, wrong-shaped or missing file
        starts each worker at min(2, ceiling) and is replaced."""
        path = board.shop_limit_path()
        self.assertEqual(path, self.tmp / "shop-limit.json")
        room = lambda now: {"shopmac": {**ROOM, "at": now}}
        states, moves = shoplimit.update(path, room(T0), T0, {"shopmac": 8}, {"shopmac": 2})
        self.assertEqual(moves, [("shopmac", None, 2, "started at 2")])
        self.assertEqual(json.loads(path.read_text())["shopmac"]["limit"], 2)
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        inode = path.stat().st_ino
        states, moves = shoplimit.update(path, room(T0 + 30), T0 + 30, {"shopmac": 8}, {"shopmac": 2})
        self.assertEqual((moves, states["shopmac"]["limit"]), ([], 2))
        self.assertEqual((path.stat().st_mtime_ns, path.stat().st_ino), (1_000_000_000, inode), "no change: no write")
        states, moves = shoplimit.update(path, room(T0 + 600), T0 + 600, {"shopmac": 8}, {"shopmac": 2})
        self.assertEqual([m[:3] for m in moves], [("shopmac", 2, 3)])
        self.assertNotEqual(path.stat().st_mtime_ns, 1_000_000_000, "a raise is written")
        self.assertEqual(shoplimit.load(path)["shopmac"]["since"], T0 + 600)
        self.assertEqual(self.fresh(path, T0 + 700), [3, []], "a fresh process holds 3: 100 s since the raise")
        limit, moves = self.fresh(path, T0 + 780)
        self.assertEqual((limit, [m[:3] for m in moves]), (4, [["shopmac", 3, 4]]))
        self.assertEqual(shoplimit.load(path)["shopmac"]["limit"], 4)
        for text in ("{not json", "[1, 2]", '{"shopmac": "four"}', '{"shopmac": {"limit": 0}}', None):
            for ceiling, want in ((8, 2), (3, 2), (1, 1)):
                with self.subTest(text=text, ceiling=ceiling):
                    path.unlink(missing_ok=True)
                    if text is not None:
                        path.write_text(text)
                    states, moves = shoplimit.update(path, room(T0), T0, {"shopmac": ceiling}, {"shopmac": 9})
                    self.assertEqual(moves, [("shopmac", None, want, f"started at {want}")])
                    self.assertEqual(json.loads(path.read_text())["shopmac"]["limit"], want)
        path.write_text('{"gone": {"limit": 3, "peak": 3}}')
        states, moves = shoplimit.update(path, room(T0), T0, {"shopmac": 8}, {"shopmac": 9})
        self.assertEqual({k: v["limit"] for k, v in shoplimit.load(path).items()}, {"gone": 3, "shopmac": 2},
                         "a worker no longer in workers.txt keeps its record")
        path.write_text("{not json")
        self.assertEqual(shoplimit.load(path), {})
        path.unlink()
        self.assertEqual(shoplimit.load(path), {})

    def test_check_exit_codes(self):
        """`shoplimit.py check` (the live check) exits 0 once shopmac's peak passed 2, else 75 (EX_TEMPFAIL), and never
        writes the file."""
        cases = ((None, 75), ("{not json", 75), ("[1, 2]", 75), ('{"shopmac": "four"}', 75),
                 ('{"shopmac": {"limit": 2, "peak": 2}}', 75),
                 ('{"other": {"limit": 3, "peak": 3}}', 75), ('{"shopmac": {"limit": 2, "peak": 3}}', 0),
                 ('{"shopmac": {"limit": 5, "peak": 5}}', 0))
        path = self.tmp / "shop-limit.json"
        for text, code in cases:
            with self.subTest(text=text):
                path.unlink(missing_ok=True)
                if text is not None:
                    path.write_text(text)
                    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
                out = subprocess.run([sys.executable, str(SKILL / "shoplimit.py"), "check"], capture_output=True,
                                     text=True, timeout=60)
                self.assertEqual(out.returncode, code, out.stdout + out.stderr)
                self.assertIn("shop-limit.json" if text is None else "shopmac", out.stdout)
                if code == 75 and "peak" not in (text or ""):
                    self.assertIn("shopmac: no record in", out.stdout)
                if text is None:
                    self.assertFalse(path.exists())
                else:
                    self.assertEqual((path.read_text(), path.stat().st_mtime_ns), (text, 1_000_000_000))


class OverLimitTest(unittest.TestCase):
    """Job 3137: a failure report lowers a worker's limit by one."""
    def test_over_limit_lowers_blocks_and_restarts_settle(self):
        state = {"limit": 4, "since": T0 - 5000, "why": "raised to 4: x", "at": T0 - 5000, "peak": 4, "blocked": {},
                 "healthy_since": T0 - 900}
        new, why = shoplimit.over_limit(state, T0, 8, "mm job 050-x ended unfinished")
        self.assertEqual(why, "lowered to 3: mm job 050-x ended unfinished")
        self.assertEqual((new["limit"], new["since"], new["why"], new["lowered_at"], new["at"]), (3, T0, why, T0, T0))
        self.assertEqual(new["blocked"], {"4": T0 + 600})
        self.assertNotIn("healthy_since", new)
        self.assertEqual(state["limit"], 4, "the input is never changed")
        # a stored limit over the ceiling counts as the ceiling
        new, why = shoplimit.over_limit({**state, "limit": 6}, T0, 3, "t")
        self.assertEqual((new["limit"], new["blocked"], why), (2, {"3": T0 + 600}, "lowered to 2: t"))
        # no stored state: from start(ceiling)
        new, why = shoplimit.over_limit(None, T0, 8, "t")
        self.assertEqual((new["limit"], new["blocked"], why), (1, {"2": T0 + 600}, "lowered to 1: t"))
        # the blocked raise really holds the next_limit raise off
        new, _ = shoplimit.over_limit({**state, "limit": 3, "healthy_since": T0 - 900}, T0, 8, "t")
        later, moves = feed(new, ROOM, T0 + 30, T0 + 570, running=99)
        self.assertEqual(moves, [], "no raise back to 3 inside BLOCK_S")

    def test_over_limit_floor_and_rate(self):
        state = {"limit": 1, "since": T0 - 5000, "why": "w", "at": T0 - 5000, "peak": 2, "blocked": {}}
        new, why = shoplimit.over_limit(state, T0, 1, "t")
        self.assertEqual((new["limit"], why, new["blocked"]), (1, None, {"1": T0 + 600}))
        new, why = shoplimit.over_limit({**state, "limit": 1}, T0, 8, "t")
        self.assertEqual((new["limit"], why, new["blocked"], new["since"]), (1, None, {"1": T0 + 600}, T0 - 5000))
        first, why = shoplimit.over_limit({**state, "limit": 5}, T0, 8, "a")
        self.assertEqual(first["limit"], 4)
        again, why = shoplimit.over_limit(first, T0 + 119, 8, "b")
        self.assertEqual((again, why), (first, None), "a second report within LOWER_S changes nothing")
        third, why = shoplimit.over_limit(first, T0 + 120, 8, "c")
        self.assertEqual((third["limit"], why), (3, "lowered to 3: c"))

    def test_report_saves_and_returns_the_move(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / "shop-limit.json"
        self.assertEqual(shoplimit.report(path, "shopmac", 8, "t", T0), (None, 1, "lowered to 1: t"))
        self.assertEqual(json.loads(path.read_text())["shopmac"]["limit"], 1)
        self.assertIsNone(shoplimit.report(path, "shopmac", 8, "t2", T0 + 5))

    def test_report_and_update_hold_one_lock(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / "shop-limit.json"

        class Spy:
            held = 0
            entered = 0
            def __enter__(self):
                Spy.held, Spy.entered = 1, Spy.entered + 1
            def __exit__(self, *a):
                Spy.held = 0

        seen = []
        real_load, real_save = shoplimit.load, shoplimit.save
        def load(p):
            seen.append(("load", Spy.held))
            return real_load(p)
        def save(p, s):
            seen.append(("save", Spy.held))
            real_save(p, s)
        with mock.patch.object(shoplimit, "LOCK", Spy()), mock.patch.object(shoplimit, "load", load), \
                mock.patch.object(shoplimit, "save", save):
            shoplimit.report(path, "shopmac", 8, "t", T0)
            shoplimit.update(path, {}, T0 + 500, {"shopmac": 8, "mac2": 2}, {})
        self.assertEqual(seen, [("load", 1), ("save", 1), ("load", 1), ("save", 1)])
        self.assertEqual(Spy.entered, 2)
        self.assertIsInstance(shoplimit.LOCK, type(threading.Lock()))


MAC_ROOM = {"free_ram_pct": 60.0, "cpu_load_pct": 80.0, "swap_pct": 5.0, "vm_pressure": 1, "swap_pressing": False}
MAC_TIGHT = {**MAC_ROOM, "free_ram_pct": 15.0}  # under board.MIN_FREE_RAM_PCT


class CrawlAfterTest(unittest.TestCase):
    """Job 3264: shoplimit.crawl_after, the seconds a shop session of a lane may run before it counts as crawling."""
    H = 3600

    def test_crawl_after_clamps_and_falls_back(self):
        walk = board.SHOP_ETA_WALK
        self.assertEqual(walk, ("spec", "build", "check", "review"))

        def meds(lane, *hours):
            return {(lane, st): [h * self.H] for st, h in zip(walk, hours)}
        # 3 x (1+2+1+1 = 5 h) = 15 h clamps to 8 h
        self.assertEqual(shoplimit.crawl_after(meds("fast", 1, 2, 1, 1), "fast"), 8 * self.H)
        # 3 x (0.5+0.5+0.25+0.25 = 1.5 h) = 4.5 h: between the clamps, so itself
        self.assertEqual(shoplimit.crawl_after(meds("fast", 0.5, 0.5, 0.25, 0.25), "fast"), 4.5 * self.H)
        # 3 x 0.4 h = 1.2 h rises to 3 h
        self.assertEqual(shoplimit.crawl_after(meds("fast", 0.1, 0.1, 0.1, 0.1), "fast"), 3 * self.H)
        # the median of several spans, not the mean
        one = {("fast", st): [0.5 * self.H, 0.5 * self.H, 100 * self.H] for st in walk}  # median 0.5 h x 4 stages x 3 = 6 h
        self.assertEqual(shoplimit.crawl_after(one, "fast"), 6 * self.H)
        # a stage missing for the lane uses the standard lane's spans
        mixed = {("fast", "spec"): [0.5 * self.H], **{("standard", st): [0.5 * self.H] for st in walk}}
        self.assertEqual(shoplimit.crawl_after(mixed, "fast"), 6 * self.H)
        # a lane with no spans at all uses standard's
        self.assertEqual(shoplimit.crawl_after(meds("standard", 0.5, 0.5, 0.5, 0.5), "debug"), 6 * self.H)
        # a stage missing from both gives 8 h, even with a small total elsewhere
        gap = {("fast", "spec"): [60], ("fast", "build"): [60], ("fast", "check"): [60]}
        self.assertEqual(shoplimit.crawl_after(gap, "fast"), 8 * self.H)
        self.assertEqual(shoplimit.crawl_after({}, "standard"), 8 * self.H)


class MacLimitTest(unittest.TestCase):
    """Job 3138: this Mac's heavy job limit, stepped by next_limit (update_mac). Job 3398: the session limit no longer
    steps; only the most sessions seen is stored."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = self.tmp / "mac-limit.json"

    def feed(self, values, start, end, heavy, step=30, stale=0, sessions=3):
        """update_mac with one reading of `values` every `step` s from start to end (both included), read `stale` s
        before each now. Returns [(now, limit, why)] for every move of the heavy limit; nothing else may move."""
        moves, now = [], start
        while now <= end:
            _, moved = shoplimit.update_mac(self.path, {**values, "at": now - stale}, now, {"sessions": sessions, "heavy": heavy})
            for name, _old, new, why in moved:
                self.assertEqual(name, "heavy")
                moves.append((now, new, why))
            now += step
        return moves

    def store(self, **states):
        self.path.write_text(json.dumps(states))

    def heavy(self):
        return json.loads(self.path.read_text())["heavy"]["limit"]

    LOWERED = {"limit": 1, "since": T0 - 5000, "why": "lowered to 1: x", "at": T0 - 5000, "peak": 4, "blocked": {}}

    def test_mac_limits_raise_one_step_while_full(self):
        """The heavy limit starts at HEAVY_PER_MAC (2) and climbs 3, 4, one step per RAISE_SETTLE_S of room while that
        many heavy jobs run, never past HEAVY_PER_MAC_MAX (4). A stored session limit is dropped, never stepped."""
        self.assertEqual((board.HEAVY_PER_MAC, board.HEAVY_PER_MAC_MAX, board.MAX_SESSIONS), (2, 4, 14))
        moves = self.feed(MAC_ROOM, T0, T0 + 180, 2)
        self.assertEqual([m[:2] for m in moves], [(T0, 2), (T0 + 180, 3)])
        self.assertTrue(moves[1][2].startswith("raised to 3: 3 min with room"), moves[1][2])
        self.assertEqual(self.feed(MAC_ROOM, T0 + 210, T0 + 1800, 2), [], "not full: 2 heavy jobs under a limit of 3")
        moves = self.feed(MAC_ROOM, T0 + 1830, T0 + 6000, 9)
        self.assertEqual([m[:2] for m in moves], [(T0 + 1830, 4)], "full again: 4, and never past it")
        with self.subTest("climbs back one step per RAISE_SETTLE_S while full; a stored session limit goes"):
            self.store(sessions={**self.LOWERED, "limit": 3}, heavy=self.LOWERED)
            moves = self.feed(MAC_ROOM, T0, T0 + 360, 99)
            self.assertEqual([m[:2] for m in moves], [(T0 + 180, 2), (T0 + 360, 3)])
            self.assertEqual(json.loads(self.path.read_text())["sessions"], {"peak_running": 3, "at": T0})
        with self.subTest("under a blocked entry"):
            self.store(heavy={**self.LOWERED, "limit": 2, "blocked": {"3": T0 + 5000}})
            self.assertEqual(self.feed(MAC_ROOM, T0, T0 + 4980, 99), [])
        for name, values, stale in (("stale reading", MAC_ROOM, 121), ("no CPU reading", {**MAC_ROOM, "cpu_load_pct": None}, 0),
                                    ("no swap reading", {**MAC_ROOM, "swap_pct": None}, 0)):
            with self.subTest(name):
                self.store(heavy={**self.LOWERED, "limit": 2})
                self.assertEqual(self.feed(values, T0, T0 + 7200, 99, stale=stale), [])
                self.assertEqual(self.heavy(), 2)

    def test_mac_lower_steps_from_running(self):
        """Two tight readings lower the heavy limit to one under what runs, never under 1, block the old level for
        BLOCK_S, and hold with nothing running. The sessions record takes nothing from a tight reading."""
        for start, running, want in ((4, 3, 2), (4, 9, 3), (2, 2, 1), (2, 9, 1), (2, 0, 2)):
            with self.subTest(start=start, running=running):
                self.store(heavy={**self.LOWERED, "limit": start})
                moves = self.feed(MAC_TIGHT, T0, T0 + 30, running)
                self.assertEqual([m[:2] for m in moves], [(T0 + 30, want)] if running else [])
                state = json.loads(self.path.read_text())
                self.assertEqual((state["heavy"]["limit"], state.get("sessions")), (want, None))
                if running:
                    self.assertEqual(moves[0][2], f"lowered to {want}: free RAM 15% (under 20%) ({running} running)")
                    self.assertEqual(state["heavy"]["blocked"][str(start)], T0 + 30 + 600, "the old level is blocked for BLOCK_S")
                    self.assertEqual(state["heavy"]["blocked"][str(want + 1)], T0 + 30 + 600, "and the step's top")
                else:
                    self.assertEqual(state["heavy"]["blocked"], {}, "nothing running: held, nothing blocked")
        with self.subTest("one tight reading holds"):
            self.path.unlink()
            self.feed(MAC_TIGHT, T0, T0, 2)
            self.assertEqual(self.heavy(), 2)

    def test_shop_defaults_unchanged(self):
        """Every new next_limit argument defaults to the shop's behaviour: full is limit - 1 (the quick slot), a lower
        is one step from the stored limit whatever runs."""
        state, why = shoplimit.next_limit({"limit": 4, "since": T0 - 5000, "why": "w", "at": T0 - 5000, "peak": 4,
                                           "blocked": {}, "bad_since": T0 - 30}, {**TIGHT, "at": T0}, T0, 8, 0)
        self.assertEqual((state["limit"], why, state["blocked"]), (3, "lowered to 3: free RAM 15% (under 20%)", {"4": T0 + 600}))

    def test_check_mac_exit_codes(self):
        """`shoplimit.py check-mac` exits 0 once this Mac's heavy limit moved (raised or lowered), else 75, reads no
        sessions record, and never writes the file."""
        cases = ((None, 75), ("{not json", 75), ('{"sessions": {"limit": 14, "peak": 14}, "heavy": {"limit": 2}}', 75),
                 ('{"heavy": {"limit": 3, "raised_at": 1000}}', 0), ('{"heavy": {"limit": 1, "lowered_at": 1000}}', 0),
                 ('{"sessions": {"limit": 5, "lowered_at": 1000}}', 75),
                 ('{"sessions": {"limit": 14, "raised_at": null}}', 75))
        for text, code in cases:
            with self.subTest(text=text):
                self.path.unlink(missing_ok=True)
                if text is not None:
                    self.path.write_text(text)
                    os.utime(self.path, ns=(1_000_000_000, 1_000_000_000))
                out = subprocess.run([sys.executable, str(SKILL / "shoplimit.py"), "check-mac"], capture_output=True, text=True,
                                     timeout=60, env={**os.environ, "SCRUM_REGISTRY": str(self.tmp / "projects.json")})
                self.assertEqual(out.returncode, code, out.stdout + out.stderr)
                self.assertIn("mac-limit.json", out.stdout)
                if text is None:
                    self.assertFalse(self.path.exists())
                else:
                    self.assertEqual((self.path.read_text(), self.path.stat().st_mtime_ns), (text, 1_000_000_000))

    def test_peak_running_from_good_readings_only(self):
        """Job 3398: peak_running is the most sessions (jobs, on a shop worker) seen on a fresh reading that is neither
        bad nor unread; it never goes down, and an unknown session count records nothing."""
        peaks = lambda path, key: json.loads(path.read_text()).get(key, {}).get("peak_running")
        mid = {**MAC_ROOM, "free_ram_pct": 25.0}
        for i, (values, n, want) in enumerate(((MAC_TIGHT, 9, None), ({**MAC_ROOM, "cpu_load_pct": None}, 9, None),
                                               (MAC_ROOM, None, None), (MAC_ROOM, 5, 5), (mid, 7, 7), (MAC_TIGHT, 12, 7), (MAC_ROOM, 2, 7))):
            with self.subTest("this Mac", step=i):
                shoplimit.update_mac(self.path, {**values, "at": T0 + i}, T0 + i, {"sessions": n, "heavy": 0})
                self.assertEqual(peaks(self.path, "sessions"), want)
        shoplimit.update_mac(self.path, {**MAC_ROOM, "at": T0 - 200}, T0 + 10, {"sessions": 13, "heavy": 0})
        self.assertEqual(peaks(self.path, "sessions"), 7, "a stale reading records nothing")
        shop_path = self.tmp / "shop-limit.json"
        for i, (values, n, want) in enumerate(((TIGHT, 4, None), (ROOM, 2, 2), (MID, 3, 3), (ROOM, 1, 3), (TIGHT, 5, 3))):
            with self.subTest("shop worker", step=i):
                shoplimit.update(shop_path, {"shopmac": {**values, "at": T0 + i}}, T0 + i, {"shopmac": 6}, {"shopmac": n})
                self.assertEqual(peaks(shop_path, "shopmac"), want)

    def test_check_reached_exit_codes(self):
        """`shoplimit.py check-reached` prints both peaks and exits 0 only when both passed, else 75; it writes nothing."""
        shop_path = self.tmp / "shop-limit.json"
        for mac, worker, n, m, code in ((None, None, 0, 0, 75), ("{not json", "[1]", 0, 0, 75),
                                        ('{"sessions": {"peak_running": 4}}', '{"shopmac": {"limit": 3, "peak_running": 3}}', 4, 3, 0),
                                        ('{"sessions": {"peak_running": 3}}', '{"shopmac": {"peak_running": 3}}', 3, 3, 75),
                                        ('{"sessions": {"peak_running": 4}}', '{"shopmac": {"peak": 6, "peak_running": 2}}', 4, 2, 75)):
            with self.subTest(mac=mac, worker=worker):
                for path, text in ((self.path, mac), (shop_path, worker)):
                    path.unlink(missing_ok=True)
                    if text is not None:
                        path.write_text(text)
                        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
                before = sorted(p.name for p in self.tmp.iterdir())
                out = subprocess.run([sys.executable, str(SKILL / "shoplimit.py"), "check-reached"], capture_output=True, text=True,
                                     timeout=60, env={**os.environ, "SCRUM_REGISTRY": str(self.tmp / "projects.json")})
                self.assertEqual((out.returncode, out.stdout), (code, f"main Mac: peak {n} sessions at once (need more than 3)\n"
                                                                      f"shopmac: peak {m} jobs at once (need more than 2)\n"))
                self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), before)
                for path, text in ((self.path, mac), (shop_path, worker)):
                    if text is not None:
                        self.assertEqual((path.read_text(), path.stat().st_mtime_ns), (text, 1_000_000_000))


if __name__ == "__main__":
    unittest.main()
