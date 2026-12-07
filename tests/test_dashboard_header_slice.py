"""The header alert tests run a slice of dashboard.html in node, which has no `document`: the slice must stop before
the page's top-level document.addEventListener calls (job 2169)."""
import unittest
from test_dashboard_checkout_alert import render


class HeaderSlice(unittest.TestCase):
    def test_alert_slice_runs_in_node(self):
        el = render([{"jobs": [], "checkoutAlert": "main is behind"}])
        self.assertEqual(el, {"innerHTML": "main is behind", "hidden": False})


if __name__ == "__main__":
    unittest.main()
