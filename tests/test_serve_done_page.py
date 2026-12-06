"""GET /p/<p>/board.json?active=1 (the dashboard poll's small board) and GET /api/done (Done column pages), job 2090."""
import json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real registry
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_NET_UP"] = "1"
os.environ.setdefault("SCRUM_PS", os.devnull)
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
import serve  # noqa: E402

board = serve.board

ROADMAP = ("ROADMAP: Plan\n\n## P1 Base\n- [x] S1 standard 010-old: Old step\n"
           "- [~] S2 standard 006-step: Current step\n- [ ] S3 standard: Next step\n")


def at(minute):
    return f"2026-12-06T10:{minute:02d}:00Z"


# Project a: an active BigBoy parent with a done and a building kid, a finished roadmap step job, and plain finished jobs.
A_JOBS = [
    {"id": "001-parent", "title": "Parent", "stage": "running", "lane": "bigboy", "children": ["002-kid", "003-kid"], "updatedAt": at(1)},
    {"id": "002-kid", "title": "Kid done", "stage": "done", "parent": "001-parent", "updatedAt": at(2)},
    {"id": "003-kid", "title": "Kid build", "stage": "build", "parent": "001-parent", "updatedAt": at(3)},
    {"id": "004-fast", "title": "Fast done", "stage": "done", "lane": "fast", "updatedAt": at(4)},
    {"id": "005-abort", "title": "Aborted", "stage": "aborted", "updatedAt": at(5)},
    {"id": "006-step", "title": "Roadmap step", "stage": "done", "updatedAt": at(6)},
    {"id": "007-spec", "title": "Spec", "stage": "spec", "updatedAt": at(7)},
    {"id": "010-old", "title": "Old step", "stage": "done", "updatedAt": at(0)},
]
# Project b: a finished parent whose finished kids are older than it, plus plain done jobs, one tying a's 004 on updatedAt.
B_JOBS = [
    {"id": "020-dad", "title": "Done parent", "stage": "done", "lane": "bigboy", "children": ["021-son", "022-son"], "updatedAt": at(30)},
    {"id": "021-son", "title": "Son 1", "stage": "done", "parent": "020-dad", "updatedAt": at(10)},
    {"id": "022-son", "title": "Son 2", "stage": "aborted", "parent": "020-dad", "updatedAt": at(11)},
    {"id": "023-tie", "title": "Tie", "stage": "done", "updatedAt": at(4)},
    {"id": "024-live", "title": "Live", "stage": "review", "updatedAt": at(40)},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repos = {}
        for name, jobs, extra in (("a", A_JOBS, {"checkoutAlert": None, "hogAlert": "hog", "e2eFull": {"result": "pass"}}),
                                  ("b", B_JOBS, {})):
            repo = Path(self.tmp.name) / name
            (repo / "scrum" / "jobs").mkdir(parents=True)
            (repo / "scrum" / "board.json").write_text(json.dumps({"jobs": jobs, **extra}))
            self.repos[name] = repo
        (self.repos["a"] / "scrum" / "roadmap.md").write_text(ROADMAP)
        serve.BOARD_ACTIVITY_CACHE.clear()
        self.addCleanup(serve.BOARD_ACTIVITY_CACHE.clear)
        # board_with_activity's per-job work is not under test: the board as written, as a fresh dict per call.
        fake = lambda root, project: json.loads((Path(root) / "board.json").read_text())
        for patch in (mock.patch.object(board, "projects", return_value=self.repos),
                      mock.patch.object(serve, "board_with_activity", side_effect=fake),
                      mock.patch.object(serve, "record_outcomes", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = serve.make_server(0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        url = f"http://127.0.0.1:{self.server.server_address[1]}{path}"
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")


class ActiveBoardTest(Base):
    def test_active_drops_finished_keeps_kids_and_roadmap_step(self):
        code, got = self.get("/p/a/board.json?active=1")
        self.assertEqual(code, 200)
        self.assertEqual([j["id"] for j in got["jobs"]], ["001-parent", "002-kid", "003-kid", "006-step", "007-spec"])
        self.assertEqual(got["doneCount"], 5)
        self.assertEqual(got["doneByLane"], {"standard": 4, "fast": 1})
        self.assertEqual((got["checkoutAlert"], got["hogAlert"], got["e2eFull"]), (None, "hog", {"result": "pass"}))
        code, got = self.get("/p/b/board.json?active=1")
        self.assertEqual([j["id"] for j in got["jobs"]], ["024-live"])
        self.assertEqual((got["doneCount"], got["doneByLane"]), (4, {"bigboy": 1, "standard": 3}))

    def test_plain_board_json_unchanged(self):
        code, got = self.get("/p/a/board.json")
        self.assertEqual(code, 200)
        self.assertEqual(got, {"jobs": A_JOBS, "checkoutAlert": None, "hogAlert": "hog", "e2eFull": {"result": "pass"}})
        self.assertEqual(self.get("/p/a/board.json?active=0")[1], got)


class DonePageTest(Base):
    def rows(self, got):
        return [j["key"] for j in got["jobs"] if not j.get("kid")]

    def test_pages_newest_first_without_gaps(self):
        newest = ["b/020-dad", "b/022-son", "b/021-son", "a/006-step", "a/005-abort", "b/023-tie", "a/004-fast",
                  "a/002-kid", "a/010-old"]
        code, got = self.get("/api/done?limit=4")
        self.assertEqual(code, 200)
        self.assertEqual(self.rows(got), newest[:4])
        self.assertEqual((got["more"], got["next"]), (True, f"{at(6)}|a/006-step"))
        first = next(j for j in got["jobs"] if j["key"] == "a/006-step")
        self.assertEqual((first["project"], first["id"], first["title"]), ("a", "006-step", "Roadmap step"))
        seen = self.rows(got)
        while got["more"]:
            code, got = self.get("/api/done?limit=4&before=" + urllib.request.quote(got["next"]))
            self.assertEqual(code, 200)
            seen += self.rows(got)
        self.assertEqual(seen, newest)
        self.assertIsNone(got["next"])

    def test_children_of_page_parents(self):
        code, got = self.get("/api/done?limit=1")
        self.assertEqual(self.rows(got), ["b/020-dad"])
        kids = [(j["key"], j["kid"]) for j in got["jobs"] if j.get("kid")]
        self.assertEqual(kids, [("b/021-son", True), ("b/022-son", True)])
        self.assertEqual((got["more"], got["next"]), (True, f"{at(30)}|b/020-dad"))
        # A kid already on the page as a main row is not repeated.
        code, got = self.get("/api/done?limit=3")
        self.assertEqual([j["key"] for j in got["jobs"]], ["b/020-dad", "b/022-son", "b/021-son"])
        self.assertFalse(any(j.get("kid") for j in got["jobs"]))

    def test_project_and_lane_filters(self):
        code, got = self.get("/api/done?limit=10&project=a")
        self.assertEqual(self.rows(got), ["a/006-step", "a/005-abort", "a/004-fast", "a/002-kid", "a/010-old"])
        self.assertEqual((got["more"], got["next"]), (False, None))
        code, got = self.get("/api/done?limit=10&lane=bigboy")
        self.assertEqual(self.rows(got), ["b/020-dad"])
        code, got = self.get("/api/done?limit=10&lane=standard&project=b")
        self.assertEqual(self.rows(got), ["b/022-son", "b/021-son", "b/023-tie"])
        code, got = self.get("/api/done?limit=10&lane=fast")
        self.assertEqual(self.rows(got), ["a/004-fast"])

    def test_ids_lookup(self):
        code, got = self.get("/api/done?project=a&ids=010-old,005-abort,007-spec,nope&limit=1&before=x")
        self.assertEqual(code, 200)
        self.assertEqual(sorted(j["key"] for j in got["jobs"]), ["a/005-abort", "a/010-old"])
        self.assertEqual((got["more"], got["next"]), (False, None))
        self.assertEqual(self.get("/api/done?ids=010-old")[0], 400, "ids needs a project")

    def test_bad_limit_and_cursor_400(self):
        for q in ("limit=0", "limit=101", "limit=x", "limit=1.5", "limit=-3", "limit=10&before=nopipe", "limit=10&before=%7C"):
            with self.subTest(q=q):
                code, got = self.get("/api/done?" + q)
                self.assertEqual(code, 400)
                self.assertIn("error", got)
        self.assertEqual(self.get("/api/done?limit=100")[0], 200)
        self.assertEqual(self.get("/api/done?project=zz")[0], 404)
        # An unreadable board is skipped, never a 500.
        (self.repos["a"] / "scrum" / "board.json").write_text("{not json")
        code, got = self.get("/api/done?limit=10")
        self.assertEqual(code, 200)
        self.assertEqual(self.rows(got), ["b/020-dad", "b/022-son", "b/021-son", "b/023-tie"])


if __name__ == "__main__":
    unittest.main()
