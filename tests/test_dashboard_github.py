"""Job 2167: the header #githubBtn shows the last 7 days of GitHub contributions with a trend arrow, and its #github
dialog shows the contribution heatmap and a weekly-totals SVG graph, from GET /api/github (serve.py
github_contributions). The functions run under node against fake elements, like tests/test_dashboard_e2e_full.py."""
import datetime, json, re, shutil, subprocess, unittest

from test_dashboard_job_modal import DASHBOARD

START, END = "// GitHub contributions (job 2167)", "// End of GitHub contributions"
ERROR = "Couldn't read GitHub contributions: gh failed or is not logged in"


def run(calls, pre=""):
    """Runs `pre` (JS), the GitHub block under node, then `calls` (JS), and returns the fake elements as JSON."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not on PATH")
    text = DASHBOARD.read_text()
    esc = next(l for l in text.splitlines() if l.startswith("const esc = "))
    block = text[text.index(START):text.index(END)]
    script = (
        "const els = {githubBtn: {textContent: 'GitHub'}, githubTitle: {textContent: 'GitHub'}, githubBody: {innerHTML: ''},\n"
        "  pointsTitle: {textContent: 'Points'}, pointsBody: {innerHTML: ''}};\n"
        "const $ = id => els[id] || null;\n"
        f"{pre}\n{esc}\n{block}\n"
        f"(async () => {{ {calls}\n"
        "console.log(JSON.stringify({btn: els.githubBtn.textContent, title: els.githubTitle.textContent, body: els.githubBody.innerHTML, ptitle: els.pointsTitle.textContent, pbody: els.pointsBody.innerHTML})); })();")
    return json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)


def weeks_of(counts, start="2026-11-01"):
    """counts (one per day from start, a Sunday) as gh weeks of 7, the last one partial."""
    d0 = datetime.date.fromisoformat(start)
    days = [{"date": (d0 + datetime.timedelta(i)).isoformat(), "count": c, "level": "NONE" if not c else "FIRST_QUARTILE"}
            for i, c in enumerate(counts)]
    return [days[i:i + 7] for i in range(0, len(days), 7)]


def data(counts, total=None):
    return {"total": sum(counts) if total is None else total, "weeks": weeks_of(counts), "at": 1}


UP = [1] * 28 + [2, 0, 3, 1, 1, 2, 1]  # 28 earlier days sum 28 (avg 7); last 7 sum 10
DOWN = [1] * 28 + [0, 0, 1, 0, 2, 0, 0]  # last 7 sum 3
EQUAL = [1] * 28 + [1] * 7  # last 7 sum 7
ZERO = [0, 2, 0, 3, 0, 0, 0]  # no history: avg 0


class GithubButtonTest(unittest.TestCase):
    def btn(self, d):
        return run(f"renderGithubBtn({json.dumps(d)});")["btn"]

    def test_up_down_equal(self):
        self.assertEqual(self.btn(data(UP)), "GitHub 10 ▲")
        self.assertEqual(self.btn(data(DOWN)), "GitHub 3 ▼")
        self.assertEqual(self.btn(data(EQUAL)), "GitHub 7")

    def test_zero_history_no_arrow(self):
        self.assertEqual(self.btn(data(ZERO)), "GitHub 5")
        self.assertEqual(self.btn({"total": 0, "weeks": [], "at": 1}), "GitHub 0")

    def test_error_and_loading_stay_plain(self):
        self.assertEqual(self.btn({"error": ERROR}), "GitHub")
        self.assertEqual(self.btn(None), "GitHub")
        btn = re.search(r'<button class="btn" id="githubBtn"[^>]*>([^<]*)</button>', DASHBOARD.read_text())
        self.assertEqual(btn.group(1), "GitHub")

    def test_hint_names_source_and_arrow(self):
        btn = re.search(r'<button class="btn" id="githubBtn"[^>]*>', DASHBOARD.read_text()).group(0)
        for phrase in ("/api/github", "contributionCalendar", "cached for 1 h", "28 days before them", "divided by 4"):
            self.assertIn(phrase, btn, phrase)

    def test_fetched_on_load_and_open_never_on_poll(self):
        text = DASHBOARD.read_text()
        body = text[text.index("async function poll()"):]
        body = body[:body.index("\n}\n")]
        self.assertNotIn("api/github", body)
        self.assertNotIn("loadGithub", body)
        wiring = text[text.index(END):]
        self.assertIn('$("githubBtn").addEventListener("click", () => { $("github").showModal(); loadGithub(); });', wiring)
        self.assertRegex(wiring, r"\nloadGithub\(\);\n")

    def test_menu_lists_github(self):
        text = DASHBOARD.read_text()
        menu = text[text.index('<div id="menu">'):text.index("</div>", text.index('<div id="menu">'))]
        self.assertIn('id="githubBtn"', menu)
        self.assertIn("#githubBtn{order:13}", text)
        self.assertIn("#checks,#github,#usage,#rank{width:100%", text)


class GithubHeatmapTest(unittest.TestCase):
    def year(self):
        """53 gh weeks from Sunday 2025-12-07, the last one partial (2 days, ending 2026-12-07), like the live reply."""
        counts = [i % 5 for i in range(52 * 7 + 2)]
        d = {"total": 11207, "weeks": weeks_of(counts, "2025-12-07"), "at": 1}
        levels = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]
        for w in d["weeks"]:
            for day in w:
                day["level"] = levels[day["count"]]
        return d

    def test_grid_title_labels_legend(self):
        out = run(f"renderGithub({json.dumps(self.year())});")
        self.assertEqual(out["title"], "11,207 contributions in the last year")
        body = out["body"]
        self.assertEqual(len(re.findall(r'<span class="ghcell l\d" tabindex="0"', body)), 52 * 7 + 2)
        self.assertEqual(len(re.findall(r'class="ghcell l4"', body)), len([i for i in range(366) if i % 5 == 4]))
        self.assertEqual(re.findall(r'class="ghday"[^>]*>(\w+)<', body), ["Mon", "Wed", "Fri"])
        months = re.findall(r'class="ghmon"[^>]*>(\w+)<', body)
        self.assertEqual(months, ["Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
        # Sunday first: the first cell (Sun 2025-12-07) is row 2 under the month row, column 2 after the day labels
        self.assertIn('style="grid-row:2;grid-column:2" aria-label="No contributions on December 7th"', body)
        self.assertIn('style="grid-row:3;grid-column:54" aria-label="No contributions on December 7th"', body)
        legend = body[body.index('class="ghlegend"'):]
        self.assertRegex(legend, r'Less<span class="ghkey l0"></span><span class="ghkey l1"></span><span class="ghkey l2">'
                                 r'</span><span class="ghkey l3"></span><span class="ghkey l4"></span>More')

    def test_tooltip_text(self):
        days = [("2026-12-01", 0), ("2026-12-02", 1), ("2026-12-03", 532), ("2026-12-05", 2), ("2026-12-11", 1),
                ("2026-12-12", 0), ("2026-12-13", 3), ("2026-12-22", 532), ("2026-12-23", 4)]
        d = {"total": 1075, "weeks": [[{"date": a, "count": c, "level": "NONE"} for a, c in days]], "at": 1}
        labels = re.findall(r'aria-label="([^"]+)"', run(f"renderGithub({json.dumps(d)});")["body"])
        self.assertEqual([l for l in labels if " on " in l], [
            "No contributions on December 1st", "1 contribution on December 2nd", "532 contributions on December 3rd",
            "2 contributions on December 5th", "1 contribution on December 11th", "No contributions on December 12th",
            "3 contributions on December 13th", "532 contributions on December 22nd", "4 contributions on December 23rd"])

    def test_error_state(self):
        out = run(f"renderGithub({json.dumps({'error': ERROR})}); renderGithubBtn({json.dumps({'error': ERROR})});")
        self.assertEqual(out["btn"], "GitHub")
        self.assertEqual(out["title"], "GitHub")
        self.assertIn(ERROR.replace("'", "&#39;"), out["body"])  # escaped
        self.assertNotIn("ghcell", out["body"])
        self.assertNotIn("<svg", out["body"])
        failed = run("renderGithub(null);")["body"]
        self.assertIn("Couldn&#39;t read GitHub contributions: the dashboard server did not answer", failed)
        self.assertNotIn("<svg", failed)

    def test_failed_fetch_then_next_open_fetches_again(self):
        good = json.dumps(data(UP))
        out = run("await loadGithub(); const first = [els.githubBtn.textContent, els.githubBody.innerHTML.includes('did not answer')];\n"
                  "await loadGithub(); els.githubTitle.textContent = JSON.stringify([first, n, els.githubTitle.textContent]);",
                  "let n = 0; const timed = async () => { n++; if (n === 1) throw new Error('down');"
                  f" return {{ok: true, json: async () => ({good})}}; }};")
        self.assertEqual(json.loads(out["title"]), [["GitHub", True], 2, "38 contributions in the last year"])
        self.assertEqual(out["btn"], "GitHub 10 ▲")

    def test_older_response_dropped(self):
        """Two loads in flight: the first one's late reply never overwrites the second's."""
        old, new = json.dumps(data(DOWN)), json.dumps(data(UP))
        out = run("const a = loadGithub(), b = loadGithub();\n"
                  f"waits[1]({{ok: true, json: async () => ({new})}}); await b;\n"
                  f"waits[0]({{ok: true, json: async () => ({old})}}); await a;",
                  "const waits = []; const timed = () => new Promise(r => waits.push(r));")
        self.assertEqual(out["btn"], "GitHub 10 ▲")

    def test_missing_elements_tolerated(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node not on PATH")
        text = DASHBOARD.read_text()
        esc = next(l for l in text.splitlines() if l.startswith("const esc = "))
        block = text[text.index(START):text.index(END)]
        script = f"const $ = () => null;\n{esc}\n{block}\nrenderGithub({json.dumps(data(UP))}); renderGithubBtn(null); console.log('ok');"
        self.assertEqual(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout.strip(), "ok")


def points(counts, **extra):
    """counts as /api/points-calendar weeks from Sunday 2026-11-01."""
    d = data(counts)
    for w in d["weeks"]:
        for day in w:
            day.update(jobs=0, unsized=0, own=0)
    return {"weeks": d["weeks"], "total": sum(counts), "first_pass_rate": 0.724, **extra}


class PointsGraphTest(unittest.TestCase):
    def test_squares_line_headline_and_first_pass(self):
        out = run(f"renderPoints({json.dumps(points(UP))});")
        self.assertEqual(out["ptitle"], "38 points finished in the last 5 weeks")
        body = out["pbody"]
        self.assertEqual(len(re.findall(r'<span class="ghcell l\d" tabindex="0"', body)), 35)
        self.assertRegex(body, r'Less<span class="ghkey l0">.*More')
        self.assertIn("Weekly totals · peak 10", body)
        self.assertIn('aria-label="Weekly points, 5 weeks, peak 10"', body)
        self.assertIn("Last 7 days: 10 · 4-week weekly average: 7 · 43% up · First pass, last 7 days: 72%</p>", body)
        self.assertEqual(out["title"], "GitHub")  # the contributions headline is its own
        self.assertEqual(out["body"], "")

    def test_no_first_pass_shows_a_dash(self):
        body = run(f"renderPoints({json.dumps(points(UP, first_pass_rate=None))});")["pbody"]
        self.assertIn("First pass, last 7 days: —</p>", body)

    def test_day_text(self):
        d = points([307, 1, 0])
        d["weeks"][0][0].update(jobs=12, unsized=3, own=40)
        d["weeks"][0][1].update(jobs=1, own=1)
        labels = re.findall(r'<span class="ghcell[^>]*aria-label="([^"]+)"',
                            run(f"renderPoints({json.dumps(d)});")["pbody"])
        self.assertEqual(labels, [
            "307 points on November 1st · 12 jobs finished · 3 with no points · scrum&#39;s own: 40 points",
            "1 point on November 2nd · 1 job finished · 0 with no points · scrum&#39;s own: 1 point",
            "No points on November 3rd · 0 jobs finished · 0 with no points · scrum&#39;s own: 0 points"])

    def test_unread_projects_are_named(self):
        body = run(f"renderPoints({json.dumps(points(UP, skipped=['billmeez', 'a<b']))});")["pbody"]
        self.assertIn('<p class="error">Not counted, could not be read: billmeez, a&lt;b</p>', body)
        self.assertNotIn("Not counted", run(f"renderPoints({json.dumps(points(UP, skipped=[]))});")["pbody"])

    def test_empty_and_error(self):
        empty = run(f"renderPoints({json.dumps({'weeks': [], 'total': 0, 'first_pass_rate': None})});")
        self.assertEqual(empty["ptitle"], "Points")
        self.assertEqual(empty["pbody"], '<p class="note">No finished jobs yet</p>')
        failed = run("renderPoints(null);")["pbody"]
        self.assertIn("Couldn&#39;t read points: the dashboard server did not answer", failed)
        self.assertNotIn("<svg", failed)

    def test_contribution_wording_unchanged(self):
        body = run(f"renderGithub({json.dumps(data(UP))});")["body"]
        self.assertIn('aria-label="Weekly contributions, 5 weeks, peak 10"', body)
        self.assertNotIn("First pass", body)

    def test_older_response_dropped(self):
        old, new = json.dumps(points(DOWN)), json.dumps(points(UP))
        out = run("const a = loadPoints(), b = loadPoints();\n"
                  f"waits[1]({{ok: true, json: async () => ({new})}}); await b;\n"
                  f"waits[0]({{ok: true, json: async () => ({old})}}); await a;",
                  "const waits = []; const timed = () => new Promise(r => waits.push(r));")
        self.assertEqual(out["ptitle"], "38 points finished in the last 5 weeks")

    def test_fetched_on_open_only_and_sits_above_contributions(self):
        text = DASHBOARD.read_text()
        self.assertEqual(text.count('timed("api/points-calendar"'), 1)
        self.assertIn('$("githubBtn").addEventListener("click", loadPoints);', text)
        self.assertNotRegex(text, r"\nloadPoints\(\);")
        dlg = text[text.index('<dialog id="github"'):]
        dlg = dlg[:dlg.index("</dialog>")]
        order = [dlg.index(f'id="{i}"') for i in ("pointsTitle", "pointsBody", "githubTitle", "githubBody")]
        self.assertEqual(order, sorted(order))
        # only the weeks with data get a column, never 53 empty ones
        self.assertIn(".ghgrid{display:grid;grid-template-columns:28px;grid-auto-columns:11px;", text)


class GithubGraphTest(unittest.TestCase):
    def body(self, counts):
        return run(f"renderGithub({json.dumps(data(counts))});")["body"]

    def test_polyline_one_point_per_week(self):
        body = self.body(UP)
        pts = re.search(r'<polyline points="([^"]+)"', body).group(1).split()
        self.assertEqual(len(pts), 5)  # 35 days = 5 weeks
        self.assertLess(body.index('class="ghmap"'), body.index("<svg"))

    def test_summary_up_down_zero(self):
        self.assertIn("Last 7 days: 10 · 4-week weekly average: 7 · 43% up", self.body(UP))
        self.assertIn("Last 7 days: 3 · 4-week weekly average: 7 · 57% down", self.body(DOWN))
        self.assertIn("Last 7 days: 7 · 4-week weekly average: 7 · no change", self.body(EQUAL))
        zero = self.body(ZERO)
        self.assertIn("Last 7 days: 5 · 4-week weekly average: 0<", zero)
        self.assertNotIn("%", re.search(r'class="ghsum">([^<]*)<', zero).group(1))

    def test_trend_numbers(self):
        out = run("els.githubTitle.textContent = JSON.stringify(["
                  f"githubTrend({json.dumps(weeks_of(UP))}), githubTrend({json.dumps(weeks_of([1] * 30 + [0] * 7))}),"
                  "githubTrend([]), githubTrend(null)]);")
        self.assertEqual(json.loads(out["title"]), [{"last7": 10, "avg": 7, "pct": 43}, {"last7": 0, "avg": 7, "pct": -100},
                                                     {"last7": 0, "avg": 0, "pct": None}, {"last7": 0, "avg": 0, "pct": None}])


if __name__ == "__main__":
    unittest.main()
