"""board.py one-way-doors (job 2332): the Check gate's scan of a job diff's added lines for project.md's `- One way doors:`
regexes (sending, charging, hard deleting, publishing), each hit `named` when feature.md names that door."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"))
import board  # noqa: E402

JOB = "0001-door-test"
SEND = "messages\\.create|stripe\\.refunds\\.create"


def git(wt, *args):
    subprocess.run(["git", "-C", str(wt), *args], check=True, capture_output=True)


class OneWayDoorScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "scrum"
        self.wt = Path(self.tmp.name) / "wt"
        (self.root / "jobs" / JOB).mkdir(parents=True)
        self.wt.mkdir()
        git(self.wt, "init", "-q", "-b", "main")
        git(self.wt, "config", "user.email", "t@example.com")
        git(self.wt, "config", "user.name", "t")
        self.write("src/lib/sms.ts", "export const x = 1;\nawait client.messages.create({ old: true });\n")
        self.write("README.md", "hello\n")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "base")
        self.base = subprocess.run(["git", "-C", str(self.wt), "rev-parse", "HEAD"], capture_output=True,
                                   text=True, check=True).stdout.strip()
        git(self.wt, "checkout", "-q", "-b", "scrum/door")
        (self.root / "board.json").write_text(json.dumps({"jobs": [
            {"id": JOB, "title": "t", "stage": "check", "worktree": str(self.wt), "base": self.base}]}))

    def write(self, rel, text):
        p = self.wt / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self):
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "change")

    def project(self, line):
        (self.root / "project.md").write_text("# Project\n- Test: none\n" + (line + "\n" if line else ""))

    def feature(self, text):
        (self.root / "jobs" / JOB / "feature.md").write_text(text)

    def run_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            board.main(["--dir", str(self.root), "one-way-doors", JOB])
        return json.loads(out.getvalue())

    def test_planted_send_call_is_unnamed(self):
        self.project("- One way doors: messages\\.create|stripe\\.refunds\\.create")
        self.feature("Send a reminder\nLane: standard\n\nShow the order total on the card.\n")
        self.write("src/lib/sms.ts", "export const x = 1;\nawait client.messages.create({ old: true });\n"
                                     "export async function nudge() {\n  await client.messages.create({...});\n}\n")
        self.commit()
        out = self.run_cli()
        hit = {"path": "src/lib/sms.ts", "line": "await client.messages.create({...});", "lineno": 4,
               "pattern": "messages\\.create", "named": False}
        self.assertEqual(out["hits"], [hit])
        self.assertEqual(out["unnamed"], [hit])

    def test_named_door_is_not_blocked(self):
        self.project("- One way doors: messages\\.create|stripe\\.refunds\\.create")
        self.feature("Text the customer\n\nSend the pickup text with Twilio messages.create when the order is ready.\n")
        self.write("src/lib/sms.ts", "export const x = 2;\nawait client.messages.create({ to });\n")
        self.commit()
        out = self.run_cli()
        self.assertEqual(out["hits"], [{"path": "src/lib/sms.ts", "line": "await client.messages.create({ to });",
                                        "lineno": 2, "pattern": "messages\\.create", "named": True}])
        self.assertEqual(out["unnamed"], [])
        # the pattern's first alphabetic token alone also names it
        self.feature("Refund flow\n\nUse Stripe refunds for cancelled orders.\n")
        self.write("src/pay.ts", "await stripe.refunds.create({ charge });\n")
        self.commit()
        out = self.run_cli()
        self.assertEqual([(h["pattern"], h["named"]) for h in out["hits"]],
                         [("messages\\.create", False), ("stripe\\.refunds\\.create", True)])

    def test_class_group_and_short_token_do_not_name_a_door(self):  # job 2354
        self.project("- One way doors: [Pp]ublish\\(|(?:ab)?send_sms")
        self.feature("Show the app header on the order card.\n")
        self.write("src/pub.ts", "publish(post);\n")
        self.commit()
        self.assertEqual([(h["pattern"], h["named"]) for h in self.run_cli()["hits"]], [("[Pp]ublish\\(", False)])
        self.feature("Publish the post when the owner taps the button.\n")
        self.assertEqual([h["named"] for h in self.run_cli()["hits"]], [True])
        self.feature("Show the sms count.\n")
        self.write("src/pub.ts", "publish(post);\nsend_sms(to);\n")
        self.commit()
        self.assertEqual([h["named"] for h in self.run_cli()["hits"]], [False, False])

    def test_context_deleted_tests_docs_skip(self):
        self.project("- One way doors: messages\\.create")
        self.feature("Tidy\n")
        # the old send line is deleted; a context line still holds a send; tests and docs add sends
        self.write("src/lib/sms.ts", "export const x = 1;\nconst y = 2;\n")
        self.write("README.md", "hello\nCall client.messages.create to send.\n")
        self.write("tests/test_sms.py", "client.messages.create()\n")
        self.write("src/lib/sms.test.ts", "client.messages.create()\n")
        self.commit()
        self.assertEqual(self.run_cli(), {"hits": [], "unnamed": []})
        # the send line is back as on the base, so base...HEAD shows it as context and only `y` as added
        self.write("src/lib/sms.ts", "export const x = 1;\nconst y = 4;\nawait client.messages.create({ old: true });\n")
        self.commit()
        self.assertEqual(self.run_cli(), {"hits": [], "unnamed": []})

    def test_no_line_or_none_scans_nothing(self):
        self.feature("Tidy\n")
        self.write("src/lib/sms.ts", "await client.messages.create({ new: 1 });\n")
        self.commit()
        for line in ("", "- One way doors: none", "- One way doors:"):
            self.project(line)
            self.assertEqual(self.run_cli(), {"hits": [], "unnamed": []}, line)

    def test_unreadable_diff_is_an_error(self):
        self.project("- One way doors: messages\\.create")
        self.feature("Tidy\n")
        board_json = json.loads((self.root / "board.json").read_text())
        board_json["jobs"][0]["base"] = "0" * 40
        (self.root / "board.json").write_text(json.dumps(board_json))
        with self.assertRaises(SystemExit) as cm:
            self.run_cli()
        self.assertIn("one-way-doors: cannot read the diff", str(cm.exception.code))
        board_json["jobs"][0]["base"] = "-x"
        (self.root / "board.json").write_text(json.dumps(board_json))
        with self.assertRaises(SystemExit) as cm:
            self.run_cli()
        self.assertIn("starts with '-'", str(cm.exception.code))

    def test_hard_delete_blocked_soft_delete_passes(self):
        self.project("- One way doors: \\.delete\\(|deleteMany\\(|DROP\\s+TABLE|DeleteObject")
        self.feature("Clean up old drafts\n\nHide stale drafts from the list.\n")
        self.write("src/drafts.ts", "await prisma.draft.update({ where: { id }, data: { archivedAt: new Date() } });\n")
        self.commit()
        self.assertEqual(self.run_cli(), {"hits": [], "unnamed": []})
        self.write("src/drafts.ts", "await prisma.draft.delete({ where: { id } });\n"
                                    "await prisma.draft.deleteMany({ where: { old: true } });\n")
        self.write("prisma/migrations/1_x/migration.sql", "DROP TABLE \"Draft\";\n")
        self.write("src/s3.ts", "await s3.send(new DeleteObjectCommand({ Key }));\n")
        self.commit()
        out = self.run_cli()
        self.assertEqual(sorted((h["path"], h["named"]) for h in out["unnamed"]),
                         [("prisma/migrations/1_x/migration.sql", False), ("src/drafts.ts", False),
                          ("src/drafts.ts", False), ("src/s3.ts", False)])
        self.feature("Clean up old drafts\n\nDelete stale drafts for good.\n")
        out = self.run_cli()
        self.assertEqual(len(out["hits"]), 4)
        self.assertEqual(out["unnamed"], [])

    def test_bad_pattern_is_an_error(self):
        self.project("- One way doors: messages(")
        self.feature("Tidy\n")
        with self.assertRaises(SystemExit) as cm:
            self.run_cli()
        self.assertIn("One way doors", str(cm.exception.code))


if __name__ == "__main__":
    unittest.main()
