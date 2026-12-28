"""The job modal's one stop box (A/B/C buttons, recommended first, a note on rework), the More menu, the plain status
line on cards and in the modal, refused POSTs that survive a poll re-render, and the file tab URL."""
import json, re, shutil, subprocess, unittest

from test_dashboard_job_modal import DASHBOARD

HARNESS = """
const window = {}, document = {activeElement: null};
const handlers = {}, posted = [], fetched = [];
let postFails = null, stopHtml = null, noteValue = null;
const errP = {textContent: ""};
const els = {
  viewer: {open: true, dataset: {key: "p/020-q"}},
  viewerStatus: {textContent: ""},
  doc: {innerHTML: ""},
  tabs: {querySelectorAll: () => []},
  actions: {innerHTML: "", addEventListener: (ev, fn) => { handlers[ev] = fn; },
    querySelector: s => s === ".stop" ? {set outerHTML(v) { stopHtml = v; }, contains: () => false}
      : s === ":scope > .error" ? errP : s.includes("textarea") && noteValue !== null ? {value: noteValue, disabled: false, focus() {}} : null,
    querySelectorAll: () => []},
};
const $ = id => els[id];
const enc = encodeURIComponent;
let postWait = null;
const post = async (url, body) => { posted.push([url, body]); await postWait; if (postFails) throw new Error(postFails); return {}; };
const poll = async () => {};
const open = () => {};
const fetch = async url => { fetched.push(url); return {ok: true, text: async () => "# hi"}; };
let runs = {}, jobs = [];
"""


def js(tail, stubs=""):
    """Run tail (async) in node over dashboard.html's job-modal code with $, post, poll and fetch stubbed. Returns the
    JSON values tail prints with out(...)."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    esc = "\n".join(l for l in text.splitlines() if l.startswith(("const esc = ", "const when = ")))
    src = (text[text.index("const paused = "):text.index("function bigboyLines(")]
           + text[text.index("async function show(job, file)"):text.index("function open(job)")]
           + text[text.index("// Abort works on any unfinished job"):text.index("const blProject = ")])
    script = f"{esc}\n{HARNESS}\n{stubs}{src}\nconst out = v => console.log(JSON.stringify(v));\n(async () => {{ {tail} }})();"
    res = subprocess.run([node, "-e", script], capture_output=True, text=True)
    if res.returncode:
        raise AssertionError(res.stderr)
    return [json.loads(l) for l in res.stdout.splitlines()]


ASKED = {"key": "p/020-q", "project": "p", "id": "020-q", "title": "Asked", "stage": "needs-human", "worktree": "/w",
         "reason": "Hard stop: schema — The migration drops a column. Fix: read spec.md, then pick one.",
         "updatedAt": "2026-01-01T00:00:00Z"}
OPTIONS = [{"key": "c", "label": "Drop it", "command": "abort 020-q"},
           {"key": "a", "label": "Ship it", "command": "approve 020-q"},
           {"key": "b", "label": "Redo", "command": 'rework 020-q "again"'}]
ANSWER = "api/p/p/jobs/020-q/answer"


def answers(html):
    return re.findall(r'data-answer="(\w)"', html)


class StopBox(unittest.TestCase):
    def test_running_session_replaces_stop_box(self):
        text = DASHBOARD.read_text()
        card = text[text.index("function card(job)"):text.index("function render(")]
        stubs = ('const tag = () => "", laneLabel = () => "", bigboyLines = () => "", roundRow = () => "", routeTags = () => "",'
                 ' progress = () => null, ago = () => "", STALE_MS = 1, routes = {}, GROUPED = {}, colOf = () => "";\n')
        started = 1767268860
        tail = (card + """
          const job = {...JOB, options: OPTS}, at = STARTED;
          const view = run => { runs = run ? {[job.key]: run} : {}; renderActions(job);
            const c = card(job); return {box: stopBox(job), actions: els.actions.innerHTML, status: statusLine(job), human: /class="card human approve"/.test(c),
              running: (c.match(/<span class="running">/g) || []).length}; };
          out([view({alive: true, action: "answer", started: at}), view({alive: true, action: "rework", started: at}), view({alive: true, action: "discuss", started: at}),
            view(null), view({alive: false, action: "answer", started: at, exit: 0})]);""").replace("JOB", json.dumps(ASKED)).replace("OPTS", json.dumps(OPTIONS)).replace("STARTED", str(started))
        res = js(tail, stubs=stubs)
        answer, rework, discuss, none, ended = res[0]
        for r, word in ((answer, "Answer"), (rework, "Rework")):
            self.assertEqual(r["box"], "")
            self.assertRegex(r["status"], rf"^{word} running since \d")
            self.assertIn('<p class="running">' + r["status"], r["actions"])
            self.assertNotIn("Waiting on you", r["actions"])
            self.assertTrue(r["human"])
            self.assertEqual(r["running"], 1)
        for r in (discuss, none, ended):
            self.assertIn("Waiting on you", r["box"])
            self.assertEqual(len(re.findall(r'data-answer="', r["box"])), 3)
            self.assertEqual(r["status"], "Waiting on you: The migration drops a column.")
            self.assertTrue(r["human"])
        self.assertNotIn("disabled", ended["box"])

    def test_stop_box_single_reason(self):
        text = DASHBOARD.read_text()
        for gone in ("waitingBanner", "optionsRow", "Click Discuss first.", "const splitReason"):
            self.assertNotIn(gone, text, gone)
        for job in ({**ASKED}, {**ASKED, "options": OPTIONS}):
            with self.subTest(options="options" in job):
                html, = js(f"jobs = [{json.dumps(job)}]; renderActions(jobs[0]); out(els.actions.innerHTML);")
                self.assertEqual(html.count('class="stop"'), 1, html)
                self.assertEqual(html.count("The migration drops a column."), 1, html)
                self.assertNotIn("Hard stop", html)
                self.assertIn("<p>The migration drops a column.</p>", html)
                # Without options the fix stays as the second line; with options the buttons are the way forward.
                self.assertEqual("<p>Read spec.md, then pick one.</p>" in html, "options" not in job, html)
        got = js('out(["Hard stop: schema — The migration drops a column.", "blocked: needs /Users/t/repo/scrum/x.md fixed. Fix: y",'
                 ' "stalled in build: no board update for 30 min. Fix: click Resume.", "Which way do we go?", "", null]'
                 '.map(stopIssue));')
        self.assertEqual(got[0], ["The migration drops a column.", "needs x.md fixed.", "no board update for 30 min.",
                                  "Which way do we go?", "No reason recorded.", "No reason recorded."])
        question, = js(f'jobs = [{json.dumps({**ASKED, "question": "Keep the column?", "options": OPTIONS})}]; out(stopBox(jobs[0]));')
        self.assertIn("<p>Keep the column?</p>", question)
        self.assertNotIn("drops a column", question)
        # The agent's question shows verbatim: no prefix cut, no path stripping ("T1/T2" stays, "and/or" stays).
        verbatim, = js(f'jobs = [{json.dumps({**ASKED, "question": "Merge T1/T2 and/or skip: yes/no?", "options": OPTIONS})}]; out(stopBox(jobs[0]));')
        self.assertIn("<p>Merge T1/T2 and/or skip: yes/no?</p>", verbatim)

    def test_stop_buttons_recommended_order(self):
        job = {**ASKED, "options": OPTIONS, "recommend": {"key": "b", "why": "Small fix"}}
        html, = js(f"jobs = [{json.dumps(job)}]; out(stopBox(jobs[0]));")
        self.assertEqual(answers(html), ["b", "a", "c"])
        self.assertEqual(html.count("Recommended"), 1)
        first = html[html.index('data-answer="b"'):html.index('data-answer="a"')]
        self.assertIn('Redo <span class="badge">Recommended</span></button><p class="note">Small fix</p>', first)
        two, = js(f'jobs = [{json.dumps({**job, "options": OPTIONS[1:]})}]; out(stopBox(jobs[0]));')
        self.assertEqual(answers(two), ["b", "a"])

    def test_stop_buttons_no_recommend(self):
        html, = js(f'jobs = [{json.dumps({**ASKED, "options": OPTIONS})}]; out(stopBox(jobs[0]));')
        self.assertEqual(answers(html), ["a", "b", "c"])
        self.assertNotIn("Recommended", html)
        for b in re.findall(r"<button[^>]*>", html):
            self.assertIn("btn tall", b)

    def test_rework_option_sends_note(self):
        setup = f'jobs = [{json.dumps({**ASKED, "options": OPTIONS})}];'
        opened, sent, empty = js(setup + ' await answer("p/020-q", "b"); out([posted.length, stopHtml]);'
                                 ' noteValue = "keep <the> column"; await handlers.click({target: {closest: () => ({dataset: {send: "b"}})}});'
                                 ' out(posted.splice(0));'
                                 ' await answer("p/020-q", "b"); noteValue = ""; await handlers.click({target: {closest: () => ({dataset: {send: "b"}})}});'
                                 ' out(posted);')
        self.assertEqual(opened[0], 0)  # the rework option does not post at once
        self.assertIn('<textarea name="note" maxlength="2000"', opened[1])
        self.assertIn('data-send="b">Send back</button>', opened[1])
        self.assertEqual(sent, [[ANSWER, {"key": "b", "note": "keep <the> column", "manual": True, "cooldown_bypass": True}]])
        self.assertEqual(empty, [[ANSWER, {"key": "b", "note": "", "manual": True, "cooldown_bypass": True}]])
        plain, = js(setup + ' await handlers.click({target: {closest: () => ({dataset: {answer: "a"}})}}); out(posted);')
        self.assertEqual(plain, [[ANSWER, {"key": "a", "manual": True, "cooldown_bypass": True}]])

    def test_spec_question_answer_opens_note(self):
        """Job 2494: on a SPEC_QUESTION stop, Answer (a resume option) opens the note box for Trevor's answer first."""
        opts = [{"key": "a", "label": "Answer", "command": "resume 020-q"},
                {"key": "b", "label": "Remove this job", "command": "abort 020-q --cascade"}]
        setup = f'jobs = [{json.dumps({**ASKED, "stopTitle": "SPEC_QUESTION", "question": "Before the spec: which TTL?", "options": opts})}];'
        opened, sent = js(setup + ' await handlers.click({target: {closest: () => ({dataset: {answer: "a"}})}}); out([posted.length, stopHtml]);'
                          ' noteValue = "five minutes"; await handlers.click({target: {closest: () => ({dataset: {send: "a"}})}});'
                          ' out(posted);')
        self.assertEqual(opened[0], 0)  # Answer does not post at once
        self.assertIn('placeholder="Your answer" aria-label="Your answer"', opened[1])
        self.assertIn('data-send="a">Send answer</button>', opened[1])
        self.assertNotIn("Anything the builder should know?", opened[1])
        self.assertEqual(sent, [[ANSWER, {"key": "a", "note": "five minutes", "manual": True, "cooldown_bypass": True}]])
        other = [{**o, "command": o["command"].replace("abort", "rework").replace(" --cascade", ' "x"')} for o in opts]
        setup = f'jobs = [{json.dumps({**ASKED, "stopTitle": "BUILDER_BLOCKED", "options": other})}];'
        plain, rework = js(setup + ' await answer("p/020-q", "a"); out(posted.splice(0));'
                           ' await answer("p/020-q", "b"); out([posted.length, stopHtml]);')
        self.assertEqual(plain, [[ANSWER, {"key": "a", "manual": True, "cooldown_bypass": True}]])
        self.assertEqual(rework[0], 0)
        self.assertIn('placeholder="Anything the builder should know? (optional)"', rework[1])
        self.assertIn('data-send="b">Send back</button>', rework[1])

    def test_spec_question_answer_kept_after_failed_resume(self):
        """Job 2506: the resume posts, fails server side and the job is back on a SPEC_QUESTION stop: the typed answer stays in the note box."""
        opts = [{"key": "a", "label": "Answer", "command": "resume 020-q"},
                {"key": "b", "label": "Remove this job", "command": "abort 020-q --cascade"}]
        setup = f'jobs = [{json.dumps({**ASKED, "stopTitle": "SPEC_QUESTION", "question": "Which TTL?", "options": opts})}];'
        state, gone = js(setup + ' await answer("p/020-q", "a", "five minutes"); out(answerState["p/020-q"] || null);'
                         ' jobs[0].stage = "build"; await answer("p/020-q", "a", "x"); out(answerState["p/020-q"] || null);')
        self.assertEqual(state, {"noteOpen": "a", "note": "five minutes"})
        self.assertIsNone(gone)

    def test_pending_answer_labels_clicked_button(self):
        job = {**ASKED, "options": OPTIONS}
        html, note = js(f'jobs = [{json.dumps(job)}]; answerState["p/020-q"] = {{pending: "a"}}; out(stopBox(jobs[0]));'
                        ' answerState["p/020-q"] = {noteOpen: "b", note: "x", pending: "b"}; out(stopBox(jobs[0]));')
        self.assertIn('data-answer="a" disabled>Sending…</button>', html)
        self.assertNotIn(">Ship it<", html)
        self.assertEqual(len(re.findall(r'data-answer="\w" disabled>', html)), 3)
        self.assertIn('>Drop it</button>', html)
        self.assertIn('data-send="b" disabled>Sending…</button>', note)
        self.assertIn('data-answer="b" disabled>Redo</button>', note)
        hung, = js(f'jobs = [{json.dumps(job)}]; let go; postWait = new Promise(r => go = r);'
                   ' const p = answer("p/020-q", "a"); out(stopHtml); go(); await p;')
        self.assertIn('data-answer="a" disabled>Sending…</button>', hung)

    def test_approve_reads_merging_then_restores_on_failure(self):
        job = {k: v for k, v in ASKED.items()}
        submit = ('const btn = {dataset: {}, disabled: false, textContent: "Confirm: merge into main"};'
                  ' const p = handlers.submit({preventDefault() {}, submitter: btn,'
                  ' target: {dataset: {act: "approve", armed: "1"}, querySelector: () => btn}});')
        during, shown, after = js(f"""jobs = [{json.dumps(job)}]; let go; postWait = new Promise(r => go = r); {submit}
            out([btn.textContent, btn.disabled]); renderActions(jobs[0]); out(els.actions.innerHTML);
            postFails = "merge refused"; go(); await p; out([btn.textContent, btn.disabled, errP.textContent]);""")
        self.assertEqual(during, ["Merging…", True])
        self.assertIn('<button class="btn primary" type="submit" disabled>Merging…</button>', shown)
        self.assertEqual(after, ["Confirm: merge into main", False, "merge refused"])

    def test_abort_option_arms_first(self):
        setup = f'jobs = [{json.dumps({**ASKED, "options": OPTIONS})}];'
        armed, done = js(setup + ' await answer("p/020-q", "c"); out([posted.length, stopHtml]);'
                         ' await answer("p/020-q", "c"); out(posted);')
        self.assertEqual(armed[0], 0)
        self.assertIn('<button class="btn tall danger" type="button" data-answer="c">Confirm: Drop it</button>', armed[1])
        self.assertEqual(done, [[ANSWER, {"key": "c", "manual": True, "cooldown_bypass": True}]])

    def test_abort_only_in_more(self):
        more = re.compile(r'<details class="more" data-key="p/020-q"><summary>More</summary><form data-act="abort">.*?Abort job</button></form></details>', re.S)
        cases = [({**ASKED, "options": OPTIONS}, {}), ({**ASKED}, {}),
                 ({**ASKED, "stage": "build", "reason": None}, {"p/020-q": {"action": "build", "started": 1767284460, "alive": True}})]
        for job, runs in cases:
            with self.subTest(stage=job["stage"], options="options" in job):
                html, = js(f"runs = {json.dumps(runs)}; jobs = [{json.dumps(job)}]; renderActions(jobs[0]); out(els.actions.innerHTML);")
                self.assertEqual(html.count("Abort job"), 1, html)
                self.assertEqual(len(more.findall(html)), 1, html)
                outside = more.sub("", html)
                self.assertNotIn('data-act="abort"', outside)
                for gone in (">Keep<", ">Discard<"):
                    self.assertNotIn(gone, html)
        plain, = js(f"jobs = [{json.dumps(ASKED)}]; renderActions(jobs[0]); out(els.actions.innerHTML);")
        for kept in ("Approve &amp; merge</button>", ">Discuss first</button>", ">Send back to builder</button>"):
            self.assertIn(kept, plain)
        for stage in ("done", "aborted"):
            html, = js(f'renderActions({json.dumps({**ASKED, "stage": stage})}); out(els.actions.innerHTML);')
            self.assertNotIn("<details", html)

    def test_status_line_cases(self):
        twelve = "new Date(Date.now() - 12 * 60000 - 5000).toISOString()"
        got, = js(f"""const at = {twelve}, j = extra => ({{key: "p/1", project: "p", id: "1", stage: "build", updatedAt: at, ...extra}});
          out([j({{stage: "done", paused: true}}), j({{stage: "aborted", paused: true, waitingOn: {{ids: ["9"], why: "x"}}}}), j({{paused: true, waitingOn: {{ids: ["9"], why: "x"}}}}),
            j({{paused: true}}), j({{paused: true, waitingOn: null}}),
            j({{waitingOn: {{ids: ["222", "223"], why: "shares SKILL.md"}}, resumeRefusal: "can't resume yet: 222. Fix: wait."}}),
            j({{resumeRefusal: "can't resume yet: 222. Fix: click Resume when 222 finish."}}),
            j({{stage: "needs-human", reason: "Hard stop: schema — The migration drops a column. Fix: x"}}),
            j({{stage: "needs-human", reason: "blocked: x", question: "Ship /a/b/spec.md now?"}}),
            j({{waiting: "permission: Bash"}}), j({{stage: "waiting", setup: "pending"}}),
            j({{}}), j({{stage: "spec"}}), j({{stage: "cloud"}}), j({{stage: "waiting"}}), j({{stage: "odd"}}),
            j({{updatedAt: "garbage"}}), j({{updatedAt: undefined}}), j({{lane: "edit", stage: "spec"}})].map(statusLine).concat([clock(new Date(at))]));""")
        c = got.pop()
        self.assertEqual(got, ["Done", "Aborted", "Waiting on 9 (x)", "Paused by you", "Paused by you", "Waiting on 222, 223 (shares SKILL.md)",
                               "Waiting: can't resume yet: 222.", "Waiting on you: The migration drops a column.",
                               "Waiting on you: Ship spec.md now?", "Waiting on you: permission: Bash",
                               "Waiting on you: setup", f"Building, started {c}", f"Writing spec, started {c}", f"Running in cloud, started {c}",
                               f"Queued, started {c}", f"odd, started {c}", "Building", "Building", f"Making the storyboard, started {c}"])
        for line in got:
            self.assertNotIn("/", line)
        text = DASHBOARD.read_text()
        card = text[text.index("function card(job)"):text.index("function render(")]
        self.assertIn('<span class="status">${esc(statusLine(job))}</span>', card)
        self.assertNotIn("Human setup:", card)
        self.assertNotIn("esc(job.waiting)", card)
        actions = text[text.index("function renderActions(job)"):text.index("function actionsHtml(")]
        self.assertIn("modalStatus(", actions)
        dialog = next(l for l in text.splitlines() if '<dialog id="viewer"' in l)
        self.assertLess(dialog.index('id="viewerTitle"'), dialog.index('id="viewerStatus"'))
        status, = js(f"renderActions({json.dumps(ASKED)}); out(els.viewerStatus.textContent);")
        self.assertEqual(status, "Waiting on you: your decision")

    def test_status_line_waiting_on_titles(self):
        queued = {"key": "p/229-m", "project": "p", "id": "229-m", "stage": "build", "stalled": True, "play_queued": "2026-01-01",
                  "reason": "stalled: x. Fix: click Resume.", "updatedAt": "2026-01-01T00:00:00Z",
                  "waitingOn": {"ids": ["221-a", "222-b", "223-c"], "why": "shares SKILL.md",
                                "titles": ["Add the orders table", "", None]}}
        got, = js(f"""const j = {json.dumps(queued)};
          out([statusLine(j), statusLine({{...j, waitingOn: {{ids: ["221-a"], why: "not merged yet", titles: ["Add the orders table"]}}}}),
               statusLine({{...j, waitingOn: {{ids: ["221-a"], why: "runs alone"}}}}), stopBox(j)]);""")
        self.assertEqual(got, ["Waiting on 221-a Add the orders table, 222-b, 223-c (shares SKILL.md)",
                               "Waiting on 221-a Add the orders table (not merged yet)", "Waiting on 221-a (runs alone)",
                               ""])
        text = DASHBOARD.read_text()
        self.assertIn('const colOf = job => job.stage === "aborted" ? "done" : job.stage === "needs-human" ? "needs-human" : isStalled(job) || limitHeld(job) ? "stalled"'
                      ' : playQueued(job) ? "waiting" : GROUPED[job.stage] || job.stage;', text)
        card = text[text.index("function card(job)"):text.index("function render(")]
        self.assertIn('const asked = job.stage === "needs-human" && !playQueued(job) && !stall && !answering(job) && !isStuck(job);', card)
        self.assertIn("const human = asked || paused(job)", card)

    def test_stalled_status_line(self):
        j = {"key": "p/040-s", "project": "p", "id": "040-s", "stage": "build", "updatedAt": "2026-01-01T00:00:00Z"}
        stalled = {**j, "stalled": True, "reason": "stalled: no live session. Fix: click Resume."}
        legacy = {**j, "stage": "needs-human", "reason": "stalled in plan: x. Fix: click Resume."}
        held = {**j, "stage": "review", "limitResetAt": 1800000000, "reason": "CHANGES after 1 round."}
        got, = js(f"""const s = {json.dumps(stalled)}, l = {json.dumps(legacy)}, h = {json.dumps(held)};
          out([s, l, h, {{...s, waitingOn: {{ids: ["9"], why: "x"}}}}, {{...s, paused: true}}, {{...h, paused: true}},
               {{...s, resumeRefusal: "can't resume yet: 222. Fix: wait."}}, {{...s, play_queued: "x"}},
               {{...s, play_queued: "x", resumeRefusal: "waiting: swap 30%. Fix: close apps."}}, {{...s, stage: "done"}}].map(statusLine));""")
        self.assertEqual(got, ["Stalled: no live session.", "Stalled: x.", "Stalled: usage limit", "Waiting on 9 (x)",
                               "Paused by you", "Paused by you", "Waiting: can't resume yet: 222.", "Queued, starts next",
                               "Waiting for CPU/RAM: swap 30%.", "Done"])

    def test_legacy_stalled_panel_resumes(self):
        legacy = {**ASKED, "reason": "stalled in plan: x. Fix: click Resume."}
        html, box = js(f"const l = {json.dumps(legacy)}; jobs = [l]; renderActions(l); out(els.actions.innerHTML); out(stopBox(l));")
        self.assertIn('data-act="resume"', html)
        self.assertEqual(box, "")
        for gone in ("Waiting on you", 'data-act="approve"', 'data-act="rework"', "Discuss first"):
            self.assertNotIn(gone, html)

    def test_play_hidden_when_refused(self):
        """Only a click serve.py would refuse outright (409) hides Play/Resume; a machine wait or a sibling blocker
        (waitingOn) would only queue the click, so the button stays (job 644)."""
        paused = {"key": "p/030-p", "project": "p", "id": "030-p", "stage": "build", "paused": True,
                  "reason": "stalled in build: paused by Trevor. Fix: click Play.", "updatedAt": "2026-01-01T00:00:00Z"}
        stalled = {**ASKED, "stage": "check", "stalled": True, "reason": "stalled: no board update for 30 min. Fix: click Resume."}
        refusal = ("simple job: there is no pipeline to resume. Fix: finish the change by hand in the main checkout and run "
                   "/trevskills-commitpush, or discard it, then click Abort.")
        note = '<p class="note" role="status">Can&#39;t resume: simple job: there is no pipeline to resume.</p>'
        for job, label in ((paused, "Play"), (stalled, "Resume")):
            form = f'<form data-act="resume"><button class="btn primary tall" type="submit">{label}</button></form>'
            with self.subTest(label=label):
                for kept in ({}, {"resumeRefusal": None},
                             {"resumeRefusal": "waiting: swap used 40.0% of RAM (> 25%). Fix: click Resume once memory or disk frees up."},
                             {"resumeRefusal": "can't resume yet: 222. Fix: click Resume when 222 finish.",
                              "waitingOn": {"ids": ["222"], "why": "still running"}}):
                    html, = js(f"renderActions({json.dumps({**job, **kept})}); out(els.actions.innerHTML);")
                    self.assertIn(form, html, kept)
                    self.assertNotIn('<p class="note" role="status">Waiting', html)
                html, = js(f"renderActions({json.dumps({**job, 'resumeRefusal': refusal})}); out(els.actions.innerHTML);")
                self.assertNotIn('data-act="resume"', html)
                self.assertNotIn(f">{label}</button>", html)
                self.assertIn(note, html)

    def test_sibling_blocked_paused_job_shows_play(self):
        paused = {"key": "p/031-p", "project": "p", "id": "031-p", "stage": "build", "paused": True, "parent": "100-big",
                  "reason": "stalled in build: paused by Trevor. Fix: click Play.", "updatedAt": "2026-01-01T00:00:00Z",
                  "resumeRefusal": "can't resume yet: sibling 222-b shares serve.py. Fix: click Resume when 222-b finish.",
                  "waitingOn": {"ids": ["222-b"], "why": "shares serve.py", "titles": ["Other job"]}}
        html, status = js(f"renderActions({json.dumps(paused)}); out(els.actions.innerHTML); out(statusLine({json.dumps(paused)}));")
        self.assertIn('<form data-act="resume"><button class="btn primary tall" type="submit">Play</button></form>', html)
        self.assertEqual(status, "Waiting on 222-b Other job (shares serve.py)")

    def test_more_menu_open_state_stays_with_its_job(self):
        a, b = {**ASKED, "stage": "build", "reason": None}, {**ASKED, "key": "p/021-r", "id": "021-r", "stage": "build", "reason": None}
        # Before each render the old menu (job a's, open) is in #actions; after it, a fresh closed one from the new markup.
        same, other = js(f"""const real = els.actions.querySelector; let fresh = null;
            const run = job => {{ let calls = 0; fresh = {{open: false}};
              els.actions.querySelector = s => s !== "details.more" ? real(s) : calls++ ? fresh : {{open: true, dataset: {{key: "p/020-q"}}}};
              renderActions(job); return fresh.open; }};
            out(run({json.dumps(a)})); out(run({json.dumps(b)}));""")
        self.assertTrue(same)  # a poll re-render of the same job keeps it open
        self.assertFalse(other)  # another job's menu starts closed

    def test_status_minutes_tick_without_board_change(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        tick = text[text.index("const tickAgo = "):text.index("const paused = ")]
        got, = js(f"""const ago = () => ""; const card = {{textContent: "x", parentElement: {{dataset: {{key: "p/1"}}}}}};
            document.querySelectorAll = s => s.includes(".status") ? [card] : [];
            jobs = [{{key: "p/1", stage: "build", updatedAt: new Date(Date.now() - 7 * 60000 - 5000).toISOString()}}];
            els.viewer.dataset.key = "p/1"; {tick}; tickAgo(); out([card.textContent, els.viewerStatus.textContent, clock(new Date(jobs[0].updatedAt))]);""")
        self.assertEqual(got[:2], [f"Building, started {got[2]}"] * 2)
        self.assertNotIn("min", got[0])

    def test_note_textarea_16px_on_mobile(self):
        text = DASHBOARD.read_text()
        mobile = [l for l in text.splitlines() if l.startswith("@media (max-width:640px)")]
        self.assertTrue(any(re.search(r"#actions textarea[^{]*\{font-size:16px", l) for l in mobile))

    def test_post_error_survives_rerender(self):
        msg = "can't resume yet: 222. Fix: click Resume when 222 finish."
        shown = msg.replace("'", "&#39;")
        job = {**ASKED, "stage": "check", "stalled": True, "reason": "stalled: no board update for 30 min. Fix: click Resume."}
        submit = ('{ const btn = {dataset: {}, disabled: false}; await handlers.submit({preventDefault() {}, submitter: btn,'
                  ' target: {dataset: {act: "resume"}, querySelector: () => btn}}); }')
        first, again, other, moved = js(f"""jobs = [{json.dumps(job)}]; postFails = {json.dumps(msg)}; {submit}
            out(errP.textContent); renderActions(jobs[0]); out(els.actions.innerHTML);
            postFails = null; {submit} renderActions(jobs[0]); out(els.actions.innerHTML);
            postFails = {json.dumps(msg)}; {submit} jobs[0] = {{...jobs[0], stage: "build"}}; renderActions(jobs[0]); out(els.actions.innerHTML);""")
        self.assertEqual(first, msg)
        self.assertIn(f'<p class="error" role="alert">{shown}</p>', again)
        self.assertIn('<p class="error" role="alert"></p>', other)  # cleared by the next POST that succeeds
        self.assertIn('<p class="error" role="alert"></p>', moved)  # cleared when the stage changes
        answered, = js(f"""jobs = [{json.dumps({**ASKED, "options": OPTIONS})}]; postFails = {json.dumps(msg)};
            await answer("p/020-q", "a"); renderActions(jobs[0]); out(els.actions.innerHTML);""")
        self.assertIn(f'<p class="error" role="alert">{shown}</p>', answered)
        self.assertNotIn(" disabled", answered)

    def test_file_tab_url(self):
        got, = js('const j = {key: "parent/folder/086-x", project: "parent/folder", id: "086-x"};'
                  ' await show(j, "spec.md"); await show(j, "decision.md"); out(fetched);')
        self.assertEqual(got, ["p/parent%2Ffolder/jobs/086-x/spec.md", "p/parent%2Ffolder/jobs/086-x/decision.md"])


if __name__ == "__main__":
    unittest.main()
