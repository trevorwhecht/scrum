"""Job 2185: jetsam.py reads macOS out-of-memory (JetsamEvent) reports, names the heavy step behind each, and
digest-start lists them under timing.md's `## Out of memory`."""
import json, os, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
os.environ["SCRUM_MUTE"] = "1"
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
import jetsam  # noqa: E402

PAGE = 16384  # this Mac's memoryStatus.pageSize


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc).timestamp()


def proc(name, rpages, coalition, age_s=0.0):
    """One `processes` entry of a report; `age` in 24 MHz ticks."""
    return {"name": name, "rpages": rpages, "coalition": coalition, "age": int(age_s * 24_000_000), "pid": 1}


class JetsamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.reports = self.dir / "reports"
        self.reports.mkdir()
        self.steps_log = self.dir / "machine" / "heavy-steps.log"
        self.steps_log.parent.mkdir()
        env = mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": str(self.reports),
                                           "SCRUM_HEAVY_STEPS_LOG": str(self.steps_log),
                                           "SCRUM_REGISTRY": str(self.dir / "machine" / "projects.json"),
                                           "SCRUM_PULSE": str(self.dir / "machine" / "pulse.log"),
                                           "SCRUM_FREE_RAM": "80"})
        env.start()
        self.addCleanup(env.stop)

    def report(self, name, date, procs, page=PAGE, body=None):
        """Write reports/JetsamEvent-<name>.ips: a one-line JSON header, then the JSON body."""
        header = json.dumps({"bug_type": "298", "timestamp": date, "os_version": "macOS 15.8.3 (24H241)"})
        if body is None:
            body = json.dumps({"date": date, "memoryStatus": {"pageSize": page}, "processes": procs}, indent=2)
        path = self.reports / f"JetsamEvent-{name}.ips"
        path.write_text(header + "\n" + body)
        return path

    def dec4(self, name="2026-12-04-171135"):
        """Shaped like the 2026-12-04 17:11 event: a 3.4 GB node, 290 s old, in a claude.exe coalition."""
        return self.report(name, "2026-12-04 17:11:35.14 -0800", [
            proc("claude.exe", 30000, 1020), proc("node", 208353, 1020, 290), proc("node", 100000, 7, 9),
            proc("Spotify", 1000, 3)])

    def assertEvent(self, got, at, name, gb, started, node_gb, scrum_node):
        self.assertEqual(sorted(got), ["at", "gb", "name", "node_gb", "scrum_node", "started"])
        self.assertEqual((got["name"], got["scrum_node"]), (name, scrum_node))
        for key, want in (("at", at), ("gb", gb), ("started", started), ("node_gb", node_gb)):
            self.assertAlmostEqual(got[key], want, places=4, msg=key)

    # --- criterion 1: events(since) ---
    def test_events_reads_largest_and_scrum_node(self):
        self.dec4("a")
        self.report("0", "2026-12-05 09:28:32.81 -0800", [
            proc("Spotify Helper (Renderer)", 273265, 9, 213828), proc("node", 50000, 1020), proc("claude.exe", 1000, 1020)])
        self.report("z", "2026-12-03 20:56:59.72 -0800", [
            proc("node", 1_000_000, 5, 31), proc("claude.exe", 2000, 6), proc("claude", 10, None)], page=4096)
        self.report("w", "2026-12-06 08:00:00 -0800", [proc("node", 9, None), proc("claude.exe", 1, None)])
        (self.reports / "Other-2026-12-04-171135.ips").write_text(self.dec4("copy").read_text())
        (self.reports / "JetsamEvent-copy.ips").unlink()
        dec3, dec4, dec5 = utc(2026, 12, 4, 4, 56, 59, 720000), utc(2026, 12, 5, 1, 11, 35, 140000), utc(2026, 12, 5, 17, 28, 32, 810000)
        dec6 = utc(2026, 12, 6, 16, 0, 0)
        got = jetsam.events()
        self.assertEqual(len(got), 4, got)  # one per JetsamEvent-*.ips, oldest first; Other-*.ips is not one
        self.assertEvent(got[0], dec3, "node", 4.096, dec3 - 31, 4.096, False)  # claude.exe sits in another coalition
        self.assertEvent(got[1], dec4, "node", 3.413655552, dec4 - 290, 5.052055552, True)
        self.assertEvent(got[2], dec5, "Spotify Helper (Renderer)", 4.47717376, dec5 - 213828, 0.8192, False)
        self.assertEvent(got[3], dec6, "node", 0.000147456, dec6, 0.000147456, False)  # no coalition: never a match
        self.assertEqual([e["at"] for e in jetsam.events(dec4)], [dec4, dec5, dec6])  # at or after since
        self.assertEqual([e["at"] for e in jetsam.events(dec4 + 0.01)], [dec5, dec6])
        self.assertEqual(jetsam.events(dec6 + 1), [])

    def test_events_skips_bad_reports(self):
        good = self.dec4()
        text = good.read_text()
        self.report("truncated", "", [], body=text.split("\n", 1)[1][:400])
        self.report("notjson", "", [], body="this is not json")
        self.report("list", "", [], body="[1, 2]")
        self.report("noprocs", "2026-12-04 17:11:35.14 -0800", [], body=json.dumps(
            {"date": "2026-12-04 17:11:35.14 -0800", "memoryStatus": {"pageSize": PAGE}}))
        self.report("emptyprocs", "2026-12-04 17:11:35.14 -0800", [])
        self.report("strprocs", "2026-12-04 17:11:35.14 -0800", [], body=json.dumps(
            {"date": "2026-12-04 17:11:35.14 -0800", "memoryStatus": {"pageSize": PAGE}, "processes": "node"}))
        self.report("baddate", "yesterday", [proc("node", 5, 1)])
        self.report("nopage", "2026-12-04 17:11:35.14 -0800", [], body=json.dumps(
            {"date": "2026-12-04 17:11:35.14 -0800", "memoryStatus": "x", "processes": [proc("node", 5, 1)]}))
        (self.reports / "JetsamEvent-headeronly.ips").write_text('{"bug_type":"298"}')
        (self.reports / "JetsamEvent-dir.ips").mkdir()  # unreadable: a folder
        (self.reports / "JetsamEvent-gone.ips").symlink_to(self.dir / "missing.ips")  # unreadable: a broken link
        self.report("oddprocs", "2026-12-05 00:00:00.5 +0000", [], body=json.dumps(
            {"date": "2026-12-05 00:00:00.5 +0000", "memoryStatus": {"pageSize": PAGE},
             "processes": ["junk", {"name": "node", "rpages": "many", "coalition": 1}, proc("Finder", 10, 2)]}))
        got = jetsam.events()
        self.assertEqual([(e["name"], e["at"]) for e in got], [("Finder", utc(2026, 12, 5, 0, 0, 0, 500000)),
                                                               ("node", utc(2026, 12, 5, 1, 11, 35, 140000))])
        self.assertAlmostEqual(got[0]["gb"], 0.00016384, places=10)
        self.assertEqual(got[0]["node_gb"], 0)  # a non-number rpages counts as 0 pages, so Finder is the largest
        with mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": str(self.dir / "no-such-folder")}):
            self.assertEqual(jetsam.events(), [])
        self.assertEqual(jetsam.reports_dir(), self.reports)
        with mock.patch.dict(os.environ, {"SCRUM_JETSAM_DIR": ""}):
            self.assertEqual(jetsam.reports_dir(), Path("/Library/Logs/DiagnosticReports"))
            self.assertEqual(jetsam.events(), [], "under unittest with no SCRUM_JETSAM_DIR no real report is read")


if __name__ == "__main__":
    unittest.main()
