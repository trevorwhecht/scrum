#!/usr/bin/env python3
"""Print one One With Arts box label per box of an order (BOX 1/2, BOX 2/2), from a direct task or the CLI.

  python3 box_labels.py --order N --boxes N [--printer upstairs|downstairs] [--dry-run]

box-label-render.mjs makes the labels with the app's own Print Label code (logo, QR, BOX n/N); this sends them to the
same named queues as the ink label. An order with more rows than fit prints extra stickers with no BOX n/N, and the
answer says how many came out. A guest's order is refused. A dry run keeps the PDF and prints nothing.

Stdlib only. Env: SCRUM_OWA_DIR, SCRUM_BOX_LABEL_RENDER (a command run instead of `node box-label-render.mjs`), and
ink_label.py's SCRUM_INK_LABEL_BIN and SCRUM_INK_LABEL_WAIT for the printer.
"""
import argparse, json, os, shlex, shutil, subprocess, sys, tempfile  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ink_label  # noqa: E402  the named queues, the send and the wait for CUPS
from ink_label import LabelError  # noqa: E402

BOXES_MAX = 20
RENDER_TIMEOUT = 10  # s
CUPS_WAIT = "3"  # s: render and wait together stay under the direct task's 15, or a print would read as failed


def _render(order, boxes, pdf):
    """Write the labels to `pdf` and return its page count."""
    custom = os.environ.get("SCRUM_BOX_LABEL_RENDER")
    path = os.pathsep.join([os.environ.get("PATH", ""), *ink_label.UV_EXTRA_DIRS])  # node, npx and pdfunite
    cmd = shlex.split(custom) if custom else [shutil.which("node", path=path) or "node", str(HERE / "box-label-render.mjs")]
    cmd += ["--owa-dir", str(ink_label.owa_dir()), "--order", str(order), "--boxes", str(boxes), "--out", str(pdf)]
    try:
        # Its own session, so a slow run is stopped with its Chromium.
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, "PATH": path}, start_new_session=True)
    except OSError as e:
        raise LabelError(f"The label renderer could not start ({e.strerror}). Nothing printed.") from None
    try:
        out, err = proc.communicate(timeout=RENDER_TIMEOUT)
    except subprocess.TimeoutExpired:
        ink_label._stop_group(proc)
        raise LabelError(f"The label renderer ran over {RENDER_TIMEOUT} s. Nothing printed.") from None
    if proc.returncode:
        said = (err or out).strip().splitlines()
        raise LabelError(f"The label renderer failed: {said[-1] if said else proc.returncode}. Nothing printed.")
    try:
        answer = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise LabelError("The label renderer gave no answer. Nothing printed.") from None
    if not answer.get("ok"):
        raise LabelError(f"{answer.get('error')} Nothing printed.")
    return answer["pages"]


def box_labels(order, boxes, printer="upstairs", dry_run=False):
    """Make and print the labels and say what the queue did. Raises LabelError on every refusal or failure."""
    if order < 1:
        raise LabelError("The order must be an order number. Nothing printed.")
    if not 1 <= boxes <= BOXES_MAX:
        raise LabelError(f"boxes must be from 1 to {BOXES_MAX}. Nothing printed.")
    if printer not in ink_label.QUEUES:
        raise LabelError("printer must be upstairs or downstairs. Nothing printed.")
    fd, name = tempfile.mkstemp(prefix=f"box-labels-{order}-", suffix=".pdf")
    os.close(fd)
    pdf = Path(name)
    keep = False
    try:
        pages = _render(order, boxes, pdf)
        what = f"{boxes} box label{'s' if boxes > 1 else ''} for order {order}"
        if pages > boxes:
            what += f" ({pages} stickers: its rows run onto extra ones with no BOX number)"
        if dry_run:
            keep = True
            return f"Dry run: made {what} and saved it to {pdf}. Nothing printed."
        result = {}
        os.environ.setdefault("SCRUM_INK_LABEL_WAIT", CUPS_WAIT)
        ink_label._print(printer, pdf, 1, result)
        if result["result"] == "printed":
            return f"Printed {what} on {printer}, CUPS job {result['job']}."
        return f"Sent {what} to {printer} as CUPS job {result['job']}, but it is not printed yet: {result['detail']}"
    finally:
        if not keep:
            pdf.unlink(missing_ok=True)


def main(argv=None):
    p = argparse.ArgumentParser(description="Print One With Arts box labels for an order.")
    p.add_argument("--order", type=int, required=True)
    p.add_argument("--boxes", type=int, required=True, help=f"1 to {BOXES_MAX}")
    p.add_argument("--printer", default="", help="upstairs (default) or downstairs")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    try:
        print(box_labels(a.order, a.boxes, a.printer.lower() or "upstairs", a.dry_run))
    except LabelError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
