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
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

QUEUES = {"upstairs": "POLONO_PL60", "downstairs": "Knaon_Printer_1"}
COPIES_MAX = 5


class LabelError(Exception):
    """A refused call or a failed print. Its text says why, and nothing was printed unless it says so."""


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
    return ink, tub, copies, printer, (order_name or "").strip() or None


def print_ink_label(ink=None, tub=None, copies=1, printer="upstairs", order_name=None, dry_run=False, out=None):
    """Render, check and print one ink label. Raises LabelError on every refusal or failure."""
    ink, tub, copies, printer, order_name = _checked(ink, tub, copies, printer, order_name)
    raise LabelError("not built yet")
