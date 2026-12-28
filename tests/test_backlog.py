import hashlib, io, json, os, re, subprocess, sys, tempfile, unittest
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "trevskills-scrum"))
os.environ.pop("SCRUM_SHOP", None)  # a shop Mac sets it; backlog-add without --job is refused there (job 1504)
os.environ.pop("CLAUDE_CODE_REMOTE", None)  # a cloud session sets it; same refusal
os.environ.pop("SCRUM_API_WORKER", None)  # a Managed Agents session exports it; same refusal
import board, jev  # noqa: E402


class BacklogTest(unittest.TestCase):
    def setUp(self):
        hc = mock.patch.object(board, "HEAVY_PER_MAC", 99)  # job 1314: these fixtures start many default-lane jobs; HeavyCap tests keep the real cap
        hc.start()
        self.addCleanup(hc.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "scrum"
        self.root.mkdir()
        # an empty registry keeps finish_first off the real projects' live jobs
        patch = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(Path(self.tmp.name) / "projects.json"),
                                              "SCRUM_COOLDOWN": str(Path(self.tmp.name) / "no-cooldown")})  # never this Mac's real cool-down flag
        patch.start()
        self.addCleanup(patch.stop)
        (self.root / "backlog.md").write_text(
            "# Backlog\n"
            "- [x] Old thing → 001-old-thing\n"
            "- [ ] [5] Add CSV export <!-- touches orders API and UI -->\n"
            "- [ ] Dark mode\n"
            "some note the user wrote\n"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def text(self):
        return re.sub(r" \{on:\d{4}-\d{2}-\d{2}\}", "", (self.root / "backlog.md").read_text())  # the add date is pinned in AddDateTest

    def test_item_text_over_item_max_is_refused_not_cut(self):
        long = "x" * (board.ITEM_MAX + 1)
        before = self.text()
        with self.assertRaisesRegex(SystemExit, rf"{board.ITEM_MAX + 1} characters.*{board.ITEM_MAX}"):
            board.backlog_op(self.root, "add", text=long)
        with self.assertRaisesRegex(SystemExit, "over the"):
            board.backlog_op(self.root, "edit", index=1, text=long)
        self.assertEqual(self.text(), before)
        board.backlog_op(self.root, "add", text="y" * board.ITEM_MAX)

    def test_over_cap_add_call_writes_nothing(self):
        before, long = self.text(), "z" * (board.ITEM_MAX + 1)
        for items in (["Fine item", long], ["Fine item", "Manual check: " + "q" * board.ITEM_MAX]):
            with self.assertRaisesRegex(SystemExit, "over the 2000 cap"):
                board.cmd_backlog_add(self.root, items)
            with self.assertRaisesRegex(SystemExit, "over the 2000 cap"):
                board.worker_add(self.root, "042-x", items)
            with self.assertRaisesRegex(SystemExit, "over the 2000 cap"):
                board.main(["--dir", str(self.root), "manual-add", *items])
        self.assertEqual(self.text(), before)
        self.assertFalse((self.root / "manual-checks.md").exists())
        self.assertFalse((self.root / "jobs" / "042-x").exists())

    def test_backlog_spec_over_cap_writes_nothing(self):
        before = self.text()
        near = "n" * (board.ITEM_MAX - 5)  # fits alone; the ` (from 095-bigboy)` suffix pushes it over
        self.followup("a.md", "Backlog: new\nItem: Short one\n\nbody\n")
        self.followup("b.md", f"Backlog: new\nItem: {near}\n\nbody\n")
        with self.assertRaises(SystemExit) as e:
            board.cmd_backlog_spec(self.root, self.JOB)
        for part in ("b.md", f"{board.ITEM_MAX + 13} characters", "2000 cap"):
            self.assertIn(part, str(e.exception))
        self.assertEqual(self.text(), before)
        self.assertFalse((self.root / "backlog-specs").exists())
        self.followup("b.md", "Backlog: new\nItem: Shortened\n\nbody\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], ["Short one (from 095-bigboy)", "Shortened (from 095-bigboy)"])

    def test_job_notes_refuse_over_cap(self):
        job = board.cmd_new(self.root, "noted")
        long = "n" * (board.ITEM_MAX + 1)
        for action in ("rework", "discuss"):
            with self.assertRaisesRegex(SystemExit, "2001 characters, over the 2000 cap"):
                board.log_note(self.root, job, action, long)
        self.assertFalse((self.root / "questions.log").exists())
        board.log_note(self.root, job, "rework", "n" * board.ITEM_MAX)
        self.assertTrue((self.root / "questions.log").exists())

    def test_reopen_and_roadmap_insert_refuse_over_cap(self):
        old = board.cmd_new(self.root, "old")
        board.cmd_abort(self.root, old, False)
        before, long = self.text(), "r" * (board.ITEM_MAX + 1)
        rm = self.root / "roadmap.md"
        rm.write_text("# Roadmap\n\n## P1 Phase\n- [ ] S1 standard: First\n")
        rm_before = rm.read_text()
        with self.assertRaisesRegex(SystemExit, "2001 characters, over the 2000 cap"):
            board.cmd_reopen(self.root, old, long)
        with self.assertRaisesRegex(SystemExit, "2001 characters, over the 2000 cap"):
            board.cmd_roadmap_insert(self.root, 1, 0, "standard", long)
        self.assertEqual([j["id"] for j in board.read_board(self.root)["jobs"]], [old])
        self.assertFalse(board.find(board.read_board(self.root), old).get("reopened_to"))
        self.assertEqual((rm.read_text(), self.text()), (rm_before, before))

    def plain(self):  # the text without the {#id} every new item gets (job 679)
        return re.sub(r" \{#[a-z0-9]{4}\}", "", self.text())

    def test_loose_item_comment_before_trailing_markers(self):
        g = board.loose_item("- [ ] [3] Text here {#abcd} <!-- why it matters {p:5} --> {p:2}")
        self.assertEqual((g[2], g[3], g[4], g[11]), ("Text here", "abcd", "2", "why it matters {p:5}"))
        g = board.loose_item("- [ ] Text <!-- why --> {#abcd}")
        self.assertEqual((g[2], g[3], g[11]), ("Text", "abcd", "why"))
        g = board.loose_item("- [ ] Text <!-- why --> prose {p:2}")  # prose after the comment: the text keeps it
        self.assertEqual(g[2], "Text <!-- why --> prose")

    def test_items_parse_points_why_done_and_job(self):
        items = board.backlog_items(self.root)
        self.assertEqual([(i["done"], i["points"], i["text"], i["why"], i["job"]) for i in items], [
            (True, None, "Old thing", None, "001-old-thing"),
            (False, 5, "Add CSV export", "touches orders API and UI", None),
            (False, None, "Dark mode", None, None),
        ])
        self.assertEqual([i["index"] for i in items], [0, 1, 2])

    def test_add_appends_and_keeps_other_lines(self):
        board.backlog_op(self.root, "add", text="  Export to PDF  ")
        self.assertTrue(self.plain().endswith("- [ ] Export to PDF\n"))
        self.assertIn("some note the user wrote\n", self.plain())
        self.assertRegex(board.backlog_items(self.root)[-1]["id"], r"^[a-z0-9]{4}$")

    def test_manual_check_item_goes_to_manual_checks_not_backlog(self):
        board.cmd_backlog_add(self.root, ["manual check: look at the footer reel (from 078)", "Normal item"])
        self.assertNotIn("footer reel", self.plain())
        self.assertIn("Normal item", self.plain())
        manual = (self.root / "manual-checks.md").read_text()
        self.assertIn("manual check: look at the footer reel", manual)
        self.assertNotIn("Normal item", manual)

    def test_add_rejects_empty_and_strips_comment_markers_and_newlines(self):
        with self.assertRaises(SystemExit):
            board.backlog_op(self.root, "add", text="   ")
        board.backlog_op(self.root, "add", text="evil <!-- x --> \nsecond line")
        self.assertEqual(board.backlog_items(self.root)[-1]["text"], "evil x second line")

    def test_edit_text_and_points_round_trip(self):
        board.backlog_op(self.root, "edit", index=2, text="Dark mode toggle", points=8)
        item = board.backlog_items(self.root)[2]
        self.assertEqual((item["text"], item["points"]), ("Dark mode toggle", 8))
        self.assertIn("- [ ] [8] Dark mode toggle\n", self.text())
        board.backlog_op(self.root, "edit", index=2, points=None)
        self.assertIn("- [ ] Dark mode toggle\n", self.text())

    def test_edit_rejects_non_fibonacci_points_without_writing(self):
        before = self.text()
        for bad in (4, 0, 21, "5"):
            with self.assertRaises(SystemExit):
                board.backlog_op(self.root, "edit", index=1, points=bad)
        self.assertEqual(self.text(), before)

    def _ided(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n"
            "- [x] Old thing {#aaaa} → 001-old-thing\n"
            "- [ ] [5] Add CSV export {#bbbb} <!-- touches orders API and UI -->\n"
            "- [ ] Dark mode {#cccc} {p:4} {needs #bbbb}\n"
            "some note the user wrote\n")

    def test_edit_by_id_round_trip(self):
        self._ided()
        board.backlog_op(self.root, "edit", id="cccc", text="New text", points=8)
        self.assertEqual(self.text(), "# Backlog\n"
                         "- [x] Old thing {#aaaa} → 001-old-thing\n"
                         "- [ ] [5] Add CSV export {#bbbb} <!-- touches orders API and UI -->\n"
                         "- [ ] [8] New text {#cccc} {p:4} {needs #bbbb}\n"
                         "some note the user wrote\n")

    def test_edit_by_id_survives_shift(self):
        self._ided()
        idx = 2  # Dark mode's index when the caller read the list
        board.backlog_op(self.root, "delete", index=1)  # Add CSV export goes; Dark mode is now index 1
        board.backlog_op(self.root, "add", text="Top item", top=True)  # and another item lands above it
        board.backlog_op(self.root, "edit", index=idx, id="cccc", text="Edited")  # index ignored when id given
        texts = [i["text"] for i in board.backlog_items(self.root)]
        self.assertIn("Edited", texts)
        self.assertNotIn("Dark mode", texts)
        self.assertEqual(texts, ["Top item", "Old thing", "Edited"])

    def test_edit_by_id_unknown_writes_nothing(self):
        self._ided()
        before = (self.root / "backlog.md").read_text()
        for bad in ("zzzz", "aaaa", "!!", "", 5):  # unknown, done, malformed
            with self.assertRaises(SystemExit) as cm:
                board.backlog_op(self.root, "edit", id=bad, text="X")
            self.assertIn("no open backlog item with id", str(cm.exception))
        self.assertEqual((self.root / "backlog.md").read_text(), before)

    def test_edit_by_id_validates_and_keeps_markers(self):
        self._ided()
        before = (self.root / "backlog.md").read_text()
        for kw in ({"text": "  "}, {"text": "x" * (board.ITEM_MAX + 1)}, {"points": 4}, {"points": "5"}):
            with self.assertRaises(SystemExit):
                board.backlog_op(self.root, "edit", id="cccc", **kw)
        self.assertEqual((self.root / "backlog.md").read_text(), before)
        board.backlog_op(self.root, "edit", id="cccc", text="Light mode")
        self.assertIn("- [ ] Light mode {#cccc} {p:4} {needs #bbbb}\n", self.text())

    def test_delete_and_bad_index(self):
        board.backlog_op(self.root, "delete", index=1)
        self.assertNotIn("CSV", self.text())
        for bad in (-1, 9, "1"):
            with self.assertRaises(SystemExit):
                board.backlog_op(self.root, "delete", index=bad)

    def test_move_swaps_items_and_stops_at_edges(self):
        board.backlog_op(self.root, "move", index=2, delta=-1)
        self.assertEqual([i["text"] for i in board.backlog_items(self.root)], ["Old thing", "Dark mode", "Add CSV export"])
        self.assertIn("- [ ] Dark mode\n- [ ] [5] Add CSV export", self.text())
        board.backlog_op(self.root, "move", index=0, delta=-1)  # already at top: no-op
        self.assertEqual(board.backlog_items(self.root)[0]["text"], "Old thing")

    def test_move_skips_finished_items_the_dashboard_hides(self):
        (self.root / "backlog.md").write_text("- [x] A → 001-a\n- [ ] B\n- [x] C → 002-c\n- [ ] D\n")
        board.backlog_op(self.root, "move", index=3, delta=-1)
        self.assertEqual([i["text"] for i in board.backlog_items(self.root)], ["A", "D", "C", "B"])
        board.backlog_op(self.root, "move", index=1, delta=-1)  # only finished items above: no-op
        self.assertEqual(board.backlog_items(self.root)[1]["text"], "D")

    def test_move_to_takes_that_items_place(self):
        (self.root / "backlog.md").write_text("# Backlog\n\n- [ ] A\n- [x] B → 001-b\n- [ ] C\n- [ ] D\n")
        texts = lambda: [i["text"] for i in board.backlog_items(self.root)]
        board.backlog_op(self.root, "move", index=3, to=0)  # up to the top: before A
        self.assertEqual(texts(), ["D", "A", "B", "C"])
        board.backlog_op(self.root, "move", index=0, to=3)  # down to the bottom: after C
        self.assertEqual(texts(), ["A", "B", "C", "D"])
        board.backlog_op(self.root, "move", index=0, to=2)  # drag down past a finished item: after C
        self.assertEqual(texts(), ["B", "C", "A", "D"])
        with self.assertRaises(SystemExit):
            board.backlog_op(self.root, "move", index=0, to=9)
        self.assertTrue(self.text().startswith("# Backlog\n\n- [x] B"))

    def test_estimate_fills_only_the_unestimated_matching_item(self):
        board.backlog_set_estimate(self.root, "Dark mode", 3, "one toggle and a CSS variable set")
        item = board.backlog_items(self.root)[2]
        self.assertEqual((item["points"], item["why"]), (3, "one toggle and a CSS variable set"))
        board.backlog_set_estimate(self.root, "Dark mode", 13, "late duplicate")  # already estimated: ignored
        self.assertEqual(board.backlog_items(self.root)[2]["points"], 3)

    def test_next_strips_points_and_keeps_them_on_the_done_line(self):
        out = board.cmd_next(self.root)
        self.assertEqual(out["feature"], "Add CSV export")
        self.assertIn(f"- [x] [5] Add CSV export → {out['id']} <!-- touches orders API and UI -->", self.text())

    def test_next_with_index_claims_that_item_only_if_open(self):
        out = board.cmd_next(self.root, index=2)
        self.assertEqual(out["feature"], "Dark mode")
        with self.assertRaises(SystemExit):
            board.cmd_next(self.root, index=2)  # already claimed
        with self.assertRaises(SystemExit):
            board.cmd_next(self.root, index=0)  # done item

    def test_inline_lane_and_complex_become_header_lines(self):
        item = "Fix the thing. Lane: debug \u2014 cause unknown. Complex: no \u2014 one file."
        d = self.root / "jobs" / "100-x"
        d.mkdir(parents=True)
        (d / "feature.md").write_text(board.feature_text(item))
        for key, words, want in (("Lane", board.LANES, "debug"), ("Complex", ("yes", "no"), "no")):
            self.assertEqual(board.header_value(d / "feature.md", key, words), want)
        self.assertEqual(board.feature_text("Plain item"), "Plain item\n")

    def test_inline_runs_on_becomes_header_line_and_tags_without_jev(self):
        item = "Fix the thing. Lane: simple. Runs on: main."
        d = self.root / "jobs" / "103-x"
        d.mkdir(parents=True)
        (d / "feature.md").write_text(board.feature_text(item))
        self.assertEqual(board.header_value(d / "feature.md", "Runs on", board.RUNS_ON), "main")
        self.assertEqual(board.header_in(board.feature_text(item), "Runs on", board.RUNS_ON), "main")
        self.assertEqual(board.feature_text("Fix it. Runs on: nowhere."), "Fix it. Runs on: nowhere.\n")
        job_id = board.cmd_new(self.root, "Fix the thing")
        (self.root / "jobs" / job_id / "feature.md").write_text(board.feature_text(item))
        with mock.patch.object(board, "jev_main_only", side_effect=AssertionError("Jev asked")):
            self.assertEqual(board.tag_runs_on(self.root, job_id), "main")

    def test_inline_lane_and_complex_with_trailing_punctuation(self):
        item = "Fix it. Lane: debug, re-report of job 583. Lane: standard, about 150+ lines. Complex: no."
        d = self.root / "jobs" / "101-x"
        d.mkdir(parents=True)
        (d / "feature.md").write_text(board.feature_text(item))
        self.assertEqual(board.header_value(d / "feature.md", "Lane", board.LANES), "standard")
        self.assertEqual(board.header_value(d / "feature.md", "Complex", ("yes", "no")), "no")
        d2 = self.root / "jobs" / "102-x"
        d2.mkdir()
        (d2 / "feature.md").write_text(board.feature_text("Fix it. Lane: debug, re-report of job 583"))
        self.assertEqual(board.header_value(d2 / "feature.md", "Lane", board.LANES), "debug")

    def test_clause_value_is_only_its_word(self):
        """Job 2051: a clause's header line holds only its word, never the rest of the item up to the next key."""
        out = board.feature_text("Fix X with 'Lane: fast).' inside it into a malformed Lane header line. "
                                 "Points: 1 (from 2010-a)")
        lane_lines = [ln for ln in out.splitlines() if ln.startswith("Lane:")]
        self.assertEqual(lane_lines, [])  # the quoted `Lane: fast` pins nothing (job 2056)
        out = board.feature_text("Fix the thing. Complex: no — one file. Runs on: main.")
        self.assertEqual(out.splitlines()[1:], ["Complex: no", "Runs on: main"])
        self.assertEqual(board.header_in(out, "Complex", ("yes", "no")), "no")
        self.assertEqual(board.header_in(out, "Runs on", board.RUNS_ON), "main")

    def test_runs_on_pins_only_when_its_word_ends_its_sentence(self):
        """Job 2944 (job 2887, digest 223): `Runs on: main and a non-shop job` is prose and pins nothing; `.`, `;` or the text end pins."""
        prose = "Fix the requeue so a shop-ended job requeues with Runs on: main and a non-shop job gets its own gate."
        self.assertEqual(board.feature_text(prose), prose + "\n")
        self.assertIsNone(board.header_in(board.feature_text(prose), "Runs on", board.RUNS_ON))
        for item in ("Fix the widget Runs on: main.", "Fix it. Runs on: main.", "Fix it. Runs on: main", "Fix it. Runs on: main; then more"):
            out = board.feature_text(item)
            self.assertEqual(board.header_in(out, "Runs on", board.RUNS_ON), "main", item)
            self.assertEqual([ln for ln in out.splitlines() if ln.startswith("Runs on")], ["Runs on: main"], item)

    def test_lane_dash_qualifier_kept_to_its_sentence_end(self):
        """Job 2051: `Lane: simple — mechanical ...` / `— bug, cause pinned: ...` route the simple lane (_simple_trigger,
        ESCAPE_BUG_LANE_RE), so a Lane clause keeps its em-dash qualifier, but only up to the end of its sentence."""
        out = board.feature_text("Rename x to y. Lane: simple — mechanical rename. It touches 40 files (from 1-a)")
        self.assertEqual(out.splitlines()[1:], ["Lane: simple — mechanical rename"])
        out = board.feature_text("Fix z. Lane: simple — bug, cause pinned: queue-gates.txt keeps old gates. More text")
        self.assertEqual(out.splitlines()[1:], ["Lane: simple — bug, cause pinned: queue-gates.txt keeps old gates"])
        self.assertEqual(board.feature_text("Fix it. Lane: fast — one file").splitlines()[1:], ["Lane: fast — one file"])

    def test_quoted_clause_key_pins_nothing(self):
        """Job 2056: a Lane/Complex/Runs on key inside single or double quotes pins nothing; an apostrophe is no quote."""
        for item in ('Fix "Lane: fast" parsing.', "Fix 'Lane: fast' parsing.", "Fix the 'Complex: no.' text and \"Runs on: main\"."):
            self.assertEqual(board.feature_text(item), item + "\n", item)
        for item, line in (("It doesn't matter. Lane: fast.", "Lane: fast"), ("The users' view. Complex: no.", "Complex: no"),
                           ("Fix 'x' now. Lane: debug.", "Lane: debug"), ("Say \"hi\". Runs on: main.", "Runs on: main")):
            self.assertEqual(board.feature_text(item).splitlines()[1], line, item)

    def test_quote_char_in_backticks_or_inch_mark_does_not_swallow_clause(self):
        """Job 2056 round 1: a lone quote inside a backtick span, or an inch mark after a digit, opens no quote."""
        for item, line in (("Fix parsing of `\"`. Lane: fast.", "Lane: fast"), ("Fix parsing of `'x`. Lane: fast.", "Lane: fast"),
                           ("Fix 12\" shirt. Lane: fast.", "Lane: fast"), ("Print shirts' art. Lane: fast.", "Lane: fast"),
                           ("Add rock 'n' roll. Lane: fast.", "Lane: fast")):
            self.assertEqual(board.feature_text(item).splitlines()[1], line, item)

    def test_double_quote_inside_single_quoted_span_swallows_no_clause(self):
        """Job 2061: a double quote inside a single-quoted span is text, so the real Lane and Runs on clauses after it pin."""
        out = board.feature_text("Fix 'the \" character' parsing. Lane: fast. Runs on: main.")
        self.assertEqual(out.splitlines()[1:], ["Lane: fast", "Runs on: main"])

    def test_lane_dash_qualifier_cut_before_trailing_source_note(self):
        """Job 2056: `Lane: fast — x (from 1-a)` has no closing period; the trailing `(from ..)` is no qualifier."""
        out = board.feature_text("Fix it. Lane: fast — x (from 1-a)")
        self.assertEqual(out.splitlines()[1:], ["Lane: fast — x"])

    def test_backticked_clause_key_pins_nothing(self):
        quoted = ("Builder runs on Opus: 1x, job 1570 (fit simple; simple-fit said `feature.md Lane: fast` against its "
                  "estimate). It matched the backticked `Lane: fast (feature.md)` and `Complex: no` and `Runs on: main` here.")
        self.assertEqual(board.feature_text(quoted), quoted + "\n")
        self.assertEqual(board.feature_text(quoted + " Lane: fast.").splitlines()[1], "Lane: fast")

    def test_leading_kind_goes_on_its_own_line(self):
        """Job 2010: a one-line backlog item starting `Kind: <kind>` (then a space, `.` or `:`) gets the kind on its own
        line and the rest on the next, so edit_kind / ops_kind (whole-line matches) read it."""
        cases = (("Kind: edit-photo Make a back photo of the Blush Oil Wash hoodie",
                  "Kind: edit-photo\nMake a back photo of the Blush Oil Wash hoodie\n"),
                 ("Kind: edit-vector. Billmeez logo as a vector", "Kind: edit-vector\nBillmeez logo as a vector\n"),
                 ("Kind: ops-data datafix: rerun the colour fix", "Kind: ops-data\ndatafix: rerun the colour fix\n"),
                 ("Kind: ops-content: a blog post on screen printing", "Kind: ops-content\na blog post on screen printing\n"),
                 ("Kind: knowledge. Read the reel transcripts", "Kind: knowledge\nRead the reel transcripts\n"),
                 ("Kind: edit-photo.", "Kind: edit-photo\n"))
        for item, want in cases:
            self.assertEqual(board.feature_text(item), want, item)
        self.assertEqual(board.edit_kind(board.feature_text(cases[0][0])), "edit-photo")
        self.assertEqual(board.edit_kind(board.feature_text(cases[1][0])), "edit-vector")
        self.assertEqual(board.ops_kind(board.feature_text(cases[2][0])), "ops-data")
        self.assertEqual(board.feature_text("Kind: edit-photo Make a back photo. Lane: fast.", 2),
                         "Kind: edit-photo\nMake a back photo. Lane: fast.\nPoints: 2\nLane: fast\n")
        for same in ("Kind: edit-photos look blurry on the dashboard", "Fix the Kind: edit-photo parse",
                     "Kind: edit-photo\nMake a back photo", "Kind: edit-photo-back Make one"):
            self.assertEqual(board.feature_text(same), same + "\n", same)

    def test_claimed_kind_item_routes_by_its_feature_md(self):
        """Job 2010: a claimed `Kind: edit-photo ...` item, written as Run now writes it, routes to the edit lane, and a
        `Kind: ops-data datafix: ...` one to the ops lane with no Jev call."""
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] [2] Kind: edit-photo Make a back photo of the hoodie\n"
                                              "- [ ] Kind: ops-data datafix: rerun the colour fix on dev then prod\n")
        ids = []
        for index in (0, 1):
            out = board.cmd_next(self.root, index=index)
            (self.root / "jobs" / out["id"] / "feature.md").write_text(board.feature_text(out["feature"], out.get("points")))
            ids.append(out["id"])
        photo = (self.root / "jobs" / ids[0] / "feature.md").read_text()
        self.assertEqual(photo, "Kind: edit-photo\nMake a back photo of the hoodie\nPoints: 2\n")
        self.assertEqual(board.edit_kind(photo), "edit-photo")
        with mock.patch.object(board, "jev_main_only", side_effect=AssertionError("Jev asked")):
            self.assertEqual(board.tag_runs_on(self.root, ids[0]), "main")  # an edit job never goes to a shop worker
        with mock.patch.object(board, "jev_ops_kind", side_effect=AssertionError("Jev asked")):
            self.assertIsNone(board.tag_kind(self.root, ids[0]))
            self.assertEqual(board.tag_kind(self.root, ids[1]), "ops-data")
        self.assertEqual(board.find(board.read_board(self.root), ids[1])["kind"], "ops-data")

    def test_runall_start_child_feature_has_header_lines(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Fix it. Lane: debug \u2014 cause unknown.\n")
        kid = board.cmd_runall_start(self.root)["children"][0]
        self.assertEqual(board.header_value(self.root / "jobs" / kid / "feature.md", "Lane", board.LANES), "debug")

    def add_cli(self, *args):
        """B backlog-add in process, so no detached estimate spawns; returns (exit code, stderr)."""
        err = io.StringIO()
        with mock.patch.object(board, "spawn_estimates"), redirect_stderr(err):
            try:
                board.main(["--dir", str(self.root), "backlog-add", *args])
            except SystemExit as e:
                return (e.code if isinstance(e.code, int) else 1), err.getvalue() + (e.code if isinstance(e.code, str) else "")
        return 0, err.getvalue()

    def claim(self):
        with mock.patch.object(board, "cooling_down", return_value=False):
            return board.cmd_next(self.root)["feature"]

    BIG = "# Backlog\n- [x] Big {#03xl} \u2192 230-x\n- [ ] Exit check {#om2i} {needs #03xl}\n"

    def later_add(self, *extra):
        return self.add_cli("--later-of", "230-x", *extra, "Phase 2 (Later of 230-x)")

    def new_id(self):
        return re.search(r"Phase 2 \(Later of 230-x\) \{#(\w{4})\}", self.text()).group(1)

    def test_later_of_adds_new_id_to_dependents(self):
        (self.root / "backlog.md").write_text(self.BIG)
        self.assertEqual(self.later_add()[0], 0)
        self.assertIn("- [ ] Exit check {#om2i} {needs #03xl #%s}\n" % self.new_id(), self.text())

    def test_later_of_dependent_waits_until_later_done(self):
        (self.root / "backlog.md").write_text(self.BIG + "- [ ] Other {#zzzz}\n")
        self.later_add()
        self.assertEqual(self.claim(), "Other")
        text = self.text().replace("- [ ] Phase 2", "- [x] Phase 2")
        (self.root / "backlog.md").write_text(text.replace("- [ ] Other", "- [x] Other"))
        self.assertEqual(self.claim(), "Exit check")

    def test_later_of_leaves_other_items(self):
        before = ("# Backlog\n- [x] Big {#03xl} \u2192 230-x\n- [ ] Both {#aaaa} {needs #bbbb #03xl #cccc}\n"
                  "- [ ] Plain {#dddd} {needs #bbbb}\n- [x] Done dep {#eeee} {needs #03xl}\n- [ ] Free {#ffff}\n")
        (self.root / "backlog.md").write_text(before)
        self.later_add()
        nid = self.new_id()
        self.assertEqual(self.text(), before.replace("{needs #bbbb #03xl #cccc}", "{needs #bbbb #03xl #cccc #%s}" % nid)
                         + "- [ ] Phase 2 (Later of 230-x) {#%s}\n" % nid)

    def test_later_of_without_claimed_item_is_plain_add(self):
        for body in ("# Backlog\n- [ ] Exit check {#om2i} {needs #03xl}\n",
                     "# Backlog\n- [x] Big \u2192 230-x\n- [ ] Exit check {#om2i} {needs #03xl}\n",
                     "# Backlog\n- [x] Big {#03xl} \u2192 230-x\n- [ ] Free {#ffff}\n"):
            (self.root / "backlog.md").write_text(body)
            self.assertEqual(self.later_add()[0], 0)
            self.assertEqual(self.text(), body + "- [ ] Phase 2 (Later of 230-x) {#%s}\n" % self.new_id())

    def test_later_of_dupe_add_changes_nothing(self):
        held = self.BIG + "- [ ] Phase 2 (from 230-x) {#hld1}\n"
        (self.root / "backlog.md").write_text(held)
        code, _ = self.add_cli("--later-of", "230-x", "Phase 2 (from 230-x) more")
        self.assertEqual((code, self.text()), (0, held))
        (self.root / "backlog.md").write_text(self.BIG)
        self.later_add()
        once = self.text()
        self.assertEqual(once.count(self.new_id()), 2)  # its own {#id} and one {needs}
        item = next(i for i in board.read_backlog(self.root)[1] if i["id"] == "om2i")
        self.assertEqual(item["needs"], ["03xl", self.new_id()])

    def test_later_of_with_job_writes_followup(self):
        (self.root / "backlog.md").write_text(self.BIG)
        code, msg = self.add_cli("--later-of", "230-x", "--job", "230-x", "Phase 2 (Later of 230-x)")
        self.assertEqual((code, msg), (0, ""))
        self.assertEqual(self.text(), self.BIG)
        self.assertEqual([p.name for p in self.root.glob("jobs/230-x/followups/*")], ["add-1.md"])

    def test_backlog_add_refuses_flag_item(self):
        # job 1414: argparse keeps a quoted "--priority 3" as a positional; saved, it was claimed as a job four times
        before = (self.root / "backlog.md").read_bytes()
        for items in (["--priority 3"], ["Real item", "--priority 3"], ["  --top  "]):
            with self.subTest(items=items), self.assertRaisesRegex(SystemExit, "flags go before --"):
                board.cmd_backlog_add(self.root, items)
            self.assertEqual((self.root / "backlog.md").read_bytes(), before)
        for args in (("--priority 3",), ("--", "--priority 3"), ("Real item", "--priority 3")):
            with self.subTest(args=args):
                code, err = self.add_cli(*args)
                self.assertEqual(code, 1)
                self.assertIn("flags go before --", err)
                self.assertEqual((self.root / "backlog.md").read_bytes(), before)
        self.assertEqual(board.cmd_backlog_add(self.root, ["Fix --priority parsing"]), ["Fix --priority parsing"])

    def test_backlog_add_refuses_art_first_item_without_setup(self):
        # job 3010: billmeez #g5lj said an edit board photo job makes the art, had no {setup:}, and was claimed into BUILDER_BLOCKED
        text = "Point each type at stock art (an edit board photo job makes it, matching the Tshirt images)"
        before = (self.root / "backlog.md").read_bytes()
        with self.assertRaisesRegex(SystemExit, "add --setup"):
            board.cmd_backlog_add(self.root, [text])
        self.assertEqual((self.root / "backlog.md").read_bytes(), before)
        self.assertEqual(board.cmd_backlog_add(self.root, [text], setup="approve the art"), [text])
        self.assertEqual(board.cmd_backlog_add(self.root, ["Fix the photo upload job queue"]), ["Fix the photo upload job queue"])

    def test_next_skips_open_flag_line(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] --priority 3 {p:5}\n- [ ] Dark mode\n")
        self.assertEqual(self.claim(), "Dark mode")
        self.assertIn("- [ ] --priority 3 {p:5}\n", self.text())
        with mock.patch.object(board, "cooling_down", return_value=False):
            self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})
        self.assertIn("- [ ] --priority 3 {p:5}\n", self.text())
        self.assertEqual([j["title"] for j in board.read_board(self.root)["jobs"]], ["Dark mode"])

    def test_next_holds_fable_overnight_item_until_night(self):
        marked = "Big refactor Complex: yes — Trevor 2026-12-22: Fable overnight."
        (self.root / "backlog.md").write_text(f"# Backlog\n- [ ] {marked}\n- [ ] Dark mode\n")
        with mock.patch.object(board, "fable_night", return_value=False), \
                mock.patch.object(board, "cooling_down", return_value=False):
            self.assertEqual(board.cmd_next(self.root)["feature"], "Dark mode")
            self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})
            self.assertEqual(board.cmd_cloud_claim(self.root, 2), {"claimed": []})
        self.assertIn(f"- [ ] {marked}\n", self.text())
        with mock.patch.object(board, "fable_night", return_value=True), \
                mock.patch.object(board, "cooling_down", return_value=False):
            self.assertEqual(board.cmd_next(self.root)["feature"], marked)

    def test_next_index_refuses_flag_line(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] --priority 3\n- [ ] Dark mode\n")
        with self.assertRaisesRegex(SystemExit, "flags go before --"):
            board.cmd_next(self.root, 0)
        self.assertEqual(self.text(), "# Backlog\n- [ ] --priority 3\n- [ ] Dark mode\n")
        self.assertEqual(board.read_board(self.root)["jobs"], [])
        self.assertFalse((self.root / "jobs").exists() and any((self.root / "jobs").iterdir()))

    def test_backlog_add_top_is_claimed_next(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] A\n- [ ] [3] B {p:5}\n")
        self.assertEqual(self.add_cli("--top", "X"), (0, ""))
        self.assertEqual(self.plain(), "# Backlog\n- [ ] X {p:5} {by:t}\n- [ ] A\n- [ ] [3] B {p:5}\n")
        self.assertEqual(self.claim(), "X")

    def test_newest_top_wins(self):
        (self.root / "backlog.md").write_text("# Backlog\nnote above\n- [ ] A\n- [ ] [3] B {p:5}\n")
        board.cmd_backlog_add(self.root, ["X"], top=True)
        board.cmd_backlog_add(self.root, ["Y"], top=True)
        self.assertEqual(self.plain(), "# Backlog\nnote above\n- [ ] Y {p:5} {by:t}\n- [ ] X {p:5} {by:t}\n- [ ] A\n"
                                      "- [ ] [3] B {p:5}\n")
        self.assertEqual(self.claim(), "Y")
        self.assertEqual(self.claim(), "X")

    def test_backlog_add_top_empty_and_conflict(self):
        (self.root / "backlog.md").write_text("# Backlog\n")
        board.cmd_backlog_add(self.root, ["X"], top=True)
        self.assertEqual(self.plain(), "# Backlog\n- [ ] X {p:5} {by:t}\n")
        before = self.text()
        code, err = self.add_cli("--top", "--priority", "3", "Z")
        self.assertNotEqual(code, 0)
        self.assertIn("--top and --priority cannot be combined", err)
        self.assertEqual(self.text(), before)

    def test_backlog_item_text_cap_2000(self):
        board.backlog_op(self.root, "add", text="a" * 1999)
        self.assertEqual(board.backlog_items(self.root)[-1]["text"], "a" * 1999)
        board.backlog_op(self.root, "add", text="b" * 2000)
        self.assertEqual(board.backlog_items(self.root)[-1]["text"], "b" * 2000)
        board.backlog_op(self.root, "edit", index=2, text="c" * 2000)
        self.assertEqual(board.backlog_items(self.root)[2]["text"], "c" * 2000)
        self.assertEqual(board.clean("x" * 500), "x" * 300)

    def triage(self, backlog, plan):
        (self.root / "backlog.md").write_text(backlog)
        out = board.cmd_triage_start(self.root)
        (self.root / "triage" / out["id"] / "plan.json").write_text(plan if isinstance(plan, str) else json.dumps(plan))
        return out

    def test_triage_start_numbers_folders_and_skips_empty_backlog(self):
        self.assertEqual(board.cmd_triage_start(self.root), {"id": "001", "open": 2})
        self.assertEqual(board.cmd_triage_start(self.root), {"id": "002", "open": 2})
        (self.root / "backlog.md").write_text("# Backlog\n- [x] Old thing → 001-old-thing\n")
        self.assertEqual(board.cmd_triage_start(self.root), {"id": None, "open": 0})
        self.assertEqual(sorted(p.name for p in (self.root / "triage").iterdir()), ["001", "002"])

    def merged_line(self, backlog, items):
        self.triage(backlog, {"merge": [{"items": items, "text": "Merged thing"}]})
        board.cmd_triage_apply(self.root, "001")
        return next(l for l in self.text().splitlines() if "Merged thing" in l)

    def test_triage_merge_back_items_get_p1(self):
        line = self.merged_line("# Backlog\n- [ ] Aa {by:back}\n- [ ] Bb {p:3} {by:back}\n", ["Aa", "Bb"])
        self.assertEqual(line, "- [ ] Merged thing {p:1} {by:back}")

    def test_triage_merge_t_items_get_p4_or_p5(self):
        line = self.merged_line("# Backlog\n- [ ] Aa {by:t}\n- [ ] Bb {by:t}\n", ["Aa", "Bb"])
        self.assertEqual(line, "- [ ] Merged thing {p:4} {by:t}")

    def test_triage_merge_t_p5_stays_p5(self):
        line = self.merged_line("# Backlog\n- [ ] Aa {p:5} {by:t}\n- [ ] Bb {by:t}\n", ["Aa", "Bb"])
        self.assertEqual(line, "- [ ] Merged thing {p:5} {by:t}")

    def test_triage_merge_t_with_back_is_t_p4(self):
        line = self.merged_line("# Backlog\n- [ ] Aa {by:t}\n- [ ] Bb {by:back}\n", ["Aa", "Bb"])
        self.assertEqual(line, "- [ ] Merged thing {p:4} {by:t}")

    def test_triage_merge_agent_priority(self):
        self.assertEqual(self.merged_line("# Backlog\n- [ ] Aa\n- [ ] Bb\n", ["Aa", "Bb"]), "- [ ] Merged thing")
        self.assertEqual(self.merged_line("# Backlog\n- [ ] Aa {p:5}\n- [ ] Bb {p:2}\n", ["Aa", "Bb"]),
                         "- [ ] Merged thing {p:5}")

    def test_triage_retire_trevor_item_adds_manual_check(self):
        self.triage("# Backlog\n- [ ] Watch the reel {by:t}\n- [ ] Other {by:back}\n",
                    {"retire": [{"item": "Watch the reel", "reason": "done in 010-x"},
                                {"item": "Other", "reason": "done in 011-y"}]})
        res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual(res, {"merged": 0, "retired": 2, "manual": 2, "estimated": 0, "depends": 0, "skipped": 0})
        self.assertIn("- [x] Watch the reel", self.text())
        self.assertIn("<!-- retired: done in 010-x -->", self.text())
        self.assertEqual((self.root / "manual-checks.md").read_text(), "# Manual checks\n- [ ] Watch the reel\n- [ ] Other\n")

    def test_triage_retire_agent_item_no_manual_check(self):
        self.triage("# Backlog\n- [ ] Agent item\n", {"retire": [{"item": "Agent item", "reason": "done in 010-x"},
                                                               {"item": "Gone item {by:t}", "reason": "stale"}]})
        res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual((res["retired"], res["manual"], res["skipped"]), (1, 0, 1))
        self.assertFalse((self.root / "manual-checks.md").exists())

    def test_triage_merge_retire_estimate(self):
        out = self.triage(
            "# Backlog\n"
            "- [x] Old thing → 001-old-thing\n"
            "- [ ] Export orders as CSV\n"
            "## Later\n"
            "- [ ] [5] CSV export button <!-- UI only -->\n"
            "some note the user wrote\n"
            "- [ ] Remove legacy flag\n"
            "- [ ] Dark mode\n"
            "- [ ] [8] Rate limiting <!-- pointed by Trevor -->\n",
            {"merge": [{"items": ["Export orders as CSV", "CSV export button"],
                        "text": "Export orders as CSV from a button (merged: CSV export, CSV button)", "points": 5,
                        "why": "API plus one button"}],
             "retire": [{"item": "Remove legacy flag", "reason": "board.py has no legacy flag since 012-cleanup"}],
             "estimate": [{"item": "Dark mode", "points": 3, "why": "one toggle and a CSS variable set"}]})
        self.assertEqual(out, {"id": "001", "open": 5})
        res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual(res, {"merged": 1, "retired": 1, "manual": 0, "estimated": 1, "depends": 0, "skipped": 0})
        self.assertEqual(self.text(),
            "# Backlog\n"
            "- [x] Old thing → 001-old-thing\n"
            "- [ ] [5] Export orders as CSV from a button (merged: CSV export, CSV button) <!-- API plus one button -->\n"
            "- [x] Export orders as CSV <!-- merged into triage 001 -->\n"
            "## Later\n"
            "- [x] CSV export button <!-- merged into triage 001 -->\n"
            "some note the user wrote\n"
            "- [x] Remove legacy flag <!-- retired: board.py has no legacy flag since 012-cleanup -->\n"
            "- [ ] [3] Dark mode <!-- one toggle and a CSS variable set -->\n"
            "- [ ] [8] Rate limiting <!-- pointed by Trevor -->\n")
        report = (self.root / "triage" / "001" / "report.md").read_text()
        self.assertEqual((self.root / "triage" / "latest.md").read_text(), report)
        self.assertRegex(report.splitlines()[0], r"^# Triage 001 — \d{4}-\d\d-\d\dT")
        self.assertEqual(report.split("\n", 1)[1],
            "\n## Merged\n"
            "- Export orders as CSV from a button (merged: CSV export, CSV button)\n"
            "  - replaced: Export orders as CSV\n"
            "  - replaced: CSV export button\n"
            "\n## Retired\n"
            "- Remove legacy flag — board.py has no legacy flag since 012-cleanup\n"
            "\n## Manual\n"
            "None.\n"
            "\n## Estimated\n"
            "- [3] Dark mode — one toggle and a CSS variable set\n"
            "\n## Depends\n"
            "None.\n"
            "\n## Skipped\n"
            "None.\n")

    def test_triage_skips_stale_duplicate_and_bad_points(self):
        backlog = ("# Backlog\n- [ ] Alpha\n- [ ] Beta\n- [ ] Gamma\n- [ ] [2] Delta <!-- set by Trevor -->\n- [x] Done one → 001-x\n")
        self.triage(backlog, {
            "merge": [{"items": ["Alpha", "Gone item"], "text": "Alpha plus gone"},
                      {"items": ["Alpha"], "text": "Only one"},
                      {"items": ["Alpha", "Beta"], "text": "Alpha and Beta (merged: A, B)", "points": 4, "why": "w"}],
            "retire": [{"item": "Beta", "reason": "already merged above"},
                       {"item": "Done one", "reason": "it's done"}],
            "estimate": [{"item": "Gamma", "points": 4, "why": "not fib"},
                         {"item": "Delta", "points": 5, "why": "overwrite attempt"},
                         {"item": "Alpha", "points": 1, "why": "consumed"}]})
        res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual(res, {"merged": 1, "retired": 0, "manual": 0, "estimated": 0, "depends": 0, "skipped": 7})
        self.assertEqual(self.text(),
            "# Backlog\n- [ ] Alpha and Beta (merged: A, B) <!-- w -->\n- [x] Alpha <!-- merged into triage 001 -->\n"
            "- [x] Beta <!-- merged into triage 001 -->\n- [ ] Gamma\n- [ ] [2] Delta <!-- set by Trevor -->\n"
            "- [x] Done one → 001-x\n")
        skipped = (self.root / "triage" / "latest.md").read_text().split("## Skipped\n", 1)[1]
        self.assertEqual(skipped,
            '- merge "Alpha" + "Gone item" — no open item has the text "Gone item"\n'
            '- merge "Alpha" — a merge needs at least 2 items\n'
            '- retire "Beta" — already used by an earlier entry\n'
            '- retire "Done one" — no open item has the text "Done one"\n'
            '- estimate "Gamma" — points 4 not in 1, 2, 3, 5, 8, 13\n'
            '- estimate "Delta" — already pointed\n'
            '- estimate "Alpha" — already used by an earlier entry\n')

    def test_triage_bad_plan_leaves_backlog_untouched(self):
        before = self.text()
        for plan in ("not json {", "[1, 2]", '{"depends": {"item": "Dark mode"}}', None):
            out = board.cmd_triage_start(self.root)
            if plan is not None:
                (self.root / "triage" / out["id"] / "plan.json").write_text(plan)
            with self.assertRaises(SystemExit):
                board.cmd_triage_apply(self.root, out["id"])
            self.assertEqual(self.text(), before, plan)
        r = subprocess.run([sys.executable, str(ROOT / "skills" / "trevskills-scrum" / "board.py"), "--dir", str(self.root),
                            "triage-apply", "001"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("plan.json", r.stderr)
        self.assertEqual(self.text(), before)

    # --- cross-repo {after repo:job} marker and the requeue-loop guard (job 1232) ---
    def _registry(self, jobs):
        other = Path(self.tmp.name) / "otherrepo"
        (other / "scrum").mkdir(parents=True, exist_ok=True)
        (other / "scrum" / "board.json").write_text(json.dumps({"jobs": jobs}))
        (Path(self.tmp.name) / "projects.json").write_text(json.dumps([str(other)]))

    def test_after_marker_round_trips_and_blocks_until_job_done(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Wait for it {#a1b2} {after otherrepo:1600} <!-- why -->\n")
        (self.root / "board.json").write_text(json.dumps({"jobs": []}))
        self._registry([{"id": "1600-thing", "stage": "build"}])
        items = board.backlog_items(self.root)
        self.assertEqual((items[0]["text"], items[0]["after"], items[0]["waits"]), ("Wait for it", ["otherrepo:1600"], ["otherrepo:1600"]))
        lines, parsed = board.read_backlog(self.root)
        self.assertEqual(board.format_item(parsed[0]), lines[1])
        self.assertIsNone(board.cmd_next(self.root)["id"])
        self._registry([{"id": "1600-thing", "stage": "aborted"}])  # aborted is not done: what it waits on never landed
        self.assertIsNone(board.cmd_next(self.root)["id"])
        self._registry([{"id": "1600-thing", "stage": "done"}])
        self.assertEqual(board.cmd_next(self.root)["feature"], "Wait for it")

    def test_after_marker_any_order_repeated_and_prose_stays_text(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Ship it {after otherrepo:12 OneWithArts:1600-fix-x} {p:4} {#abcd}\n"
            "- [ ] Eat {after lunch}\n- [ ] Two {after otherrepo:1} {after otherrepo:2}\n")
        self.assertEqual([(i["text"], i["after"], i["priority"], i["id"]) for i in board.read_backlog(self.root)[1]], [
            ("Ship it", ["otherrepo:12", "OneWithArts:1600-fix-x"], 4, "abcd"),
            ("Eat {after lunch}", [], None, None),
            ("Two", ["otherrepo:1", "otherrepo:2"], None, None)])

    def test_after_marker_unknown_repo_job_or_board_blocks(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] A {after nosuchrepo:5}\n- [ ] B {after otherrepo:7}\n- [ ] C {after otherrepo:1600}\n")
        self._registry([{"id": "1600-thing", "stage": "done"}])
        self.assertEqual([i["waits"] for i in board.backlog_items(self.root)], [["nosuchrepo:5"], ["otherrepo:7"], []])
        (Path(self.tmp.name) / "otherrepo" / "scrum" / "board.json").write_text("{not json")
        self.assertEqual(board.backlog_items(self.root)[2]["waits"], ["otherrepo:1600"])

    def test_done_item_with_after_marker_waits_on_nothing_even_with_board_unreadable(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [x] Done one {after otherrepo:1600} → 001-done\n- [ ] Open one {after otherrepo:1600}\n")
        self._registry([{"id": "1600-thing", "stage": "done"}])
        (Path(self.tmp.name) / "otherrepo" / "scrum" / "board.json").write_text("{not json")
        items = board.backlog_items(self.root)
        self.assertEqual([(i["done"], i["waits"]) for i in items], [(True, []), (False, ["otherrepo:1600"])])

    def test_after_marker_matches_job_number_full_id_and_name_case(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] A {after otherrepo:42}\n- [ ] B {after OtherRepo:1600-thing}\n"
                                              "- [ ] C {after otherrepo:1600-other}\n")
        self._registry([{"id": "042-x", "stage": "done"}, {"id": "1600-thing", "stage": "done"}])
        self.assertEqual([i["waits"] for i in board.backlog_items(self.root)], [[], [], ["otherrepo:1600-other"]])

    def test_after_marker_held_by_runall_start_and_cloud_claim(self):
        backlog = "# Backlog\n- [ ] Later {#late} {after otherrepo:1600}\n- [ ] Needs later {needs #late}\n- [ ] Free\n"
        (self.root / "backlog.md").write_text(backlog)
        self._registry([{"id": "1600-thing", "stage": "build"}])
        self.assertEqual(board.cmd_runall_start(self.root), {"id": "001-run-all", "children": ["002-free"]})
        self.assertEqual(self.text(), backlog.replace("- [ ] Free", "- [x] Free → 002-free"))
        (self.root / "backlog.md").write_text(backlog)
        for text, file in (("Later", "l.py"), ("Needs later", "n.py"), ("Free", "f.py")):
            self.put_spec(text, f"## Likely files\n- `{file}`\n")
        self.assertEqual([c["feature"] for c in board.cmd_cloud_claim(self.root, 3)["claimed"]], ["Free"])

    def test_after_marker_triage_merge_keeps_it(self):
        line = self.merged_line("# Backlog\n- [ ] Aa {after otherrepo:1600}\n- [ ] Bb {after otherrepo:1600 otherrepo:7}\n",
                                ["Aa", "Bb"])
        self.assertEqual(line, "- [ ] Merged thing {after otherrepo:1600 otherrepo:7}")

    def test_run_now_names_what_an_item_waits_on(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Base {#base}\n- [ ] Top {needs #base} {after otherrepo:1600}\n")
        self._registry([{"id": "1600-thing", "stage": "build"}])
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root, 1)
        self.assertEqual(str(e.exception), "backlog item 1 waits on #base, otherrepo job 1600")

    # the requeue loop guard: the shop claimed one item and auto-aborted it with a requeue 21 times in an hour
    SHOP_ENDED = "requeue: shop session ended without a PR"

    def requeue_claims(self, n, reason=SHOP_ENDED, feature=True):
        """Claim the top item n times as serve.py shop_tick does (feature.md is the item's text) and abort each with a requeue."""
        for _ in range(n):
            out = board.cmd_next(self.root)
            if feature:
                (self.root / "jobs" / out["id"] / "feature.md").write_text(board.feature_text(out["feature"]))
            board.cmd_abort(self.root, out["id"], True, reason)

    def test_requeue_loop_holds_item_from_every_claim_path(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Looping item\n")
        self.requeue_claims(2)
        self.assertEqual(board.backlog_items(self.root)[-1]["waits"], [])  # two requeues: still claimable
        self.requeue_claims(1)
        self.assertEqual(board.backlog_items(self.root)[-1]["waits"], ["requeue loop"])
        self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})
        self.put_spec("Looping item", "## Likely files\n- `x.py`\n")
        self.assertEqual(board.cmd_cloud_claim(self.root, 1), {"claimed": []})
        self.assertEqual(board.cmd_runall_start(self.root), {"id": None, "children": []})
        index = board.backlog_items(self.root)[-1]["index"]
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root, index)
        self.assertEqual(str(e.exception), f"backlog item {index} waits on an edit: its last 3 claims were requeue aborts within 24 h")

    def test_requeue_loop_reopened_in_place_counts_too(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] [3] Looping item {#loop} {p:4}\n")
        self.requeue_claims(3, feature=False)  # no feature.md: the claimed line is reopened in place
        self.assertEqual(board.backlog_items(self.root)[0]["waits"], ["requeue loop"])

    def test_requeue_loop_stays_until_an_edit_past_the_title(self):
        text = "Looping item that has a long description so the job title is cut well before this end"
        (self.root / "backlog.md").write_text(f"# Backlog\n- [ ] {text}\n")
        self.requeue_claims(3)
        state = json.loads((self.root / "board.json").read_text())
        for job in state["jobs"]:  # the three aborts are days old: still held, with no expiry
            job["updatedAt"] = job["updatedAt"].replace("2026", "2025", 1)
        (self.root / "board.json").write_text(json.dumps(state))
        self.assertEqual(board.backlog_items(self.root)[-1]["waits"], ["requeue loop"])
        board.backlog_op(self.root, "edit", index=board.backlog_items(self.root)[-1]["index"], text=text + ", reworded")
        self.assertEqual(board.backlog_items(self.root)[-1]["waits"], [])
        self.assertEqual(board.cmd_next(self.root)["feature"], text + ", reworded")

    def test_requeue_loop_freed_by_a_new_after_marker(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Looping item\n")
        self.requeue_claims(3)
        self._registry([{"id": "1600-thing", "stage": "build"}])
        lines = self.text().splitlines()
        (self.root / "backlog.md").write_text("\n".join(lines[:-1] + [lines[-1] + " {after otherrepo:1600}"]) + "\n")
        self.assertEqual(board.backlog_items(self.root)[-1]["waits"], ["otherrepo:1600"])  # the loop is gone, the marker waits
        self._registry([{"id": "1600-thing", "stage": "done"}])
        self.assertEqual(board.cmd_next(self.root)["feature"], "Looping item")

    def loop_board(self, hours, reasons=None, key="Looping item"):
        """Board jobs for claims of "Looping item", aborted `hours` after 2026-11-01, oldest first; the newest put back the
        line whose text is `key` (its sha1, as the test's spec_file computes it)."""
        reasons = reasons or [self.SHOP_ENDED] * len(hours)
        start = datetime(2026, 11, 1, tzinfo=timezone.utc)
        jobs = [{"id": f"{100 + k}-looping-item", "title": "Looping item", "stage": "aborted", "reason": r,
                 "updatedAt": (start + timedelta(hours=h)).isoformat(timespec="seconds")}
                for k, (h, r) in enumerate(zip(hours, reasons))]
        if key is not None:
            jobs[-1]["requeued"] = hashlib.sha1(key.encode()).hexdigest()[:12]
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Looping item\n")
        (self.root / "board.json").write_text(json.dumps({"jobs": jobs}))
        return board.backlog_items(self.root)[0]["waits"]

    def test_requeue_loop_needs_three_requeue_aborts_within_24h(self):
        self.assertEqual(self.loop_board([0, 12, 24]), ["requeue loop"])
        self.assertEqual(self.loop_board([0, 12, 25]), [])  # spread over more than a day
        self.assertEqual(self.loop_board([0, 1]), [])
        self.assertEqual(self.loop_board([0, 1, 2], [self.SHOP_ENDED, "Aborted by Trevor 2026-11-01", self.SHOP_ENDED]), [])
        self.assertEqual(self.loop_board([0, 1, 2], [self.SHOP_ENDED] * 2 + ["outside run-all match"]), [])
        self.assertEqual(self.loop_board([0, 1, 2], key="Looping item before an edit"), [])
        self.assertEqual(self.loop_board([0, 1, 2], key=None), [])  # a job from before the guard recorded nothing

    # --- dependencies: {#id} and {needs #id ...} markers ---
    def test_id_and_needs_markers_round_trip(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n"
            "- [ ] [3] Add X {#k3f9} {needs #a1b2 #wx0z} <!-- why -->\n"
            "- [ ] Base {#a1b2}\n"
            "- [x] Done one {#wx0z} → 001-done\n"
            "- [ ] Only needs {needs #a1b2}\n")
        items = board.backlog_items(self.root)
        self.assertEqual([(i["text"], i["id"], i["needs"], i["points"], i["job"], i["why"]) for i in items], [
            ("Add X", "k3f9", ["a1b2", "wx0z"], 3, None, "why"),
            ("Base", "a1b2", [], None, None, None),
            ("Done one", "wx0z", [], None, "001-done", None),
            ("Only needs", None, ["a1b2"], None, None, None),
        ])
        lines, parsed = board.read_backlog(self.root)
        self.assertEqual([board.format_item(i) for i in parsed], lines[1:])
        board.backlog_op(self.root, "edit", index=0, text="Add Y")
        self.assertIn("- [ ] [3] Add Y {#k3f9} {needs #a1b2 #wx0z} <!-- why -->\n", self.text())
        board.backlog_op(self.root, "edit", index=0, points=5)
        self.assertIn("- [ ] [5] Add Y {#k3f9} {needs #a1b2 #wx0z} <!-- why -->\n", self.text())
        board.backlog_op(self.root, "move", index=1, delta=-1)
        self.assertTrue(self.text().startswith("# Backlog\n- [ ] Base {#a1b2}\n- [ ] [5] Add Y {#k3f9} {needs #a1b2 #wx0z}"))
        self.assertTrue(board.backlog_set_estimate(self.root, "Base", 2, "tiny"))
        self.assertIn("- [ ] [2] Base {#a1b2} <!-- tiny -->\n", self.text())
        self.assertTrue(board.backlog_set_estimate(self.root, "Only needs", 1, "one line"))
        self.assertIn("- [ ] [1] Only needs {needs #a1b2} <!-- one line -->\n", self.text())

    def test_out_of_order_markers_parse_and_rewrite_in_order(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n"
            "- [ ] [2] Check the Google Places address {p:3} {#k3f9} {by:t} {needs #a1b2} {p:2} <!-- why -->\n")
        (i,) = board.backlog_items(self.root)
        self.assertEqual((i["text"], i["id"], i["priority"], i["needs"], i["by"], i["points"], i["why"]),
                         ("Check the Google Places address", "k3f9", 2, ["a1b2"], "t", 2, "why"))
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Merge so a {by:back} item gets p:1 (from 589-x) {#e5a3} {p:2}\n"
            "- [ ] Re-checked {#q441} items {#e5a3}\n")
        a, b = board.backlog_items(self.root)
        self.assertEqual((a["text"], a["id"], a["by"], b["text"], b["id"]),
                         ("Merge so a {by:back} item gets p:1 (from 589-x)", "e5a3", None, "Re-checked {#q441} items", "e5a3"))
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Task {#abcd} {setup: wait → 123-example} → 456-real\n")
        (d,) = board.backlog_items(self.root)
        self.assertEqual((d["setup"], d["job"]), (["wait → 123-example"], "456-real"))
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Plain {#k3f9} <!-- replace {p:1} and add {needs #zz99} -->\n")
        (c,) = board.backlog_items(self.root)
        self.assertEqual((c["priority"], c["needs"], c["why"]), (None, [], "replace {p:1} and add {needs #zz99}"))
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] [2] Check the Google Places address {p:3} {#k3f9} {by:t} {needs #a1b2} {p:2} <!-- why -->\n")
        board.backlog_op(self.root, "edit", index=0, points=3)
        self.assertIn("- [ ] [3] Check the Google Places address {#k3f9} {p:2} {needs #a1b2} {by:t} <!-- why -->\n", self.text())

    def test_old_lines_parse_unchanged(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n"
            "- [ ] Plain item\n"
            "- [ ] [5] Pointed item <!-- reason here -->\n"
            "- [ ] [?] Unknown points\n"
            "- [x] Claimed {curly} item → 012-claimed <!-- done -->\n"
            "- [x] Merged one <!-- merged into triage 001 -->\n"
            "- [ ] Braces {#TOOLONG} stay text\n")
        items = board.backlog_items(self.root)
        self.assertEqual([(i["text"], i["points"], i["job"], i["why"], i["id"], i["needs"]) for i in items], [
            ("Plain item", None, None, None, None, []),
            ("Pointed item", 5, None, "reason here", None, []),
            ("Unknown points", None, None, None, None, []),
            ("Claimed {curly} item", None, "012-claimed", "done", None, []),
            ("Merged one", None, None, "merged into triage 001", None, []),
            ("Braces {#TOOLONG} stay text", None, None, None, None, []),
        ])

    def test_markers_do_not_change_spec_path(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Ship it {#ab12} {needs #cd34}\n")
        item = board.backlog_items(self.root)[0]
        self.assertEqual(board.spec_path(self.root, item["text"]), self.spec_file("Ship it"))
        self.put_spec("Ship it", "# Ship\n")
        out = board.cmd_next(self.root)
        self.assertEqual(out["feature"], "Ship it")
        self.assertEqual((self.root / "jobs" / out["id"] / "spec.md").read_text(), "# Ship\n")

    def set_stage(self, job_id, stage):
        with board.locked_board(self.root) as b:
            board.find(b, job_id)["stage"] = stage

    def test_next_skips_item_with_open_prerequisite(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Later {needs #aaaa}\n- [ ] First {#aaaa}\n")
        out = board.cmd_next(self.root)
        self.assertEqual(out["feature"], "First")
        self.assertIn("- [ ] Later {needs #aaaa}\n", self.text())
        self.assertEqual(board.backlog_items(self.root)[0]["waits"], ["aaaa"])

    def test_next_waits_until_prerequisite_job_done(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Later {needs #aaaa}\n- [ ] First {#aaaa}\n")
        first = board.cmd_next(self.root)["id"]
        self.assertIn(f"- [x] First {{#aaaa}} → {first}\n", self.text())
        self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})  # First's job is still in spec
        for stage in ("build", "review", "needs-human"):
            self.set_stage(first, stage)
            self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None}, stage)
        self.set_stage(first, "done")
        self.assertEqual(board.backlog_items(self.root)[0]["waits"], [])
        self.assertEqual(board.cmd_next(self.root)["feature"], "Later")
        # aborted counts as finished too
        (self.root / "backlog.md").write_text(f"# Backlog\n- [ ] Again {{needs #aaaa}}\n- [x] First {{#aaaa}} → {first}\n")
        self.set_stage(first, "aborted")
        self.assertEqual(board.cmd_next(self.root)["feature"], "Again")

    def test_next_unknown_prerequisite_does_not_block(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Needy {needs #zzzz #cccc}\n- [x] Closed {#cccc} <!-- retired: gone -->\n")
        self.assertEqual(board.backlog_items(self.root)[0]["waits"], [])
        self.assertEqual(board.cmd_next(self.root)["feature"], "Needy")

    def test_next_index_refuses_waiting_item(self):
        board.cmd_new(self.root, "Something else")  # board.json exists
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] A {#aaaa}\n- [ ] B {#bbbb}\n- [ ] C {needs #aaaa #bbbb #zzzz}\n")
        before_backlog = self.text()
        before_board = (self.root / "board.json").read_bytes()
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root, 2)
        self.assertEqual(str(e.exception), "backlog item 2 waits on #aaaa, #bbbb")
        self.assertEqual(self.text(), before_backlog)
        self.assertEqual((self.root / "board.json").read_bytes(), before_board)
        self.assertEqual(sorted(p.name for p in (self.root / "jobs").iterdir()), ["001-something-else"])

    def set_origin(self, stage, job_id="100-a"):
        (self.root / "board.json").write_text(json.dumps({"jobs": [{"id": job_id, "title": "a", "stage": stage}]}))

    def test_next_skips_followup_of_unfinished_origin(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] X (from 100-a)\n")
        for stage in ("build", "needs-human", "spec"):
            self.set_origin(stage)
            self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})
        self.assertEqual(self.text(), "# Backlog\n- [ ] X (from 100-a)\n")

    def test_next_index_refuses_followup_of_unfinished_origin(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] X (from 100-a)\n")
        self.set_origin("build")
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root, 0)
        self.assertEqual(str(e.exception), "backlog item 0 waits on job 100-a")
        self.assertEqual(self.text(), "# Backlog\n- [ ] X (from 100-a)\n")

    def test_next_claims_followup_after_origin_done(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] X (from 100-a)\n")
        self.set_origin("done")
        self.assertEqual(board.cmd_next(self.root)["feature"], "X (from 100-a)")

    def test_followup_of_aborted_or_missing_origin_not_blocked(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] X (from 100-a)\n- [ ] Y (from 200-b)\n")
        self.set_origin("aborted")
        self.assertEqual(board.cmd_next(self.root)["feature"], "X (from 100-a)")
        self.assertEqual(board.cmd_next(self.root)["feature"], "Y (from 200-b)")

    def test_runall_start_holds_followup_of_unfinished_origin(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] X (from 100-a) {#xxxx}\n- [ ] Needs X {needs #xxxx}\n- [ ] Free\n")
        self.set_origin("build")
        out = board.cmd_runall_start(self.root)
        self.assertEqual(len(out["children"]), 1)
        self.assertEqual(self.text(), "# Backlog\n- [ ] X (from 100-a) {#xxxx}\n- [ ] Needs X {needs #xxxx}\n"
                                      f"- [x] Free → {out['children'][0]}\n")

    def test_cloud_claim_skips_followup_of_unfinished_origin(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] X (from 100-a)\n")
        (self.root / "backlog-specs").mkdir()
        board.spec_path(self.root, "X (from 100-a)").write_text("## Likely files\n- `x.py`\n")
        self.set_origin("build")
        self.assertEqual(board.cmd_cloud_claim(self.root, 1), {"claimed": []})
        self.set_origin("done")
        self.assertEqual(len(board.cmd_cloud_claim(self.root, 1)["claimed"]), 1)

    def test_item_without_trailing_from_suffix_unaffected(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] A (from 100-a) then more\n- [ ] B\n")
        self.set_origin("build")
        self.assertEqual(board.cmd_next(self.root)["feature"], "A (from 100-a) then more")
        self.assertEqual(board.cmd_next(self.root)["feature"], "B")

    def test_next_all_waiting_returns_null(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] A {#aaaa} {needs #bbbb}\n- [ ] B {#bbbb} {needs #aaaa}\n")
        self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})
        self.assertFalse((self.root / "jobs").exists())

    def test_triage_depends_assigns_ids_and_needs(self):
        self.triage("# Backlog\n- [ ] Add API\n- [ ] Add UI {needs #qqqq}\n- [ ] Add schema {#s123}\n- [ ] Docs\n",
                    {"estimate": [{"item": "Add UI", "points": 3, "why": "one page"}],
                     "depends": [{"item": "Add UI", "needs": ["Add API", "Add schema", "Add API"], "why": "UI calls the API"},
                                 {"item": "Docs", "needs": ["Add UI"], "why": "documents the UI"}]})
        with mock.patch.object(board, "new_item_id", side_effect=["api1", "ui22"]):
            res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual(res, {"merged": 0, "retired": 0, "manual": 0, "estimated": 1, "depends": 2, "skipped": 0})
        self.assertEqual(self.text(),
            "# Backlog\n- [ ] Add API {#api1}\n- [ ] [3] Add UI {#ui22} {needs #qqqq #api1 #s123} <!-- one page -->\n"
            "- [ ] Add schema {#s123}\n- [ ] Docs {needs #ui22}\n")
        report = (self.root / "triage" / "001" / "report.md").read_text()
        self.assertIn("\n## Depends\n- Add UI ← Add API; Add schema\n- Docs ← Add UI\n\n## Skipped\n", report)

    def test_new_item_id_is_four_chars_and_unique(self):
        items = [{"id": "aaaa"}, {"id": None}]
        for _ in range(50):
            new = board.new_item_id(items)
            self.assertRegex(new, r"^[a-z0-9]{4}$")
            self.assertNotEqual(new, "aaaa")
        with mock.patch.object(board.secrets, "choice", side_effect=list("aaaa") + list("bbbb")):
            self.assertEqual(board.new_item_id(items), "bbbb")

    def test_triage_depends_on_merged_text(self):
        self.triage("# Backlog\n- [ ] One\n- [ ] Two\n- [ ] Three\n",
                    {"merge": [{"items": ["One", "Two"], "text": "One and two (merged: one, two)"}],
                     "depends": [{"item": "Three", "needs": ["One and two (merged: one, two)"], "why": "builds on it"},
                                 {"item": "One and two (merged: one, two)", "needs": ["Three"], "why": "cycle"}]})
        with mock.patch.object(board, "new_item_id", side_effect=["m111"]):
            res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual((res["merged"], res["depends"], res["skipped"]), (1, 1, 1))
        self.assertEqual(self.text(),
            "# Backlog\n- [ ] One and two (merged: one, two) {#m111}\n- [x] One <!-- merged into triage 001 -->\n"
            "- [x] Two <!-- merged into triage 001 -->\n- [ ] Three {needs #m111}\n")

    def test_triage_depends_skips_unknown_self_and_cycle(self):
        backlog = "# Backlog\n- [ ] A {#aaaa}\n- [ ] B {#bbbb} {needs #aaaa}\n- [ ] C\n- [x] Done {#dddd} → 001-x\n"
        self.triage(backlog, {"depends": [
            {"item": "A", "needs": ["Nope"], "why": "x"},
            {"item": "Nope", "needs": ["A"], "why": "x"},
            {"item": "C", "needs": ["Done"], "why": "x"},
            {"item": "A", "needs": ["A"], "why": "x"},
            {"item": "A", "needs": ["B"], "why": "x"},
            {"item": "C", "needs": [], "why": "x"},
            "not an object"]})
        res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual((res["depends"], res["skipped"]), (0, 7))
        self.assertEqual(self.text(), backlog)
        skipped = (self.root / "triage" / "latest.md").read_text().split("## Skipped\n", 1)[1]
        self.assertEqual(skipped,
            '- depends "A" ← "Nope" — no open item has the text "Nope"\n'
            '- depends "Nope" ← "A" — no open item has the text "Nope"\n'
            '- depends "C" ← "Done" — no open item has the text "Done"\n'
            '- depends "A" ← "A" — an item cannot depend on itself\n'
            '- depends "A" ← "B" — would close a dependency cycle\n'
            '- depends "C" ← nothing — needs no prerequisites\n'
            '- depends "" ← nothing — needs no prerequisites\n')

    def test_triage_merge_rewrites_needs(self):
        self.triage("# Backlog\n- [ ] One {#o111} {needs #p999}\n- [ ] Two {#t222} {needs #o111 #q888}\n"
                    "- [ ] User {needs #o111 #t222 #p999}\n- [ ] Other {needs #t222}\n- [ ] Plain\n"
                    "- [ ] Pre {#p999}\n",
                    {"merge": [{"items": ["One", "Two"], "text": "One and two"},
                               {"items": ["Plain", "Other"], "text": "Plain and other"}]})
        with mock.patch.object(board, "new_item_id", side_effect=["m111"]):
            board.cmd_triage_apply(self.root, "001")
        self.assertEqual(self.text(),
            "# Backlog\n- [ ] One and two {#m111} {needs #p999 #q888}\n- [x] One <!-- merged into triage 001 -->\n"
            "- [x] Two <!-- merged into triage 001 -->\n- [ ] User {needs #m111 #p999}\n"
            "- [ ] Plain and other {needs #m111}\n- [x] Other <!-- merged into triage 001 -->\n"
            "- [x] Plain <!-- merged into triage 001 -->\n- [ ] Pre {#p999}\n")

    def test_triage_merge_without_references_assigns_no_id(self):
        self.triage("# Backlog\n- [ ] One {needs #p999}\n- [ ] Two\n- [ ] Pre {#p999}\n",
                    {"merge": [{"items": ["One", "Two"], "text": "One and two"}]})
        with mock.patch.object(board, "new_item_id", side_effect=AssertionError("no id needed")):
            board.cmd_triage_apply(self.root, "001")
        self.assertIn("- [ ] One and two {needs #p999}\n", self.text())

    def test_triage_merge_keeps_setup_marker(self):
        self.triage("# Backlog\n- [ ] One {setup: Buy a number; Set the key}\n- [ ] Two {setup: Set the key; Add DNS}\n"
                    "- [ ] Three\n- [ ] Free\n",
                    {"merge": [{"items": ["One", "Two", "Three"], "text": "One two three"}]})
        board.cmd_triage_apply(self.root, "001")
        self.assertIn("- [ ] One two three {setup: Buy a number; Set the key; Add DNS}\n", self.text())
        self.assertEqual(board.cmd_next(self.root)["feature"], "Free")
        self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})

    def test_triage_retire_and_manual_drop_needs(self):
        self.triage("# Backlog\n- [ ] Old {#o111}\n- [ ] Phone {#p222}\n- [ ] User {needs #o111}\n"
                    "- [ ] Both {needs #p222 #o111 #k333}\n- [ ] Keep {#k333}\n",
                    {"retire": [{"item": "Old", "reason": "done in 010-x"}],
                     "manual": [{"item": "Phone", "reason": "needs a phone"}]})
        board.cmd_triage_apply(self.root, "001")
        self.assertEqual(self.text(),
            "# Backlog\n- [x] Old <!-- retired: done in 010-x -->\n- [x] Phone <!-- manual check: needs a phone -->\n"
            "- [ ] User\n- [ ] Both {needs #k333}\n- [ ] Keep {#k333}\n")

    def test_abort_requeue_keeps_long_feature_text(self):
        job_id = board.cmd_new(self.root, "Long merged item")
        (self.root / "jobs" / job_id / "feature.md").write_text("r" * 1000 + "\n")
        board.cmd_abort(self.root, job_id, requeue=True)
        self.assertTrue(self.text().endswith("- [ ] " + "r" * 1000 + "\n"))

    def test_requeue_with_feature_keeps_the_id_so_dependents_still_wait(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Gate {#g8t8}\n- [ ] Dependent {needs #g8t8}\n")
        out = board.cmd_next(self.root)
        (self.root / "jobs" / out["id"] / "feature.md").write_text(board.feature_text(out["feature"]))
        board.cmd_abort(self.root, out["id"], requeue=True)
        items = {i["text"]: i for i in board.backlog_items(self.root)}
        self.assertEqual(items["Dependent"]["waits"], ["g8t8"])
        self.assertEqual(self.text().count("{#g8t8}"), 1)  # the id moved to the new line, never copied

    def aborted_files(self, job_id):
        with board.locked_board(self.root) as b:
            return board.find(b, job_id)["files"]

    def test_abort_requeue_moved_spec_not_in_files(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Ship it\n")
        self.put_spec("Ship it", "# Ship\n")
        job_id = board.cmd_next(self.root)["id"]
        board.cmd_abort(self.root, job_id, requeue=True)
        self.assertNotIn("spec.md", self.aborted_files(job_id))
        self.assertEqual(self.spec_file("Ship it").read_text(), "# Ship\n")

    def test_abort_keeps_spec_in_files(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Ship it\n")
        self.put_spec("Ship it", "# Ship\n")
        job_id = board.cmd_next(self.root)["id"]
        board.cmd_abort(self.root, job_id, requeue=False)
        self.assertEqual(self.aborted_files(job_id), ["spec.md"])

    # --- backlog-spec: pre-written specs for follow-up items ---
    JOB = "095-bigboy"

    def followup(self, name, text):
        d = self.root / "jobs" / self.JOB / "followups"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text)

    def spec_file(self, text):
        return self.root / "backlog-specs" / (hashlib.sha1(text.encode()).hexdigest()[:12] + ".md")

    def test_backlog_spec_new_adds_item_and_spec(self):
        before = self.text()
        self.followup("a.md", "Backlog: new\nItem: Add retry to fetch\n\n# Retry\nDo it.\n\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out, {"added": ["Add retry to fetch (from 095-bigboy)"], "updated": [], "skipped": []})
        self.assertEqual(self.text(), before + "- [ ] Add retry to fetch (from 095-bigboy)\n")
        self.assertEqual(self.spec_file("Add retry to fetch (from 095-bigboy)").read_text(), "# Retry\nDo it.\n")

    def test_backlog_spec_writes_utf8(self):
        d = self.root / "jobs" / self.JOB / "followups"
        d.mkdir(parents=True, exist_ok=True)
        (d / "a.md").write_text("Backlog: new\nItem: Cafe sign\n\ncafé — ✓\n", encoding="utf-8")
        board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(self.spec_file("Cafe sign (from 095-bigboy)").read_text(encoding="utf-8"), "café — ✓\n")

    def test_backlog_spec_update_replaces_spec_keeps_line(self):
        before = self.text()
        self.followup("a.md", "Backlog: update Dark mode\n\nFirst body\n")
        self.assertEqual(board.cmd_backlog_spec(self.root, self.JOB),
                         {"added": [], "updated": ["Dark mode"], "skipped": []})
        self.assertEqual(self.text(), before)
        self.assertEqual(self.spec_file("Dark mode").read_text(), "First body\n")
        self.followup("a.md", "Backlog: update Dark mode\nSecond body\n")
        board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(self.text(), before)
        self.assertEqual(self.spec_file("Dark mode").read_text(), "Second body\n")

    def test_backlog_spec_update_without_match_adds_new(self):
        before = self.text()
        self.followup("a.md", "Backlog: update Light mode\nLight body\n")
        self.followup("b.md", "Backlog: update Old thing\nOld body\n")  # only a done item has this text
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out, {"added": ["Light mode (from 095-bigboy)", "Old thing (from 095-bigboy)"],
                               "updated": [], "skipped": []})
        self.assertEqual(self.text(), before + "- [ ] Light mode (from 095-bigboy)\n- [ ] Old thing (from 095-bigboy)\n")
        self.assertEqual(self.spec_file("Light mode (from 095-bigboy)").read_text(), "Light body\n")
        self.assertEqual(self.spec_file("Old thing (from 095-bigboy)").read_text(), "Old body\n")
        self.assertFalse(self.spec_file("Old thing").exists())

    def test_backlog_spec_skips_malformed_and_fails_when_none_processed(self):
        before = self.text()
        with self.assertRaises(SystemExit):  # no followups/ folder
            board.cmd_backlog_spec(self.root, self.JOB)
        (self.root / "jobs" / self.JOB / "followups").mkdir(parents=True)
        with self.assertRaises(SystemExit):  # empty folder
            board.cmd_backlog_spec(self.root, self.JOB)
        self.followup("1.md", "Backlog: maybe\nbody\n")
        self.followup("2.md", "Backlog: update   \nbody\n")
        self.followup("3.md", "Backlog: new\nNot an item line\nbody\n")
        self.followup("4.md", "Backlog: new\nItem:   \nbody\n")
        self.followup("5.md", "Backlog: new\nItem: Empty body\n\n  \n")
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):  # every file skipped
            board.cmd_backlog_spec(self.root, self.JOB)
        lines = err.getvalue().splitlines()
        self.assertEqual([line.split(":")[1].strip() for line in lines], ["skipped 1.md", "skipped 2.md", "skipped 3.md",
                                                                       "skipped 4.md", "skipped 5.md"])
        self.assertTrue(all(line.startswith("backlog-spec: skipped ") for line in lines))
        self.assertEqual(self.text(), before)
        self.assertFalse((self.root / "backlog-specs").exists())
        self.followup("6.md", "Backlog: new\nItem: Good one\nbody\n")
        with redirect_stderr(io.StringIO()):
            out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out, {"added": ["Good one (from 095-bigboy)"], "updated": [],
                               "skipped": ["1.md", "2.md", "3.md", "4.md", "5.md"]})
        self.assertEqual(self.text(), before + "- [ ] Good one (from 095-bigboy)\n")
        self.assertEqual(sorted(p.name for p in (self.root / "backlog-specs").iterdir()),
                         [self.spec_file("Good one (from 095-bigboy)").name])

    def test_backlog_spec_cli_prints_json(self):
        self.followup("a.md", "Backlog: update Dark mode\nBody\n")
        r = subprocess.run([sys.executable, str(ROOT / "skills" / "trevskills-scrum" / "board.py"), "--dir",
                            str(self.root), "backlog-spec", self.JOB], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"added": [], "updated": ["Dark mode"], "skipped": []})

    def test_next_moves_prewritten_spec(self):
        spec = self.spec_file("Add CSV export")
        spec.parent.mkdir()
        spec.write_text("# CSV\n")
        out = board.cmd_next(self.root)
        self.assertEqual(out, {"id": "001-add-csv-export", "feature": "Add CSV export", "points": 5})
        self.assertEqual((self.root / "jobs" / "001-add-csv-export" / "spec.md").read_text(), "# CSV\n")
        self.assertFalse(spec.exists())
        out = board.cmd_next(self.root)  # no spec file for this one: unchanged behaviour
        self.assertEqual(out, {"id": "002-dark-mode", "feature": "Dark mode", "points": None})
        self.assertEqual(list((self.root / "jobs" / "002-dark-mode").iterdir()), [])
        self.assertIn("- [x] Dark mode → 002-dark-mode\n", self.text())

    # --- pre-written specs are dropped when their item is edited, deleted or consumed by triage ---
    def put_spec(self, text, body):
        spec = self.spec_file(text)
        spec.parent.mkdir(exist_ok=True)
        spec.write_text(body)
        return spec

    def test_edit_text_drops_prewritten_spec(self):
        old = self.put_spec("Dark mode", "# Dark\n")
        other = self.put_spec("Add CSV export", "# CSV\n")
        board.backlog_op(self.root, "edit", index=2, text="Dark mode toggle")
        self.assertFalse(old.exists())
        self.assertFalse(self.spec_file("Dark mode toggle").exists())
        self.assertEqual(other.read_text(), "# CSV\n")
        out = board.cmd_next(self.root, 2)
        self.assertEqual(out, {"id": "001-dark-mode-toggle", "feature": "Dark mode toggle", "points": None})
        self.assertEqual(list((self.root / "jobs" / "001-dark-mode-toggle").iterdir()), [])

    def test_edit_points_or_same_text_keeps_spec(self):
        spec = self.put_spec("Dark mode", "# Dark\nbody\n")
        board.backlog_op(self.root, "edit", index=2, points=3)
        self.assertEqual(spec.read_bytes(), b"# Dark\nbody\n")
        board.backlog_op(self.root, "edit", index=2, text="  Dark \n mode <!-- -->")  # cleans to "Dark mode"
        self.assertEqual(spec.read_bytes(), b"# Dark\nbody\n")
        self.assertIn("- [ ] [3] Dark mode\n", self.text())

    def test_delete_drops_prewritten_spec(self):
        spec = self.put_spec("Dark mode", "# Dark\n")
        other = self.put_spec("Add CSV export", "# CSV\n")
        board.backlog_op(self.root, "delete", index=2)
        self.assertFalse(spec.exists())
        self.assertEqual(other.read_text(), "# CSV\n")
        board.backlog_op(self.root, "delete", index=0)  # a done item, no spec
        board.backlog_op(self.root, "add", text="No spec here")
        board.backlog_op(self.root, "delete", index=1)  # open item, no spec
        self.assertEqual([i["text"] for i in board.backlog_items(self.root)], ["Add CSV export"])
        self.assertEqual(other.read_text(), "# CSV\n")

    def test_delete_without_specs_folder_does_not_raise(self):
        board.backlog_op(self.root, "delete", index=2)
        self.assertFalse((self.root / "backlog-specs").exists())

    def test_spec_kept_while_another_open_item_has_text(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Twin\n- [ ] Twin\n- [x] Gone\n")
        spec = self.put_spec("Twin", "# Twin\n")
        board.backlog_op(self.root, "edit", index=0, text="Twin renamed")
        self.assertEqual(spec.read_text(), "# Twin\n")
        board.backlog_op(self.root, "add", text="Twin")
        board.backlog_op(self.root, "delete", index=1)
        self.assertEqual(spec.read_text(), "# Twin\n")
        board.backlog_op(self.root, "delete", index=2)  # the last open "Twin"
        self.assertFalse(spec.exists())

    def test_triage_apply_drops_specs_of_consumed_items(self):
        self.triage(
            "# Backlog\n- [ ] Alpha\n- [ ] Beta\n- [ ] Gamma\n- [ ] Delta\n- [ ] Epsilon\n- [ ] Zeta\n- [ ] Keep me\n",
            {"merge": [{"items": ["Alpha", "Beta"], "text": "Alpha and Beta"},
                       {"items": ["Zeta", "Nope"], "text": "Zeta and nope"}],
             "retire": [{"item": "Gamma", "reason": "obsolete"},
                        {"item": "Zeta", "reason": ""}],
             "manual": [{"item": "Delta", "reason": "needs a phone"}],
             "estimate": [{"item": "Epsilon", "points": 3, "why": "small"},
                          {"item": "Zeta", "points": 4}]})
        specs = {t: self.put_spec(t, f"# {t}\n") for t in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Keep me")}
        res = board.cmd_triage_apply(self.root, "001")
        self.assertEqual(res, {"merged": 1, "retired": 1, "manual": 1, "estimated": 1, "depends": 0, "skipped": 3})
        for t in ("Alpha", "Beta", "Gamma", "Delta"):
            self.assertFalse(specs[t].exists(), t)
        for t in ("Epsilon", "Zeta", "Keep me"):
            self.assertEqual(specs[t].read_text(), f"# {t}\n")
        self.assertFalse(self.spec_file("Alpha and Beta").exists())

    # --- job 1511: a retire that cites only aborted jobs (a requeued item) is refused and left open ---
    def retire_run(self, backlog, jobs, retire, extra=None):
        """Write board.json jobs and a plan retiring `retire` ({item, reason}); apply it. (result, stderr, Skipped body)."""
        (self.root / "board.json").write_text(json.dumps({"jobs": jobs}))
        n = self.triage(backlog, {"retire": [retire], **(extra or {})})["id"]
        err = io.StringIO()
        with redirect_stderr(err):
            res = board.cmd_triage_apply(self.root, n)
        skipped = (self.root / "triage" / n / "report.md").read_text().split("## Skipped\n", 1)[1]
        return res, err.getvalue(), skipped

    def test_triage_retire_citing_only_aborted_job_left_open(self):
        backlog = "# Backlog\n- [ ] Fix the widget {#wdgt}\n"
        res, err, skipped = self.retire_run(
            backlog, [{"id": "1400-fix-the-widget", "stage": "aborted", "reason": "requeue: base moved"}],
            {"item": "Fix the widget", "reason": "repeat of 1400-fix-the-widget"})
        self.assertEqual(res, {"merged": 0, "retired": 0, "manual": 0, "estimated": 0, "depends": 0, "skipped": 1})
        self.assertEqual(self.text(), backlog)
        self.assertEqual(skipped,
            '- retire "Fix the widget" — cites only aborted job(s) 1400-fix-the-widget; left open\n')
        self.assertEqual(err, 'triage 001: kept open "Fix the widget" — cites only aborted job(s) 1400-fix-the-widget\n')
        # by number after "job"
        res, err, skipped = self.retire_run(
            backlog, [{"id": "1400-fix-the-widget", "stage": "aborted", "reason": "requeue: base moved"}],
            {"item": "Fix the widget", "reason": "same as job 1400"})
        self.assertEqual((res["retired"], res["skipped"]), (0, 1))
        self.assertEqual(self.text(), backlog)

    def test_triage_retire_matching_closed_line_of_aborted_job_left_open(self):
        backlog = "# Backlog\n- [x] Fix the widget → 1400-fix-the-widget\n- [ ] Fix the widget\n"
        res, err, skipped = self.retire_run(
            backlog, [{"id": "1400-fix-the-widget", "stage": "aborted", "reason": "requeue: base moved"}],
            {"item": "Fix the widget", "reason": "already built"})
        self.assertEqual(res, {"merged": 0, "retired": 0, "manual": 0, "estimated": 0, "depends": 0, "skipped": 1})
        self.assertEqual(self.text(), backlog)
        self.assertEqual(skipped,
            '- retire "Fix the widget" — cites only aborted job(s) 1400-fix-the-widget; left open\n')
        self.assertIn('kept open "Fix the widget"', err)

    def test_triage_retire_requeued_item_of_aborted_job_left_open(self):
        backlog = "# Backlog\n- [x] Widget fix → 1400-widget\n- [ ] Fix the widget so it spins\n"
        key = hashlib.sha1(b"Fix the widget so it spins").hexdigest()[:12]
        res, err, skipped = self.retire_run(
            backlog, [{"id": "1400-widget", "stage": "aborted", "reason": "requeue: base moved", "requeued": key}],
            {"item": "Fix the widget so it spins", "reason": "already built"})
        self.assertEqual(res, {"merged": 0, "retired": 0, "manual": 0, "estimated": 0, "depends": 0, "skipped": 1})
        self.assertEqual(self.text(), backlog)
        self.assertEqual(skipped,
            '- retire "Fix the widget so it spins" — cites only aborted job(s) 1400-widget; left open\n')
        self.assertEqual(err, 'triage 001: kept open "Fix the widget so it spins" — cites only aborted job(s) 1400-widget\n')

    def test_triage_retire_citing_obsolete_abort_still_retires(self):
        for why in ("obsolete: the flag is gone", "looks already fixed: main has it"):
            with self.subTest(why=why):
                res, err, skipped = self.retire_run(
                    "# Backlog\n- [ ] Fix the widget\n", [{"id": "1400-fix-the-widget", "stage": "aborted", "reason": why}],
                    {"item": "Fix the widget", "reason": "see job 1400"})
                self.assertEqual((res["retired"], res["skipped"]), (1, 0))
                self.assertEqual(self.text(), "# Backlog\n- [x] Fix the widget <!-- retired: see job 1400 -->\n")
                self.assertEqual((err, skipped), ("", "None.\n"))

    def test_triage_retire_trevor_self_text_ignores_obsolete_abort(self):
        for why in ("obsolete: the flag is gone", "looks already fixed: main has it"):
            with self.subTest(why=why):
                backlog = "# Backlog\n- [ ] Fix the widget (trevor Self-Text 2026-11-20)\n"
                res, err, skipped = self.retire_run(
                    backlog, [{"id": "1400-fix-the-widget", "stage": "aborted", "reason": why}],
                    {"item": "Fix the widget (trevor Self-Text 2026-11-20)", "reason": "see job 1400"})
                self.assertEqual((res["retired"], res["skipped"]), (0, 1))
                self.assertEqual(self.text(), backlog)
                self.assertIn("cites only aborted job(s) 1400-fix-the-widget; left open", skipped)

    def test_triage_retire_with_done_or_unknown_job_still_retires(self):
        aborted = {"id": "1400-fix-the-widget", "stage": "aborted", "reason": "requeue: base moved"}
        cases = [
            ([aborted, {"id": "1401-widget-two", "stage": "done"}], "jobs 1400 and 1401 built it"),
            ([aborted, {"id": "1402-widget-three", "stage": "build"}], "1400-fix-the-widget and 1402-widget-three"),
            ([aborted], "built by 1399-not-here"),
            ([aborted], "messageManager 087 covers it"),
            ([aborted], "no longer wanted"),
        ]
        for jobs, reason in cases:
            with self.subTest(reason=reason):
                res, err, skipped = self.retire_run("# Backlog\n- [ ] Fix the widget\n", jobs,
                                                    {"item": "Fix the widget", "reason": reason})
                self.assertEqual((res["retired"], res["skipped"]), (1, 0))
                self.assertEqual(self.text(), f"# Backlog\n- [x] Fix the widget <!-- retired: {reason} -->\n")
                self.assertEqual((err, skipped), ("", "None.\n"))

    def test_triage_refused_retire_keeps_item_for_estimate(self):
        res, err, skipped = self.retire_run(
            "# Backlog\n- [ ] Fix the widget {#wdgt}\n- [ ] Use the widget {needs #wdgt}\n",
            [{"id": "1400-fix-the-widget", "stage": "aborted", "reason": "requeue: base moved"}],
            {"item": "Fix the widget", "reason": "job 1400"},
            {"estimate": [{"item": "Fix the widget", "points": 3, "why": "one fix"}]})
        self.assertEqual(res, {"merged": 0, "retired": 0, "manual": 0, "estimated": 1, "depends": 0, "skipped": 1})
        self.assertEqual(self.text(),
            "# Backlog\n- [ ] [3] Fix the widget {#wdgt} <!-- one fix -->\n- [ ] Use the widget {needs #wdgt}\n")

    # --- Human setup: a " {setup: step; step}" marker parks an item until Trevor clicks Setup done ---
    SETUP_LINE = ("- [ ] [3] Send SMS alerts {#k3f9} {needs #a1b2} {setup: Buy a Twilio number; Add TWILIO_TOKEN to .env}"
                  " → 003-x <!-- why -->")

    def test_setup_marker_round_trip(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n" + self.SETUP_LINE + "\n"
            "- [ ] Park me {setup: Add a DNS record}\n"
            "- [ ] Plain item\n")
        items = board.backlog_items(self.root)
        self.assertEqual([(i["text"], i["setup"]) for i in items], [
            ("Send SMS alerts", ["Buy a Twilio number", "Add TWILIO_TOKEN to .env"]),
            ("Park me", ["Add a DNS record"]),
            ("Plain item", []),
        ])
        first = items[0]
        self.assertEqual((first["id"], first["needs"], first["points"], first["job"], first["why"]),
                         ("k3f9", ["a1b2"], 3, "003-x", "why"))
        lines, parsed = board.read_backlog(self.root)
        self.assertEqual([board.format_item(i) for i in parsed], lines[1:])
        board.backlog_op(self.root, "edit", index=1, text="Park me now")
        self.assertIn("- [ ] Park me now {setup: Add a DNS record}\n", self.text())
        board.backlog_op(self.root, "edit", index=1, points=2)
        self.assertIn("- [ ] [2] Park me now {setup: Add a DNS record}\n", self.text())
        board.backlog_op(self.root, "move", index=2, delta=-1)
        self.assertTrue(self.text().endswith("- [ ] Plain item\n- [ ] [2] Park me now {setup: Add a DNS record}\n"))
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Park me {setup: Add a DNS record}\n")
        self.assertTrue(board.backlog_set_estimate(self.root, "Park me", 5, "two files"))
        self.assertEqual(self.text(), "# Backlog\n- [ ] [5] Park me {setup: Add a DNS record} <!-- two files -->\n")

    def test_backlog_add_setup(self):
        with mock.patch.object(board, "spawn_estimates") as spawn:
            board.main(["--dir", str(self.root), "backlog-add", "--setup",
                        "Buy a Twilio number; Add TWILIO_TOKEN to .env", "Send SMS alerts (from 152-x)"])
        spawn.assert_called_once_with(self.root, ["Send SMS alerts (from 152-x)"])
        self.assertTrue(self.plain().endswith(
            "some note the user wrote\n"
            "- [ ] Send SMS alerts (from 152-x) {setup: Buy a Twilio number; Add TWILIO_TOKEN to .env}\n"))
        # split on ";", trimmed, empty steps dropped, braces removed
        board.cmd_backlog_add(self.root, ["Messy"], setup=" ;  Get {a} key ;; Set }DNS{ ;  ")
        self.assertTrue(self.plain().endswith("- [ ] Messy {setup: Get a key; Set DNS}\n"))
        self.assertEqual(board.backlog_items(self.root)[-1]["setup"], ["Get a key", "Set DNS"])
        # without --setup nothing changes
        board.cmd_backlog_add(self.root, ["No setup here"])
        self.assertTrue(self.plain().endswith("- [ ] Messy {setup: Get a key; Set DNS}\n- [ ] No setup here\n"))

    def test_backlog_add_setup_empty_checklist(self):
        before = self.text()
        r = subprocess.run([sys.executable, str(ROOT / "skills" / "trevskills-scrum" / "board.py"), "--dir", str(self.root),
                            "backlog-add", "--setup", " ; {} ;", "Send SMS alerts"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("setup checklist is empty", r.stderr)
        self.assertEqual(self.text(), before)
        with self.assertRaises(SystemExit) as e:
            board.backlog_op(self.root, "add", text="Send SMS alerts", setup="  ")
        self.assertEqual(str(e.exception), "setup checklist is empty")
        self.assertEqual(self.text(), before)

    def test_next_skips_setup_item(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Parked {#park} {setup: Buy a number}\n- [ ] Needs parked {needs #park}\n- [ ] Free one\n")
        out = board.cmd_next(self.root)
        self.assertEqual(out["feature"], "Free one")
        self.assertEqual(self.text(), "# Backlog\n- [ ] Parked {#park} {setup: Buy a number}\n- [ ] Needs parked {needs #park}\n"
                                      f"- [x] Free one → {out['id']}\n")
        self.assertEqual(board.cmd_next(self.root), {"id": None, "feature": None})
        self.assertEqual(sorted(p.name for p in (self.root / "jobs").iterdir()), [out["id"]])

    def test_next_index_refuses_setup_item(self):
        board.cmd_new(self.root, "Something else")  # board.json exists
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Free\n- [ ] Parked {setup: Buy a number; Set the key}\n")
        before_backlog = self.text()
        before_board = (self.root / "board.json").read_bytes()
        with self.assertRaises(SystemExit) as e:
            board.cmd_next(self.root, 1)
        self.assertEqual(str(e.exception), "backlog item 1 waits on Human setup")
        self.assertEqual(self.text(), before_backlog)
        self.assertEqual((self.root / "board.json").read_bytes(), before_board)
        self.assertEqual(sorted(p.name for p in (self.root / "jobs").iterdir()), ["001-something-else"])

    def test_runall_start_skips_setup_items(self):
        backlog = ("# Backlog\n- [ ] Parked {#park} {setup: Buy a number}\n- [ ] Needs parked {needs #park}\n"
                   "- [ ] Free one\n")
        (self.root / "backlog.md").write_text(backlog)
        out = board.cmd_runall_start(self.root)
        self.assertEqual(out, {"id": "001-run-all", "children": ["002-free-one"]})
        self.assertEqual(self.text(), "# Backlog\n- [ ] Parked {#park} {setup: Buy a number}\n"
                                      "- [ ] Needs parked {needs #park}\n- [x] Free one → 002-free-one\n")
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Parked {setup: Buy a number}\n")
        self.assertEqual(board.cmd_runall_start(self.root), {"id": None, "children": []})
        self.assertEqual(self.text(), "# Backlog\n- [ ] Parked {setup: Buy a number}\n")

    def test_runall_start_match_leaves_nonmatching_open(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Lead item one\n- [ ] Other thing\n- [ ] LEAD two\n")
        out = board.cmd_runall_start(self.root, match="lead")
        self.assertEqual(out, {"id": "001-run-all", "children": ["002-lead-item-one", "003-lead-two"]})
        self.assertEqual(self.text(), "# Backlog\n- [x] Lead item one → 002-lead-item-one\n- [ ] Other thing\n"
                                      "- [x] LEAD two → 003-lead-two\n")
        # two words: an item must contain both
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Lead item one\n- [ ] Lead two\n- [ ] Item three\n")
        out = board.cmd_runall_start(self.root, match="  ITEM   lead ")
        self.assertEqual(out, {"id": "004-run-all", "children": ["005-lead-item-one"]})
        self.assertEqual(self.text(), "# Backlog\n- [x] Lead item one → 005-lead-item-one\n- [ ] Lead two\n"
                                      "- [ ] Item three\n")

    def test_runall_start_match_holds_dependents(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Base other {#base}\n- [ ] Lead on base {needs #base}\n- [ ] Lead root {#root}\n"
            "- [ ] Lead child {needs #root}\n- [ ] Other on root {needs #root}\n")
        out = board.cmd_runall_start(self.root, match="lead")
        self.assertEqual(out, {"id": "001-run-all", "children": ["002-lead-root", "003-lead-child"]})
        self.assertEqual(self.text(), "# Backlog\n- [ ] Base other {#base}\n- [ ] Lead on base {needs #base}\n"
                                      "- [x] Lead root {#root} → 002-lead-root\n"
                                      "- [x] Lead child {needs #root} → 003-lead-child\n"
                                      "- [ ] Other on root {needs #root}\n")
        jobs = {j["id"]: j for j in json.loads((self.root / "board.json").read_text())["jobs"]}
        self.assertEqual(jobs["003-lead-child"]["depends_on"], ["002-lead-root"])

    def test_runall_start_match_none(self):
        board.cmd_new(self.root, "Something else")  # board.json exists
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Lead item one\n- [ ] Other thing\n")
        before_backlog, before_board = self.text(), (self.root / "board.json").read_bytes()
        for match in ("nomatch", "", "   "):
            self.assertEqual(board.cmd_runall_start(self.root, match=match), {"id": None, "children": []}, match)
            self.assertEqual(self.text(), before_backlog, match)
            self.assertEqual((self.root / "board.json").read_bytes(), before_board, match)
        self.assertEqual(sorted(p.name for p in (self.root / "jobs").iterdir()), ["001-something-else"])

    def test_setup_done_op(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] [?] Parked {#park} {setup: Buy a number; Set the key} <!-- why -->\n"
            "- [ ] Needs parked {needs #park}\n- [x] Done parked {setup: Old step} → 001-old\n- [ ] Plain\n")
        items = board.backlog_op(self.root, "setup-done", index=0)
        self.assertEqual(items[0]["setup"], [])
        self.assertEqual(self.text(), "# Backlog\n- [ ] [?] Parked {#park} <!-- why -->\n"
                                      "- [ ] Needs parked {needs #park}\n- [x] Done parked {setup: Old step} → 001-old\n"
                                      "- [ ] Plain\n")
        for index in (0, 2, 3):
            before = self.text()
            with self.assertRaises(SystemExit) as e:
                board.backlog_op(self.root, "setup-done", index=index)
            self.assertEqual(str(e.exception), f"backlog item {index} has no Human setup")
            self.assertEqual(self.text(), before)
        self.assertEqual(board.cmd_next(self.root)["feature"], "Parked")

    def test_setup_done_close_it_by_hand_marks_item_done(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Gate (Trevor: Close it by hand) {#75z3} {p:4} {setup: Do it} <!-- why -->\n"
            "- [ ] Waits {needs #75z3}\n- [ ] Plain gate {#pg} {setup: Step}\n")
        board.backlog_op(self.root, "setup-done", index=0)
        self.assertEqual(self.text(), "# Backlog\n- [x] Gate (Trevor: Close it by hand) {#75z3} {p:4} <!-- why -->\n"
                                      "- [ ] Waits {needs #75z3}\n- [ ] Plain gate {#pg} {setup: Step}\n")
        self.assertEqual(board.cmd_next(self.root)["feature"], "Waits")  # the gate released its needs and was not claimed
        board.backlog_op(self.root, "setup-done", index=2)  # no `close it by hand`: only the marker is cut, stays open
        self.assertIn("- [ ] Plain gate {#pg}\n", self.text())

    # --- {p:N} importance marker ---
    def test_priority_marker_round_trip(self):
        backlog = ("# Backlog\n"
                   "- [ ] Plain {p:3}\n"
                   "- [ ] [5] Pointed {p:1} <!-- why -->\n"
                   "- [ ] [8] Unknown {#k3f9} {p:5}\n"
                   "- [ ] Needs {p:2} {needs #k3f9}\n"
                   "- [ ] Setup {p:4} {setup: Buy a number}\n"
                   "- [x] [3] All {#a1b2} {p:5} {needs #k3f9} {setup: Step one; Step two} → 003-x <!-- why -->\n"
                   "- [x] Claimed {p:1} → 004-y\n"
                   "- [ ] Zero {p:0}\n"
                   "- [ ] Six {p:6}\n"
                   "- [ ] Letter {p:x}\n"
                   "- [ ] Unmarked\n")
        (self.root / "backlog.md").write_text(backlog)
        lines, parsed = board.read_backlog(self.root)
        self.assertEqual([board.format_item(i) for i in parsed], lines[1:])
        self.assertEqual([(i["text"], i["priority"]) for i in parsed], [
            ("Plain", 3), ("Pointed", 1), ("Unknown", 5), ("Needs", 2), ("Setup", 4), ("All", 5), ("Claimed", 1),
            ("Zero {p:0}", None), ("Six {p:6}", None), ("Letter {p:x}", None), ("Unmarked", None)])
        all_ = parsed[5]
        self.assertEqual((all_["id"], all_["needs"], all_["setup"], all_["job"], all_["why"], all_["points"]),
                         ("a1b2", ["k3f9"], ["Step one", "Step two"], "003-x", "why", 3))

    def test_priority_marker_survives_rewrites(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] One {#o111} {p:4} {needs #t222}\n- [ ] Two {#t222} {p:2}\n"
                                              "- [ ] Three {p:5}\n")
        board.backlog_op(self.root, "edit", index=0, text="One edited", points=3)
        self.assertIn("- [ ] [3] One edited {#o111} {p:4} {needs #t222}\n", self.text())
        board.backlog_op(self.root, "move", index=0, delta=1)
        self.assertEqual(self.text(), "# Backlog\n- [ ] Two {#t222} {p:2}\n- [ ] [3] One edited {#o111} {p:4} {needs #t222}\n"
                                      "- [ ] Three {p:5}\n")
        board.backlog_op(self.root, "move", index=2, to=0)
        self.assertEqual(self.text(), "# Backlog\n- [ ] Three {p:5}\n- [ ] Two {#t222} {p:2}\n"
                                      "- [ ] [3] One edited {#o111} {p:4} {needs #t222}\n")
        self.assertTrue(board.backlog_set_estimate(self.root, "Three", 2, "tiny"))
        self.assertIn("- [ ] [2] Three {p:5} <!-- tiny -->\n", self.text())
        out = board.cmd_next(self.root)
        self.assertIn(f"- [x] [2] Three {{p:5}} → {out['id']} <!-- tiny -->\n", self.text())
        # triage-apply depends and estimate rewrites
        self.triage("# Backlog\n- [ ] Api {p:3}\n- [ ] Ui {p:5}\n",
                    {"estimate": [{"item": "Ui", "points": 5, "why": "page"}],
                     "depends": [{"item": "Ui", "needs": ["Api"], "why": "calls it"}]})
        with mock.patch.object(board, "new_item_id", side_effect=["api1"]):
            board.cmd_triage_apply(self.root, "001")
        self.assertEqual(self.text(), "# Backlog\n- [ ] Api {#api1} {p:3}\n- [ ] [5] Ui {p:5} {needs #api1} <!-- page -->\n")
        # cloud-claim and runall-start claims
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Cloudy {p:4}\n")
        (self.root / "backlog-specs").mkdir(exist_ok=True)
        board.spec_path(self.root, "Cloudy").write_text("## Likely files\n- `c.py`\n")
        cid = board.cmd_cloud_claim(self.root, 1)["claimed"][0]["id"]
        self.assertEqual(self.text(), f"# Backlog\n- [x] Cloudy {{p:4}} → {cid}\n")
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Runner {#r111} {p:1}\n")
        kid = board.cmd_runall_start(self.root)["children"][0]
        self.assertEqual(self.text(), f"# Backlog\n- [x] Runner {{#r111}} {{p:1}} → {kid}\n")

    def test_setup_done_keeps_priority_marker(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] [?] Parked {#park} {p:4} {needs #zzzz} {setup: Buy a number; Set the key} <!-- why -->\n")
        board.backlog_op(self.root, "setup-done", index=0)
        self.assertEqual(self.text(), "# Backlog\n- [ ] [?] Parked {#park} {p:4} {needs #zzzz} <!-- why -->\n")

    def test_backlog_add_priority_flag(self):
        with mock.patch.object(board, "spawn_estimates"):
            board.main(["--dir", str(self.root), "backlog-add", "--priority", "4", "a", "b"])
        self.assertTrue(self.plain().endswith("some note the user wrote\n- [ ] a {p:3}\n- [ ] b {p:3}\n"))  # agent cap
        board.backlog_op(self.root, "add", text="c", priority=4)
        self.assertTrue(self.plain().endswith("- [ ] b {p:3}\n- [ ] c {p:3}\n"))
        board.cmd_backlog_add(self.root, ["d"], setup="Buy a number", priority=2)
        self.assertTrue(self.plain().endswith("- [ ] d {p:2} {setup: Buy a number}\n"))
        with mock.patch.object(board, "spawn_estimates"):
            board.main(["--dir", str(self.root), "backlog-add", "e"])
        self.assertTrue(self.plain().endswith("- [ ] d {p:2} {setup: Buy a number}\n- [ ] e\n"))

    def test_backlog_add_priority_rejects_out_of_range(self):
        before = self.text()
        for bad in (0, 6, True, "4", 2.0):
            with self.assertRaises(SystemExit, msg=bad):
                board.cmd_backlog_add(self.root, ["a", "b"], priority=bad)
            with self.assertRaises(SystemExit, msg=bad):
                board.backlog_op(self.root, "add", text="a", priority=bad)
        for bad in ("0", "6", "abc"):
            with mock.patch.object(board, "spawn_estimates"), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit, msg=bad):
                board.main(["--dir", str(self.root), "backlog-add", "--priority", bad, "a"])
        self.assertEqual(self.text(), before)

    def test_next_claims_highest_priority_first(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Unmarked\n- [ ] Two {p:2}\n- [ ] Three {p:3}\n"
                                              "- [ ] Five A {p:5}\n- [ ] Five B {p:5}\n")
        got = [board.cmd_next(self.root)["feature"] for _ in range(6)]
        self.assertEqual(got, ["Five A", "Five B", "Three", "Unmarked", "Two", None])

    def test_next_priority_skips_waiting_item(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Low {#low1} {p:1}\n- [ ] Parked {p:5} {setup: Buy}\n"
                                              "- [ ] Blocked {p:5} {needs #low1}\n- [ ] Mid {p:3}\n")
        self.assertEqual(board.cmd_next(self.root)["feature"], "Mid")
        self.assertEqual(board.cmd_next(self.root)["feature"], "Low")

    def test_next_index_ignores_priority(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] High {p:5}\n- [ ] Low {p:1}\n")
        self.assertEqual(board.cmd_next(self.root, index=1)["feature"], "Low")

    def test_triage_merge_takes_max_priority(self):
        self.triage("# Backlog\n- [ ] One {p:2}\n- [ ] Two\n- [ ] Three {p:3}\n",
                    {"merge": [{"items": ["One", "Two", "Three"], "text": "All three"}]})
        board.cmd_triage_apply(self.root, "001")
        self.assertIn("- [ ] All three {p:3}\n", self.text())

    def test_triage_merge_without_priority_has_none(self):
        self.triage("# Backlog\n- [ ] One\n- [ ] Two\n",
                    {"merge": [{"items": ["One", "Two"], "text": "Both"}]})
        board.cmd_triage_apply(self.root, "001")
        self.assertTrue(self.text().startswith("# Backlog\n- [ ] Both\n"))
        self.assertEqual(board.backlog_items(self.root)[0]["priority"], None)

    def test_backlog_items_carry_priority(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Marked {p:5}\n- [ ] Unmarked\n")
        items = board.backlog_items(self.root)
        self.assertEqual([(i["text"], i["priority"]) for i in items], [("Marked", 5), ("Unmarked", None)])


    # --- {by:…} source marker ---
    def test_source_marker_round_trip(self):
        full = "- [x] [3] All {#a1b2} {p:5} {needs #k3f9} {setup: Step one; Step two} {by:t} → 003-x <!-- why -->"
        backlog = ("# Backlog\n" + full + "\n"
                   "- [ ] Mine {p:4} {by:t}\n"
                   "- [ ] Later {p:1} {by:back}\n"
                   "- [ ] Agent {p:2}\n"
                   "- [ ] Bad {by:x}\n")
        (self.root / "backlog.md").write_text(backlog)
        lines, parsed = board.read_backlog(self.root)
        self.assertEqual([board.format_item(i) for i in parsed], lines[1:])
        self.assertEqual(board.format_item(parsed[0]), full)
        self.assertEqual([(i["text"], i["by"]) for i in parsed],
                         [("All", "t"), ("Mine", "t"), ("Later", "back"), ("Agent", None), ("Bad {by:x}", None)])
        self.assertEqual((parsed[0]["setup"], parsed[0]["job"], parsed[0]["why"]), (["Step one", "Step two"], "003-x", "why"))
        self.assertEqual([i["by"] for i in board.backlog_items(self.root)], ["t", "t", "back", None, None])

    def test_source_marker_survives_setup_done_and_claim(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] [?] Parked {#park} {p:4} {setup: Buy a number} {by:t} <!-- why -->\n"
            "- [ ] Two {p:1} {by:back}\n- [ ] Three {p:5} {by:t}\n")
        board.backlog_op(self.root, "setup-done", index=0)
        self.assertEqual(self.text(), "# Backlog\n- [ ] [?] Parked {#park} {p:4} {by:t} <!-- why -->\n"
                                      "- [ ] Two {p:1} {by:back}\n- [ ] Three {p:5} {by:t}\n")
        board.backlog_op(self.root, "edit", index=0, text="Parked edited", points=3)
        board.backlog_op(self.root, "move", index=1, delta=-1)
        self.assertEqual(self.text(), "# Backlog\n- [ ] Two {p:1} {by:back}\n"
                                      "- [ ] [3] Parked edited {#park} {p:4} {by:t} <!-- why -->\n- [ ] Three {p:5} {by:t}\n")
        out = board.cmd_next(self.root)
        self.assertEqual(out["feature"], "Three")
        self.assertIn(f"- [x] Three {{p:5}} {{by:t}} → {out['id']}\n", self.text())

    def test_backlog_add_source_rules(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] A\n")
        cases = [(("--trevor", "T1"), "- [ ] T1 {p:4} {by:t}"),
                 (("--trevor", "--priority", "2", "T2"), "- [ ] T2 {p:4} {by:t}"),
                 (("--trevor", "--priority", "5", "T3"), "- [ ] T3 {p:5} {by:t}"),
                 (("--back", "B1"), "- [ ] B1 {p:1} {by:back}"),
                 (("--priority", "5", "G5"), "- [ ] G5 {p:3}"),
                 (("--priority", "4", "G4"), "- [ ] G4 {p:3}"),
                 (("--priority", "2", "G2"), "- [ ] G2 {p:2}"),
                 (("G0",), "- [ ] G0"),
                 (("--critical", "--priority", "2", "C2"), "- [ ] C2 {p:5}")]
        for args, line in cases:
            with self.subTest(args=args):
                self.assertEqual(self.add_cli(*args), (0, ""))
                self.assertTrue(self.plain().endswith("\n" + line + "\n"), self.plain())
        self.assertEqual(self.add_cli("--top", "X"), (0, ""))
        self.assertTrue(self.plain().startswith("# Backlog\n- [ ] X {p:5} {by:t}\n- [ ] A\n"))
        board.backlog_op(self.root, "add", text="Op trevor", by="t")
        board.backlog_op(self.root, "add", text="Op agent", priority=5)
        board.backlog_op(self.root, "add", text="Op critical", critical=True)
        self.assertTrue(self.plain().endswith("- [ ] Op trevor {p:4} {by:t}\n- [ ] Op agent {p:3}\n- [ ] Op critical {p:5}\n"))

    def test_backlog_add_source_flag_conflicts(self):
        before = self.text()
        for args, msg in ((("--back", "--top", "Z"), "--back cannot be combined with --top or --priority"),
                          (("--back", "--priority", "1", "Z"), "--back cannot be combined with --top or --priority"),
                          (("--critical", "--trevor", "Z"), "--critical is only for agent items"),
                          (("--critical", "--top", "Z"), "--critical is only for agent items"),
                          (("--critical", "--back", "Z"), "--critical is only for agent items")):
            with self.subTest(args=args):
                code, err = self.add_cli(*args)
                self.assertNotEqual(code, 0)
                self.assertIn(msg, err)
                self.assertEqual(self.text(), before)
        with self.assertRaises(SystemExit) as e:
            board.backlog_op(self.root, "add", text="Z", by="back", top=True)
        self.assertEqual(str(e.exception), "--back cannot be combined with --top or --priority")
        self.assertEqual(self.text(), before)

    def test_triage_merge_carries_source_marker(self):
        self.triage("# Backlog\n- [ ] One {p:2}\n- [ ] Two {p:4} {by:t}\n- [ ] Three {p:1} {by:back}\n"
                    "- [ ] Four {p:1} {by:back}\n- [ ] Five\n- [ ] Six {p:3}\n- [ ] Seven\n",
                    {"merge": [{"items": ["One", "Two", "Three"], "text": "Mine"},
                               {"items": ["Four", "Five"], "text": "Back"},
                               {"items": ["Six", "Seven"], "text": "Agent"}]})
        board.cmd_triage_apply(self.root, "001")
        items = [i for i in board.backlog_items(self.root) if not i["done"]]
        self.assertEqual([(i["text"], i["by"]) for i in items], [("Mine", "t"), ("Back", "back"), ("Agent", None)])
        self.assertIn("- [ ] Mine {p:4} {by:t}\n", self.text())
        self.assertIn("- [ ] Agent {p:3}\n", self.text())

    def test_rank_backlog_all_applies_source_rules(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n"
            "- [ ] Mine low {p:4} {by:t}\n"
            "- [ ] Mine top {p:5} {by:t}\n"
            "- [ ] Mine raised {by:t}\n"
            "- [ ] Later {p:1} {by:back}\n"
            "- [ ] Agent loud {p:5}\n"
            "- [ ] Agent stale {p:3}\n"
            "- [ ] Agent none {p:5}\n"
            "- [x] Done agent {p:5} → 001-x\n")
        answers = {"Mine low": (0.2, 0.3, 0.1, "docs-rules"), "Mine top": (1, 2, 0.9, "bug"),
                   "Mine raised": (3.8, 3, 0.9, "bug"), "Agent loud": (3.8, 3, 0.9, "bug"),
                   "Agent stale": (3.8, 0.3, 0.9, "bug"), "Agent none": None}
        out, asked = self.rank_backlog(answers, None, "--all")
        self.assertEqual(out, {"rated": 5, "unrated": 1, "skipped": 1})
        self.assertEqual(sorted(asked), sorted(answers))  # no call for the back item or the done line
        self.assertEqual(self.text(), "# Backlog\n"
                         "- [ ] Mine low {p:4} {by:t}\n"  # never below 4, even when Jev says p1
                         "- [ ] Mine top {p:5} {by:t}\n"  # a Trevor p5 is never lowered
                         "- [ ] Mine raised {p:5} {by:t}\n"
                         "- [ ] Later {p:1} {by:back}\n"
                         "- [ ] Agent loud {p:3}\n"
                         "- [ ] Agent stale {p:1}\n"  # necessity under 0.5: p1
                         "- [ ] Agent none {p:5}\n"  # none leaves the line alone
                         "- [x] Done agent {p:5} → 001-x\n")
        # an item edited or deleted mid-run is left alone
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Edit me {p:5}\n- [ ] Delete me {p:5}\n- [ ] Keep me {p:5}\n")
        after = "# Backlog\n- [ ] Edit me please {p:5}\n- [ ] Keep me {p:5}\n"

        def during(ticket):
            (self.root / "backlog.md").write_text(after)
        out, _ = self.rank_backlog({t: (2, 2, 0.9, "bug") for t in ("Edit me", "Delete me", "Keep me")}, during, "--all")
        self.assertEqual(out, {"rated": 1, "unrated": 2, "skipped": 0})
        self.assertEqual(self.text(), "# Backlog\n- [ ] Edit me please {p:5}\n- [ ] Keep me {p:3}\n")

    def test_rank_backlog_critical_needs_jev_confirm(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Critical: refunds charge twice\n- [ ] Critical: typo in footer\n"
            "- [ ] Critical: mine {by:t}\n- [ ] Plain bug\n")
        answers = {t: (3.8, 3, 0.9, "bug") for t in ("Critical: refunds charge twice", "Critical: typo in footer",
                                                      "Critical: mine", "Plain bug")}
        critical = {"Critical: refunds charge twice": 0.9, "Critical: typo in footer": 0.2}
        out, asked = self.rank_backlog(answers, None, critical=critical)
        self.assertEqual(out, {"rated": 4, "unrated": 0, "skipped": 0})
        self.assertEqual([a for a in asked if isinstance(a, tuple)],
                         [("critical", "Critical: refunds charge twice"), ("critical", "Critical: typo in footer")])
        self.assertEqual(self.text(), "# Backlog\n- [ ] Critical: refunds charge twice {p:5}\n"
                                      "- [ ] Critical: typo in footer {p:3}\n- [ ] Critical: mine {p:5} {by:t}\n"
                                      "- [ ] Plain bug {p:3}\n")
        log = [l.split("\t") for l in (self.root / "jev.log").read_text().splitlines()]
        self.assertEqual([(f[1], f[4]) for f in log if f[1] == "critical"], [("critical", "critical"), ("critical", "normal")])

    def test_migrate_backlog_sources_once(self):
        base = Path(self.tmp.name)
        for name in ("alpha", "empty"):
            (base / name / "scrum").mkdir(parents=True)
        (base / "nosrum").mkdir()
        alpha = base / "alpha" / "scrum" / "backlog.md"
        alpha.write_text(
            "# Backlog\n"
            "- [ ] Add dark mode — Trevor 2026-11-01\n"
            "- [ ] Big ask {p:5}\n"
            "- [ ] Small ask {p:2}\n"
            "- [ ] Tidy the header (from 123-fix-nav) {p:5}\n"
            "- [ ] Cover the gap (gap of 200-big) {p:4}\n"
            "- [ ] Phase work (Phase 2 of 300-road)\n"
            "- [ ] Merged thing (merged: digest 041) {p:4}\n"
            "- [ ] Apply digest 048 p1 to lanes/newjob.md {p:5}\n"
            "- [ ] Create digest 035 p2 skill at x {p:2}\n"
            "- [ ] Old (pre-existing, from 412-x) {p:3}\n"
            "- [ ] Already mine {p:4} {by:t}\n"
            "- [ ] Already back {p:1} {by:back}\n"
            "- [x] Done line {p:5} → 001-x\n"
            "note\n")
        reg = base / "projects.json"
        reg.write_text(json.dumps([str(base / "alpha"), str(base / "empty"), str(base / "nosrum")]))
        with mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(reg)}):
            self.assertEqual(board.migrate_backlog_sources(), ["alpha", "empty"])
            want = ("# Backlog\n"
                    "- [ ] Add dark mode — Trevor 2026-11-01 {p:4} {by:t}\n"
                    "- [ ] Big ask {p:5} {by:t}\n"
                    "- [ ] Small ask {p:4} {by:t}\n"
                    "- [ ] Tidy the header (from 123-fix-nav) {p:3}\n"
                    "- [ ] Cover the gap (gap of 200-big) {p:3}\n"
                    "- [ ] Phase work (Phase 2 of 300-road)\n"
                    "- [ ] Merged thing (merged: digest 041) {p:3}\n"
                    "- [ ] Apply digest 048 p1 to lanes/newjob.md {p:3}\n"
                    "- [ ] Create digest 035 p2 skill at x {p:2}\n"
                    "- [ ] Old (pre-existing, from 412-x) {p:3}\n"
                    "- [ ] Already mine {p:4} {by:t}\n"
                    "- [ ] Already back {p:1} {by:back}\n"
                    "- [x] Done line {p:5} → 001-x\n"
                    "note\n")
            self.assertEqual(alpha.read_text(), want)
            self.assertTrue((base / "alpha" / "scrum" / "backlog-sources.done").is_file())
            self.assertTrue((base / "empty" / "scrum" / "backlog-sources.done").is_file())
            self.assertFalse((base / "empty" / "scrum" / "backlog.md").exists())
            alpha.write_text(alpha.read_text() + "- [ ] Added after {p:5}\n")
            self.assertEqual(board.migrate_backlog_sources(), [])
            self.assertEqual(alpha.read_text(), want + "- [ ] Added after {p:5}\n")


    # --- rank-backlog ---
    RANK_BACKLOG = ("# Backlog\n"
                    "- [ ] [5] Add CSV export {#ab12} {needs #cd34} {setup: Buy a key} <!-- touches orders API -->\n"
                    "- [ ] Already rated {p:3}\n"
                    "- [x] Old thing → 001-old-thing\n"
                    "- [x] Closed unmarked\n"
                    "note line\n"
                    "- [ ] Polish the footer\n"
                    "- [ ] Jev chokes on this\n")

    def rank_backlog(self, answers, during=None, *flags, critical=None):
        """Run rank-backlog via main with jev.ask stubbed; answers maps ticket text -> (importance, necessity, progress,
        kind) or None (Jev error). Returns (printed JSON, the tickets Jev was asked about)."""
        (self.root / "project.md").write_text("- Notes: Ship the orders app\n")
        asked = []

        def fake(state, questions, timeout=jev.TIMEOUT, key=None):
            if isinstance(state, str):  # the critical step: one noul on the ticket text
                asked.append(("critical", state))
                return {q: {"noul": critical[state]} for q in questions}
            asked.append(state["ticket"])
            if during:
                during(state["ticket"])
            a = answers[state["ticket"]]
            if a is None:
                raise jev.JevError("down")
            return {"importance": {"score": a[0]}, "necessity": {"score": a[1]}, "progress": {"noul": a[2]},
                    "kind": {"choice": a[3]}}
        out = io.StringIO()
        with mock.patch.object(jev, "ask", side_effect=fake), mock.patch("sys.stdout", out):
            board.main(["--dir", str(self.root), "rank-backlog", *flags])
        return json.loads(out.getvalue()), asked

    ANSWERS = {"Add CSV export": (3.8, 2, 0.9, "feature"), "Polish the footer": (2, 2, 0.2, "ui-polish"),
               "Jev chokes on this": None}

    def test_rank_backlog_rates_only_unmarked_open_items(self):
        (self.root / "backlog.md").write_text(self.RANK_BACKLOG)
        out, asked = self.rank_backlog(self.ANSWERS)
        self.assertEqual(out, {"rated": 2, "unrated": 1, "skipped": 1})
        self.assertEqual(asked, ["Add CSV export", "Polish the footer", "Jev chokes on this"])
        self.assertEqual(self.text(), "# Backlog\n"  # Jev's p5 for the agent item is capped at p3
                         "- [ ] [5] Add CSV export {#ab12} {p:3} {needs #cd34} {setup: Buy a key} <!-- touches orders API -->\n"
                         "- [ ] Already rated {p:3}\n"
                         "- [x] Old thing → 001-old-thing\n"
                         "- [x] Closed unmarked\n"
                         "note line\n"
                         "- [ ] Polish the footer {p:2}\n"
                         "- [ ] Jev chokes on this\n")
        log = (self.root / "jev.log").read_text().splitlines()
        self.assertEqual([(len(l.split("\t")), l.split("\t")[1], l.split("\t")[4]) for l in log],
                         [(6, "rank", "p5 feature"), (6, "rank", "p2 ui-polish"), (6, "rank", "none")])

    def test_rank_backlog_second_run_makes_no_calls(self):
        (self.root / "backlog.md").write_text(self.RANK_BACKLOG)
        self.rank_backlog(self.ANSWERS | {"Jev chokes on this": (1, 2, 0.9, "tests")})
        self.assertIn("- [ ] [5] Add CSV export {#ab12} {p:3} {needs", self.text())
        self.assertIn("- [ ] Jev chokes on this {p:2}\n", self.text())
        before = (self.root / "backlog.md").read_bytes()
        out, asked = self.rank_backlog({})
        self.assertEqual((out, asked), ({"rated": 0, "unrated": 0, "skipped": 4}, []))
        self.assertEqual((self.root / "backlog.md").read_bytes(), before)

    def test_rank_backlog_skips_item_edited_mid_run(self):
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Edit me\n- [ ] Delete me\n- [ ] Keep me\n")

        def during(ticket):
            if ticket == "Keep me":  # the last call: change the file after rank-backlog read it
                (self.root / "backlog.md").write_text("# Backlog\n- [ ] Edit me please\n- [ ] Keep me\n"
                                                      "- [ ] Added meanwhile\n")
        out, asked = self.rank_backlog({t: (2, 2, 0.9, "bug") for t in ("Edit me", "Delete me", "Keep me")}, during)
        self.assertEqual(out, {"rated": 1, "unrated": 2, "skipped": 0})
        self.assertEqual(self.text(), "# Backlog\n- [ ] Edit me please\n- [ ] Keep me {p:3}\n- [ ] Added meanwhile\n")


class WorkerBacklogTest(unittest.TestCase):
    """Job 1504: on a shop or cloud worker, backlog adds go into jobs/<id>/followups/add-<n>.md (the folder that syncs
    home through the Artifacts push), and the home backlog-spec files them in the right project's backlog."""
    BOARD_PY = ROOT / "skills" / "trevskills-scrum" / "board.py"
    JOB = "042-x"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home, self.other = base / "homerepo", base / "otherrepo"
        for repo in (self.home, self.other):
            (repo / "scrum").mkdir(parents=True)
            (repo / "scrum" / "backlog.md").write_text("# Backlog\n- [ ] Existing item\n")
        self.root = self.home / "scrum"
        self.registry = base / "projects.json"
        self.registry.write_text(json.dumps([str(self.home), str(self.other)]))
        env = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(self.registry),
                                           "SCRUM_COOLDOWN": str(base / "no-cooldown")})
        env.start()
        self.addCleanup(env.stop)
        for var in ("SCRUM_SHOP", "CLAUDE_CODE_REMOTE", "SCRUM_API_WORKER"):
            os.environ.pop(var, None)
        self.gate = board.jev_gate()  # add files get the dupe check: never a real Jev call, and no match unless stubbed
        for p in (mock.patch.object(board, "jev_gate", return_value=self.gate),
                  mock.patch.object(self.gate.jev, "rank", lambda t, items, q: [0.0] * len(items))):
            p.start()
            self.addCleanup(p.stop)

    def cli(self, *args, worker="SCRUM_SHOP"):
        """B backlog-add in process (no detached estimate spawns) with worker ("SCRUM_SHOP", "CLAUDE_CODE_REMOTE",
        "SCRUM_API_WORKER" or None) set; returns (exit code, stderr text)."""
        env = ({"SCRUM_SHOP": "1"} if worker == "SCRUM_SHOP" else {"SCRUM_API_WORKER": "1"} if worker == "SCRUM_API_WORKER"
               else {"CLAUDE_CODE_REMOTE": "true"} if worker else {})
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(board, "spawn_estimates") as self.estimates, \
                redirect_stderr(err):
            try:
                board.main(["--dir", str(self.root), "backlog-add", *args])
            except SystemExit as e:
                return (e.code if isinstance(e.code, int) else 1), err.getvalue() + (e.code if isinstance(e.code, str) else "")
        return 0, err.getvalue()

    def followups(self):
        return self.root / "jobs" / self.JOB / "followups"

    def backlog(self, repo):
        return (repo / "scrum" / "backlog.md").read_bytes()

    def write_add(self, name, text):
        self.followups().mkdir(parents=True, exist_ok=True)
        (self.followups() / name).write_text(text)

    def open_lines(self, repo):
        return [line for line in (repo / "scrum" / "backlog.md").read_text().splitlines() if line.startswith("- [ ]")]

    # --- job 2812: worker adds get the dupe check; a marked dupe closes with its twin ---
    TWIN = "# Backlog\n- [ ] Split garmentDesigner {#tw01}\n"
    MARKED = "Split the designer file (possible dupe of Split garmentDesigner)"

    def jev_twin(self):
        """Jev stubbed to answer `dupe <twin>` whenever the twin's line is among the open items."""
        rank = lambda t, items, q: [0.9 if i.startswith("Split garmentDesigner") else 0.1 for i in items]
        patch = mock.patch.object(self.gate.jev, "rank", rank)
        patch.start()
        self.addCleanup(patch.stop)

    def file_followup(self, text, twin=TWIN):
        (self.root / "backlog.md").write_text(twin)
        self.jev_twin()
        self.write_add("add-1.md", f"Backlog: add\nItem: {text}\n")
        return board.cmd_backlog_spec(self.root, self.JOB)

    def claim(self, index=0):
        with mock.patch.object(board, "cooling_down", return_value=False):
            return board.cmd_next(self.root, index=index)["id"]

    def items(self):
        return {i["text"]: i for i in board.backlog_items(self.root)}

    def test_backlog_spec_add_matching_open_item_is_marked(self):
        out = self.file_followup("Split the designer file (from 095-bigboy)")
        item = self.items()[self.MARKED + " (from 095-bigboy)"]
        self.assertEqual((item["needs"], item["done"]), (["tw01"], False))
        self.assertEqual(out["added"], [self.MARKED + " (from 095-bigboy) {needs #tw01}"])

    def test_backlog_spec_add_marked_dupe_of_held_split_still_lands(self):
        out = self.file_followup("Split the designer file (from 095-bigboy)",
                                 twin="# Backlog\n- [ ] Split garmentDesigner.tsx under check:file-size\n")
        marked = "Split the designer file (possible dupe of Split garmentDesigner.tsx under check:file-size) (from 095-bigboy)"
        self.assertEqual(out["added"], [marked])
        self.assertFalse(self.items()[marked]["done"])

    def test_backlog_spec_add_marked_rerun_adds_no_copy(self):
        for text in ("Split the designer file (from 095-bigboy)", "Split the designer file"):
            with self.subTest(text=text):
                self.file_followup(text)
                before = self.backlog(self.home)
                self.assertEqual(board.cmd_backlog_spec(self.root, self.JOB)["added"], [])
                self.assertEqual(self.backlog(self.home), before)

    def test_backlog_spec_add_marked_rerun_after_claim_adds_no_copy(self):
        self.file_followup("Split the designer file (from 095-bigboy)")
        board.cmd_abort(self.root, self.claim(), False, "Aborted by Trevor")  # the twin ends, so the marked item is claimable
        self.claim(index=1)
        self.assertEqual(board.cmd_backlog_spec(self.root, self.JOB)["added"], [])
        self.assertEqual(len(board.backlog_items(self.root)), 2)

    def test_abort_already_fixed_closes_marked_dupes(self):
        for reason in ("looks already fixed: split landed in #12", "obsolete: file is gone"):
            with self.subTest(reason=reason):
                (self.root / "backlog.md").write_text(
                    "# Backlog\n- [ ] Split garmentDesigner {#tw01}\n"
                    "- [ ] Split it again (possible dupe of Split garmentDesigner) {#du01} {needs #tw01}\n"
                    "- [ ] Third split (possible dupe of Split it again (possible dupe of Split garmentDesigner)) {#du02}"
                    " {needs #du01}\n"
                    "- [ ] Follow on work {#fo01} {needs #tw01}\n")
                board.cmd_abort(self.root, self.claim(), False, reason)
                items = {i["id"]: i for i in board.backlog_items(self.root)}
                self.assertEqual([(items[n]["done"], items[n]["why"]) for n in ("du01", "du02")], [(True, reason)] * 2)
                self.assertEqual((items["fo01"]["done"], items["fo01"]["waits"]), (False, []))

    def test_abort_closes_a_dupe_only_through_the_twin_its_mark_names(self):
        (self.root / "backlog.md").write_text(
            "# Backlog\n- [ ] Split garmentDesigner {#tw01}\n- [ ] Other prereq {#pb01}\n"
            "- [ ] Split it again (possible dupe of Split garmentDesigner) {#du01} {needs #tw01 #pb01}\n")
        board.cmd_abort(self.root, self.claim(index=1), False, "looks already fixed: prereq landed")
        dupe = "Split it again (possible dupe of Split garmentDesigner)"
        self.assertEqual((self.items()[dupe]["done"], self.items()[dupe]["why"]), (False, None))
        board.cmd_abort(self.root, self.claim(index=0), False, "looks already fixed: split landed")
        self.assertEqual((self.items()[dupe]["done"], self.items()[dupe]["why"]), (True, "looks already fixed: split landed"))

    def test_abort_already_fixed_closes_dupe_of_a_twin_with_an_apostrophe(self):
        self.file_followup("Split the designer file", twin="# Backlog\n- [ ] Split garmentDesigner's file {#tw01}\n")
        board.cmd_abort(self.root, self.claim(), False, "looks already fixed: split landed")
        item = self.items()["Split the designer file (possible dupe of Split garmentDesigners file)"]
        self.assertEqual((item["done"], item["why"]), (True, "looks already fixed: split landed"))

    def test_cloud_abort_already_fixed_closes_marked_dupe(self):
        self.file_followup("Split the designer file")
        job_id = self.claim()
        board.cmd_set(self.root, job_id, ["stage=cloud"])
        board._cloud_abort(self.root, job_id, "https://github.com/o/r/pull/1", False, "looks already fixed: done")
        item = self.items()[self.MARKED]
        self.assertEqual((item["done"], item["why"]), (True, "looks already fixed: done"))

    def test_abort_other_reason_or_requeue_keeps_dupe_open(self):
        for requeue, reason in ((False, "Aborted by Trevor"), (False, "duplicate of x"), (True, "looks already fixed: x")):
            with self.subTest(requeue=requeue, reason=reason):
                self.file_followup("Split the designer file")
                board.cmd_abort(self.root, self.claim(), requeue, reason)
                self.assertFalse(self.items()[self.MARKED]["done"])
                (self.followups() / "add-1.md").unlink()

    # --- criterion 1: the refusal ---
    def test_worker_backlog_add_refused_without_job(self):
        before = (self.backlog(self.home), self.backlog(self.other))
        for worker in ("SCRUM_SHOP", "CLAUDE_CODE_REMOTE", "SCRUM_API_WORKER"):
            with self.subTest(worker=worker):
                code, err = self.cli("--top", "--", "x", worker=worker)
                self.assertNotEqual(code, 0)
                self.assertIn("--job <id>", err)
                self.assertEqual((self.backlog(self.home), self.backlog(self.other)), before)
                self.assertFalse((self.root / "jobs").exists())

    def test_backlog_add_unchanged_off_worker(self):
        code, err = self.cli("--", "Plain add", worker=None)
        self.assertEqual(code, 0, err)
        lines = self.open_lines(self.home)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "- [ ] Existing item")
        self.assertTrue(lines[1].startswith("- [ ] Plain add {#"), lines[1])
        self.estimates.assert_called_once_with(self.root, ["Plain add"])
        self.assertFalse((self.root / "jobs").exists())

    # --- criterion 2: the followups file ---
    def test_worker_add_writes_followup_file(self):
        before = self.backlog(self.home)
        code, err = self.cli("--job", "042-x", "--project", "otherrepo", "--top", "--", "Leads finder (moved from 042-x)")
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(p.name for p in self.followups().iterdir()), ["add-1.md"])
        lines = (self.followups() / "add-1.md").read_text().splitlines()
        self.assertEqual(lines[0], "Backlog: add")
        for line in ("Item: Leads finder (moved from 042-x)", "Project: otherrepo", "Top: yes"):
            self.assertIn(line, lines)
        self.assertEqual(self.backlog(self.home), before)

    def test_worker_add_numbers_files(self):
        self.assertEqual(self.cli("--job", "042-x", "--", "First")[0], 0)
        self.assertEqual(self.cli("--job", "042-x", "--", "Second")[0], 0)
        self.assertEqual(sorted(p.name for p in self.followups().iterdir()), ["add-1.md", "add-2.md"])
        self.assertIn("Item: First", (self.followups() / "add-1.md").read_text().splitlines())
        self.assertIn("Item: Second", (self.followups() / "add-2.md").read_text().splitlines())
        (self.followups() / "add-1.md").unlink()  # a gap: the next file never overwrites add-2.md
        self.assertEqual(self.cli("--job", "042-x", "--", "Third")[0], 0)
        self.assertIn("Item: Second", (self.followups() / "add-2.md").read_text().splitlines())
        names = sorted(p.name for p in self.followups().iterdir())
        self.assertEqual(len(names), 2)
        third = next(n for n in names if n != "add-2.md")
        self.assertIn("Item: Third", (self.followups() / third).read_text().splitlines())

    def test_worker_add_keeps_flags(self):
        cases = [(("--trevor", "--priority", "5"), ["By: t", "Priority: 5"]),
                 (("--back",), ["By: back"]),
                 (("--critical",), ["Critical: yes"]),
                 (("--setup", "a; b"), ["Setup: a; b"])]
        for n, (flags, want) in enumerate(cases, 1):
            with self.subTest(flags=flags):
                code, err = self.cli("--job", "042-x", *flags, "--", f"Item {n}")
                self.assertEqual(code, 0, err)
                lines = (self.followups() / f"add-{n}.md").read_text().splitlines()
                for line in want:
                    self.assertIn(line, lines)
                self.assertFalse([l for l in lines if l.startswith("Later-of:")])
        for flags in (("--top", "--priority", "3"), ("--back", "--top"), ("--critical", "--trevor"),
                      ("--priority", "9")):
            with self.subTest(bad=flags):
                code, err = self.cli("--job", "042-x", *flags, "--", "Bad combo")
                self.assertNotEqual(code, 0)
                self.assertEqual(len(list(self.followups().iterdir())), 4)

    def test_worker_add_writes_later_of(self):
        before = self.backlog(self.home)
        code, err = self.cli("--job", "230-x", "--later-of", "230-x", "--", "Phase 2")
        self.assertEqual(code, 0, err)
        lines = (self.root / "jobs" / "230-x" / "followups" / "add-1.md").read_text().splitlines()
        self.assertEqual(lines, ["Backlog: add", "Item: Phase 2", "Later-of: 230-x"])
        self.assertEqual(self.backlog(self.home), before)

    def test_worker_add_bad_later_of_writes_nothing(self):
        code, err = self.cli("--job", "230-x", "--later-of", "../x", "--", "Phase 2")
        self.assertNotEqual(code, 0)
        self.assertFalse((self.root / "jobs" / "230-x").exists())

    def test_parse_followup_bad_later_of(self):
        ok = board.parse_followup("Backlog: add\nItem: A\nLater-of: 230-x\n")
        self.assertEqual(ok[2]["later_of"], "230-x")
        self.assertIsNone(board.parse_followup("Backlog: add\nItem: A\n")[2]["later_of"])
        for bad in ("../x", "", "a b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                board.parse_followup(f"Backlog: add\nItem: A\nLater-of: {bad}\n")
        self.write_add("add-1.md", "Backlog: add\nItem: A\nLater-of: ../x\n")
        self.write_add("add-2.md", "Backlog: add\nItem: B\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual((out["skipped"], out["added"]), (["add-1.md"], ["B"]))

    BIG = "# Backlog\n- [x] Big {#03xl} \u2192 230-x\n- [ ] Exit check {#om2i} {needs #03xl}\n- [ ] Free {#ffff}\n"

    def test_backlog_spec_add_later_of_repoints_dependents(self):
        (self.root / "backlog.md").write_text(self.BIG)
        self.write_add("add-1.md", "Backlog: add\nItem: Phase 2\nLater-of: 230-x\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], ["Phase 2"])
        items = {i["text"]: i for i in board.read_backlog(self.root)[1]}
        nid = items["Phase 2"]["id"]
        self.assertTrue(nid)
        self.assertEqual(items["Exit check"]["needs"], ["03xl", nid])
        self.assertEqual(items["Free"]["needs"], [])
        self.assertEqual(items["Big"]["needs"], [])

    def test_backlog_spec_add_later_of_rerun_no_copy(self):
        (self.root / "backlog.md").write_text(self.BIG)
        self.write_add("add-1.md", "Backlog: add\nItem: Phase 2\nLater-of: 230-x\n")
        board.cmd_backlog_spec(self.root, self.JOB)
        once = (self.root / "backlog.md").read_bytes()
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], [])
        self.assertEqual((self.root / "backlog.md").read_bytes(), once)

    def test_project_needs_job(self):
        for worker in ("SCRUM_SHOP", None):
            with self.subTest(worker=worker):
                before = self.backlog(self.home)
                code, err = self.cli("--project", "otherrepo", "--", "x", worker=worker)
                self.assertNotEqual(code, 0)
                self.assertIn("--project", err)
                self.assertEqual(self.backlog(self.home), before)
                self.assertFalse((self.root / "jobs").exists())

    # --- criteria 3 and 4: filing at home ---
    def test_backlog_spec_files_add_in_target_project(self):
        home_before = self.backlog(self.home)
        self.write_add("add-1.md", "Backlog: add\nItem: Leads finder (moved from 042-x)\nProject: otherrepo\nTop: yes\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["moved"], [{"project": "otherrepo", "text": "Leads finder (moved from 042-x)"}])
        self.assertEqual((out["added"], out["updated"], out["skipped"]), ([], [], []))
        first = self.open_lines(self.other)[0]
        self.assertTrue(first.startswith("- [ ] Leads finder (moved from 042-x) {#"), first)
        self.assertIn("{p:5}", first)
        self.assertIn("{by:t}", first)
        self.assertEqual(self.open_lines(self.other)[1], "- [ ] Existing item")
        self.assertEqual(self.backlog(self.home), home_before)

    def test_backlog_spec_add_keeps_priority_and_by(self):
        self.write_add("add-1.md", "Backlog: add\nItem: Trevor wants it\nProject: otherrepo\nBy: t\nPriority: 4\n")
        self.write_add("add-2.md", "Backlog: add\nItem: Back of the line\nProject: otherrepo\nBy: back\n")
        self.write_add("add-3.md", "Backlog: add\nItem: Critical one\nProject: otherrepo\nCritical: yes\n")
        self.write_add("add-4.md", "Backlog: add\nItem: Needs setup\nProject: otherrepo\nSetup: a; b\n")
        board.cmd_backlog_spec(self.root, self.JOB)
        lines = self.open_lines(self.other)
        trevor = next(l for l in lines if l.startswith("- [ ] Trevor wants it"))
        self.assertIn("{by:t}", trevor)
        self.assertIn("{p:4}", trevor)
        back = next(l for l in lines if l.startswith("- [ ] Back of the line"))
        self.assertIn("{by:back}", back)
        self.assertIn("{p:1}", back)
        self.assertIn("{p:5}", next(l for l in lines if l.startswith("- [ ] Critical one")))
        self.assertIn("{setup: a; b}", next(l for l in lines if l.startswith("- [ ] Needs setup")))

    def test_backlog_spec_add_own_project(self):
        self.write_add("add-1.md", "Backlog: add\nItem: No project line\n")
        self.write_add("add-2.md", "Backlog: add\nItem: Named home\nProject: homerepo\n")
        other_before = self.backlog(self.other)
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], ["No project line", "Named home"])
        self.assertNotIn("moved", out)
        texts = [i["text"] for i in board.read_backlog(self.root)[1] if not i["done"]]
        self.assertEqual(texts, ["Existing item", "No project line", "Named home"])
        self.assertEqual(self.backlog(self.other), other_before)

    def test_backlog_spec_add_rerun_no_dupe(self):
        self.write_add("add-1.md", "Backlog: add\nItem: Moved once\nProject: otherrepo\nTop: yes\n")
        self.write_add("add-2.md", "Backlog: add\nItem: Home once\n")
        board.cmd_backlog_spec(self.root, self.JOB)
        other, home = self.backlog(self.other), self.backlog(self.home)
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual((self.backlog(self.other), self.backlog(self.home)), (other, home))
        self.assertEqual(out["added"], [])
        self.assertNotIn("moved", out)

    def test_backlog_spec_add_slow_e2e_item_deduped(self):
        """The slow-E2E item keeps cmd_e2e_budget's one-open-item rule when filed from a worker's add file."""
        self.write_add("add-1.md", "Backlog: add\nItem: Speed up the slowest job E2E spec files: a.spec.ts 9s (job 042-x)\n")
        self.write_add("add-2.md", "Backlog: add\nItem: Speed up the slowest job E2E spec files: b.spec.ts 8s (job 042-x)\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], ["Speed up the slowest job E2E spec files: a.spec.ts 9s (job 042-x)"])

    def test_backlog_spec_add_slow_e2e_item_skipped_while_job_in_flight(self):
        """Job 1626: an E2E_SLOW_ITEM add is not filed while a live job's feature.md starts with it."""
        (self.root / "board.json").write_text(json.dumps({"jobs": [{"id": "2170-x", "stage": "build"}]}))
        (self.root / "jobs" / "2170-x").mkdir(parents=True)
        (self.root / "jobs" / "2170-x" / "feature.md").write_text("Speed up the slowest job E2E spec files: a 9s\n")
        self.write_add("add-1.md", "Backlog: add\nItem: Speed up the slowest job E2E spec files: b.spec.ts 8s (job 042-x)\n")
        self.write_add("add-2.md", "Backlog: add\nItem: Other item\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], ["Other item"])

    def test_backlog_spec_add_unknown_project(self):
        self.write_add("add-1.md", "Backlog: add\nItem: Lost item\nProject: nowhere\n")
        other_before = self.backlog(self.other)
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["added"], ["Lost item (for nowhere: not a registered project)"])
        texts = [i["text"] for i in board.read_backlog(self.root)[1] if not i["done"]]
        self.assertEqual(texts, ["Existing item", "Lost item (for nowhere: not a registered project)"])
        self.assertEqual(self.backlog(self.other), other_before)

    def test_backlog_spec_only_adds(self):
        self.write_add("add-1.md", "Backlog: add\nItem: Only an add\n")
        out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out, {"added": ["Only an add"], "updated": [], "skipped": []})

    # --- criterion 5: nothing filed on a worker ---
    # --- project.md `- Features to:` ---
    def features(self, line="- Features to: otherrepo {needs #d14d}\n", kinds=("feature",)):
        (self.root / "project.md").write_text("- Stack: x\n" + line)
        self.write_followup("a.md", "Backlog: new\nItem: Leads finder\n\n# Spec\nBuild it.\n")
        ranked = mock.patch.object(board, "jev_rank_kind", side_effect=list(kinds))
        ranked.start()
        self.addCleanup(ranked.stop)
        return board.cmd_backlog_spec(self.root, self.JOB)

    def write_followup(self, name, text):
        self.followups().mkdir(parents=True, exist_ok=True)
        (self.followups() / name).write_text(text)

    def test_features_to_files_feature_with_needs_and_spec(self):
        out = self.features()
        self.assertEqual(out["added"], ["Leads finder (from 042-x)"])
        self.assertEqual(out["moved"], [{"project": "otherrepo", "text": "Leads finder (from 042-x)"}])
        line = self.open_lines(self.other)[-1]
        self.assertTrue(line.startswith("- [ ] Leads finder (from 042-x)"), line)
        self.assertIn("{needs #d14d}", line)
        spec = board.spec_path(self.other / "scrum", "Leads finder (from 042-x)")
        self.assertEqual(spec.read_text(), "# Spec\nBuild it.\n")
        self.assertEqual(len(self.open_lines(self.home)), 2)  # the item stays on this board

    def test_features_to_skips_other_kinds_and_no_line(self):
        self.assertNotIn("moved", self.features(kinds=("bug",)))
        self.assertEqual(self.open_lines(self.other), ["- [ ] Existing item"])
        self.assertNotIn("moved", self.features(line=""))

    def test_features_to_rerun_files_no_copy(self):
        self.features()
        board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(len(self.open_lines(self.other)), 2)

    def test_features_to_rerun_retries_failed_rank(self):
        self.features(kinds=(None,))
        self.assertEqual(self.open_lines(self.other), ["- [ ] Existing item"])
        with mock.patch.object(board, "jev_rank_kind", return_value="feature"):
            out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out["moved"], [{"project": "otherrepo", "text": "Leads finder (from 042-x)"}])
        self.assertEqual(len(self.open_lines(self.other)), 2)
        with mock.patch.object(board, "jev_rank_kind", return_value="feature"):
            board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(len(self.open_lines(self.other)), 2)

    def test_backlog_spec_ignores_adds_on_worker(self):
        self.write_add("add-1.md", "Backlog: add\nItem: Moved later\nProject: otherrepo\n")
        self.write_add("add-2.md", "Backlog: add\nItem: Home later\n")
        self.write_add("1.md", "Backlog: new\nItem: Spec item\n\n# Spec\nBody\n")
        other_before = self.backlog(self.other)
        with mock.patch.dict(os.environ, {"SCRUM_SHOP": "1"}):
            out = board.cmd_backlog_spec(self.root, self.JOB)
        self.assertEqual(out, {"added": ["Spec item (from 042-x)"], "updated": [], "skipped": []})
        self.assertEqual(self.backlog(self.other), other_before)
        self.assertEqual([i["text"] for i in board.read_backlog(self.root)[1] if not i["done"]],
                         ["Existing item", "Spec item (from 042-x)"])
        self.assertEqual(sorted(p.name for p in self.followups().iterdir()), ["1.md", "add-1.md", "add-2.md"])

    def test_on_worker_env(self):
        for env, want in (({}, False), ({"SCRUM_SHOP": "1"}, True), ({"SCRUM_SHOP": ""}, False),
                          ({"CLAUDE_CODE_REMOTE": "true"}, True), ({"CLAUDE_CODE_REMOTE": "false"}, False),
                          ({"SCRUM_API_WORKER": "1"}, True), ({"SCRUM_API_WORKER": "0"}, False),
                          ({"SCRUM_API_WORKER": ""}, False)):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assertIs(board.on_worker(), want)


class AddDateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "scrum"
        self.root.mkdir()
        (self.root / "backlog.md").write_text("# Backlog\n- [ ] Dark mode\n")
        patch = mock.patch.dict(os.environ, {"SCRUM_REGISTRY": str(Path(self.tmp.name) / "projects.json")})
        patch.start()
        self.addCleanup(patch.stop)

    def text(self):
        return (self.root / "backlog.md").read_text()

    def test_add_stamps_today_and_round_trips(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        board.backlog_op(self.root, "add", text="Fresh idea", by="t")
        self.assertIn("Fresh idea {#", self.text())
        self.assertRegex(self.text(), r"Fresh idea \{#[a-z0-9]{4}\} \{p:\d\} \{by:t\} \{on:" + today + r"\}")
        item = next(i for i in board.read_backlog(self.root)[1] if i["text"] == "Fresh idea")
        self.assertEqual(item["added"], today)
        self.assertEqual(board.format_item(item), board.read_backlog(self.root)[0][item["line"]])
        board.backlog_op(self.root, "edit", index=item["index"], points=3)  # an edit keeps the date
        self.assertIn(f"{{on:{today}}}", self.text())

    def test_old_line_has_no_added(self):
        _, items = board.read_backlog(self.root)
        self.assertTrue(all(i["added"] is None for i in items))
        g = board.loose_item("- [ ] Text {on:2026-01-02} {by:t}")
        self.assertEqual((g[2], g[8], g[9]), ("Text", "t", "2026-01-02"))

    def test_requeue_keeps_date(self):
        item = {"done": False, "points": None, "text": "T", "job": None, "why": None, "added": "2026-01-02"}
        self.assertEqual(board.format_item(item), "- [ ] T {on:2026-01-02}")
        self.assertIn("added", board.REQUEUE_MARKS)


class TtdHistoryTest(unittest.TestCase):
    def test_one_line_a_day(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SCRUM_TTD": str(Path(d) / "ttd.json")}):
            self.assertTrue(board.ttd_history_add({"day": "2026-12-17", "hours": 1}))
            self.assertFalse(board.ttd_history_add({"day": "2026-12-17", "hours": 2}))
            self.assertTrue(board.ttd_history_add({"day": "2026-12-18", "hours": 3}))
            rows = [json.loads(x) for x in (Path(d) / "ttd-history.jsonl").read_text().splitlines()]
            self.assertEqual([r["hours"] for r in rows], [1, 3])


if __name__ == "__main__":
    unittest.main()
