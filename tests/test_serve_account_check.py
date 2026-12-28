"""Job 3384: a Claude config dir signed in on the wrong account, or both dirs on one account, is flagged and texted."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import serve  # noqa: E402

MAIN, OWA, OTHER = "main@example.com", "owa@example.com", "other@example.com"


def entry(account, email, expected, same_as=None):
    return {"account": account, "email": email, "expected": expected, "same_as": same_as}


class AccountCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        home = self.tmp / "home"
        for name in (".claude", ".claude-owa"):
            (home / name).mkdir(parents=True)
        (self.tmp / "projects.json").write_text("{}")
        env = {"HOME": str(home), "SCRUM_REGISTRY": str(self.tmp / "projects.json"), "SCRUM_PS": os.devnull,
               "SCRUM_FREE_DISK_GB": "50", "SCRUM_FREE_RAM": "50", "SCRUM_SWAP_PCT": "0", "SCRUM_VM_PRESSURE": "1",
               "SCRUM_CPU_LOAD_PCT": "0", "SCRUM_PULSE": str(self.tmp / "pulse.log"),
               "SCRUM_ACCOUNTS": json.dumps([["main", str(home / ".claude"), None],
                                             ["owa", str(home / ".claude-owa"), None]])}
        patches = [mock.patch.dict(os.environ, env), mock.patch.object(serve.board, "log_process"),
                   mock.patch.object(serve, "shop_stats", return_value=[]),  # machine_status never probes the shop Mac
                   mock.patch.object(serve, "alert_missing", return_value=None),
                   mock.patch.object(serve, "alert_argv", side_effect=lambda t: ["send", "h", t])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.sent, self.now = [], 4_000_000_000.0  # later than any real clock a throttle may already hold

    def send(self, argv):
        self.sent.append(argv[-1])
        return CompletedProcess(argv, 0, stdout="", stderr="")

    def check(self, label, main, owa, expected=True):
        """One check an hour after the last, on a fresh pulse dir: (the /api/machine alerts, the texts it sent)."""
        state = self.tmp / label
        state.mkdir()
        if expected:
            (state / "account-emails.json").write_text(json.dumps({"main": MAIN, "owa": OWA}))
        self.now += 3600
        before = len(self.sent)
        signed_in = {"main": main, "owa": owa}
        with mock.patch.dict(os.environ, {"SCRUM_PULSE": str(state / "pulse.log")}):
            serve.account_check_tick(self.now, read=lambda acc: signed_in[acc.name], send=self.send, background=False)
            alerts = serve.machine_status().get("account_alerts", [])
        return sorted(alerts, key=lambda a: a["account"]), self.sent[before:]

    def test_wrong_or_matching_account_pair_is_flagged(self):
        self.assertTrue(hasattr(serve, "account_check_tick"),
                        "nothing compares a config dir's signed-in email with the expected one: "
                        "serve.py has no account_check_tick, so a wrong or matching sign-in goes unflagged")
        cases = [
            ("wrong-main", OTHER, OWA, True, [entry("main", OTHER, MAIN)]),
            ("wrong-owa", MAIN, OTHER, True, [entry("owa", OTHER, OWA)]),
            ("both-main", MAIN, MAIN, True, [entry("main", MAIN, MAIN, "owa"), entry("owa", MAIN, OWA, "main")]),
            ("both-no-file", OTHER, OTHER, False,
             [entry("main", OTHER, None, "owa"), entry("owa", OTHER, None, "main")]),
            ("swapped", OWA, MAIN, True, [entry("main", OWA, MAIN), entry("owa", MAIN, OWA)]),
            ("correct", "Main@Example.com", "OWA@example.COM", True, []),
        ]
        for label, main, owa, expected, want in cases:
            with self.subTest(label):
                alerts, texts = self.check(label, main, owa, expected)
                self.assertEqual(alerts, want)
                self.assertEqual(len(texts), 1 if want else 0, texts)


if __name__ == "__main__":
    unittest.main()
