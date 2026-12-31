"""Job 3475: serve.py runs above the job sessions, so each heavy child it starts itself (a build, tests, npm or claude)
starts under board.clamped's `taskpolicy -c utility`. A stand-in taskpolicy notes its arguments; no test here runs a real
claude, npm or npx. The replay gate's start is in tests/test_serve.py (test_replay_gate_starts_under_utility)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import serve  # noqa: E402

board = serve.board


class LowChildrenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.notes = self.dir / "taskpolicy.txt"
        self.claude = self.script("claude", "print('said')\n")
        self.policy = self.script(
            "taskpolicy", f"import json, os, sys\nopen({str(self.notes)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                          "os.execvp(sys.argv[3], sys.argv[3:])\n")
        env = {"SCRUM_TASKPOLICY": self.policy, "HOME": str(self.dir), "PATH": f"{self.dir}{os.pathsep}{os.environ['PATH']}"}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(serve, "CLAUDE", self.claude)):
            p.start()
            self.addCleanup(p.stop)

    def script(self, name, body):
        path = self.dir / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)
        return str(path)

    def clamped(self):
        """The argv of each command the stand-in taskpolicy ran, after checking its `-c utility`."""
        rows = [json.loads(line) for line in self.notes.read_text().splitlines()] if self.notes.exists() else []
        self.assertEqual([r[:2] for r in rows], [["-c", "utility"]] * len(rows))
        return [r[2:] for r in rows]

    def test_full_e2e_run(self):
        log = self.dir / "e2e.log"
        lock = self.script("buildlock.py", "import sys\nprint(sys.argv[1])\n")
        with mock.patch.object(serve.buildlock, "__file__", lock):
            self.assertEqual(serve.e2e_full_exec(self.dir, "npm run e2e", dict(os.environ), log, []), 0)
        self.assertEqual(self.clamped(), [[sys.executable, lock, "npm run e2e"]])
        self.assertEqual(log.read_text(), "npm run e2e\n")

    def test_e2e_worktree_install_and_generate(self):
        repo = self.dir / "repo"
        (repo / "prisma").mkdir(parents=True)
        (repo / "prisma" / "schema.prisma").write_text("model A { id Int @id }\n")
        (repo / "scrum").mkdir()
        (repo / "scrum" / "project.md").write_text("- Install: echo i >> steps.txt && echo j >> steps.txt\n")

        def git(*args):
            return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                                  check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        git("add", "prisma")
        git("commit", "-q", "-m", "one")
        with mock.patch.object(serve, "E2E_FULL_PRISMA", ["sh", "-c", "echo g >> steps.txt"]):
            wt = serve.e2e_full_worktree(repo, repo / "scrum", git("rev-parse", "HEAD"))
        self.assertEqual((wt / "steps.txt").read_text(), "i\nj\ng\n")
        self.assertEqual(self.clamped(), [["/bin/sh", "-c", "echo i >> steps.txt && echo j >> steps.txt"],
                                          ["sh", "-c", "echo g >> steps.txt"]])

    def test_note_session(self):
        started = []
        with mock.patch.dict(sys.modules), \
                mock.patch.object(serve.subprocess, "Popen", lambda argv, **kw: started.append((argv, kw))):
            del sys.modules["unittest"]  # note_popen refuses under it
            serve.note_popen([self.claude, "-p", "file it"], cwd="/x")
        self.assertEqual(started, [([self.policy, "-c", "utility", self.claude, "-p", "file it"], {"cwd": "/x"})])

    def test_data_run(self):
        root = self.dir / "scrum"
        job = root / "jobs" / "007-x"
        job.mkdir(parents=True)
        (self.dir / "package.json").write_text(json.dumps({"scripts": {"fix": "x", "fix:prod": "x"}}))
        (job / "feature.md").write_text("Datafix: fix it\nRun: npm run fix:prod\n")
        self.script("npm", "raise SystemExit(3)\n")  # the first run fails, so no prod run follows
        self.assertEqual(serve.data_run(root, "007-x", resume=lambda job_id: None), 3)
        self.assertEqual(self.clamped(), [["npm", "run", "fix"]])

    def test_closed_chat_and_estimate_claude(self):
        with mock.patch.object(board, "account_env", lambda acc: dict(os.environ)):
            self.assertEqual(serve.ask_closed_claude("sort it", None), "said\n")
        self.script("claude", "print('{\"points\": 3}')\n")
        got = serve.run_estimate([self.claude, "-p", "size it"], self.dir / "scrum", dict(os.environ))
        self.assertEqual(got, {"points": 3})
        self.assertEqual([argv[:3] for argv in self.clamped()],
                         [[self.claude, "-p", "sort it"], [self.claude, "-p", "size it"]])

    def test_digest_contract_tests(self):
        tests = [sys.executable, "-c", "import sys; sys.exit('FAIL: test_x')"]
        with mock.patch.object(serve, "DIGEST_CONTRACT_TESTS", tests):
            self.assertFalse(serve.digest_contract_ok(self.dir))
            self.assertEqual(serve.digest_failing_test(self.dir), "test_x")
        self.assertEqual(self.clamped(), [tests, tests])

    def test_usage_refresh(self):
        ran = []

        def run(argv, **kw):
            ran.append(argv)
            return mock.Mock(stdout="")
        with mock.patch.object(board, "account_env", lambda acc: {}):
            board.refresh_usage(mock.Mock(), run=run)
        self.assertEqual(ran[0][:6], [self.policy, "-c", "utility", "claude", "-p", "."])

    def test_missing_command_is_not_wrapped(self):
        """taskpolicy itself would start and exit, so the caller would never see the OSError that says claude is missing."""
        gone = [str(self.dir / "gone"), "-p"]
        self.assertEqual(board.clamped(gone), gone)


if __name__ == "__main__":
    unittest.main()
