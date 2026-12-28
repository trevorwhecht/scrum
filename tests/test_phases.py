"""Job 3391: a phased project (project.md `- Phases: <plan file>`) gives every new backlog line a `{phase:N}` marker
and every job made directly a `phase` on its board row; phase_tick marks the lines still without one; phase-set and
phase-check correct and report them. Jev is always mocked: a test never reaches the network or the Keychain."""
import io, os, re, sys, tempfile, time, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.pop("SCRUM_SHOP", None)  # a shop Mac sets it; backlog-add without --job is refused there (job 1504)
os.environ.pop("CLAUDE_CODE_REMOTE", None)
os.environ.pop("SCRUM_API_WORKER", None)
os.environ.setdefault("SCRUM_REGISTRY", os.path.join(tempfile.mkdtemp(), "projects.json"))  # never the real home
os.environ.setdefault("SCRUM_PULSE", os.path.join(tempfile.mkdtemp(), "pulse.log"))  # never the real pulse.log
os.environ.setdefault("SCRUM_USAGE", os.path.join(os.devnull, "no-usage.json"))
os.environ["SCRUM_MUTE"] = "1"
os.environ["SCRUM_IDLE_CLEANUP"] = "0"
os.environ["SCRUM_PS"] = os.devnull
os.environ["SCRUM_FREE_RAM"] = "100"
os.environ["SCRUM_VM_PRESSURE"] = "1"
os.environ["SCRUM_SWAP_PCT"] = "1"
os.environ["SCRUM_CPU_BUSY_PCT"] = "1"
os.environ["SCRUM_CPU_LOAD_PCT"] = "1"
os.environ["SCRUM_NET_UP"] = "1"
os.environ["SCRUM_FREE_DISK_GB"] = "1000"
os.environ["SCRUM_SIZE_JEV"] = os.devnull  # a now add sorts to build with no live Jev call
import board, jev  # noqa: E402

PLAN = """# billmeez — Master Plan (phased)

## Decisions locked (with their reasoning docs)
Phase talk in a non-phase section.

## Phase 0 — spikes (days, not weeks; run against staging)
Spike the tenant router and the theme engine prototype.

## Phase 1 — fork and foundation (first code)
Fork the repository and lay the database schema foundations.

## Phase 2 — signup and isolation
Google sign-in, owner signup, tenant isolation and login.

## Phase 3 — theming and storefront sections
Storefront sections, the theme picker and the owner policies page.

## Phase 4 — platform billing
Stripe subscription billing for shop owners.

## Phase 5 — AI builder v1 (paid add-on, after billing)
An assistant chat that builds the storefront for the owner.

## Phase 6 — growth surface (v1.5+, order flexible)
Art rate suggestions, referrals and growth experiments.

## What is deliberately NOT planned yet
Nothing here.
"""


def picked(name, confidence=0.8):
    """A jev.choice return value."""
    return name, {"choice": name, "confidence": confidence}


class PhaseBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "billmeez"
        self.root = self.repo / "scrum"
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "backlog.md").write_text("# Backlog\n")
        (self.repo / "docs" / "architecture").mkdir(parents=True)
        (self.repo / "docs" / "architecture" / "plan.md").write_text(PLAN)
        (self.root / "project.md").write_text("# Project\n- Test: none\n- Phases: docs/architecture/plan.md\n")
        self.choice = mock.Mock(side_effect=AssertionError("unexpected Jev call"))
        for p in (mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(Path(tmp.name) / "projects.json"),
                                               "SCRUM_COOLDOWN": str(Path(tmp.name) / "no-cooldown")}),
                  mock.patch.object(jev, "choice", self.choice),
                  mock.patch.object(jev, "api_key", side_effect=AssertionError("no Keychain in tests"))):
            p.start()
            self.addCleanup(p.stop)

    def lines(self):
        return (self.root / "backlog.md").read_text().splitlines()

    def line_of(self, text):
        return next(l for l in self.lines() if f" {text} " in l + " " or l.endswith(text))

    def write_backlog(self, *lines):
        (self.root / "backlog.md").write_text("# Backlog\n" + "".join(f"{l}\n" for l in lines))


class AddPhaseTest(PhaseBase):
    # criterion 1
    def test_add_marks_phase_and_keeps_text(self):
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 2", 0.74)
        spec = board.spec_path(self.root, "Google sign-in for owners")
        spec.parent.mkdir(exist_ok=True)
        spec.write_text("# Pre-written\n")
        items = board.backlog_op(self.root, "add", text="Google sign-in for owners")
        new = items[-1]
        self.assertEqual((new["text"], new["phase"], new["phaseWhy"], new["phaseLabel"]),
                         ("Google sign-in for owners", 2, "", "Phase 2: signup and isolation"))
        self.assertRegex(self.lines()[-1], r"^- \[ \] Google sign-in for owners \{#[a-z0-9]{4}\} \{on:\d{4}-\d{2}-\d{2}\} \{phase:2\}$")
        self.assertEqual(board.spec_path(self.root, new["text"]).read_text(), "# Pre-written\n")  # its spec is still found
        self.assertEqual(self.choice.call_count, 1)
        # duplicate refusal and unless_open: nothing written, as before
        before = self.lines()
        self.assertIsNone(board.backlog_op(self.root, "add", text="Google sign-in again", unless_open="Google sign-in"))
        self.assertIsNone(board.backlog_op(self.root, "add", text="Google sign-in later", unless_any="sign-in for owners"))
        self.assertEqual(self.choice.call_count, 1)  # a refused add asks Jev nothing
        board.backlog_op(self.root, "add", text="Fix the export (from 042-x)")
        self.assertEqual(self.choice.call_count, 2)
        self.assertIsNone(board.backlog_op(self.root, "add", text="Fix the export (from 042-x)"))
        self.assertEqual(self.choice.call_count, 2)
        self.assertEqual(len(self.lines()), len(before) + 1)
        # the CLI's cmd_backlog_add, an agent item
        self.choice.return_value = picked("Phase 3")
        self.assertEqual(board.cmd_backlog_add(self.root, ["Owner policies page"]), ["Owner policies page"])
        self.assertTrue(self.lines()[-1].endswith(" {phase:3}"), self.lines()[-1])
        # claiming: the claimed line keeps its marker, its text and its spec
        job = board.cmd_next(self.root, index=0)
        self.assertEqual(job["feature"], "Google sign-in for owners")
        first = board.read_backlog(self.root)[1][0]
        self.assertEqual((first["done"], first["phase"], first["job"]), (True, 2, job["id"]))
        self.assertRegex(self.lines()[1], r" \{phase:2\} → " + re.escape(job["id"]) + "$")
        self.assertEqual((self.root / "jobs" / job["id"] / "spec.md").read_text(), "# Pre-written\n")

    def test_requeue_keeps_the_phase(self):
        self.write_backlog("- [ ] Theme picker {#ab12} {phase:3 closest: set by hand}")
        job = board.cmd_next(self.root, index=0)
        board.cmd_abort(self.root, job["id"], requeue=True, reason="requeue: try later")  # the line reopens in place
        item = [i for i in board.read_backlog(self.root)[1] if not i["done"]][0]
        self.assertEqual((item["text"], item["phase"], item["phaseWhy"]), ("Theme picker", 3, "set by hand"))
        job = board.cmd_next(self.root, index=0)
        (self.root / "jobs" / job["id"] / "feature.md").write_text("Theme picker, with the spec's extra words\n")
        board.cmd_abort(self.root, job["id"], requeue=True, reason="requeue: try later")  # a new line from feature.md
        item = [i for i in board.read_backlog(self.root)[1] if not i["done"]][0]
        self.assertEqual((item["text"], item["phase"], item["phaseWhy"]),
                         ("Theme picker, with the spec's extra words", 3, "set by hand"))
        self.choice.assert_not_called()

    def test_requeue_of_a_direct_job_keeps_its_phase(self):
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 1", 0.2)
        job_id = board.cmd_new(self.root, "Fork the repo")
        board.cmd_phase_set(self.root, job_id, 4, "billing first")
        calls = self.choice.call_count
        board.cmd_abort(self.root, job_id, requeue=True, reason="requeue: try later")
        item = [i for i in board.read_backlog(self.root)[1] if not i["done"]][0]
        self.assertEqual((item["phase"], item["phaseWhy"]), (4, "billing first"))
        self.assertEqual(board.assign_phases(self.root), [])  # a second pass finds nothing to mark
        self.assertEqual(self.choice.call_count, calls)

    def test_backlog_spec_followup_gets_phase(self):
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 4")
        d = self.root / "jobs" / "095-big" / "followups"
        d.mkdir(parents=True)
        (d / "a.md").write_text("Backlog: new\nItem: Bill owners monthly\n\n# Billing\nDo it.\n")
        (d / "b.md").write_text("Backlog: add\nItem: Subscription receipts\n")
        out = board.cmd_backlog_spec(self.root, "095-big")
        self.assertEqual(out["added"], ["Bill owners monthly (from 095-big)", "Subscription receipts"])
        items = board.read_backlog(self.root)[1]
        self.assertEqual([(i["text"], i["phase"]) for i in items],
                         [("Bill owners monthly (from 095-big)", 4), ("Subscription receipts", 4)])
        self.assertEqual(self.lines()[1], "- [ ] Bill owners monthly (from 095-big) {phase:4}")
        self.assertEqual(board.spec_path(self.root, items[0]["text"]).read_text(), "# Billing\nDo it.\n")
        # a rerun adds no copy and asks Jev nothing new for the held line
        calls = self.choice.call_count
        board.cmd_backlog_spec(self.root, "095-big")
        self.assertEqual(len(board.read_backlog(self.root)[1]), 2)
        self.assertEqual(self.choice.call_count, calls)

    def test_marker_round_trips_with_other_markers(self):
        lines = ["- [ ] [3] Theme picker {phase:3 closest: no phase clearly covers it} {#ab12} {p:4} {needs #cd34} {by:t} <!-- small -->",
                 "- [ ] Theme picker two {#ef56} {by:t} {phase:3} {p:2} {setup: log in; upload}",
                 "- [x] Done one {#gh78} {phase:5} → 123-done-one",
                 "- [ ] Prose that says {phase:9} in the middle and goes on {#ij90}",
                 "- [ ] Arrow in the note {#kl12} {phase:2 closest: moved → 123-abc}"]
        self.write_backlog(*lines)
        items = board.read_backlog(self.root)[1]
        a, b, c, d, e = items
        self.assertEqual((e["text"], e["phaseWhy"], e["job"], e["done"]), ("Arrow in the note", "moved → 123-abc", None, False))
        self.assertEqual((a["text"], a["phase"], a["phaseWhy"], a["id"], a["priority"], a["needs"], a["by"], a["points"], a["why"]),
                         ("Theme picker", 3, "no phase clearly covers it", "ab12", 4, ["cd34"], "t", 3, "small"))
        self.assertEqual((b["text"], b["phase"], b["phaseWhy"], b["priority"], b["setup"]),
                         ("Theme picker two", 3, "", 2, ["log in", "upload"]))
        self.assertEqual((c["text"], c["phase"], c["job"], c["done"]), ("Done one", 5, "123-done-one", True))
        self.assertEqual((d["text"], d.get("phase")), ("Prose that says {phase:9} in the middle and goes on", None))
        for item in items:  # format_item then read again gives the same item
            self.write_backlog(board.format_item(item))
            back = board.read_backlog(self.root)[1][0]
            self.assertEqual({k: v for k, v in back.items() if k not in ("index", "line")},
                             {k: v for k, v in item.items() if k not in ("index", "line")})
        # the other ops keep the marker: priority splice, setup-done, edit
        self.write_backlog(*lines)
        board.backlog_op(self.root, "priority", id="ef56", priority=5)
        board.backlog_op(self.root, "setup-done", index=1)
        board.backlog_op(self.root, "edit", id="ab12", text="Theme picker, bigger")
        items = board.read_backlog(self.root)[1]
        self.assertEqual([(i["text"], i.get("phase"), i.get("phaseWhy")) for i in items[:2]],
                         [("Theme picker, bigger", 3, "no phase clearly covers it"), ("Theme picker two", 3, "")])
        self.assertEqual((items[1]["priority"], items[1]["setup"]), (5, []))

    def test_unphased_project_unchanged(self):
        cases = {"no Phases line": "# Project\n- Test: none\n",
                 "missing plan": "# Project\n- Phases: docs/architecture/nope.md\n",
                 "no Phase headings": "# Project\n- Phases: docs/architecture/flat.md\n"}
        (self.repo / "docs" / "architecture" / "flat.md").write_text("# Plan\n\n## Gate A\nText.\n\n## Later\nMore.\n")
        for name, project in cases.items():
            with self.subTest(name):
                (self.root / "project.md").write_text(project)
                self.write_backlog()
                self.assertEqual(board.phase_plan(self.root), [])
                self.assertIsNone(board.pick_phase(self.root, "Google sign-in, Phase 2"))
                items = board.backlog_op(self.root, "add", text="Google sign-in")
                self.assertNotIn("phase", items[-1])
                self.assertNotIn("phaseLabel", items[-1])
                self.assertNotIn("{phase", (self.root / "backlog.md").read_text())
                job_id = board.cmd_new(self.root, "A direct job")
                self.assertNotIn("phase", board.find(board.read_board(self.root), job_id))
        self.choice.assert_not_called()


class PickPhaseTest(PhaseBase):
    # criterion 2
    def test_named_phase_wins(self):
        self.assertEqual(board.pick_phase(self.root, "Move the Phase 3 theme work first"), (3, ""))
        self.assertEqual(board.pick_phase(self.root, "phase 5 and Phase 5 again"), (5, ""))
        self.choice.assert_not_called()
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 4", 0.9)
        self.assertEqual(board.pick_phase(self.root, "Everything from Phase 2 to 6"), (4, ""))  # a range is two phases
        self.assertEqual(board.pick_phase(self.root, "Phase 1 and Phase 2 both"), (4, ""))
        self.assertEqual(board.pick_phase(self.root, "Phase 9 is not in the plan"), (4, ""))
        self.assertEqual(self.choice.call_count, 3)
        state, _instructions, options = self.choice.call_args.args
        self.assertEqual(state, "Phase 9 is not in the plan")
        self.assertEqual(list(options), [f"Phase {n}" for n in range(7)])
        self.assertTrue(options["Phase 2"].startswith("## Phase 2 — signup and isolation\n"), options["Phase 2"])
        self.assertIn("Google sign-in", options["Phase 2"])
        self.assertEqual(self.choice.call_args.kwargs, {"timeout": 5})

    def test_repeated_phase_heading_keeps_the_first(self):
        (self.repo / "docs" / "architecture" / "plan.md").write_text(PLAN + "\n## Phase 2 — signup, again\nOld notes.\n")
        self.assertEqual([n for n, _, _ in board.phase_plan(self.root)], [0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(board.phase_label(self.root, 2), "Phase 2: signup and isolation")

    def test_option_text_is_heading_plus_600_chars(self):
        long = PLAN.replace("Stripe subscription billing for shop owners.", "word " * 400)
        (self.repo / "docs" / "architecture" / "plan.md").write_text(long)
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 4")
        board.pick_phase(self.root, "billing")
        option = self.choice.call_args.args[2]["Phase 4"]
        self.assertEqual(option, "## Phase 4 — platform billing\n" + ("word " * 400)[:600])

    def test_low_confidence_marks_closest(self):
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 6", 0.36)
        self.assertEqual(board.pick_phase(self.root, "Suggest an art rate"), (6, "no phase clearly covers it"))
        self.choice.return_value = picked("Phase 6", 0.5)
        self.assertEqual(board.pick_phase(self.root, "Suggest an art rate"), (6, ""))
        self.choice.return_value = ("Phase 5", {"choice": "Phase 5"})  # no confidence given: not sure
        self.assertEqual(board.pick_phase(self.root, "AI help chat"), (5, "no phase clearly covers it"))
        self.choice.return_value = picked("Phase 5", 0.22)
        items = board.backlog_op(self.root, "add", text="AI help chat")
        self.assertEqual((items[-1]["phase"], items[-1]["phaseWhy"]), (5, "no phase clearly covers it"))
        self.assertTrue(self.lines()[-1].endswith(" {phase:5 closest: no phase clearly covers it}"), self.lines()[-1])
        self.assertEqual(items[-1]["phaseLabel"], "Phase 5: AI builder")

    def test_jev_failure_still_assigns_phase(self):
        for err in (jev.JevError("no TYPESAFE_API_KEY"), jev.JevError("timed out after 5s"), jev.JevError("network error: x")):
            with self.subTest(str(err)):
                self.choice.side_effect = err
                self.assertEqual(board.pick_phase(self.root, "Stripe billing for shop owners"),
                                 (4, "picked by matching words, Jev unavailable"))
        # no word shared with any phase: the lowest number, still a phase
        self.assertEqual(board.pick_phase(self.root, "zzz qqq"), (0, "picked by matching words, Jev unavailable"))
        # a tie goes to the lowest number: "storefront" is in Phase 3 and Phase 5
        self.assertEqual(board.pick_phase(self.root, "storefront"), (3, "picked by matching words, Jev unavailable"))
        items = board.backlog_op(self.root, "add", text="Stripe billing for shop owners")
        self.assertTrue(self.lines()[-1].endswith(" {phase:4 closest: picked by matching words, Jev unavailable}"))
        self.assertEqual(items[-1]["phase"], 4)

    def test_pick_runs_outside_the_board_lock(self):
        held = []

        def check(*a, **k):
            lock = self.root / ".board.lock"
            import fcntl
            with open(lock, "a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f, fcntl.LOCK_UN)
                    held.append(False)
                except BlockingIOError:
                    held.append(True)
            return picked("Phase 2")
        self.choice.side_effect = check
        board.backlog_op(self.root, "add", text="Google sign-in")
        board.cmd_new(self.root, "Owner signup")
        self.assertEqual(held, [False, False])


class ReplyPhaseTest(PhaseBase):
    # criterion 3
    def setUp(self):
        super().setUp()
        import serve
        self.serve = serve
        for p in (mock.patch.object(serve, "estimate"), mock.patch.object(serve, "spawn", return_value="runs/x.log"),
                  mock.patch.object(serve, "run_terminal", side_effect=AssertionError("no Terminal in tests")),
                  mock.patch.object(board, "spawn_estimates")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.wait_drained)  # runs before the temp dir cleanup: a drain still writing makes it fail

    def wait_drained(self):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            with self.serve.SPOOL_LOCK:
                if str(self.root) not in self.serve.SPOOL_DRAINING:
                    return
            time.sleep(0.05)
        self.fail(f"backlog spool drain still running for {self.root}")

    def route(self, body):
        return self.serve.Handler.route(None, "billmeez", self.root, "/backlog", body)

    def wait_line(self, text):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if hit := [l for l in self.lines() if f"] {text} " in l]:
                return hit[0]
            time.sleep(0.05)
        self.fail(f"no line for {text!r}: {self.lines()}")

    def test_async_add_reply_and_line_share_phase(self):
        self.choice.side_effect = [picked("Phase 2"), picked("Phase 4")]  # a second pick would answer Phase 4
        code, out = self.route({"op": "add", "text": "Google sign-in", "async": True})
        self.assertEqual((code, out["queued"], out["phase"], out["phaseWhy"], out["phaseLabel"]),
                         (202, True, 2, "", "Phase 2: signup and isolation"))
        line = self.wait_line("Google sign-in")
        self.assertTrue(line.endswith(" {phase:2}"), line)
        self.assertIn(f"{{#{out['id']}}}", line)
        self.assertEqual(self.choice.call_count, 1)
        # the plain dashboard add answers the item list, its new item naming the phase
        self.choice.side_effect = [picked("Phase 5", 0.2)]
        code, items = self.route({"op": "add", "text": "AI help chat"})
        self.assertEqual((code, items[-1]["phaseLabel"], items[-1]["phaseWhy"]),
                         (200, "Phase 5: AI builder", "no phase clearly covers it"))
        # a digest add goes through the same add
        self.choice.side_effect = [picked("Phase 4")]
        self.serve.queue_digest_item(self.root, "Digest: Stripe billing retries", "# spec\n")
        self.assertTrue(self.wait_line("Digest: Stripe billing retries").endswith(" {phase:4}"))

    def test_spool_line_without_a_good_phase_is_picked_at_drain(self):
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 4")
        for n, bad in enumerate(("bad", [2], ["2", ""], [True, ""], None)):
            with self.subTest(bad=bad):
                entry = {"text": f"Stripe billing {n}", "top": False, "id": f"sp{n:02d}"}
                if bad is not None:
                    entry["phase"] = bad
                self.serve.spool_backlog_add(self.root, entry)
                self.assertTrue(self.wait_line(f"Stripe billing {n}").endswith(" {phase:4}"))
        self.assertEqual(self.choice.call_count, 5)
        self.serve.spool_backlog_add(self.root, {"text": "Stripe billing kept", "top": False, "id": "sp99", "phase": [6, "a {why}"]})
        self.assertTrue(self.wait_line("Stripe billing kept").endswith(" {phase:6 closest: a why}"))
        self.assertEqual(self.choice.call_count, 5)

    def test_new_job_gets_phase(self):
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 2")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            board.main(["--dir", str(self.root), "new", "Owner signup"])
        job_id = out.getvalue().strip()
        self.assertRegex(job_id, r"^\d{3,}-owner-signup$")  # stdout is the id alone
        self.assertIn("Phase 2: signup and isolation", err.getvalue())
        row = board.find(board.read_board(self.root), job_id)
        self.assertEqual((row["phase"], row["phaseWhy"]), (2, ""))
        # CLI backlog-add names the phase on stderr too
        self.choice.return_value = picked("Phase 6", 0.3)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            board.main(["--dir", str(self.root), "backlog-add", "Suggest an art rate"])
        self.assertIn("Phase 6: growth surface (closest: no phase clearly covers it)", err.getvalue())
        self.assertEqual(out.getvalue(), "")
        # a phone add started now: picked from the whole request, on the row and in the reply
        self.choice.return_value = picked("Phase 3", 0.3)
        text = "Theme the storefront sections so each owner can pick colours. (via phone chat)"
        code, reply = self.route({"op": "add", "text": text, "urgency": "now"})
        self.assertEqual((code, reply["phase"], reply["phaseWhy"], reply["phaseLabel"]),
                         (202, 3, "no phase clearly covers it", "Phase 3: theming and storefront sections"))
        self.assertEqual(self.choice.call_args.args[0], text)
        row = board.find(board.read_board(self.root), reply["id"])
        self.assertEqual((row["phase"], row["phaseWhy"]), (3, "no phase clearly covers it"))

    def test_merge_edit_assigns_missing_phase(self):
        self.write_backlog("- [ ] Dark mode toggle {#x1ab}")
        self.choice.side_effect = [picked("Phase 3")]
        code, items = self.route({"op": "edit", "id": "x1ab", "text": "Dark mode toggle Also: on the storefront"})
        self.assertEqual((code, items[0]["text"], items[0]["phase"], items[0]["phaseLabel"]),
                         (200, "Dark mode toggle Also: on the storefront", 3, "Phase 3: theming and storefront sections"))
        code, items = self.route({"op": "edit", "id": "x1ab", "text": "Dark mode toggle Also: and the footer"})
        self.assertEqual(items[0]["phase"], 3)  # it has one: kept, no second pick
        self.assertEqual(self.choice.call_count, 1)


class PhaseTickTest(PhaseBase):
    # criterion 4
    def setUp(self):
        super().setUp()
        import serve
        self.serve = serve

    def test_tick_marks_only_unmarked_open_lines(self):
        fixed = ["- [x] Old done thing → 001-old",
                 "- [x] Claimed thing {#cl01} → 002-claimed",
                 "- [x] Ticked by hand",
                 "- [ ] Marked already {#mk01} {phase:5 closest: picked by matching words, Jev unavailable}"]
        open_ = [f"- [ ] Open item {n} {{#o{n:03d}}}" for n in range(21)] + ["- [ ] No id line <!-- why -->"]
        self.write_backlog(*fixed, *open_)
        spec = board.spec_path(self.root, "Open item 3")
        spec.parent.mkdir(exist_ok=True)
        spec.write_text("# Pre-written\n")
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 1")
        first = self.serve.phase_tick("billmeez", self.repo, self.root)
        self.assertEqual(len(first), 20)
        self.assertEqual(self.choice.call_count, 20)
        self.assertEqual(self.lines()[1:5], fixed)  # ticked, claimed and marked lines are never touched
        self.assertEqual(self.lines()[5], "- [ ] Open item 0 {#o000} {phase:1}")
        self.assertEqual(self.lines()[-2:], ["- [ ] Open item 20 {#o020}", "- [ ] No id line <!-- why -->"])
        second = self.serve.phase_tick("billmeez", self.repo, self.root)
        self.assertEqual([(m["text"], m["phase"]) for m in second], [("Open item 20", 1), ("No id line", 1)])
        self.assertEqual(self.lines()[-1], "- [ ] No id line {phase:1} <!-- why -->")
        before, calls = (self.root / "backlog.md").read_text(), self.choice.call_count
        self.assertEqual(self.serve.phase_tick("billmeez", self.repo, self.root), [])  # all marked: nothing written
        self.assertEqual(((self.root / "backlog.md").read_text(), self.choice.call_count), (before, calls))
        self.assertEqual(board.spec_path(self.root, board.read_backlog(self.root)[1][7]["text"]).read_text(), "# Pre-written\n")
        items = board.read_backlog(self.root)[1]
        self.assertEqual(items[7]["text"], "Open item 3")
        self.assertTrue(all("phase" in i for i in items if not i["done"]))
        self.assertNotIn("phase", items[0])  # the done line stays unmarked

    def test_tick_keeps_concurrent_edit(self):
        self.write_backlog("- [ ] Edited meanwhile {#aa01}", "- [ ] Marked meanwhile {#aa02}", "- [ ] Claimed meanwhile {#aa03}",
                           "- [ ] Left alone {#aa04}")
        later = ["- [ ] Edited by Trevor {#aa01}", "- [ ] Marked meanwhile {#aa02} {phase:4}",
                 "- [x] Claimed meanwhile {#aa03} → 009-claimed", "- [ ] Left alone {#aa04}"]

        def edit(*a, **k):
            if self.choice.call_count == 4:  # every pick is made; the file changes before the write
                self.write_backlog(*later)
            return picked("Phase 2")
        self.choice.side_effect = edit
        out = self.serve.phase_tick("billmeez", self.repo, self.root)
        self.assertEqual([m["id"] for m in out], ["aa04"])
        self.assertEqual(self.lines()[1:], later[:3] + ["- [ ] Left alone {#aa04} {phase:2}"])

    def test_tick_skips_a_line_whose_id_or_state_changed(self):
        self.write_backlog("- [ ] Same text {#cc01}", "- [ ] Ticked meanwhile {#cc02}", "- [ ] Claimed open {#cc03}")
        later = ["- [ ] Same text {#cc09}", "- [x] Ticked meanwhile {#cc02}", "- [ ] Claimed open {#cc03} → 010-claimed"]

        def edit(*a, **k):
            if self.choice.call_count == 3:
                self.write_backlog(*later)
            return picked("Phase 2")
        self.choice.side_effect = edit
        self.assertEqual(self.serve.phase_tick("billmeez", self.repo, self.root), [])
        self.assertEqual(self.lines()[1:], later)

    def test_tick_unphased_or_worker_writes_nothing(self):
        self.write_backlog("- [ ] Open thing {#bb01}")
        with mock.patch.dict(os.environ, {"SCRUM_SHOP": "1"}):
            self.assertEqual(self.serve.phase_tick("billmeez", self.repo, self.root), [])
        (self.root / "project.md").write_text("# Project\n")
        self.assertEqual(self.serve.phase_tick("billmeez", self.repo, self.root), [])
        self.assertEqual(self.lines(), ["# Backlog", "- [ ] Open thing {#bb01}"])
        self.choice.assert_not_called()

    def test_tick_runs_on_the_slow_thread(self):
        src = Path(self.serve.__file__).read_text()
        self.assertTrue('("phase tick", lambda: phase_tick(project, repo, root))' in src, "slow_ticks_bg has no phase tick step")


class PhaseCommandTest(PhaseBase):
    # criterion 5
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = board.main(["--dir", str(self.root), *args])
        except SystemExit as e:
            code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_phase_set(self):
        self.write_backlog("- [ ] Theme picker {#ab12} {p:4} {phase:3 closest: no phase clearly covers it} <!-- small -->",
                           "- [ ] Unmarked {#cd34}")
        code, out, _ = self.run_cli("phase-set", "#ab12", "5")
        self.assertIn(code, (0, None))
        self.assertIn("Phase 5: AI builder", out)
        self.assertEqual(self.lines()[1], "- [ ] Theme picker {#ab12} {p:4} {phase:5} <!-- small -->")  # closest note removed
        self.run_cli("phase-set", "cd34", "2", "--why", "Trevor said {so} in chat")
        self.assertEqual(self.lines()[2], "- [ ] Unmarked {#cd34} {phase:2 closest: Trevor said so in chat}")
        self.assertEqual(board.read_backlog(self.root)[1][1]["phaseWhy"], "Trevor said so in chat")
        # a job made directly
        self.choice.side_effect = None
        self.choice.return_value = picked("Phase 1", 0.2)
        job_id = board.cmd_new(self.root, "Fork the repo")
        self.run_cli("phase-set", job_id, "0")
        row = board.find(board.read_board(self.root), job_id)
        self.assertEqual((row["phase"], row["phaseWhy"]), (0, ""))
        self.run_cli("phase-set", job_id, "4", "--why", "billing first")
        row = board.find(board.read_board(self.root), job_id)
        self.assertEqual((row["phase"], row["phaseWhy"]), (4, "billing first"))
        # refusals write nothing
        backlog, jobs = (self.root / "backlog.md").read_text(), (self.root / "board.json").read_text()
        for args, words in ((("#ab12", "7"), "0 to 6"), (("#ab12", "-1"), "0 to 6"), (("#zz99", "2"), "no backlog item or job"),
                            (("999-nope", "2"), "no backlog item or job"), ((f"#{job_id}", "2"), "no backlog item or job")):
            with self.subTest(args):
                code, out, err = self.run_cli("phase-set", *args)
                self.assertNotIn(code, (0, None))
                self.assertIn(words, f"{code} {err}")
        (self.root / "project.md").write_text("# Project\n")
        code, _, err = self.run_cli("phase-set", "#ab12", "2")
        self.assertNotIn(code, (0, None))
        self.assertIn("not phased", f"{code} {err}")
        self.assertEqual(((self.root / "backlog.md").read_text(), (self.root / "board.json").read_text()), (backlog, jobs))

    def test_phase_check_exit_codes(self):
        self.write_backlog("- [ ] One {#aa01} {phase:1}", "- [x] Done unmarked → 001-x", "- [x] Ticked by hand",
                           "- [ ] Two {#aa02} {phase:2 closest: why}")
        before = (self.root / "backlog.md").read_text()
        code, out, _ = self.run_cli("phase-check")
        self.assertEqual(code, 0)
        self.write_backlog("- [ ] One {#aa01} {phase:1}", "- [ ] Lacks one {#aa03}", "- [ ] Lacks too")
        before = (self.root / "backlog.md").read_text()
        code, out, _ = self.run_cli("phase-check")
        self.assertEqual(code, 1)
        self.assertIn("#aa03 Lacks one", out)
        self.assertIn("Lacks too", out)
        self.assertNotIn("One", out)
        self.assertEqual((self.root / "backlog.md").read_text(), before)
        (self.root / "project.md").write_text("# Project\n")
        code, out, err = self.run_cli("phase-check")
        self.assertEqual(code, 75)
        self.assertIn("not phased", out + err)
        self.assertEqual((self.root / "backlog.md").read_text(), before)
        self.choice.assert_not_called()


class StopsRuleTest(unittest.TestCase):
    # criterion 6
    def test_stops_rule_names_phases(self):
        stops = (ROOT / "skills" / "trevskills-scrum" / "lanes" / "stops.md").read_text()
        line = next((l for l in stops.splitlines() if l.startswith("- **Phase words:**")), "")
        for phrase in ("whose project.md has a `- Phases:` line", "never write version 1, version 2, v1 or v2 about its work",
                       "in a question, stop.md or project.md", "name the master plan phase",
                       "a product or API version name (Instagram API v2) stays"):
            self.assertIn(phrase, line, phrase)


if __name__ == "__main__":
    unittest.main()
