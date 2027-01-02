"""Job 3642: board.points_calendar, the points graph above the GitHub dialog's contributions, and GET
/api/points-calendar. Every board here is a temp project named by SCRUM_REGISTRY."""
import contextlib, io, json, os, tempfile, time, unittest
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

    def alias(self, name, target):
        """Register a symlink `name` to the project `target`."""
        os.symlink(self.base / target, self.base / name)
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

    def test_repo_registered_by_two_paths_counts_once(self):
        self.project("shop", [("101-a", "done", "2026-11-03", "fast")], ["- [x] [3] Alpha → 101-a"])
        self.alias("shop-link", "shop")
        self.assertEqual(len(board.projects()), 2)
        out = board.points_calendar(NOW)
        day = self.days(out)["2026-11-03"]
        self.assertEqual((day["count"], day["jobs"], out["total"]), (3, 1, 3))

    def test_scrum_repo_under_another_name_is_own(self):
        self.project("trevskills-scrum", [("201-a", "done", "2026-11-03", "fast")], ["- [x] [13] Own → 201-a"])
        self.repos.clear()  # registered by the symlink alone
        self.alias("tools", "trevskills-scrum")
        out = board.points_calendar(NOW)
        day = self.days(out)["2026-11-03"]
        self.assertEqual((day["own"], day["count"], day["jobs"], out["total"]), (13, 0, 0, 0))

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
        self.assertEqual(board.points_calendar(NOW), {"weeks": [], "total": 0, "first_pass_rate": None, "skipped": []})

    def test_unreadable_project_is_named_and_the_rest_still_counts(self):
        self.project("shop", [("101-a", "done", "2026-11-12", None)], ["- [x] [3] Alpha → 101-a"])
        self.project("torn", [], [])
        (self.base / "torn" / "scrum" / "board.json").write_text("{not json")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            out = board.points_calendar(NOW)
        self.assertEqual((out["total"], out["skipped"]), (3, ["torn"]))
        self.assertIn("points: skipped", err.getvalue())

    def test_jobs_with_no_id_junk_rows_and_future_stamps(self):
        self.project("shop", [("101-a", "done", "2026-11-18", None), ("102-b", "done", "2026-11-19", None)],
                     ["- [ ] [9] Open item"], rounds=[("102-b", 2)])
        path = self.base / "shop" / "scrum" / "board.json"
        jobs = json.loads(path.read_text())["jobs"]
        path.write_text(json.dumps({"jobs": ["junk", {"stage": "done", "updatedAt": noon("2026-11-17")}, *jobs]}))
        out = board.points_calendar(NOW)
        self.assertEqual(out["total"], 0)  # the unclaimed item's points belong to no job
        self.assertEqual(self.days(out)["2026-11-17"]["unsized"], 1)
        self.assertEqual(out["first_pass_rate"], 1.0)  # the job dated tomorrow is not in the last 7 days

    def test_only_round_number_folders_are_rounds(self):
        self.project("shop", [("101-a", "done", "2026-11-18", None)], [], rounds=[("101-a", 1)])
        job = self.base / "shop" / "scrum" / "jobs" / "101-a"
        (job / "round-old").mkdir()
        (job / "round-2").write_text("a file, not a round")
        self.assertEqual(board.points_calendar(NOW)["first_pass_rate"], 1.0)

    def test_days_across_a_daylight_saving_change(self):
        """America/Denver falls back on 2026-11-01 (25 h) and springs forward on 2027-03-14 (23 h)."""
        tzset = getattr(time, "tzset", lambda: None)  # this Python build may lack tzset
        self.addCleanup(tzset)  # runs after the env is restored
        env = mock.patch.dict(os.environ, TZ="America/Denver")
        env.start()
        self.addCleanup(env.stop)
        tzset()
        self.project("shop", [("101-a", "done", "2026-10-31", None), ("102-b", "done", "2026-11-02", None)],
                     ["- [x] [3] Alpha → 101-a", "- [x] [5] Beta → 102-b"])
        for end in ("2026-11-03T00:30:00", "2027-03-15T00:30:00"):
            out = board.points_calendar(datetime.fromisoformat(end).timestamp())
            dates = [d["date"] for w in out["weeks"] for d in w]
            self.assertEqual(len(dates), len(set(dates)))
            self.assertEqual(dates[-1], end[:10])
            self.assertEqual([len(w) for w in out["weeks"][:-1]], [7] * (len(out["weeks"]) - 1))
            self.assertEqual(self.days(out)["2026-10-31"]["count"], 3)
            self.assertEqual(self.days(out)["2026-11-02"]["count"], 5)

    def test_endpoint(self):
        with mock.patch.object(serve.board, "points_calendar", return_value={"weeks": [], "total": 7}):
            self.assertEqual(get("/api/points-calendar"), (200, {"weeks": [], "total": 7}))


if __name__ == "__main__":
    unittest.main()
