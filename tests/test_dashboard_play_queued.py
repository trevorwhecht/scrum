"""A needs-human job whose Play click was queued (serve.py resume -> play_queued) waits on the machine, not on Trevor:
it sits in the waiting column with no red, no "Waiting on you" box, and no place in a parent's "Waiting on you in:".
A job file that 404s in the modal drops its tab instead of showing the error."""
import json, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"

# A stub DOM. #tabs holds real-ish button objects parsed from its innerHTML, so show() can find and remove a tab with
# querySelector / querySelectorAll / remove().
STUBS = r"""
const window = {}, localStorage = undefined;
const els = {};
const fileTab = file => ({dataset: {file}, attrs: {}, setAttribute(k, v) { this.attrs[k] = String(v); },
  getAttribute(k) { return this.attrs[k] ?? null; }, remove() { tabsEl.kids = tabsEl.kids.filter(b => b !== this); },
  click() {}, focus() {}});
const tabsEl = {id: "tabs", style: {}, dataset: {}, textContent: "", kids: [],
  set innerHTML(v) { this.kids = [...String(v).matchAll(/<button data-file="([^"]+)"/g)].map(m => fileTab(m[1])); },
  get innerHTML() { return this.kids.map(b => `<button data-file="${b.dataset.file}"></button>`).join(""); },
  querySelectorAll(s) { return s.startsWith("button[data-file") || s === "button" || s === "[data-file]" ? [...this.kids] : []; },
  querySelector(s) { const m = s.match(/data-file="([^"]+)"/); return m ? this.kids.find(b => b.dataset.file === m[1]) || null : this.kids[0] || null; }};
els.tabs = tabsEl;
const el = id => els[id] ??= {id, style: {}, dataset: {}, innerHTML: "", textContent: "", open: false,
  querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, showModal() { this.open = true; }};
const document = {activeElement: null, getElementById: el, querySelectorAll: () => [], addEventListener() {}};
const fetched = [];
let fetchImpl = async url => ({ok: true, status: 200, text: async () => "# hi"});
const fetch = async (url, opts) => { fetched.push(url); return fetchImpl(url, opts); };
"""


def run(tail):
    """Run tail (async) in node over dashboard.html from STAGES through render(), show()/open(), and the modal's action
    renderers, with a stub DOM and fetch. Returns the JSON values tail prints with out(...)."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    src = (text[text.index("const STAGES = "):text.index("function renderSelect(")]
           + text[text.index("async function show("):text.index("// Diverged bullets are read")]
           + text[text.index("// Abort works on any unfinished job"):text.index("const blProject = ")])
    script = (STUBS + src + "\nprojects = []; roadmaps = {}; filter = \"\"; laneFilter = \"\";\n"
              + "const out = v => console.log(JSON.stringify(v));\n(async () => { " + tail + " })();")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True)
    if res.returncode:
        raise AssertionError(res.stderr)
    return [json.loads(l) for l in res.stdout.splitlines()]


QUEUED = {"key": "p/200-q", "project": "p", "id": "200-q", "title": "Queued", "stage": "review", "stalled": True,
          "reason": "stalled: no board update for 30 min. Fix: click Resume.", "play_queued": "2026-10-25T10:00:00Z",
          "resumeRefusal": "swap used 28.1% of RAM (> 25%). Fix: close some apps.", "updatedAt": "2026-10-25T10:00:00Z"}
STUCK = {**QUEUED, "key": "p/201-s", "id": "201-s", "title": "Stuck", "play_queued": None, "resumeRefusal": None}
# A real ask: it stays in needs-human, red, and in a parent's "Waiting on you in:".
ASK = {"key": "p/202-a", "project": "p", "id": "202-a", "title": "Ask", "stage": "needs-human", "reason": "CHANGES after 3 rounds.",
       "updatedAt": "2026-10-25T10:00:00Z"}
# A Play the machine guard queued on a job that is not stalled (bigboy off track) still waits in its own column.
OFF_TRACK = {**ASK, "key": "p/203-o", "id": "203-o", "title": "Off track", "reason": "bigboy off track: x",
             "play_queued": "2026-10-25T10:00:00Z"}


def column_of(html, key):
    for col, body in re.findall(r'data-col="([^"]+)">(.*?)</section>', html, re.S):
        if f'data-key="{key}"' in body:
            return col
    return None


class PlayQueued(unittest.TestCase):
    def test_play_queued_job_renders_in_waiting_column(self):
        cols, html, status, status_none, status_cpu = run(f"""
            const q = {json.dumps(QUEUED)}, s = {json.dumps(STUCK)}, a = {json.dumps(ASK)}, o = {json.dumps(OFF_TRACK)};
            out([colOf(q), colOf(s), colOf(o), colOf({{stage: "aborted"}}), colOf({{stage: "build"}}), colOf({{stage: "needs-human"}})]);
            jobs = [q, s, a, o]; render(); out(els.board.innerHTML);
            out(statusLine(q)); out(statusLine({{...q, resumeRefusal: null}}));
            out(statusLine({{...q, resumeRefusal: "waiting: CPU busy 95% (> 90%). Fix: click Resume once memory or disk frees up."}}));""")
        self.assertEqual(cols, ["stalled", "stalled", "waiting", "done", "build", "needs-human"])
        self.assertEqual(column_of(html, "p/200-q"), "stalled")
        self.assertEqual(column_of(html, "p/201-s"), "stalled")
        self.assertEqual(column_of(html, "p/203-o"), "waiting")
        self.assertEqual(column_of(html, "p/202-a"), "needs-human")
        for key in ("p/200-q", "p/201-s"):
            card = re.search(rf'<button class="([^"]*)" data-key="{key}">(.*?)</button>', html, re.S)
            self.assertNotIn("human", card.group(1).split())
            self.assertNotRegex(card.group(2), r'class="bar[^"]* human')
        self.assertEqual(status, "Waiting for CPU/RAM: swap used 28.1% of RAM (> 25%).")
        self.assertEqual(status_none, "Queued, starts next")
        self.assertEqual(status_cpu, "Waiting for CPU/RAM: CPU busy 95% (> 90%).", "serve.py's waiting: prefix is not repeated")
        ask = re.search(r'<button class="([^"]*)" data-key="p/202-a">', html)
        self.assertIn("human", ask.group(1).split())

    def test_play_queued_modal_has_no_stop_box(self):
        box, html, viewer, stuck_box, ask_box = run(f"""
            const q = {json.dumps(QUEUED)}; jobs = [q]; runs = {{}};
            out(stopBox(q)); renderActions(q); out(els.actions.innerHTML); out(els.viewerStatus.textContent);
            out(stopBox({json.dumps(STUCK)})); out(stopBox({json.dumps(ASK)}));""")
        self.assertEqual(box, "")
        self.assertNotIn("Waiting on you", html)
        self.assertIn('<p class="note" role="status">queued, starts next</p>', html)
        self.assertEqual(viewer, "Waiting for CPU/RAM: swap used 28.1% of RAM (> 25%).")
        self.assertEqual(stuck_box, "")  # a stalled job waits on its retry, not on Trevor
        self.assertIn("<b>Waiting on you</b><p>CHANGES after 3 rounds.</p>", ask_box)

    def test_queued_needs_human_job_with_options_shows_start_now(self):
        job = {**OFF_TRACK, "options": ["Yes", "No"]}
        queued, plain = run(f"""jobs = [{json.dumps(job)}]; runs = {{}};
            renderActions(jobs[0]); out(els.actions.innerHTML);
            renderActions({{...jobs[0], play_queued: null}}); out(els.actions.innerHTML);""")
        self.assertIn('data-act="resume"', queued)
        self.assertNotIn('data-act="approve"', queued)
        self.assertNotIn('data-act="rework"', queued)
        self.assertNotIn('data-act="resume"', plain)

    def test_play_queued_child_not_waiting_on_you(self):
        legacy = {**ASK, "key": "p/204-l", "id": "204-l", "title": "Legacy", "reason": "stalled in plan: x. Fix: click Resume."}
        parent = {"key": "p/100-big", "project": "p", "id": "100-big", "stage": "running",
                  "children": ["200-q", "201-s", "204-l", "202-a"], "reason": "waiting on you in: 200-q, 201-s, 204-l, 202-a"}
        got = run(f"""jobs = [{json.dumps(parent)}, {json.dumps(QUEUED)}, {json.dumps(STUCK)}, {json.dumps(legacy)}, {json.dumps(ASK)}];
            out(jobs.slice(1).map(needsYou)); out(waitingOn(jobs[0])); out(waitingNote(jobs[0], "meta")); out(childLinks(jobs[0]));""")
        self.assertEqual(got[:3], [[False, False, False, True], ["202-a"], '<span class="meta">Waiting on you in: 202-a</span>'])
        rows = dict((k, c) for c, k in re.findall(r'<button class="([^"]*)" type="submit">[^<]* <span class="id">([^<]+)</span>', got[3]))
        self.assertEqual(rows, {"200-q": "btn tall kid", "201-s": "btn tall kid", "204-l": "btn tall kid", "202-a": "btn tall kid human"})

    def test_stalled_column_holds_stalled_and_held_jobs(self):
        base = {"project": "p", "title": "T", "updatedAt": "2026-10-25T10:00:00Z"}
        fixtures = [{"stage": "build", "stalled": True, "reason": "stalled: no live session. Fix: click Resume."},
                    {"stage": "review", "limitResetAt": 1800000000, "reason": None},
                    {**QUEUED},
                    {"stage": "needs-human", "reason": "CHANGES after 3 rounds."},
                    {"stage": "build", "paused": True, "stalled": True, "reason": "stalled in build: paused by Trevor. Fix: click Play."},
                    {"stage": "done", "stalled": True, "reason": "merged"},
                    {"stage": "needs-human", "reason": "bigboy off track: x", "play_queued": "2026-10-25T10:00:00Z"}]
        jobs = [{**base, **f, "key": f"p/30{i}-x", "id": f"30{i}-x"} for i, f in enumerate(fixtures)]
        # Done shows only api/done page rows (job 2090): the done fixture is marked as one.
        cols, html = run(f"""jobs = {json.dumps(jobs)}; done.paged = new Set(jobs.map(j => j.key)); out(jobs.map(colOf)); render(); out(els.board.innerHTML);""")
        self.assertEqual(cols, ["stalled", "stalled", "stalled", "needs-human", "build", "done", "waiting"])
        for i, col in enumerate(cols):
            self.assertEqual(column_of(html, f"p/30{i}-x"), col)
        sections = re.findall(r'<section class="([^"]*)" data-col="([^"]+)">', html)
        self.assertEqual([c for _, c in sections],
                         ["spec", "build", "review", "shipping", "stalled", "needs-human", "waiting", "done"])
        self.assertEqual(dict((c, k) for k, c in sections)["stalled"], "col")  # no human class
        self.assertIn('data-col="stalled"><h2><span>stalled</span> <span>· 3</span></h2>', html)

    def test_queued_approve_says_approved_and_sits_before_done(self):
        job = {**OFF_TRACK, "reason": "video storyboard: ready", "stopTitle": "EDIT_APPROVE",
               "queued_launch": {"action": "approve", "stage": "needs-human"}}
        line, other, html = run(f"""const a = {json.dumps(job)}; out(statusLine(a));
            out(statusLine({{...a, queued_launch: {{action: "rework"}}}})); jobs = [a]; render(); out(els.board.innerHTML);""")
        self.assertEqual((line, other), ("Approved, starts when this Mac has room", "Queued, starts next"))
        self.assertEqual(re.findall(r'data-col="([^"]+)">', html)[-2:], ["waiting", "done"])
        self.assertEqual(column_of(html, job["key"]), "waiting")

    def test_approved_status_line_names_machine_hold(self):
        """Job 1540: an approved card held by board.machine_ok (serve.py machine_hold) names the check after its line."""
        job = {**OFF_TRACK, "reason": "video storyboard: ready", "stopTitle": "EDIT_APPROVE",
               "queued_launch": {"action": "approve", "stage": "needs-human"}}
        held, plain = run(f"""const a = {json.dumps(job)};
            out(statusLine({{...a, machine_hold: "CPU load 340% of 8 cores (> 300%)"}})); out(statusLine(a));""")
        self.assertEqual(held, "Approved, starts when this Mac has room: CPU load 340% of 8 cores (> 300%)")
        self.assertEqual(plain, "Approved, starts when this Mac has room")

    def test_stages_group_into_fewer_columns(self):
        stages = ["spec", "build", "check", "review", "approve", "merging", "deploying", "cloud"]
        jobs = [{**ASK, "key": f"p/4{i}-x", "id": f"4{i}-x", "stage": st, "reason": "", "title": "T"} for i, st in enumerate(stages)]
        cols, html = run(f"""jobs = {json.dumps(jobs)}; out(jobs.map(colOf)); render(); out(els.board.innerHTML);""")
        self.assertEqual(cols, ["spec", "build", "review", "review", "review", "shipping", "shipping", "build"])
        self.assertEqual(column_of(html, "p/47-x"), "build")  # a cloud job never vanishes
        self.assertIn('<span class="lanechip">cloud</span>', html)
        self.assertIn('<span class="lanechip">approve</span>', html)
        self.assertNotIn('data-col="cloud"', html)

    def test_play_queued_new_shape_stalled(self):
        stall = {"stage": "build", "stalled": True, "reason": "stalled: no live session"}
        got = run(f"""out(playQueued({json.dumps({**stall, "play_queued": "2026-10-25T10:00:00Z"})}));
            out(playQueued({json.dumps(stall)})); out(playQueued({json.dumps({"stage": "build", "play_queued": "x"})}));""")
        self.assertEqual(got, [True, False, False])

    def test_queued_job_status_line_reads_queued(self):
        """Job 644: a queued Play on a job playQueued() does not cover (paused, or unpaused in build) reads as queued,
        never "Paused by you" or a doubled "Waiting: waiting:"."""
        machine = "waiting: CPU load 900% (> 500%). Fix: click Resume once memory or disk frees up."
        paused = {"key": "p/210-p", "project": "p", "id": "210-p", "title": "P", "stage": "build", "paused": True,
                  "reason": "stalled in build: paused by Trevor. Fix: click Play.", "play_queued": "2026-10-25T10:00:00Z",
                  "updatedAt": "2026-10-25T10:00:00Z"}
        build = {**paused, "key": "p/211-b", "id": "211-b", "paused": None, "reason": None}
        got = run(f"""const p = {json.dumps(paused)}, b = {json.dumps(build)}, m = {json.dumps(machine)};
            out([p, b, {{...p, resumeRefusal: m}}, {{...b, resumeRefusal: m}}].map(statusLine));
            jobs = [{{...p, resumeRefusal: m}}]; renderActions(jobs[0]); out(els.viewerStatus.textContent);
            out(statusLine({{...p, play_queued: null}}));""")
        self.assertEqual(got, [["Queued, starts next", "Queued, starts next", "Queued: starts when CPU/RAM frees up",
                                "Queued: starts when CPU/RAM frees up"],
                               "Queued: starts when CPU/RAM frees up", "Paused by you"])

    def test_status_line_ram_hold(self):
        """Job 692: a launch the RAM gate held over 1h names the reading (serve.py ram_hold); without it, unchanged."""
        hold = "14 sessions running, 12% RAM free"
        build = {"key": "p/212-r", "project": "p", "id": "212-r", "title": "R", "stage": "build",
                 "play_queued": "2026-10-25T10:00:00Z", "updatedAt": "2026-10-25T10:00:00Z"}
        got = run(f"""const b = {json.dumps(build)}, q = {json.dumps(QUEUED)}, h = {json.dumps(hold)};
            out([{{...b, ram_hold: h}}, b, {{...q, ram_hold: h}}, q, {{...b, stage: "done", ram_hold: h}}].map(statusLine));""")
        self.assertEqual(got, [["Waiting for RAM: 14 sessions running, 12% RAM free", "Queued, starts next",
                                "Waiting for RAM: 14 sessions running, 12% RAM free",
                                "Waiting for CPU/RAM: swap used 28.1% of RAM (> 25%).", "Done"]])

    def test_cpu_held_status_line(self):
        """Job 940: a launch spawn's CPU gate holds (serve.py cpuHeldSecs) shows how long it has waited."""
        build = {"key": "p/213-c", "project": "p", "id": "213-c", "title": "C", "stage": "build",
                 "play_queued": "2026-10-25T10:00:00Z", "updatedAt": "2026-10-25T10:00:00Z"}
        got = run(f"""const b = {json.dumps(build)};
            out([{{...b, cpuHeldSecs: 7800}}, {{...b, cpuHeldSecs: 7800, ram_hold: "2 sessions running, 9% RAM free"}}].map(statusLine));""")
        self.assertEqual(got, [["Waiting for CPU 2h 10m", "Waiting for RAM: 2 sessions running, 9% RAM free"]])

    def test_missing_job_file_tab_hidden(self):
        job = {**STUCK, "files": ["feature.md", "plan.md"]}
        notfound = 'fetchImpl = async url => url.endsWith("feature.md") ? {ok: false, status: 404, text: async () => "nope"} : {ok: true, status: 200, text: async () => "# plan"};'
        tabs, doc, seen = run(f"""{notfound}
            el("viewer").dataset.key = "p/201-s";
            els.tabs.innerHTML = '<button data-file="feature.md" aria-pressed="false">feature.md</button><button data-file="plan.md" aria-pressed="false">plan.md</button>';
            await show({json.dumps(job)}, "feature.md"); await new Promise(r => setTimeout(r, 20));
            out(els.tabs.kids.map(b => b.dataset.file)); out(els.doc.innerHTML); out(fetched);""")
        self.assertEqual(tabs, ["plan.md"])
        self.assertEqual(doc, "<pre># plan</pre>")
        self.assertNotIn("Couldn't load", doc)
        self.assertEqual(seen, ["p/p/jobs/201-s/feature.md", "p/p/jobs/201-s/plan.md"])
        # The only tab gone: the empty note.
        tabs, doc = run(f"""{notfound}
            el("viewer").dataset.key = "p/201-s";
            els.tabs.innerHTML = '<button data-file="feature.md" aria-pressed="false">feature.md</button>';
            await show({json.dumps(job)}, "feature.md"); await new Promise(r => setTimeout(r, 20));
            out(els.tabs.kids.map(b => b.dataset.file)); out(els.doc.innerHTML);""")
        self.assertEqual(tabs, [])
        self.assertEqual(doc, '<p class="empty">No files yet.</p>')
        # A 500 and the roadmap viewer's 404 still say Couldn't load, and keep the tab.
        for fetch_impl, doc_job, want in (
                ('async () => ({ok: false, status: 500, text: async () => ""})', job, "Couldn't load feature.md (500)."),
                ('async () => ({ok: false, status: 404, text: async () => ""})', {"key": "p#roadmap", "project": "p", "id": "roadmap", "base": "p/p/"},
                 "Couldn't load feature.md (404).")):
            with self.subTest(want=want, roadmap="base" in doc_job):
                tabs, doc = run(f"""fetchImpl = {fetch_impl}; el("viewer").dataset.key = {json.dumps(doc_job["key"])};
                    els.tabs.innerHTML = '<button data-file="feature.md" aria-pressed="false">feature.md</button>';
                    await show({json.dumps(doc_job)}, "feature.md"); await new Promise(r => setTimeout(r, 20));
                    out(els.tabs.kids.map(b => b.dataset.file)); out(els.doc.innerHTML);""")
                self.assertEqual(tabs, ["feature.md"])
                self.assertEqual(doc, f'<p class="empty">{want}</p>')

    def test_show_ignores_late_response_for_other_job(self):
        job = {**STUCK, "files": ["feature.md"]}
        tabs = '<button data-file="feature.md" aria-pressed="false">feature.md</button><button data-file="b.md" aria-pressed="false">b.md</button>'
        late = {"200": '{ok: true, status: 200, text: async () => "# A"}',
                "404": '{ok: false, status: 404, text: async () => "nope"}',
                "reject": None}
        for name, resp in late.items():
            with self.subTest(late=name):
                settle = f"release({resp})" if resp else 'fail(new Error("network"))'
                tabs_out, doc = run(f"""let release, fail;
                    fetchImpl = () => new Promise((ok, no) => {{ release = ok; fail = no; }});
                    el("viewer").dataset.key = "p/201-s";
                    els.tabs.innerHTML = '{tabs}';
                    const p = show({json.dumps(job)}, "feature.md");
                    el("viewer").dataset.key = "p/B"; el("doc").innerHTML = "B doc";
                    {settle}; await p; await new Promise(r => setTimeout(r, 20));
                    out(els.tabs.kids.map(b => b.dataset.file)); out(els.doc.innerHTML);""")
                self.assertEqual(tabs_out, ["feature.md", "b.md"])
                self.assertEqual(doc, "B doc")


if __name__ == "__main__":
    unittest.main()
