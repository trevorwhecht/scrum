"""The dashboard paints its active columns from board.json?active=1 and pages the Done column from api/done (job 2090).
Runs dashboard.html's whole <script> in node over a stub DOM and a fake serve.py fetch."""
import json, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"

# A stub DOM: every element is one object; an unknown property becomes a child stub, so the script's start-up wiring
# runs. Listeners are kept so a test can fire a click or submit. A fake fetch answers like serve.py from `srv`, and
# `gate(prefix)` holds every request starting with it until `release(prefix)`.
HARNESS = r"""
const els = {}, listeners = [], kept = {};
const mk = id => {
  const base = {id, dataset: {}, style: {}, attrs: {}, innerHTML: "", textContent: "", title: "", value: "", open: false, hidden: false,
    disabled: false, checked: false, classList: {toggle() {}, add() {}, remove() {}, contains: () => false},
    setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return this.attrs[k] ?? null; }, removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(t, fn) { listeners.push([id, t, fn]); }, querySelector: () => null, querySelectorAll: () => [], closest: () => null,
    contains: () => false, focus() {}, showModal() { this.open = true; }, close() { this.open = false; }, append() {}, appendChild() {}, scrollIntoView() {}};
  return new Proxy(base, {get: (t, p) => p in t || typeof p === "symbol" || p === "then" || p === "toJSON" ? t[p] : (t[p] = mk(`${id}.${String(p)}`))});
};
globalThis.document = {getElementById: id => els[id] ??= mk(id), querySelectorAll: () => [], querySelector: () => null, addEventListener() {},
  activeElement: null, body: mk("body"), createElement: () => mk("x")};
globalThis.window = globalThis; globalThis.addEventListener = () => {};
globalThis.localStorage = {getItem: k => kept[k] ?? "", setItem: (k, v) => { kept[k] = v; }};
globalThis.setInterval = () => 0;
globalThis.location = {reload() {}};
const fire = (id, type, ev) => Promise.all(listeners.filter(([i, t]) => i === id && t === type).map(([, , fn]) => fn(ev)));
const settle = async () => { for (let i = 0; i < 60; i++) await new Promise(r => setImmediate(r)); };
const fetched = [], gates = {}, fails = new Set();
const gate = prefix => { gates[prefix] = []; };
const release = async prefix => { const waiting = gates[prefix] || []; delete gates[prefix]; waiting.forEach(r => r()); await settle(); };
const srv = {projects: ["p", "q"], boards: {}, done: [], roadmaps: {}};
const reply = (status, body) => ({ok: status === 200, status, headers: {get: () => null},
  json: async () => body, text: async () => typeof body === "string" ? body : JSON.stringify(body)});
function donePage(url) {
  const q = new URLSearchParams(url.split("?")[1] || "");
  let rows = srv.done.filter(j => !q.get("project") || j.project === q.get("project"));
  if (q.has("ids")) { const ids = q.get("ids").split(","); return {jobs: rows.filter(j => ids.includes(j.id)), more: false, next: null}; }
  rows = rows.filter(j => !q.get("lane") || (j.lane || "standard") === q.get("lane"))
    .sort((a, b) => (a.updatedAt + a.key < b.updatedAt + b.key ? 1 : -1));
  if (q.get("before")) rows = rows.filter(j => j.updatedAt + "|" + j.key < q.get("before"));
  const n = +q.get("limit"), page = rows.slice(0, n), more = rows.length > n, last = page[page.length - 1];
  return {jobs: page, more, next: more ? `${last.updatedAt}|${last.key}` : null};
}
globalThis.fetch = async url => {
  fetched.push(url);
  const held = Object.keys(gates).find(k => url.startsWith(k));
  if (held) await new Promise(r => gates[held].push(r));
  const failed = [...fails].find(k => url.startsWith(k));
  if (failed) { fails.delete(failed); return reply(500, {error: "boom"}); }
  let m;
  if (url === "api/projects") return reply(200, srv.projects.map(name => ({name})));
  if ((m = url.match(/^p\/([^/]+)\/board\.json\?active=1$/))) return reply(200, srv.boards[m[1]] || {jobs: []});
  if (url.startsWith("api/done")) return reply(200, donePage(url));
  if ((m = url.match(/^api\/p\/([^/]+)\/roadmap$/))) return reply(200, srv.roadmaps[m[1]] ?? null);
  if (url.endsWith("routing.log")) return reply(200, "");
  if (url.includes("/backlog") || url.includes("manual-checks") || url === "api/runs" || url === "api/closed-chats") return reply(200, []);
  return reply(404, {error: "not found"});
};
const doneCol = () => { const h = els.board.innerHTML; return h.slice(h.indexOf('data-col="done"')); };
const colOfBoard = c => { const h = els.board.innerHTML, i = h.indexOf(`data-col="${c}"`); return h.slice(i, h.indexOf("</section>", i)); };
const cardKeys = html => [...html.matchAll(/class="card[^"]*" data-key="([^"]+)"/g)].map(m => m[1]);
const doneHead = () => doneCol().match(/<h2>.*?<\/h2>/)[0];
const moreBtn = () => doneCol().match(/<button[^>]*data-more[^>]*>/)?.[0] || null;
const clickMore = () => fire("board", "click", {target: {closest: s => s === "[data-more]" ? {} : null}});
const at = n => `2026-12-06T10:${String(n).padStart(2, "0")}:00Z`;
const doneJob = (project, n, extra = {}) => ({id: `${String(n).padStart(3, "0")}-d`, project, key: `${project}/${String(n).padStart(3, "0")}-d`,
  title: `Done ${n}`, stage: n % 5 ? "done" : "aborted", updatedAt: at(n), ...extra});
"""


def run(setup, tail):
    """`setup` runs before the dashboard script (fill srv, kept, gates); `tail` after the first poll settles. The last
    console.log line is parsed as JSON."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    script = text[text.index("<script>\n") + 9:text.rindex("</script>")]
    full = HARNESS + setup + "\n" + script + "\n(async () => { await settle();\n" + tail + "\n})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });"
    out = subprocess.run([node, "-"], input=full, capture_output=True, text=True, timeout=60)
    lines = out.stdout.strip().splitlines()
    if not lines:
        raise AssertionError(out.stderr[-2000:])
    got = json.loads(lines[-1])
    if isinstance(got, dict) and "error" in got:
        raise AssertionError(got["error"])
    return got


BOARDS = """
srv.boards.p = {jobs: [{id: "001-a", title: "Live", stage: "build", updatedAt: at(50), routed: true}], doneCount: 18, doneByLane: {standard: 15, fast: 3}};
srv.boards.q = {jobs: [], doneCount: 7, doneByLane: {standard: 7}};
srv.done = [...Array.from({length: 18}, (_, i) => doneJob("p", i + 1, i < 3 ? {lane: "fast"} : {})),
            ...Array.from({length: 7}, (_, i) => doneJob("q", i + 20))];
"""


class DonePage(unittest.TestCase):
    def test_poll_reads_active_board(self):
        got = run(BOARDS, "console.log(JSON.stringify(fetched.filter(u => u.includes('board.json'))));")
        self.assertEqual(got, ["p/p/board.json?active=1", "p/q/board.json?active=1"])

    def test_done_count_from_done_count(self):
        got = run(BOARDS + 'gate("api/done");',
                  "const out = [doneHead(), cardKeys(doneCol()).length, els.colPick.innerHTML.includes('>done (25)<')];\n"
                  "await fire('laneFilter', 'change', {target: {value: 'fast'}}); out.push(doneHead());\n"
                  "kept['scrum.filter'] = 'q'; await fire('filter', 'change', {target: {value: 'q'}}); await settle();\n"
                  "await fire('laneFilter', 'change', {target: {value: ''}}); out.push(doneHead());\n"
                  "srv.roadmaps.q = {name: 'R', phases: [], current: null, next: null, blocker: null}; await poll(); out.push(doneHead());\n"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(got, ["<h2><span>done</span> <span>· 25</span></h2>", 0, True,
                               "<h2><span>done</span> <span>· 3</span></h2>",
                               "<h2><span>done</span> <span>· 7</span></h2>",
                               "<h2><span>done</span> <span>· 8</span></h2>"])

    def test_load_more_pages_with_filters(self):
        got = run('kept["scrum.filter"] = "p"; kept["scrum.lane"] = "standard";\n' + BOARDS,
                  "const out = {first: cardKeys(doneCol()), more1: moreBtn(), head: doneHead()};\n"
                  "gate('api/done'); const click = clickMore(); await settle();\n"
                  "out.busy = moreBtn(); out.cardsWhileBusy = cardKeys(doneCol()).length;\n"
                  "await release('api/done'); await click;\n"
                  "out.second = cardKeys(doneCol()); out.more2 = moreBtn();\n"
                  "out.urls = fetched.filter(u => u.startsWith('api/done'));\n"
                  "console.log(JSON.stringify(out));")
        newest = [f"p/{n:03d}-d" for n in range(18, 3, -1)]
        self.assertEqual(got["first"], newest[:10])
        self.assertEqual(got["head"], "<h2><span>done</span> <span>· 15</span></h2>")
        self.assertEqual(got["more1"], '<button class="btn tall more" type="button" data-more>')
        self.assertEqual(got["busy"], '<button class="btn tall more" type="button" data-more disabled aria-busy="true">')
        self.assertEqual(got["cardsWhileBusy"], 10)
        self.assertEqual(got["second"], newest)
        self.assertIsNone(got["more2"], "more is false once the last page loaded")
        self.assertEqual(got["urls"], ["api/done?limit=10&project=p&lane=standard",
                                       "api/done?limit=10&project=p&lane=standard&before=2026-12-06T10%3A09%3A00Z%7Cp%2F009-d"])

    def test_filter_change_resets_pages(self):
        got = run(BOARDS,
                  "const out = {first: cardKeys(doneCol()).length};\n"
                  "gate('api/done'); clickMore(); await settle();\n"
                  "await fire('laneFilter', 'change', {target: {value: 'fast'}}); await settle();\n"
                  "await release('api/done');\n"
                  "out.fast = cardKeys(doneCol()); out.more = moreBtn();\n"
                  "out.urls = fetched.filter(u => u.startsWith('api/done'));\n"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(got["first"], 10)
        self.assertEqual(got["fast"], ["p/003-d", "p/002-d", "p/001-d"], "the stale page for the old filter is dropped")
        self.assertIsNone(got["more"])
        self.assertEqual(got["urls"][-1], "api/done?limit=10&lane=fast")
        self.assertNotIn("before", got["urls"][-1])

    def test_failed_page_keeps_button(self):
        got = run(BOARDS,
                  "fails.add('api/done'); await clickMore(); await settle();\n"
                  "console.log(JSON.stringify([cardKeys(doneCol()).length, moreBtn(), els.status.textContent]));")
        self.assertEqual(got, [10, '<button class="btn tall more" type="button" data-more>',
                               "Server is slow: showing the last good data."])

    def test_count_change_rereads_head_once(self):
        got = run(BOARDS,
                  "const heads = () => fetched.filter(u => u.startsWith('api/done')).length, before = heads();\n"
                  "srv.boards.q = {jobs: [], doneCount: 8, doneByLane: {standard: 8}};\n"
                  "srv.done.push(doneJob('q', 30));\n"
                  "await poll(); await settle(); await poll(); await settle(); await poll(); await settle();\n"
                  "console.log(JSON.stringify([heads() - before, cardKeys(doneCol())[0]]));")
        self.assertEqual(got, [1, "q/030-d"])

    def test_done_jobs_survive_poll_active_copy_wins(self):
        got = run(BOARDS,
                  "await poll(); await settle();\n"
                  "const out = {kept: cardKeys(doneCol()).length, inJobs: jobs.some(j => j.key === 'q/026-d')};\n"
                  "srv.boards.q = {jobs: [{id: '026-d', title: 'Reopened', stage: 'build', updatedAt: at(59)}], doneCount: 6, doneByLane: {standard: 6}};\n"
                  "srv.done = srv.done.filter(j => j.key !== 'q/026-d');\n"
                  "await poll(); await settle();\n"
                  "out.done = cardKeys(doneCol()); out.build = cardKeys(colOfBoard('build'));\n"
                  "out.copies = jobs.filter(j => j.key === 'q/026-d').map(j => j.stage);\n"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(got["kept"], 10)
        self.assertTrue(got["inJobs"])
        self.assertNotIn("q/026-d", got["done"])
        self.assertIn("q/025-d", got["done"])
        self.assertEqual(got["build"], ["q/026-d", "p/001-a"])
        self.assertEqual(got["copies"], ["build"])

    def test_goto_fetches_unloaded_target(self):
        submit = ("const goto = key => fire('actions', 'submit', {preventDefault() {}, submitter: {dataset: {}},"
                  " target: {dataset: {act: 'goto', key}, querySelector: () => null}});\n")
        got = run(BOARDS, submit +
                  "await goto('p/001-d'); await settle();\n"
                  "const out = {open: els.viewer.open, key: els.viewer.dataset.key, url: fetched.filter(u => u.includes('ids='))};\n"
                  "els.viewer.open = false; els.viewer.dataset.key = '';\n"
                  "await goto('p/404-x'); await settle();\n"
                  "out.missing = [els.viewer.open, els.status.textContent];\n"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(got["url"], ["api/done?project=p&ids=001-d"])
        self.assertEqual((got["open"], got["key"]), (True, "p/001-d"))
        self.assertEqual(got["missing"], [False, "Job not found."])

    def test_routing_log_only_for_active_and_shown_done(self):
        setup = BOARDS + """
srv.boards.p.jobs.push({id: "040-kid", title: "Kid", stage: "done", parent: "041-dad", routed: true, updatedAt: at(1)});
srv.done[17].routed = true;  // p/018-d: the newest, rendered on the first page
srv.done[0].routed = true;   // p/001-d: past the first page, never rendered
"""
        got = run(setup,
                  "await poll(); await settle(); await poll(); await settle();\n"
                  "const logs = () => fetched.filter(u => u.endsWith('routing.log'));\n"
                  "const out = {polled: logs()};\n"
                  "open(jobs.find(j => j.key === 'p/040-kid')); await settle(); open(jobs.find(j => j.key === 'p/040-kid')); await settle();\n"
                  "out.opened = logs().filter(u => u.includes('040-kid'));\n"
                  "console.log(JSON.stringify(out));")
        self.assertEqual(got["polled"], ["p/p/jobs/001-a/routing.log", "p/p/jobs/018-d/routing.log",
                                         "p/p/jobs/001-a/routing.log", "p/p/jobs/001-a/routing.log"])
        self.assertEqual(got["opened"], ["p/p/jobs/040-kid/routing.log"])


if __name__ == "__main__":
    unittest.main()
