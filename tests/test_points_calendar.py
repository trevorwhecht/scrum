"""Job 3642: board.points_calendar, the points graph above the GitHub dialog's contributions, and GET
/api/points-calendar. Every board here is a temp project named by SCRUM_REGISTRY."""
import json, os, tempfile, unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  its import-time env pins apply first
import serve
import board
from test_serve_github import get


def noon(day):
    return datetime.fromisoformat(f"{day}T12:00:00").astimezone().isoformat(timespec="seconds")


NOW = datetime.fromisoformat("2026-11-18T18:00:00").timestamp()  # a Wednesday


class PointsCalendarTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repos = []
        env = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(self.base / "projects.json"))
        env.start()
        self.addCleanup(env.stop)

    def project(self, name, jobs, backlog, rounds=()):
        """jobs: (id, stage, day, lane); rounds: (job id, highest round folder)."""
        root = self.base / name / "scrum"
        root.mkdir(parents=True)
        (root / "board.json").write_text(json.dumps({"jobs": [
            {"id": i, "stage": stage, "updatedAt": noon(day), **({"lane": lane} if lane else {})}
            for i, stage, day, lane in jobs]}))
        (root / "backlog.md").write_text("# Backlog\n" + "".join(f"{l}\n" for l in backlog))
        for job, top in rounds:
            for n in range(1, top + 1):
                (root / "jobs" / job / f"round-{n}").mkdir(parents=True)
        self.repos.append(str(self.base / name))
        (self.base / "projects.json").write_text(json.dumps(self.repos))

    def days(self, out):
        return {d["date"]: d for w in out["weeks"] for d in w}

    def test_day_counts_split_unsized_own_and_runall(self):
        self.project("shop", [("101-a", "done", "2026-11-03", "fast"), ("102-b", "done", "2026-11-03", None),
                              ("103-c", "done", "2026-11-03", "fast"), ("104-d", "done", "2026-11-03", "runall"),
                              ("105-e", "build", "2026-11-03", None), ("101-a", "done", "2026-11-03", "fast")],
                     ["- [x] [3] Alpha → 101-a", "- [x] [5] Beta → 101-a", "- [x] Gamma → 103-c",
                      "- [x] [40] Parent → 104-d", "- [x] [9] Open → 105-e"])
        self.project("trevskills-scrum", [("201-a", "done", "2026-11-03", "fast")], ["- [x] [13] Own → 201-a"])
        self.project("trevorhecht-skills", [("301-a", "done", "2026-11-03", "fast")], ["- [x] [2] Skill → 301-a"])
        out = board.points_calendar(NOW)
        self.assertEqual(self.days(out)["2026-11-03"],
                         {"date": "2026-11-03", "count": 8, "level": "FOURTH_QUARTILE", "jobs": 3, "unsized": 2,
                          "own": 15})
        self.assertEqual(out["total"], 8)

    def test_weeks_start_at_first_data_and_end_today(self):
        self.project("shop", [("101-a", "done", "2026-11-04", None)], ["- [x] [3] Alpha → 101-a"])
        out = board.points_calendar(NOW)
        self.assertEqual([[w[0]["date"], w[-1]["date"], len(w)] for w in out["weeks"]],
                         [["2026-11-01", "2026-11-07", 7], ["2026-11-08", "2026-11-14", 7],
                          ["2026-11-15", "2026-11-18", 4]])
        self.assertEqual(self.days(out)["2026-11-10"],
                         {"date": "2026-11-10", "count": 0, "level": "NONE", "jobs": 0, "unsized": 0, "own": 0})

    def test_levels_are_quartiles_of_the_days_with_points(self):
        pts = [("02", 1), ("03", 2), ("04", 3), ("05", 500)]
        self.project("shop", [(f"1{d}-a", "done", f"2026-11-{d}", None) for d, _ in pts],
                     [f"- [x] [{p}] Item {d} → 1{d}-a" for d, p in pts])
        days = self.days(board.points_calendar(NOW))
        self.assertEqual([days[f"2026-11-{d}"]["level"] for d, _ in pts],
                         ["FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"])

    def test_first_pass_rate_of_the_last_7_days(self):
        # the week is Nov 12-18: 101 one round, 102 two, 103 none; 104 is older, 105 a bigboy, 201 scrum's own
        self.project("shop", [("101-a", "done", "2026-11-12", "fast"), ("102-b", "done", "2026-11-18", None),
                              ("103-c", "done", "2026-11-15", "simple"), ("104-d", "done", "2026-11-11", None),
                              ("105-e", "done", "2026-11-15", "bigboy")], [],
                     rounds=[("101-a", 1), ("102-b", 2), ("104-d", 3), ("105-e", 2)])
        self.project("trevskills-scrum", [("201-a", "done", "2026-11-15", "fast")], [], rounds=[("201-a", 2)])
        self.assertEqual(board.points_calendar(NOW)["first_pass_rate"], 0.667)

    def test_no_done_jobs(self):
        self.project("shop", [("101-a", "build", "2026-11-12", None)], [])
        self.assertEqual(board.points_calendar(NOW), {"weeks": [], "total": 0, "first_pass_rate": None})

    def test_endpoint(self):
        with mock.patch.object(serve.board, "points_calendar", return_value={"weeks": [], "total": 7}):
            self.assertEqual(get("/api/points-calendar"), (200, {"weeks": [], "total": 7}))


if __name__ == "__main__":
    unittest.main()
