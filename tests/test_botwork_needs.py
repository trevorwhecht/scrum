"""botwork_needs.py: each botwork Mac's Needs you jobs over one read-only ssh call. ssh is a fake in a temp folder
(SCRUM_BOTWORK_BIN) that answers from <host>.out / .rc / .err files; nothing reaches a real Mac."""
import json, os, shutil, sys, tempfile, time, unittest, unittest.mock  # noqa: E401
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import botwork_needs  # noqa: E402

NOW = 1_800_000_000.0

FAKE_SSH = r"""
import json, os, sys, time
d = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
host = args[args.index("--") + 1]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(args) + "\n")
def get(name, default=""):
    p = os.path.join(d, host + "." + name)
    return open(p).read() if os.path.exists(p) else default
if get("barrier"):  # wait until every host's fake has started: proves the Macs are read at once
    open(os.path.join(d, host + ".started"), "w").close()
    end = time.time() + 300
    while len([n for n in os.listdir(d) if n.endswith(".started")]) < int(get("barrier")):
        if time.time() >= end:
            sys.exit(3)  # the other Macs were never asked while this one was: the reads are not parallel
        time.sleep(0.05)
if get("sleep"):
    time.sleep(float(get("sleep")))
sys.stdout.write(get("out"))
sys.stderr.write(get("err"))
sys.exit(int(get("rc", "0") or 0))
"""


def job(project, name, mtime, title="# A job", needs="Needs: a pick"):
    out = f"JOB\t{project}\t{name}\t{int(mtime)}\n"
    if title is not None:
        out += f"TITLE\t{title}\n"
    out += f"NEEDS\t{needs or ''}\n"
    return out


class BotworkNeedsTest(unittest.TestCase):
    def setUp(self):
        self.bin = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.bin, True)
        (self.bin / "fake_ssh.py").write_text(FAKE_SSH)
        ssh = self.bin / "ssh"
        ssh.write_text(f"#!/bin/sh\nexec {sys.executable} {self.bin / 'fake_ssh.py'} \"$@\"\n")
        ssh.chmod(0o755)
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        env = {"SCRUM_BOTWORK_BIN": str(self.bin), "HOME": str(self.home)}
        p = unittest.mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("SCRUM_BOTWORK_HOSTS", None)
        t = unittest.mock.patch("botwork_needs.time.time", return_value=NOW)
        t.start()
        self.addCleanup(t.stop)
        # A fake ssh that starts slowly on a loaded machine must not read as "asleep or not reachable".
        timeout = unittest.mock.patch.object(botwork_needs, "MAC_TIMEOUT", 600)
        timeout.start()
        self.addCleanup(timeout.stop)

    def say(self, host, out="", rc=0, err="", **extra):
        for k, v in {"out": out, "rc": str(rc), "err": err, **extra}.items():
            (self.bin / f"{host}.{k}").write_text(str(v))

    def calls(self):
        p = self.bin / "calls.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_lists_needs_human_jobs_per_person(self):
        self.say("chang", job("ink", "a.md", NOW - 5 * 60, "# Reorder ink", "Needs: pick a tub")
                 + job("shop", "b.md", NOW - 3 * 3600, "# Price list", "Needs: approve the price")
                 + job("shop", "c.md", NOW - 3 * 86400, "# Old one", "Needs: a photo"))
        self.say("weslee", "")
        self.say("korbin", job("web", "d.md", NOW - 3600, "# Fix page", "Needs: which logo"))
        self.assertEqual(botwork_needs.needs(), "\n".join([
            "Chang: 3 waiting.",
            "ink, Reorder ink. Needs: pick a tub. Waited 5 minutes.",
            "shop, Price list. Needs: approve the price. Waited 3 hours.",
            "shop, Old one. Needs: a photo. Waited 3 days.",
            "Weslee: nothing waiting.",
            "Korbin: 1 waiting.",
            "web, Fix page. Needs: which logo. Waited 1 hour.",
        ]))

    def test_other_statuses_skipped(self):
        # The status test lives in the remote script: run it over real job files with sh and read what it prints.
        import subprocess
        root = self.home / "ClaudeProjects" / "proj" / "jobs"
        root.mkdir(parents=True)
        for name, status in [("a", "Needs you"), ("b", "build"), ("c", "done"), ("d", "working"), ("e", "NEEDS-human")]:
            (root / f"{name}.md").write_text(f"# Job {name}\nStatus: {status}\nNeeds: ask {name}\n")
        r = subprocess.run(["/bin/sh", "-c", botwork_needs._script()], capture_output=True, text=True,
                           env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(r.returncode, 0, r.stderr)
        jobs = botwork_needs._parse(r.stdout, time.time())
        self.assertEqual(sorted((j["file"], j["title"], j["needs"]) for j in jobs),
                         [("a.md", "Job a", "ask a"), ("e.md", "Job e", "ask e")])
        self.assertEqual({j["project"] for j in jobs}, {"proj"})
        # and the answer never lists a job the fake Mac did not print
        self.say("chang", job("proj", "a.md", NOW - 60, "# Job a", "Needs: ask a"))
        self.say("weslee")
        self.say("korbin")
        self.assertNotIn("Job b", botwork_needs.needs())

    def test_unreachable_mac_named_others_still_listed(self):
        self.say("chang", "", rc=255, err="ssh: connect to host chang port 22: Operation timed out")
        self.say("weslee", job("p", "a.md", NOW - 120, "# Thing", "Needs: yes or no"))
        self.say("korbin", "", rc=255, err="Could not resolve hostname korbin")
        self.assertEqual(botwork_needs.needs(), "\n".join([
            "Chang: asleep or not reachable.", "Weslee: 1 waiting.", "p, Thing. Needs: yes or no. Waited 2 minutes.",
            "Korbin: asleep or not reachable."]))

    def test_timeout_kills_ssh_and_says_asleep(self):
        # Chang's sleep outlasts every timeout tried, so only it must time out; the timeout doubles until a loaded
        # machine has started the other two fakes in time.
        self.say("chang", "", sleep=3600)
        self.say("weslee", job("p", "a.md", NOW - 120))
        self.say("korbin")
        timeout, t0 = 15, time.monotonic()
        while True:
            with unittest.mock.patch.object(botwork_needs, "MAC_TIMEOUT", timeout):
                out = botwork_needs.needs()
            answered = "Weslee: 1 waiting." in out and "Korbin: nothing waiting." in out
            if answered or time.monotonic() - t0 >= 600:
                break
            timeout *= 2
        self.assertLess(time.monotonic() - t0, 1800)  # under Chang's sleep, so its ssh was killed
        self.assertEqual(out.splitlines()[0], "Chang: asleep or not reachable.")
        self.assertIn("Weslee: 1 waiting.", out)
        self.assertIn("Korbin: nothing waiting.", out)

    def test_shell_failure_named(self):
        self.say("chang", "", rc=2, err="warning\nsh: stat: broken")
        self.say("weslee")
        self.say("korbin")
        self.assertEqual(botwork_needs.needs().splitlines(),
                         ["Chang: could not read (sh: stat: broken).", "Weslee: nothing waiting.", "Korbin: nothing waiting."])

    def test_script_is_read_only(self):
        self.say("chang")
        self.say("weslee")
        self.say("korbin")
        botwork_needs.needs()
        calls = self.calls()
        self.assertEqual(len(calls), 3)
        for args in calls:
            self.assertEqual(args[:5], ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "--"])
            self.assertEqual(len(args), 7)  # options, --, host, one script argument
            self.assertTrue(args[6].startswith("/bin/sh -c "))
        script = botwork_needs._script()
        import re
        for bad in [r"\brm\b", r"\bmv\b", r"\btouch\b", r"\bcp\b", r"\bclaude\b", r"curl", r"POST", r"\btee\b", r"\bsed -i",
                    r"\bdd\b", r"\bchmod\b"]:
            self.assertIsNone(re.search(bad, script), bad)
        self.assertNotRegex(script, r">(?!/dev/null)")  # no redirect to a file
        self.assertNotIn("<<", script)

    def test_remote_text_never_reaches_a_command(self):
        evil = "$(touch HACKED); `touch HACKED2`; rm -rf ~"
        self.say("chang", job("p; touch HACKED3", "a.md", NOW - 60, "# " + evil, "Needs: " + evil))
        self.say("weslee")
        self.say("korbin")
        with unittest.mock.patch("subprocess.Popen", wraps=__import__("subprocess").Popen) as popen:
            out = botwork_needs.needs()
        self.assertIn(evil, out)
        for c in popen.call_args_list:
            self.assertEqual(Path(c.args[0][0]).name, "ssh")
        self.assertEqual(len(popen.call_args_list), 3)
        self.assertEqual(len(self.calls()), 3)  # no second ssh, nothing else spawned from the text
        self.assertFalse(list(Path(os.getcwd()).glob("HACKED*")))

    def test_person_filter_and_unknown_person(self):
        self.say("chang", job("p", "a.md", NOW - 60))
        self.say("weslee")
        self.say("korbin")
        out = botwork_needs.needs("WESLEE")
        self.assertEqual(out, "Weslee: nothing waiting.")
        self.assertEqual(len(self.calls()), 1)
        os.remove(self.bin / "calls.log")
        with self.assertRaises(botwork_needs.BotworkError) as cm:
            botwork_needs.needs("Pat")
        self.assertEqual(str(cm.exception), "No botwork person 'Pat'. Known: Chang, Weslee, Korbin.")
        self.assertEqual(self.calls(), [])

    def test_hosts_file_env_and_default(self):
        self.assertEqual(botwork_needs.hosts(), ["chang", "weslee", "korbin"])  # no file
        f = self.home / ".claude" / "trevskills-scrum" / "botwork-hosts.txt"
        f.parent.mkdir(parents=True)
        f.write_text("")
        self.assertEqual(botwork_needs.hosts(), ["chang", "weslee", "korbin"])  # empty file
        f.write_text("# friends\n\nPat\nsam  # new\n   \n")
        self.assertEqual(botwork_needs.hosts(), ["pat", "sam"])
        os.environ["SCRUM_BOTWORK_HOSTS"] = "lee  jo"
        self.assertEqual(botwork_needs.hosts(), ["lee", "jo"])

    def test_bad_host_entry_skipped(self):
        os.environ["SCRUM_BOTWORK_HOSTS"] = "-oProxyCommand=x chang a;b"
        self.assertEqual(botwork_needs.hosts(), ["chang"])
        self.say("chang")
        botwork_needs.needs()
        self.assertEqual([c[6 - 1] for c in self.calls()], ["chang"])
        os.environ["SCRUM_BOTWORK_HOSTS"] = "-oProxyCommand=x"
        self.assertEqual(botwork_needs.hosts(), ["chang", "weslee", "korbin"])

    def test_missing_title_needs_and_long_text(self):
        long = "x" * 301
        self.say("chang", job("p", "notitle.md", NOW - 60, None, "Needs:")
                 + job("p", "long.md", NOW - 60, "# " + long, "Needs: " + long))
        self.say("weslee")
        self.say("korbin")
        lines = botwork_needs.needs().splitlines()
        self.assertEqual(lines[1], "p, notitle.md. Needs: no ask written. Waited 1 minute.")
        cut = "x" * 300 + "…"
        self.assertEqual(lines[2], f"p, {cut}. Needs: {cut}. Waited 1 minute.")
        exact = "y" * 300
        self.assertEqual(botwork_needs._cut(exact), exact)

    def test_future_mtime_just_now(self):
        self.say("chang", job("p", "a.md", NOW + 3600, "# Soon", "Needs: ok"))
        self.say("weslee")
        self.say("korbin")
        self.assertEqual(botwork_needs.needs().splitlines()[1], "p, Soon. Needs: ok. Waited just now.")
        self.assertEqual(botwork_needs._waited(2 * 86400 - 1), "47 hours")
        self.assertEqual(botwork_needs._waited(2 * 86400), "2 days")
        self.assertEqual(botwork_needs._waited(3599), "59 minutes")
        self.assertEqual(botwork_needs._waited(3600), "1 hour")

    def test_macs_read_in_parallel(self):
        for h in ("chang", "weslee", "korbin"):
            self.say(h, "", barrier=3)
        self.assertEqual(botwork_needs.needs().count("nothing waiting"), 3)  # each fake waits for the other two to start

    def test_refuses_real_ssh_under_unittest(self):
        os.environ.pop("SCRUM_BOTWORK_BIN")
        with unittest.mock.patch("subprocess.Popen") as popen:
            with self.assertRaises(botwork_needs.BotworkError) as cm:
                botwork_needs.needs()
        self.assertEqual(str(cm.exception), "A test may not reach a real Mac: set SCRUM_BOTWORK_BIN to a folder of fake ssh.")
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
