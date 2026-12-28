import json, os, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"

JOBS = [
    {"key": "p/005-big", "project": "p", "id": "005-big", "title": "Big", "stage": "running",
     "children": ["006-a", "007-b", "008-c", "009-gone"]},
    {"key": "p/006-a", "project": "p", "id": "006-a", "ticket": "T1", "stage": "done"},
    {"key": "p/007-b", "project": "p", "id": "007-b", "ticket": "T2", "stage": "needs-human"},
    {"key": "p/008-c", "project": "p", "id": "008-c", "ticket": "T3", "stage": "waiting", "setup": "pending"},
    {"key": "p/011-run", "project": "p", "id": "011-run", "title": "Run all", "stage": "running", "children": ["012-x"]},
    {"key": "p/012-x", "project": "p", "id": "012-x", "stage": "build"},
]


def run(expr, tz=None):
    """Evaluate expr in node over dashboard.html's esc and its job-modal helpers, with JOBS as the board."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    esc = "\n".join(l for l in text.splitlines() if l.startswith(("const esc = ", "const when = ")))
    helpers = text[text.index("const setupWait = "):text.index("function bigboyLines(")] \
        + text[text.index("const abortForm = "):text.index("// A stop's issue in plain words")]
    script = f"{esc}\nlet jobs = {json.dumps(JOBS)};\n{helpers}\nconsole.log(JSON.stringify({expr}));"
    env = {**os.environ, "TZ": tz} if tz else None
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, env=env).stdout)


class JobModal(unittest.TestCase):
    def test_runs_by_key_prefers_non_discuss(self):
        text = DASHBOARD.read_text()
        line = next(l for l in text.splitlines() if l.startswith("const runsByKey = "))
        d = {"project": "p", "id": "1", "action": "discuss"}
        r = {"project": "p", "id": "1", "action": "rework"}
        o = {"project": "p", "id": "2", "action": "discuss"}

        def go(lst):
            return json.loads(subprocess.run([shutil.which("node") or "node", "-e", f"{line}\nconsole.log(JSON.stringify(runsByKey({json.dumps(lst)})))"],
                                             capture_output=True, text=True, check=True).stdout)
        if not shutil.which("node"):
            self.skipTest("node not on PATH")
        self.assertEqual(go([d, r]), {"p/1": r})
        self.assertEqual(go([r, d]), {"p/1": r})
        self.assertEqual(go([d]), {"p/1": d})
        self.assertEqual(go([r, o]), {"p/1": r, "p/2": o})
        self.assertEqual(go([]), {})
        self.assertIn("runs = runsByKey(runList);", text)
        self.assertNotIn("runs = Object.fromEntries", text)

    def test_show_writes_loading_before_fetch(self):
        text = DASHBOARD.read_text()
        body = text[text.index("async function show(job, file)"):text.index("function open(job)")]
        loading = body.index('$("doc").innerHTML = \'<p class="empty">Loading…</p>\';')
        self.assertLess(loading, body.index("await fetch("))

    def test_modal_header_shows_job_id(self):
        self.assertEqual(run('jobTitle({id: "005-big", title: "Big <b>"})'),
                         '<span class="id">005-big</span> Big &lt;b&gt;')
        self.assertEqual(run('jobTitle({id: "005-big"})'), '<span class="id">005-big</span> 005-big')
        text = DASHBOARD.read_text()
        self.assertIn('$("viewerTitle").innerHTML = jobTitle(job);', text[text.index("function open(job)"):])

    def test_parent_modal_lists_children(self):
        html = run("childLinks(jobs[0])")
        rows = re.findall(r'<form data-act="goto" data-key="([^"]+)"><button class="btn tall kid( human)?" type="submit">(.*?)</button></form>', html)
        self.assertEqual(rows, [
            ("p/007-b", " human", 'T2 <span class="id">007-b</span> needs-human'),
            ("p/008-c", " human", 'T3 <span class="id">008-c</span> waiting'),
            ("p/006-a", "", 'T1 <span class="id">006-a</span> done'),
        ])
        self.assertTrue(html.endswith('<p class="note kid"><span class="id">009-gone</span> —</p></div>'), html)  # finished group, last
        self.assertNotIn("data-kids-more", html)
        seven = run('(jobs.push(...[1,2,3,4,5,6,7].map(n => ({key: `p/1${n}-k`, project: "p", id: `1${n}-k`, stage: "build"}))),'
                    ' childLinks({key: "p/010-seven", project: "p", children: [1,2,3,4,5,6,7].map(n => `1${n}-k`)}))')
        self.assertEqual(len(re.findall(r'<form data-act="goto"', seven)), 5)
        self.assertIn('data-key="p/15-k"', seven)
        self.assertNotIn('data-key="p/16-k"', seven)
        self.assertTrue(seven.endswith('<button class="btn tall more" type="button" data-kids-more="p/010-seven">Load more</button></div>'), seven)
        self.assertNotIn('data-key="p/009-gone"', html)
        self.assertIn('Child <span class="id">012-x</span> build', run("childLinks(jobs[4])"))
        self.assertEqual(run("childLinks(jobs[1])"), "")
        text = DASHBOARD.read_text()
        body = text[text.index("function renderActions(job)"):text.index('$("actions").addEventListener("submit"')]
        self.assertEqual(body.count("kids +"), 3)  # every branch: run alive, not needs-human, needs-human

    def test_waiting_note_filters_live_children(self):
        reason = "waiting on you in: 006-a, 007-b, 008-c, 009-gone"
        self.assertEqual(run(f'waitingOn({{...jobs[0], reason: "{reason}"}})'), ["007-b", "008-c"])
        self.assertEqual(run(f'waitingOn({{...jobs[0], stage: "needs-human", reason: "{reason}"}})'), [])
        self.assertEqual(run('waitingOn({...jobs[0], reason: "waiting on you in: 006-a"})'), [])
        self.assertEqual(run('waitingOn({...jobs[0], reason: null})'), [])
        self.assertEqual(run(f'waitingNote({{...jobs[0], reason: "{reason}"}}, "meta")'),
                         '<span class="meta">Waiting on you in: 007-b, 008-c</span>')
        self.assertEqual(run('waitingNote({...jobs[0], reason: null}, "meta")'), "")

    def test_pause_and_play_buttons_render(self):
        pause = '<form data-act="pause"><button class="btn tall" type="submit">Pause</button></form>'
        for stage in ("spec", "build", "check", "review", "approve", "merging", "deploying", "plan", "running"):
            self.assertEqual(run(f'pauseForm({{stage: "{stage}"}})'), pause, stage)
        for stage in ("waiting", "needs-human", "done", "aborted"):
            self.assertEqual(run(f'pauseForm({{stage: "{stage}"}})'), "", stage)
        resume = '<form data-act="resume"><button class="btn primary tall" type="submit">{}</button></form>'
        self.assertEqual(run('resumeForm({reason: "stalled in build: paused by Trevor. Fix: click Play."})'), resume.format("Play"))
        self.assertEqual(run('resumeForm({reason: "stalled in check: no board update for 30 min. Fix: click Resume."})'),
                         resume.format("Resume"))
        self.assertEqual(run('resumeForm({reason: "blocked: x. Fix: y"})'), "")
        text = DASHBOARD.read_text()
        body = text[text.index("function renderActions(job)"):text.index('$("actions").addEventListener("submit"')]
        self.assertEqual(body.count("pauseForm(job) + moreMenu(job)"), 2)  # run alive, and no run
        self.assertIn("resumeForm(job)", body)
        self.assertIn("|stalled)/.test(reason)", body)  # Approve stays hidden for a paused (stalled) job
        submit = text[text.index('$("actions").addEventListener("submit"'):]
        self.assertIn('act === "resume" ? {manual: true, cooldown_bypass: true}\n      : act === "pause" || act === "setup-done" ? {}', submit)

    def actions_html(self, job, runs=None):
        """renderActions(job) evaluated in node with a stub #actions element; returns the HTML it wrote."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = "\n".join(l for l in text.splitlines() if l.startswith(("const esc = ", "const when = ")))
        helpers = text[text.index("const paused = "):text.index("function bigboyLines(")] \
            + text[text.index("const abortForm = "):text.index('$("actions").addEventListener("submit"')]
        script = (f"{esc}\nconst enc = encodeURIComponent;\nlet runs = {json.dumps(runs or {})};\nlet jobs = {json.dumps(JOBS)};\n"
                  "const el = {innerHTML: ''};\nconst $ = id => el;\n"
                  f"{helpers}\nrenderActions({json.dumps(job)});\nconsole.log(JSON.stringify(el.innerHTML));")
        return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)

    def test_off_track_parent_shows_send_back(self):
        parent = {"key": "p/005-big", "project": "p", "id": "005-big", "title": "Big", "stage": "needs-human",
                  "children": ["006-a", "007-b"]}
        off = self.actions_html({**parent, "reason": "bigboy off track: x. Fix: read the latest track file, then click "
                                 "Resume to carry on with the plan or Send back with your decision to replan."})
        self.assertIn('<form data-act="rework"><textarea name="feedback"', off)
        self.assertIn('Send back to builder</button>', off)
        self.assertIn('<form data-act="resume"><button class="btn primary tall" type="submit">Resume</button></form>', off)
        blocked = self.actions_html({**parent, "reason": "bigboy blocked: y. Fix: click Resume to skip the children "
                                     "that depend on them and run the final review."})
        self.assertNotIn('data-act="rework"', blocked)
        self.assertNotIn('Send back to builder', blocked)
        self.assertIn('<form data-act="resume"><button class="btn primary tall" type="submit">Resume</button></form>', blocked)

    def test_no_terminal_or_ask_button(self):
        text = DASHBOARD.read_text()
        for gone in ('data-act="terminal"', 'data-act="ask"', "openTerminal", "askClaude", "termForm", "askForm",
                     "Open terminal", "Ask Claude"):
            self.assertNotIn(gone, text, gone)

    def test_stale_uses_newest_activity(self):
        # 2026-01-01T00:00:00Z is 1767225600 s
        self.assertEqual(run('staleAt({updatedAt: "2026-01-01T00:00:00Z", activity: {at: 1767229200}})'), 1767229200000)
        self.assertEqual(run('staleAt({updatedAt: "2026-01-01T00:00:00Z", activity: {at: 1767222000}})'), 1767225600000)
        self.assertEqual(run('staleAt({updatedAt: "2026-01-01T00:00:00Z", activity: null})'), 1767225600000)
        text = DASHBOARD.read_text()
        card = text[text.index("function card(job)"):text.index("function render(")]
        self.assertIn("Date.now() - staleAt(job) > STALE_MS", card)
        self.assertNotIn("Date.parse(job.updatedAt)", card)

    # --- closed questions (board.py ask): option buttons ---
    ASKED = {"key": "p/020-q", "project": "p", "id": "020-q", "title": "Asked", "stage": "needs-human", "worktree": "/w",
             "reason": "review: CHANGES after 3 rounds. Fix: pick one.", "updatedAt": "2026-01-01T00:00:00Z"}
    OPTIONS = [{"key": "c", "label": "Drop <it>", "command": "abort 020-q"},
               {"key": "a", "label": "Ship it", "command": "approve 020-q"},
               {"key": "b", "label": "Redo", "command": 'rework 020-q "again"'}]
    TODAY_ACTIONS = (
        '<div class="stop" role="status"\n    data-agent-hint="This job stopped and needs Trevor. The first line is the agent\'s question in full, '
        'or what went wrong; then either the exact fix or the buttons for the ways forward, the recommended one first.">\n    <b>Waiting on you</b>'
        '<p>CHANGES after 3 rounds.</p><p>Pick one.</p></div><form data-act="approve">\n      \n      <button class="btn primary" type="submit">Approve &amp; merge</button>'
        '</form><form data-act="rework"><textarea name="feedback" required maxlength="2000" placeholder="What should the '
        'builder change?" aria-label="Feedback for the builder" data-agent-hint="Drop or paste images here: each uploads '
        'to scrum/attachments/ and adds a [screenshot: path] token to the text."></textarea>\n      <button class="btn" type="submit" '
        'data-act="discuss" formnovalidate data-agent-hint="Opens an interactive Claude session in a new Terminal window '
        'that explains why the job stopped and what a rework can or cannot fix, then runs the approve or rework you agree '
        'on.">Discuss first</button>\n      <button class="btn" type="submit">Send back to builder</button></form>'
        '<details class="more" data-key="p/020-q"><summary>More</summary><form data-act="abort">\n    <label hidden><input type="checkbox" '
        'name="requeue"> Put back in backlog</label>\n    <button class="btn danger-outline" type="submit">Abort job</button>'
        '</form></details><p class="error" role="alert"></p>')
    TODAY_CARD = (
        '<button class="card human approve" data-key="p/020-q">\n    <span class="tag" data-project="p" style="--h:330">p</span><span class="lanechip">'
        'standard</span><span class="id">020-q</span><span class="title">Asked</span>\n    \n    \n    \n    \n    <span '
        'class="bar human" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="10" aria-label="Estimated '
        'progress" title="~10% (estimate)"><span style="width:10%"></span></span>\n    \n    <span class="status">Waiting on '
        'you: CHANGES after 3 rounds.</span>\n    \n    \n    \n    \n    <span class="meta">T</span>\n  </button>')

    def card_js(self, tail):
        """Run tail in node over dashboard.html's top-level helpers, stopBox, card and answer(), with $, post and poll
        stubbed: post calls land in `posted`, poll calls in `polls`. Prints what tail logs."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        src = (text[text.index("const STAGES = "):text.index("function roadmapLookup(")]
               + text[text.index("// A stop's issue in plain words"):text.index("function renderActions(")]
               + text[text.index("function card(job)"):text.index("function render(")]
               + text[text.index("// Redraws only the open modal's stop box"):text.index("// answer() end")])
        src = src.replace("const $ = id => document.getElementById(id);", "const $ = id => stub;") \
            .replace("const post = (url, body, opts = {}) =>", "const realPost = (url, body, opts = {}) =>")
        script = ("const window = {}, document = {activeElement: null};\nconst stub = {open: false, dataset: {}, "
                  "querySelector: () => null, querySelectorAll: () => []};\nDate.prototype.toLocaleTimeString = () => 'T';\n"
                  "const posted = [], polls = [];\nlet postFails = null;\n"
                  "const post = async (url, body) => { posted.push([url, body]); if (postFails) throw new Error(postFails); return {}; };\n"
                  "const poll = async () => { polls.push(1); };\nconst renderActions = () => {};\n"
                  f"{src}\n(async () => {{ {tail} }})();")
        return [json.loads(l) for l in subprocess.run([node, "-e", script], capture_output=True, text=True,
                                                      check=True).stdout.splitlines()]

    def test_card_stalled_badge(self):
        old = "new Date(Date.now() - 2 * 3600 * 1000).toISOString()"
        base = '{key: "p/030-h", project: "p", id: "030-h", title: "Held", stage: "build", reason: null'
        extras = [", limitResetAt: 1700000000, nextRetryAt: 1800000000", ', stalled: true, reason: "stalled: no live session."',
                  "", ', stage: "needs-human", reason: "CHANGES after 3 rounds.", limitResetAt: 1800000000']
        [held, stalled, plain, human, stamp] = self.card_js(
            f"for (const extra of {json.dumps(extras)})"
            f" console.log(JSON.stringify(card(eval(`({base}, updatedAt: {old}${{extra}}}})`))));"
            " console.log(JSON.stringify(when(1800000000)));")
        self.assertRegex(stamp, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        badges = lambda html: re.findall(r'<span class="badge"[^>]*>([^<]*)</span>', html)
        self.assertEqual(badges(held), [f"stalled · retry {stamp}"])
        self.assertEqual(badges(stalled), ["stalled"])
        for html in (held, stalled):
            self.assertRegex(html, r'<span class="badge" data-agent-hint="[^"]+">stalled')
            self.assertNotIn("human", re.match(r'<button class="([^"]*)"', html).group(1).split())
            self.assertIn('<span class="bar" role="progressbar"', html)  # keeps its progress bar, not red
            self.assertNotIn("stale since", html)
        self.assertIn("stale since", plain)  # the same 2-hour-old card without the stall is stale
        self.assertEqual(badges(human), [])  # a needs-human ask gets no stalled badge
        for html in (held, stalled, plain, human):
            self.assertNotIn("waiting for reset", html)
        text = DASHBOARD.read_text()
        self.assertNotIn("waiting for reset", text)
        self.assertIn("Date.now() - staleAt(job) > STALE_MS", text[text.index("function card(job)"):text.index("function render(")])

    def test_no_options_unchanged(self):
        for extra in ({}, {"options": []}):
            with self.subTest(extra=extra):
                self.assertEqual(self.actions_html({**self.ASKED, **extra}), self.TODAY_ACTIONS)
                self.assertEqual(self.card_js(f"console.log(JSON.stringify(card({json.dumps({**self.ASKED, **extra})})));"),
                                 [self.TODAY_CARD])

    def test_options_replace_needs_human_row(self):
        html = self.actions_html({**self.ASKED, "question": "Which way?", "options": self.OPTIONS,
                                  "reason": "CHANGES after 3 rounds."})
        self.assertIn('<b>Waiting on you</b><p>Which way?</p>', html)
        self.assertEqual(re.findall(r'<button class="btn tall" type="button" data-answer="(\w)">([^<]*)</button>', html),
                         [("a", "Ship it"), ("b", "Redo"), ("c", "Drop &lt;it&gt;")])
        for gone in ('data-act="resume"', 'data-act="approve"', "Discuss first", "Send back to builder"):
            self.assertNotIn(gone, html)
        self.assertIn(">Abort job</button></form></details>", html)  # Abort stays, in the More menu
        no_question = self.actions_html({**self.ASKED, "tty": "ttys001", "options": self.OPTIONS})
        self.assertIn('<b>Waiting on you</b><p>CHANGES after 3 rounds.</p><div class="acts">', no_question)  # no question: the issue

    def test_stop_box_shows_stop_title(self):
        asked = {**self.ASKED, "question": "Which way?", "options": self.OPTIONS}
        html = self.actions_html({**asked, "stopTitle": "MERGE_CONFLICT"})
        self.assertIn('<b>MERGE CONFLICT</b><p>Which way?</p>', html)
        self.assertNotIn("Waiting on you", html)
        self.assertIn('<b>&lt;X&gt; Y</b><p>Which way?</p>', self.actions_html({**asked, "stopTitle": "<X>_Y"}))
        for extra in ({}, {"stopTitle": ""}, {"stopTitle": None}):  # old jobs and cloud-sync parks
            with self.subTest(extra=extra):
                self.assertIn('<b>Waiting on you</b><p>Which way?</p>', self.actions_html({**asked, **extra}))
        prompt = self.actions_html({**self.ASKED, "stage": "build", "waiting": "Allow Bash?", "stopTitle": "MERGE_CONFLICT"})
        self.assertIn("<b>Waiting on you</b><p>Allow Bash?</p><p>Answer it in the job's terminal.</p>", prompt)

    def test_card_shows_stop_title_badge(self):
        job = {**self.ASKED, "question": "Which way?", "options": self.OPTIONS}
        cases = [{"stopTitle": "MERGE_CONFLICT"}, {}, {"stopTitle": "MERGE_CONFLICT", "play_queued": True},
                 {"stopTitle": "MERGE_CONFLICT", "reason": "stalled in build: died"},
                 {"stopTitle": "MERGE_CONFLICT", "stage": "build"}, {"stopTitle": "<b>_X"}]
        htmls = self.card_js(f"for (const extra of {json.dumps(cases)})"
                             f" console.log(JSON.stringify(card({{...{json.dumps(job)}, ...extra}})));"
                             f" runs['p/020-q'] = {{alive: true, action: 'approve'}};"
                             f" console.log(JSON.stringify(card({{...{json.dumps(job)}, stopTitle: 'MERGE_CONFLICT'}})));")
        titled, plain, queued, stalled, building, hostile, answering = htmls
        self.assertIn('<span class="title">Asked</span><span class="badge">MERGE CONFLICT</span>', titled)
        for html in (plain, queued, stalled, building, answering):
            self.assertNotIn("MERGE CONFLICT", html)
        self.assertIn('<span class="badge">&lt;b&gt; X</span>', hostile)

    def test_card_has_status_not_option_buttons(self):
        job = {**self.ASKED, "question": "Which way?", "options": self.OPTIONS}
        [html] = self.card_js(f"console.log(JSON.stringify(card({json.dumps(job)})));")
        self.assertTrue(html.startswith('<button class="card human approve" data-key="p/020-q">'), html)
        self.assertTrue(html.endswith("</button>"), html)
        self.assertNotIn("data-answer", html)  # Trevor answers in the modal
        self.assertIn('<span class="status">Waiting on you: Which way?</span>', html)
        self.assertNotIn("CHANGES after 3 rounds", html)  # the question replaces the reason
        text = DASHBOARD.read_text()
        board = text[text.index('$("board").addEventListener("click"'):text.index('$("tabs").addEventListener("click"')]
        self.assertNotIn("data-answer", board)
        self.assertNotIn("div.card", board)
        new = text[text.index("const answerState = "):text.index("function renderActions(")] \
            + text[text.index("// Redraws only the open modal's stop box"):text.index("// answer() end")]
        self.assertIsNone(re.search(r"[^.\w](window\.)?(confirm|alert)\(", new))

    # --- needs-human: running line, outcome, feedback warning, Sent back list ---
    def test_running_line_shows_action_and_since(self):
        # 1767284460 s is 2026-01-01T16:21:00Z
        self.assertEqual(run('runLine({action: "rework", started: 1767284460, alive: true})', tz="UTC"),
                         "Rework running since 4:21 PM")
        self.assertEqual(run('runLine({action: "discuss", started: 1767229260.5, alive: true})', tz="UTC"),
                         "Discuss running since 1:01 AM")
        alive = {"rework": {"action": "rework", "started": 1767284460, "alive": True, "log": "runs/r.log"}}
        card = self.card_js(f"runs = {json.dumps({'p/020-q': alive['rework']})};"
                            f"console.log(JSON.stringify(card({json.dumps(self.ASKED)})));")[0]
        self.assertRegex(card, r'<span class="running">Rework running since \d{1,2}:21 [AP]M</span>')
        self.assertNotIn("running…", card)
        modal = self.actions_html(self.ASKED, runs={"p/020-q": alive["rework"]})
        self.assertRegex(modal, r'<p class="running">Rework running since \d{1,2}:21 [AP]M · <a href="p/p/runs/r.log"')
        discuss = self.actions_html(self.ASKED, runs={"p/020-q": {"action": "discuss", "started": 1767284460,
                                                                  "alive": True, "log": None}})
        self.assertRegex(discuss, r'<p class="running">Discuss running since \d{1,2}:21 [AP]M</p>')
        self.assertIn("Approve &amp; merge</button>", discuss)  # a Discuss session keeps the needs-human buttons
        self.assertNotIn("running…", DASHBOARD.read_text())

    def test_outcome_line_above_reason(self):
        line = "Approve refused at 4:21 PM: <b>budget</b>. Nothing changed."
        job = {**self.ASKED, "outcome": line}
        card = self.card_js(f"console.log(JSON.stringify(card({json.dumps(job)})));")[0]
        self.assertIn('<span class="meta" role="status">Approve refused at 4:21 PM: &lt;b&gt;budget&lt;/b&gt;. Nothing changed.'
                      '</span>\n    <span class="status">Waiting on you: CHANGES after 3 rounds.</span>', card)  # nothing between
        modal = self.actions_html(job)
        self.assertTrue(modal.startswith('<p class="note" role="status">Approve refused at 4:21 PM: &lt;b&gt;budget&lt;/b&gt;. '
                                         'Nothing changed.</p><div class="stop" role="status"'), modal)
        for other in ({**self.ASKED, "outcome": None}, {**self.ASKED, "stage": "build", "outcome": line}):
            self.assertNotIn("Nothing changed", self.actions_html(other))
            other_card = self.card_js(f"console.log(JSON.stringify(card({json.dumps(other)})));")[0]
            self.assertNotIn("Nothing changed", other_card)
            self.assertNotIn("undefined", other_card)
        self.assertEqual(self.actions_html({**self.ASKED, "outcome": None}), self.TODAY_ACTIONS)

    def test_approve_warns_when_feedback_typed(self):
        warn = '<span class="error" role="alert">You typed feedback. Send it back instead?</span>'
        self.assertEqual(run('feedbackWarning("please fix the copy")'), warn)
        for empty in ('""', '"  \\n\\t "', "undefined"):
            self.assertEqual(run(f"feedbackWarning({empty})"), "", empty)
        text = DASHBOARD.read_text()
        submit = text[text.index('$("actions").addEventListener("submit"'):]
        armed = submit[submit.index('if (act === "approve" && !form.dataset.armed)'):submit.index('if (act === "abort"')]
        self.assertIn('btn.textContent = "Confirm: merge into main";', armed)
        self.assertIn("""feedbackWarning($("actions").querySelector('textarea[name="feedback"]')?.value)""", armed)

    def test_rework_entries_parse_and_render(self):
        md = "# Rework\nintro\n## 2026-01-01T16:21:00Z\nFirst <try>\nsecond line\n\n## not a date\nSecond\n## 2026-01-02T09:05:00Z\nThird\n"
        self.assertEqual(run(f"reworkEntries({json.dumps(md)})"), [
            {"at": "2026-01-02T09:05:00Z", "text": "Third"},
            {"at": "not a date", "text": "Second"},
            {"at": "2026-01-01T16:21:00Z", "text": "First <try>\nsecond line"}])
        self.assertEqual(run('reworkEntries("")'), [])
        self.assertEqual(run('reworkEntries("just text, no headings")'), [])
        job = {**self.ASKED, "files": ["spec.md", "rework.md"]}
        html = run(f"(reworkMd[{json.dumps(job['key'])}] = {json.dumps(md)}, reworkList({json.dumps(job)}))", tz="UTC")
        self.assertEqual(html, '<div class="sentback"><h3>Sent back</h3><ul>'
                               '<li><span class="note">2026-01-02 09:05</span> Third</li>'
                               '<li><span class="note">not a date</span> Second</li>'
                               '<li><span class="note">2026-01-01 16:21</span> First &lt;try&gt;\nsecond line</li></ul></div>')
        self.assertNotIn("Invalid Date", html)
        self.assertEqual(run(f"(reworkMd[{json.dumps(job['key'])}] = '', reworkList({json.dumps(job)}))"),
                         '<div class="sentback"></div>')
        self.assertEqual(run(f"reworkList({json.dumps(self.ASKED)})"), "")  # no rework.md in files
        self.assertEqual(run(f"reworkList({json.dumps({**job, 'stage': 'build'})})"), "")
        self.assertIn('<div class="sentback"></div><details class="more" data-key=', self.actions_html(job))

if __name__ == "__main__":
    unittest.main()
