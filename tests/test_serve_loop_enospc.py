"""Job 3237: a full disk (stderr raising OSError(28)) never ends watchdog_loop or pulse_loop."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))
import serve  # noqa: E402


class FullStderr:
    def write(self, _):
        raise OSError(28, "No space left on device")

    def flush(self):
        raise OSError(28, "No space left on device")


class LoopEnospcTest(unittest.TestCase):
    def run_loop(self, loop, tick_name, **patches):
        ticks, sleeps = [], []

        def tick(*a, **k):
            ticks.append(1)
            raise RuntimeError("tick failed")

        def sleep(_):
            sleeps.append(1)
            if len(sleeps) >= 3:
                raise KeyboardInterrupt
        err = None
        with mock.patch.object(serve, tick_name, side_effect=tick), \
                mock.patch.object(serve.time, "sleep", side_effect=sleep), \
                mock.patch("sys.stderr", new=FullStderr()):
            for name, val in patches.items():
                mock.patch.object(serve, name, val).start()
            try:
                loop()
            except KeyboardInterrupt:
                pass
            except BaseException as e:  # noqa: BLE001
                err = e
            finally:
                mock.patch.stopall()
        return len(ticks), err

    def test_stderr_enospc_keeps_loops_alive(self):
        n, err = self.run_loop(serve.watchdog_loop, "watchdog_tick", reload_if_changed=lambda *a, **k: False,
                               login_session_tick=lambda *a, **k: None)
        self.assertIsNone(err, f"watchdog_loop ended: {err!r}")
        self.assertGreaterEqual(n, 2, "watchdog_loop did not tick a second time")
        n, err = self.run_loop(serve.pulse_loop, "pulse_tick")
        self.assertIsNone(err, f"pulse_loop ended: {err!r}")
        self.assertGreaterEqual(n, 2, "pulse_loop did not tick a second time")


if __name__ == "__main__":
    unittest.main()
