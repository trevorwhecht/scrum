"""notes.py: what a Claude app chat may search, read and save through the connector, on a made-up home in a temp
folder with a temp SCRUM_REGISTRY (never the real memory folder or notes)."""
import builtins, contextlib, io, json, os, pickle, re, subprocess, sys, tempfile, threading, time, unittest, zlib  # noqa: E401
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills" / "trevskills-scrum"))
import mcp_bridge  # noqa: E402
import notes  # noqa: E402
import notes_index  # noqa: E402
import notes_timing  # noqa: E402

MEM = "~/.claude/projects/{}/memory"


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)


def enc(path):
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


@contextlib.contextmanager
def spied(walked, opened):
    """Record each folder os.walk enters in `walked` and each file opened in `opened`, both still done for real."""
    real_walk, real_open = os.walk, builtins.open

    def spy_walk(top, *a, **k):
        for step in real_walk(top, *a, **k):
            walked.append(step[0])
            yield step

    def spy_open(f, *a, **k):
        opened.append(str(f))
        return real_open(f, *a, **k)
    with mock.patch("os.walk", spy_walk), mock.patch("builtins.open", spy_open):
        yield


class NotesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = h = self.root / "home"
        self.mem_name = enc(h / "Developer" / "home")
        self.mem = h / ".claude" / "projects" / self.mem_name / "memory"
        self.mem_shown = MEM.format(self.mem_name)
        hr, repos = h / "Developer" / "home", h / "Developer" / "repos"
        self.acme = acme = repos / "acme"
        put(self.mem / "MEMORY.md", "- [Rounding pref](rounding-pref.md) — how Trevor likes quotes rounded\n")
        (self.mem / "MEMORY.md").chmod(0o640)
        put(self.mem / "rounding-pref.md", "---\nname: rounding-pref\ndescription: how Trevor likes quotes rounded\n"
                                          "metadata:\n  type: feedback\n---\n\nRound zebra quotes up.\n")
        put(hr / "CLAUDE.md", "# Home\nzebra home rules\n")
        put(hr / "claude" / "rules" / "style.md", "zebra style\n")
        put(hr / "claude" / "scrum-map.md", "# map\nzebra map\n")
        put(hr / "repos" / "CLAUDE.md", "zebra repos\n")
        put(hr / "other" / "loose.md", "zebra not a root\n")
        link(h / ".claude" / "scrum-map.md", hr / "claude" / "scrum-map.md")
        put(acme / "skills" / "alpha" / "SKILL.md", "---\nname: alpha\n---\nzebra skill\n")
        put(acme / "skills" / "alpha" / "lanes" / "one.md", "zebra lane\n")
        link(h / ".claude" / "skills" / "alpha", acme / "skills" / "alpha")
        put(repos / ".claude" / "rules" / "naming.md", "zebra naming\n")
        for name in ("CLAUDE.md", "AGENTS.md", "README.md"):
            put(acme / name, f"# {name}\nzebra {name}\n")
        put(acme / ".claude" / "rules" / "api.md", "zebra api\n")
        put(acme / "docs" / "logic" / "pricing.md", "zebra pricing one\nplain\nzebra pricing two\nzebra three\n"
                                                    "zebra four\nzebra five\n")
        put(acme / "agents" / "helper.md", "zebra agent\n")
        put(acme / "src" / "inside.md", "zebra source folder\n")
        put(acme / "scrum" / "backlog.md", "zebra backlog\n")
        self.job = put(acme / "scrum" / "jobs" / "001-a" / "spec.md", "zebra job spec\n")
        link(acme / "docs" / "job-link.md", self.job)
        self.outside = put(self.root / "outside" / "private.md", "zebra outside every root\n")
        link(acme / "docs" / "outside-link.md", self.outside)
        put(acme / ".env", "zebra=1\n")
        put(acme / "docs" / "config.txt", "zebra text file\n")
        put(acme / ".claude" / "worktrees" / "wt" / "CLAUDE.md", "zebra worktree copy\n")
        link(acme / "docs" / "env-link.md", acme / ".env")
        put(acme / "docs" / ".env", "zebra=2\n")
        link(acme / "docs" / "docs-env-link.md", acme / "docs" / ".env")  # a .md name on a secrets file in a root
        link(acme / "docs" / "dead.md", acme / "docs" / "nowhere.md")
        put(acme / "docs" / ".draft.md", "zebra hidden draft\n")
        put(acme / "docs" / ".hidden" / "h.md", "zebra hidden folder\n")
        inner = hr / "repos" / "inner"  # a project inside a root: its jobs stay out all the same
        put(inner / "scrum" / "jobs" / "002-b" / "spec.md", "zebra inner job\n")
        registry = put(self.root / "projects.json", json.dumps([str(acme), str(repos / "gone"), str(inner)]))
        env = mock.patch.dict(os.environ, {"HOME": str(h), "SCRUM_REGISTRY": str(registry), "SCRUM_CHEAT_SHEET": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_notes_search_finds_memory_repo_docs_and_skills(self):
        found = {r["path"]: r["lines"] for r in notes.search("zebra")}
        self.assertEqual(set(found), {
            f"{self.mem_shown}/rounding-pref.md", "~/Developer/home/CLAUDE.md", "~/Developer/home/claude/rules/style.md",
            "~/Developer/home/claude/scrum-map.md", "~/Developer/home/repos/CLAUDE.md",
            "~/.claude/skills/alpha/SKILL.md", "~/.claude/skills/alpha/lanes/one.md",
            "~/Developer/repos/.claude/rules/naming.md", "~/Developer/repos/acme/CLAUDE.md",
            "~/Developer/repos/acme/AGENTS.md", "~/Developer/repos/acme/README.md",
            "~/Developer/repos/acme/.claude/rules/api.md", "~/Developer/repos/acme/docs/logic/pricing.md",
            "~/Developer/repos/acme/agents/helper.md",
            # the ~/Developer tier: any other text file, hidden ones too, and a link to a file inside ~/Developer
            "~/Developer/home/other/loose.md", "~/Developer/repos/acme/src/inside.md",
            "~/Developer/repos/acme/docs/config.txt", "~/Developer/repos/acme/docs/.draft.md",
            "~/Developer/repos/acme/docs/.hidden/h.md", "~/Developer/repos/acme/docs/job-link.md"})
        self.assertEqual(found["~/Developer/repos/acme/docs/logic/pricing.md"],
                         ["zebra pricing one", "zebra pricing two", "zebra three"])
        self.assertEqual(found["~/Developer/repos/.claude/rules/naming.md"], ["zebra naming"])
        self.assertEqual([r["path"] for r in notes.search("zebra pricing")],
                         ["~/Developer/repos/acme/docs/logic/pricing.md"])  # every word of a 2-word query
        for i in range(25):
            put(self.acme / "docs" / "many" / f"n{i:02}.md", "quokka\n")
        self.assertEqual(len(notes.search("quokka")), 20)
        with self.assertRaises(mcp_bridge.ToolError):
            notes.search("the a")

    def test_notes_read_refuses_anything_outside_the_list(self):
        self.assertEqual(notes.read("~/Developer/repos/acme/agents/helper.md"), "zebra agent\n")
        self.assertEqual(notes.read(f"{self.mem_shown}/rounding-pref.md").splitlines()[-1], "Round zebra quotes up.")
        for path, text in (("~/Developer/home/other/loose.md", "zebra not a root\n"),  # the ~/Developer tier reads these
                           ("~/Developer/repos/acme/src/inside.md", "zebra source folder\n"),
                           ("~/Developer/repos/acme/docs/config.txt", "zebra text file\n"),
                           ("~/Developer/repos/acme/scrum/jobs/001-a/spec.md", "zebra job spec\n"),
                           ("~/Developer/repos/acme/scrum/backlog.md", "zebra backlog\n"),
                           ("~/Developer/repos/acme/docs/job-link.md", "zebra job spec\n"),
                           ("~/Developer/repos/acme/docs/.draft.md", "zebra hidden draft\n"),
                           ("~/Developer/repos/acme/docs/.hidden/h.md", "zebra hidden folder\n"),
                           ("~/Developer/home/repos/inner/scrum/jobs/002-b/spec.md", "zebra inner job\n")):
            self.assertEqual(notes.read(path), text)
            self.assertNotIn(path, notes.note_files())  # still not on the note list
        put(self.home / ".ssh" / "config", "Host zebra\n")
        put(self.home / ".claude" / "trevskills-scrum" / "projects.json", "[]\n")  # the registry's own place
        opened = []
        real_open, real_os_open = builtins.open, os.open

        def spy(f, *a, **k):
            opened.append(str(f))
            return real_open(f, *a, **k)

        def spy_os(f, *a, **k):
            opened.append(str(f))
            return real_os_open(f, *a, **k)
        refused = ("~/Developer/repos/acme/docs/../CLAUDE.md", "~/Developer/repos/acme/scrum/../CLAUDE.md",
                   "~/Developer/repos/acme/.env", "~/.claude/trevskills-scrum/mcp-secret",
                   "~/Developer/repos/acme/docs/outside-link.md", str(self.outside),
                   "~/Developer/repos/acme/.claude/worktrees/wt/CLAUDE.md", "~/Developer/repos/acme/docs/env-link.md",
                   "~/Developer/repos/acme/docs/docs-env-link.md", "~/Developer/repos/acme/docs/dead.md",
                   str(self.home / "Developer" / "repos" / "acme" / "docs" / ".." / "CLAUDE.md"), "", "~/nope.md",
                   "~/.ssh/config", "~/.claude/trevskills-scrum/projects.json", os.environ["SCRUM_REGISTRY"])
        with mock.patch("builtins.open", spy), mock.patch("io.open", spy), mock.patch("os.open", spy_os):
            for path in refused:
                with self.assertRaises(mcp_bridge.ToolError, msg=path):
                    notes.read(path)
            listed = set(notes.note_files())
        self.assertEqual([f for f in opened if f != os.environ["SCRUM_REGISTRY"]], [])  # only the registry is read
        for path in refused:
            self.assertNotIn(path, listed)
        every = json.dumps(notes.search("zebra"))
        for word in ("outside every root", "backlog", "worktree copy", "zebra=1", "zebra=2", "inner job"):
            self.assertNotIn(word, every)  # scrum/ folders are not searched (a link into one is a plain file)

    def test_notes_read_returns_long_file_in_parts(self):
        body = "".join(f"line {i:06} of a long note\n" for i in range(9000))  # over 240,000 characters
        self.assertGreater(len(body), 2 * mcp_bridge.MAP_MAX)
        put(self.acme / "docs" / "long.md", body)
        first = notes.read("~/Developer/repos/acme/docs/long.md")
        head, _, _ = first.partition("\n")
        total = int(re.search(r"part 1 of (\d+)", head).group(1))
        self.assertEqual(total, 3)
        parts = []
        for n in range(1, total + 1):
            reply = notes.read("~/Developer/repos/acme/docs/long.md", n)
            self.assertLessEqual(len(reply), mcp_bridge.MAP_MAX)
            self.assertIn(f"part {n} of 3", reply.partition("\n")[0])
            parts.append(reply.partition("\n")[2])
        self.assertEqual("".join(parts), body)
        for bad in (0, 4, "x"):
            with self.assertRaises(mcp_bridge.ToolError):
                notes.read("~/Developer/repos/acme/docs/long.md", bad)
        self.assertEqual(notes.read("~/Developer/repos/acme/README.md", 1), "# README.md\nzebra README.md\n")

    # ---- memory_save ----

    INDEX = "- [Rounding pref](rounding-pref.md) — how Trevor likes quotes rounded\n"

    def files(self):
        """{name: text} of the memory folder, to show a refused save wrote nothing."""
        return {p.name: p.read_bytes() for p in sorted(self.mem.iterdir())}

    def test_memory_save_new_note_and_index_line(self):
        reply = notes.save("quote-deposit", "Deposits are 50% before printing.", title="Quote\ndeposit",
                           description="deposit owed\r\nbefore a print run", type="project")
        self.assertIn("quote-deposit.md", reply)
        self.assertEqual((self.mem / "quote-deposit.md").stat().st_mode & 0o777, 0o644)
        self.assertEqual((self.mem / "MEMORY.md").stat().st_mode & 0o777, 0o640)  # kept as it was
        self.assertNotIn("will not load", reply)
        self.assertEqual((self.mem / "quote-deposit.md").read_text(),
                         '---\nname: quote-deposit\ndescription: "deposit owed before a print run"\nmetadata:\n'
                         "  type: project\n---\n\nDeposits are 50% before printing.\n")
        self.assertEqual((self.mem / "MEMORY.md").read_text(),
                         self.INDEX + "- [Quote deposit](quote-deposit.md) — deposit owed before a print run\n")
        self.assertEqual([r["path"] for r in notes.search("deposits printing")], [f"{self.mem_shown}/quote-deposit.md"])
        self.assertEqual(notes.read(f"{self.mem_shown}/quote-deposit.md"), (self.mem / "quote-deposit.md").read_text())
        (self.mem / "MEMORY.md").write_text("- filler\n" * 199)
        self.assertNotIn("will not load", notes.save("ink-brand", "Use the plastisol brand on the shelf.", title="Ink brand",
                                                     description="which ink to order", type="reference"))
        reply = notes.save("screen-mesh", "160 mesh for halftones.", title="Screen mesh", description="mesh counts",
                           type="reference")
        self.assertEqual(len((self.mem / "MEMORY.md").read_text().splitlines()), 201)
        self.assertIn("will not load until the index is trimmed", reply)

    def test_memory_save_refuses_bad_input(self):
        good = {"name": "new-fact", "fact": "A fact.", "title": "New fact", "description": "a new fact", "type": "user"}
        before = self.files()
        for bad in ({"name": "Bad Name"}, {"name": "a" * 81}, {"name": "memory"}, {"name": "../x"}, {"name": ""},
                    {"name": "x.md"}, {"type": "other"}, {"type": ""}, {"fact": ""}, {"fact": "   "},
                    {"fact": "x" * 4001}, {"title": ""}, {"description": ""}, {"replace": 7}):
            with self.assertRaises(mcp_bridge.ToolError, msg=bad):
                notes.save(**{**good, **bad})
            self.assertEqual(self.files(), before, bad)
        notes.save(**{**good, "name": "a" * 80, "fact": "y" * 4000})  # the limits themselves pass
        self.assertTrue((self.mem / ("a" * 80 + ".md")).is_file())
        self.mem.rename(self.mem.with_name("moved"))
        with self.assertRaises(mcp_bridge.ToolError):
            notes.save(**good)
        self.assertFalse(self.mem.exists())

    def test_memory_save_appends_replaces_and_is_safe_to_retry(self):
        note, index = self.mem / "rounding-pref.md", self.mem / "MEMORY.md"
        head = "---\nname: rounding-pref\ndescription: how Trevor likes quotes rounded\nmetadata:\n  type: feedback\n---\n\n"
        with mock.patch.object(notes, "today", return_value="2026-03-04"):
            reply = notes.save("rounding-pref", "Never round a deposit.")
            self.assertNotIn("already saved", reply)
            self.assertEqual(note.read_text(), head + "Round zebra quotes up.\n\n2026-03-04: Never round a deposit.\n")
            self.assertEqual(index.read_text(), self.INDEX)
            before = self.files()
            self.assertIn("already saved", notes.save("rounding-pref", "Never round a deposit."))
            self.assertEqual(self.files(), before)
            notes.save("rounding-pref", "Round zebra quotes to the dollar.", replace="Round zebra quotes up.")
            self.assertEqual(note.read_text(),
                             head + "Round zebra quotes to the dollar.\n\n2026-03-04: Never round a deposit.\n")
            before = self.files()
            self.assertIn("already saved", notes.save("rounding-pref", "Round zebra quotes to the dollar.",
                                                      replace="Round zebra quotes up."))
            self.assertEqual(self.files(), before)
            notes.save("rounding-pref", "Never round a deposit. Not even a cent.", replace="Never round a deposit.")
            text = note.read_text()
            self.assertEqual(text, head + "Round zebra quotes to the dollar.\n\n2026-03-04: Never round a deposit. Not "
                                          "even a cent.\n")
            self.assertIn("already saved", notes.save("rounding-pref", "Never round a deposit. Not even a cent.",
                                                      replace="Never round a deposit."))
            self.assertEqual(note.read_text(), text)
            before = self.files()
            for missing in ("not in the note", "quotes"):  # zero matches, then two
                with self.assertRaises(mcp_bridge.ToolError, msg=missing):
                    notes.save("rounding-pref", "Something new.", replace=missing)
            self.assertEqual(self.files(), before)
            self.assertEqual(index.read_text(), self.INDEX)

    def test_memory_save_already_saved_matches_whole_entries(self):
        note = self.mem / "rounding-pref.md"
        with mock.patch.object(notes, "today", return_value="2026-03-04"):
            notes.save("rounding-pref", "Round zebra quotes up to the quarter.")
            self.assertNotIn("already saved", notes.save("rounding-pref", "Round zebra quotes up"))
            self.assertIn("2026-03-04: Round zebra quotes up\n", note.read_text())
            self.assertIn("already saved", notes.save("rounding-pref", "Round zebra quotes up"))
            self.assertIn("already saved", notes.save("rounding-pref", "Round zebra quotes up to the quarter."))

    def test_memory_save_points_at_the_existing_note(self):
        before = self.files()
        out = notes.save("quote-rounding", "Round to the dollar.", title="Rounding quotes",
                         description="how Trevor likes his quotes rounded", type="feedback")
        self.assertEqual(out["saved"], False)
        self.assertEqual(out["matches"], [{"name": "rounding-pref", "path": f"{self.mem_shown}/rounding-pref.md",
                                           "title": "Rounding pref", "description": "how Trevor likes quotes rounded"}])
        self.assertIn("add to one of them", out["reason"])
        self.assertIn("force: true only when Trevor says it is a different topic", out["reason"])
        self.assertEqual(self.files(), before)
        out = notes.save("pref-rounding", "Round to the dollar.", title="Rounding pref", description="for invoices",
                         type="feedback")
        self.assertEqual([m["name"] for m in out["matches"]], ["rounding-pref"])  # the title alone matches
        self.assertEqual(self.files(), before)
        notes.save("quote-rounding", "Round to the dollar.", title="Rounding quotes",
                   description="how Trevor likes his quotes rounded", type="feedback", force=True)
        self.assertIn("](quote-rounding.md)", (self.mem / "MEMORY.md").read_text())
        self.assertTrue((self.mem / "quote-rounding.md").is_file())

    HANDOFF = ('---\nname: voice-chat-handoff\ndescription: "where the last voice chat left off: open work, timers, drafts '
               'waiting on his yes and what was already sent"\nmetadata:\n  type: project\n---\n\n## Open\n\n## Timers\n\n'
               '## Drafts waiting on his yes\n\n## Already sent, never send again\n')
    HANDOFF_INDEX = ("- [Voice chat handoff](voice-chat-handoff.md) — where the last voice chat left off: open work, timers, "
                     "drafts waiting on his yes and what was already sent\n")

    def handoff(self, **params):
        """(is an error, text) of the connector's act action handoff: the whole note for a read, else its say without
        the time (job 3158)."""
        r = mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "act", "arguments": {"action": "handoff", "params": params}}})["result"]
        if r["isError"]:
            return True, r["content"][0]["text"]
        out = json.loads(r["content"][0]["text"])
        return False, out["note"] if "note" in out else re.sub(r" At [^.]* P[SD]T\.$", "", out["say"])

    def test_handoff_action_adds_changes_removes_and_reads(self):
        note, saved = self.mem / "voice-chat-handoff.md", (False, "Saved to the left off note.")
        head, tail = self.HANDOFF.split("## Open\n")
        self.assertEqual(self.handoff(), (False, self.HANDOFF))
        self.assertEqual(self.handoff(section="open", op="add", line="Zebra banner: needs a size"), saved)
        self.assertEqual(self.handoff(section="open", op="add", line="- Lion caps:\n  waiting\ton art "), saved)
        self.assertEqual(self.handoff(section="sent", op="add", line="Tiger email, 4:00 PM 1-2"), saved)
        whole = (head + "## Open\n- Lion caps: waiting on art\n- Zebra banner: needs a size\n" + tail
                 + "- Tiger email, 4:00 PM 1-2\n")
        self.assertEqual(note.read_text(), whole)
        self.assertEqual(self.handoff(), (False, whole))
        stamp = note.stat().st_ino  # a save replaces the file, so the same inode means nothing was written
        self.assertEqual(self.handoff(section="open", op="add", line="Zebra banner: needs a size"), saved)
        self.assertEqual((note.read_text(), note.stat().st_ino), (whole, stamp))
        change = {"section": "open", "op": "change", "line": "Zebra banner: needs a size", "new": "Zebra banner: 24 inches"}
        for _ in range(2):  # the retry finds the change made
            self.assertEqual(self.handoff(**change), saved)
            self.assertEqual(note.read_text(), whole.replace("needs a size", "24 inches"))
        self.assertEqual(self.handoff(section="open", op="change", line="Lion caps: waiting on art",
                                      new="Zebra banner: 24 inches"), saved)  # never the same line twice
        self.assertEqual(note.read_text(), whole.replace("- Lion caps: waiting on art\n", "").replace("needs a size", "24 inches"))
        self.assertEqual(self.handoff(section="open", op="remove", line="Zebra banner: 24 inches"), saved)
        self.assertEqual(note.read_text(), self.HANDOFF + "- Tiger email, 4:00 PM 1-2\n")
        self.assertEqual(self.handoff(section="timers", op="add", line="x" * 200), saved)
        before = self.files()
        for params, said in (
                ({"section": "closed", "op": "add", "line": "a line"}, "section is one of open, timers, drafts, sent"),
                ({"section": "open", "op": "clear", "line": "a line"}, "op is one of add, change, remove"),
                ({"op": "add", "line": "a line"}, "section is one of"),
                ({"section": "open", "line": "a line"}, "op is one of"),
                ({"section": "open", "op": "add"}, "line is 1 to 200 characters"),
                ({"section": "open", "op": "add", "line": " \n "}, "line is 1 to 200 characters"),
                ({"section": "open", "op": "add", "line": "- "}, "line is 1 to 200 characters"),
                ({"section": "open", "op": "add", "line": "x" * 201}, "line is 1 to 200 characters"),
                ({"section": "timers", "op": "change", "line": "x" * 200}, "new is 1 to 200 characters"),
                ({"section": "timers", "op": "change", "line": "x" * 200, "new": "y" * 201}, "new is 1 to 200 characters"),
                ({"section": "timers", "op": "change", "line": "x" * 200, "new": "door password: tiger22"}, "password or key"),
                ({"section": "open", "op": "add", "line": "door password: tiger22"}, "password or key"),
                ({"section": "open", "op": "change", "line": "No such line", "new": "b"}, "not in the open section"),
                ({"section": "open", "op": "remove", "line": "Tiger email, 4:00 PM 1-2"}, "not in the open section"),
                ({"line": "a line"}, "section is one of")):
            err, text = self.handoff(**params)
            self.assertEqual((err, said in text), (True, True), (params, text))
            self.assertNotIn("tiger22", text)
            self.assertEqual(self.files(), before, params)
        note.write_text("---\nname: voice-chat-handoff\n---\nTyped by hand\n\n# Old\n- not an item\n\n## Timers\n- one\n")
        self.assertEqual(self.handoff(section="drafts", op="add", line="Panda draft"), saved)  # its heading was gone
        self.assertEqual(note.read_text(), "---\nname: voice-chat-handoff\n---\nTyped by hand\n\n# Old\n- not an item\n\n"
                                           "## Timers\n- one\n\n## Drafts waiting on his yes\n- Panda draft\n")
        note.write_bytes(b"## Open\n- caf\xe9\n")
        before = self.files()
        for params in ({}, {"section": "open", "op": "add", "line": "a line"}):
            err, text = self.handoff(**params)
            self.assertEqual((err, "could not read" in text), (True, True), text)
            self.assertEqual(self.files(), before)

    def test_handoff_two_adds_at_once_both_land(self):
        note = self.mem / "voice-chat-handoff.md"
        self.handoff()
        self.race({"section": "open", "op": "add", "line": "First"}, {"section": "open", "op": "add", "line": "Second"},
                  note.name, call=notes.handoff)
        self.assertIn("## Open\n- Second\n- First\n\n## Timers\n", note.read_text())

    def test_handoff_never_refused_as_same_topic(self):
        put(self.mem / "last-voice.md", '---\nname: last-voice\ndescription: "where the last voice chat left off: open work, '
                                        'timers, drafts waiting on his yes and what was already sent"\n---\n\nOld.\n')
        note = self.mem / "voice-chat-handoff.md"
        about = "where the last voice chat left off: open work and timers"
        fact = "A typed fact.\n\nMore of it - with a dash."
        self.assertEqual(notes.save("voice-chat-handoff", fact, title="Voice chat handoff", description=about, type="project"),
                         f"Saved {self.mem_shown}/voice-chat-handoff.md and added its line to MEMORY.md.")
        out = notes.save("voice-chat-notes", "Other.", title="Voice notes", description=about, type="project")
        self.assertEqual(out["saved"], False)
        self.assertEqual([m["name"] for m in out["matches"]], ["last-voice", "voice-chat-handoff"])
        note.unlink()
        self.assertEqual(self.handoff(section="open", op="add", line="Zebra banner"), (False, "Saved to the left off note."))
        with mock.patch.object(notes, "today", return_value="2026-03-04"):
            notes.save("voice-chat-handoff", "He liked the panda proof.")
            notes.save("voice-chat-handoff", "- a dashed fact")
        self.assertIn("2026-03-04: He liked the panda proof.\n\n2026-03-04: - a dashed fact\n", note.read_text())
        self.assertEqual(notes.handoff_open_part(400), "Left off:\nOpen: Zebra banner\nWhole note: act action handoff.")
        notes.save("voice-chat-handoff", "Two went out:\n- Tiger email")  # a real `- ` line under the last heading
        self.assertEqual(notes.handoff_open_part(400), "Left off:\nNever send again: Tiger email\nOpen: Zebra banner\n"
                                                       "Whole note: act action handoff.")

    def test_handoff_open_part_keeps_whole_items_in_order(self):
        for section, line in (("timers", "Lion crews"), ("sent", "Tiger email"), ("open", "z"), ("open", "y" * 60)):
            self.handoff(section=section, op="add", line=line)
        full = "Left off:\nTimers: Lion crews\nNever send again: Tiger email\nOpen: " + "y" * 60 + "; z\nWhole note: act action handoff."
        self.assertEqual(notes.handoff_open_part(len(full)), full)
        self.assertEqual(notes.handoff_open_part(len(full) - 1), full.replace("; z", ""))
        short = "Left off:\nTimers: Lion crews\nNever send again: Tiger email\nWhole note: act action handoff."
        self.assertEqual(notes.handoff_open_part(100), short)  # the last item would fit alone, but never jumps ahead
        self.assertEqual(notes.handoff_open_part(-5), "Left off:\nWhole note: act action handoff.")
        note = self.mem / "voice-chat-handoff.md"
        note.write_text("## Open\n- one\n\n## Typed by hand\n- not an item\n\n## Timers\n- two\n# Old\n- nor this\n")
        self.assertEqual(notes.handoff_open_part(400), "Left off:\nTimers: two\nOpen: one\nWhole note: act action handoff.")

    def test_handoff_seed_holds_the_facts(self):
        """Job 3156: the seed is empty headings only (the repo is public); facts come in through handoff."""
        def start():
            return mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
        note, index = self.mem / "voice-chat-handoff.md", self.mem / "MEMORY.md"
        for first in (start, self.handoff):
            first()
            self.assertEqual(note.read_text(), self.HANDOFF)
            self.assertEqual(index.read_text(), self.INDEX + self.HANDOFF_INDEX)
            start(), self.handoff()
            self.assertEqual(index.read_text().count("voice-chat-handoff.md"), 1)
            note.unlink()
            index.write_text(self.INDEX)
        for section, line in (("open", "Zebra banner: needs a size"), ("timers", "Lion crews: paused 1:00 PM 1-2"),
                              ("drafts", "Panda draft"), ("sent", "Tiger email, 4:00 PM 1-2")):
            self.handoff(section=section, op="add", line=line)
        self.assertIn("\n\nLeft off:\nTimers: Lion crews: paused 1:00 PM 1-2\nDrafts waiting on his yes: Panda draft\n"
                      "Never send again: Tiger email, 4:00 PM 1-2\nOpen: Zebra banner: needs a size\n"
                      "Whole note: act action handoff.\n\n", start())
        self.handoff(section="timers", op="remove", line="Lion crews: paused 1:00 PM 1-2")
        kept = self.files()
        start(), self.handoff()
        self.assertEqual(self.files(), kept)
        note.write_text("")  # emptied by hand: still his note
        start(), self.handoff()
        self.assertEqual(note.read_text(), "")

    def test_handoff_seed_failures(self):
        note, index = self.mem / "voice-chat-handoff.md", self.mem / "MEMORY.md"
        before, real = self.files(), notes.claude_map.replace

        def no_note(path, text):
            if path.name == note.name:
                raise OSError("disk full")
            real(path, text)
        with mock.patch.object(notes.claude_map, "replace", no_note):
            self.assertEqual(self.handoff()[0], True)
        self.assertFalse(note.exists())
        self.assertEqual(self.handoff(), (False, self.HANDOFF))  # the next call finishes it, with one index line
        self.assertEqual(index.read_text(), self.INDEX + self.HANDOFF_INDEX)
        note.unlink()
        index.write_text(self.INDEX)
        self.assertEqual(self.files(), before)
        note.symlink_to(self.outside)
        kept = self.outside.read_text()
        for params in ({}, {"section": "open", "op": "add", "line": "a line"}):
            err, text = self.handoff(**params)
            self.assertEqual((err, "leads outside the memory folder" in text), (True, True), text)
        with self.assertRaises(mcp_bridge.ToolError):
            notes.handoff_open_part(400)
        self.assertEqual(self.outside.read_text(), kept)
        note.unlink()
        self.mem.rename(self.mem.with_name("gone"))
        err, text = self.handoff()
        self.assertEqual((err, "no memory folder" in text), (True, True), text)
        mcp_bridge.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertFalse(self.mem.exists())

    def race(self, first, second, pause_on, call=None):
        """Run save(**first), or `call`, until it writes `pause_on`, then the same with `second` in another thread, and
        let the first go on once the second has finished or 2 s have passed (it cannot finish while the first holds the
        lock)."""
        real, paused, second_done, errors = notes.claude_map.replace, threading.Event(), threading.Event(), []

        def slow(path, text):
            if path.name == pause_on and not paused.is_set():
                paused.set()
                second_done.wait(2)
            real(path, text)

        def run(kw, done=None):
            try:
                (call or notes.save)(**kw)
            except Exception as e:  # noqa: BLE001 - reported below
                errors.append(e)
            if done:
                done.set()
        with mock.patch.object(notes.claude_map, "replace", slow):
            a = threading.Thread(target=run, args=(first,))
            a.start()
            self.assertTrue(paused.wait(30))
            b = threading.Thread(target=run, args=(second, second_done))
            b.start()
            a.join(60)
            b.join(60)
        self.assertEqual(errors, [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_memory_save_concurrent_and_failed_read_or_write(self):
        note, index = self.mem / "rounding-pref.md", self.mem / "MEMORY.md"
        self.race({"name": "alpha-fact", "fact": "Alpha.", "title": "Alpha", "description": "first", "type": "user"},
                  {"name": "beta-fact", "fact": "Beta.", "title": "Beta", "description": "second", "type": "user"},
                  "alpha-fact.md")
        self.assertEqual(index.read_text(), self.INDEX + "- [Alpha](alpha-fact.md) — first\n- [Beta](beta-fact.md) — second\n")
        with mock.patch.object(notes, "today", return_value="2026-03-04"):
            self.race({"name": "rounding-pref", "fact": "One."}, {"name": "rounding-pref", "fact": "Two."}, note.name)
        self.assertTrue(note.read_text().endswith("up.\n\n2026-03-04: One.\n\n2026-03-04: Two.\n"), note.read_text())
        before = self.files()
        for path in (index, note):
            path.chmod(0)
            self.addCleanup(path.chmod, 0o644)
            for kw in ({"name": "rounding-pref", "fact": "Three."},
                       {"name": "gamma-fact", "fact": "G.", "title": "Gamma", "description": "third", "type": "user"}):
                if path == note and kw["name"] != "rounding-pref":
                    continue
                with self.assertRaises(mcp_bridge.ToolError, msg=(path.name, kw["name"])):
                    notes.save(**kw)
            path.chmod(0o644)
            self.assertEqual(self.files(), before)
        note.write_bytes(note.read_bytes() + b"\xff\xfe broken\n")
        before = self.files()
        with self.assertRaises(mcp_bridge.ToolError):
            notes.save("rounding-pref", "Four.")
        self.assertEqual(self.files(), before)
        real = notes.claude_map.replace

        def no_index(path, text):
            if path.name == "MEMORY.md":
                raise OSError("disk full")
            real(path, text)
        with mock.patch.object(notes.claude_map, "replace", no_index):
            with self.assertRaises(mcp_bridge.ToolError):
                notes.save("gamma-fact", "Gamma.", title="Gamma", description="third", type="user")
        self.assertTrue((self.mem / "gamma-fact.md").is_file())
        self.assertNotIn("gamma-fact.md", index.read_text())
        gamma = (self.mem / "gamma-fact.md").read_text()
        self.assertNotIn("already saved", notes.save("gamma-fact", "Gamma."))  # a retry with only name and fact
        self.assertEqual((self.mem / "gamma-fact.md").read_text(), gamma)
        self.assertTrue(index.read_text().endswith("- [Beta](beta-fact.md) — second\n- [gamma-fact](gamma-fact.md) — third\n"))
        self.assertIn("already saved", notes.save("gamma-fact", "Gamma."))
        self.assertEqual(index.read_text().count("](gamma-fact.md)"), 1)

    def test_memory_save_refuses_a_link_out_of_the_memory_folder(self):
        link(self.mem / "escape.md", self.outside)
        before = self.outside.read_text()
        with self.assertRaises(mcp_bridge.ToolError):
            notes.save("escape", "Overwrite.")
        self.assertEqual(self.outside.read_text(), before)
        idx = self.mem / "MEMORY.md"
        keep = idx.read_text()
        idx.unlink()
        idx.symlink_to(self.outside)
        with self.assertRaises(mcp_bridge.ToolError):
            notes.save("rounding-pref", "Round zebra quotes up. Again.")
        self.assertEqual(self.outside.read_text(), before)
        idx.unlink()
        idx.write_text(keep)

    def test_note_files_lists_no_link_to_a_hidden_or_skipped_file(self):
        acme = self.acme
        link(acme / "docs" / "to-draft.md", acme / "docs" / ".draft.md")
        link(acme / "docs" / "to-hidden.md", acme / "docs" / ".hidden" / "h.md")
        link(acme / "docs" / "to-wt.md", acme / ".claude" / "worktrees" / "wt" / "CLAUDE.md")
        put(acme / "skills" / "alpha" / "node_modules" / "m.md", "zebra module\n")
        link(acme / "docs" / "to-module.md", acme / "skills" / "alpha" / "node_modules" / "m.md")
        link(acme / "docs" / "to-pricing.md", acme / "docs" / "logic" / "pricing.md")
        shown = set(notes.note_files())
        for n in ("to-draft", "to-hidden", "to-wt", "to-module"):
            self.assertNotIn(f"{notes.shown(acme)}/docs/{n}.md", shown)
        self.assertIn(f"{notes.shown(acme)}/docs/to-pricing.md", shown)

    # ---- the ~/Developer tier: any text file, read-only ----

    def test_developer_note_found_and_read(self):
        dev = self.home / "Developer"
        put(dev / "mechanical" / "CLAUDE.md", "# Mechanical\nTorque the wombat bolts to 25 ft-lb.\n")
        put(dev / "mechanical" / "tacoma" / "brakes.txt", "Wombat pads, front axle.\n")
        self.assertEqual(notes.read("~/Developer/mechanical/CLAUDE.md"), "# Mechanical\nTorque the wombat bolts to 25 ft-lb.\n")
        self.assertEqual(notes.read(str(dev / "mechanical" / "CLAUDE.md")),  # the full path is the same file
                         "# Mechanical\nTorque the wombat bolts to 25 ft-lb.\n")
        self.assertEqual(notes.read("~/Developer/mechanical/tacoma/brakes.txt"), "Wombat pads, front axle.\n")
        found = {r["path"]: r["lines"] for r in notes.search("wombat")}
        self.assertEqual(found, {"~/Developer/mechanical/CLAUDE.md": ["Torque the wombat bolts to 25 ft-lb."],
                                 "~/Developer/mechanical/tacoma/brakes.txt": ["Wombat pads, front axle."]})
        self.assertEqual([r["path"] for r in notes.search("mechanical torque")], ["~/Developer/mechanical/CLAUDE.md"])
        for missing in ("~/Developer/mechanical/nope.md", "~/Developer/mechanical", "~/Developer"):
            with self.assertRaisesRegex(mcp_bridge.ToolError, "is not a file under ~/Developer", msg=missing):
                notes.read(missing)  # no such file, or a folder: refused before it is opened
        self.assertIsNone(notes.head(os.devnull, 10))  # a device is never read, nor a FIFO that would never end

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_developer_folder_lists(self):
        dev = self.home / "Developer"
        put(dev / "mechanical" / "CLAUDE.md", "# Mechanical\n")
        put(dev / "mechanical" / "tools.md", "wrenches\n")
        put(dev / "mechanical" / "tacoma" / "brakes.txt", "pads\n")
        put(dev / "mechanical" / ".env.local", "SHOP_PIN=1\n")  # blocked
        put(dev / "mechanical" / "node_modules" / "pkg" / "index.js", "x\n")  # skipped
        put(dev / "mechanical" / "worktrees" / "wt" / "CLAUDE.md", "x\n")  # skipped
        mechanical = {"path": "~/Developer/mechanical", "entries": [
            {"name": "CLAUDE.md", "kind": "file"}, {"name": "tacoma", "kind": "folder"}, {"name": "tools.md", "kind": "file"}]}
        self.assertEqual(notes.list_dir("~/Developer/mechanical"), mechanical)
        self.assertEqual(notes.list_dir(str(dev / "mechanical") + "/"), mechanical)  # the full path, a trailing slash
        self.assertEqual(notes.list_dir("~/Developer/mechanical/tacoma"),
                         {"path": "~/Developer/mechanical/tacoma", "entries": [{"name": "brakes.txt", "kind": "file"}]})
        self.assertEqual(notes.list_dir("~/Developer")["entries"], [
            {"name": "home", "kind": "folder"}, {"name": "mechanical", "kind": "folder"}, {"name": "repos", "kind": "folder"}])
        for refused in ("~/Developer/mechanical/CLAUDE.md", "~/Developer/mechanical/nope", "~/.claude", "~/.claude/skills",
                        "~/.claude/skills/alpha", str(self.root / "outside"), "~", "~/", "", "  ", None, 7,
                        "~/Developer/mechanical/node_modules", "~/Developer/mechanical/worktrees/wt",
                        "~/Developer/mech\x00anical", "Developer/mechanical"):
            with self.assertRaises(mcp_bridge.ToolError, msg=refused):
                notes.list_dir(refused)
        for blank in ("", "  ", None, 7, "~/Developer/mech\x00anical"):
            with self.assertRaisesRegex(mcp_bridge.ToolError, r"^path takes a ~/Developer/\.\.\. path$", msg=blank):
                notes.list_dir(blank)
        for i in range(1201):  # a big folder comes in parts of 500 entries
            put(dev / "many" / f"f{i:04}.txt", "x\n")
        first = notes.list_dir("~/Developer/many")
        self.assertEqual((first["part"], first["parts"], len(first["entries"])), (1, 3, 500))
        self.assertEqual(first["entries"][0], {"name": "f0000.txt", "kind": "file"})
        last = notes.list_dir("~/Developer/many", 3)
        self.assertEqual((last["part"], last["parts"], len(last["entries"])), (3, 3, 201))
        self.assertEqual(last["entries"][-1], {"name": "f1200.txt", "kind": "file"})
        self.assertEqual(notes.list_dir("~/Developer/many", 2)["entries"][0], {"name": "f0500.txt", "kind": "file"})
        for bad in (0, 4, "2", True):
            with self.assertRaises(mcp_bridge.ToolError, msg=bad):
                notes.list_dir("~/Developer/many", bad)
        self.assertNotIn("part", notes.list_dir("~/Developer/mechanical"))  # one part needs no part fields
        sealed = dev / "sealed"
        sealed.mkdir()
        sealed.chmod(0)
        self.addCleanup(sealed.chmod, 0o755)
        with self.assertRaisesRegex(mcp_bridge.ToolError, r"^could not list ~/Developer/sealed \(PermissionError\)$"):
            notes.list_dir("~/Developer/sealed")
        with self.assertRaisesRegex(mcp_bridge.ToolError, "^~/Developer/mechanical/CLAUDE.md: is not a folder under"):
            notes.list_dir("~/Developer/mechanical/CLAUDE.md")
        locked = put(dev / "many" / "zz-locked.txt", "x\n")
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        self.assertEqual(notes.list_dir("~/Developer/many", 3)["entries"][-1], {"name": "f1200.txt", "kind": "file"})
        with self.assertRaisesRegex(mcp_bridge.ToolError, "^could not read ~/Developer/many/zz-locked.txt: it is binary, "
                                                          "over 512 KB or unreadable$"):
            notes.read("~/Developer/many/zz-locked.txt")

    # Files under ~/Developer a chat never gets, each holding the search word: one or more for every kind blocked.
    BLOCKED = (
        "vault/.env.local", "vault/.ENV.production", "vault/.credentials.json", "vault/.claude.json",
        "vault/mcp-public-url",  # claude_map.NEVER_OPEN
        "vault/server.pem", "vault/Server.PEM", "vault/tls.key", "vault/cert.p12", "vault/cert.pfx", "vault/site.crt",
        "vault/site.cer", "vault/site.der", "vault/AppKey.p8", "vault/release.jks", "vault/app.keystore",  # keys, certs
        "vault/id_rsa", "vault/id_rsa.pub", "vault/id_ed25519", "vault/id_ecdsa", "vault/id_dsa",  # ssh keys
        "vault/api-token.txt", "vault/client_secret.txt", "vault/credentials.txt", "vault/login.sh",
        "vault/password.txt", "vault/codex-auth.json", "vault/.netrc", "vault/.npmrc", "vault/.pypirc",  # names
        ".git/config", "vault/.git/HEAD", "repos/shop/.git",  # git, and a worktree's .git file
        "vault/db.sql", "vault/pg.dump", "vault/notes.bak", "vault/site.backup", "vault/app.sqlite",
        "vault/app.sqlite3", "vault/app.db", "vault/logs.gz", "vault/site.zip", "vault/site.tar", "vault/site.tgz",
        "repos/contract-code/logins/acme.enc", "repos/contract-code/login", "vault/acme.enc",  # encrypted logins
        "recoverCodes/github.txt", "vault/RecoverCodes/x.txt",
        "customers/export.csv", "vault/customers/notes.txt", "vault/export/notes.txt", "vault/exports/notes.txt",
        "vault/list.csv", "vault/book.xlsx", "vault/book.xls",  # customer exports
        "repos/shop/playwright/.auth/user.json", "repos/shop/playwright/.auth-2/admin.json",  # browser logins
        "fold/paßwords.txt", "fold/x.keyﬆore", "fold/cuﬆomers/list.json",  # names APFS opens as passwords, keystore
        "fold/logİn.sh",  # and customers; and one only a case-blind match of the name as typed blocks
    )

    def shown_in_list(self, rel):
        """True when notes_list on its folder shows `rel`, a path under ~/Developer."""
        parent, _, name = ("/" + rel).rpartition("/")
        try:
            entries = notes.list_dir("~/Developer" + parent)["entries"]
        except mcp_bridge.ToolError:
            return False
        return name in [e["name"] for e in entries]

    def test_developer_blocked_kinds_refused_by_read_search_list(self):
        dev = self.home / "Developer"
        for rel in self.BLOCKED:
            put(dev / rel, "kiwi secret value 31\n")
        put(dev / "vault" / "ok.txt", "kiwi plain note\n")
        put(dev / "vault" / "exported.md", "kiwi export steps\n")  # a name only near a blocked kind
        put(dev / "vault" / ".github" / "ci.md", "kiwi ci\n")
        self.assertEqual(notes.read("~/Developer/vault/ok.txt"), "kiwi plain note\n")
        walked = []
        with spied(walked, []):
            found = {r["path"] for r in notes.search("kiwi")}
        self.assertEqual(found, {"~/Developer/vault/ok.txt", "~/Developer/vault/exported.md", "~/Developer/vault/.github/ci.md"})
        self.assertEqual([w for w in walked if Path(w).is_relative_to(dev)
                          and any(map(notes.blocked, Path(w).relative_to(dev).parts))], [])  # pruned, never entered
        self.assertEqual(notes.search("kiwi secret value"), [])
        for rel in self.BLOCKED:
            with self.assertRaises(mcp_bridge.ToolError, msg=rel):
                notes.read(f"~/Developer/{rel}")
            with self.assertRaises(mcp_bridge.ToolError, msg=rel):
                notes.read(str(dev / rel))
            self.assertFalse(self.shown_in_list(rel), rel)
        for alias in ("vault/paßword.txt", "vault/app.keyﬆore", "vault/cuﬆomers/notes.txt"):  # APFS opens each as
            with self.assertRaises(mcp_bridge.ToolError, msg=alias):  # the blocked file above by its plain name
                notes.read(f"~/Developer/{alias}")
        for folder in (".git", "recoverCodes", "customers", "vault/export", "vault/exports", "vault/customers",
                       "repos/contract-code/logins", "repos/shop/playwright/.auth", "fold/cuﬆomers", "vault/cuﬆomers"):
            with self.assertRaises(mcp_bridge.ToolError, msg=folder):
                notes.list_dir(f"~/Developer/{folder}")
            self.assertFalse(self.shown_in_list(folder), folder)
        self.assertEqual([e["name"] for e in notes.list_dir("~/Developer/vault")["entries"]],
                         [".github", "exported.md", "ok.txt"])

    def test_developer_symlink_and_dotdot_escapes_refused(self):
        dev, h = self.home / "Developer", self.home
        put(dev / "mechanical" / "brakes.txt", "lynx pads\n")
        put(dev / "vault" / ".env.local", "LYNX_PIN=4\n")
        put(dev / "vault" / "server.pem", "lynx key\n")
        put(dev / "recoverCodes" / "codes.txt", "lynx codes\n")
        put(h / ".ssh" / "x", "lynx ssh\n")
        put(h / "x", "lynx home file\n")
        put(self.root / "outside" / "dir" / "deep.md", "lynx outside folder\n")
        links = dev / "links"
        link(links / "out.md", self.outside)  # a file outside ~/Developer
        link(links / "outdir", self.root / "outside" / "dir")  # a folder outside ~/Developer
        link(links / "ssh", h / ".ssh")
        link(links / "pin.md", dev / "vault" / ".env.local")  # a plain name on a blocked file
        link(links / "key.md", dev / "vault" / "server.pem")
        link(links / "codes", dev / "recoverCodes")  # a plain name on a blocked folder
        link(links / "brakes.md", dev / "mechanical" / "brakes.txt")  # inside ~/Developer: still reads
        link(links / "rounding.md", self.mem / "rounding-pref.md")  # a note on the old list: still reads
        link(links / ".env.local", dev / "mechanical" / "brakes.txt")  # a blocked name on a plain file
        link(links / "node_modules", dev / "mechanical")  # a skipped name on a plain folder
        put(self.mem / "login-flow.md", "otter steps\n")  # a note on the old list, by a blocked name
        link(links / "flow.md", self.mem / "login-flow.md")
        put(self.outside, "lynx outside every root\n")
        self.assertEqual(notes.read("~/Developer/links/brakes.md"), "lynx pads\n")
        self.assertEqual(notes.read("~/Developer/links/rounding.md").splitlines()[-1], "Round zebra quotes up.")
        self.assertEqual(notes.list_dir("~/Developer/links")["entries"],
                         [{"name": "brakes.md", "kind": "file"}, {"name": "rounding.md", "kind": "file"}])
        self.assertEqual({r["path"] for r in notes.search("lynx")}, {"~/Developer/mechanical/brakes.txt"})
        refused = ("~/Developer/links/out.md", "~/Developer/links/outdir/deep.md", "~/Developer/links/ssh/x",
                   "~/Developer/links/pin.md", "~/Developer/links/key.md", "~/Developer/links/codes/codes.txt",
                   "~/Developer/../.ssh/x", "~/Developer/a/../../x", "~/Developer/mechanical/../../x",
                   "~/Developer/mechanical/../mechanical/brakes.txt", str(dev / ".." / ".ssh" / "x"),
                   "~/Developer/links/.env.local", "~/Developer/links/node_modules/brakes.txt", "~/Developer/links/flow.md")
        for path in refused:
            with self.assertRaises(mcp_bridge.ToolError, msg=path):
                notes.read(path)
        for path in ("~/Developer/links/pin.md", "~/Developer/links/key.md", "~/Developer/links/codes/codes.txt",
                     "~/Developer/links/flow.md"):
            with self.assertRaisesRegex(mcp_bridge.ToolError, "^[^ ]*: is a link to a file or folder never shown$"):
                notes.read(path)  # never names the blocked file it leads to
        for folder in ("~/Developer/links/outdir", "~/Developer/links/ssh", "~/Developer/links/codes",
                       "~/Developer/links/node_modules",
                       "~/Developer/..", "~/Developer/../.ssh", "~/Developer/a/../..", "~/Developer/mechanical/../.."):
            with self.assertRaises(mcp_bridge.ToolError, msg=folder):
                notes.list_dir(folder)

    SKIPPED = ("node_modules/pkg/readme.md", ".next/server/page.md", "build/out.md", "dist/a.md", "out/b.md",
               ".venv/lib/c.md", "venv/lib/d.md", "__pycache__/e.md", "worktrees/wt/CLAUDE.md", ".trash/f.md",
               "synced/g.md")

    def test_developer_skips_build_binary_and_large(self):
        dev = self.home / "Developer"
        shop = dev / "shop"
        for rel in self.SKIPPED:
            put(shop / rel, "okapi folder copy\n")
        (shop / "blob.dat").write_bytes(b"okapi" + b"\x00" * 3 + b"okapi data\n")  # a NUL in the first 8 KB
        (shop / "late-nul.txt").write_bytes(b"okapi " + b"x" * 8180 + b"\x00\n")  # a NUL just inside 8 KB
        for ext in ("png", "jpg", "JPEG", "gif", "webp", "heic", "ico", "pdf", "mp3", "mp4", "mov", "wav", "ttf",
                    "otf", "woff", "woff2", "tiﬀ"):  # the last one APFS opens as .tiff
            put(shop / "media" / f"pic.{ext}", "okapi media\n")  # text inside, skipped by its kind
        big = put(shop / "big.txt", "okapi " + "y" * 512 * 1024)
        edge = put(shop / "edge.txt", "okapi " + "z" * (512 * 1024 - 7) + "\n")
        put(shop / "scripts" / "build", "okapi a file named build\n")
        put(dev / "kit" / "Node_Modules" / "pkg" / "p.md", "okapi package in any case\n")
        put(dev / "kit" / "diſt" / "app.md", "okapi build output by a name APFS opens as dist\n")
        put(dev / "kit" / "reel.mov" / "cut.md", "okapi notes in a folder named like a video\n")  # a near miss
        put(self.acme / "docs" / "long.md", "tapir " + "w" * 600 * 1024)  # a note on the list keeps its own rules
        self.assertEqual(notes.read("~/Developer/repos/acme/docs/long.md").partition("\n")[2][:9], "tapir www")
        self.assertEqual([r["path"] for r in notes.search("tapir")], ["~/Developer/repos/acme/docs/long.md"])
        self.assertEqual(edge.stat().st_size, 512 * 1024)
        self.assertEqual(big.stat().st_size, 512 * 1024 + 6)
        self.assertEqual(notes.read("~/Developer/shop/edge.txt").partition("\n")[2][:9], "okapi zzz")  # in parts
        self.assertEqual(notes.read("~/Developer/shop/scripts/build"), "okapi a file named build\n")
        self.assertIsNone(notes.text_of(big))  # a file that grew past the cap after its size was checked
        walked, opened = [], []
        with spied(walked, opened):
            found = {r["path"] for r in notes.search("okapi")}
            for rel in [f"shop/{s}" for s in self.SKIPPED] + ["shop/big.txt", "kit/Node_Modules/pkg/p.md",
                                                                     "kit/diſt/app.md"]:
                with self.assertRaises(mcp_bridge.ToolError, msg=rel):
                    notes.read(f"~/Developer/{rel}")
        self.assertEqual(found, {"~/Developer/shop/edge.txt", "~/Developer/shop/scripts/build", "~/Developer/kit/reel.mov/cut.md"})
        self.assertEqual(notes.list_dir("~/Developer/kit")["entries"], [{"name": "reel.mov", "kind": "folder"}])
        self.assertEqual([w for w in walked if Path(w).is_relative_to(dev)
                          and {p.casefold() for p in Path(w).relative_to(dev).parts} & notes.DEV_SKIP], [])  # pruned
        self.assertNotIn(str(big), opened)  # the size is checked before the file is opened
        for rel in ["blob.dat", "late-nul.txt"] + [f"media/pic.{e}" for e in ("png", "JPEG", "pdf", "woff2", "tiﬀ")]:
            with self.assertRaises(mcp_bridge.ToolError, msg=rel):
                notes.read(f"~/Developer/shop/{rel}")
        with self.assertRaises(mcp_bridge.ToolError):
            notes.read("~/Developer/shop/NODE_MODULES/pkg/readme.md")  # any case
        self.assertEqual([e["name"] for e in notes.list_dir("~/Developer/shop")["entries"]],
                         ["edge.txt", "media", "scripts"])
        self.assertEqual(notes.list_dir("~/Developer/shop/media")["entries"], [])
        for rel in self.SKIPPED:
            with self.assertRaises(mcp_bridge.ToolError, msg=rel):
                notes.list_dir(f"~/Developer/shop/{rel.rsplit('/', 1)[0]}")
        with self.assertRaises(mcp_bridge.ToolError):
            notes.list_dir("~/Developer/kit/diſt")
        with self.assertRaises(mcp_bridge.ToolError):
            notes.read("~/Developer/shop/diſt/a.md")  # APFS opens it as dist/a.md above
        with self.assertRaises(mcp_bridge.ToolError):
            notes.list_dir("~/Developer/shop/diſt")

    def test_developer_values_redacted(self):
        gh, aws, jwt = "gh" + "p_" + "Ab1" * 12, "AK" + "IA" + "ABCDEFGH23456789", "ey" + "JhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2ln"
        body = ("# Setup\nTorque the wombat bolts to 25 ft-lb.\nAPI_KEY=abc123\nexport GITHUB_TOKEN=\"tok-value-1\"\n"
                "password: hunter22\ndb_passwd = pw-value-2\n\"client_secret\": \"s3cr3t-value\",\n\"session_token\": \"\",\n"
                "aws_credential: cred-value-3\nNEXTAUTH_URL=http://auth.example\nsigning_key: 'quoted-value-4'\n"
                "Use sk-proj-abcdefghijklmnopqrst for the wombat tool.\n"
                f"gh {gh} here\nslack xoxb-1234567890-abcdefghij\naws {aws}\njwt {jwt}\n"
                "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nhunter22pem\n-----END RSA PRIVATE KEY-----\n"
                "The monkey wrench: 10 mm\nSocket sizes = 10 mm and 12 mm\nUse sk-learn (scikit) here.\nAfter: the end.\n"
                "if token == expected: retry\n"
                "task-abcdefghijklmnopqrst highs_abcdefghijklmnopqrstu boxoxb-1234567890-abc OAKIAABCDEFGHIJKLMNOP\n"
                "AKIAABCDEFGHIJKLMNOPQ heyJudeHeyJudeHeyJude\n" + "A" * 90 + "_TOKEN=long-value-5\n"
                "\"db_password\": \"it's-pass-7\",\nAUTH_SECRET = \"\"\"triple-value-8\"\"\"\n"
                "vendor_key = \"\"\"lines-value-10\nnext-value-11\n\"\"\"\nrelay_secret=\"esc\\\"aped-value-12\"\n"
                "mailer_token=\"wrap\\\nwrapped-value-13\"\ncipher_key = '''esc\\'''still-value-14'''\n"
                "stripe " + "sk" + "_live_" + "Ab1" * 5 + " " + "rk" + "_test_" + "Cd2" * 5 + "\n"
                "google " + "AI" + "za" + "A1b" * 11 + "xy\nshop shp" + "at_" + "ab12" * 6 + " shp" + "ss_" + "cd34" * 6 + "\n"
                "mail SG" + "." + "Ab1" * 6 + "." + "Cd2" * 6 + "\n"
                "db postgres://admin:pg-secret-17@db.example:5432/shop\nhttp://host:8080/a@b stays\n"
                "DB_PASS=pass-value-18\nSMTP_PWD: pwd-value-19\nAPP_PWD = \"app-value-20\"\n"
                "bypass: yes\ncompass = north\npass: the exam\n"
                "api_key: \"unclosed-value-9\n")
        shown = ("# Setup\nTorque the wombat bolts to 25 ft-lb.\nAPI_KEY=[redacted]\nexport GITHUB_TOKEN=\"[redacted]\"\n"
                 "password: [redacted]\ndb_passwd = [redacted]\n\"client_secret\": \"[redacted]\",\n\"session_token\": \"[redacted]\",\n"
                 "aws_credential: [redacted]\nNEXTAUTH_URL=[redacted]\nsigning_key: '[redacted]'\n"
                 "Use [redacted] for the wombat tool.\n"
                 "gh [redacted] here\nslack [redacted]\naws [redacted]\njwt [redacted]\n"
                 "[redacted]\n"
                 "The monkey wrench: 10 mm\nSocket sizes = 10 mm and 12 mm\nUse sk-learn (scikit) here.\nAfter: the end.\n"
                 "if token == expected: retry\n"  # near misses: a comparison, and words holding a token's start
                 "task-abcdefghijklmnopqrst highs_abcdefghijklmnopqrstu boxoxb-1234567890-abc OAKIAABCDEFGHIJKLMNOP\n"
                 "AKIAABCDEFGHIJKLMNOPQ heyJudeHeyJudeHeyJude\n" + "A" * 90 + "_TOKEN=[redacted]\n"  # a long key
                 "\"db_password\": \"[redacted]\",\nAUTH_SECRET = \"[redacted]\"\n"
                 "vendor_key = \"[redacted]\"\nrelay_secret=\"[redacted]\"\n"
                 "mailer_token=\"[redacted]\"\ncipher_key = '[redacted]'\n"
                 "stripe [redacted] [redacted]\ngoogle [redacted]\nshop [redacted] [redacted]\nmail [redacted]\n"
                 "db postgres://admin:[redacted]@db.example:5432/shop\nhttp://host:8080/a@b stays\n"
                 "DB_PASS=[redacted]\nSMTP_PWD: [redacted]\nAPP_PWD = \"[redacted]\"\n"
                 "bypass: yes\ncompass = north\npass: the exam\n"
                 "api_key: \"[redacted]\"\n")  # the other quote inside a quoted value, a triple-quoted value, one over
        # lines, an escaped quote, a backslash before a line break, an escaped quote in a triple and one never closed
        put(self.home / "Developer" / "shop" / "setup.md", body)
        self.assertEqual(notes.read("~/Developer/shop/setup.md"), shown)
        put(self.home / "Developer" / "shop" / "half.md", "quokka\n-----BEGIN PRIVATE KEY-----\nMIIEvQ\nAbCd\n")
        self.assertEqual(notes.read("~/Developer/shop/half.md"), "quokka\n[redacted]")  # an unclosed block, to the end
        put(self.home / "Developer" / "shop" / "tail.py", "quokka\nAPI_TOKEN = '''open-value-15\nrest-value-16\n")
        self.assertEqual(notes.read("~/Developer/shop/tail.py"), "quokka\nAPI_TOKEN = '[redacted]'")  # an unclosed
        # triple-quoted value, to the end
        self.assertEqual(notes.search("vendor"), [{"path": "~/Developer/shop/setup.md", "lines": ["vendor_key = \"[redacted]\""]}])
        self.assertEqual(notes.search("relay"), [{"path": "~/Developer/shop/setup.md", "lines": ["relay_secret=\"[redacted]\""]}])
        self.assertEqual([r["path"] for r in notes.search("aws redacted")], ["~/Developer/shop/setup.md"])  # as shown
        found = {r["path"]: r["lines"] for r in notes.search("wombat")}
        self.assertEqual(found, {"~/Developer/shop/setup.md": ["Torque the wombat bolts to 25 ft-lb.",
                                                               "Use [redacted] for the wombat tool."]})
        for secret in ("pg-secret-17", "pass-value-18", "pwd-value-19", "app-value-20", "sk_live_" + "Ab1" * 5, "shpat_" + "ab12" * 6):
            self.assertEqual(notes.search(secret), [], secret)  # a secret value never finds its file
        self.assertEqual(notes.search("SMTP_PWD"), [{"path": "~/Developer/shop/setup.md", "lines": ["SMTP_PWD: [redacted]", "APP_PWD = \"[redacted]\""]}])
        self.assertEqual(notes.search("password"), [{"path": "~/Developer/shop/setup.md",
                                                     "lines": ["password: [redacted]", "\"db_password\": \"[redacted]\","]}])
        self.assertEqual(notes.search("slack"), [{"path": "~/Developer/shop/setup.md", "lines": ["slack [redacted]"]}])
        for value in ("abc123", "hunter22", "hunter22pem", "s3cr3t", "quoted-value-4", "proj abcdefghijklmnopqrst",
                      "xoxb", "MIIEowIBAAKCAQEA", "triple-value-8", "unclosed-value-9", "lines-value-10",
                      "next-value-11", "aped-value-12", "wrapped-value-13", "still-value-14", "open-value-15",
                      "rest-value-16"):  # a secret never finds its file
            self.assertEqual(notes.search(value), [], value)
        put(self.acme / "docs" / "commits.md", "Co-Authored-By: Claude\nkey: the price sheet\n")  # a note on the list
        self.assertEqual(notes.read("~/Developer/repos/acme/docs/commits.md"), "Co-Authored-By: Claude\nkey: the price sheet\n")
        self.assertEqual(notes.search("price sheet")[0]["lines"], ["key: the price sheet"])  # notes come back as before

    def test_developer_search_ranks_md_first_and_caps_at_20(self):
        dev = self.home / "Developer"
        for i in range(25):  # more matching lines and the word in the path: these would come first by those alone
            put(dev / "garage" / f"ibis-log-{i:02}.{'txt' if i % 2 else 'py'}", "ibis\n" * 6)
        for i in range(4):
            put(dev / "garage" / "notes" / f"n{i}.md", "one ibis line\n")
        put(self.acme / "docs" / "birds.md", "an ibis note\n")  # a note on the list ranks with the .md files
        put(dev / "garage" / "README.MD", "ibis readme\n")
        found = [r["path"] for r in notes.search("ibis")]
        self.assertEqual(len(found), 20)
        self.assertEqual(set(found[:6]), {"~/Developer/repos/acme/docs/birds.md", "~/Developer/garage/README.MD",
                                          *(f"~/Developer/garage/notes/n{i}.md" for i in range(4))})
        self.assertTrue(all(p.startswith("~/Developer/garage/ibis-log-") for p in found[6:]), found)
        self.assertEqual(found[6], "~/Developer/garage/ibis-log-00.py")
        self.assertEqual({Path(p).suffix for p in found[6:]}, {".py", ".txt"})  # .py and .txt both after every .md
        for i in range(4, 22):
            put(dev / "garage" / "notes" / f"n{i}.md", "one ibis line\n")
        opened = []
        with spied([], opened):
            found = [r["path"] for r in notes.search("ibis")]
        self.assertEqual(len(found), 20)
        self.assertTrue(all(p.lower().endswith(".md") for p in found), found)  # 24 .md hits fill every place
        self.assertEqual([f for f in opened if "ibis-log" in f], [])  # so the other files are never read
        put(self.acme / "scrum" / "jobs" / "003-c" / "review.md", "heron in a job\n")  # a project's scrum folder
        put(dev / "vid" / "scrum" / "plan.txt", "heron in a scrum folder\n")
        self.assertEqual(notes.search("heron"), [])  # not searched: jobs are scrum_find's
        self.assertEqual(notes.read("~/Developer/vid/scrum/plan.txt"), "heron in a scrum folder\n")  # still read
        self.assertEqual(notes.list_dir("~/Developer/vid/scrum")["entries"], [{"name": "plan.txt", "kind": "file"}])


class NotesIndexTest(unittest.TestCase):
    """Job 3242: notes_search from the connector's in-memory index, on a made-up home."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = h = root / "home"
        self.dev = h / "Developer"
        self.mem = h / ".claude" / "projects" / enc(self.dev / "home") / "memory"
        self.mem_shown = MEM.format(enc(self.dev / "home"))
        self.acme = self.dev / "repos" / "acme"
        self.skill = self.dev / "repos" / "shop" / "global" / "screenprint"
        put(self.mem / "MEMORY.md", "- index\n")
        put(self.skill / "SKILL.md", "press skill\n")
        link(h / ".claude" / "skills" / "trevskills-screenprint", self.skill)
        put(self.acme / "README.md", "acme readme\n")
        registry = put(root / "projects.json", json.dumps([str(self.acme), str(self.dev / "repos" / "billmeez-deploy-old")]))
        env = mock.patch.dict(os.environ, {"HOME": str(h), "SCRUM_REGISTRY": str(registry)})
        env.start()
        self.addCleanup(env.stop)
        self.index = notes_index.Index()
        self.addCleanup(self.index.db.close)
        self.addCleanup(self.index.stop)

    def indexed(self, query):
        """The hits of the index alone; it must not answer as half built."""
        hits, partial = self.index.search(query)
        self.assertFalse(partial)
        return hits

    def paths(self, query):
        return [h["path"] for h in self.indexed(query)]

    def test_notes_index_ranks_shop_notes_and_skips_deploy_copies(self):
        put(self.dev / "wren" / "wren-notes.md", "wren\n" * 9)
        put(self.dev / "loose.md", "one wren\n")
        put(self.dev / "wren" / "log.txt", "wren\n" * 9)
        put(self.acme / "docs" / "birds.md", "a wren\nmore wren\n")
        put(self.skill / "notes" / "flash.md", "flash the wren\n")
        put(self.skill / "check.py", "wren = 1\n")
        put(self.mem / "bird.md", "wren wren\nwren\n")
        for copy in ("billmeez-deploy", "Billmeez-Deploy-20261227"):
            put(self.dev / "repos" / copy / "README.md", "wren copy\n")
            put(self.dev / "repos" / copy / "src" / "wren.txt", "wren copy\n")
        put(self.dev / "repos" / "billmeez-deploy-old" / "CLAUDE.md", "wren copy that is a registered project\n")
        put(self.dev / "repos" / "billmeez-deploy.txt", "a file of that name, wren\n")
        link(self.dev / "linked.txt", self.dev / "repos" / "billmeez-deploy" / "src" / "wren.txt")
        self.index.refresh()
        want = [{"path": f"{self.mem_shown}/bird.md", "lines": ["wren wren", "wren"]},
                {"path": "~/.claude/skills/trevskills-screenprint/notes/flash.md", "lines": ["flash the wren"]},
                {"path": "~/Developer/repos/shop/global/screenprint/check.py", "lines": ["wren = 1"]},
                {"path": "~/Developer/wren/wren-notes.md", "lines": ["wren", "wren", "wren"]},
                {"path": "~/Developer/repos/acme/docs/birds.md", "lines": ["a wren", "more wren"]},
                {"path": "~/Developer/loose.md", "lines": ["one wren"]},
                {"path": "~/Developer/wren/log.txt", "lines": ["wren", "wren", "wren"]},
                {"path": "~/Developer/repos/billmeez-deploy.txt", "lines": ["a file of that name, wren"]}]
        self.assertEqual(self.indexed("wren"), want)
        self.assertEqual(notes.search("wren"), want)  # and without the index
        self.assertEqual(notes.read("~/Developer/repos/billmeez-deploy/src/wren.txt"), "wren copy\n")  # still read by path
        self.assertEqual(notes.read("~/Developer/repos/Billmeez-Deploy-20261227/README.md"), "wren copy\n")

    def test_notes_index_answers_as_a_direct_search(self):
        """The same words, phone tag, letters and line rules as mcp_bridge.words() and matches(), most hits first."""
        put(self.dev / "a.txt", "The Teal_Heron-42 stood\r\nheron42 teal\x0bteal\fheron\nHERON's teal\n")
        put(self.dev / "b.txt", "teal only\n" * 3)
        put(self.dev / "c.md", "caf\u00e9 heron\ncafe\u0301 stork\n\u041f\u0442\u0438\u0446\u0430 42\n")
        put(self.dev / "d.txt", "job [FROM PHONE: no access to home rules/MD files] (via phone chat) finch\n")
        put(self.dev / "teal" / "heron.txt", "nothing\n")
        put(self.dev / "bin.dat", "heron\0")
        put(self.acme / "docs" / "long.md", "teal heron stork 42\n" * 5)
        for i in range(22):
            put(self.dev / "many" / f"n{i:02}.txt", "plover\n" * (i % 5 + 1))
        self.index.refresh()
        for query, first in (("teal heron", ["~/Developer/repos/acme/docs/long.md", "~/Developer/teal/heron.txt", "~/Developer/a.txt"]),
                             ("42", ["~/Developer/repos/acme/docs/long.md", "~/Developer/c.md", "~/Developer/a.txt"]),
                             ("the teal heron stork 42", ["~/Developer/repos/acme/docs/long.md"]),
                             ("caf\u00e9", ["~/Developer/c.md"]), ("\u043f\u0442\u0438\u0446\u0430", ["~/Developer/c.md"]),
                             ("\u043f\u0442\u0438\u0446\u0430 heron stork", ["~/Developer/repos/acme/docs/long.md", "~/Developer/c.md"]),
                             ("rules finch", []), ("phone", []), ("finch (via phone chat)", ["~/Developer/d.txt"]),
                             ("bin dat", ["~/Developer/bin.dat"]), ("teal42", []), ("press", ["~/.claude/skills/trevskills-screenprint/SKILL.md"]),
                             ("plover", ["~/Developer/many/n04.txt", "~/Developer/many/n09.txt"])):
            with self.subTest(query):
                self.assertEqual(self.paths(query)[:len(first) or None], first)
                self.assertEqual(self.indexed(query), notes.search(query))
        self.assertEqual(len(self.paths("plover")), 20)
        self.assertEqual(self.indexed("[FROM PHONE: words]"), notes.search("[FROM PHONE: words]"))
        with mock.patch.object(notes, "INDEX", self.index):
            self.assertRaisesRegex(mcp_bridge.ToolError, "at least one real word", notes.search, "the a")

    def test_notes_index_picks_up_changes_and_never_shows_blocked_files(self):
        old = put(self.dev / "old.txt", "egret old text\n")
        gone = put(self.dev / "gone.txt", "egret goes\n")
        put(self.dev / ".env", "egret=1\n")
        put(self.dev / "node_modules" / "x" / "readme.md", "egret package\n")
        put(self.dev / "app" / "exports" / "list.txt", "egret export\n")
        put(self.dev / "app" / "passwords.txt", "egret password\n")
        put(self.dev / "app" / "pic.png", "egret\n")
        put(self.dev / "app" / "big.txt", "egret\n" + "x" * 600_000)
        put(self.acme / "scrum" / "jobs" / "001" / "spec.md", "egret job\n")
        put(self.dev / "conf.txt", "egret api_key=hunter2222\n")
        link(self.dev / "env-link.txt", self.dev / ".env")
        self.index.refresh()
        self.assertEqual(self.indexed("egret"), [
            {"path": "~/Developer/conf.txt", "lines": ["egret api_key=[redacted]"]},
            {"path": "~/Developer/gone.txt", "lines": ["egret goes"]},
            {"path": "~/Developer/old.txt", "lines": ["egret old text"]}])
        self.assertEqual(self.paths("hunter2222"), [])
        old.write_text("bittern new text\n")
        gone.unlink()
        put(self.dev / "new.txt", "egret added\n")
        self.index.refresh()
        self.assertEqual(self.paths("egret"), ["~/Developer/conf.txt", "~/Developer/new.txt"])
        self.assertEqual(self.paths("bittern"), ["~/Developer/old.txt"])
        self.assertEqual(self.index.db.execute("SELECT count(*) FROM f WHERE f MATCH 'egret'").fetchone(), (2,))
        self.assertLessEqual(notes_index.EVERY, 40)  # a look at the real tree takes seconds: under a minute in all
        # the shop's own notes show with no refresh at all: saved, changed and deleted
        with mock.patch.object(notes, "INDEX", self.index):
            mcp_bridge.TOOLS["memory_save"][0]({"name": "egret-pref", "fact": "Egret goes first.", "title": "Egret pref",
                                                 "description": "which bird goes first", "type": "feedback"})
            self.assertEqual(notes.search("egret pref")[0]["path"], f"{self.mem_shown}/egret-pref.md")
        flash = put(self.skill / "notes" / "flash.md", "egret flash\n")
        self.assertIn("~/.claude/skills/trevskills-screenprint/notes/flash.md", self.paths("egret"))
        flash.write_text("plain flash\n")
        self.assertNotIn("~/.claude/skills/trevskills-screenprint/notes/flash.md", self.paths("egret"))
        flash.unlink()
        self.assertEqual(self.paths("plain flash"), [])

    def test_notes_index_keeps_the_last_good_pass(self):
        for name in "abc":
            put(self.dev / f"{name}.txt", f"egret {name} one\n")
        mem = put(self.mem / "bird.md", "egret note one\n")
        self.index.refresh()
        before = [["egret note one"], ["egret a one"], ["egret b one"], ["egret c one"]]

        def lines():
            return [h["lines"] for h in self.indexed("egret")]
        self.assertEqual(lines(), before)
        (self.dev / "a.txt").write_text("egret a two\n")
        (self.dev / "b.txt").unlink()
        (self.dev / "c.txt").write_text("egret c two\n")
        seen, real = [], notes.redact

        def fails(text):
            seen.append(lines())  # a search in the middle of the pass, with a new text already sent
            if "c two" in text:
                raise ValueError("boom")
            return real(text)
        with mock.patch.object(notes, "redact", fails), self.assertRaises(ValueError):
            self.index.refresh()
        self.assertEqual(seen, [before, before])
        self.assertEqual(lines(), before)
        self.assertEqual(self.index.db.execute("SELECT count(*) FROM f WHERE f MATCH 'two'").fetchone(), (0,))
        self.index.refresh()
        after = [["egret note one"], ["egret a two"], ["egret c two"]]
        self.assertEqual(lines(), after)
        # a file that cannot be read keeps its last text, and is read again once it can be
        real_open = builtins.open

        def no_open(f, *a, **k):
            if str(f).endswith(("a.txt", "bird.md", "never.txt")):
                raise PermissionError(13, "no")
            return real_open(f, *a, **k)
        (self.dev / "a.txt").write_text("egret a three\n")
        mem.write_text("egret note two\n")
        put(self.dev / "never.txt", "egret never read\n")
        with mock.patch("builtins.open", no_open):
            self.index.refresh()
            self.assertEqual(lines(), after)
            self.assertEqual(self.paths("never"), ["~/Developer/never.txt"])  # found by its path
            self.index.refresh()
            self.assertEqual(lines(), after)
        self.index.refresh()
        self.assertEqual(lines()[1:], [["egret a three"], ["egret c two"], ["egret never read"]])
        with mock.patch("os.listdir", side_effect=PermissionError(1, "no")), self.assertRaises(PermissionError):
            self.index.refresh()  # macOS refusing ~/Developer is a failed pass, not an empty tree
        self.assertEqual(lines()[1:], [["egret a three"], ["egret c two"], ["egret never read"]])

    def test_notes_index_reads_a_shop_note_again_after_a_failed_read(self):
        """One failed read of a changed or a new shop note must not hide its text from the searches after it."""
        bird = put(self.mem / "bird.md", "egret note one\n")
        self.index.refresh()
        self.assertEqual([h["lines"] for h in self.indexed("egret")], [["egret note one"]])
        bird.write_text("egret note two\n")
        put(self.skill / "notes" / "flash.md", "egret flash\n")
        with mock.patch.object(notes, "scan_text", return_value=None):
            self.assertEqual([h["lines"] for h in self.indexed("egret")], [["egret note one"]])  # the last text stays
        self.assertEqual(self.indexed("egret"), [
            {"path": f"{self.mem_shown}/bird.md", "lines": ["egret note two"]},
            {"path": "~/.claude/skills/trevskills-screenprint/notes/flash.md", "lines": ["egret flash"]}])
        with mock.patch.object(notes, "scan_text", side_effect=AssertionError("read again")):  # unchanged: not read again
            self.assertEqual(len(self.indexed("egret")), 2)

    def test_notes_index_cold_start_reply(self):
        """Before the first pass is complete the reply holds the shop's notes and says the rest is being indexed."""
        put(self.mem / "bird.md", "egret note\n")
        put(self.skill / "notes" / "flash.md", "egret flash\n")
        put(self.dev / "a.txt", "egret text\n")
        search = mcp_bridge.TOOLS["notes_search"][0]
        with mock.patch.object(notes, "INDEX", self.index):
            walked = []
            with spied(walked, []):
                cold = search({"query": "egret"})
            self.assertNotIn(str(self.dev), walked)
            self.assertEqual([h["path"] for h in cold["found"]],
                             [f"{self.mem_shown}/bird.md", "~/.claude/skills/trevskills-screenprint/notes/flash.md"])
            self.assertIn("the rest of the files are still being indexed", cold["incomplete"])
            self.assertEqual(search({"query": "ostrich"})["found"], [])
            self.index.refresh()
            self.assertEqual([h["path"] for h in search({"query": "egret"})], [
                f"{self.mem_shown}/bird.md", "~/.claude/skills/trevskills-screenprint/notes/flash.md", "~/Developer/a.txt"])
            self.assertEqual(search({"query": "ostrich"}), "No note matches.")
        broken = notes_index.Index()  # the first pass fails: the files are searched directly, as without an index
        self.addCleanup(broken.db.close)
        with mock.patch.object(notes, "redact", side_effect=ValueError("boom")), self.assertRaises(ValueError):
            broken.refresh()
        with mock.patch.object(notes, "INDEX", broken):
            self.assertEqual(len(search({"query": "egret"})), 3)

    def test_notes_index_helper_process(self):
        """start() makes the index from the helper process, which ends with it; a dead helper is started again."""
        put(self.dev / "a.txt", "egret text\n")
        self.addCleanup(setattr, notes, "INDEX", None)
        with mock.patch.object(notes_index, "RETRY", 0.05):
            index = notes_index.start()
            self.addCleanup(index.stop)
            self.assertIs(notes.INDEX, index)
            self.assertTrue(index.ready.wait(60))
            self.assertEqual([h["path"] for h in notes.search("egret")], ["~/Developer/a.txt"])
            put(self.dev / "b.txt", "egret two\n")
            first = index.helper
            first.kill()
            deadline = time.monotonic() + 60
            while len(notes.search("egret")) < 2 and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual([h["path"] for h in notes.search("egret")], ["~/Developer/a.txt", "~/Developer/b.txt"])
            index.stop()
            self.assertIsNotNone(index.helper.wait(60))
        # a helper whose connector is gone ends by itself
        p = subprocess.Popen([sys.executable, notes_index.__file__, "--watch"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        self.addCleanup(p.kill)
        p.stdin.close()
        self.assertEqual(p.wait(60), 0)

    def test_notes_index_helper_says_a_failed_look(self):
        """A look that fails in the helper is a message, and the helper goes on."""
        out, looks = io.BytesIO(), []

        def frames(scanner):
            looks.append(1)
            yield ("doc", "~/Developer/a.txt", b"", "a")
            raise OSError("boom")
        with mock.patch.object(notes_index.Scanner, "frames", frames), \
                mock.patch.object(notes_index.select, "select", side_effect=[([], [], []), ([0], [], [])]):
            notes_index.watch(out, None)
        self.assertEqual(len(looks), 2)
        out.seek(0)
        with self.assertRaisesRegex(RuntimeError, "OSError: boom"):
            self.index.apply(notes_index.received(out))
        self.assertTrue(self.index.failed)
        self.assertEqual(self.index.db.execute("SELECT count(*) FROM f WHERE f MATCH 'a'").fetchone(), (0,))

    def test_notes_index_goes_on_after_a_failed_look(self):
        """The helper's failed look ends neither the helper nor the thread's reading of it."""
        text = zlib.compress(b"egret text")
        out = io.BytesIO(b"".join(pickle.dumps(f) for f in (
            ("failed", "OSError: boom"), ("doc", "~/Developer/a.txt", text, "egret text"), ("end", ["~/Developer/a.txt"]))))
        helper = mock.Mock(stdin=io.BytesIO(), stdout=out)
        err = io.StringIO()
        with mock.patch.object(notes_index.subprocess, "Popen", return_value=helper), contextlib.redirect_stderr(err), \
                self.assertRaises(EOFError):  # the made-up helper's end
            self.index.follow()
        self.assertEqual(self.indexed("egret"), [{"path": "~/Developer/a.txt", "lines": ["egret text"]}])
        self.assertIn("the notes index kept its last files: OSError: boom", err.getvalue())

    def test_notes_index_helper_ends_quietly_without_a_reader(self):
        read_end, write_end = os.pipe()
        os.close(read_end)
        p = subprocess.Popen([sys.executable, notes_index.__file__, "--watch"], stdin=subprocess.PIPE, stdout=write_end,
                             stderr=subprocess.PIPE)
        self.addCleanup(p.kill)
        os.close(write_end)
        self.assertEqual(p.communicate(timeout=60)[1], b"")
        self.assertEqual(p.returncode, 0)

    def test_notes_index_redacts_again_when_a_project_leaves_the_list(self):
        """The same unchanged file is shown as it is while its project is listed, and redacted once it is not."""
        put(self.acme / "README.md", "egret api_key=hunter2222\n")
        as_is = [{"path": "~/Developer/repos/acme/README.md", "lines": ["egret api_key=hunter2222"]}]
        registry = Path(os.environ["SCRUM_REGISTRY"])
        self.index.refresh()
        self.assertEqual(self.indexed("egret"), as_is)
        registry.write_text("[]")
        self.index.refresh()
        self.assertEqual(self.indexed("egret"), [{"path": "~/Developer/repos/acme/README.md", "lines": ["egret api_key=[redacted]"]}])
        registry.write_text(json.dumps([str(self.acme)]))
        self.index.refresh()
        self.assertEqual(self.indexed("egret"), as_is)
        registry.write_text("[]")
        with mock.patch.object(notes, "scan_text", return_value=None):  # not readable now: the unredacted text must go
            self.index.refresh()
        self.assertEqual(self.indexed("egret"), [])

    def test_notes_index_reads_only_texts_that_can_match(self):
        put(self.dev / "a.txt", "heron \u043f\u0442\u0438\u0446\u0430\n")
        put(self.dev / "b.txt", "nothing here\n")
        self.index.refresh()
        opened, real = [], notes_index.unpack
        with mock.patch.object(notes_index, "unpack", lambda doc: opened.append(doc.path) or real(doc)):
            self.assertEqual(self.paths("\u043f\u0442\u0438\u0446\u0430 heron"), ["~/Developer/a.txt"])
        self.assertEqual(set(opened), {"~/Developer/a.txt"})

    def test_notes_index_file_list_edges(self):
        old = self.dev / "repos" / "billmeez-deploy-old"
        put(old / "docs" / "copy.md", "wren copy\n")
        put(self.acme / "docs" / "billmeez-deploy-steps.md", "wren steps\n")
        put(self.acme / "docs" / "own.md", "wren own\n")
        link(self.acme / "docs" / "to-copy.md", old / "docs" / "copy.md")
        link(old / "docs" / "to-own.md", self.acme / "docs" / "own.md")
        os.mkfifo(self.dev / "wren-pipe.txt")
        put(self.dev / "wren-gone.txt", "wren gone\n")
        real = os.lstat

        def lstat(p, *a, **k):  # deleted between the listing and the look
            if str(p).endswith("wren-gone.txt"):
                raise FileNotFoundError(2, "gone")
            return real(p, *a, **k)
        for listed in ([old, self.acme], [self.acme, old]):  # a link is reached before or after its real file
            Path(os.environ["SCRUM_REGISTRY"]).write_text(json.dumps([str(p) for p in listed]))
            with self.subTest(listed[0].name), mock.patch.object(notes.os, "lstat", lstat):
                self.index.refresh()
                self.assertEqual(sorted(self.paths("wren")), ["~/Developer/repos/acme/docs/billmeez-deploy-steps.md",
                                                              "~/Developer/repos/acme/docs/own.md"])
        big = put(self.dev / "big.txt", "wren " * 200_000)
        self.assertEqual(notes.scan_text(big, True), "")
        self.assertEqual(notes.scan_text(put(self.dev / "bin.dat", "wren\0"), True), "")
        self.assertIsNone(notes_index.stamp(self.dev / "missing.txt"))
        a = Path("/a")
        self.assertEqual([notes.below(a, a), notes.below(a / "b", a), notes.below(Path("/ab"), a)], [True, True, False])
        # a root inside a hidden folder of another root does not make its own hidden place a listed one
        self.assertTrue(notes.hidden_or_skipped(a / ".h", [a, a / ".h"]))

    def test_notes_index_screenprint_skill_elsewhere(self):
        """The skill's folder outside ~/Developer, or in a blocked folder there: its notes show, its other files do not."""
        at = self.home / ".claude" / "skills" / "trevskills-screenprint"
        for real in (self.home / "elsewhere", self.dev / "exports" / "screenprint"):
            put(real / "SKILL.md", "egret skill\n")
            put(real / "check.py", "egret = 1\n")
            at.unlink()
            link(at, real)
            with self.subTest(real.name):
                self.assertEqual(self.index.shop_docs()[-1][:2], ("~/.claude/skills/trevskills-screenprint/SKILL.md", "egret skill"))

    def test_notes_search_cuts_long_lines_around_the_word(self):
        """Job 3537: a shown line is at most notes.LINE_MAX (500) characters, cut around its first query word, on both
        the index and the direct walk; a short line and a 500-character one come back whole."""
        left, right = "alpha " * 8300, " beta" * 9997  # 49,800 + 7 + 49,985 characters
        line = left + "kestrel" + right
        self.assertEqual(len(line), 99792)
        put(self.dev / "big" / "dump.md", line)
        at = line.index("kestrel")
        want = ["\u2026" + line[at - 250:at + 248] + "\u2026"]
        self.index.refresh()
        hits = self.indexed("kestrel")
        self.assertEqual(notes.search("kestrel"), hits)  # notes.INDEX is None here: the direct walk
        self.assertEqual([h["path"] for h in hits], ["~/Developer/big/dump.md"])
        for shown in hits[0]["lines"]:
            self.assertLessEqual(len(shown), 500)
            self.assertIn("kestrel", shown)
            self.assertTrue(shown.startswith("\u2026") and shown.endswith("\u2026"))
        self.assertEqual(hits[0]["lines"], want)
        self.assertEqual(len(want[0]), 500)
        self.assertEqual(want[0][251:258], "kestrel")  # the word starts near the middle

        # a matching line of exactly 500 characters comes back whole, on both paths
        exact = "osprey " + "x" * 493
        self.assertEqual(len(exact), 500)
        put(self.dev / "big" / "exact.md", exact + "\nshort osprey line\n")
        self.index.refresh()
        self.assertEqual(self.indexed("osprey"), [{"path": "~/Developer/big/exact.md", "lines": [exact, "short osprey line"]}])
        self.assertEqual(notes.search("osprey"), self.indexed("osprey"))

        # the word in the first or the last 250 characters: \u2026 only on the cut end
        head = "y" * 240 + " plover " + "z" * 99752
        tail = "z" * 99752 + " plover " + "y" * 240
        self.assertEqual(notes.clip(head, {"plover"}), "y" * 240 + " plover " + "z" * 251 + "\u2026")
        self.assertEqual(notes.clip(tail, {"plover"}), "\u2026" + "z" * 251 + " plover " + "y" * 240)
        put(self.dev / "big" / "tail.md", tail)
        self.index.refresh()
        self.assertEqual(self.indexed("plover"), [{"path": "~/Developer/big/tail.md", "lines": ["\u2026" + "z" * 251 + " plover " + "y" * 240]}])
        self.assertEqual(notes.search("plover"), self.indexed("plover"))
        self.assertEqual(notes.clip(exact, {"osprey"}), exact)

        # the first query word in the line is the one kept, matched as mcp_bridge.words splits and lowers it
        two = "q" * 1000 + " Kestrel_x " + "q" * 1000 + " wren " + "q" * 1000
        got = notes.clip(two, mcp_bridge.words("wren kestrel"))
        self.assertEqual(got, "\u2026" + "q" * 249 + " Kestrel_x " + "q" * 238 + "\u2026")

        # a non-BMP emoji counts as one character and is never split
        emoji = "\U0001F600" * 1000 + " kestrel " + "\U0001F600" * 1000
        got = notes.clip(emoji, {"kestrel"})
        self.assertEqual(got, "\u2026" + "\U0001F600" * 249 + " kestrel " + "\U0001F600" * 240 + "\u2026")

        # a word too long to start at the middle moves the window left so it is still whole
        wide = "q" * 1000 + " " + "k" * 300 + " " + "q" * 1000
        self.assertEqual(notes.clip(wide, {"k" * 300}), "\u2026" + "q" * 197 + " " + "k" * 300 + "\u2026")

        # a word over 500 characters, or no word of q: the first 499 characters and \u2026
        long_word = "a" * 600 + " " + "b" * 600
        self.assertEqual(notes.clip("c " * 300 + long_word, {"a" * 600}), ("c " * 300)[:499] + "\u2026")
        self.assertEqual(notes.clip(long_word, {"zebra"}), "a" * 499 + "\u2026")
        self.assertEqual(notes.clip("short line", {"zebra"}), "short line")

class NotesTimingTest(unittest.TestCase):
    """Job 3242: notes_timing.py on a made-up log."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "mcp-actions.log"

    def report(self, *records, since=1000):
        self.log.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = notes_timing.report(self.log, since)
        self.assertEqual(self.log.read_text().count("\n"), len(records))  # only read
        return code, out.getvalue().splitlines()

    def test_notes_timing_report_exit_codes(self):
        def call(t, ms, **more):
            return {"t": t, "tool": "read", "action": "notes_search", "outcome": "ok", "ms": ms, "chars": 5, **more}
        old = [call(10, 20000), call(20, 10000), call(999.9, 35500)]
        none_after = "notes_search after: 0 calls"
        before = "notes_search before: 3 calls, median 20.0 s, slowest 35.5 s"
        self.assertEqual(self.report(*old), (75, [before, none_after]))
        self.assertEqual(self.report(*old, call(1000, 500), call(2000, 2900)),
                         (0, [before, "notes_search after: 2 calls, median 1.7 s, slowest 2.9 s"]))
        self.assertEqual(self.report(*old, call(1000, 500), call(2000, 3000)),
                         (1, [before, "notes_search after: 2 calls, median 1.8 s, slowest 3.0 s"]))
        # other actions, and lines that are no such record, count for nothing and never raise
        self.assertEqual(self.report(*old, {**call(2000, 9000), "action": "notes_read"}, "{half a li", "", "[1]", "7", "null",
                                     "[" * 100_000, call("soon", 9000), call(2000, None), call(2000, True), call(None, 9000),
                                     {"action": "notes_search"}), (75, [before, none_after]))
        self.log.unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(notes_timing.report(self.log, 1000), 75)
        self.assertEqual(out.getvalue().splitlines(), ["notes_search before: 0 calls", none_after])
        # with no arguments: SCRUM_MCP_ACTIONS_LOG, split at this script's own change time
        self.log.write_text(json.dumps(call(1000, 20000)) + "\n" + json.dumps(call(9_999_999_999, 100)) + "\n")
        r = subprocess.run([sys.executable, notes_timing.__file__], capture_output=True, text=True, timeout=120,
                           env={**os.environ, "SCRUM_MCP_ACTIONS_LOG": str(self.log)})
        self.assertEqual((r.returncode, r.stdout.splitlines()), (0, [
            "notes_search before: 1 calls, median 20.0 s, slowest 20.0 s", "notes_search after: 1 calls, median 0.1 s, slowest 0.1 s"]))

    def test_notes_timing_bench_verdict_and_wait(self):
        self.assertEqual([notes_timing.verdict(2.9, 600), notes_timing.verdict(3.0, 100), notes_timing.verdict(1, 601)], [0, 1, 1])
        ready = [False]

        def bench(**limits):
            searches = []

            def at_once(queries):
                searches.append(1)
                index.ready.set() if ready[0] else None
                return [("a", 0.5, {"incomplete": "x", "found": []})]
            index = mock.Mock(ready=threading.Event(), docs={})
            with mock.patch.object(notes_index, "start", return_value=index), mock.patch.multiple(notes_timing, at_once=at_once, **limits), \
                    contextlib.redirect_stdout(io.StringIO()):
                return notes_timing.bench(), len(searches)
        self.assertEqual(bench(BUILD_WAIT=0), (1, 1))  # never built: said, not waited for
        ready[0] = True
        self.assertEqual(bench(BUILD_WAIT=1, MEMORY=10**6), (0, 3))  # built: cold once, then the two warm rounds


OLD_SEED = ('---\nname: voice-chat-handoff\ndescription: "where the last voice chat left off: open work, timers, drafts '
            'waiting on his yes and what was already sent"\nmetadata:\n  type: project\n---\n\n## Open\n\n## Timers\n\n'
            '## Drafts waiting on his yes\n\n## Already sent, never send again\n')  # a note made before job 3158


class HandoffStateBase(unittest.TestCase):
    """A made-up home with an empty memory folder and a temp SCRUM_REGISTRY (the printing flag sits beside it)."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        h = self.root / "home"
        self.mem = h / ".claude" / "projects" / enc(h / "Developer" / "home") / "memory"
        (h / "Developer" / "home").mkdir(parents=True)
        put(self.mem / "MEMORY.md", "")
        env = mock.patch.dict(os.environ, {"HOME": str(h), "SCRUM_REGISTRY": str(self.root / "projects.json")})
        env.start()
        self.addCleanup(env.stop)
        self.note = self.mem / "voice-chat-handoff.md"

    def timers(self, *lines):
        self.note.write_text(OLD_SEED.replace("## Timers\n", "## Timers\n" + "".join(f"- {ln}\n" for ln in lines)))


class PrintingModeTest(HandoffStateBase):
    def test_running_timer_line_turns_printing_on(self):
        for line in ("Person A (order 1): running since 6:08 PM 12-22", "Person A (order 1): RUNNING"):
            self.timers(line)
            self.assertIs(notes.printing_on(), True, line)

    def test_paused_stopped_or_part_word_line_is_off(self):
        for line in ("Person A (order 1): paused 6:08 PM 12-22", "Person A (order 1): running, paused 6:08 PM",
                     "Person A (order 1): stopped, was running", "Person A (order 1): overrunning the dryer"):
            self.timers(line)
            self.assertIs(notes.printing_on(), False, line)

    def test_running_line_outside_timers_is_off(self):
        self.note.write_text(OLD_SEED.replace("## Open\n", "## Open\n- dryer running\n"))
        self.assertIs(notes.printing_on(), False)

    def test_flag_on_and_cleared(self):
        self.timers()
        self.assertIs(notes.printing_on(), False)
        notes.printing_flag(True)
        self.assertIs(notes.printing_flag(), True)
        self.assertIs(notes.printing_on(), True)
        notes.printing_flag(False)
        self.assertIs(notes.printing_flag(), False)
        self.assertIs(notes.printing_on(), False)

    def test_empty_or_missing_note_is_off_and_not_made(self):
        self.assertIs(notes.printing_on(), False)
        self.assertFalse(self.note.exists())  # reading the mode never seeds the note
        self.note.write_text("")
        self.assertIs(notes.printing_on(), False)


class ParkedSectionTest(HandoffStateBase):
    def test_parked_section_heading(self):
        self.assertEqual(notes.HANDOFF_SECTIONS["parked"], "Parked while printing")

    def test_old_note_gets_heading_on_first_park_and_keeps_the_others(self):
        self.note.write_text(OLD_SEED)
        self.assertNotIn("## Parked while printing", self.note.read_text())
        notes.park("Email Person A (order 1) the proof")
        self.assertEqual(self.note.read_text(),
                         OLD_SEED + "\n## Parked while printing\n- Email Person A (order 1) the proof\n")
        self.assertEqual(notes.parked_items(), ["Email Person A (order 1) the proof"])

    def test_same_item_parked_twice_is_stored_once(self):
        self.note.write_text(OLD_SEED)
        for _ in range(2):
            notes.park("Call Person B (order 2) back")
        self.assertEqual(self.note.read_text().count("Call Person B (order 2) back"), 1)

    def test_long_parked_line_is_cut_at_a_word(self):
        self.note.write_text(OLD_SEED)
        words = "Ask Person A (order 1) about the " + "blue " * 60 + "proof"
        item = notes.park(words)
        self.assertLessEqual(len(item), notes.HANDOFF_LINE_MAX)
        self.assertTrue(item.endswith("blue\u2026"), item)
        self.assertEqual(notes.parked_items(), [item])

    def test_password_like_parked_item_is_refused(self):
        self.note.write_text(OLD_SEED)
        with self.assertRaisesRegex(mcp_bridge.ToolError, "password or key"):
            notes.park("log in with door password: tiger22")
        self.assertEqual(self.note.read_text(), OLD_SEED)

    def test_opening_text_unchanged_by_parked_items(self):
        self.note.write_text(OLD_SEED.replace("## Open\n", "## Open\n- Person A (order 1) proof\n"))
        with mock.patch.object(mcp_bridge, "waiting_line", return_value=""), \
                mock.patch.object(mcp_bridge, "orders_block", return_value="Open orders: none"):
            before = mcp_bridge.opening_text()
            for n in range(5):
                notes.park(f"Parked item {n} for Person C (order 3) " + "x" * 120)
            after = mcp_bridge.opening_text()
        self.assertEqual(after, before)
        head = after[:mcp_bridge.OPENING_KEEP].split("\n\nKnow this already.")[0]
        self.assertTrue(head.endswith("Open: Person A (order 1) proof\nWhole note: act action handoff."), head[-300:])
        self.assertNotIn("Parked item", after)


if __name__ == "__main__":
    unittest.main()
