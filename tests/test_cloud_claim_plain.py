"""Job 2131: the cloud runner claims plain backlog items (no pre-written spec). Their spec is written in the cloud
session; board.held_section hands it the files jobs here hold, and board.held_clash turns a returned spec that
overlaps one into a requeue that waits on that job, never a build on top of it."""
import hashlib, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ["SCRUM_MUTE"] = "1"
os.environ.pop("SCRUM_SHOP", None)
os.environ.setdefault("SCRUM_PS", os.devnull)
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))
import board  # noqa: E402

BOARD_PY = ROOT / "skills" / "trevskills-scrum" / "board.py"


class CloudClaimPlainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo" / "scrum"
        (self.root / "backlog-specs").mkdir(parents=True)
        (self.root / "board.json").write_text(json.dumps({"jobs": []}))
        reg = mock.patch.dict(os.environ, SCRUM_REGISTRY=str(Path(self.tmp.name) / "projects.json"))
        reg.start()
        self.addCleanup(reg.stop)

    # --- fixtures ---
    def items(self, specs):
        """backlog.md with one open item per (text, likely files); files None = no pre-written spec."""
        (self.root / "backlog.md").write_text("# Backlog\n" + "".join(f"- [ ] {t}\n" for t, _ in specs))
        for text, files in specs:
            if files is not None:
                (self.root / "backlog-specs" / (hashlib.sha1(text.encode()).hexdigest()[:12] + ".md")).write_text(
                    f"# {text}\n\n## Likely files\n" + "".join(f"- `{f}`: edit\n" for f in files))

    def job(self, job_id, stage, files, **extra):
        """A board job in `stage`; files None = no jobs/<id>/spec.md."""
        data = json.loads((self.root / "board.json").read_text())
        data["jobs"].append({"id": job_id, "title": job_id, "stage": stage, **extra})
        (self.root / "board.json").write_text(json.dumps(data))
        (self.root / "jobs" / job_id).mkdir(parents=True, exist_ok=True)
        if files is not None:
            (self.root / "jobs" / job_id / "spec.md").write_text(
                "# x\n\n## Likely files\n" + "".join(f"- `{f}`\n" for f in files))

    def jobs(self):
        return {j["id"]: j for j in json.loads((self.root / "board.json").read_text())["jobs"]}

    def backlog(self):
        return (self.root / "backlog.md").read_text()

    # --- claim ---
    def test_plain_item_is_claimed_for_the_cloud(self):
        self.items([("Plain thing", None), ("Good", ["g.py"])])
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual(out, {"claimed": [{"id": "001-plain-thing", "feature": "Plain thing"},
                                           {"id": "002-good", "feature": "Good"}]})
        jobs = self.jobs()
        self.assertEqual((jobs["001-plain-thing"].get("cloudSpec"), jobs["001-plain-thing"].get("cloudClaim")), (True, True))
        self.assertNotIn("cloudSpec", jobs["002-good"])
        self.assertFalse((self.root / "jobs" / "001-plain-thing" / "spec.md").exists())
        self.assertEqual(self.backlog(), "# Backlog\n- [x] Plain thing → 001-plain-thing\n- [x] Good → 002-good\n")

    def test_plain_claim_skips_bigboy_item_without_taking_the_spec_slot(self):
        # job 2486: a pinned BigBoy item is left for the local planner and never holds the one cloudSpec slot
        self.items([("Huge rework Lane: bigboy", None), ("Small thing", None)])
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual(out, {"claimed": [{"id": "001-small-thing", "feature": "Small thing"}]})
        self.assertEqual(self.jobs()["001-small-thing"].get("cloudSpec"), True)
        self.assertEqual(list(self.jobs()), ["001-small-thing"])
        self.assertEqual(self.backlog(), "# Backlog\n- [ ] Huge rework Lane: bigboy\n- [x] Small thing → 001-small-thing\n")

    def test_one_spec_less_claim_at_a_time(self):
        self.items([("First", None), ("Second", None)])
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual([c["feature"] for c in out["claimed"]], ["First"])
        self.assertEqual(board.cmd_cloud_claim(self.root, 3, plain=True), {"claimed": []})  # First still in flight
        self.assertEqual(self.backlog(), "# Backlog\n- [x] First → 001-first\n- [ ] Second\n")

    def test_spec_less_claim_does_not_block_a_pre_written_claim(self):
        self.items([("Later", None), ("Specced", ["s.py"])])
        self.job("010-writing", "cloud", None, cloudClaim=True, cloudSpec=True)
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual(out, {"claimed": [{"id": "011-specced", "feature": "Specced"}]})
        self.assertEqual(self.backlog(), "# Backlog\n- [ ] Later\n- [x] Specced → 011-specced\n")

    def test_file_less_shop_job_blocks_only_its_own_item(self):
        self.items([("Specced", ["s.py"]), ("Plain", None)])
        self.job("010-shop", "cloud", None, shop="4242")
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual([c["feature"] for c in out["claimed"]], ["Specced", "Plain"])

    def test_file_less_build_job_still_blocks_every_claim(self):
        self.items([("Specced", ["s.py"]), ("Plain", None)])
        self.job("010-building", "build", None)
        self.assertEqual(board.cmd_cloud_claim(self.root, 3, plain=True), {"claimed": []})

    def test_plain_item_naming_a_held_path_stays_open(self):
        self.items([("Fix the crash in `src/x.py`", None)])
        self.job("010-build", "build", ["src/x.py"])
        self.assertEqual(board.cmd_cloud_claim(self.root, 1, plain=True), {"claimed": []})

    def test_plain_item_naming_a_slash_less_held_file_stays_open(self):
        self.items([("Fix the crash in x.py", None)])
        self.job("010-build", "build", ["src/x.py"])
        with mock.patch.object(board, "git_tracked", return_value=["src/x.py", "README.md"]):
            self.assertEqual(board.cmd_cloud_claim(self.root, 1, plain=True), {"claimed": []})

    def test_plain_item_naming_a_path_without_its_leading_folder_stays_open(self):
        self.items([("Fix the crash in `handlers/x.py`", None)])
        self.job("010-build", "build", ["pkg/handlers/x.py"])
        with mock.patch.object(board, "git_tracked", return_value=["pkg/handlers/x.py", "README.md"]):
            self.assertEqual(board.cmd_cloud_claim(self.root, 1, plain=True), {"claimed": []})

    def test_cloud_spec_job_whose_spec_came_home_frees_the_slot(self):
        self.items([("Plain thing", None)])
        self.job("010-specced", "cloud", ["src/s.py"], cloudClaim=True, cloudSpec=True)
        out = board.cmd_cloud_claim(self.root, 1, plain=True)
        self.assertEqual(out, {"claimed": [{"id": "011-plain-thing", "feature": "Plain thing"}]})

    # --- held files ---
    def test_held_section_lists_files_of_jobs_in_flight(self):
        self.items([("Plain thing", None)])
        self.job("010-build", "build", ["src/x.py"])
        self.job("011-review", "review", ["src/r.py"], worktree="/tmp/wt-011")
        self.job("012-done", "done", ["src/d.py"])
        self.job("013-waiting", "waiting", ["src/w.py"])
        self.job("014-specced", "spec", ["src/s.py"])
        board.cmd_cloud_claim(self.root, 1, plain=True)
        text = board.held_section(self.root, "015-plain-thing")
        self.assertEqual(text, "## Held files\n\nFiles other jobs held when this job was claimed (job 2131): not part of "
                         "the request. `board.py held-clash` reads them once spec.md is written.\n\n"
                         "- `src/x.py` (job 010-build)\n- `src/r.py` (job 011-review)\n- `src/s.py` (job 014-specced)\n")
        self.assertEqual(board.held_section(self.root, "010-build"), "")  # a pre-written or local job gets none

    def write_cloud_job(self, spec):
        d = self.root / "jobs" / "020-plain"
        d.mkdir(parents=True)
        (d / "feature.md").write_text("Plain thing\n\n## Held files\n\nFiles other jobs held.\n\n"
                                      "- `src/x.py` (job 010-build)\n- `tests/test_x.py` (job 010-build)\n"
                                      "- `src/y.py` (job 011-other)\n")
        (d / "spec.md").write_text(spec)

    def test_held_clash_names_the_overlapping_holder(self):
        self.write_cloud_job("# Spec\n\n## Likely files\n- `src/x.py`\n- `src/z.py`\n- `tests/test_x.py`\n")
        self.assertEqual(board.held_clash(self.root, "020-plain"),
                         "requeue: depends on jobs 010-build: Likely files overlap src/x.py")

    def test_held_clash_clear_without_overlap(self):
        self.write_cloud_job("# Spec\n\n## Likely files\n- `src/z.py`\n- `tests/test_x.py`\n")
        self.assertIsNone(board.held_clash(self.root, "020-plain"))

    def test_held_clash_ignores_the_held_list_copied_into_a_fast_spec(self):
        feature = "Plain thing\n\n## Held files\n\n- `src/x.py` (job 010-build)\n"
        self.write_cloud_job("Lane: fast\n" + feature)  # New job 3's fast copy: spec.md is feature.md
        self.assertIsNone(board.held_clash(self.root, "020-plain"))

    def test_held_clash_cli_exits_1_with_the_reason(self):
        self.write_cloud_job("# Spec\n\n## Likely files\n- `src/y.py`\n")
        r = subprocess.run([sys.executable, str(BOARD_PY), "--dir", str(self.root), "held-clash", "020-plain"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (1, "requeue: depends on jobs 011-other: Likely files overlap src/y.py\n"))
        (self.root / "jobs" / "020-plain" / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/q.py`\n")
        r = subprocess.run([sys.executable, str(BOARD_PY), "--dir", str(self.root), "held-clash", "020-plain"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, "clear\n"))

    def test_overlapping_spec_requeues_waiting_on_the_holder(self):
        """A returned spec that overlaps a building job is not built on: its requeue waits on that job, and the backlog
        line carries no Held files list."""
        self.items([("Plain thing", None)])
        self.job("010-build", "build", ["src/x.py"])
        claimed, = board.cmd_cloud_claim(self.root, 1, plain=True)["claimed"]
        d = self.root / "jobs" / claimed["id"]
        (d / "feature.md").write_text("Plain thing\n\n" + board.held_section(self.root, claimed["id"]))
        (d / "spec.md").write_text("# Spec\n\n## Likely files\n- `src/x.py`\n")
        reason = board.held_clash(self.root, claimed["id"])
        self.assertEqual(reason, "requeue: depends on jobs 010-build: Likely files overlap src/x.py")
        board.cmd_abort(self.root, claimed["id"], True, reason)
        self.assertEqual(self.backlog(), "# Backlog\n- [x] Plain thing → 011-plain-thing\n"
                                         "- [ ] Plain thing {after repo:010-build}\n")
        self.assertEqual(board.cmd_cloud_claim(self.root, 1, plain=True), {"claimed": []})  # waits on 010-build


    # --- late clash (job 2139) ---
    def test_late_clash_names_a_job_started_after_the_claim(self):
        self.job("020-plain", "needs-human", ["src/x.py", "src/z.py", "tests/test_x.py"], cloudSpec=True)
        self.job("030-build", "build", ["src/x.py", "tests/test_x.py"])
        self.job("031-wt", "review", ["src/z.py"], worktree="/tmp/wt-031")
        self.job("025-cloud", "cloud", ["src/x.py"])
        self.assertEqual(board.late_clash(self.root, "020-plain"),
                         "overlap: jobs 025-cloud, 030-build, 031-wt started after the claim: "
                         "Likely files overlap src/x.py, src/z.py")

    def test_late_clash_skips_earlier_finished_unbuilt_and_test_only_holders(self):
        self.job("010-build", "build", ["src/x.py"])
        self.job("020-plain", "needs-human", ["src/x.py", "tests/test_x.py"], cloudSpec=True)
        self.job("030-done", "done", ["src/x.py"])
        self.job("031-aborted", "aborted", ["src/x.py"], worktree="/tmp/wt-031")
        self.job("032-waiting", "waiting", ["src/x.py"], worktree="/tmp/wt-032")
        self.job("033-spec", "spec", ["src/x.py"])
        self.job("034-test", "build", ["tests/test_x.py"])
        self.assertIsNone(board.late_clash(self.root, "020-plain"))
        self.job("040-local", "needs-human", ["src/q.py"])
        self.job("050-build", "build", ["src/q.py"])
        self.assertIsNone(board.late_clash(self.root, "040-local"))

    def test_late_clash_waits_for_the_spec_to_come_home(self):
        self.job("020-plain", "needs-human", None, cloudSpec=True)
        self.assertEqual(board.late_clash(self.root, "020-plain"), "spec.md not home yet")
        self.job("021-local", "needs-human", None)
        self.assertIsNone(board.late_clash(self.root, "021-local"))
        self.job("022-local", "needs-human", ["src/x.py"])
        self.assertIsNone(board.late_clash(self.root, "022-local"))

    def test_late_clash_cli_exit_codes(self):
        self.job("020-plain", "needs-human", ["src/x.py"], cloudSpec=True)
        cli = lambda: subprocess.run([sys.executable, str(BOARD_PY), "--dir", str(self.root), "late-clash", "020-plain"],
                                     capture_output=True, text=True, timeout=60)
        r = cli()
        self.assertEqual((r.returncode, r.stdout), (0, "clear\n"))
        self.job("030-build", "build", ["src/x.py"])
        r = cli()
        self.assertEqual((r.returncode, r.stdout),
                         (1, "overlap: jobs 030-build started after the claim: Likely files overlap src/x.py\n"))

    # --- proven cloud database project (job 3578) ---
    def proven(self, profile="- Cloud database: none\n- Cloud test: npm test\n- Home test: npm run test:leak\n"
                              "- Cloud proof: passed\n", tracked=("src/a.py", "src/b.py", "src/c.py", "tests/test_a.py")):
        """project.md for the project, and a git repo above scrum/ whose index tracks `tracked`."""
        (self.root / "project.md").write_text(profile)
        repo = self.root.parent
        for p in tracked:
            (repo / p).parent.mkdir(parents=True, exist_ok=True)
            (repo / p).write_text("x\n")
        subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
        subprocess.run(["git", "-C", str(repo), "add", "--", *tracked], check=True, timeout=60)

    def test_proven_cloud_database_claims_named_items_together(self):
        self.proven()
        self.items([("Fix the crash in `src/a.py`", None), ("Fix the crash in `src/b.py`", None)])
        out = board.cmd_cloud_claim(self.root, 2, plain=True)
        self.assertEqual([c["id"] for c in out["claimed"]], ["001-fix-the-crash-in-src-a-py", "002-fix-the-crash-in-src-b-py"])
        self.assertEqual([j.get("cloudSpec") for j in self.jobs().values()], [True, True])
        # the same two items over two calls of 1, the first job moved to stage cloud with its feature.md written
        (self.root / "board.json").write_text(json.dumps({"jobs": []}))
        self.items([("Fix the crash in `src/a.py`", None), ("Fix the crash in `src/b.py`", None)])
        first, = board.cmd_cloud_claim(self.root, 1, plain=True)["claimed"]
        data = json.loads((self.root / "board.json").read_text())
        data["jobs"][0]["stage"] = "cloud"
        (self.root / "board.json").write_text(json.dumps(data))
        (self.root / "jobs" / first["id"]).mkdir(parents=True, exist_ok=True)
        (self.root / "jobs" / first["id"] / "feature.md").write_text("Fix the crash in `src/a.py`\n")
        second, = board.cmd_cloud_claim(self.root, 1, plain=True)["claimed"]
        self.assertEqual(second["feature"], "Fix the crash in `src/b.py`")
        self.assertIs(self.jobs()[second["id"]].get("cloudSpec"), True)
        self.assertEqual(self.backlog().count("- [x] "), 2)

    def test_proven_cloud_database_leaves_shared_file_item_open(self):
        self.proven()
        self.job("010-build", "build", ["src/a.py"])
        self.items([("Speed up `src/a.py`", None), ("Fix the crash in `src/c.py`", None),
                    ("Tidy the loop in `src/c.py`", None)])
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual([c["feature"] for c in out["claimed"]], ["Fix the crash in `src/c.py`"])
        self.assertEqual(self.backlog(), "# Backlog\n- [ ] Speed up `src/a.py`\n"
                                         "- [x] Fix the crash in `src/c.py` → 011-fix-the-crash-in-src-c-py\n"
                                         "- [ ] Tidy the loop in `src/c.py`\n")

    def test_proven_cloud_database_one_unnamed_item_at_a_time(self):
        self.proven()
        self.items([("Tidy the board", None), ("Bump the `owa/main` branch", None), ("Fix the flake in `tests/test_a.py`", None),
                    ("Rename the lanes", None), ("Fix the crash in `src/a.py`", None)])
        out = board.cmd_cloud_claim(self.root, 5, plain=True)
        self.assertEqual([c["feature"] for c in out["claimed"]], ["Tidy the board", "Fix the crash in `src/a.py`"])
        self.assertEqual([j.get("cloudSpec") for j in self.jobs().values()], [True, True])
        self.assertEqual(board.cmd_cloud_claim(self.root, 5, plain=True), {"claimed": []})  # the unnamed one is in flight

    def test_cloud_spec_job_without_feature_counts_as_unnamed(self):
        self.proven()
        self.job("010-writing", "cloud", None, cloudClaim=True, cloudSpec=True)
        self.items([("Tidy the board", None), ("Fix the crash in `src/a.py`", None)])
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual([c["feature"] for c in out["claimed"]], ["Fix the crash in `src/a.py`"])
        # once their feature.md names a tracked file, the in-flight jobs no longer hold the unnamed slot
        (self.root / "jobs" / "010-writing" / "feature.md").write_text("Fix the crash in `src/b.py`\n")
        (self.root / "jobs" / out["claimed"][0]["id"]).mkdir(parents=True, exist_ok=True)
        (self.root / "jobs" / out["claimed"][0]["id"] / "feature.md").write_text("Fix the crash in `src/a.py`\n")
        out = board.cmd_cloud_claim(self.root, 3, plain=True)
        self.assertEqual([c["feature"] for c in out["claimed"]], ["Tidy the board"])

    def test_named_items_stay_one_at_a_time_without_proof(self):
        for name, profile in (("not a cloud database project", "- Auto continue: on\n"),
                              ("proof not passed", "- Cloud database: none\n- Cloud test: npm test\n- Home test: npm run test:leak\n")):
            with self.subTest(name):
                (self.root / "board.json").write_text(json.dumps({"jobs": []}))
                self.proven(profile)
                self.items([("Fix the crash in `src/a.py`", None), ("Fix the crash in `src/b.py`", None)])
                out = board.cmd_cloud_claim(self.root, 3, plain=True)
                self.assertEqual([c["feature"] for c in out["claimed"]], ["Fix the crash in `src/a.py`"])
                self.assertEqual(board.cmd_cloud_claim(self.root, 3, plain=True), {"claimed": []})


if __name__ == "__main__":
    unittest.main()
