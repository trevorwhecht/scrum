"""Job 3582 repro: test_header_one_row_wide must not read the host's real API credit file.

DashboardMobile390BrowserTest's fixture budgets the 2300 px header for "API: type the balance" (no credit reading), but
serve.credit_dir() is Path.home()/.claude/trevskills-scrum and the fixture never patches it, so on a machine whose
api-credit.json holds a reading (Trevor's Mac since job 3536's monthly renewal) row 2 widens past the buttons and
#checksBtn wraps below the header row. This test puts such a file where the unpatched credit_dir() would find it (a
patch started before the fixture's setUp, as a real home folder would be) and runs the same test.
"""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

import test_dashboard_mobile_390_browser as mobile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"))

# Both Console API credits with a live reading: "API 6% · $187.50 left · expires Jan 24" and "API 20% · $160.00 left ...".
HOST_CREDIT = {"main": {"grant_usd": 200, "spent_usd": 12.5, "expires_at": "2099-01-24T18:51:00Z"},
               "owa": {"grant_usd": 200, "spent_usd": 40, "expires_at": "2099-01-24T18:51:00Z"}}

class HeaderWideHostCreditTest(unittest.TestCase):
    # The fixture's class is never bound at module level, so discovery does not run its tests a second time from here.
    CONTROLS = mobile.DashboardMobile390BrowserTest.CONTROLS
    browse = mobile.DashboardMobile390BrowserTest.browse
    buttons_row = mobile.DashboardMobile390BrowserTest.buttons_row
    rows_stacked = mobile.DashboardMobile390BrowserTest.rows_stacked

    def setUp(self):
        import serve  # noqa: E402
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        host = Path(tmp.name) / "host-credit"
        host.mkdir()
        (host / "api-credit.json").write_text(json.dumps(HOST_CREDIT))
        patcher = mock.patch.object(serve, "credit_dir", return_value=host)
        patcher.start()
        self.addCleanup(patcher.stop)
        mobile.DashboardMobile390BrowserTest.setUp(self)

    def test_header_one_row_wide_ignores_host_credit(self):
        mobile.DashboardMobile390BrowserTest.test_header_one_row_wide(self)


if __name__ == "__main__":
    unittest.main()
