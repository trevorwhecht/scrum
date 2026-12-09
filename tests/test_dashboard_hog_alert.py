"""board.hogAlert is machine-wide, so every board carries it; the alert line shows it once."""
import unittest
from test_dashboard_checkout_alert import render

HOG = "1-a wait for the CPU. Spotify Helper uses 110% of one core, quit it to start them."
class HogAlert(unittest.TestCase):
    def test_line_shows_once(self):
        el = render([{"hogAlert": HOG}, {"checkoutAlert": "9-x merged, not live.", "hogAlert": HOG}])
        self.assertEqual(el, {"innerHTML": HOG + "<br>9-x merged, not live.", "hidden": False})

    def test_mem_alert_shows_once_beside_hog(self):
        mem = "1-a wait for memory. Chrome uses 5.2 GB, quit it to start them."
        el = render([{"hogAlert": HOG, "memAlert": mem}, {"hogAlert": HOG, "memAlert": mem}])
        self.assertEqual(el, {"innerHTML": HOG + "<br>" + mem, "hidden": False})

    def test_boards_with_different_text_show_one_line_each(self):
        """Each board computes hogAlert and memAlert at its own poll, so the text differs; only the first board's shows."""
        el = render([{"hogAlert": "1-a wait for the CPU. A uses 110% of one core, quit it to start them.", "memAlert": "1-a wait for memory. Chrome uses 3.8 GB, quit it to start them."},
                     {"hogAlert": "1-a wait for the CPU. A uses 90% of one core, quit it to start them.", "memAlert": "1-a wait for memory. claude chats uses 3.6 GB, quit it to start them."}])
        self.assertEqual(el, {"innerHTML": "1-a wait for the CPU. A uses 110% of one core, quit it to start them.<br>"
                                           "1-a wait for memory. Chrome uses 3.8 GB, quit it to start them.", "hidden": False})
