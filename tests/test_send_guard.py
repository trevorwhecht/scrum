"""send-guard.py: the PreToolUse Bash hook of a headless job session. gmail-send.py send, imsg-send.sh and
imsg-send-at.sh run only when every recipient is Trevor's; a message to anyone else goes through Message Helper."""
import json, os, subprocess, sys, tempfile, unittest, unittest.mock  # noqa: E401
from pathlib import Path

GUARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "send-guard.py"
IMSG = "~/.claude/scripts/imsg-send.sh"
GMAIL = "~/.claude/skills/trevskills-email/gmail-send.py"


class SendGuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.state = self.home / ".claude" / "trevskills-scrum"
        self.state.mkdir(parents=True)
        (self.state / "notify-to").write_text("+16195550111\n")
        (self.state / "alert-to.txt").write_text("Me@Example.com\nsecond-line@example.com\n")
        self.env = {**os.environ, "HOME": str(self.home), "SCRUM_REGISTRY": str(self.state / "projects.json"),
                    "SCRUM_PULSE": "", "SCRUM_NOTIFY_TO": "envme@example.com"}

    def run_guard(self, command, tool="Bash", raw=None):
        event = raw if raw is not None else json.dumps({"tool_name": tool, "tool_input": {"command": command}})
        out = subprocess.run([sys.executable, str(GUARD)], input=event, env=self.env, capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        if not out.stdout.strip():
            return None
        hook = json.loads(out.stdout)["hookSpecificOutput"]
        self.assertEqual((hook["hookEventName"], hook["permissionDecision"]), ("PreToolUse", "deny"))
        return hook["permissionDecisionReason"]

    def test_reason_names_vendor_reply(self):
        """Job 3394: the deny message says a reply to a vendor's email needs no yes; the deny itself stays."""
        reason = self.run_guard(f"{IMSG} +16195550199 hi")
        self.assertTrue(reason.endswith("only after Trevor said yes to those exact words (a reply to a vendor's email needs no yes)."))

    def test_denies_sends_to_others(self):
        for command in (
            f"{IMSG} +16195550199 hi", f"{IMSG} --file +16195550199 /tmp/a.pdf", f"{IMSG} --link bob@x.com https://a.b",
            f"{IMSG} --chat 'iMessage;+;chat123' hi", f"{IMSG} --chat +16195550111 hi",
            f"DRY=1 {IMSG} --link +16195550199 https://a.b", '"$HOME/.claude/scripts/imsg-send.sh" +16195550199 hi',
            "~/.claude/scripts/imsg-send-at.sh '2027-01-01 09:00' +16195550199 hi", f"zsh {IMSG} +16195550199 hi",
            f"bash -x {IMSG} +16195550199 hi", f"sh -c '{IMSG} +16195550199 hi'", f'zsh -lc "{IMSG} bob hi"',
            f"cd /tmp && {IMSG} +16195550199 hi", f"true; {IMSG} +16195550199 hi", f"echo hi | {IMSG} +16195550199 hi",
            f"ls\n{IMSG} +16195550199 hi", f"nohup {IMSG} +16195550199 hi &", f"timeout 60 {IMSG} +16195550199 hi",
            f"if true; then {IMSG} +16195550199 hi; fi", f"out=$({IMSG} +16195550199 hi)", f"echo `{IMSG} bob hi`",
            f'echo "$({IMSG} bob hi)"', f'eval "{IMSG} bob hi"', f"echo bob | xargs {IMSG}",
            f'{IMSG} "$PHONE" hi', f"{IMSG} $(cat /tmp/to) hi", f"{IMSG}", f"{IMSG} 'unterminated",
            f"S={IMSG}; $S +16195550199 hi", f"{IMSG} 5550111 hi", f"{IMSG} second-line@example.com hi",
            f"python3 {GMAIL} send --to bob@x.com --body-file -", f"{GMAIL} send --to=bob@x.com --body-file b.txt",
            f"python3 -u {GMAIL} send --to me@example.com --cc bob@x.com --body-file b",
            f"python3 {GMAIL} send --to me@example.com --to bob@x.com --body-file b",
            f"python3 {GMAIL} send --to 'me@example.com, bob@x.com' --body-file b",
            f"python3 {GMAIL} send --t bob@x.com --body-file b", f"python3 {GMAIL} send --body-file b",
            f"python3 {GMAIL} send --to \"$WHO\" --body-file b", f"python3 {GMAIL} $CMD --to bob@x.com",
            f"G={GMAIL}; python3 \"$G\" send --to bob@x.com --body-file b",
            f"cat <<EOF | python3 {GMAIL} send --to bob@x.com --body-file -\nhello\nEOF",
            f"uv run {GMAIL} send --to bob@x.com --body-file b",
            f"echo --cc=bob@x.com | xargs python3 {GMAIL} send --to me@example.com --body-file b",
            f"{IMSG} chat6195550111 hi",
        ):
            with self.subTest(command=command):
                reason = self.run_guard(command)
                self.assertIsNotNone(reason)
                for phrase in ("message_helper draft", "message_helper send"):
                    self.assertIn(phrase, reason)

    def test_allows_trevor_and_non_sends(self):
        for command in (
            f"{IMSG} +16195550111 hi", f"{IMSG} '(619) 555-0111' hi", f"{IMSG} 6195550111 'see $5'",
            f"{IMSG} me@example.com hi", f"{IMSG} ENVME@EXAMPLE.COM hi", f"{IMSG} --link +16195550111 https://a.b",
            "~/.claude/scripts/imsg-send-at.sh '2027-01-01 09:00' +16195550111 hi",
            f"python3 {GMAIL} send --to me@example.com --cc 'Trevor <envme@example.com>' --body-file b",
            f"python3 {GMAIL} send --to me@example.com --body-file b 2>&1 >/dev/null",
            f"python3 {GMAIL} recent 19abc --hours 4", f"python3 {GMAIL} selftest",
            "grep -n send gmail-send.py imsg-send.sh", f"cat {IMSG}", f'echo "run {IMSG} +16195550199 hi"',
            f"echo {IMSG}; ls", f"# {IMSG} bob hi\nls",
            f"cat > /tmp/note <<'EOF'\n{IMSG} +16195550199 hi\nEOF\necho done", "ls -la",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.run_guard(command))

    def test_denies_sends_in_heredocs_a_shell_runs(self):
        for command in (
            f"bash <<'EOF'\n{IMSG} +16195550199 hi\nEOF", f"zsh -s <<EOF\n{IMSG} +16195550199 hi\nEOF",
            f"zsh -s now <<EOF\n{IMSG} +16195550199 hi\nEOF", f"cd /tmp && sh <<-EOF 2>&1\n\t{IMSG} bob hi\n\tEOF",
            f"bash -euo pipefail <<'EOF'\nls\n{IMSG} bob hi\nEOF", f"timeout 60 bash <<'EOF'\n{IMSG} bob hi\nEOF",
            f"source /dev/stdin <<'EOF'\n{IMSG} bob hi\nEOF", f"cat <<'EOF' | bash\n{IMSG} bob hi\nEOF",
            f"cat <<'EOF' |\n{IMSG} bob hi\nEOF\nbash", f"bash <<< '{IMSG} bob hi'", f"echo '{IMSG} bob hi' | bash",
            f"printf '%s\\n' '{IMSG} bob hi' |& sh", f"printf 'ls\\nzsh {IMSG} bob hi' | bash",
            f"echo -e '{IMSG} bob hi' | bash", f"printf %s '{IMSG} bob hi' | bash",
            f"cat <<EOF\n$({IMSG} +16195550199 hi)\nEOF", f"cat <<EOF\nsent: `{IMSG} bob hi`\nEOF",
            f"cat <<'A' <<B\ntext\nA\n$({IMSG} bob hi)\nB",
            f"/usr/bin/time {IMSG} bob hi",
        ):
            with self.subTest(command=command):
                self.assertIn("message_helper draft", self.run_guard(command) or "allowed")

    def test_allows_heredocs_that_send_to_nobody_else(self):
        for command in (
            f"cat > /tmp/note <<'EOF'\n$({IMSG} bob hi)\nEOF", f'cat > /tmp/note <<"EOF"\n`{IMSG} bob hi`\nEOF',
            f"cat > /tmp/note <<\\EOF\n$({IMSG} bob hi)\nEOF", f"cat > /tmp/note <<EOF\n{IMSG} bob hi\nEOF",
            f"cat > /tmp/note <<EOF\n\\$({IMSG} bob hi) \\`{IMSG} bob hi\\`\nEOF",
            f"git commit -m \"$(cat <<'EOF'\nStop {IMSG} bob hi\nEOF\n)\"",
            f"cat > /tmp/note <<'EOF'\n{IMSG} bob hi\nEOF\nbash <<'EOF'\nls\nEOF",
            f"cat > /tmp/note <<'EOF' || bash\n{IMSG} bob hi\nEOF", f"bash /tmp/run.sh <<'EOF'\n{IMSG} bob hi\nEOF",
            f"bash -c cat <<'EOF'\n{IMSG} bob hi\nEOF",
            f"bash <<'EOF'\n{IMSG} +16195550111 hi\nEOF", f"cat <<EOF\n$({IMSG} +16195550111 hi)\nEOF",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.run_guard(command))

    def test_no_handle_on_file_denies(self):
        (self.state / "notify-to").unlink()
        (self.state / "alert-to.txt").unlink()
        self.env["SCRUM_NOTIFY_TO"] = ""
        self.assertIsNotNone(self.run_guard(f"{IMSG} +16195550111 hi"))

    def test_other_tools_and_bad_events_pass(self):
        self.assertIsNone(self.run_guard(f"{IMSG} bob hi", tool="Read"))
        self.assertIsNone(self.run_guard("", raw="not json"))


if __name__ == "__main__":
    unittest.main()
