"""Job 3255: reclaim_disk's stage 2 (serve.reclaim_regenerable, board.reclaim_node_cache) frees regenerable scrum files
until free disk reaches board.MIN_FREE_DISK_GB, never touching a live job's files."""
import fcntl, os, shutil, threading, unittest
from pathlib import Path
from unittest import mock

import test_serve  # module import only: unittest must not collect ReclaimDiskTest a second time from here


class DiskReclaimTest(unittest.TestCase):
    git = test_serve.ReclaimDiskTest.git
    wt = test_serve.ReclaimDiskTest.wt

    def setUp(self):
        test_serve.ReclaimDiskTest.setUp(self)
        self.cache = self.tmp / "cache"
        self.cache.mkdir()
        patches = [mock.patch.dict(os.environ, SCRUM_NODE_CACHE=str(self.cache)),
                   mock.patch.object(self.serve.board, "projects", return_value={"p": self.repo}),
                   mock.patch.object(self.serve.board, "session_alive_fn", return_value=lambda job: False),
                   mock.patch.object(self.serve, "install_is_npm", return_value=True),
                   mock.patch.object(self.serve, "files_open", return_value=False)]
        self.files_open = patches[-1]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def folder(self, path, size=1):
        path.mkdir(parents=True)
        (path / "f").write_text("x" * size)
        return path

    def key(self, project, name, age):
        path = self.folder(self.cache / project / name)
        os.utime(path, (1_000_000 - age, 1_000_000 - age))
        return path

    def free_after(self, fixtures, base=8.0):
        """A free-disk reading of base GB plus 1 GB for each fixture folder already deleted."""
        return lambda path: base + sum(not p.exists() for p in fixtures)

    def reading(self, fn):
        return mock.patch.object(self.serve.board, "free_disk_gb", side_effect=fn)

    def test_disk_reclaim_frees_to_floor(self):
        oldest, middle, newest = (self.key("p", "a", 300), self.key("p", "b", 200), self.key("p", "c", 100))
        parked = self.wt("parked")
        nm = self.folder(parked / "node_modules")
        jobs = [{"id": "1", "stage": "needs-human", "worktree": str(parked)}]
        with self.reading(self.free_after([oldest, middle, nm])):
            removed = self.serve.reclaim_regenerable(self.repo, jobs)
        self.assertEqual(removed, [str(oldest), str(middle)], "oldest cache key first, then stop at 10 GB")
        self.assertTrue(newest.is_dir(), "the newest key is kept")
        self.assertTrue(nm.is_dir(), "the floor was reached before the parked worktree")
        with self.reading(lambda path: 10.0), mock.patch.object(self.serve.board, "log_process") as log:
            self.assertEqual(self.serve.reclaim_regenerable(self.repo, jobs), [])
        log.assert_not_called()
        self.assertTrue(nm.is_dir(), "at the floor nothing extra goes")
        e2e = self.folder(parked / ".next-e2e-1")
        with self.reading(lambda path: 9.0):  # still short: the parked worktree's folders go
            self.assertEqual(self.serve.reclaim_regenerable(self.repo, jobs), [str(nm), str(e2e)])

    def test_disk_reclaim_keeps_live_job_files(self):
        def parked(name, **job):
            path = self.wt(name)
            return path, self.folder(path / "node_modules"), {"id": name, "stage": "needs-human", "worktree": str(path), **job}
        free_wt, free_nm, free_job = parked("free")
        _, queued_nm, queued_job = parked("queued", queued_launch={"action": "x"})
        _, running_nm, running_job = parked("running")
        running_job["stage"] = "running"
        alive_wt, alive_nm, alive_job = parked("alive")
        reinstall_wt, reinstall_nm, reinstall_job = parked("reinstall")
        open_wt, open_nm, open_job = parked("open")
        link_wt, _, link_job = parked("link")
        shutil.rmtree(link_wt / "node_modules")
        target = self.folder(self.tmp / "target")
        (link_wt / "node_modules").symlink_to(target)
        busy = self.key("busy", "a", 300)
        self.key("busy", "b", 100)
        idle = self.key("idle", "a", 300)
        self.key("idle", "b", 100)
        jobs = [free_job, queued_job, running_job, alive_job, reinstall_job, open_job, link_job]
        held = open(self.cache / "busy" / ".lock", "a")
        fcntl.flock(held, fcntl.LOCK_EX)
        self.addCleanup(held.close)
        alive_ids = {"alive"}
        with self.reading(lambda path: 1.0), \
                mock.patch.object(self.serve.board, "session_alive_fn", return_value=lambda job: job["id"] in alive_ids), \
                mock.patch.object(self.serve, "files_open", side_effect=lambda p: "open" in p.parts[-2:]), \
                mock.patch.object(self.serve, "REINSTALLING", {reinstall_wt.resolve()}), \
                mock.patch.object(self.serve, "running", side_effect=lambda project, jid: jid == "running"):
            removed = self.serve.reclaim_regenerable(self.repo, jobs)
        self.assertEqual(removed, [str(idle), str(free_nm)])
        for kept in (queued_nm, running_nm, alive_nm, reinstall_nm, open_nm, busy, target, link_wt / "node_modules"):
            self.assertTrue(kept.exists(), kept)

    def test_disk_reclaim_failure_rerun_and_single_flight(self):
        a, b = self.key("p", "a", 300), self.key("p", "b", 200)
        self.key("p", "c", 100)
        real = shutil.rmtree

        def rmtree(path, *args, **kw):
            if Path(path) == a:
                raise OSError("busy")
            return real(path, *args, **kw)
        with self.reading(lambda path: 1.0), mock.patch.object(shutil, "rmtree", side_effect=rmtree):
            self.assertEqual(self.serve.reclaim_regenerable(self.repo, []), [str(b)], "a failed delete is skipped")
        with self.reading(lambda path: None), mock.patch.object(self.serve.board, "log_process") as log:
            self.assertEqual(self.serve.reclaim_regenerable(self.repo, []), [], "unknown reading removes nothing")
        self.assertTrue(a.is_dir())
        with self.reading(lambda path: 1.0), mock.patch.object(self.serve.board, "log_process") as log:
            real_a = a
            shutil.rmtree(real_a)
            self.assertEqual(self.serve.reclaim_regenerable(self.repo, []), [])
        log.assert_not_called()  # a second pass with nothing left logs nothing
        started, release, calls = threading.Event(), threading.Event(), []

        def slow(repo, jobs, worktrees=0):
            calls.append(repo)
            started.set()
            release.wait(30)
            return []
        with self.reading(lambda path: 1.0), mock.patch.object(self.serve, "reclaim_regenerable", side_effect=slow):
            self.serve.reclaim_disk(self.repo, [])
            self.assertTrue(started.wait(30))
            self.serve.reclaim_disk(self.repo, [])  # returns at once while the first runs, and starts no second
            self.assertEqual(calls, [self.repo])
            release.set()
            for t in list(self.serve.RECLAIM_THREADS):
                t.join(30)
            self.assertFalse(self.serve.RECLAIM_LOCK.locked())

    def test_disk_reclaim_logs_what_it_freed(self):
        old = self.key("p", "a", 300)
        self.key("p", "b", 100)
        done = self.wt("done")
        jobs = [{"id": "1", "stage": "done", "worktree": str(done)}]

        def run():
            self.serve.reclaim_disk(self.repo, jobs)
            for t in list(self.serve.RECLAIM_THREADS):
                t.join(30)
        with self.reading(lambda path: 12.0 if not old.exists() else 4.0):
            _, lines = test_serve.processes_logged(run)
        self.assertEqual(lines, [{"process": "Disk reclaim", "result": "freed", "repo": str(self.repo), "removed": 1,
                                  "files": 1, "paths": [str(old)], "free_gb": 12.0}])
        self.assertFalse(done.exists())

    def test_disk_reclaim_lsof_scan_runs_outside_reinstall_lock(self):
        parked = self.wt("parked")
        nm = self.folder(parked / "node_modules")
        jobs = [{"id": "1", "stage": "needs-human", "worktree": str(parked)}]
        scanning, release, got = threading.Event(), threading.Event(), []

        def scan(path):
            scanning.set()
            release.wait(30)
            return False
        with self.reading(lambda path: 1.0), mock.patch.object(self.serve, "files_open", side_effect=scan):
            t = threading.Thread(target=lambda: self.serve.prune_worktrees(self.repo, jobs, enough=lambda: False, removed=[]))
            t.start()
            self.assertTrue(scanning.wait(30))
            free = self.serve.REINSTALL_LOCK.acquire(timeout=5)
            got.append(free)
            if free:
                self.serve.REINSTALLING.add(parked.resolve())  # a launch starts reinstalling here during the scan
                self.serve.REINSTALL_LOCK.release()
            self.addCleanup(self.serve.REINSTALLING.discard, parked.resolve())
            release.set()
            t.join(30)
        self.assertEqual(got, [True], "REINSTALL_LOCK is free while lsof scans")
        self.assertTrue(nm.is_dir(), "a launch that took the worktree during the scan keeps its node_modules")

    def test_files_open_counts_lsof_failure_as_open(self):
        def lsof(code, out="", err=""):
            return mock.patch.object(self.serve.subprocess, "run", return_value=mock.Mock(returncode=code, stdout=out, stderr=err))
        self.files_open.stop()
        cases = [((1, "", ""), False), ((0, "123\n", ""), True), ((2, "", ""), True), ((1, "", "lsof: status error\n"), True)]
        for args, want in cases:
            with lsof(*args):
                self.assertEqual(self.serve.files_open(self.tmp), want, args)
        self.files_open.start()


if __name__ == "__main__":
    unittest.main()
