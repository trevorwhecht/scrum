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


def paragraph(alias, account, other, want, path):
    return (f"The shop Mac {alias} Claude {account} token is signed in as {other}, not {want}. Run claude setup-token in the "
            f"shop GUI signed in to claude.ai as {want}, save the token to {path} on the shop, then run python3 "
            f"~/.claude/skills/trevskills-scrum/shop.py setup {alias} on this Mac and check account {account} reads "
            f"signed in as {want}.")


class ShopTokenTest(AccountCheckTest):
    """Job 3443: a shop Mac token whose weekly reset is the other account's is flagged and texted once."""
    MAIN_RESET, OWA_RESET = 4_000_200_000, 4_000_300_000  # this Mac's usage.json resets

    def setUp(self):
        super().setUp()
        home = Path(os.environ["HOME"])
        for folder, reset in ((".claude", self.MAIN_RESET), (".claude-owa", self.OWA_RESET)):
            (home / folder / "usage.json").write_text(json.dumps({"rate_limits": {"seven_day": {"resets_at": reset}}}))
        self.state = self.tmp / "state"
        self.state.mkdir()
        (self.state / "account-emails.json").write_text(json.dumps({"main": MAIN, "owa": OWA}))
        env = mock.patch.dict(os.environ, {"SCRUM_PULSE": str(self.state / "pulse.log")})
        env.start()
        self.addCleanup(env.stop)
        for name, value in (("SHOP_WRONG", {}), ("SHOP_ACCOUNT_ALERTS", []), ("ACCOUNT_ALERTS", []), ("ACCOUNT_CHECK_AT", None)):
            p = mock.patch.object(serve, name, value)
            p.start()
            self.addCleanup(p.stop)

    def weeks(self, **rows):
        """shop-token-weeks.json: {alias: {account: reset}} (a row of None leaves the account out)."""
        (self.state / "shop-token-weeks.json").write_text(json.dumps(
            {a: {n: r for n, r in row.items() if r is not None} for a, row in rows.items()}))

    def workers(self, text):
        (self.tmp / "workers.txt").write_text(text)

    def tick(self, local=(MAIN, OWA), send=None):
        """One account check an hour after the last; (the shop alerts in /api/machine, the texts it sent)."""
        self.now += 3600
        before = len(self.sent)
        serve.account_check_tick(self.now, read=lambda acc: dict(zip(("main", "owa"), local))[acc.name],
                                 send=send or self.send, background=False)
        alerts = serve.machine_status().get("account_alerts", [])
        return [a for a in alerts if "shop" in a], self.sent[before:]

    def test_shop_token_on_the_wrong_account_is_flagged(self):
        self.workers("shopmac 2 main,owa\nshop2 2 owa\nnoshop 2 main\n")
        other = {"main": self.OWA_RESET + 20, "owa": None}
        self.weeks(shopmac=other, shop2={"owa": self.MAIN_RESET}, ghost={"main": self.OWA_RESET})  # ghost: not in workers
        alerts, _ = self.tick()
        self.assertEqual(sorted(alerts, key=lambda a: a["shop"]), [
            {"account": "owa", "email": MAIN, "expected": OWA, "same_as": None, "shop": "shop2"},
            {"account": "main", "email": OWA, "expected": MAIN, "same_as": None, "shop": "shopmac"}])
        # unknown keeps an alert already raised and raises none; shopmac owa has no reading at all
        self.weeks(shopmac={"main": 5, "owa": 77}, shop2={"owa": self.MAIN_RESET})
        self.assertEqual(len(self.tick()[0]), 2)
        # ok removes just that alias and account's alert; each alias is judged separately
        self.weeks(shopmac={"main": self.MAIN_RESET}, shop2={"owa": self.MAIN_RESET})
        self.assertEqual([(a["shop"], a["account"]) for a in self.tick()[0]], [("shop2", "owa")])
        # a local sign-in problem: the shop check is skipped, so its alerts stay and no shop text is added
        before = list(self.sent)
        self.weeks(shopmac={"main": self.OWA_RESET}, shop2={"owa": self.OWA_RESET})
        alerts, texts = self.tick(local=(OTHER, OWA))
        self.assertEqual([(a["shop"], a["account"]) for a in alerts], [("shop2", "owa")])
        self.assertTrue(all("shop Mac" not in t for t in texts), texts)
        self.assertEqual([t for t in self.sent if "shop Mac" in t], [t for t in before if "shop Mac" in t])
        # the account on no list: no email saved gives the generic label
        (self.state / "account-emails.json").write_text(json.dumps({"owa": OWA}))  # main has no saved email
        alerts, _ = self.tick()
        self.assertEqual({(a["shop"], a["account"], a["email"], a["expected"]) for a in alerts},
                         {("shopmac", "main", OWA, None)})

    def test_shop_token_alert_texts_once_retries_and_rearms(self):
        self.workers("shopmac 2 main,owa\n")
        main_path, owa_path = "~/.claude/oauth-token", "~/.claude-owa/oauth-token"
        self.weeks(shopmac={"main": self.OWA_RESET})
        fail = lambda argv: CompletedProcess(argv, 1, stdout="", stderr="no")
        self.assertEqual(self.tick(send=fail)[1], [])  # a failed send marks nothing ...
        self.assertFalse((self.state / "shop-account-alert.json").exists())
        _, texts = self.tick()  # ... so the next check tries again
        self.assertEqual(texts, [paragraph("shopmac", "main", OWA, MAIN, main_path)])
        self.assertEqual(list(json.loads((self.state / "shop-account-alert.json").read_text())), ["shopmac|main|owa"])
        self.assertEqual(self.tick()[1], [])  # not repeated on a later tick
        serve.SHOP_WRONG = {}  # a serve.py restart
        self.assertEqual(self.tick()[1], [])
        # a new problem alone texts only itself; several in one check are one text of one paragraph each
        self.weeks(shopmac={"main": self.OWA_RESET, "owa": self.MAIN_RESET})
        _, texts = self.tick()
        self.assertEqual(texts, [paragraph("shopmac", "owa", MAIN, OWA, owa_path)])
        # unknown never clears the keys; only ok does, so the same problem texts again
        self.weeks(shopmac={"main": 9, "owa": self.MAIN_RESET})
        self.assertEqual(self.tick()[1], [])
        self.assertIn("shopmac|main|owa", json.loads((self.state / "shop-account-alert.json").read_text()))
        self.weeks(shopmac={"main": self.MAIN_RESET, "owa": self.OWA_RESET})
        self.assertEqual(self.tick(), ([], []))
        self.assertEqual(json.loads((self.state / "shop-account-alert.json").read_text()), {})
        self.weeks(shopmac={"main": self.OWA_RESET, "owa": self.MAIN_RESET})
        _, texts = self.tick()
        self.assertEqual(texts, ["\n\n".join([paragraph("shopmac", "main", OWA, MAIN, main_path),
                                              paragraph("shopmac", "owa", MAIN, OWA, owa_path)])])
        (self.state / "account-emails.json").write_text(json.dumps({"owa": OWA}))  # main has no saved email
        self.weeks(shopmac={"main": self.MAIN_RESET, "owa": self.OWA_RESET})
        self.tick()
        self.weeks(shopmac={"main": self.OWA_RESET})
        _, texts = self.tick()
        self.assertEqual(texts, [paragraph("shopmac", "main", OWA, "the Claude main account", main_path)])


if __name__ == "__main__":
    unittest.main()
