"""Job 2692: serve.py exits when its Mac login session (loginwindow pid) is gone."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
import board  # noqa: E402
import serve  # noqa: E402


class LoginSessionTest(unittest.TestCase):
    def test_pid_lookup(self):
        with mock.patch.object(serve.subprocess, "run", return_value=mock.Mock(stdout="955\n")):
            self.assertEqual(serve.loginwindow_pid(), 955)
        with mock.patch.object(serve.subprocess, "run", return_value=mock.Mock(stdout="")) as run:
            self.assertIsNone(serve.loginwindow_pid())
        self.assertEqual(run.call_args[0][0], ["pgrep", "-x", "-U", str(os.getuid()), "loginwindow"])
        with mock.patch.object(serve.subprocess, "run", side_effect=OSError):
            self.assertIsNone(serve.loginwindow_pid())

    def test_none_skips(self):
        kill, ex = mock.Mock(), mock.Mock()
        serve.login_session_tick(None, kill=kill, exit=ex)
        kill.assert_not_called()
        ex.assert_not_called()

    def test_alive_stays(self):
        ex = mock.Mock()
        serve.login_session_tick(4242, kill=lambda p, s: None, exit=ex)
        serve.login_session_tick(4242, kill=mock.Mock(side_effect=PermissionError), exit=ex)
        ex.assert_not_called()

    def test_gone_logs_and_exits(self):
        with tempfile.TemporaryDirectory() as d:
            log, ex = Path(d) / "pulse.log", mock.Mock()
            with mock.patch.object(board, "pulse_path", return_value=log):
                serve.login_session_tick(4242, kill=mock.Mock(side_effect=ProcessLookupError), exit=ex)
            lines = [json.loads(l) for l in log.read_text().splitlines()]
        ex.assert_called_once_with()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["login_session_gone"], 4242)
        self.assertIn("loginwindow", lines[0]["reason"])

    def test_loop_error_survives(self):
        with mock.patch.object(serve, "watchdog_tick"), mock.patch.object(serve, "reload_if_changed"), \
                mock.patch.object(serve, "LOGIN_PID", 7), \
                mock.patch.object(serve, "login_session_tick", side_effect=RuntimeError("boom")) as t, \
                mock.patch.object(serve.time, "sleep", side_effect=StopIteration), \
                mock.patch.object(serve.sys, "stderr") as err:
            with self.assertRaises(StopIteration):
                serve.watchdog_loop()
        t.assert_called_once_with(7)
        self.assertIn("boom", "".join(c.args[0] for c in err.write.call_args_list))


if __name__ == "__main__":
    unittest.main()
