"""Job 3106: an urgent job only the main Mac can run says so on its card."""
import unittest

from test_dashboard_build_lock_wait import status

LINE = "Main Mac only: task jobs run only here. Starts when this Mac has room"


class MainOnlyLine(unittest.TestCase):
    BASE = {"stage": "spec", "play_queued": "2026-01-01T00:00:00Z", "mainOnly": "task jobs run only here",
            "updatedAt": "2026-01-01T00:00:00Z"}

    def test_status_line_shows_main_only(self):
        for held in ({}, {"ram_hold": "1.0 GB free"}, {"cpuHeldSecs": 120}, {"resumeRefusal": "waiting: CPU load"},
                     {"queued_launch": {"action": "start"}}):
            with self.subTest(held=held):
                self.assertEqual(status({**self.BASE, **held}), LINE)

    def test_other_states_keep_their_line(self):
        self.assertEqual(status({**self.BASE, "play_queued": None, "paused": True}), "Paused by you")
        self.assertEqual(status({**self.BASE, "waitingOn": {"ids": ["2-b"], "why": "not merged yet"}}),
                         "Waiting on 2-b (not merged yet)")
        self.assertEqual(status({**self.BASE, "stage": "done"}), "Done")
        self.assertEqual(status({**self.BASE, "stage": "aborted"}), "Aborted")


if __name__ == "__main__":
    unittest.main()
