"""open_film.py: which film file an ask opens. The film folder is a temp folder and subprocess.run is mocked, so no
app opens."""
import io, os, subprocess, sys, tempfile, unittest  # noqa: E401
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import open_film  # noqa: E402


class OpenFilmTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"SCRUM_FILM_DIR": str(self.dir)})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

    def make(self, *names):
        for n in names:
            (self.dir / n).write_text("x")

    def run_main(self, name, code=0, stderr=""):
        def fake(cmd, **kw):
            self.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, code, "", stderr)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("subprocess.run", fake), redirect_stdout(out), redirect_stderr(err):
            got = open_film.main(["--name", name])
        return got, out.getvalue(), err.getvalue()

    def test_exact_base_name_wins(self):
        self.make("Sourpuss-Reg-12x14.vectorcraft", "Sourpuss Skull-Reg-10x10.vectorcraft", "Other.txt")
        self.assertEqual(self.run_main("sour puss!"), (0, "Opened Sourpuss-Reg-12x14.vectorcraft in VectorCraft.\n", ""))
        self.assertEqual(self.calls, [["open", "-a", "VectorCraft", str(self.dir / "Sourpuss-Reg-12x14.vectorcraft")]])

    def test_single_partial_match_opens(self):
        self.make("Sourpuss Skull-Reg-10x10.vectorcraft", "Dogs-Reg-5x5.vectorcraft")
        self.assertEqual(self.run_main("skull sourpuss")[:2], (0, "Opened Sourpuss Skull-Reg-10x10.vectorcraft in VectorCraft.\n"))
        self.assertEqual(len(self.calls), 1)

    def test_several_matches_open_nothing(self):
        self.make(*(f"Sourpuss {i:02d}.vectorcraft" for i in range(12)), "Dogs.vectorcraft")
        code, out, err = self.run_main("Sourpuss")
        self.assertEqual((code, err, self.calls), (0, "", []))
        self.assertIn("Sourpuss 09.vectorcraft", out)
        self.assertNotIn("Sourpuss 10.vectorcraft", out)
        self.assertIn("and 2 more", out)
        self.assertNotIn("Dogs", out)

    def test_no_match(self):
        self.make("Dogs.vectorcraft")
        self.assertEqual(self.run_main("Sourpuss"),
                         (1, "", "No film file matches 'Sourpuss'. Nothing was opened.\n"))
        self.assertEqual(self.calls, [])

    def test_blank_name(self):
        self.make("Dogs.vectorcraft")
        code, out, err = self.run_main("  !! ")
        self.assertEqual((code, out, self.calls), (1, "", []))
        self.assertEqual(len(err.splitlines()), 1)

    def test_missing_folder(self):
        os.environ["SCRUM_FILM_DIR"] = str(self.dir / "nope")
        code, out, err = self.run_main("Sourpuss")
        self.assertEqual((code, out, self.calls), (1, "", []))
        self.assertIn("cannot be read", err)

    def test_open_fails(self):
        self.make("Sourpuss.vectorcraft")
        code, out, err = self.run_main("Sourpuss", code=1, stderr="no such app")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no such app", err)
        self.assertEqual(len(err.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
