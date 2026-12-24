#!/usr/bin/env python3
"""Print One With Arts' ink label for a saved ink or tub, from the phone connector (print_ink_label) or the CLI.

ink-label-render.mjs builds the label PDF with the app's own label code in headless Chromium, from prod rows read
read-only. This file checks the call, checks the PDF, sends it to the one named CUPS queue (upstairs POLONO_PL60 on
this Mac, downstairs Knaon_Printer_1 on the shop Mac over ssh) and reports what the queue did with it.

  python3 ink_label.py (--ink TEXT | --tub ID) [--copies N] [--printer upstairs|downstairs] [--order-name TEXT]
                       [--dry-run] [--out PATH] [--max-seconds S]

Stdlib only. Env: SCRUM_OWA_DIR (the onewitharts checkout), SCRUM_INK_LABEL_RENDER (a command run instead of
`node ink-label-render.mjs`), SCRUM_INK_LABEL_ROWS (fixture rows passed as --rows), SCRUM_INK_LABEL_BIN (a folder
whose lp, lpstat and ssh replace /usr/bin's), SCRUM_INK_LABEL_WAIT (seconds to wait for the queue, default 10),
SCRUM_INK_LABEL_CACHE (the bundle cache).
"""
import argparse, json, os, re, shlex, shutil, signal, struct, subprocess, sys, tempfile, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mcp_bridge import UV_EXTRA_DIRS  # noqa: E402  node sits beside uv, off the LaunchAgent's PATH

QUEUES = {"upstairs": "POLONO_PL60", "downstairs": "Knaon_Printer_1"}
COPIES_MAX = 5
RENDERER = HERE / "ink-label-render.mjs"
OWA_DIR_DEFAULT = Path.home() / "Developer" / "repos" / "nextjs" / "onewitharts"
CACHE_DIR_DEFAULT = Path.home() / ".claude" / "trevskills-scrum" / "ink-label-cache"
RENDER_TIMEOUT = 40
DB_URL = re.compile(r"(?:prisma\+postgres|postgres(?:ql)?)://\S+")
# The app's label: a 4x6 in page (points) with the 4x3.5 in frame drawn across its top 252 pt.
PAGE = (288, 432)
RENDER_SIZES = {PAGE: 1, (600, 900): 600 / 288}  # sips size -> scale; macOS 12 sips renders the label at 600x900
FRAME_CM = (288, 0, 0, 252, 0, 180)
LABEL_FONTS = ("WishfulWaves", "SuperFunky")
LABEL_ROWS = 252
TEXT_BOX = (20, 60, 268, 232)  # x0, y0, x1, y1 from the top left, x0 <= x < x1 and y0 <= y < y1
DARK_LABEL_MIN = 5000
DARK_TEXT_MIN = 1000
SIPS = "/usr/bin/sips"
_NUM = rb"[-+]?(?:\d+\.?\d*|\.\d+)"
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "shopmac"]
MEDIA = {"upstairs": "media=Custom.4x6in", "downstairs": "media=w288h432"}
# Run on the shop Mac with the PDF on stdin. Only the checked copies integer is filled in.
REMOTE_LP = ('f=$(mktemp /tmp/ink-label.XXXXXX) || exit 1; cat > "$f" && lp -d ' + QUEUES["downstairs"]
             + ' -n {copies} -o ' + MEDIA["downstairs"] + ' "$f"; s=$?; rm -f "$f"; exit $s')
COMMAND_TIMEOUT = 30
POLL_SECONDS = 0.5
WAIT_SECONDS = 10


class LabelError(Exception):
    """A refused call or a failed print. Its text says why, and nothing was printed unless it says so."""


def owa_dir():
    return Path(os.environ.get("SCRUM_OWA_DIR") or OWA_DIR_DEFAULT).expanduser()


def _checked(ink, tub, copies, printer, order_name):
    if (ink is None) == (tub is None):
        raise LabelError("Give exactly one of ink or tub.")
    if ink is not None:
        if not isinstance(ink, str):
            raise LabelError("ink must be text: an ink name, Pantone code or ink id.")
        if not ink.strip():
            raise LabelError("ink is blank. Give an ink name, Pantone code or ink id.")
        ink = ink.strip()
    if tub is not None and (type(tub) is not int or tub < 1):
        raise LabelError("tub must be a tub id, a whole number such as 121.")
    if type(copies) is not int or not 1 <= copies <= COPIES_MAX:
        raise LabelError(f"copies must be a whole number from 1 to {COPIES_MAX}.")
    if printer not in QUEUES:
        raise LabelError("printer must be upstairs or downstairs.")
    if order_name is not None and not isinstance(order_name, str):
        raise LabelError("order_name must be text.")
    return ink, tub, copies, printer, order_name


def _renderer_command(owa):
    if not owa.is_dir():
        raise LabelError(f"The onewitharts checkout {owa} is missing, so there is no label code to run. Nothing printed.")
    if not (owa / "node_modules").is_dir():
        raise LabelError(f"{owa / 'node_modules'} is missing; run npm install in {owa}. Nothing printed.")
    custom = os.environ.get("SCRUM_INK_LABEL_RENDER")
    if custom:
        return shlex.split(custom)
    node = shutil.which("node", path=os.pathsep.join([os.environ.get("PATH", ""), *UV_EXTRA_DIRS]))
    if not node:
        raise LabelError("node was not found on PATH or in " + ", ".join(UV_EXTRA_DIRS) + ". Nothing printed.")
    return [node, str(RENDERER)]


def _render(ink, tub, order_name, pdf):
    """The renderer's one-line JSON answer for this ink or tub, with the PDF written to `pdf` when it is ok."""
    owa = owa_dir()
    cache = Path(os.environ.get("SCRUM_INK_LABEL_CACHE") or CACHE_DIR_DEFAULT).expanduser()
    cmd = _renderer_command(owa) + ["--owa-dir", str(owa), "--cache", str(cache), "--out", str(pdf)]
    cmd += ["--ink", ink] if ink is not None else ["--tub", str(tub)]
    if order_name is not None:
        cmd += ["--order-name", order_name]  # the renderer trims it and falls back to the tub's note when blank
    if os.environ.get("SCRUM_INK_LABEL_ROWS"):
        cmd += ["--rows", os.environ["SCRUM_INK_LABEL_ROWS"]]
    # Its own session, so a renderer that runs too long is stopped with everything it started.
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=RENDER_TIMEOUT)
    except subprocess.TimeoutExpired:
        _stop_group(proc)
        raise LabelError(f"The label renderer was still running after {RENDER_TIMEOUT} s, so it and its Chromium were "
                         "stopped. Nothing printed.") from None
    if proc.returncode != 0:
        text = (err or out).strip()
        raise LabelError(f"The label renderer failed: {text.splitlines()[-1] if text else f'exit {proc.returncode}'}. "
                         "Nothing printed.")
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise LabelError("The label renderer gave no answer. Nothing printed.") from None


def _stop_group(proc):
    """SIGTERM the renderer's process group (playwright-core closes its Chromium on SIGTERM), then SIGKILL whatever
    is still running in it."""
    for sig, grace in ((signal.SIGTERM, 3), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.communicate(timeout=grace)
        except subprocess.TimeoutExpired:
            pass


def _pdf_refused(check, detail):
    return LabelError(f"The label PDF failed its {check} check: {detail}. Nothing printed.")


def _floats(parts):
    try:
        return tuple(float(p) for p in parts)
    except ValueError:
        return None


def _same(parts, wanted):
    found = _floats(parts)
    return found is not None and len(found) == len(wanted) and all(abs(a - b) < 0.01 for a, b in zip(found, wanted))


def _shown(parts):
    found = _floats(parts)
    return " ".join(f"{n:g}" for n in found) if found else b" ".join(parts).decode("latin-1")


def _dark_counts(bmp):
    """Dark pixels (luminance under 128, alpha above 0) in the label's rows and in its text box, from sips's BMP."""
    if bmp[:2] != b"BM" or len(bmp) < 54:
        raise _pdf_refused("render", "sips wrote no BMP")
    (offset,) = struct.unpack_from("<I", bmp, 10)
    header, width, height, _planes, bpp, compression = struct.unpack_from("<IiiHHI", bmp, 14)
    top_down, height = height < 0, abs(height)
    if (width, height) not in RENDER_SIZES:
        raise _pdf_refused("size", f"it renders at {width}x{height}, not {PAGE[0]}x{PAGE[1]}")
    scale = RENDER_SIZES[(width, height)]
    if bpp == 32 and compression == 0 and header >= 40:  # plain BGRA (macOS 12 sips): the 4th byte is alpha
        masks = (0xFF0000, 0xFF00, 0xFF, 0xFF000000)
    elif (bpp, compression) == (32, 3) and header >= 56:  # sips writes 32-bit BITFIELDS with an alpha mask
        masks = struct.unpack_from("<IIII", bmp, 54)
    else:
        raise _pdf_refused("render", f"sips wrote a {bpp}-bit BMP with compression {compression}")
    stride = width * 4
    if len(bmp) < offset + stride * height:
        raise _pdf_refused("render", "sips wrote a short BMP")
    shifts = [(m & -m).bit_length() - 1 if m else 0 for m in masks]
    tops = [m >> s if m else 0 for m, s in zip(masks, shifts)]
    x0, y0, x1, y1 = (round(n * scale) for n in TEXT_BOX)
    label = text = 0
    for y in range(round(LABEL_ROWS * scale)):
        start = offset + (y if top_down else height - 1 - y) * stride
        for x, (p,) in enumerate(struct.iter_unpack("<I", bmp[start:start + stride])):
            r, g, b, a = (((p & m) >> s) * 255 // t if m else 255 for m, s, t in zip(masks, shifts, tops))
            if a > 0 and 0.299 * r + 0.587 * g + 0.114 * b < 128:
                label += 1
                if x0 <= x < x1 and y0 <= y < y1:
                    text += 1
    return label, text


def _dark_in_render(path):
    """(label, text box) dark pixel counts of the PDF as sips renders it."""
    with tempfile.TemporaryDirectory(prefix="ink-label-check-") as tmp:
        bmp = Path(tmp) / "label.bmp"
        try:
            proc = subprocess.run([SIPS, "-s", "format", "bmp", str(path), "--out", str(bmp)],
                                  capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise _pdf_refused("render", f"sips did not finish ({e})") from None
        if proc.returncode or not bmp.exists():
            said = (proc.stderr or proc.stdout).strip().splitlines()
            raise _pdf_refused("render", "sips could not render it" + (f" ({said[-1]})" if said else ""))
        data = bmp.read_bytes()
        label, text = _dark_counts(data)
        scale = RENDER_SIZES[struct.unpack_from("<ii", data, 18)[0], abs(struct.unpack_from("<i", data, 22)[0])]
        return round(label / scale ** 2), round(text / scale ** 2)  # counts in the 1x page, whatever size sips used


def check_pdf(path):
    """Refuse a PDF that is not the app's label: one 4x6 in page, the 4x3.5 in frame drawn across its top, both
    label fonts named, and real ink in the label and in its text box when sips renders it. Each refusal names the
    check that failed."""
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        raise _pdf_refused("PDF", "it is missing") from None
    except OSError as e:
        raise _pdf_refused("PDF", f"it cannot be read ({e.strerror})") from None
    if not data.startswith(b"%PDF-"):
        raise _pdf_refused("PDF", "it is not a PDF")
    pages = len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", data))
    if pages != 1:
        raise _pdf_refused("page count", f"{pages} pages, not 1")
    page = (0, 0, *PAGE)
    boxes = [b.split() for b in re.findall(rb"/MediaBox\s*\[([^\]]*)\]", data)]
    wrong = [b for b in boxes if not _same(b, page)]
    if not boxes or wrong:
        found = _shown(wrong[0]) if wrong else "missing"
        raise _pdf_refused("page size", f"MediaBox {found}, not {' '.join(map(str, page))}")
    frames = re.findall(rb"(?<![\w.])((?:" + _NUM + rb"\s+){6})cm(?![A-Za-z])", data)
    if not any(_same(f.split(), FRAME_CM) for f in frames):
        raise _pdf_refused("frame", f"no {' '.join(map(str, FRAME_CM))} cm, so the 4x3.5 in label is not across the top")
    missing = [f for f in LABEL_FONTS
               if not re.search(rb"/(?:BaseFont|FontName)\s*/(?:[A-Z]{6}\+)?" + f.encode() + rb"(?![\w-])", data)]
    if missing:
        raise _pdf_refused("fonts", "no " + ", ".join(missing))
    label, text = _dark_in_render(path)
    if label < DARK_LABEL_MIN:
        raise _pdf_refused("label area", f"{label} dark pixels, under {DARK_LABEL_MIN}")
    if text < DARK_TEXT_MIN:
        raise _pdf_refused("text box", f"{text} dark pixels, under {DARK_TEXT_MIN}")


def _tool(name):
    return str(Path(os.environ.get("SCRUM_INK_LABEL_BIN") or "/usr/bin") / name)


def _lines(text):
    return [line.strip() for line in text.strip().splitlines() if line.strip()]


def _on_printer_mac(printer, words, then, stdin=None):
    """(exit code, stdout, stderr) of a command on the printer's Mac: this Mac for upstairs, the shop Mac over ssh
    for downstairs. `words` is an argv, or a remote command line for ssh. `then` ends a failure's text: whether
    anything can have printed by this point."""
    if printer == "downstairs":
        cmd = [_tool("ssh"), *SSH_OPTIONS, words if isinstance(words, str) else shlex.join(words)]
    else:
        cmd = [_tool(words[0]), *words[1:]]
    # ssh forwards its stdin, so with no PDF to send it gets /dev/null, never the caller's stdin.
    feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    try:
        proc = subprocess.run(cmd, **feed, capture_output=True, timeout=COMMAND_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise LabelError(f"{Path(cmd[0]).name} gave no answer in {COMMAND_TIMEOUT} s. {then}") from None
    out, err = proc.stdout.decode(errors="replace"), proc.stderr.decode(errors="replace")
    if printer == "downstairs" and proc.returncode == 255:
        said = (_lines(err) or _lines(out) or ["ssh exit 255"])[-1]
        raise LabelError(f"the shop Mac is not reachable ({said}). {then}")
    return proc.returncode, out, err


def _queue_ready(printer):
    """The queue's `lpstat -p` text, once it shows the queue exists and is not disabled."""
    queue, then = QUEUES[printer], "Nothing printed."
    code, out, err = _on_printer_mac(printer, ["lpstat", "-p", queue], then)
    if code != 0 or not out.startswith(f"printer {queue} "):
        said = " ".join(_lines(err) or _lines(out)) or f"lpstat exit {code}"
        if printer == "downstairs":
            raise LabelError(f"the downstairs printer is not set up: the shop Mac has no {queue} queue ({said}). {then}")
        raise LabelError(f"{queue} is not set up on this Mac ({said}). {then}")
    if out.startswith(f"printer {queue} disabled"):
        raise LabelError(f"{queue} is disabled ({' '.join(_lines(out))}). {then}")
    return " ".join(_lines(out))


def _send(printer, pdf, copies):
    """The CUPS request id lp gives the label. Only the checked copies integer reaches a command line."""
    queue = QUEUES[printer]
    then = f"The label may not have reached {queue}."
    if printer == "downstairs":
        code, out, err = _on_printer_mac(printer, REMOTE_LP.format(copies=copies), then, stdin=pdf.read_bytes())
    else:
        code, out, err = _on_printer_mac(printer, ["lp", "-d", queue, "-n", str(copies), "-o", MEDIA[printer], str(pdf)],
                                         then)
    if code != 0:
        said = (_lines(err) or _lines(out) or [f"exit {code}"])[-1]
        raise LabelError(f"lp on {queue} failed ({said}). Nothing printed.")
    found = re.search(r"request id is (\S+)", out)
    if not found:
        raise LabelError(f"lp on {queue} gave no request id ({' '.join(_lines(out))}), so it is not known if it printed.")
    return found.group(1)


def _jobs(printer, args, then):
    code, out, err = _on_printer_mac(printer, ["lpstat", *args], then)
    if code != 0:
        said = (_lines(err) or _lines(out) or [f"exit {code}"])[-1]
        raise LabelError(f"lpstat {' '.join(args)} failed ({said}). {then}")
    return _blocks(out)


def _blocks(text):
    """{job id: its `Alerts:` value or ""} from lpstat output. A job's block is its unindented header line, then
    the indented `Status:`, `Alerts:` and `queued for` lines of `lpstat -l`."""
    jobs, current = {}, None
    for raw in text.splitlines():
        if not raw.strip():
            continue
        if not raw[0].isspace():
            current = raw.split()[0]
            jobs[current] = ""
        elif current and raw.strip().startswith("Alerts:"):
            jobs[current] = raw.strip()[len("Alerts:"):].strip()
    return jobs


def _finished(job, queue, alert):
    """"printed" for a completed job, or a LabelError when CUPS completed it by canceling or aborting it."""
    for stopped, word in (("job-canceled", "canceled"), ("job-aborted", "aborted")):
        if alert.startswith(stopped):
            raise LabelError(f"{job} on {queue} was {word}, so nothing printed.")
    return "printed"


def _wait_seconds():
    try:
        return max(0.0, float(os.environ.get("SCRUM_INK_LABEL_WAIT") or WAIT_SECONDS))
    except ValueError:
        return float(WAIT_SECONDS)


def _outcome(printer, job):
    """"printed" once CUPS lists the job as completed, "waiting" while it is still queued after the wait."""
    queue = QUEUES[printer]
    then = f"{job} was sent to {queue}, so it may still print."
    completed, queued = ["-l", "-W", "completed", "-o", queue], ["-o", queue]
    deadline = time.monotonic() + _wait_seconds()
    while True:
        done = _jobs(printer, completed, then)
        if job in done:
            return _finished(job, queue, done[job])
        if job not in _jobs(printer, queued, then):
            done = _jobs(printer, completed, then)
            if job in done:  # it finished between the two lists
                return _finished(job, queue, done[job])
            raise LabelError(f"{job} is in neither lpstat -l -W completed -o {queue} nor lpstat -o {queue}, so it is not "
                             "known if it printed.")
        if time.monotonic() >= deadline:
            return "waiting"
        time.sleep(POLL_SECONDS)


def _print(printer, pdf, copies, result):
    ready = _queue_ready(printer)
    job = _send(printer, pdf, copies)
    state = _outcome(printer, job)
    if state == "printed":
        result.update(result="printed", job=job, detail=f"CUPS lists {job} as completed.")
        return
    code, out, err = _on_printer_mac(printer, ["lpstat", "-p", QUEUES[printer]], f"{job} is still queued.")
    said = " ".join(_lines(out) or _lines(err)) or ready
    result.update(result="waiting", job=job,
                  detail=f"the job is still in the queue after {_wait_seconds():g} s; lpstat -p says: {said}")


def _choices_detail(answer):
    detail = answer.get("message") or "More than one match."
    if answer.get("more"):
        detail += f" Listing {len(answer['choices'])}, and {answer['more']} more."
    return detail


def _keep(pdf, dest, result):
    try:
        shutil.copyfile(pdf, dest)
    except OSError as e:
        raise LabelError(f"The label could not be saved to {dest} ({e.strerror}). Nothing printed.") from None
    result["pdf"] = os.path.abspath(dest)


def print_ink_label(ink=None, tub=None, copies=1, printer="upstairs", order_name=None, dry_run=False, out=None):
    """Render, check and print one ink label (a dry run renders, checks and saves it only). Raises LabelError on
    every refusal or failure, with any database URL in its text redacted."""
    started = time.monotonic()
    try:
        result = _label_job(ink, tub, copies, printer, order_name, dry_run, out)
    except LabelError as e:
        raise LabelError(DB_URL.sub("[redacted]", str(e))) from None
    result["seconds"] = round(time.monotonic() - started, 2)
    return result


def _label_job(ink, tub, copies, printer, order_name, dry_run, out):
    ink, tub, copies, printer, order_name = _checked(ink, tub, copies, printer, order_name)
    result = {"ink": None, "ink_id": None, "tub_id": tub, "grams": None, "order_name": order_name, "copies": copies,
              "printer": printer, "queue": QUEUES[printer], "result": None, "job": None, "detail": "", "choices": [],
              "pdf": None, "seconds": None}
    work = Path(tempfile.mkdtemp(prefix="ink-label-"))
    try:
        pdf = work / "label.pdf"
        answer = _render(ink, tub, order_name, pdf)
        if not answer.get("ok"):
            if not answer.get("choices"):
                raise LabelError(answer.get("error") or "The label renderer gave no answer. Nothing printed.")
            result.update(result="choices", choices=answer["choices"], detail=_choices_detail(answer))
        else:
            check_pdf(pdf)
            result.update(ink=answer["ink"]["name"], ink_id=answer["ink"]["id"], tub_id=answer["tub"]["id"],
                          grams=answer["grams"], order_name=answer["orderName"])
            if out is not None:
                _keep(pdf, Path(out).expanduser(), result)
            if dry_run:
                if out is None:
                    fd, kept = tempfile.mkstemp(prefix="ink-label-", suffix=".pdf")
                    os.close(fd)
                    _keep(pdf, Path(kept), result)
                result.update(result="dry run", detail="Nothing printed.")
            else:
                _print(printer, pdf, copies, result)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return result


def _choice_line(c):
    if "tub_id" in c:
        return f"- tub {c['tub_id']}: {c['name']}, {c['grams']} g" + (f", note {c['note']}" if c.get("note") else "")
    tubs = ", ".join(f"{t['tub_id']} ({t['grams']} g)" for t in c.get("tubs", []))
    return f"- ink {c['ink_id']} {c['name']}: " + (f"tubs {tubs}" if tubs else "no tub")


def answer_text(result):
    """What the connector says back: the queue's real result, or the choices."""
    if result["result"] == "choices":
        return "\n".join([result["detail"], *map(_choice_line, result["choices"]), "Nothing printed."])
    copies = f"{result['copies']} {'copy' if result['copies'] == 1 else 'copies'}"
    label = f"the {result['ink']} label ({result['grams']} g, order {result['order_name']})"
    where = f"{result['printer']} ({result['queue']})"
    if result["result"] == "printed":
        return f"Printed {copies} of {label} on {where}, CUPS job {result['job']}."
    if result["result"] == "waiting":
        return f"Sent {copies} of {label} to {where} as CUPS job {result['job']}, but it is not printed yet: {result['detail']}"
    if result["result"] == "dry run":
        return f"Dry run: made {label} for {copies} on {where} and saved it to {result['pdf']}. Nothing printed."
    return result["detail"]


def main(argv=None):
    p = argparse.ArgumentParser(description="Print One With Arts' ink label for a saved ink or tub.")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--ink", help="ink name, Pantone code or ink id")
    which.add_argument("--tub", type=int, help="tub id, e.g. 121")
    p.add_argument("--copies", type=int, default=1, help="1 to 5")
    p.add_argument("--printer", default="upstairs", help="upstairs (POLONO_PL60) or downstairs (Knaon_Printer_1)")
    p.add_argument("--order-name", help="order name on the label; default the tub's note")
    p.add_argument("--dry-run", action="store_true", help="render and check the label, print nothing")
    p.add_argument("--out", help="also save the label PDF here")
    p.add_argument("--max-seconds", type=float, help="exit 1 when the call took longer")
    a = p.parse_args(argv)
    try:
        result = print_ink_label(ink=a.ink, tub=a.tub, copies=a.copies, printer=a.printer, order_name=a.order_name,
                                 dry_run=a.dry_run, out=a.out)
    except LabelError as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps(result))
    if a.max_seconds is not None and result["seconds"] > a.max_seconds:
        print(f"slower than --max-seconds {a.max_seconds:g}: {result['seconds']} s", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
