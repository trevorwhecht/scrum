"""Job 3255: the watchdog reclaims disk whenever a repo's volume is under board.MIN_FREE_DISK_GB, also when a RAM, memory
pressure or swap gate refuses first, or when the tick has no session room left."""
import unittest
from unittest import mock

import test_serve  # module import only: unittest must not collect ReclaimDiskTest a second time from here


class DiskFloorReproTest(unittest.TestCase):
    setUp = test_serve.ReclaimDiskTest.setUp
    git = test_serve.ReclaimDiskTest.git
    tick = test_serve.ReclaimDiskTest.tick

    def test_disk_under_floor_reclaims_behind_other_gates(self):
        with mock.patch.object(self.serve.board, "free_disk_gb", return_value=2.0):
            reclaim, room, _, jobs = self.tick(["free RAM 14% (< 20%)"])
            self.assertEqual([c.args for c in reclaim.call_args_list], [(self.repo, jobs)], "RAM refuses first")
            reclaim, room, _, jobs = self.tick(["swap used 80.0% of RAM (> 50%)"])
            self.assertEqual(reclaim.call_count, 1, "swap refuses first")
        with mock.patch.object(self.serve.board, "free_disk_gb", return_value=2.0), \
                mock.patch.object(self.serve, "resume_budget", return_value=0):
            reclaim, room, _, jobs = self.tick([])
            self.assertEqual(reclaim.call_count, 1, "no session room left")
        with mock.patch.object(self.serve.board, "free_disk_gb", return_value=50.0):
            reclaim, room, _, jobs = self.tick(["free RAM 14% (< 20%)"])
            reclaim.assert_not_called()


if __name__ == "__main__":
    unittest.main()
