import json, os, re, shutil, subprocess, unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum" / "dashboard.html"
NOW = 1763460000  # 2025-11-18 10:00 UTC
S = {"min_free_ram_pct": 20, "max_swap_pct": 25, "min_free_disk_gb": 10, "max_cpu_busy_pct": 90,
     "max_cpu_load_pct": 150, "cpu_cores": 8}
CPU_NONE = ('<span class="ring none" role="img" style="--pct:0" aria-label="CPU load — of 8 cores · busy — · limit 150%" '
            'title="CPU load — of 8 cores · busy — · limit 150%">—</span><span class="lbl">CPU</span>')


def G(inner):
    """One meter group (This Mac, a shop Mac, Claude, Codex): groups sit side by side and stack as wholes when a row is narrow."""
    return f'<span class="grp">{inner}</span>'


def T(title, inner):
    """One titled group: its plain title (uppercased by CSS), a space, then its readings."""
    return G(f'<span class="ttl">{title}</span> {inner}')


COOL0 = ('<span class="cool"><button class="btn" type="button" id="cooldown" data-agent-hint="hint" aria-label="Cool down this Mac">'
         'Cool down</button></span>')  # job 1994: This Mac's cool line right under its title, cool down off


def MAC(inner):
    return T("This Mac", COOL0 + " " + inner)


def L(label="", line=""):
    """A ring's label stacked over its sparkline, beside the ring."""
    return f'<span class="lbl">{label}{line}</span>'


def acct(lvl, pct, text, cap=90, title=""):
    """One account's usage: its bar (fill pct, tick at cap), its reading, then its reset text (job 1225: three grid cells)."""
    read, _, reset = text.partition(" resets ")
    tattr = f' title="{title}"' if title else ""
    return (f'<span class="acct {lvl}"{tattr}><span class="bar" style="--pct:{pct};--cap:{cap}"></span>'
            f' <span class="rd">{read}</span>' + (f' <span class="rs">resets {reset}</span>' if reset else "") + '</span>')


def spark(points):
    return (f'<svg class="spark" width="40" height="14" viewBox="0 0 40 14" aria-hidden="true"><polyline points="{points}"/></svg>')


def fn_body(text, name):
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 2]


def meter_globals(text):
    """renderMachine's globals: nothing focused, no Cool down POST in flight and no failed one (jobs 1185, 1994), and
    each Mac's cool line (coolState, coolLine) with a stub hint."""
    line = lambda s: text[text.index(s):text.index("\n", text.index(s))]
    return ("const document = {activeElement: null};\nconst COOL_HINT = 'hint';\n" + line("const coolPending = ") + "\n" + line("const rwsPending = ") + "\n"
            + line("let machineLast = ") + "\n" + line("const shopNoteOpen = ") + "\n"
            + fn_body(text, "coolState") + "\n" + fn_body(text, "coolLine") + "\n" + fn_body(text, "restartLine") + "\n")


def SHOP(worker, inner):
    """A shop Mac's group (job 1994): titled Shop Mac (alias shopmac) or Shop Mac <alias>, then its own Cool down button
    on its cool line right under the title, then its readings."""
    label = "Shop Mac" if worker == "shopmac" else f"Shop Mac {worker}"
    return T(label, f'<span class="cool"><button class="btn" type="button" data-worker="{worker}" aria-label="Cool down {label}">'
                    f'Cool down</button></span> {inner}')


class MachineMeter(unittest.TestCase):
    def test_meters_poll_on_their_own_timer(self):
        """Job 2089: setInterval(single(poll)) skips every tick while a poll awaits a slow board.json, so api/machine has
        its own 2 s timer, first run before the first poll, with one request in flight."""
        text = DASHBOARD.read_text()
        self.assertIn("setInterval(pollMachine, 2000);", text)
        self.assertLess(text.index("pollMachine();"), text.index("\npoll();\n"), "meters fetch before the first poll")
        self.assertIn('getJson("api/closed-chats", []).then(renderClosedChats)', fn_body(text, "poll"))

    def test_machine_meter_markup_and_poll(self):
        text = DASHBOARD.read_text()
        header = text[text.index("<header>"):text.index("</header>")]
        meter = re.search(r'<span id="machine"[^>]*>', header)
        self.assertIsNotNone(meter, "the meter sits in <header>")
        self.assertIn(" hidden", meter.group(0), "hidden until the first good fetch")
        self.assertRegex(meter.group(0), r'data-agent-hint="[^"]*20%[^"]*25%[^"]*10 GB[^"]*300%')
        self.assertIn("5-minute load average", meter.group(0), "the hint names the CPU ring's reading")
        self.assertIn("of all cores", meter.group(0))
        self.assertNotIn("usage.json", meter.group(0), "row 1 is the computers only: AI usage is row 2's hint")
        self.assertIn("read over ssh in the background at most every 30 s", meter.group(0), "the hint names the shop rings")
        self.assertIn("a grey — ring after a Shop Mac title means that shop Mac did not answer", meter.group(0))
        self.assertIn("each group titled (This Mac, then Shop Mac, with the worker's alias after it for any worker but shopmac) and "
                      "every ring labelled RAM or CPU", meter.group(0))
        self.assertIn("a sparkline of its last 30 minutes", meter.group(0), "the hint names the sparklines")
        ai = re.search(r'<button class="btn" id="aiUsage" type="button" hidden aria-haspopup="dialog"[^>]*>', header)
        self.assertIsNotNone(ai, "row 2 is a static button in <header>, hidden until it has something to show")
        self.assertIn("usage.json", ai.group(0), "the hint names the Claude bars' source")
        self.assertIn("Trevor's Play and Resume are never tapered", ai.group(0))
        self.assertIn("as in main 49% resets Sat 5 PM, each account's bar starting its reading with no · between", ai.group(0),
                      "the hint names the per-account usage reading with its reset")
        self.assertNotIn("Claude's 5h and 7d used %", ai.group(0), "the header has no Claude 5h reading")
        self.assertIn("a bar filled to its weekly used %, with a tick at its reserve", ai.group(0), "the hint names the usage bars")
        self.assertIn("Codex 5h and weekly used % and reset time, from the newest Codex rollout file", ai.group(0))
        self.assertIn("refreshed every 60 s", ai.group(0))
        self.assertIn("Opens the Usage dialog", ai.group(0))
        self.assertLess(header.index('id="machine"'), header.index('id="aiUsage"'), "row 1 sits above row 2")
        meters = header[header.index('<div id="meters">'):header.index('<div id="controls">')]
        self.assertIn('id="machine"', meters)
        self.assertIn('id="aiUsage"', meters)
        ra = fn_body(text, "renderActions")
        self.assertIn('''job.play_queued ? '<p class="note" role="status">queued, starts next</p>' : ""''', ra,
                      "the queued text is a neutral note drawn from the flag, so a re-render keeps it")
        self.assertIn('<p class="error" role="alert"></p>', ra, "the empty error slot stays for failed clicks")
        self.assertNotRegex(ra, r'role="alert">[^<]*queued')
        poll = fn_body(text, "poll")
        self.assertNotIn("api/machine", poll, "job 2089: a poll awaiting a slow board never holds the meters")
        pm = fn_body(text, "pollMachine")
        self.assertIn('(pollMachine.inFlight ||= getJson("api/machine"', pm, "one request in flight per tab")
        self.assertIn(', null).finally(() => { pollMachine.inFlight = null; })).then(m => { renderMachine(m); renderAiUsage(m); reloadIfStale(m); })', pm)
        render = fn_body(text, "renderMachine")
        self.assertIn("el.hidden = false", render, "a failed or 404 fetch (null) keeps the meter, showing —")
        self.assertIn("if (!el) return", render, "tolerates a missing element")
        self.assertIn('"—"', render)
        self.assertEqual(render.count('class="ring '), 1, "RAM and CPU rings share one ring helper")

    def test_machine_meter_levels(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        cases = [[14, "ram"], [25, "ram"], [40, "ram"], [30, "swap"], [20, "swap"], [5, "swap"],
                 [5, "disk"], [15, "disk"], [100, "disk"], [None, "ram"],
                 [160, "cpu"], [145, "cpu"], [150, "cpu"], [140, "cpu"], [40, "cpu"], [None, "cpu"]]
        script = (f"const $ = () => globalThis.el;\n{meter_globals(text)}{esc}\n{fn_body(text, 'machineLevel')}\n{fn_body(text, 'usagePart')}\n"
                  f"{fn_body(text, 'renderMachine')}\n"
                  f"const s = {json.dumps(S)};\n"
                  f"const levels = {json.dumps(cases)}.map(([v, k]) => machineLevel(v, k, s));\n"
                  "globalThis.el = {hidden: false, innerHTML: ''};\n"
                  "renderMachine({...s, free_ram_pct: 34.4, swap_pct: null, free_disk_gb: 120.2, verdict: null});\n"
                  "const ok = [el.hidden, el.innerHTML];\n"
                  "renderMachine({...s, free_ram_pct: 14, swap_pct: 3, free_disk_gb: 50, verdict: 'free RAM 14% (< 20%)'});\n"
                  "const bad = el.innerHTML;\n"
                  "const acc = v => [{name: 'main', seven_day_pct: v, resets_at: null, max_pct: 90}];\n"
                  "const use = [{accounts: acc(40), allowance: 1}, {accounts: acc(null), allowance: 0},\n"
                  "  {accounts: acc(12), allowance: null}, 'unknown']\n"
                  "  .map(u => { renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, usage: u});\n"
                  "              return el.innerHTML; });\n"
                  "renderMachine({...s, free_ram_pct: 14, swap_pct: 1, free_disk_gb: 100, verdict: 'free RAM 14% (< 20%)', usage: 'unknown'});\n"
                  "const order = el.innerHTML;\n"
                  "const rings = [25, null].map(v => { renderMachine({...s, free_ram_pct: v, swap_pct: 1, free_disk_gb: 100, verdict: null});\n"
                  "                                  return el.innerHTML; });\n"
                  "renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: '15 sessions running (ceiling 14)'});\n"
                  "const sessions = el.innerHTML;\n"
                  "renderMachine({...s, free_ram_pct: 40, swap_pct: 29.3, free_disk_gb: 100, verdict: 'swap used 29.3% of RAM (> 25%)'});\n"
                  "const swap = el.innerHTML;\n"
                  "renderMachine({...s, free_ram_pct: 72, swap_pct: 37.1, free_disk_gb: 100, verdict: null});\n"
                  "const stale = el.innerHTML;\n"
                  "renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, cpu_load_pct: 168.4, cpu_busy_pct: 51, verdict: 'CPU load 168% of 8 cores (> 150%)'});\n"
                  "const cpu = el.innerHTML;\n"
                  "renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, cpu_load_pct: 144.6, verdict: null});\n"
                  "const cpuNear = el.innerHTML;\n"
                  "renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 8.1, verdict: 'free disk 8.1 GB (< 10 GB)'});\n"
                  "const disk = el.innerHTML;\n"
                  "renderMachine(null);\n"
                  "console.log(JSON.stringify({levels, ok, bad, gone: [el.hidden, el.innerHTML], use, order, rings, sessions, swap, stale, cpu, cpuNear, disk}));")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["levels"], ["danger", "low", "ok", "danger", "low", "ok", "danger", "low", "ok", "ok",
                                         "danger", "low", "low", "ok", "ok", "none"])
        self.assertEqual(out["ok"], [False, MAC('<span class="ring ok" role="img" style="--pct:66" aria-label="RAM 34% free · swap —" title="RAM 34% free · swap —">34%</span><span class="lbl">RAM</span> '
                                              + CPU_NONE + ' <span class="ok">disk 120 GB</span>')])
        self.assertEqual(out["bad"], MAC('<span class="ring danger" role="img" style="--pct:86" aria-label="RAM 14% free · swap 3%" title="RAM 14% free · swap 3%">14%</span><span class="lbl">RAM</span> '
                                       + CPU_NONE + ' <span class="ok">disk 50 GB</span>'), "the red ring already shows the RAM verdict")
        self.assertEqual(out["gone"], [False, '<span class="danger" title="Couldn\'t load machine status.">—</span>'])
        base = MAC('<span class="ring ok" role="img" style="--pct:60" aria-label="RAM 40% free · swap 1%" title="RAM 40% free · swap 1%">40%</span><span class="lbl">RAM</span> ' + CPU_NONE + ' <span class="ok">disk 100 GB</span>')
        self.assertEqual(out["use"], [base] * 4, "row 1 never shows Claude usage: that is row 2 (aiUsageHtml)")
        self.assertEqual(out["order"], MAC('<span class="ring danger" role="img" style="--pct:86" aria-label="RAM 14% free · swap 1%" title="RAM 14% free · swap 1%">14%</span><span class="lbl">RAM</span> '
                                           + CPU_NONE + ' <span class="ok">disk 100 GB</span>'))
        tail = ' ' + CPU_NONE + ' <span class="ok">disk 100 GB</span>'
        self.assertEqual(out["rings"], [MAC('<span class="ring low" role="img" style="--pct:75" aria-label="RAM 25% free · swap 1%" title="RAM 25% free · swap 1%">25%</span><span class="lbl">RAM</span>' + tail),
                                        MAC('<span class="ring none" role="img" style="--pct:0" aria-label="RAM — · swap 1%" title="RAM — · swap 1%">—</span><span class="lbl">RAM</span>' + tail)])
        self.assertEqual(out["sessions"], base, "no trailing verdict text (Trevor 2026-11-18: it wrapped the meter)")
        self.assertEqual(out["swap"], MAC('<span class="ring danger" role="img" style="--pct:60" aria-label="RAM 40% free · swap 29%" title="RAM 40% free · swap 29%">40%</span><span class="lbl">RAM</span>'
                                        + ' ' + CPU_NONE + ' <span class="ok">disk 100 GB</span>'), "swap has no text: it turns the ring red and sits in its tooltip")
        self.assertEqual(out["stale"], MAC('<span class="ring low" role="img" style="--pct:28" aria-label="RAM 72% free · swap 37%" title="RAM 72% free · swap 37%">72%</span><span class="lbl">RAM</span>'
                                         + ' ' + CPU_NONE + ' <span class="ok">disk 100 GB</span>'), "stale swap past 25% with no swap verdict turns the ring yellow, not red")
        ring40 = '<span class="ring ok" role="img" style="--pct:60" aria-label="RAM 40% free · swap 1%" title="RAM 40% free · swap 1%">40%</span><span class="lbl">RAM</span>'
        self.assertEqual(out["cpu"], MAC(ring40 + ' <span class="ring danger" role="img" style="--pct:100" aria-label="CPU load 168% of 8 cores · busy 51% · limit 150%" '
                                       'title="CPU load 168% of 8 cores · busy 51% · limit 150%">2x</span><span class="lbl">CPU</span> <span class="ok">disk 100 GB</span>'),
                         "the red CPU ring already shows the CPU verdict")
        self.assertEqual(out["cpuNear"], MAC(ring40 + ' <span class="ring low" role="img" style="--pct:100" aria-label="CPU load 145% of 8 cores · busy — · limit 150%" '
                                           'title="CPU load 145% of 8 cores · busy — · limit 150%">1x</span><span class="lbl">CPU</span> <span class="ok">disk 100 GB</span>'))

        self.assertEqual(out["disk"], MAC(ring40 + ' ' + CPU_NONE + ' <span class="danger">disk 8 GB, launches wait for 10 GB free</span>'),
                         "a red disk reading says launches wait on it and names the limit")
        meter = re.search(r'<span id="machine"[^>]*>', text).group(0)
        self.assertIn("launches wait for 10 GB free", meter, "the hint names the disk segment's wait text")

    def test_machine_meter_no_server_slow(self):
        text = DASHBOARD.read_text()
        meter = re.search(r'<span id="machine"[^>]*>', text).group(0)
        self.assertNotIn("Server slow", meter)
        self.assertNotIn("Trailing red text", meter)
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        slow = {"routes": {"GET /a": {"p95_ms": 2400, "count": 9}}, "disconnects": 3, "slow": True, "worst": "GET /a"}
        script = (f"const $ = () => globalThis.el;\n{meter_globals(text)}{esc}\n{fn_body(text, 'machineLevel')}\n{fn_body(text, 'usagePart')}\n"
                  f"{fn_body(text, 'renderMachine')}\n"
                  f"const s = {json.dumps(S)};\n"
                  "globalThis.el = {hidden: false, innerHTML: ''};\n"
                  f"renderMachine({{...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, server: {json.dumps(slow)}}});\n"
                  "console.log(JSON.stringify(el.innerHTML));")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        base = MAC('<span class="ring ok" role="img" style="--pct:60" aria-label="RAM 40% free · swap 1%" title="RAM 40% free · swap 1%">40%</span><span class="lbl">RAM</span> '
                 + CPU_NONE + ' <span class="ok">disk 100 GB</span>')
        self.assertEqual(out, base, "an old server's slow flag adds no text to the meter")

    def test_machine_meter_fable_text(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        u = {"accounts": [{"name": "main", "seven_day_pct": 20, "resets_at": None, "max_pct": 90}], "allowance": None}
        cases = [{**u, "fable": "warn", "fable_account": "owa"}, {**u, "fable": "paused", "fable_account": "main"},
                 {**u, "fable": "paused"}, {**u, "fable": "ok"}, u, {**u, "fable": "unknown"}, "unknown"]
        script = (f"{esc}\n{fn_body(text, 'usagePart')}\n"
                  f"console.log(JSON.stringify({json.dumps(cases)}.map(usagePart)));")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        plain = acct("ok", 20, "main 20%")
        self.assertEqual(out, [plain + ' <span class="low">Fable near limit (owa)</span>',
                               plain + ' <span class="danger">Fable paused (main), using Opus</span>',
                               plain + ' <span class="danger">Fable paused (main), using Opus</span>',
                               plain, plain, plain, '<span class="ok">usage: unknown</span>'])
        hint = re.search(r'<button class="btn" id="aiUsage"[^>]*>', text).group(0)
        self.assertRegex(hint, r'Fable[^"]*65%[^"]*75%[^"]*80%[^"]*85%')

    def test_machine_meter_stale_reading(self):
        """Job 1589: a stale account shows its % with "stale" and its age, never orange or red; null % stays a dash."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        now = 1763460000
        a = {"name": "owa", "seven_day_pct": 99, "resets_at": None, "max_pct": 90, "as_of": now - 3 * 3600 - 60, "stale": True}
        fresh = {**a, "stale": False, "as_of": now - 130, "resets_at": now + 4 * 3600}
        cases = [{"accounts": [a], "allowance": None}, {"accounts": [{**a, "stale": False}], "allowance": None},
                 {"accounts": [{**a, "seven_day_pct": None}], "allowance": None},
                 {"accounts": [fresh], "allowance": None}, {"accounts": [{**fresh, "resets_at": None}], "allowance": None},
                 {"accounts": [{**fresh, "resets_at": None, "as_of": None}], "allowance": None},
                 {"accounts": [{k: v for k, v in fresh.items() if k not in ("as_of", "resets_at")}], "allowance": None}]
        fns = "".join(fn_body(text, f) + "\n" for f in ("heldUntilText", "resetText", "usagePart"))
        script = (f"Date.now = () => {now} * 1000;\n{esc}\n{ago}\n{fns}"
                  f"console.log(JSON.stringify({json.dumps(cases)}.map(usagePart)));")
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True,
                                        env={**os.environ, "TZ": "UTC"}).stdout)
        self.assertEqual(out, [acct("ok", 99, "owa 99% stale 3h", title="updated 3h ago"),
                               acct("danger", 99, "owa 99%", title="updated 3h ago"),
                               acct("ok", 0, "owa —", title="updated 3h ago"),
                               acct("danger", 99, "owa 99% resets Tue 2 PM", title="resets 14:00 · updated 2m ago"),
                               acct("danger", 99, "owa 99%", title="updated 2m ago"),
                               acct("danger", 99, "owa 99%"), acct("danger", 99, "owa 99%")])

    def node_meter(self, body):
        """Runs `body` after the meter's functions, with the clock at NOW (2025-11-18 10:00 UTC) in TZ=UTC."""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = text[text.index("const esc = "):text.index("\n", text.index("const esc = "))]
        ago = text[text.index("const ago = "):text.index("\n};\n", text.index("const ago = ")) + 3]
        script = (f"Date.now = () => {NOW} * 1000;\nconst $ = () => globalThis.el;\nglobalThis.el = {{hidden: false, innerHTML: ''}};\n"
                  f"{meter_globals(text)}{esc}\n{ago}\n" + "".join(fn_body(text, f) + "\n" for f in ("machineLevel", "heldUntilText", "resetText", "usagePart",
                                                                                         "aiUsageHtml", "renderMachine"))
                  + f"const s = {json.dumps(S)};\n{body}")
        return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True,
                                         env={**os.environ, "TZ": "UTC"}).stdout)

    def test_machine_meter_usage_per_account(self):
        """Row 2's Claude tiles: each account's bar, then its name, % and visible reset day and time; owa's in its own
        Claude owa tile (job 1994)."""
        reset = NOW + 4 * 3600 + 300  # Tue 14:05
        main = {"name": "main", "seven_day_pct": 49, "resets_at": reset, "max_pct": 90}
        owa = {"name": "owa", "seven_day_pct": 90, "resets_at": NOW + 86000, "max_pct": 90}
        cases = [{"accounts": [main, owa], "allowance": None, "fable": "ok", "hold_until": None},
                 {"accounts": [{**main, "seven_day_pct": 80}, {**owa, "seven_day_pct": 79.4}], "allowance": None},
                 {"accounts": [{**main, "seven_day_pct": 95}, {**owa, "seven_day_pct": None, "resets_at": None}],
                  "allowance": 0, "hold_until": reset, "fable": "paused"},
                 {"accounts": [{**main, "max_pct": 85, "seven_day_pct": 75.2, "name": "<b>"}], "allowance": 2},
                 {"accounts": [{**main, "seven_day_pct": 104.4}], "allowance": None}]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(u => aiUsageHtml(u))));")
        main_r, owa_r = "resets Tue 2:05 PM", "resets Wed 9:53 AM"
        main_t, owa_t = (lambda x: T("Claude main", x)), (lambda x: T("Claude owa", x))
        self.assertEqual(out, [
            # Parts are joined by a space, never a "·", so no separator is left dangling at a line end when the group wraps.
            main_t(acct("ok", 49, f"main 49% {main_r}", title="resets 14:05")) + owa_t(acct("danger", 90, f"owa 90% {owa_r}", title="resets 09:53")),
            main_t(acct("low", 80, f"main 80% {main_r}", title="resets 14:05")) + owa_t(acct("ok", 79, f"owa 79% {owa_r}", title="resets 09:53")),
            main_t(acct("danger", 95, f"main 95% {main_r}", title="resets 14:05")
                   + ' <span class="danger">held until 14:05</span> <span class="danger">Fable paused (main), using Opus</span>')
            + owa_t(acct("ok", 0, "owa —")),
            main_t(acct("low", 75, f"&lt;b&gt; 75% {main_r}", cap=85, title="resets 14:05") + ' <span class="low">allowance 2</span>'),
            main_t(acct("danger", 100, f"main 104% {main_r}", title="resets 14:05"))])

    def test_machine_meter_shop_rings(self):
        at = NOW - 40
        up = {"name": "shopmac", "free_ram_pct": 41, "cpu_load_pct": 62.5, "cpu_cores": 4, "at": at}
        down = {"name": "shopmac", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": at}
        cases = [[up], [down], [{**up, "free_ram_pct": 14, "cpu_load_pct": 168.4}],
                 [{**up, "free_ram_pct": None}], [up, {**down, "name": "mac2"}], [], None]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(shop => {{\n"
                              "  const m = {...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null};\n"
                              "  if (shop) m.shop = shop;\n"
                              "  renderMachine(m); return el.innerHTML; })));")
        ring = lambda lvl, pct, text, tip: f'<span class="ring {lvl}" role="img" style="--pct:{pct}" aria-label="{tip}" title="{tip}">{text}</span>'
        mac = MAC(ring("ok", 60, "40%", "RAM 40% free · swap 1%") + L("RAM") + " " + CPU_NONE + ' <span class="ok">disk 100 GB</span>')
        shop = SHOP("shopmac", ring("ok", 59, "41%", "Shop Mac RAM 41% free · read 40s ago") + L("RAM") + " "
                 + ring("ok", 63, "63%", "Shop Mac CPU load 63% of 4 cores · read 40s ago") + L("CPU"))
        self.assertEqual(out, [
            mac + shop,
            mac + SHOP("shopmac", ring("none", 0, "—", "Shop Mac unreachable · checked 40s ago") + L()),
            mac + SHOP("shopmac", ring("danger", 86, "14%", "Shop Mac RAM 14% free · read 40s ago") + L("RAM") + " "
                    + ring("danger", 100, "2x", "Shop Mac CPU load 168% of 4 cores · read 40s ago") + L("CPU")),
            mac + SHOP("shopmac", ring("none", 0, "—", "Shop Mac RAM — · read 40s ago") + L("RAM") + " "
                    + ring("ok", 63, "63%", "Shop Mac CPU load 63% of 4 cores · read 40s ago") + L("CPU")),
            mac + shop + SHOP("mac2", ring("none", 0, "—", "Shop Mac mac2 unreachable · checked 40s ago") + L()),
            mac, mac])

    def test_machine_meter_shop_disk(self):
        """Job 1550: a shop Mac's free disk sits after its CPU ring as `disk N GB`, coloured as This Mac's disk; a red
        reading names the wait; a null or missing reading shows nothing."""
        at = NOW - 40
        up = {"name": "shopmac", "free_ram_pct": 41, "cpu_load_pct": 62.5, "cpu_cores": 4, "at": at}
        cases = [{**up, "free_disk_gb": 50.2}, {**up, "free_disk_gb": 15}, {**up, "free_disk_gb": 0.5},
                 {**up, "free_disk_gb": None}, up]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(shop => {{\n"
                              "  renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, shop: [shop]});\n"
                              "  return el.innerHTML; })));")
        ring = lambda lvl, pct, text, tip: f'<span class="ring {lvl}" role="img" style="--pct:{pct}" aria-label="{tip}" title="{tip}">{text}</span>'
        mac = MAC(ring("ok", 60, "40%", "RAM 40% free · swap 1%") + L("RAM") + " " + CPU_NONE + ' <span class="ok">disk 100 GB</span>')
        rings = (ring("ok", 59, "41%", "Shop Mac RAM 41% free · read 40s ago") + L("RAM") + " "
                 + ring("ok", 63, "63%", "Shop Mac CPU load 63% of 4 cores · read 40s ago") + L("CPU"))
        shop = lambda disk: mac + SHOP("shopmac", rings + disk)
        self.assertEqual(out, [
            shop(' <span class="ok">disk 50 GB</span>'),
            shop(' <span class="low">disk 15 GB</span>'),
            shop(' <span class="danger">disk 1 GB, launches wait for 10 GB free</span>'),
            shop(""), shop("")])

    def test_shop_limit_label(self):
        """Job 3098: a shop entry with a limit (serve.py machine_status, from shoplimit.py) ends its group with
        `jobs <running>/<limit>`, its tooltip giving the workers.txt ceiling, why the limit last moved and when. It
        shares one dj span with the disk part, which stacks the two at 640 px or less so the label never wraps the
        row; an unreachable shop keeps it after its grey ring; an entry with no limit renders exactly as before."""
        at = NOW - 40
        up = {"name": "shopmac", "free_ram_pct": 41, "cpu_load_pct": 62.5, "cpu_cores": 4, "free_disk_gb": 50.2, "at": at}
        down = {**up, "free_ram_pct": None, "cpu_load_pct": None, "free_disk_gb": None}
        why = "raised to 3: 10 min with room (RAM 78% free, CPU 25%, swap 0%)"
        lim = {"limit": 3, "ceiling": 8, "running": 2, "why": why, "since": NOW - 300}
        cases = [{**up, "limit": lim}, {**down, "limit": {**lim, "running": 3}},
                 {**up, "name": "mac2", "limit": {**lim, "limit": 1, "ceiling": 2, "running": 3, "why": 'lowered to 1: <b>&"x"', "since": None}},
                 {**up, "free_disk_gb": None, "limit": lim}, up, {**up, "limit": None}]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(shop => {{\n"
                              "  renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, shop: [shop]});\n"
                              "  return el.innerHTML; })));")
        ring = lambda lvl, pct, text, tip: f'<span class="ring {lvl}" role="img" style="--pct:{pct}" aria-label="{tip}" title="{tip}">{text}</span>'
        mac = MAC(ring("ok", 60, "40%", "RAM 40% free · swap 1%") + L("RAM") + " " + CPU_NONE + ' <span class="ok">disk 100 GB</span>')
        rings = lambda label: (ring("ok", 59, "41%", f"{label} RAM 41% free · read 40s ago") + L("RAM") + " "
                               + ring("ok", 63, "63%", f"{label} CPU load 63% of 4 cores · read 40s ago") + L("CPU"))
        disk = '<span class="ok">disk 50 GB</span>'
        jobs = lambda tip, text: f'<span class="jobs" title="{tip}">jobs {text}</span>'
        tip = f"Shop Mac job limit 3, ceiling 8 · {why} · 5m ago"
        self.assertEqual(out, [
            mac + SHOP("shopmac", rings("Shop Mac") + f' <span class="dj">{disk} {jobs(tip, "2/3")}</span>'),
            mac + SHOP("shopmac", ring("none", 0, "—", "Shop Mac unreachable · checked 40s ago") + L() + " " + jobs(tip, "3/3")),
            mac + SHOP("mac2", rings("Shop Mac mac2") + f' <span class="dj">{disk} '
                       + jobs("Shop Mac mac2 job limit 1, ceiling 2 · lowered to 1: &lt;b&gt;&amp;&quot;x&quot;", "3/1") + "</span>"),
            mac + SHOP("shopmac", rings("Shop Mac") + f' <span class="dj">{jobs(tip, "2/3")}</span>'),
            mac + SHOP("shopmac", rings("Shop Mac") + " " + disk), mac + SHOP("shopmac", rings("Shop Mac") + " " + disk)])

    def test_machine_meter_mac_limits(self):
        """Job 3267: with `limits` This Mac ends with `sessions <running>/<limit>` then `heavy <running>/<limit>` after
        its disk, the three in one dj span as a shop Mac's are (stacked at 640 px or less, so the row never wraps), each
        titled with the ceiling, why and when; with no `limits` (or null) it renders as before, and a shop
        Mac's group is the same either way."""
        why = "raised to 6: 10 min with room (RAM 60% free, CPU 50%, swap 1%)"
        ses = {"limit": 3, "ceiling": 14, "running": 5, "why": why, "since": NOW - 300}
        heavy = {"limit": 2, "ceiling": 4, "running": 1, "why": 'lowered to 2: <b>&"x"', "since": None}
        at = NOW - 40
        shop = {"name": "shopmac", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": at,
                "limit": {"limit": 3, "ceiling": 8, "running": 2, "why": "w", "since": None}}
        cases = [{"limits": {"sessions": ses, "heavy": heavy}, "shop": [shop]}, {"shop": [shop]},
                 {"limits": None, "shop": [shop]}]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(c => {{\n"
                              "  renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, ...c});\n"
                              "  return el.innerHTML; })));")
        ring = lambda lvl, pct, text, tip: f'<span class="ring {lvl}" role="img" style="--pct:{pct}" aria-label="{tip}" title="{tip}">{text}</span>'
        rings, disk = ring("ok", 60, "40%", "RAM 40% free · swap 1%") + L("RAM") + " " + CPU_NONE, '<span class="ok">disk 100 GB</span>'
        jobs = lambda tip, text: f'<span class="jobs" title="{tip}">{text}</span>'
        both = (jobs(f"This Mac session limit 3, ceiling 14 · {why} · 5m ago", "sessions 5/3")
                + " " + jobs("This Mac heavy job limit 2, ceiling 4 · lowered to 2: &lt;b&gt;&amp;&quot;x&quot;", "heavy 1/2"))
        shop_html = SHOP("shopmac", ring("none", 0, "—", "Shop Mac unreachable · checked 40s ago") + L() + " "
                         + jobs("Shop Mac job limit 3, ceiling 8 · w", "jobs 2/3"))
        self.assertEqual(out, [MAC(f'{rings} <span class="dj">{disk} {both}</span>') + shop_html,
                               MAC(f"{rings} {disk}") + shop_html, MAC(f"{rings} {disk}") + shop_html])

    def test_machine_meter_sparklines(self):
        """A 40x14 line of each ring's last 30 min beside it, under its label, scaled 0-100 (CPU: to its peak past 100):
        RAM plots RAM in use, as the ring's arc does; a gap is skipped; fewer than 2 readings draw none."""
        at = NOW - 40
        up = {"name": "shopmac", "free_ram_pct": 50, "cpu_load_pct": 10, "cpu_cores": 4, "at": at,
              "history": {"free_ram_pct": [50, 50], "cpu_load_pct": [None, 10]}}
        cases = [{"history": {"free_ram_pct": [60, 40, None, 20], "cpu_load_pct": [50, 250]}, "shop": [up]},
                 {"history": {"free_ram_pct": [40], "cpu_load_pct": []}},
                 {"history": {"free_ram_pct": [None, None], "cpu_load_pct": None}},
                 {"history": None}]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(c => {{\n"
                              "  renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, cpu_load_pct: 50, verdict: null, ...c});\n"
                              "  return el.innerHTML; })));")
        ring = lambda lvl, pct, text, tip: f'<span class="ring {lvl}" role="img" style="--pct:{pct}" aria-label="{tip}" title="{tip}">{text}</span>'
        ram = ring("ok", 60, "40%", "RAM 40% free · swap 1%")
        cpu = ring("ok", 50, "50%", "CPU load 50% of 8 cores · busy — · limit 150%")
        disk = ' <span class="ok">disk 100 GB</span>'
        plain = MAC(ram + L("RAM") + " " + cpu + L("CPU") + disk)
        self.assertEqual(out, [
            MAC(ram + L("RAM", spark("0,8.2 20,5.8 40,3.4")) + " " + cpu + L("CPU", spark("0,10.6 40,1")) + disk)
            + SHOP("shopmac", ring("ok", 50, "50%", "Shop Mac RAM 50% free · read 40s ago") + L("RAM", spark("0,7 40,7")) + " "
                + ring("ok", 10, "10%", "Shop Mac CPU load 10% of 4 cores · read 40s ago") + L("CPU")),
            plain, plain, plain])

    def hog_meter(self, cases):
        """renderMachine's innerHTML for each case's hogs value ('missing' leaves the key out)."""
        return self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(h => {{\n"
                               "  const m = {...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null};\n"
                               "  if (h !== 'missing') m.hogs = h;\n"
                               "  renderMachine(m); return el.innerHTML; })));")

    METER = MAC('<span class="ring ok" role="img" style="--pct:60" aria-label="RAM 40% free · swap 1%" title="RAM 40% free · swap 1%">40%</span>'
                '<span class="lbl">RAM</span> ' + CPU_NONE + ' <span class="ok">disk 100 GB</span>')

    def test_machine_meter_hogs(self):
        """Job 1179: one line per CPU hog (serve.py report_hogs) after the meter groups, in list order; a missing name or
        pct shows —."""
        hog = lambda name, pct: f'<span class="hog"><span class="hogname" title="{name}">{name}</span> {pct} CPU</span>'
        out = self.hog_meter([[{"name": "python3", "pid": 4242, "pct": 180, "minutes": 12}],
                              [{"name": "b", "pid": 2, "pct": 300, "minutes": 11}, {"name": "a", "pid": 1, "pct": 120, "minutes": 10}],
                              [{"pid": 3, "pct": 150, "minutes": 10}, {"name": "x", "pid": 4, "minutes": 10},
                               {"name": None, "pid": 5, "pct": None, "minutes": 10}, {"name": "", "pid": 6, "pct": "x"}]])
        self.assertEqual(out, [self.METER + hog("python3", "180%"),
                               self.METER + hog("b", "300%") + hog("a", "120%"),
                               self.METER + hog("—", "150%") + hog("x", "—") + hog("—", "—") + hog("—", "—")])
        for bad in ("undefined", "null", "NaN"):
            self.assertNotIn(bad, out[2])
        text = DASHBOARD.read_text()
        meter = re.search(r'<span id="machine"[^>]*>', text).group(0)
        for phrase in ("outside the scrum", "over one core for 10+ minutes", "reported only, never stopped"):
            self.assertIn(phrase, meter)

    def test_machine_meter_no_hogs(self):
        out = self.hog_meter([[], "missing", None, "python3", {"name": "x", "pct": 150}])
        self.assertEqual(out, [self.METER] * 5, "no hogs: the meter is exactly as before")

    def test_machine_meter_long_hog_name(self):
        name = "Google Chrome Helper (Renderer) & Tools for Very Long Names!"
        self.assertEqual(len(name), 60)
        out = self.hog_meter([[{"name": name, "pid": 4242, "pct": 210, "minutes": 10}]])
        shown = name.replace("&", "&amp;")
        self.assertEqual(out, [self.METER + f'<span class="hog"><span class="hogname" title="{shown}">{shown}</span> 210% CPU</span>'])
        text = DASHBOARD.read_text()
        cut = re.search(r"#meters \.hogname\{[^}]*\}", text)
        self.assertIsNotNone(cut)
        for rule in ("max-width:24ch", "overflow:hidden", "text-overflow:ellipsis", "white-space:nowrap"):
            self.assertIn(rule, cut.group(0), "a long name ends in …, its full text in the title")
        line = re.search(r"#meters \.hog\{[^}]*\}", text)
        self.assertIsNotNone(line)
        self.assertIn("display:block", line.group(0), "each hog on its own line under the groups")

    def test_machine_meter_memory_holders(self):
        """Job 1791: while RAM or swap is past its limit (or the verdict is a memory one) one line names the top 3 memory
        holders (serve.py memory_holders), each holder kept whole, before the hog lines; otherwise no line."""
        cases = [{"free_ram_pct": 14, "verdict": "free RAM 14% (< 20%)"},
                 {"swap_pct": 50},
                 {"verdict": "memory pressure warn (kernel level 2)"},
                 {}]
        held = [{"name": "Chrome", "gb": 13.9}, {"name": "claude chats", "gb": 4.5}, {"name": "<b>", "gb": None}]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(c => {{\n"
                              "  const m = {...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, ...c,\n"
                              f"    memory_holders: {json.dumps(held)}, hogs: [{{name: 'spin', pct: 150}}]}};\n"
                              "  renderMachine(m); return el.innerHTML.slice(el.innerHTML.indexOf('</span></span>', el.innerHTML.indexOf('disk ')) + 14); })));")
        line = ('<span class="hog memhold">Memory: <span>Chrome 13.9 GB,</span> <span>claude chats 4.5 GB,</span> '
                '<span>&lt;b&gt; —</span></span>')
        hog = '<span class="hog"><span class="hogname" title="spin">spin</span> 150% CPU</span>'
        self.assertEqual(out, [line + hog, line + hog, line + hog, hog])
        none = self.node_meter("console.log(JSON.stringify([[], null, 'x'].map(h => {\n"
                               "  renderMachine({...s, free_ram_pct: 10, swap_pct: 1, free_disk_gb: 100, verdict: null, memory_holders: h});\n"
                               "  return el.innerHTML.includes('memhold'); })));")
        self.assertEqual(none, [False, False, False], "no holders: no line")
        text = DASHBOARD.read_text()
        self.assertIn("white-space:nowrap", re.search(r"#meters \.memhold>span\{[^}]*\}", text).group(0))
        meter = re.search(r'<span id="machine"[^>]*>', text).group(0)
        self.assertIn("the 3 biggest memory holders by app", meter)

    def test_machine_meter_shop_note(self):
        """Job 1415: a shop entry's note (serve.py SHOP_NOTES) is one line after the groups and before the hog lines:
        red for a failed dispatch, plain for a stash, escaped, cut with … by CSS with the full line in its title."""
        at = NOW - 40
        down = {"name": "shopmac", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": at}
        fail = {"text": "onewitharts: 1882-x: clone failed on shopmac: error: Your local changes <b> & more",
                "kind": "failed", "at": at}
        stash = {"text": "mm: 043-a: set aside a.ts on mac2 (git stash)", "kind": "stashed", "at": at}
        hogs = [{"name": "python3", "pid": 1, "pct": 180, "minutes": 12}]
        cases = [[{**down, "note": fail}, {**down, "name": "mac2", "note": stash}], [down]]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(shop => {{\n"
                              "  renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, "
                              f"shop, hogs: {json.dumps(hogs)}}}); return el.innerHTML; }})));")
        label = lambda name: "Shop Mac" if name == "shopmac" else f"Shop Mac {name}"
        ring = lambda name: SHOP(name, f'<span class="ring none" role="img" style="--pct:0" aria-label="{label(name)} '
                                 f'unreachable · checked 40s ago" title="{label(name)} unreachable · checked 40s ago">—</span>' + L())
        hog = '<span class="hog"><span class="hogname" title="python3">python3</span> 180% CPU</span>'
        shown = "Shop Mac: onewitharts: 1882-x: clone failed on shopmac: error: Your local changes &lt;b&gt; &amp; more"
        note2 = "Shop Mac mac2: mm: 043-a: set aside a.ts on mac2 (git stash)"
        self.assertEqual(out, [
            self.METER + ring("shopmac") + ring("mac2") + f'<span class="shopnote danger" data-shop="shopmac" tabindex="0" role="button" aria-expanded="false" title="{shown}">{shown}</span>'
            + f'<span class="shopnote ok" data-shop="mac2" tabindex="0" role="button" aria-expanded="false" title="{note2}">{note2}</span>' + hog,
            self.METER + ring("shopmac") + hog])
        text = DASHBOARD.read_text()
        rule = re.search(r"#meters \.shopnote\{[^}]*\}", text)
        self.assertIsNotNone(rule)
        for want in ("display:block", "width:0;min-width:100%", "overflow:hidden", "text-overflow:ellipsis", "white-space:nowrap"):
            self.assertIn(want, rule.group(0), "a long note ends in …, its full text in the title, and never widens the row")
        meter = re.search(r'<span id="machine"[^>]*>', text).group(0)
        self.assertIn("each shop Mac's last failed dispatch step (red, with git's error for a clone) or the files it set "
                      "aside with git stash", meter)

    def test_machine_meter_shop_note_toggle(self):
        """Job 1421: a tap, Enter or Space on a cut shop note opens it (class open, aria-expanded true) and again cuts it back;
        the choice survives the next render of the same note, and a changed note text renders cut again."""
        text = DASHBOARD.read_text()
        rule = re.search(r"#meters \.shopnote\.open\{[^}]*\}", text)
        self.assertIsNotNone(rule)
        for want in ("white-space:normal", "overflow-wrap:anywhere"):
            self.assertIn(want, rule.group(0))
        handler = fn_body(text, "shopNoteToggle")
        at = NOW - 40
        mk = lambda t: {"name": "shopmac", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": at,
                        "note": {"text": t, "kind": "failed", "at": at}}
        body = (handler + "\n"
                "const note = () => (el.innerHTML.match(/<span class=\"shopnote[^>]*>/) || [''])[0];\n"
                "const ev = (type, key) => ({type, key, preventDefault() {}, target: {closest: sel => sel === '.shopnote' ? {dataset: {shop: 'shopmac'}} : null}});\n"
                "const draw = t => renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, shop: [" + json.dumps(mk("a")) + "].map(x => ({...x, note: {...x.note, text: t}}))});\n"
                "const out = [];\n"
                "draw('long A'); out.push(note());\n"
                "shopNoteToggle(ev('click')); out.push(note());\n"
                "draw('long A'); out.push(note());\n"
                "draw('other B'); out.push(note());\n"
                "draw('long A'); out.push(note());\n"
                "shopNoteToggle(ev('click')); draw('long A'); out.push(note());\n"
                "shopNoteToggle(ev('keydown', 'Enter')); out.push(note());\n"
                "shopNoteToggle(ev('keydown', ' ')); out.push(note());\n"
                "shopNoteToggle(ev('keydown', 'a')); out.push(note());\n"
                "console.log(JSON.stringify(out));")
        out = self.node_meter(body)
        cut = lambda: '<span class="shopnote danger" data-shop="shopmac" tabindex="0" role="button" aria-expanded="false" title='
        opened = '<span class="shopnote danger open" data-shop="shopmac" tabindex="0" role="button" aria-expanded="true" title='
        starts = [o[:len(opened)] if "open" in o else o[:len(cut())] for o in out]
        self.assertEqual(starts, [cut(), opened, opened, cut(), opened, cut(), opened, cut(), cut()])

    def test_machine_meter_group_titles(self):
        """Row 1's groups each start with a plain title: This Mac, then Shop Mac and the worker's alias (escaped), even with
        one worker, then that Mac's cool line (job 1994); the title is uppercased by CSS in the muted colour, so the markup keeps the name as configured."""
        at = NOW - 40
        bad = {"name": "<b>", "free_ram_pct": 41, "cpu_load_pct": 62.5, "cpu_cores": 4, "at": at}
        out = self.node_meter("renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, "
                              f"shop: [{json.dumps(bad)}]}}); console.log(JSON.stringify(el.innerHTML));")
        self.assertTrue(out.startswith('<span class="grp"><span class="ttl">This Mac</span> ' + COOL0 + ' <span class="ring ok"'), out)
        self.assertIn('<span class="grp"><span class="ttl">Shop Mac &lt;b&gt;</span> <span class="cool"><button class="btn" type="button" '
                      'data-worker="&lt;b&gt;" aria-label="Cool down Shop Mac &lt;b&gt;">Cool down</button></span> '
                      '<span class="ring ok" role="img" style="--pct:59" aria-label="Shop Mac &lt;b&gt; RAM 41% free · read 40s ago"', out)
        self.assertNotIn("<b>", out)
        self.assertEqual(out.count('<span class="lbl">RAM</span>'), 2, out)
        self.assertEqual(out.count('<span class="lbl">CPU</span>'), 2, out)
        text = DASHBOARD.read_text()
        ttl = re.search(r"#meters \.ttl\{[^}]*\}", text)
        self.assertIsNotNone(ttl)
        self.assertIn("text-transform:uppercase", ttl.group(0))
        self.assertIn("color:var(--muted)", ttl.group(0))

    def test_shop_title_reads_shop_mac(self):
        """Job 1994: alias shopmac reads Shop Mac and any other alias Shop Mac <alias>, in the title, the ring tips, the
        Cool down button's aria-label and the notes line; never Shop shopmac."""
        at = NOW - 40
        note = {"text": "mm: 1-x: clone failed", "kind": "failed", "at": at}
        up = {"name": "shopmac", "free_ram_pct": 41, "cpu_load_pct": 62.5, "cpu_cores": 4, "at": at, "note": note}
        down = {"name": "mac2", "free_ram_pct": None, "cpu_load_pct": None, "cpu_cores": None, "at": at, "note": note}
        out = self.node_meter("renderMachine({...s, free_ram_pct: 40, swap_pct: 1, free_disk_gb: 100, verdict: null, "
                              f"shop: [{json.dumps(up)}, {json.dumps(down)}]}}); console.log(JSON.stringify(el.innerHTML));")
        self.assertNotIn("Shop shopmac", out)
        for want in ('<span class="ttl">Shop Mac</span> <span class="cool">', 'aria-label="Shop Mac RAM 41% free · read 40s ago"',
                     'aria-label="Shop Mac CPU load 63% of 4 cores · read 40s ago"', 'aria-label="Cool down Shop Mac"',
                     'title="Shop Mac: mm: 1-x: clone failed">Shop Mac: mm: 1-x: clone failed</span>',
                     '<span class="ttl">Shop Mac mac2</span> <span class="cool">', 'aria-label="Shop Mac mac2 unreachable · checked 40s ago"',
                     'aria-label="Cool down Shop Mac mac2"', '>Shop Mac mac2: mm: 1-x: clone failed</span>'):
            self.assertIn(want, out, want)

    def test_row_two_flags_a_wrong_sign_in(self):
        """Job 3384: a red line in the account's Claude tile, with no usage reading too, the email escaped."""
        main = {"name": "main", "seven_day_pct": 49, "resets_at": None, "max_pct": 90}
        claude = {"accounts": [main], "allowance": None, "fable": "ok", "hold_until": None}
        wrong = [{"account": "owa", "email": "<x>@example.com", "expected": "owa@example.com", "same_as": None}]
        pair = [{"account": "main", "email": "a@example.com", "expected": "a@example.com", "same_as": "owa"},
                {"account": "owa", "email": "a@example.com", "expected": None, "same_as": "main"}]
        cases = [[claude, wrong], [None, wrong], [claude, pair], [claude, []], [None, None], [None, pair]]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(([c, a]) => aiUsageHtml(c, undefined, null, a))));")
        text = [re.sub(r' data-agent-hint="[^"]*"', "", h) for h in out]
        bar = T("Claude main", acct("ok", 49, "main 49%"))
        owa = T("Claude owa", '<span class="danger wsi">Wrong sign-in: &lt;x&gt;@example.com</span>')
        self.assertEqual(text, [
            bar + owa, owa,
            T("Claude main", acct("ok", 49, "main 49%") + ' <span class="danger wsi">Same sign-in as Claude owa: a@example.com</span>')
            + T("Claude owa", '<span class="danger wsi">Same sign-in as Claude main: a@example.com</span>'),
            bar, "",
            T("Claude main", '<span class="danger wsi">Same sign-in as Claude owa: a@example.com</span>')
            + T("Claude owa", '<span class="danger wsi">Same sign-in as Claude main: a@example.com</span>')])
        hint = re.search(r'data-agent-hint="([^"]*)"', out[0]).group(1)
        for want in ("owa@example.com", "CLAUDE_CONFIG_DIR=~/.claude-owa claude auth login",
                     "CLAUDE_CONFIG_DIR=~/.claude-owa claude auth status"):
            self.assertIn(want, hint)
        for want in ("env -u CLAUDE_CONFIG_DIR claude auth login", "env -u CLAUDE_CONFIG_DIR claude auth status"):
            self.assertIn(want, out[2])
        page = DASHBOARD.read_text()
        self.assertIn("renderAiUsage.alerts = m?.account_alerts;", fn_body(page, "renderAiUsage"))
        self.assertEqual(page.count("account_alerts: renderAiUsage.alerts"), 3, "every re-render keeps the line")
        self.assertRegex(page, r"#meters \.wsi\{[^}]*white-space:normal")

    def test_row_two_flags_a_wrong_shop_token(self):
        """Job 3443: a shop entry adds a red line to that account's tile, with or without usage, beside a local line."""
        main = {"name": "main", "seven_day_pct": 49, "resets_at": None, "max_pct": 90}
        claude = {"accounts": [main], "allowance": None, "fable": "ok", "hold_until": None}
        shop_owa = {"account": "owa", "email": "main@example.com", "expected": "owa@example.com", "same_as": None, "shop": "shopmac"}
        shop_main = {"account": "main", "email": "the Claude owa account", "expected": None, "same_as": None, "shop": "shop<2>"}
        local = {"account": "owa", "email": "x@example.com", "expected": "owa@example.com", "same_as": None}
        cases = [[claude, [shop_owa]], [None, [shop_owa]], [claude, [shop_main]], [claude, [local, shop_owa]], [claude, []]]
        out = self.node_meter(f"console.log(JSON.stringify({json.dumps(cases)}.map(([c, a]) => aiUsageHtml(c, undefined, null, a))));")
        text = [re.sub(r' data-agent-hint="[^"]*"', "", h) for h in out]
        bar = T("Claude main", acct("ok", 49, "main 49%"))
        line = '<span class="danger wsi">Wrong sign-in on shopmac: main@example.com</span>'
        self.assertEqual(text, [
            bar + T("Claude owa", line), T("Claude owa", line),
            T("Claude main", acct("ok", 49, "main 49%") + ' <span class="danger wsi">Wrong sign-in on shop&lt;2&gt;: the Claude owa account</span>'),
            bar + T("Claude owa", '<span class="danger wsi">Wrong sign-in: x@example.com</span> ' + line), bar])
        hint = re.search(r'data-agent-hint="([^"]*)"', out[0]).group(1).replace("&#39;", "'")
        self.assertTrue(hint.startswith("The shop Mac shopmac Claude owa token should be signed in as owa@example.com. Run claude setup-token "
                                        "in the shop GUI signed in to claude.ai as owa@example.com, save the token to ~/.claude-owa/oauth-token on "
                                        "the shop, then run python3 ~/.claude/skills/trevskills-scrum/shop.py setup shopmac on this Mac and "
                                        "check account owa reads signed in as owa@example.com."), hint)
        self.assertNotIn("claude auth login", hint)
        main_hint = re.search(r'data-agent-hint="([^"]*)"', out[2]).group(1)
        self.assertIn("should be signed in as the Claude main account. Run claude setup-token", main_hint)
        self.assertIn("save the token to ~/.claude/oauth-token on the shop", main_hint)
        page = DASHBOARD.read_text()
        usage_hint = re.search(r'id="aiUsage"[^>]*data-agent-hint="([^"]*)"', page).group(1)
        self.assertIn("Wrong sign-in on shopmac", usage_hint)

    def test_reset_text(self):
        """Weekday, 12-hour time (minutes only off the hour) and AM/PM from the local Date getters; "" for no reset."""
        out = self.node_meter("console.log(JSON.stringify([1763830800, 1763474700, 1763424000, 1763467200, null, undefined, "
                              "'1763830800', NaN].map(resetText)));")
        self.assertEqual(out, ["Sat 5 PM", "Tue 2:05 PM", "Tue 12 AM", "Tue 12 PM", "", "", "", ""])

    def test_ai_usage_row(self):
        """Row 2: a Claude main tile (the per-account bars; job 1994) then a Codex group (5h and week bars in the same markup, ticked at
        routing.json's limit); undefined status (first routing poll pending) has no Codex group, null shows its error."""
        main = {"name": "main", "seven_day_pct": 49, "resets_at": 1763830800, "max_pct": 90}
        claude = {"accounts": [main], "allowance": None, "fable": "ok", "hold_until": None}
        held = {"accounts": [main], "allowance": 0, "hold_until": NOW + 3600, "fable": "warn"}
        codex = lambda five, week, r5=1763474700, rw=1763830800, lim=(85, 90): {
            "codex": {"5h": five, "weekly": week, "5h_resets_at": r5, "weekly_resets_at": rw},
            "codex_limits": {"5h": lim[0], "weekly": lim[1]}}
        cases = [[claude, codex(42, 17)], [held, codex(85, 76, lim=(85, 86))], [None, codex(90, 30, lim=(None, None))],
                 [None, codex(None, 12.6, r5=None)], [claude, None], ["unknown", None],
                 [{**claude, "accounts": [{**main, "name": "<b>", "resets_at": None}]}, None], [None, None], [None, {}]]
        cases_js = json.dumps(cases).replace("[null, null]", "[null, undefined]")
        out = self.node_meter(f"console.log(JSON.stringify({cases_js}.map(([c, st]) => aiUsageHtml(c, st))));")
        cl = T("Claude main", acct("ok", 49, "main 49% resets Sat 5 PM", title="resets Sat 17:00"))
        err = T("Codex", '<span class="danger" title="Couldn\'t load usage.">—</span>')
        self.assertEqual(out, [
            cl + T("Codex", acct("ok", 42, "5h 42% resets Tue 2:05 PM", cap=85) + " " + acct("ok", 17, "week 17% resets Sat 5 PM")),
            T("Claude main", acct("ok", 49, "main 49% resets Sat 5 PM", title="resets Sat 17:00")
              + ' <span class="danger">held until 11:00</span> <span class="low">Fable near limit (main)</span>')
            + T("Codex", acct("danger", 85, "5h 85% resets Tue 2:05 PM", cap=85) + " " + acct("low", 76, "week 76% resets Sat 5 PM", cap=86)),
            T("Codex", acct("ok", 90, "5h 90% resets Tue 2:05 PM", cap=100) + " " + acct("ok", 30, "week 30% resets Sat 5 PM", cap=100)),
            T("Codex", acct("ok", 0, "5h —", cap=85) + " " + acct("ok", 13, "week 13% resets Sat 5 PM")),
            cl + err,
            T("Claude main", '<span class="ok">usage: unknown</span>') + err,
            T("Claude main", acct("ok", 49, "&lt;b&gt; 49%")) + err,
            "",
            T("Codex", acct("ok", 0, "5h —", cap=100) + " " + acct("ok", 0, "week —", cap=100))])

    def test_machine_meter_colours_are_theme_variables(self):
        text = DASHBOARD.read_text()
        css = re.findall(r"#(?:meters|machine|aiUsage)[^{]*\{[^}]*\}", text)
        self.assertTrue(css)
        self.assertIn("var(--human)", " ".join(css))
        self.assertNotRegex(" ".join(css), r"#[0-9a-fA-F]{3,6}\b|\bwhite\b(?!-space)")  # white-space is not a colour
        ring = " ".join(c for c in css if ".ring" in c)
        self.assertIn("conic-gradient(", ring)
        self.assertIn("var(--pct)", ring)
        for want in (".ring.ok{--ring:var(--pass)}", ".ring.low{--ring:var(--p5)}", ".ring.danger{--ring:var(--human)}",
                     ".ring.none{--ring:var(--pending)}"):
            self.assertIn(want, text)
        for lvl in ("ok", "low", "danger"):
            self.assertRegex(text, rf"#meters \.acct\.{lvl},#meters \.ring\.{lvl}\{{--ring:", "a usage bar (both rows share one rule) fills in its level's ring colour")
        bar = re.search(r"#meters \.bar\{[^}]*\}", text)
        self.assertIsNotNone(bar)
        self.assertIn("var(--ring) calc(var(--pct) * 1%)", bar.group(0), "the fill is the weekly used %")
        tick = re.search(r"#meters \.bar::after\{[^}]*\}", text)
        self.assertIsNotNone(tick, "a tick marks the account's cap")
        self.assertIn("left:calc(var(--cap) * 1%)", tick.group(0))
        self.assertIn("var(--ink)", tick.group(0))
        self.assertIn("#meters .spark polyline{fill:none;stroke:currentColor", text, "the sparkline takes the meter's text colour")
        self.assertIn("#meters .grp>span:not(.ring,.lbl){display:inline-block}", text,
                      "a reading such as disk 35 GB or an account's bar and label wraps as a whole, never mid-text")
        lbl = re.search(r"#meters \.lbl\{[^}]*\}", text)
        self.assertIsNotNone(lbl)
        self.assertIn("display:inline-grid", lbl.group(0), "the label sits over the sparkline")
        size = re.search(r"#meters \.ring\{[^}]*width:(\d+)px;height:(\d+)px", text)
        self.assertIsNotNone(size)
        self.assertLessEqual(max(int(size.group(1)), int(size.group(2))), 32, "room for the % inside, still fits the header")


if __name__ == "__main__":
    unittest.main()
