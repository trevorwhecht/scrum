"""Job 3176: a limit-held job whose resume a sibling's files refuse cannot start, so it must not turn claims off."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
import serve  # noqa: E402

RESET = 1_800_000_000


class HeldResumeOverlapClaimOffTest(unittest.TestCase):
    def test_overlap_refused_limit_held_resume_leaves_claims_on(self):
        base = Path(tempfile.mkdtemp())
        root = base / "repo" / "scrum"
        root.mkdir(parents=True)
        jobs = [{"id": "001-parent", "lane": "runall", "stage": "running", "children": ["002-held", "003-sibling"]},
                {"id": "002-held", "parent": "001-parent", "parallel": True, "stage": "build", "limitResetAt": RESET},
                {"id": "003-sibling", "parent": "001-parent", "parallel": True, "stage": "build"}]
        (root / "board.json").write_text(json.dumps({"jobs": jobs}))
        for job_id in ("002-held", "003-sibling"):
            (root / "jobs" / job_id).mkdir(parents=True)
            (root / "jobs" / job_id / "spec.md").write_text("# x\n## Likely files\n- `src/shared.py`: why\n")
        serve.AUTO_RESUME.clear()
        with mock.patch.dict(os.environ, SCRUM_REGISTRY=str(base / "projects.json"), SCRUM_MUTE="1"), \
                mock.patch.object(serve.time, "time", return_value=RESET + 121), \
                mock.patch.object(serve, "running", return_value=False), \
                mock.patch.object(serve.board, "session_alive_fn", return_value=lambda job: True), \
                mock.patch.object(serve.board, "resume_gate", return_value=None), \
                mock.patch.object(serve.board, "pick_account", return_value=("main", None)), \
                mock.patch.object(serve, "CLAIM_OFF_BY", []):
            busy = serve.auto_resume("p", root, jobs)
            self.assertIn("shares src/shared.py", serve.resume_refusal("p", root, jobs[1]) or "")
            self.assertEqual((busy, serve.CLAIM_OFF_BY), (False, []),
                             "a resume a sibling's files refuse cannot start, so claims stay on")


if __name__ == "__main__":
    unittest.main()
