"""Job 2167: serve.py GET /api/github reads the gh-logged-in account's contribution calendar with one
`gh api graphql` call, caches it for GITHUB_TTL seconds under GITHUB_LOCK, and returns {"error": ...} (uncached)
when gh fails. Every gh call is a fake serve.gh_json: no test reaches gh."""
import threading, unittest
from pathlib import Path
from unittest import mock

import test_serve  # noqa: F401  its import-time env pins (SCRUM_IDLE_CLEANUP=0, SCRUM_PS, ...) apply first
import serve

ERROR = "Couldn't read GitHub contributions: gh failed or is not logged in"


def day(date, count, level):
    return {"date": date, "contributionCount": count, "contributionLevel": level, "weekday": 0}


REPLY = {"data": {"viewer": {"contributionsCollection": {"contributionCalendar": {
    "totalContributions": 545,
    "weeks": [
        {"contributionDays": [day("2026-11-30", 0, "NONE"), day("2026-12-01", 1, "FIRST_QUARTILE"),
                              day("2026-12-02", 4, "SECOND_QUARTILE"), day("2026-12-03", 6, "THIRD_QUARTILE"),
                              day("2026-12-04", 2, "FIRST_QUARTILE")]},
        {"contributionDays": [day("2026-12-06", 532, "FOURTH_QUARTILE"), day("2026-12-07", 0, "NONE")]},
    ]}}}}}

PARSED = {"total": 545, "weeks": [
    [{"date": "2026-11-30", "count": 0, "level": "NONE"}, {"date": "2026-12-01", "count": 1, "level": "FIRST_QUARTILE"},
     {"date": "2026-12-02", "count": 4, "level": "SECOND_QUARTILE"},
     {"date": "2026-12-03", "count": 6, "level": "THIRD_QUARTILE"},
     {"date": "2026-12-04", "count": 2, "level": "FIRST_QUARTILE"}],
    [{"date": "2026-12-06", "count": 532, "level": "FOURTH_QUARTILE"}, {"date": "2026-12-07", "count": 0, "level": "NONE"}],
]}


class FakeHandler:
    """Just enough of serve.Handler for do_GET: a path, a local Host header and a captured send_json."""
    def __init__(self, path):
        self.path, self.headers, self.sent = path, {"Host": "localhost:8765"}, []

    def local_host(self):
        return True

    def send_json(self, code, obj):
        self.sent.append((code, obj))


def get(path="/api/github"):
    h = FakeHandler(path)
    serve.Handler.do_GET(h)
    return h.sent[-1]


class GithubContributionsTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict("os.environ", SCRUM_GITHUB="1")  # under unittest gh runs only with SCRUM_GITHUB=1
        env.start()
        self.addCleanup(env.stop)
        serve.GITHUB_CACHE.clear()
        self.addCleanup(serve.GITHUB_CACHE.clear)
        self.calls = []

    def fake(self, *replies):
        replies = list(replies)

        def gh_json(repo, *args):
            self.calls.append((repo, args))
            return replies.pop(0) if len(replies) > 1 else replies[0]
        return mock.patch.object(serve, "gh_json", gh_json)

    def test_parses_calendar(self):
        with self.fake(REPLY), mock.patch.object(serve.time, "time", return_value=1765000000.5):
            code, body = get()
        self.assertEqual(code, 200)
        self.assertEqual(body, {**PARSED, "at": 1765000000.5})
        self.assertEqual(len(self.calls), 1)
        repo, args = self.calls[0]
        self.assertEqual(repo, Path.home())
        self.assertEqual(args[:4], ("api", "graphql", "-f", "query=" + serve.GITHUB_QUERY))
        self.assertEqual(len(args), 4)
        for word in ("viewer", "contributionsCollection", "contributionCalendar", "totalContributions",
                     "contributionCount", "contributionLevel", "date"):
            self.assertIn(word, serve.GITHUB_QUERY)

    def test_cached_one_hour(self):
        self.assertEqual(serve.GITHUB_TTL, 3600)
        self.assertIsInstance(serve.GITHUB_LOCK, type(threading.Lock()))
        clock = [1000.0]
        with self.fake(REPLY), mock.patch.object(serve.time, "monotonic", side_effect=lambda: clock[0]):
            first = get()
            clock[0] = 1000.0 + 3599
            second = get()
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(second, first)
            clock[0] = 1000.0 + 3601
            get()
            self.assertEqual(len(self.calls), 2)

    def test_lock_held_over_gh_call(self):
        """The cache read, the gh call and the cache write are one step under GITHUB_LOCK."""
        held = []

        def gh_json(repo, *args):
            held.append(serve.GITHUB_LOCK.locked())
            return REPLY
        with mock.patch.object(serve, "gh_json", gh_json):
            serve.github_contributions()
        self.assertEqual(held, [True])

    def test_gh_failure_not_cached(self):
        with self.fake(None, {"data": {}}, {"data": {"viewer": None}}):
            self.assertEqual(get(), (200, {"error": ERROR}))
            self.assertEqual(get(), (200, {"error": ERROR}))
            self.assertEqual(get(), (200, {"error": ERROR}))
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(serve.GITHUB_CACHE, {})
        with self.fake(REPLY):
            code, body = get()
        self.assertEqual((code, body["total"]), (200, 545))

    def test_no_gh_under_unittest_without_flag(self):
        """A dashboard browser test's serve.py never runs the real gh: under unittest it needs SCRUM_GITHUB=1."""
        with self.fake(REPLY), mock.patch.dict("os.environ", SCRUM_GITHUB=""):
            self.assertEqual(get(), (200, {"error": ERROR}))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
