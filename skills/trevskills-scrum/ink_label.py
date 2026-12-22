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
import json, os, re, shlex, shutil, struct, subprocess, sys, tempfile, time  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mcp_bridge import UV_EXTRA_DIRS  # noqa: E402  node sits beside uv, off the LaunchAgent's PATH

QUEUES = {"upstairs": "POLONO_PL60", "downstairs": "Knaon_Printer_1"}
COPIES_MAX = 5
RENDERER = HERE / "ink-label-render.mjs"
OWA_DIR_DEFAULT = Path.home() / "Developer" / "repos" / "nextjs" / "onewitharts"
CACHE_DIR_DEFAULT = Path.home() / ".claude" / "trevskills-scrum" / "ink-label-cache"
# The app's label: a 4x6 in page (points) with the 4x3.5 in frame drawn across its top 252 pt.
PAGE = (288, 432)
FRAME_CM = (288, 0, 0, 252, 0, 180)
LABEL_FONTS = ("WishfulWaves", "SuperFunky")
LABEL_ROWS = 252
TEXT_BOX = (20, 60, 268, 232)  # x0, y0, x1, y1 from the top left, x0 <= x < x1 and y0 <= y < y1
DARK_LABEL_MIN = 5000
DARK_TEXT_MIN = 1000
SIPS = "/usr/bin/sips"
_NUM = rb"[-+]?(?:\d+\.?\d*|\.\d+)"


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
    if (width, height) != PAGE:
        raise _pdf_refused("size", f"it renders at {width}x{height}, not {PAGE[0]}x{PAGE[1]}")
    if bpp == 32 and compression == 3:
        masks = struct.unpack_from("<IIII" if header >= 56 else "<III", bmp, 54)
        masks = masks if len(masks) == 4 else (*masks, 0)
    elif bpp in (24, 32) and compression == 0:
        masks = (0xFF0000, 0xFF00, 0xFF, 0)
    else:
        raise _pdf_refused("render", f"sips wrote a {bpp}-bit BMP with compression {compression}")
    stride = (width * bpp + 31) // 32 * 4
    if len(bmp) < offset + stride * height:
        raise _pdf_refused("render", "sips wrote a short BMP")
    shifts = [(m & -m).bit_length() - 1 if m else 0 for m in masks]
    tops = [m >> s if m else 0 for m, s in zip(masks, shifts)]
    x0, y0, x1, y1 = TEXT_BOX
    label = text = 0
    for y in range(LABEL_ROWS):
        start = offset + (y if top_down else height - 1 - y) * stride
        if bpp == 32:
            pixels = (p for (p,) in struct.iter_unpack("<I", bmp[start:start + width * 4]))
        else:
            pixels = (int.from_bytes(bmp[i:i + 3], "little") for i in range(start, start + width * 3, 3))
        for x, p in enumerate(pixels):
            r, g, b, a = (((p & m) >> s) * 255 // t if m else 255 for m, s, t in zip(masks, shifts, tops))
            if a > 0 and 0.299 * r + 0.587 * g + 0.114 * b < 128:
                label += 1
                if x0 <= x < x1 and y0 <= y < y1:
                    text += 1
    return label, text


def check_pdf(path):
    """Refuse a PDF that is not the app's label: one 4x6 in page, the 4x3.5 in frame drawn across its top, both
    label fonts named, and real ink in the label and in its text box when sips renders it. Each refusal names the
    check that failed. Returns the dark pixel counts."""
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
        label, text = _dark_counts(bmp.read_bytes())
    if label < DARK_LABEL_MIN:
        raise _pdf_refused("label area", f"{label} dark pixels, under {DARK_LABEL_MIN}")
    if text < DARK_TEXT_MIN:
        raise _pdf_refused("text box", f"{text} dark pixels, under {DARK_TEXT_MIN}")
    return {"dark_label": label, "dark_text": text}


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
