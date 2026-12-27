"""Guard: a test that needs a machine-only call or tool must guard it, so it
cannot pass on one Mac and fail on another (jobs 3070 tzset, 3092 sips)."""
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SELF = Path(__file__).name
TZSET_GUARDS = ('hasattr(time, "tzset")', 'getattr(time, "tzset"')
MAC_TOOLS = ("/usr/bin/sips", "system_profiler")
SKIP_WORDS = ("skipUnless", "skipIf")


def problems(text):
    """Return the missing guards for one file's text."""
    found = []
    if "time.tzset()" in text and not any(g in text for g in TZSET_GUARDS):
        found.append('time.tzset() without hasattr(time, "tzset") or getattr(time, "tzset"')
    for tool in MAC_TOOLS:
        if tool in text and not any(w in text for w in SKIP_WORDS):
            found.append(f"{tool} without skipUnless or skipIf")
    return found


class MachineGuardTest(unittest.TestCase):
    def test_tzset_needs_a_guard(self):
        bare = "import time\ntime.tzset()\n"
        self.assertEqual(len(problems(bare)), 1)
        self.assertEqual(problems(bare + 'if hasattr(time, "tzset"): pass\n'), [])
        self.assertEqual(problems(bare + 'getattr(time, "tzset", None)\n'), [])
        self.assertEqual(problems('getattr(time, "tzset", lambda: None)()\n'), [])

    def test_mac_tools_need_a_skip(self):
        self.assertEqual(len(problems('run("/usr/bin/sips")')), 1)
        self.assertEqual(len(problems('run("system_profiler")')), 1)
        self.assertEqual(len(problems('run("system_profiler") /usr/bin/sips')), 2)
        for word in ("skipUnless", "skipIf"):
            self.assertEqual(problems(f'@unittest.{word}(x)\n/usr/bin/sips system_profiler'), [])

    def test_every_test_file_is_guarded(self):
        files = sorted(p for p in TESTS.glob("test_*.py") if p.name != SELF)
        names = [p.name for p in files]
        self.assertIn("test_mcp_bridge.py", names)
        self.assertIn("test_ink_label.py", names)
        bad = []
        for p in files:
            for m in problems(p.read_text(encoding="utf-8")):
                bad.append(f"{p.name}: {m}")
        self.assertEqual(bad, [], "unguarded machine-only tests:\n" + "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
