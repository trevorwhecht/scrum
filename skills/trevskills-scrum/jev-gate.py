#!/usr/bin/env python3
"""One Jev decision for the pipeline. Never fails the caller: any error prints the step's fallback.

usage: jev-gate.py <step> <job-dir>   (steps: model spec-model promote dupe same-job approver reviewer-security reviewer-ui rank critical prod-error safe-pick design-pick small-tweak size low-cpu runs-on kind)
stdout is one line, the decision. Every run appends to <job-dir>/jev.log:
timestamp, step, question, raw answer, decision, elapsed seconds (tab-separated).
"""
import json, os, re, sys, time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # works through the skill symlink
import board, jev  # noqa: E402

# step -> (question, cutoff, fallback)
STEPS = {
    "model": ("How hard is this feature to implement", 2.25, "opus"),  # score index 0-3 = difficulty 1-4
    "spec-model": ("How much design work does this feature text leave open for the spec writer (which files, which approach, "
                   "which edge cases)", 2.75, "opus"),  # scores what feature.md leaves open, not how hard the build is
    "promote": (None, None, "opus"),
    "dupe": ("Item {i} is the same task as the query", 0.8, "add"),
    "same-job": ("Item {i} is the same task as the query", 0.8, "add"),
    "approver": ("This diff changes payment, pricing, billing, authentication, session, role or permission logic",
                 0.3, "opus"),
    "reviewer-security": ("This diff needs a security review", 0.7, "skip"),
    "reviewer-ui": ("This diff needs a UI review", 0.7, "skip"),
    "rank": ("How important is this ticket to the project", None, "none"),  # prints p<1-5> <kind>
    "critical": ("This ticket reports data loss, wrong money or pricing, broken production, or a security hole", 0.7,
                 "normal"),  # prints critical or normal
    "prod-error": ("Does this output show the run failed, crashed, or lost or corrupted data, rather than a problem the "
                   "script reported and worked around (skipped, kept, retried)?", 0.3, "real"),  # prints real or handled
    "safe-pick": ("Does taking the recommended option spend money, change a business or pricing rule, or put words out under "
                  "Trevor's name?", 0.5, ""),
    "design-pick": ("Are these design options clearly different directions (a new brand look, a whole page layout), or does "
                    "taking one spend money, change a business or pricing rule, or put public words out?", 0.3,
                    "ask"),  # prints own (a clear no: the job takes its recommend) or ask; stdin is the question plus the recommend (board.own_design_pick)
    "small-tweak": ("Does this note from Trevor say the work already looks good and ask only for a small tweak (one or two "
                    "minor changes, not a new direction, a redo or a new piece)?", 0.5,
                    "no"),  # prints yes or no; stdin unused, the newest `## ` section of <job-dir>/rework.md is the note
    "size": ("This request is a small one-off task that one short session can finish without changing code in a "
             "repository", 0.7, "build"),  # prints quick or build (task_size.py: an ask its plain rules could not sort)
    "low-cpu": ("Does this job only read, audit, research, review or write documents, with no code build or test run",
                0.7, "no"),  # prints yes or no (board.tag_low_cpu)
    # stdin: one block per job, split by a `---` line (job id, question, `label | command`, why); prints the ids answered below the cutoff (a no)
    "runs-on": ("Does building, testing or checking this job need any of these, which only this Mac has: {terms}? A job that only edits a skill, doc or test that names them does not.", (0.3, 0.7),
                "unsure"),  # prints main, any or unsure (board.tag_runs_on falls back to the term list)
    "kind": ("Does this job only run an existing data script against production, with no code change", 0.7,
             "code"),  # prints ops-data, ops-content or code (board.jev_ops_kind); the content question is KIND_CONTENT_Q
}
KIND_CONTENT_Q = "Does this job only write content for Trevor to publish, with no code change"
LEVELS = ["trivial edit", "small contained change", "multi-file change with new logic", "cross-cutting or risky change"]
SPEC_LEVELS = ["fully specified: names each file, the cause and the fix, so the spec only restates it",
               "mostly specified: names the files and the approach, a few details left to choose",
               "partly open: names the goal, but the spec writer must find the files or choose the approach",
               "wide open: the files, the approach and the edge cases all still have to be worked out"]
IMPORTANCE = ["Trivial (cosmetic or pedantic, nobody would notice if never done)",
              "Minor (small polish or tidy-up with little real effect)",
              "Moderate (a real improvement users or the developer would notice)",
              "High (fixes a real bug, risk, or meaningful gap)",
              "Critical (security, data loss, money, or broken core flow)"]
NECESSITY = ["Unnecessary (speculative, already covered, or reviewer nitpick)", "Optional (nice to have, safe to drop)",
             "Should do eventually (real but can wait indefinitely)", "Needed (will cause problems if not done)"]
PROGRESS = ("Doing this ticket moves the project meaningfully closer to completing its stated goal / current roadmap, "
            "rather than being side work")
KINDS = ["bug", "security", "feature", "ui-polish", "ux-a11y", "refactor-dedupe", "dead-code-lint", "tests", "docs-rules",
         "ops-manual"]
NECESSITY_MIN_CONFIDENCE = 0.6
SIDE_KINDS = ("ui-polish", "ux-a11y", "dead-code-lint")  # one rank lower when they do little for the goal
USAGE = f"usage: jev-gate.py <{'|'.join(STEPS)}> <job-dir>"


def project_goal(root):
    """roadmap.md's first non-empty `Goal:` line, else project.md's `- Notes:` line; '' when neither has one."""
    for name, pattern in (("roadmap.md", r"^Goal:[ \t]*(.*)$"), ("project.md", r"^- Notes:[ \t]*(.*)$")):
        f = root / name
        for goal in re.findall(pattern, f.read_text(), re.M) if f.exists() else []:
            if goal.strip():
                return goal.strip()
    return ""


def rank_ticket(text, root, asked):
    """(question, raw answers, decision) for one backlog ticket: `p<N> <kind>`, or `none` with no ticket or goal."""
    q = STEPS["rank"][0]
    goal = project_goal(root)
    if not text.strip() or not goal:
        return "-", "-", "none"
    asked.append(q)
    a = jev.ask_many({"ticket": text.strip(), "goal": goal},
                     {"importance": {"type": "score", "instructions": q, "criteria": IMPORTANCE},
                      "necessity": {"type": "score", "instructions": "How necessary is this ticket", "criteria": NECESSITY},
                      "progress": {"type": "noul", "instructions": PROGRESS},
                      "kind": {"type": "choice", "instructions": "Which kind of work is this ticket", "criteria": KINDS}})
    v = {k: val for k, (val, _) in a.items()}
    # Jev never sees the repo, so a necessity answer under NECESSITY_MIN_CONFIDENCE (job 2727) ranks on importance alone
    sure = a["necessity"][1].get("confidence", 1) >= NECESSITY_MIN_CONFIDENCE
    n = 1 if sure and v["necessity"] < 0.5 else round(v["importance"]) + 1  # Unnecessary: done already or no longer needed
    if (sure and v["necessity"] < 1) or (v["progress"] < 0.5 and v["kind"] in SIDE_KINDS):
        n -= 1
    return q, {k: raw for k, (_, raw) in a.items()}, f"p{min(max(n, 1), 5)} {v['kind']}"


def dupe_ticket(text, root, asked):
    """(question, scores, decision) for one new backlog item against the open ones: `dupe <item>` or `add`.
    board.py backlog-add calls this too (job 2667)."""
    q, cut, _ = STEPS["dupe"]
    items = [i["text"] for i in board.read_backlog(root)[1] if not i["done"]]
    if not items or not text:
        return "-", "-", "add"
    asked.append(q)
    scores = jev.rank(text, items, q)
    top = max(range(len(items)), key=scores.__getitem__)
    return q, scores, f"dupe {items[top]}" if scores[top] >= cut else "add"


def critical_ticket(text, asked):
    """(question, raw answer, decision) for one ticket: `critical` when Jev confirms it is critical, else `normal`."""
    q, cut, _ = STEPS["critical"]
    if not text.strip():
        return "-", "-", "normal"
    asked.append(q)
    v, raw = jev.noul(text.strip(), q)
    return q, raw, "critical" if v >= cut else "normal"


def size_ticket(text, asked):
    """(question, raw answer, decision) for one ask: `quick` at the cutoff or more, else `build`; 5 s timeout.
    task_size.sort_ask calls this too."""
    q, cut, _ = STEPS["size"]
    if not text.strip():
        return "-", "-", "build"
    asked.append(q)
    v, raw = jev.noul(text.strip(), q, timeout=5)
    return q, raw, "quick" if v >= cut else "build"


def low_cpu(text, asked):
    """(question, raw answer, decision) for one job's feature.md plus spec.md: `yes` at the cutoff or more, else `no`;
    `no` with no Jev call on empty text. 20 s timeout. board.tag_low_cpu calls this too."""
    q, cut, _ = STEPS["low-cpu"]
    if not text.strip():
        return "-", "-", "no"
    asked.append(q)
    v, raw = jev.noul(text.strip(), q, timeout=20)
    return q, raw, "yes" if v >= cut else "no"


def runs_on(text, terms, asked):
    """(question, raw answer, decision) for one job's feature.md plus spec.md: `main` at the upper cutoff or more, `any`
    at the lower one or less, else `unsure`; `any` with no Jev call when there is no term or no text. 20 s timeout."""
    q, (low, high), _ = STEPS["runs-on"]
    if not terms or not text.strip():
        return "-", "-", "any"
    q = q.format(terms=", ".join(terms))
    asked.append(q)
    v, raw = jev.noul(text.strip(), q, timeout=20)
    return q, raw, "main" if v >= high else "any" if v <= low else "unsure"


def kind_of(text, asked):
    """(question, raw answers, decision) for one feature.md: `ops-data` or `ops-content` when exactly one of the two
    questions is a confident yes (score at or above the cutoff), else `code`; `code` with no Jev call on empty text."""
    q, cut, _ = STEPS["kind"]
    if not text.strip():
        return "-", "-", "code"
    raws = []
    for question in (q, KIND_CONTENT_Q):
        asked.append(question)
        v, raw = jev.noul(text.strip(), question, timeout=20)
        raws.append((v >= cut, raw))
    (data, _), (content, _) = raws
    return f"{q} | {KIND_CONTENT_Q}", [raw for _, raw in raws], \
        "ops-data" if data and not content else "ops-content" if content and not data else "code"


def safe_pick(text, asked):
    """(question, raw answers, decision) for safe-pick stdin: blocks split by a `---` line, each starting with a job id
    line. One jev.ask_many call, a noul question per id; the decision is the space-separated ids answered below the cutoff (a no: safe to take)
    ('' when none, or no block). Any Jev error reaches run(), which prints the empty fallback."""
    q, cut, _ = STEPS["safe-pick"]
    blocks = {}
    for block in re.split(r"^---$", text, flags=re.M):
        jid, _, body = block.strip().partition("\n")
        if re.fullmatch(r"[\w.-]+", jid.strip()) and jid.strip() not in blocks:
            blocks[jid.strip()] = body.strip()
    if not blocks:
        return "-", "-", ""
    asked.append(q)
    a = jev.ask_many(blocks, {i: {"type": "noul", "instructions": f"Job {i}: {q}"} for i in blocks})
    return q, {i: raw for i, (_, raw) in a.items()}, " ".join(i for i, (v, _) in a.items() if v < cut)


def design_pick(text, asked):
    """(question, raw answer, decision) for a design pick's question plus its recommend: `own` at the cutoff or below
    (a clear no), else `ask`, so unsure asks Trevor; `ask` with no Jev call on empty text. 20 s timeout."""
    q, cut, _ = STEPS["design-pick"]
    if not text.strip():
        return "-", "-", "ask"
    asked.append(q)
    v, raw = jev.noul(text.strip(), q, timeout=20)
    return q, raw, "own" if v <= cut else "ask"


def bigboy_child(job):
    """True when the board entry of job (a jobs/<id> folder) has a `parent` whose lane is `bigboy`: its planner ticket
    already names its files. False on any read problem."""
    try:
        jobs = board.read_board(job.parent.parent).get("jobs", [])
        me = next(j for j in jobs if j.get("id") == job.name)
        return any(j.get("id") == me.get("parent") and j.get("lane") == "bigboy" for j in jobs)
    except (Exception, SystemExit):
        return False


def small_tweak(job, asked):
    """(question, raw answer, decision) for the newest `## ` section of job/rework.md: `Auto approve: yes` in it prints yes
    with no Jev call; no file or an empty section prints no with no call; else Jev decides at the cutoff."""
    q, cut, _ = STEPS["small-tweak"]
    f = job / "rework.md"
    text = f.read_text() if f.is_file() else ""
    parts = re.split(r"^(?=## )", text, flags=re.M)
    note = parts[-1].strip() if parts and parts[-1].startswith("## ") else ""
    body = note.partition("\n")[2].strip()
    if not body:
        return "-", "-", "no"
    if re.search(r"^Auto approve:[ \t]*yes[ \t]*$", body, re.M | re.I):
        return "-", "Auto approve: yes", "yes"
    asked.append(q)
    v, raw = jev.noul(body, q)
    return q, raw, "yes" if v >= cut else "no"


def decide(step, job, asked):
    """(question, raw answer, decision); question and raw are '-' when no Jev call was made.
    asked gets the question appended just before each Jev call, so main() can tell if one started."""
    q, cut, _ = STEPS[step]
    if step in ("model", "spec-model"):
        f = job / "feature.md"
        text = f.read_text() if f.exists() else ""
        if not text.strip():
            return "-", "-", "opus"
        if step == "spec-model" and bigboy_child(job):  # the planner ticket already names the files: no Jev call
            return "-", "BigBoy child", "sonnet"
        if step == "spec-model" and text.lstrip().startswith("Prod error on "):  # the first line names the route: no Jev call
            return "-", "Prod error", "sonnet"
        if step == "model" and board.header_value(job / "feature.md", "Lane", ("fast",)) \
                and not board.job_complex(job.parent.parent, job.name):  # a fast-lane job is small by definition: no Jev call
            return "-", "Lane: fast (feature.md)", "sonnet"
        # model: feature.md's header first, else spec.md's (board.job_complex); spec-model: feature.md only, spec.md is not written yet
        for name in ("feature.md", "spec.md")[:1 if step == "spec-model" else 2]:
            v = board.header_value(job / name, "Complex", ("yes", "no"))
            if v:
                if v == "no":  # the header already says not complex: no Jev call
                    return "-", f"Complex: no ({name})", "sonnet"
                break
        asked.append(q)
        v, raw = jev.score(text, q, SPEC_LEVELS if step == "spec-model" else LEVELS)
        return q, raw, "sonnet" if v < cut else "opus"
    if step == "runs-on":
        return runs_on("\n\n".join(f.read_text() for f in (job / "feature.md", job / "spec.md") if f.is_file()),
                       board.main_only_terms(), asked)
    if step == "low-cpu":
        return low_cpu("\n\n".join(f.read_text() for f in (job / "feature.md", job / "spec.md") if f.is_file()), asked)
    if step == "kind":
        f = job / "feature.md"
        return kind_of(f.read_text() if f.is_file() else "", asked)
    if step == "small-tweak":
        return small_tweak(job, asked)
    if step == "same-job":  # this job's feature.md against other live jobs' updated in the last 3 days
        f = job / "feature.md"
        text = f.read_text() if f.is_file() else ""
        root, cutoff, ids, items = job.parent.parent, time.time() - 3 * 86400, [], []
        for j in board.read_board(root)["jobs"]:
            jf = root / "jobs" / str(j.get("id")) / "feature.md"
            at = board._epoch(j.get("updatedAt"))
            if j.get("id") == job.name or j.get("stage") == "aborted" or at is None or at < cutoff or not jf.is_file():
                continue
            if jf.read_text().strip():
                ids.append(j["id"]), items.append(jf.read_text())
        if not items or not text.strip():
            return "-", "-", "add"
        asked.append(q)
        scores = jev.rank(text, items, q)
        top = max(range(len(items)), key=scores.__getitem__)
        return q, scores, f"dupe {ids[top]}" if scores[top] >= cut else "add"
    stdin = sys.stdin.read().strip()
    if step == "rank":
        return rank_ticket(stdin, job.parent.parent, asked)
    if step == "critical":
        return critical_ticket(stdin, asked)
    if step == "size":
        return size_ticket(stdin, asked)
    if step == "safe-pick":
        return safe_pick(stdin, asked)
    if step == "design-pick":
        return design_pick(stdin, asked)
    if step == "prod-error":
        if not stdin:
            return "-", "-", "real"
        asked.append(q)
        v, raw = jev.noul(stdin, q)
        return q, raw, "real" if v >= cut else "handled"
    if step == "promote":
        return "-", stdin or "-", "opus"
    if step == "dupe":
        return dupe_ticket(stdin, job.parent.parent, asked)
    asked.append(q)
    v, raw = jev.noul(stdin, q)
    if step == "approver":
        return q, raw, "sonnet" if v < cut else "opus"
    return q, raw, "add" if v >= cut else "skip"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] not in STEPS:
        print(USAGE, file=sys.stderr)
        return 2
    step, job = argv[0], Path(argv[1])
    print(run(step, lambda asked: decide(step, job, asked), job / "jev.log"))
    return 0


def run(step, fn, log_path):
    """Call fn(asked) -> (question, raw, decision), append the 6-field line to log_path and return the decision.
    Any error gives the step's fallback and logs its type and message (key masked, cut to 200 characters).
    board.py rank-backlog calls this too, so both log the same way."""
    start = time.monotonic()
    asked = []
    key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    safe = lambda s: re.sub(r"[\t\r\n]", " ", s.replace(key, "***") if key else s)
    try:
        q, raw, decision = fn(asked)
        raw = raw if isinstance(raw, str) else json.dumps(raw, separators=(",", ":"))
    except Exception as e:  # the gate never fails the caller
        raw = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
        q, raw, decision = asked[0] if asked else "-", safe(raw)[:200], STEPS[step][2]
    decision = safe(decision)
    fields = [datetime.now().isoformat(timespec="seconds"), step, q, raw, decision, f"{time.monotonic() - start:.2f}"]
    try:
        with open(log_path, "a") as log:
            log.write("\t".join(safe(f) for f in fields) + "\n")
    except OSError:
        pass  # a missing job dir must not cost the caller its decision
    return decision


if __name__ == "__main__":
    sys.exit(main())
