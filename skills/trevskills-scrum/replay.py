#!/usr/bin/env python3
"""Replay set (job 2628): freeze past scrum jobs into replay cases, re-run the code reviewer prompt on a case and score
it, compare two versions of the prompt on the same cases, and run the digest's replay gate. Stdlib only.

  python3 replay.py freeze --project <name> --job <job id>
  python3 replay.py freeze --since <YYYY-MM-DD> --until <YYYY-MM-DD> --max <n>
  python3 replay.py compare --file agents/scrum-review-code.md --old <ref> --new <ref> [--sample <n> | --all] [--budget <usd>]
  python3 replay.py gate --digest-dir <scrum/digests/NNN>

Cases, cached results, reports, gate.lock and gates.log live in replay_dir(); a case holds other projects' diffs and
specs, so the folder is never committed."""
import argparse, concurrent.futures, fcntl, hashlib, json, os, random, re, shutil, signal, subprocess, sys, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402

REPLAY_SAMPLE = 6  # cases a gate run replays: half send-backs, half clean passes
REPLAY_MIN_CASES = 20  # serve.py holds a digest edit for replay only once this many cases are frozen
REPLAY_CASE_BUDGET_USD = 1.50  # --max-budget-usd of each reviewer and judge session
REPLAY_CASE_TIMEOUT = 900  # seconds before a session's process group is killed
REPLAY_PARALLEL = 2  # cases replayed at once
REPLAY_GATE_BUDGET_USD = 12.00  # no new session starts once a gate or compare run has spent more
REPLAY_DAY_MAX = 2  # gate runs per 24 hours, counted from gates.log
REPLAY_PENDING = "replay pending"
AGENT_NAME = "replay-review-code"  # never the installed scrum-review-code, so --agents cannot collide with it
DAY = 86400
HANDOVER_WAIT = 10.0  # seconds a gate child waits for serve.py to write its pid over serve.py's own in gate.lock
NAME_RE = re.compile(r"[\w][\w.-]*")
SHA_RE = re.compile(r"[0-9a-f]{40}")
BLOCKING_RE = re.compile(r"^\s*\d+\.\s*(\[blocking\].*?)\s*$", re.M)
REPO = HERE.parent.parent  # the trevskills-scrum repo, whose history `compare` reads prompt versions from


class LaunchRefused(Exception):
    """A real claude launch under unittest (as board.refresh_usage refuses one)."""


def replay_dir() -> Path:
    """$SCRUM_REPLAY_DIR when set, else a `replay` folder beside board.weekly_dir() (git-excluded scrum/replay/, or beside
    the SCRUM_REGISTRY projects.json in tests)."""
    if v := os.environ.get("SCRUM_REPLAY_DIR"):
        return Path(v)
    return board.weekly_dir().parent / "replay"


REPO_GIT_LOCK = threading.Lock()  # worktree add/remove/prune write the shared repo's .git; two at once fail on its lock files under load


def git(cwd, *args, timeout=300) -> subprocess.CompletedProcess:
    if args[:1] == ("worktree",):
        with REPO_GIT_LOCK:
            return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=timeout)
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=timeout)


def write_text(path: Path, text: str) -> None:
    """tmp file + os.replace, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def blocking(text: str) -> list[str]:
    """The numbered `[blocking]` findings of a review, each from `[blocking]` to the end of its line."""
    body = board.md_section(text, "Findings")
    return BLOCKING_RE.findall(body if body is not None else text)


def classify(text: str) -> tuple[str, list[str]] | str:
    """(kind, expected) for a round 1 review-code.md, or why it is no case: `sendback` is VERDICT: CHANGES with at least
    one [blocking] finding (expected lists them), `clean` is VERDICT: PASS with none."""
    first = text.lstrip().split("\n", 1)[0].strip()
    found = blocking(text)
    if first.startswith("VERDICT: CHANGES"):
        return ("sendback", found) if found else "VERDICT: CHANGES with no [blocking] finding"
    if first.startswith("VERDICT: PASS"):
        return ("clean", []) if not found else "VERDICT: PASS with a [blocking] finding"
    return "review-code.md has no VERDICT line"


def precheck(root: Path, job_id: str, job: dict | None) -> tuple[str, list[str], Path] | str:
    """(kind, expected, review file) for a board job that can be frozen, else the skip reason. Reads only."""
    if job is None:
        return "not on the board"
    if job.get("stage") != "done":
        return f"stage {job.get('stage')}, not done"
    if not job.get("pr"):
        return "no pr"
    review = Path(root) / "jobs" / job_id / "round-1" / "review-code.md"
    if not review.is_file():
        return "no round-1/review-code.md"
    got = classify(review.read_text(errors="replace"))
    return got if isinstance(got, str) else (*got, review)


def run_gh(args: list[str], cwd: Path) -> str:
    r = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(f"gh exited {r.returncode}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def _stamp(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def resolve(repo: Path, pr: str, mtime: float, gh) -> tuple[str, str, str]:
    """(base_sha, head_sha, diff): head is the PR's last commit dated at or before mtime, base its merge base with the
    PR's base. Fetches pull/<n>/head (FETCH_HEAD only, no ref) when the objects are missing. Raises ValueError."""
    data = json.loads(gh(["pr", "view", str(pr), "--json", "commits,baseRefOid"], repo))
    head = None
    for c in data.get("commits") or []:
        if isinstance(c, dict) and isinstance(c.get("oid"), str) and isinstance(c.get("committedDate"), str) \
                and _stamp(c["committedDate"]) <= mtime:
            head = c["oid"]
    base_ref = data.get("baseRefOid")
    if not (isinstance(head, str) and SHA_RE.fullmatch(head)):
        raise ValueError("no PR commit dated at or before round 1's review")
    if not (isinstance(base_ref, str) and SHA_RE.fullmatch(base_ref)):
        raise ValueError("no baseRefOid")
    m = re.search(r"/pull/(\d+)", str(pr)) or re.fullmatch(r"(\d+)", str(pr))
    for sha, ref in ((head, f"pull/{m.group(1)}/head" if m else None), (base_ref, base_ref)):
        if git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode and ref:
            git(repo, "fetch", "-q", "origin", ref)
    mb = git(repo, "merge-base", head, base_ref)
    base = mb.stdout.strip()
    if mb.returncode or not SHA_RE.fullmatch(base):
        raise ValueError(f"no merge base of {head[:12]} and {base_ref[:12]}")
    diff = git(repo, "diff", "--binary", base, head)
    if diff.returncode:
        raise ValueError(f"git diff failed: {diff.stderr.strip()[:200]}")
    return base, head, diff.stdout


def freeze_job(project: str, root: Path, job_id: str, gh=run_gh) -> str | None:
    """Freeze one done job of `root` (a project's scrum/ folder) into <replay_dir>/cases/<project>-<job id>/: None when
    frozen (or already frozen: an existing case folder is never touched), else the skip reason."""
    if not (NAME_RE.fullmatch(project) and NAME_RE.fullmatch(job_id)):
        return "bad project or job name"
    case = replay_dir() / "cases" / f"{project}-{job_id}"
    if case.exists():
        return None
    root = Path(root)
    try:
        jobs = board.read_board(root).get("jobs") or []
    except SystemExit as e:
        return f"board unreadable: {e}"
    got = precheck(root, job_id, next((j for j in jobs if isinstance(j, dict) and j.get("id") == job_id), None))
    if isinstance(got, str):
        return got
    kind, expected, review = got
    folder = root / "jobs" / job_id
    texts = {}
    for name, src in (("spec.md", "spec.md"), ("build.md", "build.md"), ("check.md", "round-1/check.md")):
        if not (folder / src).is_file():
            return f"no {src}"
        texts[name] = (folder / src).read_text(errors="replace")
    if (folder / "round-1" / "codex-review.md").is_file():
        texts["codex-review.md"] = (folder / "round-1" / "codex-review.md").read_text(errors="replace")
    pr = next(j for j in jobs if isinstance(j, dict) and j.get("id") == job_id)["pr"]
    try:
        base, head, diff = resolve(root.parent, pr, review.stat().st_mtime, gh)
    except Exception as e:  # gh, JSON, git or a timeout: this job's commits cannot be resolved
        return f"commits cannot be resolved: {e}"
    case.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{case.name}-", dir=case.parent))
    try:
        (tmp / "case.json").write_text(json.dumps({"project": project, "job": job_id, "kind": kind, "base_sha": base,
                                                   "head_sha": head, "expected": expected}, indent=1) + "\n")
        (tmp / "diff.patch").write_text(diff)
        for name, text in texts.items():
            (tmp / name).write_text(text)
        os.rename(tmp, case)  # a case appears whole or not at all
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return None


def freeze_one(project: str, root: Path, job_id: str, gh=run_gh, out=print) -> bool:
    """freeze_job, printing `frozen <project> <job>` or `skipped <project> <job>: <why>`; True when a case exists."""
    why = freeze_job(project, root, job_id, gh)
    out(f"skipped {project} {job_id}: {why}" if why else f"frozen {project} {job_id}")
    return why is None


def freeze_window(since: str, until: str, n: int, gh=run_gh, out=print) -> int:
    """Freeze done jobs of every board.projects() board whose round 1 review-code.md is dated since..until (local days,
    both included): every send-back up to n // 2, then as many clean passes. Prints `fewer than 20 cases` when the run
    ends under REPLAY_MIN_CASES. Returns the cases it holds."""
    lo = datetime.strptime(since, "%Y-%m-%d").timestamp()
    hi = (datetime.strptime(until, "%Y-%m-%d") + timedelta(days=1)).timestamp()
    picks = {"sendback": [], "clean": []}
    for project, repo in board.projects().items():
        root = Path(repo) / "scrum"
        try:
            jobs = board.read_board(root).get("jobs") or []
        except SystemExit:
            continue
        for j in jobs:
            if not (isinstance(j, dict) and isinstance(j.get("id"), str)):
                continue
            try:
                mtime = (root / "jobs" / j["id"] / "round-1" / "review-code.md").stat().st_mtime
            except OSError:
                continue
            if not lo <= mtime < hi:
                continue
            got = precheck(root, j["id"], j)
            if isinstance(got, str):
                out(f"skipped {project} {j['id']}: {got}")
                continue
            picks[got[0]].append((mtime, project, root, j["id"]))
    taken = {"sendback": 0, "clean": 0}
    for kind, cap in (("sendback", n // 2), ("clean", None)):
        cap = taken["sendback"] if cap is None else cap
        for _, project, root, job_id in sorted(picks[kind], reverse=True):  # newest first
            if taken[kind] >= cap:
                break
            taken[kind] += freeze_one(project, root, job_id, gh, out)
    total = taken["sendback"] + taken["clean"]
    out(f"{taken['sendback']} send-backs, {taken['clean']} clean passes")
    if total < REPLAY_MIN_CASES:
        out(f"fewer than {REPLAY_MIN_CASES} cases")
    return total


def all_cases() -> list[Path]:
    d = replay_dir() / "cases"
    return sorted(p for p in d.iterdir() if (p / "case.json").is_file()) if d.is_dir() else []


def case_count() -> int:
    """How many frozen cases replay_dir() holds."""
    return len(all_cases())


def sample(cases: list[Path], n: int, seed: str) -> list[Path]:
    """n cases, n // 2 send-backs then the rest clean (fewer when a kind runs short), picked by seed, so the same seed and
    set give the same pick."""
    kinds = {"sendback": [], "clean": []}
    for c in sorted(cases):
        try:
            kinds[json.loads((c / "case.json").read_text())["kind"]].append(c)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    rng = random.Random(seed)
    half = n // 2
    return rng.sample(kinds["sendback"], min(half, len(kinds["sendback"]))) + rng.sample(kinds["clean"], min(n - half, len(kinds["clean"])))


def week_seed(now: float) -> str:
    y, w, _ = datetime.fromtimestamp(now, timezone.utc).isocalendar()
    return f"{y}-W{w:02d}"


def launch(argv: list[str], cwd, timeout: float, env=None) -> subprocess.CompletedProcess:
    """Run one claude session in its own process group, killed whole at timeout (TimeoutExpired is raised). Refused under
    unittest, so no test ever starts a real claude."""
    if "unittest" in sys.modules:
        raise LaunchRefused("real claude launch refused under unittest")
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def frontmatter(text: str) -> tuple[dict, str]:
    """(frontmatter key -> value, body) of an agent .md file."""
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if not m:
        return {}, text
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in meta.items()}, m.group(2)


def reviewer_argv(prompt_text: str, prompt: str, job_dir: Path) -> list[str]:
    meta, body = frontmatter(prompt_text)
    agent = {"description": meta.get("description") or "replayed code reviewer", "prompt": body}
    if tools := [t.strip() for t in meta.get("tools", "").split(",") if t.strip()]:
        agent["tools"] = tools
    if meta.get("model"):
        agent["model"] = meta["model"]
    return ["claude", "-p", prompt, "--agents", json.dumps({AGENT_NAME: agent}), "--agent", AGENT_NAME,
            "--output-format", "json", "--max-budget-usd", f"{REPLAY_CASE_BUDGET_USD:.2f}",
            "--permission-mode", "acceptEdits", "--strict-mcp-config", "--add-dir", str(job_dir)]


def judge_argv(prompt: str) -> list[str]:
    return ["claude", "-p", prompt, "--output-format", "json", "--max-turns", "1", "--model", "sonnet",
            "--max-budget-usd", f"{REPLAY_CASE_BUDGET_USD:.2f}", "--tools", "", *board.SLIM_FLAGS]


def session(run, argv: list[str], cwd) -> tuple[float, str, str | None]:
    """(cost, result text, error) of one claude -p --output-format json session; a cost that cannot be read counts as
    REPLAY_CASE_BUDGET_USD."""
    try:
        r = run(argv, cwd, REPLAY_CASE_TIMEOUT)
    except LaunchRefused as e:
        return 0.0, "", str(e)
    except subprocess.TimeoutExpired:
        return REPLAY_CASE_BUDGET_USD, "", f"timeout after {REPLAY_CASE_TIMEOUT} s"
    try:
        data = json.loads(r.stdout)
    except (TypeError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    cost = data.get("total_cost_usd")
    cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else REPLAY_CASE_BUDGET_USD
    text = data.get("result") if isinstance(data.get("result"), str) else ""
    err = None
    if r.returncode or data.get("is_error"):
        line = next((x.strip() for x in f"{r.stderr or ''}\n{text}".splitlines() if x.strip()), "")
        err = f"claude exited {r.returncode}" + (f": {line[:200]}" if line else "")
    return cost, text, err


REVIEW_PROMPT = """JOB_DIR={job_dir}
WORKTREE={wt}
BASE={base}
ROUND=1
PROJECT={project_md}
Review this round. Write only your own review file.
This is a replay of a past job: run no Codex command and no route.py call. {codex}"""
JUDGE_PROMPT = """Two code reviews of the same change. Known bugs (from the review that sent the change back):
{known}
Blocking findings of the new review:
{found}
Which known bugs does the new review report? A known bug is reported when one new finding describes the same defect,
even in other words or at another line of the same code. Reply with only JSON: {{"pairs": [[<known bug number>, <new finding number>], ...]}}"""


def run_case(case_dir: Path, prompt_text: str, run=None, may_start=None) -> dict:
    """Replay one frozen case with this reviewer prompt: a temp JOB_DIR (spec.md, build.md, round-1/check.md and the frozen
    round-1/codex-review.md) and a temp detached worktree of the case's project at base_sha with diff.patch committed
    (no branch or ref), the reviewer session, then for a send-back a judge session (one turn, no tools, SLIM_FLAGS)
    matching expected to the new blocking findings; on a clean case each blocking finding is a false positive. Both
    temp folders are removed on every exit. may_start() False before a session means the run's budget is spent."""
    run = run or launch
    case_dir = Path(case_dir)
    out = {"case": case_dir.name, "kind": None, "known": 0, "blocking": [], "matched": [], "false_positives": 0,
           "extra": 0, "cost_usd": 0.0, "error": None}
    job_dir = wt = repo = None
    try:
        meta = json.loads((case_dir / "case.json").read_text())
        expected, base = list(meta.get("expected") or []), str(meta.get("base_sha"))
        out.update(kind=meta.get("kind"), known=len(expected))
        repo = board.projects().get(meta.get("project"))
        if repo is None:
            out["error"] = f"project {meta.get('project')} is not registered"
            return out
        if not SHA_RE.fullmatch(base):
            out["error"] = "bad base_sha"
            return out
        if may_start and not may_start():
            out["error"] = "budget"
            return out
        job_dir = Path(tempfile.mkdtemp(prefix="replay-job-"))
        (job_dir / "round-1").mkdir()
        for name, dest in (("spec.md", "spec.md"), ("build.md", "build.md"), ("check.md", "round-1/check.md"),
                           ("codex-review.md", "round-1/codex-review.md")):
            if (case_dir / name).is_file():
                shutil.copyfile(case_dir / name, job_dir / dest)
        wt = Path(tempfile.mkdtemp(prefix="replay-wt-"))
        steps = [(repo, ("worktree", "add", "-q", "--detach", str(wt), base)),
                 (wt, ("apply", "--index", "--whitespace=nowarn", str(case_dir / "diff.patch"))),
                 (wt, ("-c", "user.name=replay", "-c", "user.email=replay@localhost", "-c", "commit.gpgsign=false",
                       "commit", "-q", "--no-verify", "--allow-empty", "-m", f"replay {case_dir.name}"))]
        for cwd, args in steps:
            if (r := git(cwd, *args)).returncode:
                out["error"] = f"git {args[0] if args[0] != '-c' else 'commit'} failed: {(r.stderr or r.stdout).strip()[:200]}"
                return out
        codex = ("Use JOB_DIR/round-1/codex-review.md, kept from the original run, as Codex's output."
                 if (job_dir / "round-1" / "codex-review.md").is_file() else
                 "No Codex output was kept for this job: skip the Codex step.")
        prompt = REVIEW_PROMPT.format(job_dir=job_dir, wt=wt, base=base, project_md=Path(repo) / "scrum" / "project.md", codex=codex)
        cost, _, err = session(run, reviewer_argv(prompt_text, prompt, job_dir), wt)
        out["cost_usd"] += cost
        review = job_dir / "round-1" / "review-code.md"
        if not review.is_file():
            out["error"] = err or "no review-code.md written"
            return out
        text = review.read_text(errors="replace")
        # A session that errored (budget, crash) or a review with no VERDICT line is no score: it would read as 0 false
        # positives or 0 matched, and only an errored result is re-run from the cache.
        if err or isinstance(why := classify(text), str) and why.endswith("no VERDICT line"):
            out["error"] = err or why
            return out
        found = out["blocking"] = blocking(text)
        if meta.get("kind") == "clean":
            out["false_positives"] = len(found)
            return out
        if not found:
            return out
        if may_start and not may_start():
            out["error"] = "budget"
            return out
        prompt = JUDGE_PROMPT.format(known="\n".join(f"{i}. {t}" for i, t in enumerate(expected, 1)),
                                     found="\n".join(f"{i}. {t}" for i, t in enumerate(found, 1)))
        cost, text, err = session(run, judge_argv(prompt), job_dir)
        out["cost_usd"] += cost
        if err:
            out["error"] = err
            return out
        m = re.search(r"\{.*\}", text, re.S)
        try:
            pairs = json.loads(m.group(0))["pairs"] if m else None
        except (ValueError, KeyError, TypeError):
            pairs = None
        if not isinstance(pairs, list):
            out["error"] = err or "judge gave no pairs"
            return out
        known, hit = set(), set()
        for p in pairs:
            if isinstance(p, list) and len(p) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in p) \
                    and 1 <= p[0] <= len(expected) and 1 <= p[1] <= len(found):
                known.add(p[0])
                hit.add(p[1])
        out["matched"] = [expected[i - 1] for i in sorted(known)]
        out["extra"] = len(found) - len(hit)
        return out
    except Exception as e:  # a broken case or a failed step is this case's error, never the whole run's
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    finally:
        if wt is not None:
            if repo is not None:
                git(repo, "worktree", "remove", "--force", str(wt))
            shutil.rmtree(wt, ignore_errors=True)
            if repo is not None:
                git(repo, "worktree", "prune")
        if job_dir is not None:
            shutil.rmtree(job_dir, ignore_errors=True)


def run_set(cases: list[Path], prompt_text: str, run, budget: float, spent: list) -> list[dict]:
    """run_case on every case, at most REPLAY_PARALLEL at once, each result cached at
    results/<first 12 hex of the prompt's sha256>/<case>.json; a cached result without an error is never re-run. spent[0]
    is the run's summed cost (shared across calls); once it passes budget no new session starts and the rest carry
    error "budget"."""
    cache = replay_dir() / "results" / hashlib.sha256(prompt_text.encode()).hexdigest()[:12]
    lock = threading.Lock()

    def may_start():
        with lock:
            return spent[0] <= budget

    def one(case: Path) -> dict:
        f = cache / f"{case.name}.json"
        try:
            cached = json.loads(f.read_text())
            if isinstance(cached, dict) and not cached.get("error"):
                return cached
        except (OSError, ValueError):
            pass
        res = run_case(case, prompt_text, run=run, may_start=may_start)
        with lock:
            spent[0] += res["cost_usd"]
        if res["error"] != "budget":
            write_text(f, json.dumps(res, indent=1) + "\n")
        return res

    with concurrent.futures.ThreadPoolExecutor(max_workers=REPLAY_PARALLEL) as ex:
        return list(ex.map(one, cases))


def totals(results: list[dict]) -> dict:
    return {"known": sum(r.get("known", 0) for r in results if r.get("kind") == "sendback"),
            "found": sum(len(r.get("matched") or []) for r in results),
            "fp": sum(r.get("false_positives", 0) for r in results if r.get("kind") == "clean"),
            "extra": sum(r.get("extra", 0) for r in results), "errored": sum(1 for r in results if r.get("error")),
            "run": sum(1 for r in results if not r.get("error")), "cost": sum(r.get("cost_usd", 0.0) for r in results)}


def verdict(baseline: list[dict], candidate: list[dict]) -> tuple[str, str]:
    """("inconclusive", why) when any case of either side errored; ("fail", ...) when the candidate finds fewer known bugs
    or has more clean-case false positives than the baseline on the same cases; ("pass", ...) otherwise, ties included."""
    errs = [r for r in baseline + candidate if r.get("error")]
    if errs:
        return "inconclusive", f"replay inconclusive: {len(errs)} of {len(baseline) + len(candidate)} case runs errored ({errs[0]['error']})"
    b, c = totals(baseline), totals(candidate)
    why = f"replay: found {c['found']} of {b['known']} known bugs (was {b['found']}), {c['fp']} false positives (was {b['fp']})"
    return ("fail" if c["found"] < b["found"] or c["fp"] > b["fp"] else "pass"), why


def account_run():
    """A run() for launch under the env of the account board.pick_account picks, or None when no account has room."""
    name, _ = board.pick_account(time.time())
    acc = next((a for a in board.accounts() if a.name == name), None) if name else None
    if acc is None:
        return None
    env = board.account_env(acc)
    return lambda argv, cwd, timeout: launch(argv, cwd, timeout, env=env)


def slug(ref: str) -> str:
    return re.sub(r"[^\w.-]+", "-", ref).strip("-") or "ref"


def show(ref: str, file: str, repo: Path = REPO) -> str:
    if ref.startswith("-") or file.startswith("-"):
        raise SystemExit(f"refusing a git ref or path that starts with '-': {ref}:{file}")
    r = git(repo, "show", f"{ref}:{file}")
    if r.returncode:
        raise SystemExit(f"git show {ref}:{file} failed: {r.stderr.strip()}")
    return r.stdout


def origin_text(repo: Path, rel: str) -> str:
    """rel's text at origin/<the repo's current branch>, after fetching that branch (the ref digest_apply applies on).
    Raises OSError when the branch, fetch or `git show` fails."""
    b = git(repo, "symbolic-ref", "--short", "HEAD")
    branch = b.stdout.strip()
    if b.returncode or not branch or branch.startswith("-") or rel.startswith("-"):
        raise OSError("no usable branch or path")
    r = git(repo, "fetch", "-q", "origin", branch)
    if r.returncode:
        raise OSError(f"fetch failed: {r.stderr.strip()}")
    r = git(repo, "show", f"origin/{branch}:{rel}")
    if r.returncode:
        raise OSError(f"git show failed: {r.stderr.strip()}")
    return r.stdout


def compare(file: str, old: str, new: str, n: int | None = REPLAY_SAMPLE, budget: float = REPLAY_GATE_BUDGET_USD,
            run=None, now: float | None = None, repo: Path = REPO, out=print) -> Path:
    """Run both versions of file (git show <ref>:<file>) on the same cases (all of them when n is None, else sample) and
    write reports/<UTC date>-<old>-vs-<new>.md, also printed: one row per version."""
    now = time.time() if now is None else now
    texts = [(old, show(old, file, repo)), (new, show(new, file, repo))]
    cases = all_cases()
    picked = cases if n is None else sample(cases, n, week_seed(now))
    run = run or account_run()
    if run is None:
        raise SystemExit("no account room")
    spent = [0.0]
    rows = [(ref, text, run_set(picked, text, run, budget, spent)) for ref, text in texts]
    lines = [f"# Replay {file}: {old} vs {new}", "",
             f"{len(picked)} cases, budget ${budget:.2f}, spent ${spent[0]:.2f}.", "",
             "| version | prompt bytes | cases run | known bugs found | false positives | extra blocking | errored | cost |",
             "|---|---|---|---|---|---|---|---|"]
    for ref, text, res in rows:
        t = totals(res)
        lines.append(f"| {ref} | {len(text.encode())} | {t['run']} | {t['found']} of {t['known']} | {t['fp']} | {t['extra']} "
                     f"| {t['errored']} | ${t['cost']:.2f} |")
    lines += ["", "Verdict for the new version: " + " — ".join(verdict(rows[0][2], rows[1][2])), ""]
    report = replay_dir() / "reports" / f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}-{slug(old)}-vs-{slug(new)}.md"
    write_text(report, "\n".join(lines))
    out("\n".join(lines))
    out(f"report: {report}")
    return report


def gate_alive() -> bool:
    """True when <replay_dir>/gate.lock names a live pid."""
    try:
        pid = int((replay_dir() / "gate.lock").read_text().strip())
    except (OSError, ValueError):
        return False
    return pid > 1 and not board.pid_gone(pid)


def write_lock(pid: int) -> None:
    """Name pid in gate.lock: tmp file + os.replace (the handover from serve.py to its gate child)."""
    write_text(replay_dir() / "gate.lock", f"{pid}\n")


def _lock_pid(path: Path) -> int | None:
    """The pid a lock file names; a file still empty (its creator is between open and write) is re-read for up to 1 s.
    None when unreadable, missing or not a pid."""
    for _ in range(20):
        try:
            text = path.read_text().strip()
        except OSError:
            return None
        if text:
            break
        time.sleep(0.05)
    try:
        return int(text)
    except ValueError:
        return None


def _create_lock(path: Path, pid: int) -> bool:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as f:
        f.write(f"{pid}\n")
    return True


def take_lock(pid: int) -> int | None:
    """Take <replay_dir>/gate.lock for pid, atomically (O_CREAT|O_EXCL). None when pid now holds it (it was free, held
    by a dead or unreadable pid and taken over, or already names pid); else the live pid that holds it. A dead lock is
    removed only while it still holds the same content, under a flock on gate.lock.guard, so a lock a live winner just
    wrote is never deleted."""
    path = replay_dir() / "gate.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    if _create_lock(path, pid):
        return None
    held = _lock_pid(path)
    if held == pid:
        return None
    if held and held > 1 and not board.pid_gone(held):
        return held
    with open(path.with_name("gate.lock.guard"), "a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        now = _lock_pid(path)
        if now == pid:
            return None
        if now == held:  # still the dead (or unreadable) content we read
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        elif now and now > 1 and not board.pid_gone(now):
            return now
        if _create_lock(path, pid):
            return None
    winner = _lock_pid(path)
    return None if winner == pid else (winner or 1)  # an unreadable winner still counts as holding it


def release_lock(pid: int) -> None:
    """Remove gate.lock when it still names pid."""
    path = replay_dir() / "gate.lock"
    try:
        if int(path.read_text().strip()) == pid:
            path.unlink()
    except (OSError, ValueError):
        pass


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def candidate_text(base: str, props: list[dict]) -> str:
    """base with each proposal applied whose `old` occurs exactly once (one whose old text is gone is left out;
    digest_apply skips it after a pass)."""
    for p in props:
        if base.count(p["old"]) == 1:
            base = base.replace(p["old"], p["new"], 1)
    return base


def gates_today(now: float) -> int:
    """Gate runs started in the 24 hours before now, from <replay_dir>/gates.log (`<epoch>\\t<digest dir>` lines)."""
    try:
        lines = (replay_dir() / "gates.log").read_text().splitlines()
    except OSError:
        return 0
    n = 0
    for line in lines:
        try:
            n += 0 <= now - float(line.split("\t", 1)[0]) < DAY
        except ValueError:
            continue
    return n


def held_targets(digest_dir: Path) -> dict[str, tuple[Path, list[dict]]]:
    """repo-relative target -> (repo, its queued `replay pending` edit proposals) in this digest's proposals.json."""
    try:
        raw = json.loads((digest_dir / "proposals.json").read_text()).get("proposals")
    except (OSError, ValueError, AttributeError):
        return {}
    repos = [Path(os.path.realpath(r)) for r in board.projects().values()]
    out = {}
    for p in raw if isinstance(raw, list) else []:
        if not (isinstance(p, dict) and p.get("status") == "queued" and p.get("reason") == REPLAY_PENDING
                and all(isinstance(p.get(k), str) for k in ("id", "target", "old", "new"))):
            continue
        real = Path(os.path.realpath(p["target"]))
        repo = next((r for r in repos if r in real.parents), None)
        if repo:
            out.setdefault(str(real.relative_to(repo)), (repo, []))[1].append(p)
    return out


def gate(digest_dir: Path, run=None, now: float | None = None, out=print) -> int:
    """The digest's replay gate: for each target held `replay pending` in this digest, replay the current file (the
    baseline) and the file with every held proposal applied (the candidate) on sample(REPLAY_SAMPLE) cases, and write
    {target: {"verdict", "reason", "pids", "baseline", "candidate"}} (sha256 of the baseline and candidate text) to <digest_dir>/replay.json (tmp file + os.replace). Takes gate.lock (a
    lock naming a dead pid is taken over), refuses past REPLAY_DAY_MAX runs a day and logs its start in gates.log."""
    now = time.time() if now is None else now
    digest_dir = Path(digest_dir).resolve()
    lock = replay_dir() / "gate.lock"
    me = os.getpid()
    pid = take_lock(me)
    deadline = time.monotonic() + HANDOVER_WAIT
    while pid == os.getppid() and time.monotonic() < deadline:  # serve.py, about to write this child's pid over its own
        time.sleep(0.1)
        pid = take_lock(me)
    if pid is not None:
        out(f"another replay gate is running (pid {pid})")
        return 1
    try:
        if gates_today(now) >= REPLAY_DAY_MAX:
            out(f"{REPLAY_DAY_MAX} replay gates already ran in the last 24 hours")
            return 1
        with open(replay_dir() / "gates.log", "a") as f:
            f.write(f"{int(now)}\t{digest_dir}\n")  # floor: never later than now
        held = held_targets(digest_dir)
        cases = sample(all_cases(), REPLAY_SAMPLE, week_seed(now))
        run = run or account_run()
        spent, results = [0.0], {}
        for rel, (repo, props) in held.items():
            pids = [p["id"] for p in props]
            if run is None:
                results[rel] = {"verdict": "inconclusive", "reason": "replay inconclusive: no account room", "pids": pids}
                continue
            if not cases:
                results[rel] = {"verdict": "inconclusive", "reason": "replay inconclusive: no frozen cases", "pids": pids}
                continue
            try:
                base_text = origin_text(repo, rel)
            except (OSError, UnicodeDecodeError) as e:
                results[rel] = {"verdict": "inconclusive", "reason": f"replay inconclusive: {rel} unreadable at origin: {e}", "pids": pids}
                continue
            cand = candidate_text(base_text, props)
            v, why = verdict(run_set(cases, base_text, run, REPLAY_GATE_BUDGET_USD, spent),
                             run_set(cases, cand, run, REPLAY_GATE_BUDGET_USD, spent))
            results[rel] = {"verdict": v, "reason": why, "pids": pids, "baseline": sha(base_text), "candidate": sha(cand)}
            out(f"{rel}: {v}: {why}")
        try:
            prev = json.loads((digest_dir / "replay.json").read_text())
        except (OSError, ValueError):
            prev = {}
        write_text(digest_dir / "replay.json", json.dumps({**(prev if isinstance(prev, dict) else {}), **results}, indent=1) + "\n")
        return 0
    finally:
        try:
            if int(lock.read_text().strip()) == me:
                lock.unlink()
        except (OSError, ValueError):
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="replay.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze", help="freeze past jobs into replay cases")
    f.add_argument("--project")
    f.add_argument("--job")
    f.add_argument("--since")
    f.add_argument("--until")
    f.add_argument("--max", type=int, default=50)
    c = sub.add_parser("compare", help="replay two versions of a prompt on the same cases")
    c.add_argument("--file", required=True)
    c.add_argument("--old", required=True)
    c.add_argument("--new", required=True)
    g = c.add_mutually_exclusive_group()
    g.add_argument("--sample", type=int, default=REPLAY_SAMPLE)
    g.add_argument("--all", action="store_true")
    c.add_argument("--budget", type=float, default=REPLAY_GATE_BUDGET_USD)
    gt = sub.add_parser("gate", help="run the digest's replay gate (started by serve.py)")
    gt.add_argument("--digest-dir", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "freeze":
        if a.project and a.job:
            repo = board.projects().get(a.project)
            if repo is None:
                raise SystemExit(f"no registered project {a.project!r}")
            return 0 if freeze_one(a.project, Path(repo) / "scrum", a.job) else 1
        if a.since and a.until:
            freeze_window(a.since, a.until, a.max)
            return 0
        raise SystemExit("freeze needs --project and --job, or --since and --until")
    if a.cmd == "compare":
        compare(a.file, a.old, a.new, None if a.all else a.sample, a.budget)
        return 0
    return gate(Path(a.digest_dir))


if __name__ == "__main__":
    sys.exit(main())
