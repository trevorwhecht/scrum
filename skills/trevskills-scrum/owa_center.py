#!/usr/bin/env python3
"""Fail an off center front or back print before a quote is shown (job 3673, order 610).

  owa_center.py --order=N [--dev]

For each front or back print with art, the pixels that differ between the blank photo and the mockup are the art, and its
center is held against the middle of the garment's body (a cap: its center seam or back opening). It only sends GETs, with
no Authorization header: the public order route and the photo and mockup files. Exit 1 when a print is OFF, else 2 when a
print could not be measured or the order could not be read, else 0.

Stdlib only; owa-pixels.mjs decodes the photos with the sharp package of the onewitharts checkout (owa_dir). Env:
SCRUM_OWA_URL and SCRUM_OWA_DIR, as owa_quote.py reads them.
"""
import argparse, http.client, json, statistics, subprocess, sys, time, urllib.error, urllib.request  # noqa: E401
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owa_read import owa_dir  # noqa: E402

PIXELS = Path(__file__).resolve().parent / "owa-pixels.mjs"
BUDGET = 300  # s for a run from the command line
READ_WAIT = 20
TOLERANCE_INCHES, CAP_TOLERANCE_INCHES = 0.25, 0.125
CHEST_MAX_WIDTH_INCHES, CHEST_MIN_OFFSET_INCHES = 5, 2
ART_WIDTH_LEAST, ART_WIDTH_MOST = 0.7, 1.1  # the changed area's width as a share of the expected art width
ART_DIFFERENCE = 40  # summed RGB difference above which a mockup pixel is art
BACKGROUND_DIFFERENCE = 12  # the least summed RGB difference from the background that is garment
SEAM_DEPTH = 4  # gray levels a seam is darker than the cloth 4 px to each side


class Unread(Exception):
    """The order could not be read, so nothing was checked."""


class NoDecoder(Exception):
    """node or sharp is missing, so no photo can be decoded."""


class Unmeasured(Exception):
    """Why one print could not be measured."""


def load_pixels(blank_url, mockup_url, deadline):
    """(width, height, blank RGB, mockup RGB), both photos at one size. ValueError when a photo cannot be read."""
    try:
        done = subprocess.run(["node", str(PIXELS), str(owa_dir()), blank_url, mockup_url], capture_output=True,
                              timeout=time_left(deadline))
    except FileNotFoundError:
        raise NoDecoder("node is not installed") from None
    except subprocess.TimeoutExpired:
        raise TimeoutError("no time left") from None
    said = done.stderr.decode(errors="replace").strip()
    if done.returncode == 3:
        raise NoDecoder(said)
    if done.returncode:
        raise ValueError(said or f"owa-pixels.mjs exit {done.returncode}")
    head, _, raw = done.stdout.partition(b"\n")
    width, height = map(int, head.split())
    half = width * height * 3
    if len(raw) != 2 * half:
        raise ValueError("the decoded photos are cut short")
    return width, height, raw[:half], raw[half:]


def time_left(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("no time left")
    return left


def read_order(base, order, deadline):
    url = f"{base}/api/orders/{order}/public"
    wait = min(READ_WAIT, time_left(deadline))  # outside the try: TimeoutError is an OSError
    try:
        with urllib.request.urlopen(url, timeout=wait) as response:
            return json.loads(response.read())["order"]
    except urllib.error.HTTPError as e:
        raise Unread(f"One With Arts answered {e.code}") from None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
        raise Unread(f"no answer from One With Arts ({e.__class__.__name__})") from None


# --- the blank photo, as onewitharts linePhotoSource and resolveGarmentImageUrlForPrintLocation pick it ---

def photo_source(line):
    """The provided blank, else the line's variant, else a size row's variant, else a same color variant with a photo."""
    if line.get("providedBlank"):
        return line["providedBlank"]
    master = line.get("blankMaster") or {}
    variants = sorted(master.get("blankVariants") or [], key=lambda v: v["id"])
    by_id = {v["id"]: v for v in variants}
    rows = sorted(line.get("orderLineItemSizes") or [], key=lambda r: r["id"])
    candidates = [v for v in [line.get("blankVariant"), *(by_id.get(r.get("blankVariantId")) for r in rows)] if v]
    has_photo = lambda v: bool(v.get("frontImageUrl") or v.get("backImageUrl"))  # noqa: E731
    color = candidates[0].get("color") if candidates else None
    same_color = next((v for v in variants if v.get("color") == color and has_photo(v)), None)
    variant = next((v for v in candidates if has_photo(v)), None) or same_color or (candidates[0] if candidates else {})
    return {**variant, "garmentType": master.get("garmentType")}


def photo_url(source, location):
    keys = ["frontImageUrl"] if location == "front" else ["backImageUrl"]
    if location == "back" and source.get("garmentType") == "Bag":
        keys = ["frontImageUrl", "backImageUrl"]
    return next((source[k] for k in keys if (source.get(k) or "").strip()), None)


# --- measuring ---

class Photo:
    """The blank photo's rows: which pixels are garment, judged against the background color sampled at its border."""

    def __init__(self, width, height, rgb):
        self.width, self.height, self.rgb = width, height, rgb
        ring = 6
        border = [(x, y) for y in range(height) for x in range(width)
                  if x < ring or y < ring or x >= width - ring or y >= height - ring]
        self.background = [int(statistics.median(rgb[(y * width + x) * 3 + c] for x, y in border)) for c in range(3)]
        noise = sorted(self.difference(x, y) for x, y in border)[len(border) * 99 // 100]
        self.threshold = max(BACKGROUND_DIFFERENCE, noise + 6)
        self.runs = [self.row_runs(y) for y in range(height)]
        filled = [y for y, runs in enumerate(self.runs) if runs]
        if not filled:
            raise Unmeasured("the garment is too close to its background")
        self.top, self.bottom = filled[0], filled[-1]

    def difference(self, x, y):
        i = (y * self.width + x) * 3
        red, green, blue = self.background
        return abs(self.rgb[i] - red) + abs(self.rgb[i + 1] - green) + abs(self.rgb[i + 2] - blue)

    def gray(self, x, y):
        i = (y * self.width + x) * 3
        return sum(self.rgb[i:i + 3]) / 3

    def row_runs(self, y):
        """[(left, right)] of the row's garment stretches; gaps of 2 px are closed and specks dropped."""
        runs = []
        for x in range(self.width):
            if self.difference(x, y) <= self.threshold:
                continue
            if runs and x - runs[-1][1] <= 3:
                runs[-1][1] = x
            else:
                runs.append([x, x])
        return [(left, right) for left, right in runs if right - left >= 4]


def art_box(width, height, blank, mockup):
    """(left, top, right, bottom) of the pixels that differ, None when none do. A lone pixel or 1 px line is noise."""
    changed = set()
    for y in range(height):
        start, end = y * width * 3, (y + 1) * width * 3
        if blank[start:end] == mockup[start:end]:
            continue
        for x in range(width):
            i = start + x * 3
            if abs(blank[i] - mockup[i]) + abs(blank[i + 1] - mockup[i + 1]) + abs(blank[i + 2] - mockup[i + 2]) > ART_DIFFERENCE:
                changed.add((x, y))
    solid = [(x, y) for x, y in changed if (x + 1, y) in changed and (x, y + 1) in changed and (x + 1, y + 1) in changed]
    if not solid:
        return None
    xs, ys = [x for x, _ in solid], [y for _, y in solid]
    return min(xs), min(ys), max(xs) + 2, max(ys) + 2  # right and bottom are exclusive


def body_center(photo, box, art_width):
    """The middle of the body from the print's height down: sleeves and handles only widen or add stretches."""
    middle = (box[1] + box[3]) // 2
    end = photo.bottom - (photo.bottom - photo.top) // 20
    window = [max(photo.runs[y], key=lambda r: r[1] - r[0]) for y in range(middle, end) if photo.runs[y]]
    unclear = "the body edges cannot be found against the background"
    if not window:
        raise Unmeasured(unclear)
    typical = sorted(r - left for left, r in window)[len(window) * 3 // 10]
    body = [(left, r) for left, r in window if abs(r - left - typical) <= 0.08 * typical]
    if typical < 0.8 * art_width or len(body) < 0.2 * (end - middle) or any(left == 0 or r == photo.width - 1 for left, r in body):
        raise Unmeasured(unclear)
    centers = sorted((left + r + 1) / 2 for left, r in body)
    if centers[len(centers) * 8 // 10] - centers[len(centers) * 2 // 10] > 0.04 * typical:
        raise Unmeasured(unclear)
    return statistics.median(centers)


def cap_extent(photo, y):
    return (photo.runs[y][0][0], photo.runs[y][-1][1]) if photo.runs[y] else None


def cap_seam(photo, box):
    """The column of the crown's center seam: a thin dark line found on most rows from the top down to the print's foot."""
    found, searched = [], 0
    for y in range(photo.top + (photo.bottom - photo.top) // 20, min(box[3], photo.bottom)):
        extent = cap_extent(photo, y)
        if not extent or extent[1] - extent[0] < 0.2 * photo.width:
            continue
        searched += 1
        quarter = (extent[1] - extent[0]) // 4
        depths = {x: (photo.gray(x - 4, y) + photo.gray(x + 4, y)) / 2 - photo.gray(x, y)
                  for x in range(extent[0] + quarter, extent[1] - quarter)}
        deepest = max(depths.values())
        if deepest >= SEAM_DEPTH:
            found.append(statistics.mean(x for x, depth in depths.items() if depth == deepest))
    if not found:
        return None
    seam = statistics.median(found)
    near = [x for x in found if abs(x - seam) <= 0.01 * photo.width]
    return statistics.median(near) + 0.5 if len(near) >= 0.5 * searched else None


def cap_opening(photo, box):
    """The middle of the back opening's arch: background or deep shadow inside the crown, below the print."""
    shades = [photo.gray(x, y) for y in range(photo.top, min(box[3], photo.height), 4)
              for left, right in photo.runs[y] for x in range(left, right, 4)]
    if not shades:
        return None
    cloth = statistics.median(shades)
    centers = []
    for y in range(box[3], photo.bottom):
        extent = cap_extent(photo, y)
        if not extent:
            continue
        quarter = (extent[1] - extent[0]) // 4
        hole = []
        for x in range(extent[0] + quarter, extent[1] - quarter):
            if photo.difference(x, y) <= photo.threshold or photo.gray(x, y) < 0.4 * cloth:
                if hole and x - hole[-1][1] == 1:
                    hole[-1][1] = x
                else:
                    hole.append([x, x])
        widest = max(hole, key=lambda r: r[1] - r[0], default=None)
        if widest and widest[1] - widest[0] >= 0.05 * photo.width:
            centers.append((widest[0] + widest[1] + 1) / 2)
        if len(centers) == 20:
            break
    return statistics.median(centers) if len(centers) == 20 else None


def cap_center(photo, box, location):
    """(center column, True when only the crown's edges could be used)."""
    center = cap_seam(photo, box)
    if center is None and location == "back":
        center = cap_opening(photo, box)
    if center is not None:
        return center, False
    extents = [e for y in range(box[1], min(box[3], photo.height)) if (e := cap_extent(photo, y))]
    if not extents or any(left == 0 or right == photo.width - 1 or right - left < 0.8 * (box[2] - box[0])
                          for left, right in extents):
        raise Unmeasured("the crown's edges cannot be found against the background")
    return statistics.median((left + right + 1) / 2 for left, right in extents), True


def measure(mockup, garment_type, location, blank_url, deadline, load):
    """(status, result words) of one print."""
    if not blank_url:
        raise Unmeasured("no blank photo")
    if not mockup or not mockup.get("url"):
        raise Unmeasured("no mockup")
    print_inches, scale = mockup.get("width"), mockup.get("scale")
    if not print_inches or not scale or print_inches <= 0 or scale <= 0:
        raise Unmeasured("no stored width or scale")
    try:
        width, height, blank, made = load(blank_url, mockup["url"], deadline)
    except (NoDecoder, TimeoutError):
        raise
    except Exception as e:  # noqa: BLE001 - any photo that cannot be fetched or decoded is a print not measured
        raise Unmeasured(f"a photo could not be read: {e}") from None
    box = art_box(width, height, blank, made)
    if not box:
        raise Unmeasured("no differing pixels")
    art_width = scale * width
    share = (box[2] - box[0]) / art_width
    if not ART_WIDTH_LEAST <= share <= ART_WIDTH_MOST:
        raise Unmeasured(f"the changed area is {share:.0%} of the art's expected width")
    photo = Photo(width, height, blank)
    is_cap = garment_type == "Hat"
    if is_cap:
        center, from_edges = cap_center(photo, box, location)
    else:
        center, from_edges = body_center(photo, box, art_width), False
    offset = ((box[0] + box[2]) / 2 - center) * print_inches / art_width
    side = "left" if offset < 0 else "right"
    note = " (from the crown's edges, seam not found)" if from_edges else ""
    if (location == "front" and garment_type not in ("Bag", "Hat") and print_inches <= CHEST_MAX_WIDTH_INCHES
            and abs(offset) >= CHEST_MIN_OFFSET_INCHES):
        return "chest", "chest print, look at it"
    if abs(offset) > (CAP_TOLERANCE_INCHES if is_cap else TOLERANCE_INCHES):
        return "off", f"OFF {abs(offset):.2f} in {side} of center{note}"
    return "ok", f"centered ({abs(offset):.2f} in {side}){note}"


def check(base, order, deadline, load=load_pixels):
    """[(status, line)] for every front and back print with art at a location its line has not disabled."""
    rows = []
    for line in read_order(base, order, deadline).get("orderLineItems") or []:
        source = photo_source(line)
        style = (line.get("blankMaster") or {}).get("vendorCode")
        arts = (line.get("embellishmentBridge") or {}).get("embellishments") or []
        with_art = {e["location"] for e in arts if (e.get("imageUrl") or "").strip()}
        for location in ("front", "back"):
            if location not in with_art or location in (line.get("disabledPrintLocations") or []):
                continue
            time_left(deadline)
            mockup = min((m for m in line.get("mockups") or [] if m.get("location") == location),
                         key=lambda m: m["id"], default=None)
            try:
                status, words = measure(mockup, source.get("garmentType"), location, photo_url(source, location), deadline, load)
            except Unmeasured as e:
                status, words = "unmeasured", f"could not measure ({e}), look by eye"
            rows.append((status, f"{style} {source.get('color')} {location}: {words}"))
    return rows


def main(argv=None):
    from owa_quote import base_url  # here: owa_quote imports this module
    parser = argparse.ArgumentParser(prog="owa_center.py", description="Check that an order's prints are centered.")
    parser.add_argument("--order", required=True, type=int)
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args(argv)
    try:
        rows = check(base_url(args.dev), args.order, time.monotonic() + BUDGET, load_pixels)
    except Exception as e:  # noqa: BLE001 - a crash exits 1, which would read as an OFF print
        print(f"Order {args.order}: could not check ({e}).")
        return 2
    print("\n".join(line for _, line in rows) or f"Order {args.order}: no front or back prints to check.")
    statuses = {status for status, _ in rows}
    return 1 if "off" in statuses else 2 if "unmeasured" in statuses else 0


if __name__ == "__main__":
    sys.exit(main())
