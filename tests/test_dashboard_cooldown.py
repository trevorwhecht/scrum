import json, os, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"
NOW = 1796392380  # 2026-12-04 13:53:00 UTC (the node runs in TZ=UTC)
ETA = 1796393060  # 14:04:20: 11 min 20 s away, so ~12 min, about 2:05 PM
ERR = "Cool down didn't save. Try again."
SAFE = "TTR now"


def fn_body(text, name):
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 2]


def cool(key="", on=False, state="", pending=False, error=None):
    """One Mac's cool line right under its title, as coolLine draws it (job 1994): its Cool down / Resume work button
    (this Mac's keeps id="cooldown" and the hint; a shop Mac's names its worker), disabled with the spinner while its
    POST is out, then the error sentence after a failed click ("fresh" announces it once), then the state text."""
    label = "this Mac" if not key else "Shop Mac" if key == "shopmac" else f"Shop Mac {key}"
    who = ' id="cooldown" data-agent-hint="hint"' if not key else f' data-worker="{key}"'
    data_on, busy, alert = ' data-on="1"' if on else "", ' disabled aria-busy="true"' if pending else "", ' role="alert"'
    return (f'<span class="cool"><button class="btn" type="button"{who}{data_on}{busy} '
            f'aria-label="{"Resume work on" if on else "Cool down"} {label}">{"Resume work" if on else "Cool down"}</button>'
            + (f' <span class="error"{alert if error == "fresh" else ""}>{ERR}</span>' if error else "")
            + (f' <span class="cst">{state}</span>' if state else "") + "</span>")


HARNESS = """
const M = {min_free_ram_pct: 20, max_swap_pct: 25, min_free_disk_gb: 10, max_cpu_load_pct: 150, cpu_cores: 8,
  free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, cooldown: false, restart_waiting: [], eta_at: null};
const shop = (name, cooldown, extra) => ({name, free_ram_pct: 50, cpu_load_pct: 10, cpu_cores: 4, at: 1796392340,
  cooldown, restart_waiting: [], eta_at: null, ...extra});
const groups = () => els.machine.innerHTML.split('<span class="grp">').slice(1);
const heads = () => groups().map(g => g.indexOf(' <span class="ring') < 0 ? g : g.slice(0, g.indexOf(' <span class="ring')));
const cools = () => heads().filter(h => h.includes('<span class="cool">')).map(h => h.slice(h.indexOf('<span class="cool">')));
const fake = (key, on) => ({dataset: {...(key ? {worker: key} : {}), ...(on ? {on: '1'} : {})}, closest() { return this; }});
const settle = () => new Promise(r => setTimeout(r));
"""


def run_node(body, now=NOW):
    """Runs body (async) after renderMachine, the cool line and #machine's click handler, with the clock at `now`
    in TZ=UTC; post() is a stub whose answers the body resolves or rejects; returns the body's JSON output."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    line = lambda s: text[text.index(s):text.index("\n", text.index(s))]
    ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
    click = text[text.index('$("machine").addEventListener("click"'):]
    click = click[:click.index("\n});\n") + 5]
    script = (f"Date.now = () => {now} * 1000;\nconst document = {{activeElement: null}};\n"
              "const els = {machine: {hidden: false, innerHTML: '', querySelectorAll: () => [],"
              " addEventListener(type, f) { this.on = f; }}};\n"
              "const $ = id => els[id];\n"
              "const posts = [], post = (url, body, opts) => new Promise((ok, fail) => posts.push({url, body, opts, ok, fail}));\n"
              "const COOL_HINT = 'hint';\n"
              + "\n".join(line(s) for s in ("const esc = ", "const FETCH_TIMEOUT_MS = ", "const coolPending = ",
                                            "let machineLast = ", "const shopNoteOpen = ", "const rwsPending = "))
              + f"\n{ago}\n" + "".join(fn_body(text, f) + "\n" for f in ("machineLevel", "coolState", "coolLine", "restartLine", "renderMachine"))
              + "async " + fn_body(text, "restartClick")
              + click + "\n" + HARNESS + f"(async () => {{ {body} }})();")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True,
                                     env={**os.environ, "TZ": "UTC"}).stdout)


def ttr(text, tip):
    """The TTR span coolState draws while jobs still block a restart: the waiting job names only in its tooltip."""
    return f'<span class="ttd" role="img" aria-label="{tip}" title="{tip}">{text}</span>'


class CoolStateText(unittest.TestCase):
    """Trevor 2026-12-10: the state text under each Mac's button is only TTR, time till restart, styled like TTD;
    the jobs it waits on sit only in that text's tooltip and aria-label."""

    def test_ttr_minutes_and_clock(self):
        out = run_node(
            "const out = [coolState(true, ['p/618', 'q/<b>'], 1796393060), coolState(true, ['p/618'], 1796392410),\n"
            "  coolState(true, ['p/618'], 1796391780)];\n"
            "renderMachine({...M, cooldown: true, restart_waiting: ['p/618'], eta_at: 1796393060,\n"
            "  shop: [shop('shopmac', true, {restart_waiting: ['p/7'], eta_at: 1796393060})]});\n"
            "out.push(cools()); console.log(JSON.stringify(out));")
        self.assertEqual(out[:3], [
            '<span class="ttd" role="img" aria-label="Waiting on p/618, q/&lt;b&gt;" title="Waiting on p/618, q/&lt;b&gt;">TTR ~12 min · 2:05 PM</span>',
            '<span class="ttd" role="img" aria-label="Waiting on p/618" title="Waiting on p/618">TTR ~1 min · 1:54 PM</span>',
            '<span class="ttd" role="img" aria-label="Waiting on p/618" title="Waiting on p/618">TTR ~1 min · 1:53 PM</span>'],
                         "minutes rounded up, local 12-hour time; a passed ETA still reads ~1 min")
        self.assertEqual(out[3], [cool(on=True, state=ttr("TTR ~12 min · 2:05 PM", "Waiting on p/618")),
                                  cool("shopmac", on=True, state=ttr("TTR ~12 min · 2:05 PM", "Waiting on p/7"))],
                         "the same wording for the shop Mac")
        night = run_node("console.log(JSON.stringify(coolState(true, ['a/1'], 1796429070)));", now=1796428680)
        self.assertEqual(night, '<span class="ttd" role="img" aria-label="Waiting on a/1" title="Waiting on a/1">TTR ~7 min · 12:05 AM</span>')

    def test_ttr_unknown(self):
        out = run_node(
            "const out = [null, undefined, 'soon', NaN].map(eta => coolState(true, ['p/1', 'q/2'], eta));\n"
            "renderMachine({...M, cooldown: true, restart_waiting: ['p/1'], shop: [shop('mac2', true, {restart_waiting: ['p/9']})]});\n"
            "out.push(cools()); console.log(JSON.stringify(out));")
        self.assertEqual(out[:4], ['<span class="ttd" role="img" aria-label="Waiting on p/1, q/2" title="Waiting on p/1, q/2">TTR ?</span>'] * 4)
        self.assertEqual(out[4], [cool(on=True, state=ttr("TTR ?", "Waiting on p/1")),
                                  cool("mac2", on=True, state=ttr("TTR ?", "Waiting on p/9"))])

    def test_ttr_now(self):
        out = run_node(
            "const out = [coolState(true, [], 1796393060), coolState(true, [], null), coolState(false, ['p/1'], 1796393060),\n"
            "  coolState(true, undefined, null)];\n"
            "renderMachine({...M, cooldown: true, shop: [shop('shopmac', true), shop('mac2', false, {restart_waiting: ['p/3']})]});\n"
            "out.push(cools()); console.log(JSON.stringify(out));")
        self.assertEqual(out[:4], ["TTR now", "TTR now", "", "Cooling down"],
                         "no restart command; nothing while off; an older serve.py with no list says Cooling down")
        self.assertEqual(out[4], [cool(on=True, state="TTR now"), cool("shopmac", on=True, state="TTR now"), cool("mac2")])
        self.assertNotIn("shutdown", DASHBOARD.read_text()[DASHBOARD.read_text().index("function coolState("):]
                         .split("\n}\n", 1)[0])

    def test_waiting_names_only_in_tooltip(self):
        """Trevor's screenshot listed 23 job names over 8 lines: the names are never in the visible line."""
        out = run_node(
            "const names = Array.from({length: 23}, (_, i) => 'billmeez/' + (100 + i));\n"
            "renderMachine({...M, cooldown: true, restart_waiting: names, eta_at: 1796393060});\n"
            "const c = cools()[0], st = c.slice(c.indexOf('<span class=\"cst\">'));\n"
            "console.log(JSON.stringify([st.replace(/<[^>]*>/g, ''), st.match(/title=\"([^\"]*)\"/)[1], st.match(/aria-label=\"([^\"]*)\"/)[1]]));")
        tip = "Waiting on " + ", ".join(f"billmeez/{n}" for n in range(100, 123))
        self.assertEqual(out, ["TTR ~12 min · 2:05 PM", tip, tip])


RWS = {"on": False, "restart_at": None, "blocked": None, "by_hand": False}


def rws_box(key="", name="this Mac", checked=False):
    return (f' <label class="rws"><input type="checkbox" data-rws="{key}"{" checked" if checked else ""} '
            f'aria-label="Restart when safe on {name}"> Restart when safe</label>')


class RestartWhenSafeLine(unittest.TestCase):
    """Job 2018: the Restart when safe part of each cooling Mac's cool line."""

    def test_checkbox_beside_button_only_while_cooling(self):
        out = run_node(
            "const R = {on: false, restart_at: null, blocked: null, by_hand: false};\n"
            "renderMachine({...M, cooldown: true, restart_when_safe: R, shop: [shop('shopmac', true, {restart_when_safe: {...R, on: true}}),\n"
            "  shop('mac2', false, {restart_when_safe: R}), shop('old', true)]});\n"
            "console.log(JSON.stringify(cools()));")
        self.assertEqual(out[0], cool(on=True, state=SAFE).replace("</button>", "</button>" + rws_box(), 1))
        self.assertEqual(out[1], cool("shopmac", on=True, state=SAFE).replace(
            "</button>", "</button>" + rws_box("shopmac", "Shop Mac", True), 1))
        self.assertEqual(out[2], cool("mac2"), "cool down off: no option")
        self.assertEqual(out[3], cool("old", on=True, state=SAFE), "an older serve.py sends none: unchanged")

    def test_countdown_blocked_and_by_hand(self):
        out = run_node(
            "const R = {on: true, restart_at: 1796392441, blocked: null, by_hand: false};\n"
            "renderMachine({...M, cooldown: true, restart_when_safe: R, shop: [shop('a', true, {restart_when_safe: {...R, on: false, restart_at: null, blocked: 'Restart command failed'}}),\n"
            "  shop('b', true, {restart_when_safe: {...R, on: false, restart_at: null, by_hand: true}}),\n"
            "  shop('c', true, {restart_when_safe: {...R, restart_at: 1796392380}})]});\n"
            "console.log(JSON.stringify(cools()));")
        self.assertIn('<span class="rws-note">Restarting in 61 s</span> <button class="btn" type="button" data-rws="" data-cancel="1" '
                      'aria-label="Cancel restart of this Mac">Cancel</button>', out[0])
        self.assertNotIn("<input", out[0])
        self.assertIn(rws_box("a", "Shop Mac a") + ' <span class="error">Restart command failed</span>', out[1])
        self.assertIn('</button> <span class="rws-note">Restart by hand</span>', out[2])
        self.assertNotIn("<input", out[2])
        self.assertIn("Restarting in 0 s", out[3])

    def test_click_posts_and_cancel_posts_off(self):
        out = run_node(
            "const R = {on: false, restart_at: null, blocked: null, by_hand: false};\n"
            "renderMachine({...M, cooldown: true, restart_when_safe: R, shop: [shop('shopmac', true, {restart_when_safe: R})]}); const out = {};\n"
            "els.machine.on({target: {dataset: {rws: ''}, checked: true, closest() { return this; }}}); out.asked = cools()[0].includes(' checked');\n"
            "out.post = [posts[0].url, posts[0].body, posts[0].opts.signal instanceof AbortSignal];\n"
            "posts[0].ok({on: true}); await settle();\n"
            "renderMachine({...machineLast, restart_when_safe: {...R, on: true, restart_at: 1796392441}});\n"
            "els.machine.on({target: {dataset: {rws: 'shopmac', cancel: '1'}, closest() { return this; }}});\n"
            "out.cancel = [posts[1].url, posts[1].body];\n"
            "console.log(JSON.stringify(out));")
        self.assertTrue(out["asked"], "the ticked box shows at once")
        self.assertEqual(out["post"], ["api/restart-when-safe", {"on": True}, True])
        self.assertEqual(out["cancel"], ["api/restart-when-safe", {"worker": "shopmac", "on": False}])

    def test_failed_post_reverts_with_sentence_and_old_answer_is_dropped(self):
        out = run_node(
            "const R = {on: false, restart_at: null, blocked: null, by_hand: false};\n"
            "renderMachine({...M, cooldown: true, restart_when_safe: R}); const out = {};\n"
            "const click = checked => els.machine.on({target: {dataset: {rws: ''}, checked, closest() { return this; }}});\n"
            "click(true); click(false);\n"
            "posts[1].ok({on: false}); await settle(); posts[0].ok({on: true}); await settle();\n"
            "out.late = [machineLast.restart_when_safe.on, cools()[0].includes(' checked')];\n"
            "click(true); posts[2].fail(new Error('x')); await settle();\n"
            "out.fail = [cools()[0].includes(' checked'), cools()[0].includes('Restart when safe didn\\'t save. Try again.')];\n"
            "console.log(JSON.stringify(out));")
        self.assertEqual(out["late"], [False, False], "the older answer never overwrites the newer click")
        self.assertEqual(out["fail"], [False, True])


class CooldownClicks(unittest.TestCase):
    """Job 1994: both Macs' buttons show the clicked state at once, keep it through the 2 s poll, and revert with one
    plain sentence when the POST fails or never answers."""

    def test_click_shows_new_state_before_answer(self):
        out = run_node(
            "renderMachine({...M, restart_waiting: ['p/1'], shop: [shop('shopmac', true)]}); const out = {};\n"
            "els.machine.on({target: fake('', false)}); out.mac = cools();\n"
            "els.machine.on({target: fake('shopmac', true)}); out.both = cools();\n"
            "out.posts = posts.map(p => [p.url, p.body, p.opts?.signal instanceof AbortSignal]);\n"
            "posts[0].ok({cooldown: true}); await settle(); out.macDone = cools();\n"
            "posts[1].ok({cooldown: false, worker: 'shopmac'}); await settle(); out.shopDone = cools();\n"
            "console.log(JSON.stringify(out));")
        self.assertEqual(out["mac"], [cool(on=True, pending=True, state=ttr("TTR ?", "Waiting on p/1")),
                                      cool("shopmac", on=True, state=SAFE)],
                         "the label flips at once, disabled with the spinner, before any answer")
        self.assertEqual(out["both"], [cool(on=True, pending=True, state=ttr("TTR ?", "Waiting on p/1")),
                                       cool("shopmac", pending=True)])
        self.assertEqual(out["posts"], [["api/cooldown", {"on": True}, True],
                                        ["api/cooldown", {"worker": "shopmac", "on": False}, True]],
                         "the opposite of the shown state, each POST with a timeout signal")
        self.assertEqual(out["macDone"], [cool(on=True, state=ttr("TTR ?", "Waiting on p/1")), cool("shopmac", pending=True)])
        self.assertEqual(out["shopDone"], [cool(on=True, state=ttr("TTR ?", "Waiting on p/1")), cool("shopmac")])

    def test_click_error_reverts_with_sentence(self):
        out = run_node(
            "const poll = () => renderMachine({...M, shop: [shop('shopmac', false)]}); poll(); const out = {};\n"
            "els.machine.on({target: fake('', false)}); posts[0].fail(new TypeError('Failed to fetch')); await settle();\n"
            "out.network = [cools(), els.machine.innerHTML.includes('Failed to fetch')];\n"
            "poll(); out.polled = cools();\n"
            "els.machine.on({target: fake('', false)}); out.retry = cools();\n"
            "posts[1].fail(Object.assign(new Error('HTTP 500'), {status: 500})); await settle();\n"
            "out.http = [cools(), els.machine.innerHTML.includes('HTTP 500')];\n"
            "els.machine.on({target: fake('shopmac', false)}); posts[2].fail(new DOMException('timed out', 'TimeoutError'));\n"
            "await settle(); out.shop = cools(); console.log(JSON.stringify(out));")
        self.assertEqual(out["network"], [[cool(error="fresh"), cool("shopmac")], False],
                         "the label reverts and one plain sentence shows beside it, never Failed to fetch")
        self.assertEqual(out["polled"], [cool(error="plain"), cool("shopmac")], "a poll keeps it and does not announce it again")
        self.assertEqual(out["retry"], [cool(on=True, pending=True, state=SAFE), cool("shopmac")], "the next click clears it")
        self.assertEqual(out["http"], [[cool(error="fresh"), cool("shopmac")], False], "a non-200 answer reads the same")
        self.assertEqual(out["shop"], [cool(error="plain"), cool("shopmac", error="fresh")], "a shop Mac's timeout too")

    def test_pending_survives_meter_rerender(self):
        out = run_node(
            "const poll = () => renderMachine({...M, shop: [shop('a', false), shop('b', true)]}); poll(); const out = {};\n"
            "els.machine.on({target: fake('', false)}); els.machine.on({target: fake('', false)});\n"
            "poll(); out.polled = cools(); out.count = posts.length;\n"
            "els.machine.on({target: fake('a', false)}); els.machine.on({target: fake('b', true)});\n"
            "posts[2].ok({cooldown: false, worker: 'b'}); await settle(); out.bFirst = cools();\n"
            "posts[1].ok({cooldown: true, worker: 'a'}); await settle(); posts[0].ok({cooldown: true}); await settle();\n"
            "out.done = cools(); els.machine.on({target: {closest: () => null}}); out.total = posts.length;\n"
            "console.log(JSON.stringify(out));")
        self.assertEqual(out["polled"], [cool(on=True, pending=True, state=SAFE), cool("a"), cool("b", on=True, state=SAFE)],
                         "the poll still says off, but the clicked state and spinner stay until the answer")
        self.assertEqual(out["count"], 1, "a second click while the POST is out sends nothing")
        self.assertEqual(out["bFirst"], [cool(on=True, pending=True, state=SAFE), cool("a", on=True, pending=True, state=SAFE),
                                         cool("b")], "b's answer first: a and this Mac still wait")
        self.assertEqual(out["done"], [cool(on=True, state=SAFE), cool("a", on=True, state=SAFE), cool("b")])
        self.assertEqual(out["total"], 3, "a click outside a button posts nothing")

    def test_focus_returns_without_scrolling(self):
        """The 2 s poll redraw and the click's answer give focus back to the focused button (this Mac's or a shop
        Mac's) without scrolling the page to the header."""
        out = run_node(
            "const calls = [], btns = ['', 'b', 'a'].map(w => ({dataset: w ? {worker: w} : {}, focus(o) { calls.push([w, o]); }}));\n"
            "els.machine.querySelectorAll = () => btns;\n"
            "renderMachine({...M, shop: [shop('a', false), shop('b', false)]});\n"
            "const t = fake('', false); document.activeElement = t; els.machine.on({target: t}); document.activeElement = null;\n"
            "posts[0].ok({cooldown: true}); await settle();\n"
            "console.log(JSON.stringify(calls));")
        self.assertEqual(out, [["", {"preventScroll": True}]], "the disabled redraw dropped focus; the answer gives it back")
        polled = run_node(
            "const calls = [], btns = ['', 'b', 'a'].map(w => ({dataset: w ? {worker: w} : {}, focus(o) { calls.push([w, o]); }}));\n"
            "els.machine.querySelectorAll = () => btns;\n"
            "document.activeElement = {matches: s => s === '#machine .cool .btn', dataset: {worker: 'a'}};\n"
            "renderMachine({...M, shop: [shop('a', false), shop('b', false)]});\n"
            "document.activeElement = {matches: s => s === '#machine .cool .btn', dataset: {}};\n"
            "renderMachine({...M, shop: [shop('a', false), shop('b', false)]});\n"
            "console.log(JSON.stringify(calls));")
        self.assertEqual(polled, [["a", {"preventScroll": True}], ["", {"preventScroll": True}]])

    def test_board_refocus_never_scrolls(self):
        """renderBoard's focus restores ([data-more], [data-kids-more], [data-roadmap]) pass preventScroll."""
        body = fn_body(DASHBOARD.read_text(), "render")
        calls = re.findall(r"\.focus\(([^)]*)\)", body)
        self.assertEqual(len(calls), 3)
        self.assertEqual(set(calls), {"{preventScroll: true}"})


class CooldownLayout(unittest.TestCase):
    """Job 1994: one cool line per Mac right under its title in #machine; nothing of cool down is left in the header."""

    def test_button_under_each_mac_title(self):
        out = run_node(
            "renderMachine({...M, cooldown: true, shop: [shop('shopmac', false), {name: 'mac2', at: 1796392340, cooldown: false}],\n"
            "  ttd: {hours: 5, items: 2, points: 3, pts_per_hour: 1, at: 1796392000}});\n"
            "console.log(JSON.stringify(heads()));")
        self.assertEqual(out[:3], ['<span class="ttl">This Mac</span> ' + cool(on=True, state=SAFE),
                                   '<span class="ttl">Shop Mac</span> ' + cool("shopmac"),
                                   '<span class="ttl">Shop Mac mac2</span> ' + cool("mac2")],
                         "the title, then that Mac's button and state text, then its rings")
        self.assertNotIn('class="cool"', out[3], "TTD has no button")
        render = fn_body(DASHBOARD.read_text(), "renderMachine")
        self.assertEqual(sorted(re.findall(r"coolLine\(([^,]*),", render)), ['""', "s.name"],
                         "one shared function draws this Mac's line and each shop Mac's")
        self.assertNotIn("<button", render)

    def test_cooldown_not_in_menu(self):
        text = DASHBOARD.read_text()
        header = text[text.index("<header>"):text.index("</header>")]
        for gone in ('id="cooldown"', 'id="softCooldown"', 'id="cooldownState"'):
            self.assertNotIn(gone, header, gone)
        self.assertNotIn("function renderCooldown(", text)
        self.assertNotIn("renderCooldown", fn_body(text, "poll"))
        for gone in ("#softCooldown", "#cooldownState", '$("cooldown").addEventListener', '$("softCooldown")'):
            self.assertNotIn(gone, text, gone)
        self.assertIn("#machine .btn{min-height:44px;min-width:44px}", text, "a 44x44 tap target for every Mac's button")
        click = text[text.index('$("machine").addEventListener("click"'):]
        self.assertIn('e.target.closest("#cooldown, button[data-worker]")', click[:click.index("\n});\n")])
        self.assertIn('act === "resume" ? {manual: true, cooldown_bypass: true}', text, "the Play/Resume form still marks the click manual")

    def test_hints_name_the_new_meaning(self):
        text = DASHBOARD.read_text()
        hint = text[text.index("const COOL_HINT = "):text.index("\n", text.index("const COOL_HINT = "))]
        for phrase in ("finish their current agent step and park at their next column", "auto_resume restarts each parked job",
                       "cooldown_boot_end", '{\\"cooldown_bypass\\": true}', "The cloud runner is never held", ERR, "TTR ~12 min · 2:05 PM", "Waiting on onewitharts/1998"):
            self.assertIn(phrase, hint, phrase)
        for gone in ("holds only new work", "never parks", "Soft cool down", "menu", "Safe to restart"):
            self.assertNotIn(gone, hint, gone)
        header = text[text.index("<header>"):text.index("</header>")]
        menu_btn = re.search(r'<button class="btn" id="menuBtn"[^>]*>', header).group(0)
        self.assertIn("(Rank, volume, Backlog, Digest, Notes, Pipelines, AI-Settings, Checks, Chats, GitHub)", menu_btn)
        self.assertNotIn("Cool down,", menu_btn)
        self.assertNotIn("Soft cool down", menu_btn)
        meter = re.search(r'<span id="machine"[^>]*>', header).group(0)
        self.assertNotIn("ends with its own Cool down button", meter)
        self.assertIn("right under each Mac's title", meter)


if __name__ == "__main__":
    unittest.main()
