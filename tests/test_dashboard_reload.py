import json, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"


def fn_body(text, name):
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 2]


class ReloadIfStaleTest(unittest.TestCase):
    """Job 1891: api/machine's dashboard_stamp makes an open tab reload itself once dashboard.html changes."""

    def run_cases(self, stamps, doc):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        script = (f"let reloads = 0; const location = {{reload() {{ reloads++; }}}}; const document = {json.dumps(doc)};\n"
                  "document.querySelector = s => s === 'dialog[open]' ? (document.dialog ? {} : null) : null;\n"
                  "document.querySelectorAll = () => document.fields;\n"
                  # job 2161: a field counts only once a trusted input event marked it with the text Trevor typed
                  "const typedText = new WeakMap(document.fields.filter(f => f.typed).map(f => [f, f.typed]));\n"
                  + fn_body(text, "pageBusy") + fn_body(text, "reloadIfStale")
                  + f"for (const s of {json.dumps(stamps)}) reloadIfStale(s);\nconsole.log(JSON.stringify(reloads));")
        return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)

    def test_reloads_only_when_the_stamp_changes_and_the_page_is_idle(self):
        idle = {"activeElement": {"tagName": "BODY"}, "dialog": False, "fields": []}
        self.assertEqual(self.run_cases([{"dashboard_stamp": "1-9"}, {"dashboard_stamp": "1-9"}, {}, None], idle), 0)
        self.assertEqual(self.run_cases([{"dashboard_stamp": "1-9"}, {"dashboard_stamp": "2-9"}], idle), 1)

    def test_waits_while_a_field_has_focus_or_typed_text_or_a_dialog_is_open(self):
        stamps = [{"dashboard_stamp": "1-9"}, {"dashboard_stamp": "2-9"}]
        for doc in ({"activeElement": {"tagName": "TEXTAREA"}, "dialog": False, "fields": []},
                    {"activeElement": {"tagName": "BODY"}, "dialog": True, "fields": []},
                    {"activeElement": {"tagName": "BODY"}, "dialog": False, "fields": [{"value": "12", "typed": "12"}]}):
            self.assertEqual(self.run_cases(stamps, doc), 0)

    def test_reloads_past_fields_the_page_filled_or_typed_text_since_cleared_or_replaced(self):
        stamps = [{"dashboard_stamp": "1-9"}, {"dashboard_stamp": "2-9"}]
        fields = [{"value": "100"}, {"value": "#000000"}, {"value": "2026-12-10T14:00"},  # volume, colour, free reset
                  {"value": "", "typed": ""}, {"value": "reformatted", "typed": "typed"}]
        self.assertEqual(self.run_cases(stamps, {"activeElement": {"tagName": "BODY"}, "dialog": False, "fields": fields}), 1)

    def test_poll_calls_it_with_the_machine_reading(self):
        self.assertIn("reloadIfStale(m)", DASHBOARD.read_text())


if __name__ == "__main__":
    unittest.main()
