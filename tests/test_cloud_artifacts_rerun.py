import shutil, unittest

import test_cloud_artifacts as first_run  # the module, not the class: its tests are not collected twice
from test_cloud_artifacts import JOB, SHELLS


class CloudArtifactsRerunTest(unittest.TestCase):
    """Job 2131: the Artifacts block could not update its own branch, so the session hand-built a second commit."""

    setUp = first_run.CloudArtifactsBlockTest.setUp
    git = first_run.CloudArtifactsBlockTest.git
    state = first_run.CloudArtifactsBlockTest.state
    run_block = first_run.CloudArtifactsBlockTest.run_block

    def test_second_artifacts_run_keeps_files_and_subject(self):
        ref = f"refs/heads/scrum-artifacts/{JOB}"
        for shell in SHELLS:
            with self.subTest(shell=shell):
                if not shutil.which(shell):
                    self.skipTest(f"{shell} not installed")
                shutil.rmtree(self.origin)
                self.git("init", "-q", "--bare", str(self.origin), cwd=self.tmp)
                (self.job / "decision.md").unlink(missing_ok=True)
                last, out = self.run_block(shell, self.wt)
                self.assertEqual(last, "artifacts: pushed", out.stdout + out.stderr)
                first = self.git("rev-parse", ref, cwd=self.origin).strip()
                (self.job / "decision.md").write_text("APPROVE\n")
                before = self.state()
                last, out = self.run_block(shell, self.wt)
                self.assertEqual(last, "artifacts: pushed", out.stdout + out.stderr)
                self.assertEqual(self.git("log", "-1", "--format=%s", ref, cwd=self.origin).strip(),
                                 "[scrum 970-zsh-artifacts] artifacts")
                files = self.git("ls-tree", "-r", "--name-only", ref, cwd=self.origin).splitlines()
                self.assertEqual(sorted(files), [f"scrum/jobs/{JOB}/decision.md",
                                                 f"scrum/jobs/{JOB}/feature.md",
                                                 f"scrum/jobs/{JOB}/round-1/review code.md",
                                                 f"scrum/jobs/{JOB}/spec.md"])
                self.git("merge-base", "--is-ancestor", first, ref, cwd=self.origin)  # raises when not an ancestor
                self.assertEqual(self.state(), before)


if __name__ == "__main__":
    unittest.main()
