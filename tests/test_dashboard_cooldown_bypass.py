"""Job 2021: while cool down is on, serve.py refuses a start POST without {"cooldown_bypass": true}, so a chat's curl
starts nothing. dashboard.html's Run now, add (Now), Resume, Rework and Reopen calls send it, so Trevor's clicks still
start work. Each call's code is cut from dashboard.html and run in node with a stub post() that records the body."""
import json, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"


def node_run(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    if res.returncode:
        raise AssertionError(res.stderr)
    return json.loads(res.stdout)


class DashboardCooldownBypass(unittest.TestCase):
    def setUp(self):
        self.html = DASHBOARD.read_text()

    def cut(self, start, end):
        i = self.html.index(start)
        return self.html[i:self.html.index(end, i)]

    def test_job_action_bodies_carry_the_bypass(self):
        """The modal's action submit builds each POST body in one `const body = ...;` statement."""
        stmt = re.search(r"const body = act === \"approve\".*?;\n", self.cut('$("actions").addEventListener("submit"',
                                                                             "const out = await post("), re.S).group(0)
        script = ("const form = {note: {value: 'n'}, feedback: {value: 'f'}, requeue: {checked: false}, migrated: null};\n"
                  "const res = {};\nfor (const act of ['resume', 'rework', 'reopen', 'approve', 'pause']) {\n"
                  + stmt + "res[act] = body; }\nconsole.log(JSON.stringify(res));")
        res = node_run(script)
        self.assertEqual(res["resume"], {"manual": True, "cooldown_bypass": True})
        self.assertEqual(res["rework"], {"feedback": "f", "cooldown_bypass": True})
        self.assertEqual(res["reopen"], {"note": "n", "cooldown_bypass": True})
        self.assertEqual(res["approve"], {"migrated": False, "manual": True})  # job 3506: Trevor's click; not a start: no bypass
        self.assertEqual(res["pause"], {})

    def test_run_now_body_carries_the_bypass(self):
        call = self.cut('backlogCall(url => act === "run"', "\n});")
        script = ("const calls = []; const post = (url, body) => { calls.push([url, body]); return Promise.resolve(); };\n"
                  "const backlogCall = fn => fn('api/p/x/backlog'); const $ = () => ({close() {}});\n"
                  "const openIndexes = () => [0]; const act = 'run', index = 3;\n"
                  + call + ";\nconsole.log(JSON.stringify(calls));")
        self.assertEqual(node_run(script), [["api/p/x/backlog/run", {"index": 3, "cooldown_bypass": True}]])

    def test_add_now_body_carries_the_bypass(self):
        line = re.search(r"await post\(url, \{op: \"add\".*?\);", self.cut('$("blAdd").addEventListener("submit"',
                                                                         ".finally(")).group(0)
        script = ("const calls = []; const post = (url, body) => { calls.push(body); return Promise.resolve(); };\n"
                  "const form = {text: {value: 'Ship it'}};\n(async () => {\n"
                  "for (const [urgency, points] of [['now', ''], ['later', '2']]) { const url = 'u';\n"
                  + line + "\n}\nconsole.log(JSON.stringify(calls)); })();")
        self.assertEqual(node_run(script), [
            {"op": "add", "text": "Ship it", "urgency": "now", "cooldown_bypass": True},
            {"op": "add", "text": "Ship it", "urgency": "later", "points": 2}])


if __name__ == "__main__":
    unittest.main()
