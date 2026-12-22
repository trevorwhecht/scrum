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
import json, os, shlex, shutil, subprocess, sys, tempfile, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mcp_bridge import UV_EXTRA_DIRS  # noqa: E402  node sits beside uv, off the LaunchAgent's PATH

QUEUES = {"upstairs": "POLONO_PL60", "downstairs": "Knaon_Printer_1"}
COPIES_MAX = 5
RENDERER = HERE / "ink-label-render.mjs"
OWA_DIR_DEFAULT = Path.home() / "Developer" / "repos" / "nextjs" / "onewitharts"
CACHE_DIR_DEFAULT = Path.home() / ".claude" / "trevskills-scrum" / "ink-label-cache"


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
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        text = (proc.stderr or proc.stdout).strip()
        raise LabelError(f"The label renderer failed: {text.splitlines()[-1] if text else f'exit {proc.returncode}'}. "
                         "Nothing printed.")
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise LabelError("The label renderer gave no answer. Nothing printed.") from None


def _choices_detail(answer):
    detail = answer.get("message") or "More than one match."
    if answer.get("more"):
        detail += f" Listing {len(answer['choices'])}, and {answer['more']} more."
    return detail


def print_ink_label(ink=None, tub=None, copies=1, printer="upstairs", order_name=None, dry_run=False, out=None):
    """Render, check and print one ink label. Raises LabelError on every refusal or failure."""
    started = time.monotonic()
    ink, tub, copies, printer, order_name = _checked(ink, tub, copies, printer, order_name)
    result = {"ink": None, "ink_id": None, "tub_id": tub, "grams": None, "order_name": order_name, "copies": copies,
              "printer": printer, "queue": QUEUES[printer], "result": None, "job": None, "detail": "", "choices": [],
              "pdf": None, "seconds": None}
    work = Path(tempfile.mkdtemp(prefix="ink-label-"))
    try:
        answer = _render(ink, tub, order_name, work / "label.pdf")
        if not answer.get("ok"):
            if not answer.get("choices"):
                raise LabelError(answer.get("error") or "The label renderer gave no answer. Nothing printed.")
            result.update(result="choices", choices=answer["choices"], detail=_choices_detail(answer))
        else:
            raise LabelError("not built yet")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    result["seconds"] = round(time.monotonic() - started, 2)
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
    return result["detail"]
